import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {projectionChoices,makeProjection,makeNativeConnector}=createRequire(import.meta.url)('../personal_memory/web/cloud.js');
const a='a'.repeat(32),b='b'.repeat(32),c='c'.repeat(32),site='d'.repeat(32);
const grant='f47ac10b-58cc-4372-a567-0e02b2c3d479';
const today='2026-12-29';
const rows=[
  {id:a,subject:'self',topic:'A',text:'ALICE',occurred_on:today,method:'Do not send method',apiKey:'NOT_SENT'},
  {id:b,subject:'other',topic:'B',text:'EXCLUDE',occurred_on:today},
  {id:c,topic:'C',text:'OLD',occurred_on:'2026-01-01',valid_until:'2026-12-28'}
];
test('only active owner-approved IDs and allowed fields',()=>{
  assert.deepEqual(projectionChoices(rows,today).map(r=>r.id),[a]);
  assert.deepEqual(makeProjection(rows,[a],today),[{id:a,topic:'A',text:'ALICE',occurred_on:today}]);
  assert.throws(()=>makeProjection(rows,[b],today));
  assert.throws(()=>makeProjection(rows,[c],today));
  assert.deepEqual(makeProjection(rows,[c],today,{dropMissing:true}),[]);
  const finite={...rows[0],valid_until:'2026-12-31'},future={...rows[0],occurred_on:'2026-12-30'};
  assert.deepEqual(projectionChoices([finite],today),[]);
  assert.deepEqual(projectionChoices([future],today),[]);
  assert.deepEqual(makeProjection([finite],[a],today,{dropMissing:true}),[]);
});
test('bounded exact preview and no stale upload',async()=>{
  let snapshot={stamp:12,records:rows};let generation='g1';let sent=[];
  const connector=makeNativeConnector({getSession:async()=>({binding:'project/user',generation,rev:2,key:'fixture',access:'fixture'}),
    getVerified:()=>({generation,stamp:snapshot.stamp}),read:async()=>snapshot,readStamp:async()=>snapshot.stamp,
    rpc:async(s,name,body)=>{sent.push({name,body});return {code:'f'.repeat(64)}},date:()=>today});
  const preview=await connector.preview([a]);
  assert.equal(sent.length,0);
  await assert.rejects(connector.create(site,preview,false));
  assert.equal(sent.length,0);
  snapshot={stamp:13,records:rows.map(r=>r.id===a?{...r,text:'CHANGED'}:r)};
  await assert.rejects(connector.create(site,preview,true));
  assert.equal(sent.length,0);
  const next=await connector.preview([a]);
  const result=await connector.create(site,next,true);
  assert.equal(result.code,'f'.repeat(64));
  assert.equal(sent[0].name,'shiyi_site_pair_create');
  assert.equal(sent[0].body.records[0].text,'CHANGED');
});
test('refresh on verified ordinary sync, preserve approved ids and reject stale account',async()=>{
 let session={binding:'p/u',generation:'g',rev:2,key:'fixture',access:'fixture'};
 const snapshot={stamp:5,records:[{...rows[0],deleted:true}, {id:b,topic:'unapproved',text:'private',occurred_on:today}]};
 const sent=[];
 const connector=makeNativeConnector({getSession:async()=>session,getVerified:()=>({generation:'g',stamp:5}),
 read:async()=>snapshot,readStamp:async()=>5,rpc:async(s,name,body)=>{sent.push({name,body});if(name==='shiyi_site_grants')return {grants:[{instance:site,grant_id:grant,ids:[a],projection_revision:1,vault_revision:1}]};return {ok:true};},date:()=>today});
 await connector.refresh();
 assert.equal(sent[1].name,'shiyi_site_projection_update');assert.deepEqual(sent[1].body.records,[]);
 assert.equal(sent[1].body.expected_grant,grant);assert.equal(sent[1].body.known,2);
 session={...session,generation:'new'};
 await assert.rejects(connector.refresh());
 assert.equal(sent.length,2);
});
