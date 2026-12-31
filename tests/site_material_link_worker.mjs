import test from 'node:test';
import assert from 'node:assert/strict';
import {createHandler} from '../integrations/chatgpt-private/site-template/worker/index.js';
test('only explicit public link metadata is queued, never a file or secret URL',async()=>{
 const origin='https://fixture.invalid',actor='owner',instance='a'.repeat(32),cap='b'.repeat(64),refresh='c'.repeat(64);
 let row={instance,sealed:null,expires:null,revision:0},writes=0;
 const store={row:async()=>({...row}),set:async(a,r,sealed,expires)=>{assert.equal(r,row.revision);row={...row,sealed,expires,revision:r+1}},clear:async()=>{}};
 const backend={claimV2:async()=>({capability:cap,refresh,expires_in:900}),
   taskWrite:async(c,i,request,op,rev,record)=>{writes++;assert.equal(op,'add_material_link');assert.equal(rev,7);assert.equal(record.source,'https://example.org/book.pdf');assert.equal(record.body,undefined);return {status:'queued',request_id:request}}};
 const handle=createHandler({store,backend,key:'d'.repeat(64),clock:()=>100});
 const req=(path,b)=>new Request(origin+path,{method:'POST',headers:{origin,'oai-authenticated-user-id':actor,'content-type':'application/json'},body:JSON.stringify(b)});
 const call=async args=>(await(await handle(req('/mcp',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name:'shiyi_task_register_material',arguments:args}}))).json()).result;
 assert.equal((await handle(req('/api/link',{code:'v2-'+'9'.repeat(64)}))).status,200);
 const args={task_id:'TABCDEF123456',expected_revision:7,title:'Public book',source:'https://example.org/book.pdf',occurred_on:'2026-12-31'};
 for(const source of ['file:///secret','https://localhost/file','https://example.org/a?token=secret']){
   assert.equal((await call({...args,source})).isError,true);
 }
 assert.match(JSON.stringify(await call(args)),/queued/);assert.equal(writes,1);
});
