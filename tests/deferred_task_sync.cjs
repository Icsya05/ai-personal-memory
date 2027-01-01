const assert=require('node:assert/strict')
const {exchange,derive,crypt}=require('../personal_memory/web/cloud.js')
;(async()=>{
 const binding='fixture/account',key=await derive('synthetic password',binding)
 const session={binding,key,rev:0,base:{}}
 const id='a'.repeat(32),other='b'.repeat(32),fresh='c'.repeat(32)
 const row=(id,text)=>({id,topic:'饮品',text,kind:'preference',occurred_on:'2026-01-01'})
 let cloud={rev:1,payload:await crypt({...session},1,[{...row(id,'临时偏好'),future_tag:'preserve'},row(other,'普通记忆')],true)}
 const rpc=async(name,args)=>{
   if(name==='shiyi_read')return {...cloud,payload:args.known===cloud.rev?null:cloud.payload}
   if(name==='shiyi_put'){
     if(args.expected!==cloud.rev)return {ok:false}
     cloud={rev:cloud.rev+1,payload:args.payload};return {ok:true,rev:cloud.rev}
   }
   throw Error(name)
 }
 let changes
 const state=await exchange(session,[row(fresh,'新普通记忆')],rpc,async c=>{changes=c;return true},
    new Set(),new Set(),new Set([id]))
 assert.ok(!changes.some(r=>r.id===id))
 assert.ok(changes.some(r=>r.id===other))
 assert.equal(state.base[id],undefined)
 // Re-enable tasks (or promote to durable) with no vault revision bump.
 // Preserve the fact that this device has never installed the deferred body.
 const resumed=JSON.parse(JSON.stringify(state))
 const installed=[row(fresh,'新普通记忆'),...changes]
 let arrived=[]
 const full=await exchange(resumed,installed,rpc,async c=>{arrived=c;return true},new Set(),new Set([id]))
 assert.deepEqual(arrived.map(r=>r.id),[id],'same-rev partial snapshot must hydrate after opt-in')
 assert.ok(full.base[id])
 const legacy={...resumed};delete legacy.partialVault
 const migrated=await exchange(legacy,installed,rpc,async c=>{assert.deepEqual(c.map(r=>r.id),[id]);return true})
 assert.equal(migrated.partialVault,false);assert.ok(migrated.base[id])
 const clear=await crypt({...session},cloud.rev,cloud.payload,false)
 assert.equal(clear.find(r=>r.id===id).text,'临时偏好')
 assert.equal(clear.find(r=>r.id===id).future_tag,'preserve')
 assert.ok(clear.some(r=>r.id===fresh))
 assert.equal(state.partialVault,true);assert.equal(full.partialVault,false)
 // Cloud deletion wins a CAS race. A deferred, deleted row stays deleted.
 const beforeRace=cloud
 let count=0
 const race=async(name,args)=>{
   if(name==='shiyi_put'&&count++===0){
     cloud={rev:cloud.rev+1,payload:await crypt({...session},cloud.rev+1,[{id,deleted:true},...installed],true)}
     return {ok:false}
   }
   return rpc(name,args)
 }
 const extra=row('d'.repeat(32),'另一条普通记录')
 const after=await exchange(state,[...installed,extra],race,async c=>{assert.ok(!c.some(r=>r.id===id));return true},
    new Set(),new Set(),new Set([id]))
 assert.equal(count,2);assert.equal(after.base[id],undefined)
 const final=await crypt({...session},cloud.rev,cloud.payload,false)
 assert.deepEqual(final.find(r=>r.id===id),{id,deleted:true});assert.ok(final.some(r=>r.id===extra.id))
 cloud=beforeRace
 await assert.rejects(()=>exchange(session,[row(id,'本机旧副本')],rpc,async()=>true,
    new Set(),new Set(),new Set([id])),/开启长任务同步/)
 // Previously uploaded records must first publish their new retention policy.
 // No ordinary write or local merge may occur during this staging pass.
 const baseline=await exchange(session,[],rpc,async()=>true)
 const staged=new Set([id]),local=[row(id,'本机临时修改'),row(other,'其他修改')]
 let writes=0
 const observed=async(n,a)=>{if(n.startsWith('shiyi_put'))writes++;return rpc(n,a)}
 const pending=await exchange(baseline,local,observed,async()=>{throw Error('unexpected commit')},
    staged,staged,new Set(),staged)
 assert.equal(pending.rev,baseline.rev);assert.equal(writes,0)
 assert.equal(pending.base[id],baseline.base[id])
 await assert.rejects(()=>exchange({...baseline,base:{...baseline.base,[id]:'wrong'}},local,
    observed,async()=>true,staged,staged,new Set(),staged),/云端记录已变化/)
 await assert.rejects(()=>exchange({...baseline,rev:baseline.rev-1},local,
    observed,async()=>true,staged,staged,new Set(),staged),/云端记录已变化/)
 console.log('PASS deferred cloud records preserved, not installed locally, conflicting local copy rejected')
})().catch(e=>{console.error(e);process.exit(1)})
