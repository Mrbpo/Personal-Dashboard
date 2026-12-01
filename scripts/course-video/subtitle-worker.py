#!/usr/bin/env python3
"""One bounded background subtitle job, using the existing archive, ASR and app budget."""
import argparse
import itertools
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import unicodedata
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

SHA = re.compile(r'^[a-f0-9]{64}$')
ENTRY = re.compile(r'^[01]_[A-Za-z0-9]+$')
WORD_TIMING_PROFILE = 'word-pause-v2'
WORD_TIMING_CONFIG = {'maxCueSeconds': 7.0, 'maxCueWords': 14, 'pauseSeconds': 0.65, 'minDisplaySeconds': 1.0}


def stamp():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def read_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return default


def atomic(path, value, group=None):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.chmod(0o640 if group is not None else 0o600)
        if group is not None and os.name == 'posix' and os.geteuid() == 0:
            os.chown(temporary, 0, group)
        temporary.replace(path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


@contextmanager
def queue_lock(root):
    import fcntl
    with (root / 'subtitle-queue.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def claim_job(queue, now=None):
    now = now or datetime.now(timezone.utc)
    for job in queue.get('jobs', []):
        if job.get('state') == 'running':
            try:
                expired = datetime.fromisoformat(job['leaseExpiresAt']) < now
            except (KeyError, TypeError, ValueError):
                expired = True
            if expired:
                job['state'] = 'pending'
        if job.get('state') != 'pending':
            continue
        if job.get('notBefore'):
            try:
                if datetime.fromisoformat(job['notBefore']) > now:
                    continue
            except (TypeError, ValueError):
                job.update(state='failed', reasonCode='INVALID_SUBTITLE_JOB')
                continue
        if (not SHA.fullmatch(str(job.get('videoSha256', ''))) or
                not re.fullmatch(r'[1-9][0-9]*', str(job.get('courseId', ''))) or
                not ENTRY.fullmatch(str(job.get('entryId', '')))):
            job.update(state='failed', reasonCode='INVALID_SUBTITLE_JOB')
            continue
        job.update(state='running', leaseExpiresAt=(now + timedelta(minutes=40)).isoformat(),
                   startedAt=now.isoformat(), attempts=int(job.get('attempts', 0)) + 1)
        return dict(job)
    return None


def update_job(root, selected, state, reason, group, wake=True, not_before=None):
    with queue_lock(root):
        queue = read_json(root / 'subtitle-queue.json', {'schemaVersion': 1, 'jobs': []})
        for row in queue['jobs']:
            if row.get('videoSha256') == selected['videoSha256']:
                row.update(state=state, reasonCode=reason, updatedAt=stamp(), leaseExpiresAt=None)
                row['notBefore'] = not_before or (None if wake else (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat())
        if state == 'pending' and reason == 'SUBTITLE_RUN_BOUND':
            # English is available; give other lectures a turn before the next translation batch.
            queue['jobs'].sort(key=lambda row: row.get('videoSha256') == selected['videoSha256'])
        atomic(root / 'subtitle-queue.json', queue, group)
        if wake and any(row.get('state') == 'pending' for row in queue['jobs']):
            (root / 'subtitle-pending').touch(mode=0o600)


def update_progress(root, selected, **progress):
    with queue_lock(root):
        queue = read_json(root / 'subtitle-queue.json', {'jobs': []})
        for row in queue['jobs']:
            if row.get('videoSha256') == selected['videoSha256'] and row.get('state') == 'running':
                row['progress'] = {**row.get('progress', {}), **progress, 'updatedAt': stamp()}
        atomic(root / 'subtitle-queue.json', queue, 1000)


def timing_profile():
    profile = os.environ.get('COURSE_VIDEO_SUBTITLE_TIMING_PROFILE', 'legacy')
    if profile not in ('legacy', WORD_TIMING_PROFILE):
        raise ValueError('INVALID_SUBTITLE_TIMING_PROFILE')
    return profile


def asr_work_directory(state, video_sha, revision, profile):
    if profile not in ('legacy', WORD_TIMING_PROFILE):
        raise ValueError('INVALID_SUBTITLE_TIMING_PROFILE')
    base = state / video_sha / revision
    return base if profile == 'legacy' else base / profile


def cached_chunk(vtt, video_sha, start_ms, end_ms, model, profile='legacy'):
    try:
        proof = read_json(vtt.with_suffix('.vtt.provenance.json'), {})
        if proof.get('timingProfile', 'legacy') != profile:
            return False
        if profile == WORD_TIMING_PROFILE:
            words_path = vtt.with_suffix('.vtt.words.json')
            if (proof.get('timingConfig') != WORD_TIMING_CONFIG or
                    not words_path.is_file() or proof.get('wordEvidenceSha256') != digest(words_path)):
                return False
            words = read_json(words_path)
            if (words.get('timingProfile') != profile or words.get('sourceVideoSha256') != video_sha or
                    words.get('sourceAudioSha256') != proof.get('sourceAudioSha256') or
                    words.get('clipStartMs') != start_ms or words.get('clipEndMs') != end_ms or
                    words.get('timestampBasis') != 'clip-relative'):
                return False
        return (vtt.is_file() and proof.get('sourceVideoSha256') == video_sha and
                proof.get('subtitleSha256') == digest(vtt) and proof.get('model') == model['repository'] and
                proof.get('modelRevision') == model['revision'] and proof.get('modelSha256') == model['sha256'] and
                proof.get('language') == 'en' and proof.get('computeType') == 'int8' and
                proof.get('timestampBasis') == 'clip-relative' and proof.get('clipStartMs') == start_ms and
                proof.get('clipEndMs') == end_ms and SHA.fullmatch(str(proof.get('sourceAudioSha256', ''))))
    except (OSError, ValueError):
        return False


def time_ms(value):
    match = re.fullmatch(r'(\d+):(\d{2}):(\d{2})\.(\d{3})', value)
    if not match or int(match[2]) > 59 or int(match[3]) > 59:
        raise ValueError('INVALID_CHUNK_TIMING')
    return ((int(match[1]) * 60 + int(match[2])) * 60 + int(match[3])) * 1000 + int(match[4])


def vtt_time(ms):
    return f'{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}'


def merge_chunks(chunks, destination, duration_ms):
    lines = ['WEBVTT', '']
    count = 0
    previous = -1
    awaiting_gap_notice = False
    for path, offset, end in chunks:
        count_before = count
        content = path.read_text(encoding='utf-8-sig').replace('\r\n', '\n')
        for block in content.split('\n\n'):
            rows = block.splitlines()
            timing = next((i for i, row in enumerate(rows) if ' --> ' in row), None)
            if timing is None:
                continue
            left, right = rows[timing].split(' --> ')
            start, finish = time_ms(left) + offset, time_ms(right) + offset
            if start < offset or finish > end or finish <= start or start < previous or finish > duration_ms:
                raise ValueError('INVALID_CHUNK_TIMING')
            previous = start
            text = rows[timing + 1:]
            if awaiting_gap_notice and text:
                text[0] = '[Previous passage unavailable] ' + text[0]
                awaiting_gap_notice = False
            lines.extend([f'{vtt_time(start)} --> {vtt_time(finish)}', *text, ''])
            count += 1
        if count == count_before and read_json(path.with_suffix('.vtt.words.json'), {}).get('alignmentReviews'):
            awaiting_gap_notice = True
    if not count:
        raise ValueError('NO_SPEECH_DETECTED')
    if awaiting_gap_notice:
        lines[-2] += ' [Following passage unavailable]'
    destination.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return count


class VerifiedQuietAudio(Exception):
    """A full native-channel pass produced an auditable outcome without caption cues."""


def quiet_audio_measurements(log, channels, rate, duration_ms):
    """Inspect native channels separately; a mono downmix could cancel a lecturer's voice."""
    levels = {}
    for label, field in [('raw', 'Peak'), ('occupancy', 'RMS')]:
        pattern = rf'\[astats@{label} @ [^\]]+\] {field} level dB:\s*(-inf|-?\d+(?:\.\d+)?)\s*$'
        values = [float(x) for x in re.findall(pattern, log, re.M)]
        if len(values) != channels:
            return None
        levels[label] = values
    samples = re.findall(r'\[astats@raw @ [^\]]+\] Number of samples:\s*(\d+)\s*$', log, re.M)
    if len(samples) != 1 or not rate or abs(int(samples[0]) * 1000 / rate - duration_ms) > 1000 or not int(samples[0]):
        return None
    # RMS of a binary nonzero mask gives the nonzero fraction as 10^(dB/10).
    fractions = [10 ** (db / 10) for db in levels['occupancy']]
    if all(db == -math.inf for db in levels['raw']) and not any(fractions):
        reason = 'SUBTITLE_SOURCE_SILENT'
    elif max(levels['raw']) <= -55 and max(fractions) <= 0.001 and max(fractions) * int(samples[0]) / rate <= 2.0:
        reason = 'SUBTITLE_SOURCE_NEAR_SILENT'
    else:
        return None
    return {'reasonCode': reason, 'channels': channels, 'sampleRate': rate, 'samplesPerChannel': int(samples[0]),
            'peakDbfs': [None if db == -math.inf else db for db in levels['raw']], 'nonzeroFractions': fractions}


def measure_quiet_track(input_name, channels, rate, duration_ms, deadline):
    filters = ('astats@raw=measure_perchannel=Peak_level:measure_overall=Number_of_samples,'
               r'aeval=exprs=not(eq(val(ch)\,0)):c=same,astats@occupancy=measure_perchannel=RMS_level:measure_overall=none')
    scan = command(['ffmpeg', '-hide_banner', '-nostdin', '-nostats', '-xerror', '-i', input_name, '-map', '0:a:0',
                    '-af', filters, '-f', 'null', '-'], deadline, 360)
    if scan.returncode:
        return None
    return quiet_audio_measurements(scan.stderr.decode('utf-8', 'replace'), channels, rate, duration_ms)


def verify_quiet_source(store, remote, audio, duration_ms, deadline):
    # If the existing mono file already contains continuous sound, it can't establish a quiet terminal outcome.
    if audio.is_file() and measure_quiet_track(str(audio), 1, 16000, duration_ms, deadline) is None:
        return None
    url = subprocess.check_output(store.base + ['s3', 'presign', 's3://' + store.bucket + '/' + remote['key'],
                                               '--expires-in', '3600'], timeout=30, stderr=subprocess.DEVNULL, text=True).strip()
    probe = command(['ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries',
                     'stream=channels,sample_rate', '-of', 'json', url], deadline, 45)
    if probe.returncode:
        return None
    streams = json.loads(probe.stdout).get('streams', [])
    if len(streams) != 1:
        return None  # Additional audio programs need explicit review.
    channels, rate = int(streams[0].get('channels', 0)), int(streams[0].get('sample_rate', 0))
    if not 1 <= channels <= 32 or not rate:
        return None
    return measure_quiet_track(url, channels, rate, duration_ms, deadline)


def merge_word_evidence(chunks, destination, duration_ms, video_sha, audio_sha):
    """Keep observed word locations and cue/word bindings across chunk offsets."""
    merged = {'schemaVersion': 1, 'timingProfile': WORD_TIMING_PROFILE,
              'sourceVideoSha256': video_sha, 'sourceAudioSha256': audio_sha,
              'clipStartMs': 0, 'clipEndMs': duration_ms, 'timestampBasis': 'source-absolute',
              'chunks': [], 'words': [], 'cues': []}
    for path, offset, end in chunks:
        proof = read_json(path.with_suffix('.vtt.provenance.json'), {})
        words_path = path.with_suffix('.vtt.words.json')
        if (proof.get('timingProfile') != WORD_TIMING_PROFILE or proof.get('timingConfig') != WORD_TIMING_CONFIG or
                proof.get('sourceVideoSha256') != video_sha or proof.get('clipStartMs') != offset or
                proof.get('clipEndMs') != end or proof.get('timestampBasis') != 'clip-relative' or
                proof.get('subtitleSha256') != digest(path) or
                proof.get('wordEvidenceSha256') != digest(words_path)):
            raise ValueError('WORD_EVIDENCE_MISMATCH')
        evidence = read_json(words_path)
        if (evidence.get('timingProfile') != WORD_TIMING_PROFILE or
                evidence.get('sourceVideoSha256') != video_sha or
                evidence.get('sourceAudioSha256') != proof.get('sourceAudioSha256') or
                evidence.get('clipStartMs') != offset or evidence.get('clipEndMs') != end or
                evidence.get('timestampBasis') != 'clip-relative'):
            raise ValueError('WORD_EVIDENCE_MISMATCH')
        word_offset = len(merged['words'])
        for review in evidence.get('alignmentReviews', []):
            item = {**review, 'chunkStartMs': offset}
            if review['timingBasis'] == 'asr-segment':
                item.update(start=review['start'] + offset / 1000, end=review['end'] + offset / 1000)
            merged.setdefault('alignmentReviews', []).append(item)
        for word in evidence['words']:
            merged['words'].append({**word, 'start': word['start'] + offset / 1000,
                                    'end': word['end'] + offset / 1000, 'chunkStartMs': offset})
        for cue in evidence['cues']:
            merged['cues'].append({**cue, 'start': cue['start'] + offset / 1000,
                                   'end': cue['end'] + offset / 1000,
                                   'speechStart': cue['speechStart'] + offset / 1000,
                                   'speechEnd': cue['speechEnd'] + offset / 1000,
                                   'wordStart': cue['wordStart'] + word_offset,
                                   'wordEnd': cue['wordEnd'] + word_offset})
        merged['chunks'].append({'clipStartMs': offset, 'clipEndMs': end,
                                 'sourceAudioSha256': proof['sourceAudioSha256'],
                                 'subtitleSha256': proof['subtitleSha256'],
                                 'wordEvidenceSha256': proof['wordEvidenceSha256']})
    atomic(destination, merged)
    return digest(destination)


class TimeBound(Exception):
    pass


class RunBound(Exception):
    pass


class TransportDeferred(Exception):
    pass


class ResourceBound(Exception):
    pass


class BudgetDeferred(Exception):
    def __init__(self, retry_at):
        super().__init__('SUBTITLE_BUDGET_DEFERRED')
        self.retry_at = retry_at


def translation_exit(result, ledger, source_hash, previous_calls, profile='legacy'):
    """Only a normal pre-request bound with new, fully applied progress may resume."""
    if result.returncode == 0:
        return
    if profile == WORD_TIMING_PROFILE:
        if b'SUBTITLE_TRANSLATION_CUES_NEED_REVIEW' in result.stderr:
            raise ValueError('SUBTITLE_TRANSLATION_CUES_NEED_REVIEW')
        if (b'SUBTITLE_TRANSPORT_WAIT' in result.stderr and ledger.get('sourceHash') == source_hash
                and len(ledger.get('calls', [])) > previous_calls
                and (ledger['calls'][-1].get('state') == 'pending' or
                     (ledger['calls'][-1].get('state') == 'settled' and ledger['calls'][-1].get('invalidTranslation') is True))
                and type(ledger['calls'][-1].get('cueIndex')) is int):
            raise TransportDeferred()
    if b'SUBTITLE_RUNTIME_BUDGET_DEFERRED' in result.stderr:
        retry_at = budget_retry_at(ledger, source_hash)
        if retry_at is not None:
            raise BudgetDeferred(retry_at)
    prompt_version = {'legacy': 'subtitle-zh-v1', WORD_TIMING_PROFILE: 'subtitle-zh-v2'}.get(profile)
    if (b'SUBTITLE_RUN_BOUND_REACHED' in result.stderr and isinstance(ledger, dict)
            and ledger.get('sourceHash') == source_hash and ledger.get('model') == 'gpt-5.4-mini'
            and prompt_version is not None and ledger.get('promptVersion') == prompt_version
            and type(previous_calls) is int
            and previous_calls >= 0 and isinstance(ledger.get('calls'), list)
            and len(ledger['calls']) > previous_calls):
        def resolved(call):
            if not isinstance(call, dict) or type(call.get('charged')) not in (int, float):
                return False
            if not math.isfinite(call['charged']) or call['charged'] < 0:
                return False
            if call.get('state') == 'settled':
                return call.get('applied') is True or (profile == WORD_TIMING_PROFILE and call.get('invalidTranslation') is True and type(call.get('cueIndex')) is int)
            if call.get('state') == 'rejected' and call['charged'] == 0:
                try:
                    return datetime.fromisoformat(call['retryAt'].replace('Z', '+00:00')).tzinfo is not None
                except (KeyError, TypeError, ValueError, AttributeError):
                    return False
            return False
        calls = ledger['calls']
        def previously_reviewed(index, call):
            if index >= previous_calls or not isinstance(call, dict) or call.get('state') != 'pending':
                return False
            if (profile == WORD_TIMING_PROFILE and ('SUBTITLE_HELD_CUE %d' % (index+1)).encode() in result.stderr.splitlines()
                    and (type(call.get('cueIndex')) is int or (ledger.get('boundTail') or {}).get('ordinal') == index+1)):
                return True
            review = call.get('replacementReview') or {}
            identity = review.get('originalCallSha256')
            if (review.get('ordinal') != index + 1 or review.get('sourceHash') != source_hash
                    or not SHA.fullmatch(str(identity or ''))):
                return False
            marker = ('SUBTITLE_VALIDATED_REVIEW %d %s' % (index + 1, identity)).encode()
            return marker in result.stderr.splitlines()
        if all(resolved(call) or previously_reviewed(i, call) for i, call in enumerate(calls)) and all(
                call.get('state') == 'settled' and call.get('applied') is True
                for call in calls[previous_calls:]):
            raise RunBound()
    raise ValueError('TRANSLATION_STOPPED_REVIEW_LEDGER')


def budget_retry_at(ledger, expected_source_hash=None, now=None):
    """Only a proven, uncharged pre-request rejection is eligible for automatic deferral."""
    if not isinstance(ledger, dict) or not isinstance(ledger.get('calls'), list) or not ledger['calls']:
        return None
    if expected_source_hash is not None and ledger.get('sourceHash') != expected_source_hash:
        return None
    last = ledger['calls'][-1]
    if (not isinstance(last, dict) or last.get('state') != 'rejected' or
            type(last.get('charged')) not in (int, float) or last['charged'] != 0 or
            not isinstance(last.get('retryAt'), str)):
        return None
    try:
        retry = datetime.fromisoformat(last['retryAt'].replace('Z', '+00:00'))
        if retry.tzinfo is None or retry <= (now or datetime.now(timezone.utc)):
            return None
    except ValueError:
        return None
    return retry.isoformat()


def remaining(deadline, maximum):
    seconds = deadline - time.monotonic()
    if seconds < 15:
        raise TimeBound()
    return min(maximum, seconds)


def clean_env():
    return {key: value for key, value in os.environ.items() if not key.startswith(('AWS_', 'OPENAI_', 'S3_'))}


def command(args, deadline, maximum, env=None):
    try:
        result = subprocess.run(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=remaining(deadline, maximum))
    except subprocess.TimeoutExpired as error:
        raise TimeBound() from error
    return result


def scratch_reserve_bytes(seconds):
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or not 0 < seconds <= 21600:
        raise ValueError('INVALID_SOURCE_DURATION')
    # Mono 16 kHz s16 audio, retained chunks and a replacement extraction can
    # coexist. Originals stream from R2; no full video is copied to scratch.
    return 3 * 1024**3 + math.ceil(seconds) * 32000 * 3 + 300 * 32000 + 512 * 1024**2


def memory_available():
    return next(int(row.split()[1]) * 1024 for row in Path('/proc/meminfo').read_text().splitlines()
                if row.startswith('MemAvailable:'))


def parallel_capacity(requested, available=None, cpus=None):
    if requested not in (1, 2):
        raise ValueError('INVALID_SUBTITLE_CONCURRENCY')
    available = memory_available() if available is None else available
    cpus = (os.cpu_count() or 1) if cpus is None else cpus
    return 2 if requested == 2 and cpus >= 4 and available >= 4 * 1024**3 else 1


def resource_reserve(path, seconds):
    available = memory_available()
    if available < 3 * 1024**3 or shutil.disk_usage(path).free < scratch_reserve_bytes(seconds):
        raise ResourceBound()


def remove_derived_audio(work):
    """Only exact worker-created WAVs; keep every original, chunk text and provenance."""
    for path in [work / 'audio.wav', *work.glob('chunk-*.wav')]:
        if (path.name == 'audio.wav' or re.fullmatch(r'chunk-[0-9]+-[0-9]+\.wav', path.name)) and not path.is_symlink() and path.is_file():
            path.unlink()


def reviewed_translation_source(job, state):
    grant = job.get('translationRecovery')
    if grant is None:
        return None
    if not isinstance(grant, dict):
        raise ValueError('REVIEWED_SUBTITLE_SOURCE_CHANGED')
    profile, revision = grant.get('timingProfile'), grant.get('modelRevision')
    if (profile not in ('legacy', WORD_TIMING_PROFILE) or not re.fullmatch('[a-f0-9]{40}', str(revision))
            or not SHA.fullmatch(str(grant.get('sourceHash', ''))) or not SHA.fullmatch(str(job['videoSha256']))):
        raise ValueError('REVIEWED_SUBTITLE_SOURCE_CHANGED')
    sha = job['videoSha256']
    work = asr_work_directory(state, sha, revision, profile)
    english = work / 'translation-input' / 'source.vtt'
    proof = read_json(english.with_suffix('.vtt.provenance.json'), {})
    ledger = read_json(work / 'translation-output' / (sha + '.translation-ledger.json'), {})
    ordinal = grant.get('ordinal')
    calls = ledger.get('calls', [])
    if type(ordinal) is not int or not 0 < ordinal <= len(calls):
        raise ValueError('REVIEWED_SUBTITLE_SOURCE_CHANGED')
    review = calls[ordinal-1].get('replacementReview') or {}
    if (not english.is_file() or digest(english) != grant['sourceHash'] or proof.get('subtitleSha256') != grant['sourceHash']
            or proof.get('sourceVideoSha256') != sha or proof.get('modelRevision') != revision
            or proof.get('timingProfile', 'legacy') != profile or ledger.get('sourceHash') != grant['sourceHash']
            or ledger.get('promptVersion') != ('subtitle-zh-v1' if profile == 'legacy' else 'subtitle-zh-v2')
            or review.get('videoSha256') != sha or review.get('sourceHash') != grant['sourceHash']
            or review.get('ordinal') != ordinal or not SHA.fullmatch(str(grant.get('originalLedgerSha256', '')))
            or review.get('originalLedgerSha256') != grant['originalLedgerSha256']):
        raise ValueError('REVIEWED_SUBTITLE_SOURCE_CHANGED')
    return work, profile


def process_job(job, state, published, deadline, progress=lambda **_: None):
    profile = timing_profile()
    tool = Path('/srv/study-course-video-tool')
    asr_tool = Path('/srv/study-course-asr-tool')
    model_path = Path('/srv/study-course-asr-state/models/faster-whisper-small.en')
    manifest = read_json(Path('/srv/study-course-recordings/manifest.json'))
    entry = next((row for row in manifest['entries'].values() if row.get('courseId') == job['courseId'] and
                  row.get('entryId') == job['entryId']), None)
    if entry is None:
        raise ValueError('SOURCE_VERSION_UNAVAILABLE')
    source = next((file for file in entry.get('files', []) if file.get('kind') == 'video' and
                   file.get('sha256') == job['videoSha256']), None)
    if source is None:
        raise ValueError('SOURCE_VERSION_UNAVAILABLE')
    seconds = entry.get('durationSeconds')
    if not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or not 0 < seconds <= 21600:
        raise ValueError('INVALID_SOURCE_DURATION')
    resource_reserve(state, seconds)
    reviewed = reviewed_translation_source(job, state)
    if reviewed is not None:
        work, profile = reviewed
        return translate_source(job, work, profile, entry, seconds, published, deadline, progress)
    progress(stage='audio', durationMs=round(seconds * 1000))
    receipt = read_json(model_path / 'download-manifest.json')
    model_file = next(row for row in receipt['files'] if row['name'] == 'model.bin')
    model = {'repository': receipt['repository'], 'revision': receipt['revision'], 'sha256': model_file['sha256']}
    if not re.fullmatch('[a-f0-9]{40}', model['revision']) or not SHA.fullmatch(model['sha256']):
        raise ValueError('MODEL_PROOF_UNAVAILABLE')
    model_stat = (model_path / 'model.bin').stat()
    model_identity = {'sha256': model['sha256'], 'size': model_stat.st_size, 'mtimeNs': model_stat.st_mtime_ns}
    if read_json(state / 'model-proof.json', {}) != model_identity:
        if digest(model_path / 'model.bin') != model['sha256']:
            raise ValueError('MODEL_PROOF_UNAVAILABLE')
        atomic(state / 'model-proof.json', model_identity)
    progress(stage='audio', modelRevision=model['revision'])
    # Same verified model artifact used by the existing ASR sample; never download a model here.
    work = asr_work_directory(state, job['videoSha256'], model['revision'], profile)
    selection = job.get('nativeChannel')
    if selection is not None:
        channel = selection['index']
        gain = selection['gain']
        if (type(channel) is not int or not 0 <= channel < 8 or not isinstance(gain, (int,float))
                or not 1 <= gain <= 100 or not SHA.fullmatch(str(selection.get('proofSha256','')))):
            raise ValueError('INVALID_NATIVE_AUDIO_SELECTION')
        work = work / ('native-' + selection['proofSha256'])
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    spec = importlib.util.spec_from_file_location('recording_r2', tool / 'r2-archive.py')
    sys.path.insert(0, str(tool))
    r2 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(r2)
    store = r2.Store(os.environ['S3_ENDPOINT'], os.environ['S3_BUCKET'])
    remote = source.get('remote', {})
    if not r2.matches(remote, store.head(remote.get('key', '')), source, store, remote.get('key', '')):
        raise ValueError('SOURCE_REMOTE_PROOF_UNAVAILABLE')
    audio = work / 'audio.wav'
    proof = read_json(work / 'audio.json', {})
    valid_audio_proof = (proof.get('videoSha256') == job['videoSha256'] and SHA.fullmatch(str(proof.get('sha256', '')))
                         and isinstance(proof.get('durationMs'), int) and proof['durationMs'] > 0
                         and abs(proof['durationMs'] - seconds * 1000) <= 1000)
    all_chunks_cached = valid_audio_proof and all(
        cached_chunk(work / f'chunk-{start}-{min(proof["durationMs"], start + 300000)}.vtt',
                     job['videoSha256'], start, min(proof['durationMs'], start + 300000), model, profile)
        for start in range(0, proof['durationMs'], 300000))
    if not all_chunks_cached and not (audio.is_file() and valid_audio_proof and proof['sha256'] == digest(audio)):
        url = subprocess.check_output(store.base + ['s3', 'presign', 's3://' + store.bucket + '/' + remote['key'],
                                                    '--expires-in', '3600'], stderr=subprocess.DEVNULL, text=True).strip()
        part = work / 'audio.part.wav'
        channel_args = [] if selection is None else ['-map','0:a:0','-af',f'pan=mono|c0=c{channel},volume={gain}']
        result = command(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', url, '-t', str(seconds),
                          '-vn', *channel_args, '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', str(part)], deadline, 600)
        del url
        if result.returncode:
            raise ValueError('AUDIO_EXTRACTION_FAILED')
        part.replace(audio)
        probe = command(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(audio)], deadline, 30)
        if probe.returncode:
            raise ValueError('AUDIO_PROBE_FAILED')
        duration_ms = round(float(json.loads(probe.stdout)['format']['duration']) * 1000)
        if abs(duration_ms - seconds * 1000) > 1000:
            raise ValueError('AUDIO_DURATION_MISMATCH')
        proof = {'videoSha256': job['videoSha256'], 'sha256': digest(audio), 'durationMs': duration_ms}
        if selection is not None:
            proof['nativeChannel'] = selection
        atomic(work / 'audio.json', proof)
    duration_ms = proof['durationMs']
    env = {**clean_env(), 'HF_HUB_OFFLINE': '1', 'OMP_NUM_THREADS': '2'}
    chunks = []
    progress(stage='transcription')
    for start in range(0, duration_ms, 300000):
        resource_reserve(state, seconds)
        end = min(duration_ms, start + 300000)
        vtt = work / f'chunk-{start}-{end}.vtt'
        if not cached_chunk(vtt, job['videoSha256'], start, end, model, profile):
            sample = Path('/srv/study-course-asr-state/sample-600-900.vtt')
            if profile == 'legacy' and start == 600000 and end == 900000 and cached_chunk(sample, job['videoSha256'], start, end, model):
                shutil.copyfile(sample, vtt)
                shutil.copyfile(sample.with_suffix('.vtt.provenance.json'), vtt.with_suffix('.vtt.provenance.json'))
            else:
                clip = work / f'chunk-{start}-{end}.wav'
                result = command(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-ss', str(start / 1000), '-i', str(audio),
                                  '-t', str((end - start) / 1000), '-c:a', 'pcm_s16le', str(clip)], deadline, 60, env)
                if result.returncode:
                    raise ValueError('AUDIO_CHUNK_FAILED')
                timing_args = [] if profile == 'legacy' else ['--timing-profile', profile]
                result = command([str(asr_tool / 'venv/bin/python'), str(asr_tool / 'transcribe.py'), str(clip),
                                  '--model-path', str(model_path), '--source-video-sha256', job['videoSha256'],
                                  '--clip-start-ms', str(start), '--clip-end-ms', str(end), '--output', str(vtt),
                                  '--language', 'en', '--threads', '2'] + timing_args, deadline, 900, env)
                if result.returncode:
                    if b'WORD_TIMING_REVIEW_REQUIRED' in result.stderr:
                        raise ValueError('WORD_TIMING_REVIEW_REQUIRED')
                    if b'No speech detected; original video remains preserved' not in result.stderr:
                        raise ValueError('ASR_CHUNK_FAILED')
                    vtt.write_text('WEBVTT\n\n', encoding='utf-8')
                    silence_proof = {'schemaVersion': 1, 'method': 'local-asr',
                           'model': model['repository'], 'modelRevision': model['revision'], 'modelSha256': model['sha256'],
                           'sourceVideoSha256': job['videoSha256'], 'sourceAudioSha256': digest(clip),
                           'subtitleSha256': digest(vtt), 'computeType': 'int8', 'language': 'en',
                           'clipStartMs': start, 'clipEndMs': end, 'timestampBasis': 'clip-relative', 'silence': True}
                    if profile == WORD_TIMING_PROFILE:
                        words_path = vtt.with_suffix('.vtt.words.json')
                        atomic(words_path, {'schemaVersion': 1, 'timingProfile': profile,
                               'sourceVideoSha256': job['videoSha256'], 'sourceAudioSha256': digest(clip),
                               'clipStartMs': start, 'clipEndMs': end, 'timestampBasis': 'clip-relative',
                               'words': [], 'cues': []})
                        silence_proof.update(timingProfile=profile, timingConfig=WORD_TIMING_CONFIG,
                                             wordEvidenceSha256=digest(words_path))
                    atomic(vtt.with_suffix('.vtt.provenance.json'), silence_proof)
        chunks.append((vtt, start, end))
        progress(stage='transcription', completedChunks=len(chunks), englishCoveredMs=end)
    inputs = translation_input_directory(work)
    english = inputs / 'source.vtt'
    try:
        count = merge_chunks(chunks, english, duration_ms)
    except ValueError as error:
        # Older website builds display unrecognised queue states as due work.
        if str(error) == 'NO_SPEECH_DETECTED' and profile == WORD_TIMING_PROFILE and any(
                read_json(path.with_suffix('.vtt.words.json'), {}).get('alignmentReviews')
                for path, _, _ in chunks):
            raise ValueError('SUBTITLE_NO_RELIABLE_INTERVAL') from error
        if str(error) != 'NO_SPEECH_DETECTED' or os.environ.get('COURSE_VIDEO_VERIFIED_QUIET_OUTCOME') != '1':
            raise
        try:
            check = verify_quiet_source(store, remote, audio, duration_ms, deadline)
        except (TimeBound, subprocess.SubprocessError, OSError, ValueError):
            check = None  # Missing source evidence keeps the initial ASR outcome in review.
        if check is None:
            raise
        atomic(work / 'source-quiet-audio.json', {'schemaVersion': 1, 'method': 'native-channel-full-length-v1',
               'sourceVideoSha256': job['videoSha256'], 'sourceAudioSha256': proof['sha256'],
               'modelRevision': model['revision'], 'emptyChunks': len(chunks), 'checkedAt': stamp(), **check})
        raise VerifiedQuietAudio(check['reasonCode']) from error
    provenance = {'schemaVersion': 1, 'method': 'local-asr', 'model': model['repository'],
                  'modelRevision': model['revision'], 'modelSha256': model['sha256'], 'computeType': 'int8',
                  'language': 'en', 'sourceVideoSha256': job['videoSha256'], 'sourceAudioSha256': proof['sha256'],
                  'subtitleSha256': digest(english), 'clipStartMs': 0, 'clipEndMs': duration_ms,
                  'timestampBasis': 'source-absolute', 'cues': count}
    if profile == WORD_TIMING_PROFILE:
        provenance.update(timingProfile=profile, timingConfig=WORD_TIMING_CONFIG,
                          wordEvidenceSha256=merge_word_evidence(chunks, english.with_suffix('.vtt.words.json'),
                                                                duration_ms, job['videoSha256'], proof['sha256']))
    atomic(english.with_suffix('.vtt.provenance.json'), provenance)
    translate_source(job, work, profile, entry, seconds, published, deadline, progress)


