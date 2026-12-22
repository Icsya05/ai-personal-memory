const assert=require('node:assert/strict')
const {exchange,derive}=require('../personal_memory/web/cloud.js')
async function run(){
  const binding='test/restore',key=await derive('test-only',binding)
  const device=()=>({binding,key,rev:0,base:{}})
  let cloud={rev:0}, reject=false
  const rpc=async(n,a)=>{
    if(n==='shiyi_read')return cloud
    if(reject){reject=false;return {ok:false}}
    assert.equal(a.expected,cloud.rev)
    cloud={rev:cloud.rev+1,payload:a.payload}
    return {ok:true,rev:cloud.rev}
  }
  const id='c'.repeat(32), original={id,topic:'运动',text:'我喜欢游泳',kind:'preference',occurred_on:'2025-01-01'}
  const tomb={id,deleted:true}, pc=device(), phone=device()
  const sync=async(s,records,ok=true)=>{
    let batch=[]
    const next=await exchange(s,records,rpc,async rows=>{batch=rows;return ok})
    Object.assign(s,next);return batch
  }
  await sync(pc,[original]);await sync(phone,[])
  await sync(pc,[tomb])
  assert.deepEqual(await sync(phone,[original]),[tomb])
  reject=true
  const backup=[{...original,restoring:true}]
  const failed=await sync(pc,backup,false)
  const retry=await sync(pc,backup)
  assert.deepEqual(failed,retry)
  const recovered=retry.find(r=>r.recoveredFrom===id)
  assert.ok(recovered && recovered.id!==id && recovered.text===original.text)
  const fresh=await sync(device(),[])
  assert.equal(fresh.filter(r=>!r.deleted).length,1)
  assert.ok(fresh.every(r=>!r.restoring&&!r.recoveredFrom))
  assert.equal((await sync(phone,[tomb]))[0].id,recovered.id)
  const rev=cloud.rev
  await sync(device(),backup)
  assert.equal(cloud.rev,rev)
  const updated={...recovered,text:'我喜欢潜水'}
  await sync(phone,[tomb,updated])
  const old=[{...recovered,restoring:true}]
  const merged=await sync(device(),old)
  assert.ok(merged.some(r=>r.superseded&&r.text===original.text))
  assert.ok(merged.some(r=>r.text===updated.text))
  const keep=await sync(device(),[{id:updated.id,deleted:true,restoring:true}])
  assert.ok(keep.some(r=>r.id===updated.id&&r.text===updated.text))
  const newer={...original,id:'e'.repeat(32),text:'我不喜欢游泳'}
  await sync(device(),[newer])
  const restoredAgain=await sync(device(),[{...original,id:'f'.repeat(32),restoring:true}])
  assert.ok(restoredAgain.some(r=>r.id==='f'.repeat(32)&&r.superseded))
  assert.ok(restoredAgain.some(r=>r.id===newer.id&&!r.superseded))
  console.log('PASS offline deletion, explicit restore, CAS retry, lost commit, no duplicate, stale backup versions and tombstones')
}
run().catch(e=>{console.error(e);process.exitCode=1})
