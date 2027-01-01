const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../personal_memory/web/cloud.js'),'utf8');
const sync=source.slice(source.indexOf('async function sync(){'),source.indexOf('async function forgotPassword()'));
async function run(publish,revision,changed=false){
  const calls=[];
  const active={key:'fixture',generation:'g',taskEnabled:true};
  const state={stamp:7,rev:revision};
  const box={open:false};
  const env={active,withheld:new Set(),deferredRemote:new Set(),policyAssociationRev:0,policyAvailable:false,policyMode:false,needsRetention:false,
    siteTaskReady:true,siteV2Ready:true,phone:false,siteBox:box,
    verified:{generation:'g',stamp:7},
    el:()=>({textContent:'',dataset:{}}),status:()=>{},siteInfo:()=>{},
    sameAccount:(a,b)=>a.generation===b.generation,rpcFor:()=>()=>{},
    bridge:async op=>op==='Session'?active:state,
    prepareRetention:async()=>{},syncMemories:async()=>{},syncRemoteAIWrites:async()=>{},
    syncTasks:async()=>2,syncStructuredTaskInbox:async()=>({rev:2}),
    syncAssociations:async()=>{env.policyAssociationRev=3;return publish?3:0},
    refreshPrivateSiteAfterSync:async()=>{},publishAssociations:async()=>calls.push('publish'),
    syncSiteTaskLinkInbox:async()=>{calls.push('inbox');return changed},setTimeout:fn=>fn(),wake:()=>calls.push('serialized wake')};
  await vm.runInNewContext(sync+'; sync()',env);
  return calls;
}
(async()=>{
  assert.deepEqual(await run(false,3),['inbox']);
  assert.deepEqual(await run(true,3),['publish','inbox']);
  assert.deepEqual(await run(false,4),[]);
  assert.deepEqual(await run(false,3,true),['inbox','serialized wake']);
  console.log('PASS inbox wakes without republishing; stale link revision is rejected');
})().catch(e=>{console.error(e);process.exitCode=1});