def translate_source(job, work, profile, entry, seconds, published, deadline, progress):
    inputs = work / 'translation-input'
    english = inputs / 'source.vtt'
    output = work / 'translation-output'
    output.mkdir(exist_ok=True, mode=0o750)
    if os.geteuid() == 0:
        os.chown(inputs, 0, 1000)
        os.chown(output, 1000, 1000)
        for path in inputs.iterdir():
            os.chown(path, 0, 1000)
            path.chmod(0o640)
    image = os.environ.get('COURSE_VIDEO_APP_IMAGE')
    if not image:
        raise ValueError('SUBTITLE_APP_IMAGE_REQUIRED')
    base = ['docker', 'run', '--rm', '--read-only', '--user', '1000:1000', '--cap-drop', 'ALL',
            '--security-opt', 'no-new-privileges', '--memory', '512m', '--cpus', '1', '--tmpfs', '/tmp:rw,nosuid,size=32m',
            '--env-file', '/srv/study/runtime.env', '-e', 'NODE_ENV=production', '-e', 'CLOUD_MODE=true',
            '-e', 'DATABASE_URL=file:/app/data/course-radar-v2.db', '-e', 'SERVICE_VAULT_DIR=/app/data/private',
            '-v', '/srv/study/data:/app/data', '-v', str(inputs) + ':/input:ro', '-v', str(output) + ':/output', image,
            'node', '--experimental-strip-types', '/app/scripts/recording-subtitles.ts', '--input', '/input/source.vtt',
            '--provenance', '/input/source.vtt.provenance.json', '--output-dir', '/output', '--video-sha256', job['videoSha256'],
             '--source-method', 'local-asr', '--duration-seconds', str(seconds), '--budget-mode', 'runtime',
             '--course-title', str(entry.get('title') or '')[:256]]
    for calls, usd in [('0', '0'), ('30', '1')]:
        ledger_path = output / (job['videoSha256'] + '.translation-ledger.json')
        previous_calls = len(read_json(ledger_path, {'calls': []})['calls'])
        progress(stage='publish_english' if calls == '0' else 'translation')
        container = 'study-subtitle-' + uuid.uuid4().hex
        command_args = base[:3] + ['--name', container] + base[3:] + ['--max-calls', calls, '--max-usd', usd]
        try:
            result = command(command_args, deadline, 600, clean_env())
        except TimeBound:
            # Only this invocation's generated container name; never stop the application's real worker.
            subprocess.run(['docker', 'rm', '-f', container], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=20, env=clean_env())
            raise
        # Even if translation hits the normal budget, expose the complete English result.
        candidate = output / (job['videoSha256'] + '.json')
        if candidate.is_file():
            publish_bundle(candidate, published, job['videoSha256'], job.get('replacePublishedHash'))
            # Once the full English text/provenance is durable, raw derived WAVs
            # are rebuildable and would otherwise exhaust the small server disk.
            remove_derived_audio(work)
        if result.returncode:
            if calls == '0' and b'EACCES' in result.stderr:
                raise ValueError('SUBTITLE_INPUT_UNREADABLE')
            translation_exit(result, read_json(ledger_path, {}), digest(english), previous_calls, profile)


