import {execFileSync} from 'node:child_process';
import {dirname,resolve} from 'node:path';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {join} from 'node:path';
import assert from 'node:assert/strict';
import {createHandler} from '../integrations/chatgpt-private/site-template/worker/index.js';
const require=createRequire(process.env.SHIYI_PGLITE_FIXTURE_DIR?join(process.env.SHIYI_PGLITE_FIXTURE_DIR,'package.json'):import.meta.url);
const {PGlite}=await import(pathToFileURL(require.resolve('@electric-sql/pglite')).href);
const {pgcrypto}=await import(pathToFileURL(require.resolve('@electric-sql/pglite/contrib/pgcrypto')).href);
const {exchangeAssociations,publishAssociations,exchangeTasks,exchangeTaskInbox,derive}=createRequire(import.meta.url)('../personal_memory/web/cloud.js');
const db=new PGlite({extensions:{pgcrypto}});
const A='10000000-0000-4000-8000-000000000001',B='20000000-0000-4000-8000-000000000002',site='d'.repeat(32);
const H={id:'TABCDEF123456',title:'Synthetic project',goal:'Learn ceramics',status:'active',updated_at:'2026-12-30T07:00:00.000Z'};
const M={id:'a'.repeat(32),task_id:H.id,kind:'milestone',title:'First stage',body:'Practice',occurred_on:'2026-12-30',milestone_state:'active',updated_at:H.updated_at};
const call=async(q,p=[]) => (await db.query(q,p)).rows[0].r;
async function native(owner,q,p=[]){await db.exec('set role authenticated');try{await db.query("select set_config('request.jwt.claim.sub',$1,false)",[owner]);await db.exec("select set_config('request.jwt.claims','{}',false)");return await call(q,p)}finally{await db.exec('reset role')}}
async function remote(q,p=[]){await db.exec('set role anon');try{return await call(q,p)}finally{await db.exec('reset role')}}
const load=async p=>db.exec(await readFile(new URL(p,import.meta.url),'utf8'));
const budget=()=>call("select used_bytes::int r from shiyi_quota_private.budget");
try{
 await load('./fixtures/account_wide_auth.sql');
 await db.exec("alter table shiyi_private.vaults add column ciphertext text not null default repeat('x',40)");
 for(const path of ['../supabase/tasks.sql','../supabase/references.sql','../integrations/chatgpt-private/sql-candidate/private_pairing_hardened_candidate.sql','../integrations/chatgpt-private/sql-candidate/account_wide_projection_v2.sql','../integrations/chatgpt-private/sql-candidate/structured_task_v1.sql','../integrations/chatgpt-private/sql-candidate/structured_reference_v1.sql','../supabase/shared-storage-budget-v2-candidate.sql'])await load(path);
 const initial=await budget();
 await load('../supabase/associations-v1-candidate.sql');
 assert.equal(await budget(),initial);
 const read='select public.shiyi_association_read(-1) r';
 await assert.rejects(remote(read));
 for(const jwt of [{client_id:'third-party'},{is_anonymous:true}]){
  await db.exec('set role authenticated');
  await db.query("select set_config('request.jwt.claim.sub',$1,false),set_config('request.jwt.claims',$2,false)",[A,JSON.stringify(jwt)]);
  await assert.rejects(call(read));
  await assert.rejects(call("select public.shiyi_association_put(0,repeat('x',50)) r"));
  await db.exec('reset role');
 }
 const session={binding:'test/'+A,key:await derive('synthetic-password',A),rev:1,taskEnabled:true};
 const rpc=(name,args)=>native(A,'select public.'+name+'('+Object.keys(args).map((k,i)=>'$'+(i+1)+(Array.isArray(args[k])?'::jsonb':'')).join(',')+') as r',Object.values(args).map(x=>Array.isArray(x)?JSON.stringify(x):x));
 const save=x=>async data=>{Object.assign(x,data);return true};
 const t2={...H,id:'T222222222222',title:'Second task'};
 const pc={rows:[H,t2,M]},mobile={rows:[]};
 const taskSync=x=>exchangeTasks(session,x,rpc,save(x));
 const sync=x=>exchangeAssociations(session,x,rpc,save(x));
 const mid='3'.repeat(32),secret='4'.repeat(32);
 const edge=(n,parent=H,ref_id=mid)=>({id:'L'+n.repeat(32),kind:'link',ref_id,
   task_id:parent.id,occurred_on:'2025-01-01',updated_at:H.updated_at});
 const first=edge('1'),second=edge('2',t2),hidden=edge('3',H,secret);
 const laptop={rows:[first,second,hidden]},phone={rows:[]};
 await taskSync(pc);
 const before=await budget();
 await assert.rejects(exchangeAssociations(session,laptop,rpc,async()=>false));
 assert.equal((await native(A,read)).rev,1);
 assert.equal(await budget(),before+(await native(A,read)).payload.length);
 assert.equal((await native(B,read)).rev,0);
 assert.equal((await native(B,"select public.shiyi_association_put(1,repeat('b',80)) r")).ok,false);
 await assert.rejects(native(B,'select count(*) r from shiyi_associations.snapshots'));
 await sync(laptop);await sync(phone);
 assert.equal(phone.rev,1);
 assert.deepEqual(phone.rows,laptop.rows);
 if(process.env.SHIYI_LEGACY_CLOUD){
   const legacy=createRequire(import.meta.url)(process.env.SHIYI_LEGACY_CLOUD);
   await legacy.exchangeTasks(session,mobile,rpc,save(mobile));
   assert.equal(mobile.rows.length,3);
   const checkLegacy=rows=>execFileSync('python',['-c',
     'from personal_memory import task_cloud; import sys,json; task_cloud.parse(json.load(sys.stdin))'],
     {cwd:resolve(dirname(process.env.SHIYI_LEGACY_CLOUD),'../..'),input:JSON.stringify(rows)});
   checkLegacy(mobile.rows);
   mobile.rows.push({...M,id:'b'.repeat(32),kind:'progress',body:'Legacy update',milestone_state:''});
   await legacy.exchangeTasks(session,mobile,rpc,save(mobile));
   await taskSync(pc);await sync(laptop);
   assert.ok(pc.rows.some(x=>x.body==='Legacy update'));
   assert.equal(laptop.rev,1);
   await legacy.exchangeTasks(session,mobile,rpc,save(mobile));
   checkLegacy(mobile.rows);
   assert.equal(mobile.rows.length,4);
   console.log('Legacy Python parser, JS read and write, new client resync OK');
 }
 const archive=structuredClone(phone.rows);
 phone.rows[0]={id:first.id,deleted:true};
 await sync(phone);await sync(laptop);
 const restored={rows:archive,base:null};
 await sync(restored);assert.ok(restored.rows.find(r=>r.id===first.id).deleted);
 laptop.rows.push(edge('5'));phone.rows.push(edge('6'));
 await sync(laptop);await sync(phone);await sync(laptop);
 assert.deepEqual(laptop.rows,phone.rows);
 assert.ok(laptop.rows.find(r=>r.id===edge('6').id).deleted);
 const stale=structuredClone(laptop);
 stale.rows.find(r=>r.id===second.id).ref_id=secret;
 await assert.rejects(sync(stale));
 console.log('Association sidecar, tombstones, CAS retry and owner isolation OK');

 const record={id:mid,text:'Synthetic kilns only',topic:'Ceramics',kind:'experience',occurred_on:'2025-01-01',valid_until:null};
 const ordinary={records:[record,{...record,id:secret,text:'Not authorized'}]};
 const upload=async(owner,records,expected=null)=>{
   const u=await native(owner,"select public.shiyi_site_v2_begin($1,1,'selected','reader',$2::uuid) r",[site,expected]);
   await native(owner,'select public.shiyi_site_v2_chunk($1,0,$2::jsonb) r',[u.upload,JSON.stringify(records)]);
   const pub=await native(owner,'select public.shiyi_site_v2_publish($1,1,$2) r',[u.upload,records.length]);
   if(expected)return;
   const auth=await remote('select public.shiyi_site_v2_claim($1,$2) r',[pub.code,site]);
   const gid=await call('select grant_id r from shiyi_remote_private.v2_links where owner=$1',[owner]);
   return {...auth,gid};
 };
 const anew=await upload(A,[record]),b=await upload(B,[{...record,text:'Account B only'}]);
 const lookup='select public.shiyi_site_association_v1_read($1,$2,$3,$4,$5,$6) r';
 const find=(target,cap=anew.capability)=>remote(lookup,[cap,site,target,'',0,6]);
 const grant="select public.shiyi_site_task_v1_authorize($1,$2,'reader') r";
 await assert.rejects(find(H.id));
 await assert.rejects(native(B,grant,[site,anew.gid]));
 await native(A,grant,[site,anew.gid]);await native(B,grant,[site,b.gid]);
 await exchangeTaskInbox(session,pc,rpc,save(pc),async()=>true);
 const publish=()=>publishAssociations(session,ordinary,pc,laptop,async(name,args)=>{
   if(name.endsWith('_publish'))assert.ok(!JSON.stringify(args).includes(secret));
   return rpc(name,args);
 },async()=>true);
 const pre=await budget();
 await assert.rejects(publishAssociations(session,ordinary,pc,laptop,rpc,async()=>false));
 await assert.rejects(exchangeAssociations({...session,binding:'another/owner'},{rows:[]},rpc,save({})));
 assert.equal(await budget(),pre);
 assert.equal((await native(A,read)).projection_pending,true);
 await publish();
 assert.equal((await native(A,read)).projection_pending,false);
 const size=await call('select octet_length(sealed) r from shiyi_remote_private.association_v1');
 assert.equal(await budget(),pre+size);
 assert.deepEqual((await find(H.id)).rows,[record]);
 assert.deepEqual((await find(secret)).rows,[]);
 assert.deepEqual((await find(mid)).rows.map(t=>t.id).sort(),[H.id,t2.id].sort());
 // A native client can republish a different task projection at the same revision.
 // An old association must not silently join against that new projection.
 const taskRows=await call("select extensions.pgp_sym_decrypt(sealed,shiyi_remote_private.projection_key())::jsonb->'rows' r from shiyi_remote_private.task_v1_grants where grant_id=$1",[anew.gid]);
 await native(A,'select public.shiyi_site_task_v1_publish($1,$2,$3,$4::jsonb) r',
   [site,anew.gid,pc.rev,JSON.stringify(taskRows.map(r=>r.id===H.id?{...r,title:'Replacement at same revision'}:r))]);
 await assert.rejects(find(H.id));
 await native(A,'select public.shiyi_site_task_v1_publish($1,$2,$3,$4::jsonb) r',[site,anew.gid,pc.rev,JSON.stringify(taskRows)]);
 await publish();

 await assert.rejects(find(H.id,b.capability));
 await assert.rejects(remote(lookup,[anew.capability,'c'.repeat(32),mid,'',0,6]));
 // Even a native publisher erroneously supplying an unselected ID cannot widen the grant.
 const pubSQL='select public.shiyi_site_association_v1_publish($1,$2,1,$3,$4,$5::jsonb) r';
 const raw=[site,anew.gid,pc.rev,laptop.rev,JSON.stringify([first,second,hidden].map(({task_id,ref_id})=>({task_id,ref_id})))];
 await assert.rejects(native(B,pubSQL,raw));
 await native(A,pubSQL,raw);
 assert.deepEqual((await find(secret)).rows,[]);
 assert.deepEqual((await find(H.id)).rows,[record]);
 // Clock-boundary fixture: age the test-only sealed ordinary row in place.
 // This models expiry after publication independently of the native filter.
 const chunk=await call('select sealed r from shiyi_remote_private.v2_chunks where upload_id=(select upload_id from shiyi_remote_private.v2_links where owner=$1)',[A]);
 await db.query("update shiyi_remote_private.v2_chunks set sealed=extensions.pgp_sym_encrypt(jsonb_set(extensions.pgp_sym_decrypt(sealed,shiyi_remote_private.projection_key())::jsonb,'{records,0,valid_until}',to_jsonb('2025-01-01'::text))::text, shiyi_remote_private.projection_key()) where upload_id=(select upload_id from shiyi_remote_private.v2_links where owner=$1)",[A]);
 assert.deepEqual((await find(H.id)).rows,[]);
 assert.deepEqual((await find(mid)).rows,[]);
 await db.query("update shiyi_remote_private.v2_chunks set sealed=$1 where upload_id=(select upload_id from shiyi_remote_private.v2_links where owner=$2)",[chunk,A]);
 let siteRow={instance:site,sealed:null,expires:null,revision:0};
 const actor='synthetic-owner',origin='https://fixture.invalid';
 const handle=createHandler({store:{row:async()=>({...siteRow}),set:async(a,revision,sealed,expires)=>{assert.equal(a,actor);assert.equal(revision,siteRow.revision);siteRow={...siteRow,sealed,expires,revision:revision+1}},clear:async()=>{}},
   backend:{claimV2:async()=>({capability:anew.capability,refresh:anew.refresh,expires_in:900}),
      associationRead:(...args)=>remote(lookup,args)},
   key:'d'.repeat(64),clock:()=>100});
 const request=(path,body)=>new Request(origin+path,{method:'POST',headers:{origin,'oai-authenticated-user-id':actor,'content-type':'application/json'},body:JSON.stringify(body)});
 const invoke=async(name,args)=>{const r=await (await handle(request('/mcp',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}}))).json();assert.equal(r.result.isError,undefined,JSON.stringify(r));return JSON.parse(r.result.content[0].text)};
 assert.equal((await handle(request('/api/link',{code:'v2-'+'9'.repeat(64)}))).status,200);

 const tool='shiyi_task_associations';
 const forward=await invoke(tool,{target:H.id,query:'kilns'});
 assert.equal(forward.association_revision,laptop.rev);
 assert.equal(forward.revision,pc.rev);
 assert.equal(forward.vault_revision,1);
 assert.deepEqual(forward.memories,[record]);
 assert.deepEqual((await invoke(tool,{target:H.id,query:'unrelated'})).memories,[]);
 const back=await invoke(tool,{target:mid,limit:1});
 assert.equal(back.tasks.length,1);assert.equal(back.next,1);
 const end=await invoke(tool,{target:mid,offset:1,limit:1});
 assert.notEqual(back.tasks[0].id,end.tasks[0].id);assert.equal(end.next,null);
 const denied=async()=>{
   const r=await (await handle(request('/mcp',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name:tool,arguments:{target:mid}}}))).json();
   assert.equal(r.result.isError,true);
   for(const value of [mid,secret,H.id,t2.id,record.text])assert.ok(!JSON.stringify(r).includes(value));
 };
 // All three version fences, same-revision upload replacement and task revoke.
 await db.query("update shiyi_private.vaults set rev=2 where owner=$1",[A]);await denied();
 await db.query("update shiyi_private.vaults set rev=1 where owner=$1",[A]);
 pc.rows.push({...M,id:'c'.repeat(32),kind:'progress',milestone_state:''});
 await taskSync(pc);await denied();
 await exchangeTaskInbox(session,pc,rpc,save(pc),async()=>true);
 await publish();assert.equal((await find(mid)).rows.length,2);
 laptop.rows=laptop.rows.map(r=>r.id===second.id?{id:r.id,deleted:true}:r);
 await sync(laptop);await denied();
 await publish();assert.deepEqual((await find(mid)).rows.map(t=>t.id),[H.id]);
 assert.deepEqual((await find(t2.id)).rows,[]);
 await upload(A,[record],anew.gid);await denied();
 await publish();assert.deepEqual((await find(H.id)).rows,[record]);
 // A genuine second grant with the same instance and object IDs resolves only B.
 await native(B,"select public.shiyi_task_put(0,repeat('t',50)) r");
 await native(B,"select public.shiyi_association_put(0,repeat('x',80)) r");
 await native(B,"select public.shiyi_site_task_v1_publish($1,$2,1,$3::jsonb) r",[site,b.gid,JSON.stringify([{...H,title:'B-only'}])]);
 await native(B,pubSQL,[site,b.gid,1,1,JSON.stringify([{task_id:H.id,ref_id:mid}])]);
 assert.equal((await find(H.id,b.capability)).rows[0].text,'Account B only');
 assert.equal((await find(mid,b.capability)).rows[0].title,'B-only');
 assert.deepEqual((await find(H.id)).rows,[record]);
 const prior=await budget();
 const billed=await call('select octet_length(sealed) r from shiyi_remote_private.association_v1 where owner=$1',[A]);
 await native(A,'select public.shiyi_site_task_v1_revoke($1,$2) r',[site,anew.gid]);await denied();
 assert.ok(await budget()<=prior-billed);
 await native(A,grant,[site,anew.gid]);await denied();
 await exchangeTaskInbox(session,pc,rpc,save(pc),async()=>true);await publish();
 await native(A,'select public.shiyi_site_v2_revoke($1) r',[site]);await denied();
 assert.equal(await call('select count(*)::int r from shiyi_remote_private.association_v1 where owner=$1',[A]),0);
 const retired=structuredClone(phone);
 retired.deletedMemories=[secret];await sync(retired);await sync(laptop);
 assert.ok(laptop.rows.find(r=>r.id===hidden.id).deleted);
 assert.ok(laptop.rows.some(r=>!r.deleted));
 retired.deletedTasks=[H.id];await sync(retired);await sync(laptop);
 assert.ok(laptop.rows.every(r=>r.deleted));
 assert.equal((await find(mid,b.capability)).rows[0].title,'B-only');
 await denied();
 const cost=await budget();
 await db.exec('update shiyi_quota_private.budget set limit_bytes=used_bytes');
 await assert.rejects(native(B,"select public.shiyi_association_put(1,repeat('x',81)) r"),/shiyi_shared_storage_budget/);
 assert.equal(await budget(),cost);
 assert.equal((await native(B,read)).rev,1);
 console.log('Worker + SQL bidirectional access, selected, revocation, version fences and quota OK');
}finally{await db.close()}
