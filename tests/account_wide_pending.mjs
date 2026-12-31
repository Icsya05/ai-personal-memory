import {test} from 'node:test';import assert from 'node:assert/strict';import {createRequire} from 'node:module';
const {planPendingWrites}=createRequire(import.meta.url)('../personal_memory/web/cloud.js');
const today='2026-12-30',id='a'.repeat(32),id2='b'.repeat(32);
const row=(id,text)=>({id,subject:'self',topic:'ordinary',text,kind:'knowledge',occurred_on:today,valid_until:null});
const op=(request_id,operation,record,base_rev)=>({request_id,operation,record,base_rev});
test('append is durable-ID idempotent; stale correction does not overwrite newer record',()=>{
 const a=row(id,'first'),b=row(id2,'new'); const q=[op('1','append',b,2),op('2','replace',row(id,'lost edit'),1)];
 const plan=planPendingWrites([a],q,2,today);
 assert.deepEqual(plan.changes.map(r=>r.id),[id2]);assert.deepEqual(plan.outcomes.map(r=>r.outcome),['applied','conflict']);
 const repeat=planPendingWrites([a,b],q,3,today);
 assert.equal(repeat.changes.length,0);assert.deepEqual(repeat.outcomes.map(r=>r.outcome),['applied','conflict']);
});
test('valid correction and soft-delete preserve identity; duplicates conflict',()=>{
 const a=row(id,'first'),b=row(id2,'second');
 const plan=planPendingWrites([a,b],[op('1','replace',row(id,'updated'),2),op('2','delete',{id:id2},2),op('3','replace',row(id,'another update'),2)],2,today);
 assert.equal(plan.changes[0].text,'updated');assert.deepEqual(plan.changes[1],{id:id2,deleted:true});assert.deepEqual(plan.outcomes.map(x=>x.outcome),['applied','applied','conflict']);
});