def publish_bundle(candidate, published, video_sha, replace_hash=None):
    if not SHA.fullmatch(video_sha):
        raise ValueError('GENERATED_BUNDLE_MISMATCH')
    if os.name != 'posix':
        return publish_locked(candidate, published, video_sha, replace_hash)
    import fcntl
    locks = published / '.publish-locks'
    locks.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (locks / video_sha).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return publish_locked(candidate, published, video_sha, replace_hash)


def publish_locked(candidate, published, video_sha, replace_hash):
    bundle = read_json(candidate)
    if bundle.get('videoSha256') != video_sha or not bundle.get('cues'):
        raise ValueError('GENERATED_BUNDLE_MISMATCH')
    incoming_profile = (bundle.get('source', {}).get('asr') or {}).get('timingProfile')
    if incoming_profile == WORD_TIMING_PROFILE:
        excluded, problems = quarantine_cues(bundle['cues'])
        if problems:
            atomic(candidate.with_suffix('.quality-review.json'),
                   {'videoSha256': video_sha, 'sourceHash': bundle['source']['subtitleSha256'],
                    'candidateSha256': digest(candidate), 'excludedIndices': sorted(excluded), 'issues': problems}, 1000)
            bundle['cues'] = [cue for i, cue in enumerate(bundle['cues']) if i not in excluded]
            if not bundle['cues']:
                raise ValueError('SUBTITLE_CONTENT_REVIEW_REQUIRED')
    published.mkdir(parents=True, exist_ok=True, mode=0o750)
    published.chmod(0o750)
    target = published / (video_sha + '.json')
    current = read_json(target) if target.is_file() else None
    if current == bundle:
        return
    if replace_hash and (current is None or digest(target) != replace_hash):
        raise ValueError('PUBLISHED_SOURCE_REVIEW')
    if current is not None:
        current_source = current.get('source', {})
        incoming_source = bundle.get('source', {})
        if (current.get('translation') or {}).get('promptVersion') == 'subtitle-zh-v1' and incoming_profile == WORD_TIMING_PROFILE:
            if not all(isinstance(c.get('zh'), str) and c['zh'].strip() for c in bundle['cues']):
                return
            if ((bundle.get('translation') or {}).get('promptVersion') != 'subtitle-zh-v2'
                    or incoming_source.get('clipStartMs') != 0
                    or incoming_source.get('clipEndMs', 0) < current_source.get('clipEndMs', 0) - 1000):
                raise ValueError('SUBTITLE_REPLACEMENT_INCOMPLETE')
        # A replacement translation grows in its private checkpoint. Keep serving
        # the previous full bilingual track until its replacement is also bilingual.
        if (current.get('videoSha256') == video_sha and current_source.get('clipStartMs') == 0
                and current_source.get('clipEndMs', -1) >= incoming_source.get('clipEndMs', 0)
                and current.get('cues') and all(c.get('zh') for c in current['cues'])
                and not all(c.get('zh') for c in bundle['cues'])):
            return
        history = published / 'history'
        history.mkdir(exist_ok=True, mode=0o700)
        original_hash = digest(target)
        old = history / (video_sha + '-' + original_hash + '.json')
        if old.exists() and digest(old) != original_hash:
            raise ValueError('SUBTITLE_HISTORY_MISMATCH')
        if not old.exists():
            # Publish the immutable history entry only after every byte is durable.
            with tempfile.NamedTemporaryFile(dir=history, delete=False) as copy, target.open('rb') as original:
                shutil.copyfileobj(original, copy)
                copy.flush()
                os.fsync(copy.fileno())
            Path(copy.name).replace(old)
    atomic(target, bundle, 1000)
    if os.geteuid() == 0:
        os.chown(published, 0, 1000)


