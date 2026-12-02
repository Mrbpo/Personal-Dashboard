import assert from 'node:assert/strict';
import test from 'node:test';
import {permits,routePermission} from '../lib/module-permissions.ts';

test('recording viewers have an explicit read allowlist; administration, other modules and future routes stay private',()=>{
  const root='/api/recordings/'+'a'.repeat(64);
  for(const path of ['/recordings','/api/recordings',root+'/play',root+'/guide',root+'/subtitles']){
    for(const method of ['GET','HEAD']) assert.ok(permits('recording_viewer',routePermission(path,method)));
    for(const method of ['POST','PUT','PATCH','DELETE']) assert.equal(permits('recording_viewer',routePermission(path,method)),false);
  }
  for(const path of ['/api/recordings/control','/recordings/authorize/vnc','/api/recordings/authorization-check',
    root+'/future','/api/auth/accounts','/api/auth/password','/api/codex-maintenance','/api/v1/files','/api/settings','/mail',
    '/hermes','/terminal','/napcat','/uiv2/settings','/api/recordings/new-operation']){
    const permission=routePermission(path,'GET');
    assert.equal(permits('recording_viewer',permission),false,path);
    assert.ok(permits('owner',permission),path);
  }
});
