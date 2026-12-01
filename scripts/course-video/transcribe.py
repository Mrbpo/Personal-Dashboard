"""Optional local CPU subtitle generation; no remote AI calls."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from subtitle_timing import TIMING_PROFILE, TIMING_CONFIG, recover_chunk_cues


def timestamp(seconds):
    milliseconds = round(seconds * 1000)
    return f"{milliseconds // 3600000:02d}:{milliseconds // 60000 % 60:02d}:{milliseconds // 1000 % 60:02d}.{milliseconds % 1000:03d}"


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--model-path", type=Path, required=True, help="Existing local faster-whisper model; no implicit model download")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--language", help="Omit for detection; never translate automatically")
    parser.add_argument("--threads", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("--source-video-sha256", required=True, help="SHA from the verified original archive manifest")
    parser.add_argument("--clip-start-ms", type=int, default=0)
    parser.add_argument("--clip-end-ms", type=int, required=True)
    parser.add_argument("--timing-profile", choices=['legacy', TIMING_PROFILE], default='legacy',
                        help='Opt in to word-time/pause cues; preserve legacy until controlled rollout')
    args = parser.parse_args()
    if not args.video.is_file() or not args.model_path.is_dir() or args.threads < 1:
        parser.error("Require an existing video, local model directory and positive thread count")
    if not re.fullmatch(r'[a-f0-9]{64}', args.source_video_sha256) or args.clip_start_ms < 0 or args.clip_end_ms <= args.clip_start_ms:
        parser.error('Require original SHA and a valid source clip window')
    model_receipt = json.loads((args.model_path / 'download-manifest.json').read_text())
    model_record = next(item for item in model_receipt['files'] if item['name'] == 'model.bin')
    if not re.fullmatch(r'[a-f0-9]{40}', model_receipt.get('revision', '')) or not re.fullmatch(r'[a-f0-9]{64}', model_record.get('sha256', '')):
        raise ValueError('Model must have a pinned revision and checksum receipt')
    import av
    with av.open(str(args.video)) as audio:
        duration = audio.duration / av.time_base if audio.duration is not None else None
    clip_duration = (args.clip_end_ms - args.clip_start_ms) / 1000
    if duration is None or abs(duration - clip_duration) > 1:
        raise ValueError('Audio duration does not match source clip window')
    from faster_whisper import WhisperModel
    model = WhisperModel(str(args.model_path), device="cpu", compute_type="int8", cpu_threads=args.threads, num_workers=1, local_files_only=True)
    options = {'language': args.language, 'vad_filter': True, 'beam_size': 5}
    if args.timing_profile == TIMING_PROFILE:
        options['word_timestamps'] = True
    segments, info = model.transcribe(str(args.video), **options)
    word_evidence = None
    if args.timing_profile == TIMING_PROFILE:
        samples = None
        def excerpt(start, end):
            # Decode the input lazily: normal five-minute chunks need no replay.
            nonlocal samples
            from faster_whisper.audio import decode_audio
            if samples is None:
                samples = decode_audio(str(args.video), sampling_rate=16000)
            left, right = round(start * 16000), round(end * 16000)
            if not 0 <= left < right <= len(samples):
                raise ValueError('WORD_TIMING_REVIEW_REQUIRED: point window outside audio')
            return samples[left:right]

        def speech_islands(start, end):
            from faster_whisper.vad import VadOptions, get_speech_timestamps
            audio = excerpt(start, end)
            options = VadOptions(min_silence_duration_ms=200, speech_pad_ms=80, min_speech_duration_ms=80)
            for region in get_speech_timestamps(audio, options):
                if not 0 <= region['start'] < region['end'] <= len(audio):
                    raise ValueError('WORD_TIMING_REVIEW_REQUIRED: speech island outside audio')
                yield (start if region['start'] == 0 else (round(start*16000)+region['start'])/16000,
                       end if region['end'] == len(audio) else (round(start*16000)+region['end'])/16000)

        def decode_island(start, end):
            retry, _ = model.transcribe(excerpt(start, end), language=info.language, beam_size=5,
                                        word_timestamps=True, condition_on_previous_text=False,
                                        vad_filter=False)
            return (word for segment in retry for word in segment.words or ())
        cues, words, reviews = recover_chunk_cues(segments, clip_duration, speech_islands=speech_islands,
                                        decode_island=decode_island, decode_context=decode_island)
        word_evidence = {'schemaVersion': 1, 'timingProfile': TIMING_PROFILE,
                         'sourceVideoSha256': args.source_video_sha256,
                         'sourceAudioSha256': file_sha256(args.video),
                         'clipStartMs': args.clip_start_ms, 'clipEndMs': args.clip_end_ms,
                         'timestampBasis': 'clip-relative', 'words': words, 'cues': cues}
        if reviews:
            word_evidence['alignmentReviews'] = reviews
    else:
        cues = ({'start': max(0, segment.start), 'end': min(clip_duration, segment.end),
                 'text': segment.text.strip()} for segment in segments)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    part = args.output.with_suffix(args.output.suffix + ".part")
    count = 0
    with part.open("w", encoding="utf-8") as stream:
        stream.write("WEBVTT\n\n")
        for cue in cues:
            start, end = cue['start'], cue['end']
            if end > start and cue['text'].strip():
                label = '[Previous passage unavailable] ' if cue.get('gapBefore') else ''
                suffix = ' [Following passage unavailable]' if cue.get('gapAfter') else ''
                stream.write(f"{timestamp(start)} --> {timestamp(end)}\n{label}{cue['text'].strip()}{suffix}\n\n")
                count += 1
    if not count and not (word_evidence and word_evidence.get('alignmentReviews')):
        raise RuntimeError("No speech detected; original video remains preserved")
    part.replace(args.output)
    provenance = {"schemaVersion": 1, "method": "local-asr", "model": model_receipt['repository'],
                  "modelRevision": model_receipt['revision'], "modelSha256": model_record['sha256'],
                  "computeType": "int8", "language": info.language, "cues": count,
                  "subtitleSha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
                  "sourceVideoSha256": args.source_video_sha256, "sourceAudioSha256": file_sha256(args.video),
                  "clipStartMs": args.clip_start_ms, "clipEndMs": args.clip_end_ms, "timestampBasis": "clip-relative"}
    if word_evidence is not None:
        word_path = args.output.with_suffix(args.output.suffix + '.words.json')
        word_part = word_path.with_suffix(word_path.suffix + '.part')
        word_part.write_text(json.dumps(word_evidence, ensure_ascii=False, indent=2), encoding='utf-8')
        word_part.replace(word_path)
        provenance.update(timingProfile=TIMING_PROFILE, wordEvidenceSha256=file_sha256(word_path),
                          timingConfig=TIMING_CONFIG)
    args.output.with_suffix(args.output.suffix + ".provenance.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
    print(json.dumps({"state": "subtitles_generated", "cues": count, "language": info.language}))


if __name__ == "__main__":
    main()
