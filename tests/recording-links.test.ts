import test from 'node:test';
import assert from 'node:assert/strict';
import {matchesRecordingTitle,parseRecordingLink,recordingLink,recordingLoginDestination,selectLinkedRecording} from '../lib/recording-links.ts';
import {readRecordingTitles,recordingTitleInput,saveRecordingTitle,withRecordingTitle} from '../lib/recording-titles.ts';
import type {Recording,RecordingCatalog} from '../lib/recording-catalog.ts';

const recordingId='a'.repeat(64), viewId='b'.repeat(64), secondView='c'.repeat(64);
const recording:Recording={id:recordingId,courseId:'12',title:'Lecture 4',durationSeconds:800,publishedAt:null,
  views:[{id:viewId,label:'屏幕',bytes:100,mime:'video/mp4'},{id:secondView,label:'摄像头',bytes:100,mime:'video/mp4'}],guideViewId:viewId};
const catalog:RecordingCatalog={recordings:[recording],courses:[],unavailableEntries:0};

test('stable URL preserves an exact video view and time through login',()=>{
  const link={recordingId,viewId:secondView,time:763.125};
  const url=recordingLink(link);
  const params=new URL(url,'https://example.test').searchParams;
  assert.deepEqual(parseRecordingLink(params.get('id'),params.get('view'),params.get('t')),link);
  assert.equal(recordingLoginDestination(url),url);
  assert.equal(recordingLoginDestination('https://example.test'+url),null);
  assert.equal(recordingLoginDestination('//example.test'+url),null);
  assert.deepEqual(selectLinkedRecording(catalog,link),{recordingId,viewId:secondView});
  assert.equal(selectLinkedRecording(catalog,{...link,viewId:'f'.repeat(64)}),null);
  for(const time of ['-1','NaN','1e6','','9.1234'])assert.equal(parseRecordingLink(recordingId,null,time),null);
  assert.equal(recordingLink({...link,time:760}).endsWith('&t=760'),true);
});

test('changing a display title preserves playable identity and all search titles',()=>{
  const changed=withRecordingTitle(recording,{recording_id:recordingId,display_title:'细胞呼吸',previous_titles:['Mitochondria']});
  assert.equal(changed.id,recording.id);
  assert.deepEqual(changed.views,recording.views);
  assert.equal(changed.guideViewId,recording.guideViewId);
  for(const term of ['细胞呼吸','lecture 4','mitochondria','lecture 4 biology'])
    assert.equal(matchesRecordingTitle(changed,'Biology',term),true);
  assert.equal(matchesRecordingTitle(changed,'Biology','mechanics'),false);
  assert.equal(recordingTitleInput.safeParse({title:'  细胞呼吸  '}).data?.title,'细胞呼吸');
  assert.equal(recordingTitleInput.safeParse({title:'line\nbreak'}).success,false);
  assert.equal(recordingTitleInput.safeParse({title:'Atlas',key:'replacement'}).success,false);
});

test('stored title edits retain aliases and stay within the owner catalog', {skip:!process.env.KERNEL_DATABASE_URL},async()=>{
  const owner='recording-title-test-owner';
  await saveRecordingTitle(owner,recording,'First alias');
  await saveRecordingTitle(owner,recording,'Second alias');
  await saveRecordingTitle(owner,recording,'Second alias');
  const refreshed={...catalog,recordings:[{...recording,title:'Renamed in source'}]};
  const [saved]=(await readRecordingTitles(owner,refreshed)).recordings;
  assert.equal(saved.title,'Second alias');
  assert.equal(saved.originalTitle,'Renamed in source');
  assert.deepEqual(saved.previousTitles,['Lecture 4','First alias']);
  assert.deepEqual(saved.views,recording.views);
  assert.equal((await readRecordingTitles('different-owner',refreshed)).recordings[0].title,'Renamed in source');
});
