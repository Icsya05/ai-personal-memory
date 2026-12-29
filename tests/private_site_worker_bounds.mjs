import test from 'node:test'
import assert from 'node:assert/strict'
import {createBackend} from '../integrations/chatgpt-private/site-template/worker/index.js'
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
