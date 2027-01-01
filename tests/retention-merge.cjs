const assert=require('node:assert/strict');
const {merge}=require('../personal_memory/web/retention-merge.cjs');
const id='a'.repeat(32),x={id,retention:'task_only',change_id:'1'.repeat(32)},
  y={id,retention:'durable',change_id:'2'.repeat(32)},z={id,retention:'task_only',change_id:'3'.repeat(32)};
assert.deepEqual(merge([x],[],[]),[x]);
assert.deepEqual(merge([x],[y],[x]),[y]);
assert.deepEqual(merge([y],[x],[x]),[y]);
assert.deepEqual(merge([y],[y],[x]),[y]);
assert.throws(()=>merge([y],[z],[x]),/Concurrent/);
assert.throws(()=>merge([],[x],[x]),/Missing local/);
assert.throws(()=>merge([x],[],[x]),/Missing remote/);
assert.throws(()=>merge([{...x,body:'not allowed'}],[],[]),/Invalid/);
console.log('8 retention merge assertions passed');
