// Optional compatibility test. Pass a private worker checkout's lib/shiyi.mjs path.
const {pathToFileURL}=require('node:url')
const {exchange}=require('../personal_memory/web/cloud.js')
const assert=require("node:assert/strict")
async function run(){
  const {vault}=await import(pathToFileURL(process.argv[2]))
  for(const n of [3,2400]){
    let remote={rev:0}
    const rpc=async(name,a)=>{
      if(name==='shiyi_read')return remote
      remote={rev:remote.rev+1,payload:a.payload}
      return {ok:true,rev:remote.rev}
    }
    const s={binding:'test/fiction',base:{},key:Buffer.alloc(32,6).toString('base64'),rev:0,allowCompression:true}
    const rows=Array.from({length:n},(_,i)=>({id:i.toString(16).padStart(32,'0'),kind:'exercise',
      text:'示例'.repeat(220),occurred_on:'2026-01-01',topic:'模拟',method:'单次扫描，保留计数'}))
    const next=await exchange(s,rows,rpc,async()=>true)
    const doc=await vault(s,remote.rev,remote.payload)
    assert.equal(doc.compressed,n>3)
    assert.equal(doc.rows.at(-1).text,rows.at(-1).text)
    doc.rows.push({...rows[0],id:'b'.repeat(32),text:'from plugin'})
    remote={rev:2,payload:await vault(s,2,doc,true)}
    await exchange(next,rows,rpc,async changes=>{
      assert.equal(changes.length,1)
      assert.equal(changes[0].text,"from plugin")
      return true
    })
  }
  console.log('PASS client -> worker -> client, legacy and compressed')
}
run().catch(e=>{console.error(e);process.exitCode=1})
