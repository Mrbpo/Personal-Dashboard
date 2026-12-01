#!/usr/bin/env python3
"""Read-only, full-file audio silence check. Requires FFmpeg and FFprobe on PATH."""
import argparse
import json
import math
import re
import subprocess
from pathlib import Path

FILTERS = ('astats@raw=measure_perchannel=Peak_level:measure_overall=Number_of_samples,'
           r'aeval=exprs=not(eq(val(ch)\,0)):c=same,astats@occupancy=measure_perchannel=RMS_level:measure_overall=none')


def measurements(log, channels, rate, duration_ms):
    """Measure every native channel separately; opposite-phase sound must not cancel."""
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
    # RMS of the binary nonzero mask gives the fraction of nonzero samples.
    fractions = [10 ** (db / 10) for db in levels['occupancy']]
    if all(db == -math.inf for db in levels['raw']) and not any(fractions):
        reason = 'SUBTITLE_SOURCE_SILENT'
    elif max(levels['raw']) <= -55 and max(fractions) <= 0.001 and max(fractions) * int(samples[0]) / rate <= 2.0:
        reason = 'SUBTITLE_SOURCE_NEAR_SILENT'
    else:
        reason = 'AUDIO_PRESENT'
    return {'reasonCode': reason, 'channels': channels, 'sampleRate': rate, 'samplesPerChannel': int(samples[0]),
            'peakDbfs': [None if db == -math.inf else db for db in levels['raw']], 'nonzeroFractions': fractions}


def detect(path):
    if not path.is_file():
        raise ValueError('input is not a local file')
    name = str(path.resolve())
    info = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
        'stream=index,codec_type,channels,sample_rate,duration:format=duration', '-of', 'json', name],
        capture_output=True, check=True).stdout)
    streams = info.get('streams', [])
    audio = [s for s in streams if s.get('codec_type') == 'audio']
    if not audio:
        if not any(s.get('codec_type') == 'video' for s in streams):
            raise ValueError('no recognized media streams')
        return {'status': 'no_audio_track', 'tracks': []}
    tracks = []
    for stream in audio:
        duration = stream.get('duration')
        if duration in (None, 'N/A'):
            duration = info.get('format', {}).get('duration')
        seconds = float(duration or 0)
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError('unknown audio duration')
        result = subprocess.run(['ffmpeg', '-hide_banner', '-nostdin', '-nostats', '-xerror', '-i', name,
            '-map', f"0:{stream['index']}", '-af', FILTERS, '-f', 'null', '-'], capture_output=True, check=True)
        data = measurements(result.stderr.decode('utf-8', 'replace'), int(stream['channels']),
                            int(stream['sample_rate']), round(seconds*1000))
        if data is None:
            raise ValueError('incomplete audio measurement')
        tracks.append({'index': stream['index'], **data})
    reasons = {t['reasonCode'] for t in tracks}
    status = ('audio_present' if 'AUDIO_PRESENT' in reasons else
              'near_silent' if 'SUBTITLE_SOURCE_NEAR_SILENT' in reasons else 'silent')
    return {'status': status, 'tracks': tracks}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', type=Path)
    try:
        print(json.dumps(detect(parser.parse_args().file), allow_nan=False))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(json.dumps({'status': 'inconclusive', 'error': str(exc)}))
        raise SystemExit(2)
