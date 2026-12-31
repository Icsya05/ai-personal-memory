import test from 'node:test';import assert from 'node:assert/strict';
import {createHandler} from '../integrations/chatgpt-private/site-template/worker/index.js';
test('V2 private Site rotates access without re-pairing and exposes queued writer result',async()=>{
 const site='https://fixture.invalid',actor='owner-a',instance='a'.repeat(32),cap='b'.repeat(64),next='e'.repeat(64),refresh='c'.repeat(64),refresh2='f'.repeat(64);let now=100,renewals=0,submitted=0;
 let row={instance,sealed:null,expires:null,revision:0};
 const store={row:async()=>({...row}),set:async(a,r,sealed,expires)=>{assert.equal(a,actor);assert.equal(r,row.revision);row={...row,sealed,expires,revision:r+1}},clear:async()=>{}};
 const backend={claim:async()=>{throw Error('v1 claim should not run')},claimV2:async()=>({capability:cap,refresh,expires_in:900}),
 renewV2:async(r,i,request)=>{assert.equal(r,refresh);assert.equal(i,instance);assert.match(request,/^[a-f0-9-]{36}$/);renewals++;return {capability:next,refresh:refresh2,expires_in:900}},
 recallV2:async(c,i,q)=>{assert.equal(i,instance);assert.equal(c,now>1000?next:cap);return {vault_revision:7,evidence:[{id:'1'.repeat(32),topic:'fixture',text:'full record',kind:'knowledge',occurred_on:'2026-12-29',valid_until:null}]}},
 writeV2:async(c,i,req,op,known,record)=>{assert.equal(c,next);assert.equal(known,7);assert.equal(op,'append');assert.equal(record.text,'new note');submitted++;return {status:'queued',request_id:req}}};
 const h=createHandler({store,backend,key:'d'.repeat(64),clock:()=>now});
 const req=(path,b)=>new Request(site+path,{method:'POST',headers:{origin:site,'oai-authenticated-user-id':actor,'content-type':'application/json'},body:JSON.stringify(b)});
 const call=(name,args)=>h(req('/mcp',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}}));
 assert.equal((await h(req('/api/link',{code:'v2-'+'9'.repeat(64)}))).status,200);
 let r=await (await call('shiyi_recall',{query:'fixture'})).json();assert.equal(r.result.isError,undefined);assert.match(JSON.stringify(r),/full record/);
 now=1010;r=await (await call('shiyi_recall',{query:'fixture'})).json();assert.equal(r.result.isError,undefined);assert.equal(renewals,1);
 r=await (await call('shiyi_remember',{topic:'fixture',text:'new note',kind:'knowledge',occurred_on:'2026-12-29'})).json();assert.equal(r.result.isError,undefined);assert.match(JSON.stringify(r),/queued/);assert.equal(submitted,1);assert.doesNotMatch(JSON.stringify(r),new RegExp(refresh2));
});

test('structured writes never replace a missing or null expected revision with the latest revision',async()=>{
 const origin='https://fixture.invalid',actor='owner-a',instance='a'.repeat(32),cap='b'.repeat(64),refresh='c'.repeat(64),revision=7;
 let row={instance,sealed:null,expires:null,revision:0};
 const reads=[],writes=[];
 const store={row:async()=>({...row}),set:async(a,r,sealed,expires)=>{assert.equal(a,actor);assert.equal(r,row.revision);row={...row,sealed,expires,revision:r+1}},clear:async()=>{}};
 const write=domain=>async(c,i,req,op,known,record)=>{assert.equal(c,cap);assert.equal(i,instance);writes.push({domain,op,known});if(known!==revision)throw Error('stale revision');return {status:'queued',request_id:req}};
 const backend={claimV2:async()=>({capability:cap,refresh,expires_in:900}),
  taskRead:async()=>{reads.push('task');return {revision}},referenceSearch:async()=>{reads.push('reference');return {revision}},taskWrite:write('task'),referenceWrite:write('reference')};
 const h=createHandler({store,backend,key:'d'.repeat(64),clock:()=>100});
 const req=(path,b)=>new Request(origin+path,{method:'POST',headers:{origin,'oai-authenticated-user-id':actor,'content-type':'application/json'},body:JSON.stringify(b)});
 const call=async(name,args)=>(await(await h(req('/mcp',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}}))).json()).result;
 assert.equal((await h(req('/api/link',{code:'v2-'+'9'.repeat(64)}))).status,200);
 const task_id='T'+('A'.repeat(12)),document_id='d'.repeat(32),entry_id='e'.repeat(32);
 const existing=[['shiyi_task_update',{task_id,title:'Changed'}],['shiyi_task_add_progress',{task_id,title:'Progress',body:'Evidence',occurred_on:'2026-12-29'}],['shiyi_task_set_milestone',{task_id,entry_id,milestone_state:'active'}],['shiyi_reference_update',{document_id,body:'Corrected'}],['shiyi_reference_remove',{document_id}]];
 for(const [name,args] of existing){
  assert.equal((await call(name,args)).isError,true,name+' missing revision');
  assert.equal((await call(name,{...args,expected_revision:null})).isError,true,name+' null revision');
  assert.equal((await call(name,{...args,expected_revision:-1})).isError,true,name+' invalid revision');
 }
 assert.deepEqual(reads,[]);assert.deepEqual(writes,[]);
 for(const [name,args] of existing){
  assert.equal((await call(name,{...args,expected_revision:6})).isError,true,name+' stale revision');
  assert.equal((await call(name,{...args,expected_revision:revision})).isError,undefined,name+' current revision');
 }
 assert.deepEqual(reads,[]);assert.deepEqual(writes.map(w=>w.known),[6,7,6,7,6,7,6,7,6,7]);
 const creates=[['shiyi_task_create',{title:'New task',goal:'Goal',occurred_on:'2026-12-29',milestones:[]}],['shiyi_reference_create',{topic:'New note',text:'Summary',body:'Source',occurred_on:'2026-12-29'}]];
 for(const [name,args] of creates){
  assert.equal((await call(name,{...args,expected_revision:null})).isError,true,name+' explicit null revision');
  assert.equal((await call(name,args)).isError,undefined,name+' deliberately omitted revision');
 }
 assert.deepEqual(reads,['task','reference']);assert.deepEqual(writes.slice(-2).map(w=>w.known),[7,7]);
});
