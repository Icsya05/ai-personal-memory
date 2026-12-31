import {readFile} from 'node:fs/promises';import {createRequire} from 'node:module';import {pathToFileURL} from 'node:url';import {join} from 'node:path';import {DatabaseSync} from 'node:sqlite';import assert from 'node:assert/strict';
import {createBackend,createD1Store,createHandler} from '../integrations/chatgpt-private/site-template/worker/index.js';
const reqmod=createRequire(process.env.SHIYI_PGLITE_FIXTURE_DIR?join(process.env.SHIYI_PGLITE_FIXTURE_DIR,'package.json'):import.meta.url);
const {PGlite}=await import(pathToFileURL(reqmod.resolve('@electric-sql/pglite')).href);
const {pgcrypto}=await import(pathToFileURL(reqmod.resolve('@electric-sql/pglite/contrib/pgcrypto')).href);
const {makeV2Connector,planPendingWrites}=createRequire(import.meta.url)('../personal_memory/web/cloud.js');
const db=new PGlite({extensions:{pgcrypto}}),d1=new DatabaseSync(':memory:');
const actor='owner-a',owner='10000000-0000-4000-8000-000000000001',origin='https://fixture.invalid',ref='a'.repeat(20);
const routes={
 shiyi_site_v2_begin:['$1,$2,$3,$4,$5::uuid',['instance_id','known','access_scope','access_permission','expected']],
 shiyi_site_v2_chunk:['$1::uuid,$2,$3::jsonb',['upload','part','records']],
 shiyi_site_v2_publish:['$1::uuid,$2,$3',['upload','parts','record_count']],
 shiyi_site_v2_list:['',[]],shiyi_site_v2_pending:['',[]],
 shiyi_site_v2_ack:['$1::uuid,$2,$3',['request_id','known','outcome']],
 shiyi_site_v2_claim:['$1,$2',['pair_code','instance_id']],
 shiyi_site_v2_renew:['$1,$2,$3::uuid',['refresh_token','instance_id','request_id']],
 shiyi_site_v2_recall:['$1,$2,$3',['capability','instance_id','query']],
 shiyi_site_v2_write:['$1,$2,$3::uuid,$4,$5,$6::jsonb',['capability','instance_id','request_id','operation','known','record']],
 shiyi_site_v2_revoke:['$1',['instance_id']]
};
async function rpc(name,b,who=null){
 if(!routes[name])throw Error('unexpected RPC');const [args,keys]=routes[name];
 await db.exec('set role '+(who?'authenticated':'anon'));
 try{await db.query("select set_config('request.jwt.claim.sub',$1,false)",[who??'']);await db.exec("select set_config('request.jwt.claims','{}',false)");
  return (await db.query('select public.'+name+'('+args+') as result',keys.map(k=>typeof b[k]==='object'&&b[k]!==null?JSON.stringify(b[k]):b[k]))).rows[0].result;
 }finally{await db.exec('reset role')}
}
try{
 await db.exec(await readFile(new URL('./fixtures/account_wide_auth.sql',import.meta.url),'utf8'));
 for(const file of ['private_pairing_hardened_candidate.sql','account_wide_projection_v2.sql'])await db.exec(await readFile(new URL('../integrations/chatgpt-private/sql-candidate/'+file,import.meta.url),'utf8'));
 d1.exec(await readFile(new URL('../integrations/chatgpt-private/site-template/drizzle/0000_private_site_links.sql',import.meta.url),'utf8'));
 const d1api={prepare(sql){const stmt=d1.prepare(sql);let args;return {bind(...x){args=x;return this},async first(){return stmt.get(...args)??null},async run(){return {meta:{changes:Number(stmt.run(...args).changes)}}}}}};
 let now=100;
 const handler=createHandler({store:createD1Store(d1api),key:'a'.repeat(64),clock:()=>now,
 backend:createBackend('https://'+ref+'.supabase.co','sb_publishable_'+'b'.repeat(25),async(url,opt)=>{
  const name=new URL(url).pathname.split('/').at(-1);
  try{return Response.json(await rpc(name,JSON.parse(opt.body)))}catch(e){return Response.json({error:'denied'},{status:403})}
 })});
 const request=(path,body,a=actor)=>new Request(origin+path,{method:body===undefined?'GET':'POST',headers:{'oai-authenticated-user-id':a,...(body===undefined?{}:{origin,'content-type':'application/json'})},...(body===undefined?{}:{body:JSON.stringify(body)})});
 async function call(name,args,who=actor){const r=await (await handler(request('/mcp',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}},who))).json();assert(!r.result.isError,JSON.stringify(r));return JSON.parse(r.result.content[0].text)}
 let session={binding:'fixture/'+owner,generation:'g',rev:1,key:'fixture',access:'fixture'};
 let snapshot={stamp:1,records:Array.from({length:170},(_,i)=>({id:(i+1).toString(16).padStart(32,'0'),topic:'fixture',text:'record '+(i+1),kind:'knowledge',subject:'self',occurred_on:'2026-12-29'}))};
 const native=makeV2Connector({getSession:async()=>session,getVerified:()=>({generation:session.generation,stamp:snapshot.stamp}),read:async()=>snapshot,readStamp:async()=>snapshot.stamp,date:()=> '2026-12-30',rpc:(s,n,b)=>rpc(n,b,owner)});
 const status=await (await handler(request('/api/status'))).json();
 const preview=await native.preview({scope:'all_self',permission:'writer'});assert.equal(preview.projection.count,170);
 const pairing=await native.create(status.instance,preview,true);
 assert.equal((await handler(request('/api/link',{code:pairing.code}))).status,200);
 assert.equal((await call('shiyi_recall',{query:'record 170'})).evidence[0].text,'record 170');
 await db.exec("update shiyi_remote_private.v2_links set cap_expires=clock_timestamp()-interval '1 second'");
 now=2000;assert.equal((await call('shiyi_recall',{query:'record 170'})).evidence[0].text,'record 170');
 const receipt=await call('shiyi_remember',{topic:'fixture',text:'GPT write example',kind:'knowledge',occurred_on:'2026-12-29'});
 assert.equal(receipt.status,'queued');
 const ops=(await rpc('shiyi_site_v2_pending',{},owner)).operations;assert.equal(ops.length,1);
 const plan=planPendingWrites(snapshot.records,ops,session.rev,'2026-12-30');assert.equal(plan.changes.length,1);
 snapshot={stamp:2,records:[...snapshot.records,...plan.changes]};
 session={...session,rev:2};await db.exec("update shiyi_private.vaults set rev=2 where owner='"+owner+"'");
 await native.refresh();
 for(const ack of plan.outcomes)await rpc('shiyi_site_v2_ack',{request_id:ack.request_id,outcome:ack.outcome,known:session.rev},owner);
 assert.equal((await call('shiyi_recall',{query:'GPT write example'})).evidence[0].text,'GPT write example');
 async function applyPending(){
  const operations=(await rpc('shiyi_site_v2_pending',{},owner)).operations;
  const plan=planPendingWrites(snapshot.records,operations,session.rev,'2026-12-30');
  assert.ok(plan.changes.length);
  const changed=new Set(plan.changes.map(r=>r.id));
  snapshot={stamp:snapshot.stamp+1,records:[...snapshot.records.filter(r=>!changed.has(r.id)),...plan.changes]};
  session={...session,rev:session.rev+1};await db.query("update shiyi_private.vaults set rev=$1 where owner=$2",[session.rev,owner]);
  await native.refresh();for(const a of plan.outcomes)await rpc('shiyi_site_v2_ack',{request_id:a.request_id,outcome:a.outcome,known:session.rev},owner);
 }
 const found=await call('shiyi_recall',{query:'GPT write example'}),entry=found.evidence[0];
 const updated=await call('shiyi_update',{...entry,text:'corrected GPT record',expected_revision:found.vault_revision});
 assert.equal(updated.status,'queued');await applyPending();assert.equal((await call('shiyi_recall',{query:'corrected GPT record'})).evidence[0].text,'corrected GPT record');
 const forgotten=await call('shiyi_forget',{id:entry.id,expected_revision:session.rev});assert.equal(forgotten.status,'queued');await applyPending();
 assert.equal((await call('shiyi_recall',{query:'corrected GPT record'})).evidence.length,0);

 await native.revoke(status.instance);
 const denied=await (await handler(request('/mcp',{jsonrpc:'2.0',id:2,method:'tools/call',params:{name:'shiyi_recall',arguments:{query:'fixture'}}}))).json();assert.equal(denied.result.isError,true);
 console.log('PASS actual PGlite + SQLite Site store + MCP + native sync planner: 170 records, renewal, write queued then sync/ack/read, revoke');
}catch(e){console.error(e.code??'',e.message);process.exitCode=1}finally{d1.close();await db.close()}
