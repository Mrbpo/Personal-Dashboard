"""Audit an untranscribed tail or empty ASR track against the archived native channels."""
import argparse
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from faster_whisper.vad import VadOptions, get_speech_timestamps

RATE = 16000
EMPTY_TRACKS = {'4148fb5b', '40d1a91a', '1f2e2bd8', 'af3039fe', 'c7771b25', '4aea5a3b'}


def module(path):
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(path.stem, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def scan(url, start, duration):
    probe = subprocess.run(['ffprobe', '-v', 'error', '-rw_timeout', '30000000', '-select_streams', 'a',
                            '-show_entries', 'stream=channels', '-of', 'json', url],
                           capture_output=True, timeout=60)
    if probe.returncode:
        raise ValueError('PROBE_FAILED')
    streams = json.loads(probe.stdout)['streams']
    if len(streams) != 1 or not 1 <= streams[0]['channels'] <= 8:
        raise ValueError('AUDIO_LAYOUT_REVIEW')
    channels = streams[0]['channels']
    records = [dict(peak=0, speechWindows=0, examplesMs=[]) for _ in range(channels)]
    samples = 0
    previous = np.empty((0, channels), dtype=np.float32)
    cmd = ['ffmpeg', '-v', 'error', '-nostdin', '-xerror', '-threads', '1', '-rw_timeout', '30000000',
           '-ss', str(start / 1000), '-i', url, '-map', '0:a:0', '-vn', '-ar', str(RATE), '-t',
           str((duration-start)/1000), '-c:a', 'pcm_f32le', '-f', 'f32le', 'pipe:1']
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            while data := proc.stdout.read(4 * channels * RATE * 30):
                chunk = np.frombuffer(data, dtype='<f4').reshape(-1, channels)
                window = np.concatenate((previous, chunk))
                for ch, record in enumerate(records):
                    audio = window[:, ch]
                    peak = float(np.max(np.abs(audio)))
                    if not math.isfinite(peak):
                        raise ValueError('INVALID_PCM')
                    record['peak'] = max(record['peak'], peak)
                    if peak == 0:
                        continue
                    # Detect quiet voices separately on each channel, with up to 40 dB gain.
                    speech = get_speech_timestamps(np.ascontiguousarray(audio * min(100, .9/peak)),
                        VadOptions(threshold=.35, min_speech_duration_ms=160, speech_pad_ms=0))
                    for island in speech:
                        if island['end'] <= len(previous):
                            continue
                        record['speechWindows'] += 1
                        if len(record['examplesMs']) < 8:
                            record['examplesMs'].append([start + round((samples-len(previous)+island[k])*1000/RATE)
                                                        for k in ('start','end')])
                samples += len(chunk)
                previous = chunk[-RATE*2:].copy()
        finally:
            proc.stdout.close()
            if sys.exc_info()[0]:
                proc.kill()
        if proc.wait() or samples == 0 or abs(samples*1000/RATE - (duration-start)) > 1000:
            raise ValueError('INCOMPLETE_AUDIO')
    return dict(startMs=start, endMs=duration, samplesPerChannel=samples, sampleRate=RATE, channels=records,
                outcome='speech_candidate' if any(r['speechWindows'] for r in records) else 'no_voice_detected')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    tool = Path('/srv/study-course-video-tool')
    worker = module(tool/'subtitle-worker.py')
    r2 = module(tool/'r2-archive.py')
    store = r2.Store(os.environ['S3_ENDPOINT'], os.environ['S3_BUCKET'])
    published = Path('/srv/study/data/recording-subtitles')
    manifest = worker.read_json(Path('/srv/study-course-recordings/manifest.json'))
    todo = []
    for entry in manifest['entries'].values():
        for src in entry.get('files', []):
            sha = src.get('sha256', '')
            if src.get('kind') != 'video' or not re.fullmatch('[a-f0-9]{64}', sha):
                continue
            bundle = worker.read_json(published / (sha+'.json'), {})
            duration = round((entry.get('durationSeconds') or 0)*1000)
            if sha[:8] in EMPTY_TRACKS:
                start = 0
            elif bundle.get('cues') and duration-bundle['cues'][-1]['endMs'] > 300000:
                start = bundle['cues'][-1]['endMs']
            else:
                continue
            todo.append((start, sha, duration, src))
    for start, sha, duration, src in sorted(todo, key=lambda item: item[:2]):
        target = args.output / f'{sha}-{start}.json'
        if worker.read_json(target, {}).get('outcome') in ('speech_candidate','no_voice_detected'):
            continue
        record = dict(method='native-channel-silero-v1', videoSha256=sha, checkedAt=worker.stamp())
        try:
            remote = src['remote']
            key = remote['key']
            if not r2.matches(remote, store.head(key), src, store, key):
                raise ValueError('SOURCE_IDENTITY')
            url = subprocess.check_output(store.base+['s3','presign','s3://'+store.bucket+'/'+key,'--expires-in','3600'],
                                         text=True, stderr=subprocess.DEVNULL, timeout=30).strip()
            record.update(scan(url, start, duration))
        except Exception as error:
            code = str(error)
            record.update(outcome='unverified', reason=code if re.fullmatch('[A-Z_]{3,64}', code) else type(error).__name__)
        worker.atomic(target, record)
        print(sha[:8], start, record['outcome'], flush=True)


if __name__ == '__main__':
    main()
