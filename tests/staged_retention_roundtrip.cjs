const assert=require('node:assert/strict')
const {exchange,exchangeRetention,derive,crypt}=require('../personal_memory/web/cloud.js')
;(async()=>{
 const binding='fixture/account',key=await derive('synthetic password',binding)
 const id='a'.repeat(32),other='b'.repeat(32),change='c'.repeat(32)
 const row=(id,text)=>({id,topic:'饮品',text,kind:'preference',occurred_on:'2026-01-01'})
 let vault={rev:0},policy={rev:0,enabled:false,blocked:[]},calls=[]
 const rpc=async(n,a)=>{
  calls.push(n)
  if(n==='shiyi_read')return {...vault,payload:a.known===vault.rev?null:vault.payload}
  if(n==='shiyi_put'){
   if(a.expected!==vault.rev)return {ok:false}
   vault={rev:vault.rev+1,payload:a.payload};return {ok:true,rev:vault.rev}
  }
  if(n==='shiyi_policy_read')return {...policy}
  if(n==='shiyi_policy_put'){
   if(a.expected!==policy.rev||a.vault_rev!==vault.rev)return {ok:false}
   policy={rev:policy.rev+1,enabled:true,payload:a.payload,blocked:a.blocked}
   return {ok:true,rev:policy.rev}
  }
  throw Error(n)
 }
 let session={binding,key,rev:0,base:{}}
 const original=[row(id,'原始偏好'),row(other,'普通记录')]
 session=await exchange(session,original,rpc,async()=>true)
 const local=[row(id,'临时修改'),row(other,'普通修改')]
 const withheld=new Set([id]),temporary=new Set([id]),staged=new Set([id])
 calls=[]
 const pending=await exchange(session,local,rpc,async()=>{throw Error('unexpected local commit')},withheld,temporary,new Set(),staged)
 assert.equal(pending.rev,1);assert.ok(!calls.includes('shiyi_put'))
 const policyRows=[{id,retention:'task_only',change_id:change}]
 const result=await exchangeRetention(session,[],async()=>({stamp:1,rows:policyRows,inactive:[]}),
   async()=>true,rpc,async()=>true,1,1)
 assert.equal(result.rev,1)
 session=await exchange(session,local,rpc,async()=>true,new Set(),temporary)
 assert.ok(calls.indexOf('shiyi_policy_put')<calls.indexOf('shiyi_put'))
 const rows=await crypt({...session},vault.rev,vault.payload,false)
 assert.equal(rows.find(r=>r.id===id).text,'临时修改')
 assert.equal(rows.find(r=>r.id===other).text,'普通修改')
 // A device that edits the same temporary ID on a stale base cannot create
 // an unscoped conflict copy, even if that copy would initially be archived.
 const before=vault
 calls=[]
 await assert.rejects(()=>exchange(pending,[row(id,'另一台设备离线修改')],rpc,
   async()=>true,new Set(),temporary),/临时记忆.*冲突/)
 assert.equal(vault,before);assert.deepEqual(calls,['shiyi_read'])
 // Never accept a stale policy after a newer receipt. A failed CAS cannot
 // reuse the previous task/association evidence in a blind retry.
 const run=(policyRev,remote)=>exchangeRetention({...session,policyRev},policyRows,
   async()=>({stamp:1,rows:policyRows,inactive:[id]}),async()=>true,remote,async()=>true,1,1)
 calls=[]
 await assert.rejects(()=>run(2,rpc),/版本回退/)
 assert.deepEqual(calls,['shiyi_policy_read'])
 let attempts=0
 await assert.rejects(()=>run(1,async(n,a)=>{
   if(n==='shiyi_policy_put'){attempts++;return {ok:false}}
   return rpc(n,a)
 }),/保留策略.*变化/)
 assert.equal(attempts,1)
 console.log('PASS encrypted policy-first transition, rollback, stale CAS and temporary conflict guard')
})().catch(e=>{console.error(e);process.exit(1)})
