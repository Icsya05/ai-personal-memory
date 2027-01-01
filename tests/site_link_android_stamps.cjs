const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const {planSiteTaskLinks}=require('../personal_memory/web/cloud.js');
const source=fs.readFileSync(require.resolve('../personal_memory/web/cloud.js'),'utf8');
const fn=source.slice(source.indexOf('async function syncSiteTaskLinkInbox()'),
                      source.indexOf('async function syncStructuredTaskInbox()'));
async function run(revoke){
  const task='TABCDEF123456',id='a'.repeat(32);
  const op={request_id:'30000000-0000-4000-8000-000000000003',task_id:task,ref_id:id,
            queued_at:'2026-12-31T07:00:00Z'};
  const session={generation:'g',taskEnabled:true},calls=[];
  const bridge=async name=>({
    Session:session,Stamp:{stamp:'memory-stamp'},Taskstamp:{stamp:'task-stamp'},
    Read:{stamp:'memory-stamp',records:[{id,subject:'self',occurred_on:'2026-12-30'}]},
    Tasks:{stamp:'task-stamp',rows:[{id:task,status:'active'}]},
    Tasklinks:{stamp:'task-stamp',rev:1,rows:[]}
  })[name];
  let polls=0;
  const env={bridge,phone:true,planSiteTaskLinks,sameAccount:(a,b)=>a.generation===b.generation,
    rpcFor:()=>async()=>({operations:++polls>1&&revoke?[]:[op]}),
    exchangeAssociations:async(s,state,rpc,commit,verify)=>{
      if(!await verify())throw Error('authorization changed');
      await commit({rows:state.rows,rev:2});
    }};
  env.bridge=async (name,data)=>{if(name==='Tasklinkcommit'){calls.push(data);return {ok:true}}return bridge(name)};
  const result=await vm.runInNewContext(fn+'; syncSiteTaskLinkInbox()',env);
  return {result,calls};
}
(async()=>{
  const accepted=await run(false);
  assert.equal(accepted.result,true);assert.equal(accepted.calls.length,1);
  assert.equal(accepted.calls[0].stamp,'task-stamp');
  assert.equal(accepted.calls[0].ordinaryStamp,'memory-stamp');
  await assert.rejects(()=>run(true),/authorization changed/);
  console.log('PASS distinct Android stamps and revoked link authorization');
})().catch(e=>{console.error(e);process.exitCode=1});
