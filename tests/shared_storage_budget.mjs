import {createRequire} from 'node:module'
const require=createRequire(import.meta.url)
const {PGlite}=require('@electric-sql/pglite')
const {pgcrypto}=require('@electric-sql/pglite/contrib/pgcrypto')
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
const pg=new PGlite({extensions:{pgcrypto}})
const owner='10000000-0000-4000-8000-000000000001',instance='a'.repeat(32)
const sql=async p=>pg.exec(await readFile(p,'utf8'))
const rpc=async(q,args=[])=> (await pg.query(q,args)).rows[0].r
const become=()=>pg.exec("set role authenticated;select set_config('request.jwt.claim.sub','"+owner+"',false);select set_config('request.jwt.claims','{}',false)")
const usage=async()=>Number((await pg.query("select used_bytes from shiyi_quota_private.budget where singleton")).rows[0].used_bytes)
try{
 await pg.exec(`create schema auth;create role anon;create role authenticated;
 create table auth.users(id uuid primary key);insert into auth.users values('${owner}');
 create function auth.uid() returns uuid language sql stable as $$select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid$$;
 create function auth.jwt() returns jsonb language sql stable as $$select coalesce(nullif(current_setting('request.jwt.claims',true),'')::jsonb,'{}'::jsonb)$$;
 grant usage on schema auth to anon,authenticated;grant execute on function auth.uid(),auth.jwt() to anon,authenticated;
 create schema extensions;create extension pgcrypto with schema extensions;
 create schema vault;create table vault.decrypted_secrets(name text primary key,decrypted_secret text not null);
 insert into vault.decrypted_secrets values('shiyi_remote_projection_v1',repeat('9',64));`)
 await sql('supabase/setup.sql');await sql('supabase/tasks.sql');await sql('supabase/task-native-auth-candidate.sql')
 await pg.query("insert into shiyi_private.vaults values($1,1,repeat('x',100))",[owner])
 await sql('integrations/chatgpt-private/sql-candidate/private_pairing_hardened_candidate.sql')
 await sql('supabase/capacity16-candidate.sql')
 await sql('supabase/shared-storage-budget-candidate.sql')
 assert.equal(await usage(),100)
 await pg.exec('update shiyi_quota_private.budget set limit_bytes=200')
 await become()
 for(const claims of ['{"client_id":"outside-ai"}','{"is_anonymous":true}']){
   await pg.query("select set_config('request.jwt.claims',$1,false)",[claims])
   await assert.rejects(rpc("select public.shiyi_task_read(-1) as r"),/permission denied|insufficient_privilege/)
   await assert.rejects(rpc("select public.shiyi_task_put(0,repeat('b',40)) as r"),/permission denied|insufficient_privilege/)
   await assert.rejects(pg.query("insert into shiyi_tasks.snapshots values($1,1,repeat('x',40))",[owner]),/row-level security/)
   await assert.rejects(rpc("select public.shiyi_read_capacity(-1) as r"),/permission denied|insufficient_privilege/)
   await assert.rejects(rpc("select public.shiyi_site_grants() as r"),/permission denied|insufficient_privilege/)
 }
 await pg.exec("reset role")
 await become()
 assert.equal((await rpc("select public.shiyi_put_capacity(1,repeat('x',200)) as r")).rev,2)
 await assert.rejects(rpc("select public.shiyi_put_capacity(2,repeat('x',201)) as r"),/shiyi_shared_storage_budget/)
 let state=await rpc("select public.shiyi_read_capacity(-1) as r");assert.equal(state.rev,2);assert.equal(state.payload.length,200)
 await assert.rejects(pg.query("insert into shiyi_tasks.snapshots values($1,1,repeat('x',40))",[owner]),/shiyi_shared_storage_budget/)
 await assert.rejects(pg.query("select used_bytes from shiyi_quota_private.budget"),/permission denied|insufficient_privilege/)
 await pg.exec('reset role');assert.equal(await usage(),200)
 await become();assert.equal((await rpc("select public.shiyi_put_capacity(2,repeat('z',100)) as r")).rev,3)
 await pg.query("insert into shiyi_tasks.snapshots values($1,1,repeat('x',100))",[owner])
 await pg.query("select set_config('request.jwt.claims',$1,false)",[JSON.stringify({client_id:"outside-ai"})])
 assert.equal((await pg.query("select count(*) as n from shiyi_tasks.snapshots")).rows[0].n,0)
 assert.equal((await pg.query("update shiyi_tasks.snapshots set ciphertext=repeat('y',100) returning rev")).rows.length,0)
 await pg.exec("select set_config('request.jwt.claims','{}',false)")
 await pg.exec('reset role');assert.equal(await usage(),200)
 await pg.exec('update shiyi_quota_private.budget set limit_bytes=100000')
 await become()
 const records=JSON.stringify([{id:'b'.repeat(32),topic:'fixture',text:'synthetic projection',occurred_on:'2026-12-29'}])
 await rpc("select public.shiyi_site_pair_create($1,3,$2::jsonb) as r",[instance,records])
 await pg.exec('reset role')
 let actual=Number((await pg.query('select octet_length(projection) as n from shiyi_remote_private.grants')).rows[0].n)
 assert.equal(await usage(),200+actual)
 await become();await rpc("select public.shiyi_site_pair_create($1,3,$2::jsonb) as r",[instance,records])
 await pg.exec('reset role')
 actual=Number((await pg.query('select octet_length(projection) as n from shiyi_remote_private.grants')).rows[0].n)
 assert.equal(await usage(),200+actual)
 await become();await rpc("select public.shiyi_site_pair_revoke($1) as r",[instance])
 await pg.exec('reset role');assert.equal(await usage(),200)
 await pg.query("delete from auth.users where id=$1",[owner]);assert.equal(await usage(),0)
 console.log('PASS task/ordinary/Site OAuth and anonymous denial, shared quota exact boundary, rejection rollback, direct task writes, projection replacement, revocation, account cascade and private ledger')
}finally{await pg.close()}
