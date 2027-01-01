const assert=require('node:assert/strict');
const {exchangeAssociations,derive}=require('../personal_memory/web/cloud.js');
(async()=>{
  const key=await derive('synthetic association password','fixture/account');
  const session={key,binding:'fixture/account'};
  let remote={rev:0},local={rev:0,rows:[],base:{}},writes=0;
  const rpc=async(name,args)=>{
    if(name==='shiyi_association_read')
      return args.known===remote.rev?{rev:remote.rev}:remote;
    assert.equal(name,'shiyi_association_put');
    assert.equal(args.expected,remote.rev);
    remote={rev:remote.rev+1,payload:args.payload};writes++;
    return {ok:true,rev:remote.rev};
  };
  const commit=async next=>{local=next;return true};
  const first=await exchangeAssociations(session,local,rpc,commit);
  assert.equal(first.rev,1);assert.equal(first.publish,true);assert.equal(writes,1);
  assert.equal(local.rows.length,0);
  const second=await exchangeAssociations(session,local,rpc,commit);
  assert.equal(second.rev,1);assert.equal(writes,1);
  console.log('PASS first empty association snapshot and idempotent subsequent sync');
})().catch(e=>{console.error(e);process.exitCode=1});
