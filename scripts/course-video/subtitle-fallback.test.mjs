import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,readFile,rm,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {validateSubtitleBundle,renderSubtitleVtt} from '../../lib/recording-subtitles.ts';

test('worker resumes a paid invalid primary response through Chat, publishes attribution and skips completed cues',async t=>{
 const dir=await mkdtemp(join(tmpdir(),'subtitle-fallback-'));
 t.after(()=>rm(dir,{recursive:true,force:true}));
 const video='a'.repeat(64),vtt='WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nThe Earth orbits the Sun.\n';
 await writeFile(join(dir,'source.vtt'),vtt);
 await writeFile(join(dir,'source.json'),JSON.stringify({schemaVersion:1,method:'local-asr',model:'fixture',modelRevision:'b'.repeat(40),
  modelSha256:video,sourceVideoSha256:video,sourceAudioSha256:video,subtitleSha256:createHash('sha256').update(vtt).digest('hex'),
  clipStartMs:0,clipEndMs:2000,timestampBasis:'source-absolute',computeType:'int8',language:'en',timingProfile:'word-pause-v2',
  wordEvidenceSha256:video,timingConfig:{maxCueSeconds:7,maxCueWords:14,pauseSeconds:0.65,minDisplaySeconds:1}}));
 const originalArgs=process.argv,originalKey=process.env.OPENAI_API_KEY;
 t.after(()=>{process.argv=originalArgs;if(originalKey===undefined)delete process.env.OPENAI_API_KEY;else process.env.OPENAI_API_KEY=originalKey;});
 process.env.OPENAI_API_KEY='offline-fixture';
 process.argv=['node','subtitles','--input',join(dir,'source.vtt'),'--output-dir',dir,'--video-sha256',video,'--source-method','local-asr',
  '--provenance',join(dir,'source.json'),'--duration-seconds','2','--max-calls','1','--max-usd','0.05','--budget-mode','development'];
 const fetch=t.mock.method(globalThis,'fetch',async(url,init)=>{
  const body=JSON.parse(init.body);
  if(url.endsWith('/responses'))return Response.json({model:body.model,status:'completed',usage:{input_tokens:100,output_tokens:3},output_text:'{}'});
  assert.equal(url,'https://api.openai.com/v1/chat/completions');
  assert.equal(body.response_format.json_schema.strict,true);
  assert.equal(JSON.parse(body.messages[1].content).cue.index,0);
  return Response.json({model:body.model,usage:{prompt_tokens:101,completion_tokens:12},choices:[{finish_reason:'stop',message:{content:'{"translations":{"0":"地球绕太阳运行。"}}'}}]});
 });
 const run=n=>import('../../scripts/recording-subtitles.ts?fixture='+n);
 await assert.rejects(run(1),/SUBTITLE_TRANSPORT_WAIT/);
 await run(2);await run(3);
 assert.equal(fetch.mock.callCount(),2);
 const ledger=JSON.parse(await readFile(join(dir,video+'.translation-ledger.json'),'utf8'));
 assert.deepEqual(ledger.calls.map(c=>[c.state,c.invalidTranslation??false,c.applied??false]),[['settled',true,false],['settled',false,true]]);
 assert.equal(ledger.calls[1].charged,(101*.75+12*4.5)/1e6);
 const saved=validateSubtitleBundle(JSON.parse(await readFile(join(dir,video+'.json'),'utf8')),video,2);
 assert.match(renderSubtitleVtt(saved,'zh'),/地球绕太阳运行。 〔OpenAI 备用翻译〕/);
});
