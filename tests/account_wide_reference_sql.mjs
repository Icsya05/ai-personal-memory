import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {join} from 'node:path';
import assert from 'node:assert/strict';
import {createHandler} from '../integrations/chatgpt-private/site-template/worker/index.js';
const require=createRequire(process.env.SHIYI_PGLITE_FIXTURE_DIR?join(process.env.SHIYI_PGLITE_FIXTURE_DIR,'package.json'):import.meta.url);
const {PGlite}=await import(pathToFileURL(require.resolve('@electric-sql/pglite')).href);
const {pgcrypto}=await import(pathToFileURL(require.resolve('@electric-sql/pglite/contrib/pgcrypto')).href);
const {derive,exchangeReferences,exchangeReferenceInbox,planReferencePendingWrites}=createRequire(import.meta.url)('../personal_memory/web/cloud.js');
const db=new PGlite({extensions:{pgcrypto}});
const A='10000000-0000-4000-8000-000000000001',B='20000000-0000-4000-8000-000000000002',site='d'.repeat(32);
const H={id:'a'.repeat(32),subject:'reference',topic:'Ceramics knowledge',kind:'knowledge',text:'Synthetic reference',body:'First paragraph.\n'+('Complete source paragraph. '.repeat(500))+'\nUnique final concept.',section:'Synthetic source',occurred_on:'2026-12-29',updated_at:'2026-12-30T07:00:00.000Z'};
const call=async(q,p=[]) => (await db.query(q,p)).rows[0].r;
async function native(owner,q,p=[]){await db.exec('set role authenticated');try{await db.query("select set_config('request.jwt.claim.sub',$1,false)",[owner]);await db.exec("select set_config('request.jwt.claims','{}',false)");return await call(q,p)}finally{await db.exec('reset role')}}
async function remote(q,p=[]){await db.exec('set role anon');try{return await call(q,p)}finally{await db.exec('reset role')}}
async function pair(owner,permission){
 const u=await native(owner,"select public.shiyi_site_v2_begin($1,1,'all_self',$2,null) as r",[site,permission]);
 const p=await native(owner,'select public.shiyi_site_v2_publish($1::uuid,0,0) as r',[u.upload]);
 const g=await remote('select public.shiyi_site_v2_claim($1,$2) as r',[p.code,site]);
 return {...g,gid:(await db.query('select grant_id from shiyi_remote_private.v2_links where owner=$1',[owner])).rows[0].grant_id};
}
try{
 for(const path of ['./fixtures/account_wide_auth.sql','../integrations/chatgpt-private/sql-candidate/private_pairing_hardened_candidate.sql','../integrations/chatgpt-private/sql-candidate/account_wide_projection_v2.sql','../supabase/references.sql','../integrations/chatgpt-private/sql-candidate/structured_reference_v1.sql'])
    await db.exec(await readFile(new URL(path,import.meta.url),'utf8'));
 const a=await pair(A,'writer'),b=await pair(B,'reader');
 const auth='select public.shiyi_site_reference_v1_authorize($1,$2::uuid,$3) as r';
 const search='select public.shiyi_site_reference_v1_search($1,$2,$3,0,6) as r';
 const read='select public.shiyi_site_reference_v1_read($1,$2,$3,$4,3000) as r';
 const write='select public.shiyi_site_reference_v1_write($1,$2,$3::uuid,$4,$5,$6::jsonb) as r';
 const status='select public.shiyi_site_reference_v1_status($1,$2,$3::uuid) as r';
 const ack='select public.shiyi_site_reference_v1_ack($1::uuid,$2,$3) as r';
 await assert.rejects(remote(search,[a.capability,site,'ceramics']));
 await assert.rejects(native(B,auth,[site,a.gid,'writer']));
 await assert.rejects(native(B,auth,[site,b.gid,'writer']));
 await native(A,auth,[site,a.gid,'writer']);await native(B,auth,[site,b.gid,'reader']);
 const rpc=(name,args,owner=A)=>native(owner,'select public.'+name+'('+Object.keys(args).map((k,i)=>'$'+(i+1)+(Array.isArray(args[k])?'::jsonb':'')).join(',')+') as r',Object.values(args).map(x=>Array.isArray(x)?JSON.stringify(x):x));
 const session={binding:'test/'+A,key:await derive('synthetic-password',A)};
 const pc={rows:[H],rev:0,base:null},phone={rows:[],rev:0,base:null};
 const local=async data=>{Object.assign(pc,data);return true};
 await exchangeReferences(session,pc,rpc,local);
 await exchangeReferenceInbox(session,pc,rpc,local,async()=>true);
 let siteRow={instance:site,sealed:null,expires:null,revision:0};
 const origin='https://fixture.invalid',actor='synthetic-owner';
 const handle=createHandler({store:{row:async()=>({...siteRow}),set:async(a,revision,sealed,expires)=>{assert.equal(revision,siteRow.revision);siteRow={...siteRow,sealed,expires,revision:revision+1}},clear:async()=>{}},
  backend:{claimV2:async()=>({capability:a.capability,refresh:a.refresh,expires_in:900}),
   referenceSearch:(c,i,q,start,size)=>remote('select public.shiyi_site_reference_v1_search($1,$2,$3,$4,$5) as r',[c,i,q,start,size]),
   referenceRead:(c,i,d,start,size)=>remote('select public.shiyi_site_reference_v1_read($1,$2,$3,$4,$5) as r',[c,i,d,start,size]),
   referenceWrite:(c,i,r,op,known,record)=>remote(write,[c,i,r,op,known,JSON.stringify(record)]),
   referenceStatus:(c,i,r)=>remote(status,[c,i,r])},key:'d'.repeat(64),clock:()=>100});
 const request=(path,body)=>new Request(origin+path,{method:'POST',headers:{origin,'oai-authenticated-user-id':actor,'content-type':'application/json'},body:JSON.stringify(body)});
 const invoke=async(name,args)=>{const r=await(await handle(request('/mcp',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}}))).json();assert.equal(r.result.isError,undefined,name+":"+JSON.stringify(r));return JSON.parse(r.result.content[0].text)};
 assert.equal((await handle(request('/api/link',{code:'v2-'+'9'.repeat(64)}))).status,200);
 const found=await invoke('shiyi_reference_search',{query:'final concept'});assert.equal(found.results[0].document_id,H.id);assert.equal(found.results[0].subject,'reference');
 let offset=0,reconstructed='',version;while(offset!==null){const part=await invoke('shiyi_reference_read',{document_id:H.id,offset,...(version?{expected_version:version}:{})});reconstructed+=part.text;offset=part.next_offset;version=part.version}
 assert.equal(reconstructed,H.body);
 await assert.rejects(remote(read,[b.capability,site,H.id,0]));
 const req='00000000-0000-4000-8000-000000000001',create={topic:'New knowledge',text:'Summary',body:'Actual source content',occurred_on:'2026-12-29'};
 await assert.rejects(remote(write,[b.capability,site,req,'create',0,JSON.stringify(create)]));
 await assert.rejects(remote(write,[a.capability,site,req,'create',1,JSON.stringify({...create,body:'password: synthetic-secret'})]));
 assert.equal((await invoke('shiyi_reference_create',{...create,request_id:req,expected_revision:1})).status,'queued');
 assert.equal((await remote(status,[a.capability,site,req])).status,'queued');
 await assert.rejects(remote(write,[a.capability,site,req,'create',1,JSON.stringify({...create,body:'Different'})]));
 await assert.rejects(native(A,ack,[req,1,'applied']));
 await assert.rejects(exchangeReferenceInbox(session,pc,rpc,async()=>false,async()=>true));
 assert.equal((await remote(status,[a.capability,site,req])).status,'queued');
 await exchangeReferences(session,pc,rpc,local);await exchangeReferenceInbox(session,pc,rpc,local,async()=>true);
 assert.equal((await invoke('shiyi_reference_status',{request_id:req})).status,'applied');
 const rid=req.replace(/-/g,''),req2='00000000-0000-4000-8000-000000000002',req3='00000000-0000-4000-8000-000000000003';
 await remote(write,[a.capability,site,req2,'update',2,JSON.stringify({document_id:rid,body:'Corrected text'})]);
 await exchangeReferenceInbox(session,pc,rpc,local,async()=>true);
 assert.equal((await remote(read,[a.capability,site,rid,0])).text,'Corrected text');
 await remote(write,[a.capability,site,req3,'remove',3,JSON.stringify({document_id:rid})]);
 await exchangeReferenceInbox(session,pc,rpc,local,async()=>true);
 assert.equal((await remote(status,[a.capability,site,req3])).status,'applied');
 await assert.rejects(remote(read,[a.capability,site,rid,0]));
 await exchangeReferences(session,phone,rpc,async data=>{Object.assign(phone,data);return true});
 assert(phone.rows.find(x=>x.id===rid).deleted);assert.equal(phone.rows.find(x=>x.id===H.id).body,H.body);
 // Simulate a previous UTC-day projection on a device that has not otherwise edited.
 const dates=(await db.query("select (current_timestamp at time zone 'UTC')::date::text as today, ((current_timestamp at time zone 'UTC')::date-1)::text as yesterday")).rows[0];
 const expired={...H,id:'e'.repeat(32),topic:'Expired example',valid_until:dates.yesterday};
 const todayRow={...H,id:'f'.repeat(32),topic:'Newly effective example',occurred_on:dates.today};
 pc.rows.push(expired,todayRow);await exchangeReferences(session,pc,rpc,local);await exchangeReferenceInbox(session,pc,rpc,local,async()=>true);
 const priorRev=pc.rev;
 // The native planner rejects a previous day's update (even extending its expiry) and remove.
 const stamp=dates.yesterday+'T23:58:00.000Z';
 const expiredPlan=await planReferencePendingWrites([expired],[
  {operation:'update',request_id:'00000000-0000-4000-8000-000000000008',base_rev:priorRev,queued_at:stamp,eligible_until:dates.yesterday,record:{...expired,valid_until:dates.today,updated_at:stamp}},
  {operation:'remove',request_id:'00000000-0000-4000-8000-000000000009',base_rev:priorRev,queued_at:stamp,eligible_until:dates.yesterday,record:{id:expired.id,deleted:true}}
 ],priorRev,dates.today);
 assert.deepEqual(expiredPlan.outcomes.map(r=>r.outcome),['conflict','conflict']);
 assert.deepEqual(expiredPlan.rows,[expired]);
 await assert.rejects(rpc('shiyi_site_reference_v1_publish',{instance_id:site,expected:a.gid,known:priorRev,rows:[H],projection_day:dates.yesterday}),e=>e.code==='40001');

 // Synthetic admin fixture only: set the stored projection back to yesterday's content.
 await db.query("update shiyi_remote_private.reference_v1_grants set sealed=extensions.pgp_sym_encrypt(jsonb_build_object('owner',owner,'grant',grant_id,'instance',instance,'revision',revision,'rows',$1::jsonb)::text,shiyi_remote_private.projection_key(),'cipher-algo=aes256,compress-algo=1,disable-mdc=0') where grant_id=$2::uuid",[JSON.stringify([H,expired]),a.gid]);
 await assert.rejects(remote(read,[a.capability,site,expired.id,0]));
 const expiredReq='00000000-0000-4000-8000-000000000004',expiredRemove='00000000-0000-4000-8000-000000000005';
 await assert.rejects(remote(write,[a.capability,site,expiredReq,'update',priorRev,JSON.stringify({document_id:expired.id,valid_until:dates.today})]),'expired projection must not be editable without a revision change');
 await assert.rejects(remote(write,[a.capability,site,expiredRemove,'remove',priorRev,JSON.stringify({document_id:expired.id})]));
 await db.query('update shiyi_remote_private.reference_v1_grants set published_on=$1::date where grant_id=$2::uuid',[dates.yesterday,a.gid]);
 await exchangeReferenceInbox(session,pc,rpc,local,async()=>true);
 assert.equal(pc.rev,priorRev,'UTC-day refresh must not modify native snapshot');
 assert.equal((await remote(read,[a.capability,site,todayRow.id,0])).text.slice(0,15),'First paragraph');
 // Queue one create as if submitted yesterday; the following valid write must still apply.
 const oldReq='00000000-0000-4000-8000-000000000006',normalReq='00000000-0000-4000-8000-000000000007';
 const oldStamp=dates.yesterday+'T23:59:00.000Z';
 const oldRecord={...create,id:oldReq.replace(/-/g,''),subject:'reference',kind:'knowledge',valid_until:dates.yesterday,updated_at:oldStamp};
 await db.query("insert into shiyi_remote_private.reference_v1_inbox(owner,grant_id,request_id,operation,base_rev,digest,queued_at,sealed) values($1::uuid,$2::uuid,$3::uuid,'create',$4,sha256(convert_to('fixture','UTF8')),$5,extensions.pgp_sym_encrypt(jsonb_build_object('owner',$1::uuid,'grant',$2::uuid,'request_id',$3::uuid,'operation','create','known',$4::bigint,'queued_at',$5::text,'record',$6::jsonb)::text,shiyi_remote_private.projection_key(),'cipher-algo=aes256,compress-algo=1,disable-mdc=0'))",[A,a.gid,oldReq,priorRev,oldStamp,JSON.stringify(oldRecord)]);
 // A native device that planned before midnight must not commit the expired request after midnight either.
 const actualSnapshot=await rpc('shiyi_reference_read',{known:-1});
 await assert.rejects(rpc('shiyi_site_reference_v1_commit',{expected:priorRev,payload:actualSnapshot.payload,requests:[{request_id:oldReq,grant_id:a.gid,queued_at:oldStamp}]}),e=>e.code==='40001');
 assert.equal((await rpc('shiyi_reference_read',{known:-1})).rev,priorRev);
 await remote(write,[a.capability,site,normalReq,'create',priorRev,JSON.stringify(create)]);
 await exchangeReferenceInbox(session,pc,rpc,local,async()=>true);
 assert.equal((await remote(status,[a.capability,site,oldReq])).status,'conflict','expired queue should terminate');
 assert.equal((await remote(status,[a.capability,site,normalReq])).status,'applied','later valid request must not be blocked');
 assert(!pc.rows.some(x=>x.id===oldRecord.id));
 assert.equal((await remote(read,[a.capability,site,todayRow.id,0])).text.slice(0,15),'First paragraph');
 await native(A,'select public.shiyi_site_reference_v1_revoke($1,$2::uuid) as r',[site,a.gid]);
 await assert.rejects(remote(search,[a.capability,site,'ceramics']));
 console.log('PASS independent reference scope, full source pagination, exact queued write receipts, native encrypted archive, account isolation and revocation');
}catch(e){console.error(e.code??'',e.message);process.exitCode=1}finally{await db.close()}
