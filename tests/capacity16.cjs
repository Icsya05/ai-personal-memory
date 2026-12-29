const assert=require('node:assert/strict')
const {exchange}=require('../personal_memory/web/cloud.js')
const FOUR=4*1024*1024,SIXTEEN=16*1024*1024
const rows=n=>Array.from({length:n},(_,i)=>({id:i.toString(16).padStart(32,'0'),topic:'fixture',kind:'experience',text:('x'.repeat(7000)+i),occurred_on:'2026-01-01'}))
const state=()=>({base:{},rev:0,binding:'test/fake',key:Buffer.alloc(32,7).toString('base64')})
;(async()=>{
 let remote={rev:0},calls=[]
 const rpc=async(name,args)=>{
  calls.push(name)
  if(name==='shiyi_read'){
    const {rev,payload}=remote
    return {rev,max_payload_bytes:SIXTEEN,requires_capacity:!!payload&&payload.length>FOUR,payload:args.known===rev||payload?.length>FOUR?null:payload}
  }
  if(name==='shiyi_read_capacity')return {...remote,max_payload_bytes:SIXTEEN}
  if(name==='shiyi_put_capacity'){
    assert.ok(args.payload.length<=SIXTEEN);assert.equal(args.expected,remote.rev)
    remote={rev:remote.rev+1,payload:args.payload};return {ok:true,rev:remote.rev}
  }
  throw Error('unexpected '+name)
 }
 const fixture=rows(1450)
 const updated=await exchange(state(),fixture,rpc,async()=>true)
 assert.ok(remote.payload.length>FOUR&&remote.payload.length<SIXTEEN)
 assert.equal(updated.capacityBytes,SIXTEEN);assert.ok(calls.includes('shiyi_put_capacity'))
 assert.equal(updated.compressed,undefined)
 let received=[]
 const copied=await exchange(state(),[],rpc,async changes=>{received=changes;return true})
 assert.ok(calls.includes('shiyi_read_capacity'));assert.equal(received.length,fixture.length)
 assert.equal(received.at(-1).text,fixture.at(-1).text);assert.equal(copied.capacityBytes,SIXTEEN)
 const before=remote.rev
 await assert.rejects(exchange(state(),rows(1900),rpc,async()=>true),/16 MiB/)
 assert.equal(remote.rev,before)
 let legacyPut=false
 await assert.rejects(exchange(state(),fixture,async(name)=>{if(name==='shiyi_read')return {rev:0};legacyPut=true;throw Error('unexpected write')},async()=>true),/4 MiB/)
 assert.equal(legacyPut,false)
 const idle=await exchange({...copied,capacityBytes:FOUR},received,rpc,async()=>{throw Error('unexpected commit')})
 assert.equal(idle.capacityBytes,SIXTEEN)
 // Compression can hold more original text, but decompression remains bounded.
 const repeated=n=>Array.from({length:n},(_,i)=>({id:i.toString(16).padStart(32,'0'),topic:'fixture',kind:'experience',text:'汉'.repeat(7400)+i,occurred_on:'2026-01-01'}))
 let compressedRemote={rev:0}
 const compressedRpc=async(name,a)=>{
   if(name==='shiyi_read')return {...compressedRemote,max_payload_bytes:SIXTEEN}
   if(name==='shiyi_put_capacity'){compressedRemote={rev:compressedRemote.rev+1,payload:a.payload};return {ok:true,rev:compressedRemote.rev}}
   throw Error('unexpected compressed RPC '+name)
 }
 const compressState={...state(),allowCompression:true}
 const big=repeated(1050)
 const compressed=await exchange(compressState,big,compressedRpc,async()=>true)
 assert.equal(compressed.compressed,true)
 let downloaded=[]
 await exchange(state(),[],compressedRpc,async r=>{downloaded=r;return true})
 assert.equal(downloaded.length,big.length);assert.equal(downloaded.at(-1).text,big.at(-1).text)
 const saved=compressedRemote.rev
 await assert.rejects(exchange(compressed,repeated(1200),compressedRpc,async()=>true),/24 MiB/)
 assert.equal(compressedRemote.rev,saved)
 console.log('PASS negotiated 16 MiB ordinary sync, v2 large read/write, overflow and legacy cap, idle metadata, bounded compression')

})().catch(e=>{console.error(e);process.exitCode=1})
