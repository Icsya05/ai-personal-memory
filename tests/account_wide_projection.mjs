import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {accountProjectionBatches}=createRequire(import.meta.url)('../personal_memory/web/cloud.js');
const today='2026-12-30';
const row=(i,overrides={})=>({id:i.toString(16).padStart(32,'0'),topic:'Knowledge '+i,text:'学习记录 '+i,kind:'knowledge',subject:'self',occurred_on:today,...overrides});
const flatten=x=>x.batches.flat();
test('full scope includes every eligible record and newly added records with no 100-record cutoff',()=>{
 const rows=Array.from({length:170},(_,i)=>row(i+1));
 assert.equal(flatten(accountProjectionBatches(rows,{scope:'all_self'},today)).length,170);
 const latest=[...rows,row(171)];
 assert.equal(flatten(accountProjectionBatches(latest,{scope:'all_self'},today)).length,171);
 assert.equal(flatten(accountProjectionBatches(latest,{scope:'selected',ids:[row(1).id]},today)).length,1);
});
test('projection retains complete ordinary text and metadata, splits by UTF8 bytes',()=>{
 const rows=Array.from({length:50},(_,i)=>row(i+1,{text:'测试'.repeat(3800)}));
 const p=accountProjectionBatches(rows,{scope:'all_self'},today);
 assert.ok(p.batches.length>1);
 assert.ok(p.batches.every(b=>Buffer.byteLength(JSON.stringify(b))<=224*1024));
 assert.equal(flatten(p).length,50);
 assert.equal(flatten(p)[0].text.length,7600);
});
test('excluded, deleted, archived, future and clear credential records are not projected',()=>{
 const rows=[row(1),row(2,{deleted:true}),row(3,{subject:'other'}),row(4,{superseded:true}),row(5,{occurred_on:'2026-12-31'}),row(6,{valid_until:'2026-12-29'}),row(7,{topic:'登录密码',text:'secret'}),row(8,{topic:'课程报告填写用姓名与学号',text:'personal identifier'}),row(9,{valid_until:'2026-12-31'}),row(10)];
 const p=accountProjectionBatches(rows,{scope:'all_self',excluded:[row(10).id]},today);
 assert.deepEqual(flatten(p).map(r=>r.id),[row(1).id,row(9).id]);
 assert.equal(flatten(p)[1].valid_until,'2026-12-31');
});