def quarantine_cues(cues):
    issues = []
    excluded = set()
    remaining = []
    for i, cue in enumerate(cues):
        text = ' '.join(cue['en'].casefold().split())
        if all(ch.isspace() or unicodedata.category(ch).startswith('P') for ch in text):
            excluded.add(i)
            issues.append({'reason': 'punctuation_only', 'index': i, 'startMs': cue['startMs']})
        else:
            remaining.append((i, text))
    while remaining:
        removed = set()
        for _, group in itertools.groupby(remaining, key=lambda item: item[1]):
            indices = [item[0] for item in group]
            if len(indices) >= 3:
                removed.update(indices)
                issues.append({'reason': 'repeated_caption', 'index': indices[0], 'endIndex': indices[-1],
                               'startMs': cues[indices[0]]['startMs']})
        if not removed:
            break
        excluded.update(removed)
        remaining = [item for item in remaining if item[0] not in removed]
    return excluded, issues


def caption_review(cues):
    return quarantine_cues(cues)[1]


def translation_input_directory(work):
    inputs = work / 'translation-input'
    inputs.mkdir(exist_ok=True, mode=0o750)
    inputs.chmod(0o750)  # The root service's umask must not remove the container's group access.
    return inputs


def run_batch(root, jobs, state, published, max_seconds, slots):
    with ThreadPoolExecutor(max_workers=slots) as executor:
        futures = [executor.submit(run_job, root, job, state, published, max_seconds) for job in jobs]
        return [future.result() for future in futures]


