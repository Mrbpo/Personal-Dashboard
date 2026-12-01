"""Resume the frozen v1 library after foreground work, one verified track per invocation."""
import argparse
import importlib.util
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location('worker', Path(__file__).with_name('subtitle-worker.py'))
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)


def prompt(bundle):
    return (bundle.get('translation') or {}).get('promptVersion')


def inventory(published):
    rows = []
    for path in sorted(published.glob('*.json')):
        if not w.SHA.fullmatch(path.stem):
            continue
        bundle = w.read_json(path)
        if bundle.get('videoSha256') == path.stem and prompt(bundle) == 'subtitle-zh-v1':
            rows.append({'sha': path.stem, 'publishedHash': w.digest(path), 'state': 'waiting'})
    return {'createdAt': w.stamp(), 'tracks': rows}


def check_foreground(control):
    jobs = w.read_json(control/'subtitle-queue.json')['jobs']
    if any(j.get('state') in ('pending', 'running') for j in jobs) or w.memory_available() < 3 * 1024**3:
        raise w.ResourceBound()
    return {j['videoSha256']: j for j in jobs}


EMPTY_TRACKS = {'4148fb5b', '40d1a91a', '1f2e2bd8', 'af3039fe', 'c7771b25', '4aea5a3b'}


def empty_asr_proof(state, sha, duration):
    for audio in sorted((state/sha).glob('*/audio.json')):
        proof = w.read_json(audio)
        ms = proof.get('durationMs', 0)
        if proof.get('videoSha256') != sha or not ms or abs(ms-duration) > 1000:
            continue
        for start in range(0, ms, 300000):
            end = min(ms, start+300000)
            vtt = audio.parent/f'chunk-{start}-{end}.vtt'
            meta = w.read_json(vtt.with_suffix('.vtt.provenance.json'), {})
            if (meta.get('sourceVideoSha256') != sha or meta.get('clipStartMs') != start
                    or meta.get('clipEndMs') != end or meta.get('silence') is not True
                    or not vtt.is_file() or vtt.read_text().strip() != 'WEBVTT' or meta.get('subtitleSha256') != w.digest(vtt)):
                break
        else:
            return {'modelRevision': audio.parent.name, 'sourceAudioSha256': proof['sha256'],
                    'emptyChunks': (ms+299999)//300000}
    return None


def reconcile_quiet(control, state, receipts):
    speech = {}
    jobs = w.read_json(control/'subtitle-queue.json')['jobs']
    for job in jobs:
        sha = job['videoSha256']
        if sha[:8] not in EMPTY_TRACKS or not w.SHA.fullmatch(sha) or job.get('reasonCode') != 'NO_SPEECH_DETECTED':
            continue
        path = receipts/f'{sha}-0.json'
        record = w.read_json(path, {})
        channels = record.get('channels', [])
        if (record.get('outcome') not in ('no_voice_detected','speech_candidate') or record.get('videoSha256') != sha
                or record.get('method') != 'native-channel-silero-v1' or record.get('startMs') != 0
                or record.get('sampleRate') != 16000 or abs(record['samplesPerChannel']/16-record['endMs']) > 1000
                or not channels):
            continue
        review_path = receipts.parent/'islands'/path.name
        review = w.read_json(review_path, {})
        checked = (review.get('receiptSha256') == w.digest(path) and review.get('videoSha256') == sha
                   and review.get('method') == 'native-channel-local-asr-v1')
        if checked and review.get('outcome') == 'speech_supported':
            matches = [i for i in review['channels'] if type(i) is int and 0 <= i < len(channels) and channels[i]['peak']>0]
            if matches:
                channel = max(matches,key=lambda i: channels[i]['peak'])
                speech[sha] = {'index':channel,'gain':max(1,min(100,.9/channels[channel]['peak'])),
                               'proofSha256':w.digest(review_path)}
            continue
        if any(not 0 <= c['peak'] <= .016 for c in channels):
            continue
        if any(c['speechWindows'] for c in channels) and not (checked and review.get('outcome') == 'noise_supported'):
            continue
        proof = empty_asr_proof(state, sha, record['endMs'])
        if not proof:
            continue
        with w.queue_lock(control):
            queue = w.read_json(control/'subtitle-queue.json')
            current = next(j for j in queue['jobs'] if j['videoSha256'] == sha)
            if current.get('state') != 'failed' or current.get('reasonCode') != 'NO_SPEECH_DETECTED':
                continue
            current.update(state='no_speech', reasonCode='SUBTITLE_SOURCE_NEAR_SILENT', updatedAt=w.stamp(),
                           quietVerification={**proof, 'method': record['method'], 'receiptSha256': w.digest(path),
                                              'receipt': str(path), 'previousReason': 'NO_SPEECH_DETECTED'})
            if checked:
                current['quietVerification']['islandReviewSha256'] = w.digest(review_path)
            w.atomic(control/'subtitle-queue.json', queue, 1000)
    return speech


def migrate(row, queue, control, published, state):
    sha = row['sha']
    job = queue.get(sha, {})
    path = published/(sha+'.json')
    existing = w.read_json(path, {})
    history = published/'history'/(sha+'-'+row['publishedHash']+'.json')
    if (prompt(existing) == 'subtitle-zh-v2' and existing.get('cues') and all(c.get('zh') for c in existing['cues'])
            and history.is_file() and w.digest(history) == row['publishedHash']):
        row['state'] = 'completed'
        return
    native = row.get('nativeChannel')
    if native and (job.get('state') != 'failed' or job.get('reasonCode') != 'NO_SPEECH_DETECTED'):
        raise ValueError('SOURCE_JOB_CHANGED')
    if not native and (job.get('state') != 'completed' or not path.is_file() or w.digest(path) != row['publishedHash']):
        raise ValueError('PUBLISHED_SOURCE_REVIEW')
    # Retain the original queue and ledger. Reuse verified v2 chunks on bounded retries.
    selected = {key: job[key] for key in ('videoSha256','courseId','entryId')}
    if native:
        selected['nativeChannel'] = native
    else:
        selected['replacePublishedHash'] = row['publishedHash']
    def checkpoint(**progress):
        check_foreground(control)
        row['stage'] = progress.get('stage')
    private_state = state.with_name('bilingual-migration')
    private_state.mkdir(exist_ok=True, mode=0o700)
    w.process_job(selected, private_state, published, time.monotonic()+1750, checkpoint)
    current = w.read_json(path, {})
    if (prompt(current) != 'subtitle-zh-v2' or not current.get('cues') or not all(c.get('zh') for c in current['cues'])
            or (not native and (not history.is_file() or w.digest(history) != row['publishedHash']))):
        raise ValueError('MIGRATION_PUBLICATION_UNVERIFIED')
    if native:
        with w.queue_lock(control):
            primary = w.read_json(control/'subtitle-queue.json')
            current_job = next(j for j in primary['jobs'] if j['videoSha256'] == sha)
            if current_job.get('state') == 'failed' and current_job.get('reasonCode') == 'NO_SPEECH_DETECTED':
                current_job.update(state='completed',reasonCode='SUBTITLES_COMPLETED',updatedAt=w.stamp(),nativeRecovery=native)
                w.atomic(control/'subtitle-queue.json',primary,1000)
    row['state'] = 'completed'


def main():
    import fcntl
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--inventory-only', action='store_true')
    args = ap.parse_args()
    control = Path(os.environ.get('COURSE_VIDEO_CONTROL_DIR','/srv/study-course-video-control'))
    published = Path(os.environ.get('COURSE_VIDEO_SUBTITLE_DIR','/srv/study/data/recording-subtitles'))
    state = Path('/srv/study-course-asr-state/bilingual')
    path = control/'subtitle-v1-migration.json'
    with (control/'subtitle-v1-migration.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        campaign = w.read_json(path)
        if campaign is None:
            campaign = inventory(published)
            w.atomic(path, campaign)
        if args.inventory_only:
            print('Frozen tracks:', len(campaign['tracks']))
            return
        if w.timing_profile() != w.WORD_TIMING_PROFILE:
            raise ValueError('WORD_TIMING_PROFILE_REQUIRED')
        supported = reconcile_quiet(control, state, Path('/srv/study-subtitle-quality-315/receipts'))
        repairs = campaign.setdefault('channelRepairs', {})
        for sha, selection in supported.items():
            repairs.setdefault(sha, {'sha':sha,'nativeChannel':selection,'state':'waiting','publishedHash':''})
        try:
            queue = check_foreground(control)
        except w.ResourceBound:
            return
        for row in [*repairs.values(), *campaign['tracks']]:
            if row['state'] != 'waiting':
                continue
            if row.get('retryAt') and datetime.fromisoformat(row['retryAt']) > datetime.now(timezone.utc):
                return  # Shared runtime budget, never try the next track to bypass it.
            try:
                migrate(row, queue, control, published, state)
            except (w.ResourceBound, w.RunBound, w.TimeBound):
                pass
            except w.BudgetDeferred as error:
                row['retryAt'] = error.retry_at
            except w.TransportDeferred:
                row['retryAt'] = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
            except Exception as error:
                code = str(error)
                row.update(state='review', reason=code if re.fullmatch('[A-Z_]{3,80}', code) else type(error).__name__)
            row['updatedAt'] = w.stamp()
            w.atomic(path, campaign)
            break


if __name__ == '__main__':
    main()
