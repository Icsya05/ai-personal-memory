const assert=require("node:assert/strict")
const {exchange}=require("../personal_memory/web/cloud.js")
async function run(){
  let cloud={rev:0}
  const rpc=async(name,a)=>{
    if(name==="shiyi_read")return cloud
    assert.ok(a.payload.length<=4194304)
    cloud={rev:cloud.rev+1,payload:a.payload}
    return {ok:true,rev:cloud.rev}
  }
  const state=()=>({base:{},rev:0,binding:"test/fake",key:Buffer.alloc(32,7).toString("base64")})
  const fixture=Array.from({length:3000},(_,i)=>({id:i.toString(16).padStart(32,"0"),topic:"范例",kind:"experience",
    text:i+" 虚构的学习过程记录。".repeat(43),occurred_on:"2025-01-01"}))
  const source=state()
  const commit=async()=>true
  await assert.rejects(exchange(source,fixture,rpc,commit),/4 MiB/)
  assert.equal(cloud.rev,0)
  source.allowCompression=true
  const synced=await exchange(source,fixture,rpc,commit)
  assert.ok(synced.compressed)
  let result=[]
  const copy=await exchange(state(),[],rpc,async rows=>{result=rows;return true})
  assert.equal(result.length,fixture.length)
  assert.equal(result.at(-1).text,fixture.at(-1).text)
  assert.ok(copy.compressed)
  result[0].text="updated"
  await exchange(copy,result,rpc,commit)
  const latest=await exchange(synced,fixture,rpc,async changes=>{
    assert.deepEqual(changes.map(m=>m.text),["updated"])
    return true
  })
  const saved=cloud.rev
  await assert.rejects(exchange(latest,fixture.map(m=>({...m,text:m.text.repeat(3)})),rpc,commit),/6 MiB/)
  assert.equal(cloud.rev,saved)
  console.log("PASS opt-in compression, second client, edit, bounds",Buffer.byteLength(JSON.stringify(fixture)),cloud.payload.length)
}
run().catch(e=>{console.error(e);process.exitCode=1})