def wake_after_budget(root, outcomes):
    if 'budget' not in outcomes or 'resource' in outcomes:
        return
    with queue_lock(root):
        queue = read_json(root / 'subtitle-queue.json', {'jobs': []})
        for row in queue['jobs']:
            if row.get('state') != 'pending':
                continue
            try:
                eligible = not row.get('notBefore') or datetime.fromisoformat(row['notBefore'].replace('Z', '+00:00')) <= datetime.now(timezone.utc)
            except (ValueError, TypeError, AttributeError):
                eligible = False
            if eligible:
                (root / 'subtitle-pending').touch(mode=0o600)
                break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--max-seconds', type=int, default=1800)
    parser.add_argument('--workers', type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    if not 60 <= args.max_seconds <= 1800:
        parser.error('max-seconds must be 60..1800')
    root = Path(os.environ.get('COURSE_VIDEO_CONTROL_DIR', '/srv/study-course-video-control'))
    state = Path('/srv/study-course-asr-state/bilingual')
    published = Path(os.environ.get('COURSE_VIDEO_SUBTITLE_DIR', '/srv/study/data/recording-subtitles'))
    if not root.is_dir():
        raise SystemExit('Install the host control directories first')
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    import fcntl
    with (root / 'subtitle-worker.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        with queue_lock(root):
            queue = read_json(root / 'subtitle-queue.json', {'schemaVersion': 1, 'jobs': []})
            slots = parallel_capacity(args.workers)
            jobs = []
            for _ in range(slots):
                job = claim_job(queue)
                if job is not None:
                    jobs.append(job)
            atomic(root / 'subtitle-queue.json', queue, 1000)
            atomic(root / 'subtitle-capacity.json', {'configured': args.workers, 'admitted': slots,
                                                   'startedAt': stamp()}, 1000)
            (root / 'subtitle-pending').unlink(missing_ok=True)
        if not jobs:
            return
        outcomes = run_batch(root, jobs, state, published, args.max_seconds, slots)
        # A translation deferral must not stop unrelated English transcriptions.
        wake_after_budget(root, outcomes)


def run_job(root, job, state, published, max_seconds):
    try:
        process_job(job, state, published, time.monotonic() + max_seconds,
                    lambda **values: update_progress(root, job, **values))
        update_job(root, job, 'completed', 'SUBTITLES_COMPLETED', 1000)
        return 'complete'
    except TimeBound:
        update_job(root, job, 'pending', 'SUBTITLE_RESOURCE_BOUND', 1000)
        return 'time'
    except RunBound:
        update_job(root, job, 'pending', 'SUBTITLE_RUN_BOUND', 1000)
        return 'run-bound'
    except TransportDeferred:
        update_job(root, job, 'pending', 'SUBTITLE_TRANSPORT_WAIT', 1000, wake=False,
                   not_before=(datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat())
        return 'budget'  # Let other eligible jobs run while this recording cools down.
    except VerifiedQuietAudio as error:
        update_job(root, job, 'no_speech', str(error), 1000)
        return 'no-speech'
    except ResourceBound:
        # Do not create a PathExists spin while memory/disk reserve remains low.
        # The next daily/manual sync wakes the queue after its notBefore time.
        update_job(root, job, 'pending', 'SUBTITLE_RESOURCE_RESERVE', 1000, wake=False)
        return 'resource'
    except BudgetDeferred as error:
        update_job(root, job, 'pending', 'SUBTITLE_BUDGET_DEFERRED', 1000,
                   wake=False, not_before=error.retry_at)
        return 'budget'
    except Exception as error:
        code = str(error) if re.fullmatch('[A-Z_]{3,80}', str(error)) else 'SUBTITLE_JOB_FAILED'
        update_job(root, job, 'failed', code, 1000)
        return 'failed'


if __name__ == '__main__':
    main()
