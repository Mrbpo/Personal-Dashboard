"""Use the existing offline model to check a bounded sample of native VAD intervals."""
import argparse
import importlib.util
import os
import re
import subprocess
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

spec = importlib.util.spec_from_file_location('audit', Path(__file__).with_name('audit-subtitle-audio.py'))
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def inspect_island(model, url, channel, island, duration):
    left, right = island
    start = max(0, left-1500)
    end = min(duration, right+1500, start+18000)
    args = ['ffmpeg','-nostdin','-v','error','-rw_timeout','30000000','-ss',str(start/1000),'-i',url,
            '-map','0:a:0','-t',str((end-start)/1000),'-af',f'pan=mono|c0=c{channel}','-ar','16000','-f','f32le','-']
    result = subprocess.run(args, capture_output=True, timeout=65)
    if result.returncode:
        raise ValueError('SNIPPET_READ_FAILED')
    samples = np.frombuffer(result.stdout,dtype='<f4')
    if not len(samples) or abs(len(samples)/16-(end-start))>150:
        raise ValueError('SNIPPET_INCOMPLETE')
    peak = float(np.max(np.abs(samples)))
    if not np.isfinite(peak):
        raise ValueError('INVALID_PCM')
    signal = samples * min(100,.9/max(peak,1e-8))
    pieces, _ = model.transcribe(signal, language='en', beam_size=5, vad_filter=False,
                                 condition_on_previous_text=False, word_timestamps=True,
                                 no_speech_threshold=None, log_prob_threshold=None, temperature=0)
    pieces = list(pieces)
    words = [word for seg in pieces if seg.no_speech_prob < .35 and seg.avg_logprob > -1
             for word in seg.words or [] if word.probability >= .65 and re.search('[a-zA-Z]', word.word)
             and start+word.end*1000 >= left and start+word.start*1000 <= right]
    # Keep uncertain results distinct. An unmatched excerpt is never positive evidence of silence.
    status = ('speech_supported' if len(words)>=2 else 'noise_supported'
              if pieces and all(s.no_speech_prob >= .9 for s in pieces) else 'inconclusive')
    return {'intervalMs':island,'channel':channel,'classification':status,'supportedWords':len(words),
            'noSpeechProbabilities':[round(s.no_speech_prob,4) for s in pieces]}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipts',required=True,type=Path)
    args=parser.parse_args()
    tools=Path('/srv/study-course-video-tool')
    w=audit.module(tools/'subtitle-worker.py')
    r=audit.module(tools/'r2-archive.py')
    store=r.Store(os.environ['S3_ENDPOINT'],os.environ['S3_BUCKET'])
    files={f.get('sha256'):f for e in w.read_json(Path('/srv/study-course-recordings/manifest.json'))['entries'].values()
           for f in e.get('files',[]) if f.get('kind')=='video'}
    model=None
    for p in sorted(args.receipts.glob('*.json')):
        d=w.read_json(p)
        if d.get('outcome')!='speech_candidate':
            continue
        sha=d['videoSha256']
        output=args.receipts.parent/'islands'/p.name
        if w.read_json(output,{}).get('receiptSha256')==w.digest(p):
            continue
        file=files[sha]
        remote=file['remote']
        if not r.matches(remote,store.head(remote['key']),file,store,remote['key']):
            raise ValueError('SOURCE_IDENTITY')
        url=subprocess.check_output(store.base+['s3','presign','s3://'+store.bucket+'/'+remote['key'],'--expires-in','3600'],
                                    text=True,timeout=30,stderr=subprocess.DEVNULL).strip()
        if model is None:
            model=WhisperModel('/srv/study-course-asr-state/models/faster-whisper-small.en',device='cpu',
                               compute_type='int8',cpu_threads=1,num_workers=1,local_files_only=True)
        results=[]
        for ch,record in enumerate(d['channels']):
            for island in record['examplesMs'][:2]:
                results.append(inspect_island(model,url,ch,island,d['endMs']))
        supported=sorted({x['channel'] for x in results if x['classification']=='speech_supported'})
        all_noise=(len(results)==sum(ch['speechWindows'] for ch in d['channels']) and results
                   and all(x['classification']=='noise_supported' for x in results)
                   and all(x['intervalMs'][1]-x['intervalMs'][0]<=15000 for x in results))
        outcome='speech_supported' if supported else 'noise_supported' if all_noise else 'inconclusive'
        w.atomic(output,dict(videoSha256=sha,receiptSha256=w.digest(p),outcome=outcome,channels=supported,
                             intervals=results,method='native-channel-local-asr-v1'))
        print(sha[:8],p.stem.split('-')[-1],outcome,flush=True)


if __name__=='__main__':
    main()
