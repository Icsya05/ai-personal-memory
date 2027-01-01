const assert=require('node:assert/strict');
const {exchangeRetention,derive}=require('../personal_memory/web/cloud.js');
(async()=>{
 const key=await derive('synthetic retention password','fixture/account');
 const session={key,binding:'fixture/account',rev:4};
 const id='a'.repeat(32),change='b'.repeat(32),row={id,retention:'task_only',change_id:change};
 let remote={rev:0,enabled:false,blocked:[]}, writes=0;
 const rpc=async(name,args)=>{
   if(name==='shiyi_policy_read')return {...remote,payload:remote.payload};
   assert.equal(name,'shiyi_policy_put');
   if(args.expected!==remote.rev)return {ok:false};
   assert.equal(args.vault_rev,4);assert.equal(args.association_rev,2);assert.equal(args.task_revision,3);
   assert.ok(!args.payload.includes(change));
   remote={rev:remote.rev+1,enabled:true,payload:args.payload,blocked:args.blocked};writes++;
   return {ok:true,rev:remote.rev};
 };
 const device=(rows,inactive=[])=>{
   const s={stamp:1,rows,inactive};
   return {s,read:async()=>structuredClone(s),commit:async d=>{
     if(d.stamp!==s.stamp)return false;
     s.rows=structuredClone(d.rows);s.stamp++;return true;
   },verify:async stamp=>stamp===s.stamp};
 };
 const run=(d,base=[],r=rpc)=>exchangeRetention(session,base,d.read,d.commit,r,d.verify,2,3);
 const a=device([row]),b=device([]);
 let result=await run(a);assert.equal(result.rev,1);assert.equal(writes,1);
 result=await run(b);assert.deepEqual(b.s.rows,[row]);assert.equal(writes,1);
 b.s.inactive=[id];b.s.stamp++;
 result=await run(b,[row]);assert.equal(result.rev,2);assert.deepEqual(remote.blocked,[id]);
 result=await run(b,[row]);assert.equal(result.changed,false);assert.equal(writes,2);
 const durable={id,retention:'durable',change_id:'c'.repeat(32)};
 const concurrent={id,retention:'task_only',change_id:'d'.repeat(32)};
 a.s.rows=[durable];a.s.stamp++;
 const c=device([concurrent]);
 const same=await run(c,[{...row,change_id:'f'.repeat(32)}]);
 assert.deepEqual(same.rows,[row]);assert.deepEqual(c.s.rows,[row]);
 c.s.rows=[concurrent];
 await run(a,[row]);
 await assert.rejects(()=>run(c,[row]),/同时修改/);
 await assert.rejects(()=>exchangeRetention({...session,key:awaitKey()},[],b.read,b.commit,rpc,b.verify,2,3));
 function awaitKey(){return 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA='}
 console.log('retention sync: encrypted roundtrip, expiry update, idle, conflict and wrong key passed');
})().catch(e=>{console.error(e);process.exitCode=1});
