import test from 'node:test';
import assert from 'node:assert/strict';
import {createHandler} from '../integrations/chatgpt-private/site-template/worker/index.js';
async function fixture(mode){
 const origin='https://fixture.invalid',actor='owner-a',instance='a'.repeat(32),cap='b'.repeat(64),refresh='c'.repeat(64);
 let row={instance,sealed:null,expires:null,revision:0},calls=0;
 const store={row:async()=>({...row}),set:async(a,r,sealed,expires)=>{assert.equal(r,row.revision);row={...row,sealed,expires,revision:r+1}},clear:async()=>{}};
 const id='T'+'A'.repeat(12);
 const backend={claimV2:async()=>({capability:cap,refresh,expires_in:900}),
  taskRead:async()=>({revision:7,permission:'reader',task:{id,title:'Fixture',goal:'Goal',status:'done'},rows:[],next:null}),
  associationRead:async(c,i,target,q,offset,limit)=>{
   calls++;assert.equal(c,cap);assert.equal(i,instance);assert.equal(target,id);assert.equal(offset,0);
   if(mode==='denied')throw Error('denied');
   return {vault_revision:9,revision:mode==='stale'?8:7,association_revision:3,next:null,
    rows:[{id:'1'.repeat(32),topic:'Fixture',text:'Linked evidence',kind:'experience',occurred_on:'2026-12-30',valid_until:null}]};
  }};
 const handle=createHandler({store,backend,key:'d'.repeat(64),clock:()=>100});
 const req=(path,b)=>new Request(origin+path,{method:'POST',headers:{origin,'oai-authenticated-user-id':actor,'content-type':'application/json'},body:JSON.stringify(b)});
 assert.equal((await handle(req('/api/link',{code:'v2-'+'9'.repeat(64)}))).status,200);
 const call=async offset=>(await(await handle(req('/mcp',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name:'shiyi_task_open',arguments:{task_id:id,offset}}}))).json()).result;
 return {call,count:()=>calls};
}
test('first task page includes explicit linked evidence and revision',async()=>{
 const f=await fixture('ok'),r=await f.call(0);
 assert.equal(r.isError,undefined);const data=JSON.parse(r.content[0].text);
 assert.equal(data.linked_memories[0].text,'Linked evidence');assert.equal(data.association_page.association_revision,3);
 await f.call(5);assert.equal(f.count(),1);
});
for(const mode of ['denied','stale'])test('does not expose linked data when '+mode,async()=>{
 const f=await fixture(mode),r=await f.call(0),data=JSON.parse(r.content[0].text);
 assert.equal(r.isError,undefined);assert.equal(data.association_status,'unavailable_or_not_synced');
 assert.equal(data.linked_memories,undefined);
});

test('ending a task does not establish goal achievement',async()=>{
 const f=await fixture('ok'),r=await f.call(0),data=JSON.parse(r.content[0].text);
 assert.deepEqual(data.lifecycle,{ended:true,goal_achievement:'unverified'});
});
