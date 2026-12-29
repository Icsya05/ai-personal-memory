import test from 'node:test'
import assert from 'node:assert/strict'
import {createBackend,createHandler} from '../integrations/chatgpt-private/site-template/worker/index.js'
const origin='https://'+'a'.repeat(20)+'.supabase.co'
const key='sb_publishable_'+'b'.repeat(25)
test('backend accepts only specific Supabase public client configuration',()=>{
  assert.throws(()=>createBackend(origin,'sb_secret_'+'b'.repeat(25)))
  assert.throws(()=>createBackend('https://unexpected.supabase.co',key))
  assert.throws(()=>createBackend(origin+'/rest/v1',key))
  assert.throws(()=>createBackend(origin,'test-service-role-key'))
  assert.doesNotThrow(()=>createBackend(origin,key))
})
test('backend exposes a sanitized retry-later error on rate limit',async()=>{
  const b=createBackend(origin,key,async()=>new Response('private backend details',{status:429}))
  await assert.rejects(()=>b.recall('a'.repeat(64),'b'.repeat(32),'fixture'),e=>e.code==='rate_limited'&&!e.message.includes('private backend details'))
})

test('unlink during an in-flight recall discards the old response',async()=>{
 const site='https://fixture.invalid',actor='owner-a',instance='a'.repeat(32),cap='b'.repeat(64)
 let row={instance,sealed:null,expires:null,revision:0},entered,release
 const wait=new Promise(r=>entered=r),held=new Promise(r=>release=r)
 const store={row:async()=>({...row}),set:async(a,r,sealed,expires)=>{assert.equal(r,row.revision);row={...row,sealed,expires,revision:r+1}},clear:async(a,r)=>{assert.equal(r,row.revision);row={...row,sealed:null,expires:null,revision:r+1}}}
 const backend={claim:async()=>({capability:cap,expires_in:60}),recall:async()=>{entered();await held;return {evidence:[{id:'a'.repeat(32),topic:'fixture',text:'MUST NOT RETURN',occurred_on:'2026-01-01'}]}}}
 const handle=createHandler({store,backend,key:'d'.repeat(64),clock:()=>100})
 const request=(path,b)=>new Request(site+path,{method:'POST',headers:{origin:site,'oai-authenticated-user-id':actor,'content-type':'application/json'},body:JSON.stringify(b)})
 assert.equal((await handle(request('/api/link',{code:'c'.repeat(64)}))).status,200)
 const pending=handle(request('/mcp',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name:'shiyi_recall',arguments:{query:'fixture'}}}))
 await wait
 assert.equal((await handle(request('/api/unlink',{}))).status,200)
 release()
 const response=await (await pending).json()
 assert.equal(response.result.isError,true)
 assert.doesNotMatch(JSON.stringify(response),/MUST NOT RETURN/)
})
