import importlib.util
import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('migration', Path(__file__).with_name('migrate-subtitle-library.py'))
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


class MigrationTests(unittest.TestCase):
    def test_native_checks_never_turn_a_short_uncertain_sound_into_silence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipts = root/'receipts'
            receipts.mkdir()
            sha = '1f2e2bd8'+'1'*56
            queue = root/'subtitle-queue.json'
            queue.write_text(json.dumps({'jobs':[{'videoSha256':sha,'state':'failed','reasonCode':'NO_SPEECH_DETECTED'}]}))
            receipt = receipts/(sha+'-0.json')
            data = {'outcome':'speech_candidate','videoSha256':sha,'method':'native-channel-silero-v1',
                    'startMs':0,'sampleRate':16000,'endMs':1000,'samplesPerChannel':16000,
                    'channels':[{'peak':.01,'speechWindows':1}]}
            receipt.write_text(json.dumps(data))
            self.assertEqual(migration.reconcile_quiet(root,root,receipts), {})
            self.assertEqual(json.loads(queue.read_text())['jobs'][0]['state'], 'failed')
            islands = root/'islands'
            islands.mkdir()
            reviewed = {'receiptSha256':migration.w.digest(receipt),'videoSha256':sha,
                        'method':'native-channel-local-asr-v1','outcome':'speech_supported','channels':[0]}
            (islands/receipt.name).write_text(json.dumps(reviewed))
            selected = migration.reconcile_quiet(root,root,receipts)
            self.assertEqual(selected[sha]['index'],0)
            self.assertEqual(json.loads(queue.read_text())['jobs'][0]['state'], 'failed')
            reviewed['outcome'] = 'noise_supported'
            (islands/receipt.name).write_text(json.dumps(reviewed))
            with patch.object(migration,'empty_asr_proof',return_value={'emptyChunks':1}), \
                    patch.object(migration.w,'queue_lock',return_value=nullcontext()), \
                    patch.object(migration.w.os,'geteuid',return_value=1000,create=True):
                migration.reconcile_quiet(root,root,receipts)
            self.assertEqual(json.loads(queue.read_text())['jobs'][0]['state'], 'no_speech')

    def test_freeze_only_verified_v1_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for letter, version in [('a','v1'),('b','v2'),('c','v1')]:
                data = {'videoSha256': ('d' if letter == 'c' else letter)*64,
                        'translation': {'promptVersion':'subtitle-zh-'+version}}
                (root/(letter*64+'.json')).write_text(json.dumps(data))
            self.assertEqual([t['sha'] for t in migration.inventory(root)['tracks']], ['a'*64])

    def test_even_deferred_recovery_takes_priority_over_legacy_migration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'subtitle-queue.json').write_text(json.dumps({'jobs':[{'state':'pending','notBefore':'2099-01-01'}]}))
            with self.assertRaises(migration.w.ResourceBound):
                migration.check_foreground(root)

    def test_partial_empty_asr_is_not_a_full_recording_proof(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sha = 'a'*64
            work = root/sha/('b'*40)
            work.mkdir(parents=True)
            (work/'audio.json').write_text(json.dumps({'videoSha256':sha,'durationMs':310000,'sha256':'c'*64}))
            vtt = work/'chunk-0-300000.vtt'
            vtt.write_text('WEBVTT\n\n')
            vtt.with_suffix('.vtt.provenance.json').write_text(json.dumps({'sourceVideoSha256':sha,
                'clipStartMs':0,'clipEndMs':300000,'silence':True,'subtitleSha256':migration.w.digest(vtt)}))
            self.assertIsNone(migration.empty_asr_proof(root,sha,310000))
