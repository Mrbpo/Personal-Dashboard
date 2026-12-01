import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from detect_silence import detect


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg tools required')
class SilenceDetectorTest(unittest.TestCase):
    def test_full_stream_and_native_channels(self):
        # Opposite-phase stereo sound at the very end cancels in a mono mix.
        with tempfile.TemporaryDirectory() as directory:
            audio = Path(directory) / 'stereo.wav'
            for tail, expected in [(b'\0' * 4, 'silent'), (b'\x01\x00\xff\xff', 'near_silent'),
                                   (b'\x00\x40\x00\xc0', 'audio_present')]:
                with self.subTest(expected=expected):
                    with wave.open(str(audio), 'wb') as out:
                        out.setparams((2, 2, 8000, 0, 'NONE', ''))
                        out.writeframes(b'\0' * (7999 * 4) + tail)
                    result = detect(audio)
                    self.assertEqual(result['status'], expected)
                    self.assertEqual(result['tracks'][0]['samplesPerChannel'], 8000)

    def test_no_audio_track_and_sound_only_in_second_track(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / 'video.mkv'
            cmd = ['ffmpeg', '-v', 'error', '-nostdin']
            subprocess.run(cmd + ['-f', 'lavfi', '-i', 'color=s=16x16:d=1', '-c:v', 'ffv1', str(video)], check=True)
            self.assertEqual(detect(video)['status'], 'no_audio_track')
            both = video.with_name('multiple.mkv')
            subprocess.run(cmd + ['-i', str(video), '-f', 'lavfi', '-i', 'anullsrc=r=8000:cl=mono',
                                  '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=8000',
                                  '-t', '1', '-map', '0:v', '-map', '1:a', '-map', '2:a', '-c:v', 'copy',
                                  '-c:a', 'pcm_s16le', str(both)], check=True)
            result = detect(both)
            self.assertEqual(result['status'], 'audio_present')
            self.assertEqual([t['reasonCode'] for t in result['tracks']], ['SUBTITLE_SOURCE_SILENT', 'AUDIO_PRESENT'])
