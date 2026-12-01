import importlib.util
import json
import tempfile
import unittest
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import nullcontext

spec = importlib.util.spec_from_file_location('subtitle_worker', Path(__file__).with_name('subtitle-worker.py'))
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


class SubtitleWorkerTests(unittest.TestCase):
    def test_bad_cues_only_hold_local_ranges_and_keep_stable_private_indices(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sha = 'c'*64
            candidate = root/'candidate.json'
            cues = [{'en':text,'zh':None,'startMs':i*1000} for i,text in enumerate(['Before','.', 'Again','Again','Again','After'])]
            data = {'videoSha256':sha,'source':{'asr':{'timingProfile':'word-pause-v2'},'subtitleSha256':'b'*64},'cues':cues}
            candidate.write_text(json.dumps(data))
            with patch.object(worker.os,'geteuid',return_value=1000,create=True):
                worker.publish_bundle(candidate,root/'published',sha)
            self.assertEqual(worker.read_json(candidate),data)
            self.assertEqual(worker.read_json(candidate.with_suffix('.quality-review.json'))['excludedIndices'],[1,2,3,4])
            self.assertEqual(worker.read_json(root/'published'/(sha+'.json'))['cues'],[cues[0],cues[5]])

    def test_migration_keeps_legacy_even_if_new_duration_is_slightly_longer(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sha = 'a' * 64
            old = {'videoSha256': sha, 'source': {'clipStartMs': 0, 'clipEndMs': 9999},
                   'translation': {'promptVersion': 'subtitle-zh-v1'}, 'cues': [{'en': 'One.', 'zh': '一'}]}
            target = root / (sha+'.json')
            target.write_text(json.dumps(old))
            candidate = root / 'input.json'
            newer = {**old, 'source': {'clipStartMs': 0, 'clipEndMs': 10000, 'asr': {'timingProfile': 'word-pause-v2'}},
                     'translation': None, 'cues': [{'en': 'One.', 'zh': None, 'startMs': 0}]}
            candidate.write_text(json.dumps(newer))
            worker.publish_bundle(candidate, root, sha)
            self.assertEqual(worker.read_json(target), old)
            newer['translation'] = {'promptVersion': 'subtitle-zh-v2'}
            newer['cues'][0]['zh'] = '一'
            candidate.write_text(json.dumps(newer))
            with patch.object(worker.os, 'geteuid', return_value=1000, create=True):
                worker.publish_bundle(candidate, root, sha)
            self.assertEqual(worker.read_json(target), newer)
            self.assertEqual(worker.read_json(next((root/'history').iterdir())), old)

    def test_punctuation_and_final_repetition_require_review(self):
        self.assertEqual(worker.caption_review([{'en':'∑','startMs':0}]), [])
        cues = [{'en': en, 'startMs': i * 1000} for i, en in enumerate(['.', 'Hello', 'hello', 'Hello'])]
        self.assertEqual([(r['index'], r['reason']) for r in worker.caption_review(cues)],
                         [(0,'punctuation_only'), (1,'repeated_caption')])

    def test_new_english_keeps_prior_full_bilingual_subtitles_available(self):
        with tempfile.TemporaryDirectory() as directory:
            published = Path(directory)
            sha = 'c' * 64
            target = published / (sha + '.json')
            candidate = published / 'candidate.json'
            source = {'clipStartMs': 0, 'clipEndMs': 10000}
            old = {'videoSha256': sha, 'source': source, 'cues': [{'en': 'original', 'zh': '原文'}]}
            target.write_text(json.dumps(old))
            candidate.write_text(json.dumps({**old, 'cues': [{'en': 'realigned', 'zh': None}]}))
            worker.publish_bundle(candidate, published, sha)
            self.assertEqual(json.loads(target.read_text()), old)

    def test_completed_translation_batch_gives_the_next_lecture_a_turn(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = {'state': 'running', 'videoSha256': 'a' * 64, 'progress': {'translated': 30}}
            second = {'state': 'pending', 'videoSha256': 'b' * 64}
            path = root / 'subtitle-queue.json'
            path.write_text(json.dumps({'jobs': [first, second]}))
            with patch.object(worker, 'queue_lock', side_effect=lambda *_: nullcontext()):
                worker.update_job(root, first, 'pending', 'SUBTITLE_RUN_BOUND', None)
            waiting, yielded = json.loads(path.read_text())['jobs']
            self.assertEqual(waiting, second)
            self.assertEqual(yielded['progress'], first['progress'])
            self.assertEqual(yielded['state'], 'pending')

    def test_native_audio_proof_requires_every_channel_and_full_duration(self):
        def stats(peaks, occupancy, frames=48000):
            lines = [f'[astats@raw @ 0] Peak level dB: {level}' for level in peaks]
            lines += [f'[astats@raw @ 0] Number of samples: {frames}']
            lines += [f'[astats@occupancy @ 0] RMS level dB: {level}' for level in occupancy]
            return worker.quiet_audio_measurements('\n'.join(lines), 2, 16000, 3000)
        self.assertEqual(stats(['-inf']*2, ['-inf']*2)['reasonCode'], 'SUBTITLE_SOURCE_SILENT')
        self.assertEqual(stats([-68,-68], [-40,-40])['reasonCode'], 'SUBTITLE_SOURCE_NEAR_SILENT')
        self.assertIsNone(stats([-74,-74], [0,0]))  # Continuous quiet speech remains reviewable.
        self.assertIsNone(stats(['-inf',-15], ['-inf',-4]))
        self.assertIsNone(stats([-15,-15], [-4,-4]))  # Opposing stereo signals can cancel in the ASR downmix.
        self.assertIsNone(stats(['-inf']*2, ['-inf']*2, 4000))
        self.assertIsNone(stats(['-inf'], ['-inf']))

    def test_word_timing_review_is_visible_and_does_not_auto_requeue(self):
        with patch.object(worker, 'process_job', side_effect=ValueError('WORD_TIMING_REVIEW_REQUIRED')), \
                patch.object(worker, 'update_job') as update:
            outcome = worker.run_job(Path('.'), {'videoSha256': 'a' * 64}, Path('.'), Path('.'), 60)
        self.assertEqual(outcome, 'failed')
        self.assertEqual(update.call_args.args[2:4], ('failed', 'WORD_TIMING_REVIEW_REQUIRED'))

    def test_budget_wait_does_not_stall_other_ready_english_jobs_or_spin_on_global_resource_shortage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
            delayed = {'state': 'pending', 'notBefore': future}
            ready = {'state': 'pending'}
            with patch.object(worker, 'queue_lock', side_effect=lambda *_: nullcontext()):
                (root / 'subtitle-queue.json').write_text(json.dumps({'jobs': [delayed, ready]}))
                worker.wake_after_budget(root, ['budget'])
                self.assertTrue((root / 'subtitle-pending').exists())
                (root / 'subtitle-pending').unlink()
                worker.wake_after_budget(root, ['budget', 'resource'])
                self.assertFalse((root / 'subtitle-pending').exists())
                (root / 'subtitle-queue.json').write_text(json.dumps({'jobs': [delayed]}))
                worker.wake_after_budget(root, ['budget'])
                self.assertFalse((root / 'subtitle-pending').exists())

    def test_parallel_capacity_reserves_headroom_and_caps_at_two(self):
        self.assertEqual(worker.parallel_capacity(2, 4 * 1024**3, 4), 2)
        self.assertEqual(worker.parallel_capacity(2, 4 * 1024**3 - 1, 4), 1)
        self.assertEqual(worker.parallel_capacity(2, 8 * 1024**3, 2), 1)
        self.assertEqual(worker.parallel_capacity(1, 8 * 1024**3, 8), 1)
        with self.assertRaises(ValueError):
            worker.parallel_capacity(3, 8 * 1024**3, 8)

    def test_two_jobs_overlap_and_one_failure_does_not_cancel_the_other(self):
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        counts = {'active': 0, 'maximum': 0}
        def process(job, *_):
            with lock:
                counts['active'] += 1
                counts['maximum'] = max(counts['maximum'], counts['active'])
            try:
                barrier.wait(timeout=3)
                if job['videoSha256'] == 'a' * 64:
                    raise ValueError('SAMPLE_FAILURE')
            finally:
                with lock:
                    counts['active'] -= 1
        jobs = [{'videoSha256': value * 64} for value in 'ab']
        with patch.object(worker, 'process_job', side_effect=process), patch.object(worker, 'update_job') as update:
            worker.run_batch(Path('.'), jobs, Path('.'), Path('.'), 60, 2)
        self.assertEqual(counts['maximum'], 2)
        outcomes = {call.args[1]['videoSha256']: call.args[2] for call in update.call_args_list}
        self.assertEqual(outcomes, {'a' * 64: 'failed', 'b' * 64: 'completed'})

    @unittest.skipUnless(os.name == 'posix', 'requires POSIX umask')
    def test_translation_input_is_group_readable_under_root_service_umask(self):
        with tempfile.TemporaryDirectory() as directory:
            previous = os.umask(0o077)
            try:
                path = worker.translation_input_directory(Path(directory))
            finally:
                os.umask(previous)
            self.assertEqual(path.stat().st_mode & 0o777, 0o750)

    def test_resource_admission_uses_bounded_audio_scratch_not_fixed_video_space(self):
        required = worker.scratch_reserve_bytes(3600)
        self.assertGreater(required, 3 * 1024**3)
        self.assertLess(worker.scratch_reserve_bytes(21600), 6 * 1024**3)
        with patch.object(worker.Path, 'read_text', return_value='MemAvailable: 4194304 kB\n'), \
                patch.object(worker.shutil, 'disk_usage', return_value=SimpleNamespace(free=12 * 1024**3)):
            worker.resource_reserve(Path('.'), 3600)
            with patch.object(worker.shutil, 'disk_usage', return_value=SimpleNamespace(free=required - 1)):
                with self.assertRaises(worker.ResourceBound):
                    worker.resource_reserve(Path('.'), 3600)
            with patch.object(worker.Path, 'read_text', return_value='MemAvailable: 1048576 kB\n'):
                with self.assertRaises(worker.ResourceBound):
                    worker.resource_reserve(Path('.'), 3600)
        for duration in (True, 0, -1, float('nan'), 21601):
            with self.assertRaises(ValueError):
                worker.scratch_reserve_bytes(duration)

    def test_budget_deferral_requires_proven_zero_charge_and_future_aware_timestamp(self):
        now = datetime.now(timezone.utc)
        future = (now + timedelta(days=1)).isoformat()
        ledger = {'sourceHash': 'a' * 64, 'calls': [{'state': 'rejected', 'charged': 0, 'retryAt': future}]}
        self.assertEqual(worker.budget_retry_at(ledger, 'a' * 64, now), future)
        self.assertIsNone(worker.budget_retry_at(ledger, 'b' * 64, now))
        for changes in ({'state': 'pending'}, {'state': 'settled'}, {'charged': 0.01}, {'charged': False},
                        {'retryAt': now.replace(tzinfo=None).isoformat()},
                        {'retryAt': (now - timedelta(seconds=1)).isoformat()}, {'retryAt': 'not-a-time'}):
            changed = {'sourceHash': 'a' * 64, 'calls': [{**ledger['calls'][0], **changes}]}
            self.assertIsNone(worker.budget_retry_at(changed, 'a' * 64, now))

    def test_claim_recovers_expired_lease_but_never_retries_failed_or_future_job(self):
        now = datetime.now(timezone.utc)
        base = {'videoSha256': 'a' * 64, 'courseId': '123', 'entryId': '0_test'}
        failed = {**base, 'state': 'failed', 'reasonCode': 'REVIEW_LEDGER'}
        delayed = {**base, 'state': 'pending', 'notBefore': (now + timedelta(minutes=5)).isoformat()}
        expired = {**base, 'videoSha256': 'b' * 64, 'state': 'running',
                   'leaseExpiresAt': (now - timedelta(seconds=1)).isoformat(), 'customMetadata': 'preserved'}
        selected = worker.claim_job({'jobs': [failed, delayed, expired]}, now)
        self.assertEqual(selected['videoSha256'], 'b' * 64)
        self.assertEqual(selected['customMetadata'], 'preserved')
        self.assertEqual(failed['state'], 'failed')
        self.assertEqual(delayed['state'], 'pending')

    def test_claim_recovers_null_and_timezone_missing_leases(self):
        now = datetime.now(timezone.utc)
        for lease in (None, now.replace(tzinfo=None).isoformat()):
            job = {'videoSha256': 'a' * 64, 'courseId': '123', 'entryId': '0_test',
                   'state': 'running', 'leaseExpiresAt': lease}
            selected = worker.claim_job({'jobs': [job]}, now)
            self.assertIsNotNone(selected)
            self.assertEqual(selected['state'], 'running')
            self.assertGreater(datetime.fromisoformat(selected['leaseExpiresAt']), now)

    def test_cached_chunk_requires_exact_version_window_model_and_real_vtt_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'sample.vtt'
            path.write_text('WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nOriginal text\n', encoding='utf-8')
            model = {'repository': 'pinned/model', 'revision': 'b' * 40, 'sha256': 'c' * 64}
            proof = {'sourceVideoSha256': 'a' * 64, 'subtitleSha256': worker.digest(path),
                     'model': model['repository'], 'modelRevision': model['revision'], 'modelSha256': model['sha256'],
                     'language': 'en', 'computeType': 'int8', 'timestampBasis': 'clip-relative',
                     'clipStartMs': 600000, 'clipEndMs': 900000, 'sourceAudioSha256': 'd' * 64}
            path.with_suffix('.vtt.provenance.json').write_text(json.dumps(proof), encoding='utf-8')
            self.assertTrue(worker.cached_chunk(path, 'a' * 64, 600000, 900000, model))
            self.assertFalse(worker.cached_chunk(path, 'a' * 64, 0, 300000, model))
            path.write_text('changed', encoding='utf-8')
            self.assertFalse(worker.cached_chunk(path, 'a' * 64, 600000, 900000, model))

    def test_word_profile_cache_is_separate_and_requires_bound_word_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = worker.asr_work_directory(root, 'a' * 64, 'b' * 40, 'legacy')
            word = worker.asr_work_directory(root, 'a' * 64, 'b' * 40, worker.WORD_TIMING_PROFILE)
            self.assertEqual(legacy, root / ('a' * 64) / ('b' * 40))
            self.assertEqual(word, legacy / worker.WORD_TIMING_PROFILE)
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(worker.timing_profile(), 'legacy')
            with patch.dict(os.environ, {'COURSE_VIDEO_SUBTITLE_TIMING_PROFILE': '../other'}):
                with self.assertRaises(ValueError):
                    worker.timing_profile()
            path = root / 'sample.vtt'
            path.write_text('WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nValue\n', encoding='utf-8')
            model = {'repository': 'pinned/model', 'revision': 'b' * 40, 'sha256': 'c' * 64}
            proof = {'sourceVideoSha256': 'a' * 64, 'subtitleSha256': worker.digest(path),
                     'model': model['repository'], 'modelRevision': model['revision'], 'modelSha256': model['sha256'],
                     'language': 'en', 'computeType': 'int8', 'timestampBasis': 'clip-relative',
                     'clipStartMs': 600000, 'clipEndMs': 900000, 'sourceAudioSha256': 'd' * 64}
            proof_path = path.with_suffix('.vtt.provenance.json')
            proof_path.write_text(json.dumps(proof), encoding='utf-8')
            self.assertFalse(worker.cached_chunk(path, 'a' * 64, 600000, 900000, model, worker.WORD_TIMING_PROFILE))
            evidence_path = path.with_suffix('.vtt.words.json')
            evidence = {'schemaVersion': 1, 'timingProfile': worker.WORD_TIMING_PROFILE,
                        'sourceVideoSha256': 'a' * 64, 'sourceAudioSha256': 'd' * 64,
                        'clipStartMs': 600000, 'clipEndMs': 900000, 'timestampBasis': 'clip-relative',
                        'words': [{'start': 1, 'end': 1.04, 'word': ' Value'}],
                        'cues': [{'start': 1, 'end': 2, 'speechStart': 1, 'speechEnd': 1.04,
                                  'text': 'Value', 'wordStart': 0, 'wordEnd': 1}]}
            evidence_path.write_text(json.dumps(evidence), encoding='utf-8')
            v1_proof = {**proof, 'timingProfile': 'word-pause-v1',
                        'timingConfig': {'maxCueSeconds': 7, 'maxCueWords': 14, 'pauseSeconds': 0.65},
                        'wordEvidenceSha256': worker.digest(evidence_path)}
            proof_path.write_text(json.dumps(v1_proof), encoding='utf-8')
            self.assertFalse(worker.cached_chunk(path, 'a' * 64, 600000, 900000, model, worker.WORD_TIMING_PROFILE))
            proof.update(timingProfile=worker.WORD_TIMING_PROFILE, timingConfig=worker.WORD_TIMING_CONFIG,
                         wordEvidenceSha256=worker.digest(evidence_path))
            proof_path.write_text(json.dumps(proof), encoding='utf-8')
            self.assertTrue(worker.cached_chunk(path, 'a' * 64, 600000, 900000, model, worker.WORD_TIMING_PROFILE))
            self.assertFalse(worker.cached_chunk(path, 'a' * 64, 600000, 900000, model))
            output = root / 'merged.words.json'
            worker.merge_word_evidence([(path, 600000, 900000)], output, 900000, 'a' * 64, 'e' * 64)
            merged = json.loads(output.read_text())
            self.assertEqual((merged['words'][0]['start'], merged['words'][0]['end']), (601, 601.04))
            self.assertEqual((merged['cues'][0]['speechStart'], merged['cues'][0]['speechEnd']), (601, 601.04))
            self.assertEqual(merged['cues'][0]['end'], 602)
            self.assertEqual(merged['cues'][0]['wordEnd'], 1)
            self.assertEqual(merged['chunks'][0]['wordEvidenceSha256'], proof['wordEvidenceSha256'])
            evidence['clipStartMs'] = 0
            evidence_path.write_text(json.dumps(evidence), encoding='utf-8')
            self.assertFalse(worker.cached_chunk(path, 'a' * 64, 600000, 900000, model, worker.WORD_TIMING_PROFILE))
            with self.assertRaisesRegex(ValueError, 'WORD_EVIDENCE_MISMATCH'):
                worker.merge_word_evidence([(path, 600000, 900000)], output, 900000, 'a' * 64, 'e' * 64)

    def test_merge_shifts_each_chunk_once_and_rejects_cross_window_timing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first, second, output = root / 'first.vtt', root / 'second.vtt', root / 'merged.vtt'
            first.write_text('WEBVTT\n\n00:00:00.430 --> 00:00:02.430\nFirst\n', encoding='utf-8')
            second.write_text('WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nSecond\n', encoding='utf-8')
            original = second.read_bytes()
            count = worker.merge_chunks([(first, 0, 300000), (second, 300000, 600000)], output, 600000)
            self.assertEqual(count, 2)
            self.assertIn('00:05:01.000 --> 00:05:03.000', output.read_text())
            self.assertEqual(second.read_bytes(), original)
            with self.assertRaises(ValueError):
                worker.merge_chunks([(second, 300000, 300500)], output, 600000)
