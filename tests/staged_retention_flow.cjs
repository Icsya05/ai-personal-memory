const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs')
const src=fs.readFileSync('personal_memory/web/cloud.js','utf8')
const fn=src.slice(src.indexOf('async function sync(){'),src.indexOf('async function forgotPassword()'))
async function run(clear){
 const calls=[],stagedRetention=new Set(['a'.repeat(32)])
 const env={active:{key:'fixture',expires:Infinity,taskEnabled:true},stagedRetention,
  withheld:new Set(),deferredRemote:new Set(),policyMode:true,needsRetention:true,policyAvailable:true,
  el:()=>({textContent:'',dataset:{}}),status:()=>{},siteBox:{open:false},
  syncMemories:async()=>{calls.push('ordinary');if(calls.includes('policy')&&clear)stagedRetention.clear()},
  syncRemoteAIWrites:async()=>{},syncTasks:async()=>2,syncAssociations:async()=>3,
  syncRetention:async()=>{calls.push('policy');return false},
  refreshPrivateSiteAfterSync:async()=>{},siteTaskReady:false,siteV2Ready:false,
  verified:undefined,policyAssociationRev:0}
 // The real association function writes this revision after committing its snapshot.
 env.syncAssociations=async()=>{env.policyAssociationRev=3;return 3}
 vm.createContext(env)
 const task=vm.runInContext(fn+';sync()',env)
 if(clear)await task
 else await assert.rejects(task,/保留方式尚未确认/)
 assert.deepEqual(calls,['ordinary','policy','ordinary'])
}
;(async()=>{await run(true);await run(false);console.log('PASS retention transition orders policy before ordinary resync and fails closed')})().catch(e=>{console.error(e);process.exit(1)})
