const assert=require('node:assert/strict');
const {quotaFor,sizeLimit,clearLimit,crypt,derive}=require('../personal_memory/web/cloud.js');
(async()=>{
 const MiB=1048576;
 assert.deepEqual(quotaFor({}),{});
 assert.throws(()=>quotaFor({account_payload_limit:1,effective_payload_limit:1}));
 const quota=quotaFor({account_payload_limit:MiB,effective_payload_limit:2*MiB});
 const key=await derive('fixture','fixture'),base={binding:'fixture',key,capacityBytes:16*MiB};
 assert.equal(sizeLimit({...base,...quota}),2*MiB);
 assert.equal(sizeLimit({...base,...quota,effectiveLimit:MiB}),MiB);
 assert.equal(clearLimit({...base,...quota,effectiveLimit:MiB}),24*MiB);
 const records=Array.from({length:180},(_,i)=>({id:String(i),text:'汉'.repeat(2200)}));
 await assert.rejects(()=>crypt({...base,...quota,effectiveLimit:MiB},1,records,true),/超过/);
 const payload=await crypt({...base,allowCompression:true,compressed:true},1,records,true);
 const restored=await crypt({...base,...quota,effectiveLimit:MiB},1,payload,false);
 assert.deepEqual(restored,records);
 console.log('PASS account limits, grandfather limit, oversized write and old compressed read');
})().catch(e=>{console.error(e);process.exitCode=1});
