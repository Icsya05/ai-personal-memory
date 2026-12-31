const assert=require('node:assert/strict');
const {exchangeTasks,derive}=require('../personal_memory/web/cloud.js');
(async()=>{
 const id='T123456789ABC',root='a'.repeat(32),child='b'.repeat(32),stamp='2026-12-30T00:00:00.000Z';
 const header={id,title:'Fixture',goal:'Practice',status:'active',updated_at:stamp};
 const main={id:root,task_id:id,kind:'milestone',title:'Root',body:'Criteria',occurred_on:'2026-12-30',milestone_state:'active',updated_at:stamp};
 const sub={...main,id:child,title:'Child',body:'【所属阶段：'+root+'】\nChild criteria'};
 const session={binding:'fixture',key:await derive('fixture','fixture')};let cloud={rev:0};
 const rpc=async(name,args)=>{
  if(name==='shiyi_task_read')return {rev:cloud.rev,...(args.known!==cloud.rev&&cloud.payload?{payload:cloud.payload}:{})};
  assert.equal(name,'shiyi_task_put');if(args.expected!==cloud.rev)return {ok:false};
  cloud={rev:cloud.rev+1,payload:args.payload};return {ok:true,rev:cloud.rev};
 };
 const sync=async state=>exchangeTasks(session,state,rpc,async data=>{Object.assign(state,data);return true});
 const left={rows:[header,main,sub]};await sync(left);
 const right=structuredClone(left);
 left.rows.find(r=>r.id===root).body='Left root';
 right.rows.find(r=>r.id===root).body='Right root';
 await sync(left);await sync(right);await sync(left);
 const fork=left.rows.find(r=>r.status==='paused');assert.ok(fork);
 const forkRoot=left.rows.find(r=>r.task_id===fork.id&&r.title==='Root');
 const forkChild=left.rows.find(r=>r.task_id===fork.id&&r.title==='Child');
 assert.ok(forkRoot&&forkChild);
 assert.equal(forkChild.body,'【所属阶段：'+forkRoot.id+'】\nChild criteria');
 assert.ok(left.rows.find(r=>r.id===child).body.includes(root));
 console.log('PASS hierarchy survives encrypted sync and conflict-copy ID remapping');
})().catch(e=>{console.error(e);process.exitCode=1});
