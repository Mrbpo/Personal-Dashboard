import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('migration', Path(__file__).with_name('migrate-subtitle-library.py'))
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


class MigrationTests(unittest.TestCase):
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
