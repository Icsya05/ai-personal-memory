const test=require('node:test'),assert=require('node:assert/strict');
const {planTaskPendingWrites}=require('../personal_memory/web/cloud.js');
const time='2026-12-30T07:00:00.000Z',day='2026-12-30';
const op=(n,operation,record,base_rev=0)=>({request_id:'00000000-0000-4000-8000-'+String(n).padStart(12,'0'),operation,record,base_rev,queued_at:time});
test('remote operations produce actual task rows, are atomic and retry safely',async()=>{
 const create=op(1,'create_task',{title:'Fictional ceramics',goal:'Learn clay',occurred_on:day,
   milestones:[{title:'Prepare',body:'Practice one sample',milestone_state:'active'},{title:'Glaze',body:'Observe results',milestone_state:'planned'}]});
 const invalid=op(2,'create_task',{...create.record,milestones:[{title:'Not done',body:'Unverified',milestone_state:'done'}]});
 const a=await planTaskPendingWrites([], [create,invalid],0);
 assert.equal(a.rows.length,3);assert.deepEqual(a.outcomes.map(x=>x.outcome),['applied','conflict']);
 const task=a.rows.find(x=>!x.task_id),milestone=a.rows.find(x=>x.title==='Prepare');
 assert.match(task.id,/^T[A-F0-9]{12}$/);assert.equal(a.rows.filter(x=>x.kind==='milestone').length,2);
 const retry=await planTaskPendingWrites(a.rows,[create],1);
 assert.equal(retry.rows.length,3);assert.equal(retry.outcomes[0].outcome,'applied');
 assert.deepEqual(retry.rows,a.rows);
 const stale=op(3,'update_task',{task_id:task.id,goal:'Stale'},0);
 const change=op(4,'update_task',{task_id:task.id,goal:'Learn all techniques'},1);
 const progress=op(5,'add_progress',{task_id:task.id,title:'Tried a sample',body:'One correct result',occurred_on:day,next_step:'Compare glaze'},1);
 const status=op(6,'set_milestone',{task_id:task.id,entry_id:milestone.id,milestone_state:'done',evidence:'User confirmed practice'},1);
 const wrong=op(7,'set_milestone',{task_id:task.id,entry_id:milestone.id,milestone_state:'done'},1);
 const result=await planTaskPendingWrites(a.rows,[stale,change,progress,wrong,status],1);
 assert.deepEqual(result.outcomes.map(x=>x.outcome),['conflict','applied','applied','conflict','applied']);
 assert.equal(result.rows.length,4);
 assert.equal(result.rows.find(x=>x.id===task.id).goal,'Learn all techniques');
 assert.equal(result.rows.find(x=>x.id===milestone.id).milestone_state,'done');
 const again=await planTaskPendingWrites(result.rows,[change,progress,status],2);
 assert.deepEqual(again.rows,result.rows);
 assert.deepEqual(again.outcomes.map(x=>x.outcome),['applied','applied','applied']);
});
test('cannot modify missing task, mismatched milestone, or protected fields',async()=>{
 const original={id:'TABCDEF123456',title:'Synthetic',goal:'Original',status:'active',updated_at:time,label_rules:'Local labels'};
 const invalid=op(8,'update_task',{task_id:original.id,label_rules:'Not authorized'},1);
 const missing=op(9,'add_progress',{task_id:'T000000000000',title:'Missing',body:'No parent',occurred_on:day},1);
 const wrong=op(10,'set_milestone',{task_id:original.id,entry_id:'a'.repeat(32),milestone_state:'active'},1);
 const r=await planTaskPendingWrites([original],[invalid,missing,wrong],1);
 assert.deepEqual(r.outcomes.map(x=>x.outcome),['conflict','conflict','conflict']);
 assert.equal(r.rows[0].label_rules,'Local labels');
});

test('competing writes against the same base do not silently overwrite',async()=>{
 const header={id:'TABCDEF123456',title:'Synthetic',goal:'Original',status:'active',updated_at:time};
 const one=op(11,'update_task',{task_id:header.id,goal:'First'},1);
 const two=op(12,'update_task',{task_id:header.id,goal:'Second'},1);
 const r=await planTaskPendingWrites([header],[one,two],1);
 assert.equal(r.rows[0].goal,'First');
 assert.deepEqual(r.outcomes.map(x=>x.outcome),['applied','conflict']);
});

test('legacy noncanonical queue items conflict atomically without stalling the next request',async()=>{
 const header={id:'TABCDEF123456',title:'Clay',goal:'Practice',status:'active',updated_at:time};
 const input={task_id:header.id,title:'Step',body:'Work',occurred_on:day};
 const items=[
   op(20,'add_progress',{...input,next_step:' \t'},1),
   op(21,'update_task',{task_id:header.id,title:'Clay\n'},1),
   op(22,'create_task',{title:'Kiln',goal:'Fire',occurred_on:day,milestones:[
     {title:'Trial',body:'Good',milestone_state:'active'},
     {title:'Test',body:'\u001cSample\u3000',milestone_state:'planned'}]},1),
   op(23,'add_progress',{...input,body:'\u0085'},1),
   op(24,'add_progress',{...input,body:'Line one\n  Line two'},1)
 ];
 const r=await planTaskPendingWrites([header],items,1);
 assert.deepEqual(r.outcomes.map(x=>x.outcome),['conflict','conflict','conflict','conflict','applied']);
 assert.equal(r.rows.length,2);
 assert.deepEqual(r.rows[0],header);
 assert.equal(r.rows[1].body,'Line one\n  Line two');
});
