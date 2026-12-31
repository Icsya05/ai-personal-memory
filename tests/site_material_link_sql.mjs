import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {join} from 'node:path';
const require=createRequire(process.env.SHIYI_PGLITE_FIXTURE_DIR?join(process.env.SHIYI_PGLITE_FIXTURE_DIR,'package.json'):import.meta.url);
const {PGlite}=await import(pathToFileURL(require.resolve('@electric-sql/pglite')).href);
const {pgcrypto}=await import(pathToFileURL(require.resolve('@electric-sql/pglite/contrib/pgcrypto')).href);
const {exchangeTasks,exchangeAssociations,publishAssociations,taskProjectionRows,exchangeTaskInbox,derive}=createRequire(import.meta.url)('../personal_memory/web/cloud.js');
const db=new PGlite({extensions:{pgcrypto}});
const A='10000000-0000-4000-8000-000000000001',B='20000000-0000-4000-8000-000000000002';
const site='d'.repeat(32), task={id:'TABCDEF123456',title:'Fixture',goal:'Practice',status:'active',updated_at:'2026-12-30T07:00:00.000Z'};
const mid='3'.repeat(32),hidden='4'.repeat(32), req='30000000-0000-4000-8000-000000000003';
const call=async(q,p=[]) => (await db.query(q,p)).rows[0].r;
async function native(owner,q,p=[]){await db.exec('set role authenticated');try{
 await db.query("select set_config('request.jwt.claim.sub',$1,false),set_config('request.jwt.claims','{}',false)",[owner]);
 return await call(q,p)
}finally{await db.exec('reset role')}}
async function remote(q,p=[]){await db.exec('set role anon');try{return await call(q,p)}finally{await db.exec('reset role')}}
const load=async p=>db.exec(await readFile(new URL(p,import.meta.url),'utf8'));
try{
 await load('./fixtures/account_wide_auth.sql');
 await db.exec("alter table shiyi_private.vaults add column ciphertext text not null default repeat('x',40)");
 for(const p of ['../supabase/tasks.sql','../supabase/references.sql','../integrations/chatgpt-private/sql-candidate/private_pairing_hardened_candidate.sql','../integrations/chatgpt-private/sql-candidate/account_wide_projection_v2.sql','../integrations/chatgpt-private/sql-candidate/structured_task_v1.sql','../integrations/chatgpt-private/sql-candidate/structured_reference_v1.sql','../supabase/shared-storage-budget-v2-candidate.sql','../supabase/associations-v1-candidate.sql','../supabase/site-task-link-queue-candidate.sql','../supabase/site-task-material-link-candidate.sql'])await load(p);
 const rpc=(name,args)=>native(A,'select public.'+name+'('+Object.keys(args).map((k,i)=>'$'+(i+1)+(Array.isArray(args[k])?'::jsonb':'')).join(',')+') r',Object.values(args).map(x=>Array.isArray(x)?JSON.stringify(x):x));
 const session={binding:'fixture/'+A,key:await derive('synthetic-only',A),rev:1,taskEnabled:true};
 const pc={rows:[task]},links={rows:[{id:'L'+'1'.repeat(32),deleted:true}]};
 const save=x=>async data=>{Object.assign(x,data);return true};
 await exchangeTasks(session,pc,rpc,save(pc));await exchangeAssociations(session,links,rpc,save(links));
 const upload=await native(A,"select public.shiyi_site_v2_begin($1,1,'selected','writer',null) r",[site]);
 const record={id:mid,topic:'Fixture',text:'Synthetic record',kind:'experience',occurred_on:'2025-01-01',valid_until:null};
 await native(A,'select public.shiyi_site_v2_chunk($1,0,$2::jsonb) r',[upload.upload,JSON.stringify([record])]);
 const pub=await native(A,'select public.shiyi_site_v2_publish($1,1,1) r',[upload.upload]);
 const auth=await remote('select public.shiyi_site_v2_claim($1,$2) r',[pub.code,site]);
 const gid=await call('select grant_id r from shiyi_remote_private.v2_links where owner=$1',[A]);
 await native(A,"select public.shiyi_site_task_v1_authorize($1,$2,'writer') r",[site,gid]);
 await native(A,'select public.shiyi_site_task_v1_publish($1,$2,$3,$4::jsonb) r',
   [site,gid,pc.rev,JSON.stringify(taskProjectionRows(pc.rows))]);
 const ordinary={records:[record]};
 await publishAssociations(session,ordinary,pc,links,rpc,async()=>true);

 const write='select public.shiyi_site_task_v1_write($1,$2,$3::uuid,$4,$5,$6::jsonb) r';
 const material={task_id:task.id,title:'Public handbook',source:'https://example.org/handbook.pdf',occurred_on:'2026-12-31'};
 const request=[auth.capability,site,req,'add_material_link',pc.rev,JSON.stringify(material)];
 for(const source of ['http://example.org/a','https://localhost/a','https://example.org/a?token=secret','file:///private/a','https://127.0.0.1/a'])
   await assert.rejects(remote(write,[...request.slice(0,5),JSON.stringify({...material,source})]));
 assert.equal((await remote(write,request)).status,'queued');
 assert.equal((await remote(write,request)).status,'queued');
 const result=await exchangeTaskInbox(session,pc,rpc,save(pc),async()=>true);
 assert.equal(result.changed,true);
 assert.equal((await remote('select public.shiyi_site_task_v1_status($1,$2,$3) r',request.slice(0,3))).status,'applied');
 const read=await remote('select public.shiyi_site_task_v1_read($1,$2,$3,0,10) r',[auth.capability,site,task.id]);
 assert.equal(read.rows.find(r=>r.kind==='material').source,material.source);
 const hidden={id:'e'.repeat(32),task_id:task.id,kind:'material',title:'Private',body:'Private text',source:'https://example.org/private',occurred_on:'2026-12-31',updated_at:task.updated_at};
 assert.ok(!taskProjectionRows([...pc.rows,hidden]).some(r=>r.id===hidden.id));
 console.log('PASS explicit public link registration, native sync, receipt and private material exclusion');
}catch(e){console.error('FAIL',e.message,e.where||'');process.exitCode=1}finally{await db.close()}
