const assert=require('node:assert/strict');
const {planSiteTaskLinks}=require('../personal_memory/web/cloud.js');
const task='TABCDEF123456', memory='a'.repeat(32), request='30000000-0000-4000-8000-000000000003';
const op={request_id:request,task_id:task,ref_id:memory,queued_at:'2026-12-31T07:00:00Z'};
const state={rows:[]},tasks={rows:[{id:task,status:'active'}]},ordinary={records:[{id:memory,subject:'self',occurred_on:'2026-12-30'}]};
let plan=planSiteTaskLinks(state,tasks,ordinary,[op]);
assert.equal(plan.rows.length,1);assert.equal(plan.outcomes[0].outcome,'applied');
assert.equal(state.rows.length,0);
assert.equal(planSiteTaskLinks({rows:plan.rows},tasks,ordinary,[op]).rows.length,1);
assert.equal(planSiteTaskLinks(state,tasks,{records:[]},[op]).outcomes[0].outcome,'conflict');
assert.equal(planSiteTaskLinks(state,{rows:[]},ordinary,[op]).outcomes[0].outcome,'conflict');
assert.equal(planSiteTaskLinks({rows:[{id:plan.rows[0].id,deleted:true}]},tasks,ordinary,[op]).outcomes[0].outcome,'conflict');
assert.throws(()=>planSiteTaskLinks(state,tasks,ordinary,[{...op,ref_id:'bad'}]));
for(const change of [{subject:'other'},{task_inactive:true},{superseded:true},{deleted:true},
  {valid_until:'2020-01-01'},{occurred_on:'2099-01-01'},{occurred_on:undefined}]){
  const records=[{...ordinary.records[0],...change}];
  const rejected=planSiteTaskLinks(state,tasks,{records},[op],'2026-12-31');
  assert.equal(rejected.outcomes[0].outcome,'conflict');
  assert.equal(rejected.rows.length,0);
}
console.log('PASS explicit links, replay, missing parents, tombstones and malformed requests');
