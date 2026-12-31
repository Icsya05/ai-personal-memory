import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {join} from 'node:path';
import assert from 'node:assert/strict';
const require=createRequire(process.env.SHIYI_PGLITE_FIXTURE_DIR?join(process.env.SHIYI_PGLITE_FIXTURE_DIR,'package.json'):import.meta.url);
const {PGlite}=await import(pathToFileURL(require.resolve('@electric-sql/pglite')).href);
const {pgcrypto}=await import(pathToFileURL(require.resolve('@electric-sql/pglite/contrib/pgcrypto')).href);
const db=new PGlite({extensions:{pgcrypto}});
const A='10000000-0000-4000-8000-000000000001',B='20000000-0000-4000-8000-000000000002',site='d'.repeat(32);
const load=async p=>db.exec(await readFile(new URL(p,import.meta.url),'utf8'));
const q=async (sql,args=[]) => (await db.query(sql,args)).rows;
try{
 await load('./fixtures/account_wide_auth.sql');
 await db.exec("alter table shiyi_private.vaults add column ciphertext text not null default repeat('x',40); alter table shiyi_private.vaults add foreign key(owner) references auth.users(id) on delete cascade;");
 for(const path of ['../supabase/tasks.sql','../supabase/references.sql','../integrations/chatgpt-private/sql-candidate/private_pairing_hardened_candidate.sql','../integrations/chatgpt-private/sql-candidate/account_wide_projection_v2.sql','../integrations/chatgpt-private/sql-candidate/structured_task_v1.sql','../integrations/chatgpt-private/sql-candidate/structured_reference_v1.sql','../supabase/shared-storage-budget-candidate.sql'])await load(path);
 await db.exec('update shiyi_quota_private.budget set limit_bytes=5000');
 await q("insert into shiyi_references.snapshots values ($1,1,repeat('r',50))",[A]);
 const u=(await q("insert into shiyi_remote_private.v2_uploads(owner,instance,vault_revision,scope,permission,published) values($1,$2,1,'all_self','writer',true) returning upload_id",[A,site]))[0].upload_id;
 const g=(await q("insert into shiyi_remote_private.v2_links(owner,instance,upload_id,scope,permission,refresh_retry_sealed) values($1,$2,$3,'all_self','writer',decode(repeat('ab',60),'hex')) returning grant_id",[A,site,u]))[0].grant_id;
 await q("insert into shiyi_remote_private.v2_chunks values($1,0,array[]::text[],2,decode(repeat('ab',70),'hex'))",[u]);
 for(const domain of ['task','reference']){
  await q("insert into shiyi_remote_private."+domain+"_v1_grants values ($1,$2,$3,'writer',1,decode(repeat('ab',80),'hex')"+(domain==='reference'?",current_date":"")+")",[g,A,site]);
 }
 await load('../supabase/shared-storage-budget-v2-candidate.sql');
 const budget=async()=>{const x=(await q("select used_bytes::int,limit_bytes::int from shiyi_quota_private.budget"))[0];return [x.used_bytes,x.limit_bytes]};
 assert.deepEqual(await budget(),[420,5000]);
 await load('../supabase/shared-storage-budget-v2-candidate.sql');
 assert.deepEqual(await budget(),[420,5000]);
 await q("insert into shiyi_tasks.snapshots values($1,1,repeat('t',100))",[A]);
 assert.deepEqual(await budget(),[520,5000]);
 await q("insert into shiyi_remote_private.grants(owner,instance,vault_revision,ids,projection) values($1,$2,1,array[$3],decode(repeat('aa',45),'hex'))",[B,'e'.repeat(32),'a'.repeat(32)]);
 assert.deepEqual(await budget(),[565,5000]);
 await q("delete from shiyi_remote_private.grants where owner=$1",[B]);
 await q("insert into shiyi_remote_private.v2_inbox(owner,instance,grant_id,request_id,operation,base_rev,target_id,digest,sealed) values($1,$2,$3,gen_random_uuid(),'append',1,$4,decode('aa','hex'),decode(repeat('aa',55),'hex'))",[A,site,g,'a'.repeat(32)]);
 assert.deepEqual(await budget(),[575,5000]);
 await q("update shiyi_remote_private.v2_inbox set sealed=null,state='applied' where owner=$1",[A]);
 assert.deepEqual(await budget(),[520,5000]);
 await q("update shiyi_remote_private.v2_links set refresh_retry_sealed=null where grant_id=$1",[g]);
 assert.deepEqual(await budget(),[460,5000]);
 for(const domain of ['task','reference']){
  const op=domain==='task'?'create_task':'create';
  await q("insert into shiyi_remote_private."+domain+"_v1_inbox(owner,grant_id,request_id,operation,base_rev,digest,queued_at,sealed) values($1,$2,gen_random_uuid(),$3,1,decode('ff','hex'),'2026-12-30',decode(repeat('aa',90),'hex'))",[A,g,op]);
 }
 assert.deepEqual(await budget(),[640,5000]);
 await db.exec('update shiyi_quota_private.budget set limit_bytes=650');
 await assert.rejects(q("update shiyi_references.snapshots set ciphertext=repeat('r',70) where owner=$1",[A]),/shiyi_shared_storage_budget/);
 assert.deepEqual(await budget(),[640,650]);
 await q("insert into shiyi_references.snapshots values ($1,1,repeat('r',200)) on conflict(owner) do nothing",[A]);
 assert.deepEqual(await budget(),[640,650]);
 await q("delete from shiyi_remote_private.v2_links where grant_id=$1",[g]);
 assert.deepEqual(await budget(),[300,650]);
 await q("delete from shiyi_remote_private.v2_uploads where upload_id=$1",[u]);
 assert.deepEqual(await budget(),[230,650]);
 await q("delete from auth.users where id=$1",[A]);
 assert.deepEqual(await budget(),[40,650]);
 await db.exec('set role authenticated');
 await assert.rejects(q('select * from shiyi_quota_private.budget'));
 await db.exec('reset role');
 console.log('PASS all encrypted payloads, preserved budget, idempotent migration, exact null and cascade deltas, failed write rollback, private ledger');
}catch(e){console.error(e.code??'',e.message);process.exitCode=1}finally{await db.close()}
