import {createRequire} from 'node:module'
const require=createRequire(import.meta.url)
const {PGlite}=require('@electric-sql/pglite')
const {pgcrypto}=require('@electric-sql/pglite/contrib/pgcrypto')
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
const pg=new PGlite({extensions:{pgcrypto}})
const owner='10000000-0000-4000-8000-000000000001',instance='a'.repeat(32),id='b'.repeat(32)
const sql=async p=>pg.exec(await readFile(p,'utf8'))
const rpc=async(q,args=[])=> (await pg.query(q,args)).rows[0].r
const records=text=>JSON.stringify([{id,topic:'synthetic-topic',text,occurred_on:'2026-12-29'}])
try{
 await pg.exec(`create schema auth;create role anon;create role authenticated;
 create table auth.users(id uuid primary key);insert into auth.users values('${owner}');
 create function auth.uid() returns uuid language sql stable as $$select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid$$;
 create function auth.jwt() returns jsonb language sql stable as $$select coalesce(nullif(current_setting('request.jwt.claims',true),'')::jsonb,'{}'::jsonb)$$;
 grant usage on schema auth to anon,authenticated;grant execute on function auth.uid(),auth.jwt() to anon,authenticated;
 create schema extensions;create extension pgcrypto with schema extensions;
 create schema vault;create table vault.decrypted_secrets(name text primary key,decrypted_secret text not null);
 insert into vault.decrypted_secrets values('shiyi_remote_projection_v1',repeat('9',64));
 revoke all on schema vault from public,anon,authenticated;revoke all on vault.decrypted_secrets from public,anon,authenticated;`)
 await sql('supabase/setup.sql')
 await pg.query('insert into shiyi_private.vaults values($1,1,repeat(\'x\',100))',[owner])
 await sql('integrations/chatgpt-private/sql-candidate/private_pairing_hardened_candidate.sql')
 await sql('supabase/capacity16-candidate.sql')
 await pg.exec("set role authenticated;select set_config('request.jwt.claim.sub','"+owner+"',false);select set_config('request.jwt.claims','{}',false)")
 let state=await rpc("select public.shiyi_read(-1) as r")
 assert.equal(state.site_projection_ready,true);assert.equal(state.max_payload_bytes,16777216)
 await assert.rejects(rpc("select public.shiyi_site_pair_create($1,1,$2::jsonb) as r",[instance,JSON.stringify([{id,topic:'fixture',text:'future',occurred_on:'2099-01-01'}])]))
 const pair=await rpc("select public.shiyi_site_pair_create($1,1,$2::jsonb) as r",[instance,records('first synthetic')])
 const grant=(await rpc("select public.shiyi_site_grants() as r")).grants[0]
 await pg.exec("reset role;set role anon;select set_config('request.jwt.claim.sub','',false)")
 const claimed=await rpc("select public.shiyi_site_pair_claim($1,$2) as r",[pair.code,instance])
 let answer=await rpc("select public.shiyi_site_recall($1,$2,$3) as r",[claimed.capability,instance,'synthetic-topic'])
 assert.match(JSON.stringify(answer),/first synthetic/)
 await pg.exec("reset role;set role authenticated;select set_config('request.jwt.claim.sub','"+owner+"',false)")
 assert.equal((await rpc("select public.shiyi_put_capacity(1,repeat('x',16777216)) as r")).rev,2)
 state=await rpc('select public.shiyi_read(-1) as r')
 assert.equal(state.site_projection_ready,true);assert.equal(state.requires_capacity,true);assert.equal(state.payload,null)
 await pg.exec("reset role;set role anon;select set_config('request.jwt.claim.sub','',false)")
 await assert.rejects(rpc("select public.shiyi_site_recall($1,$2,$3) as r",[claimed.capability,instance,'synthetic-topic']))
 await pg.exec("reset role;set role authenticated;select set_config('request.jwt.claim.sub','"+owner+"',false)")
 await rpc("select public.shiyi_site_projection_update($1,$2::uuid,$3,2,$4::jsonb) as r",[instance,grant.grant_id,grant.projection_revision,records('second synthetic')])
 await pg.exec("reset role;set role anon;select set_config('request.jwt.claim.sub','',false)")
 answer=await rpc("select public.shiyi_site_recall($1,$2,$3) as r",[claimed.capability,instance,'synthetic-topic'])
 assert.match(JSON.stringify(answer),/second synthetic/);assert.doesNotMatch(JSON.stringify(answer),/first synthetic/)
 await pg.exec("reset role")
 await pg.exec("update shiyi_remote_private.grants set recall_hits=60,recall_window=date_trunc('minute',clock_timestamp())")
 await pg.exec("set role anon;select set_config('request.jwt.claim.sub','',false)")
 await assert.rejects(rpc("select public.shiyi_site_recall($1,$2,$3) as r",[claimed.capability,instance,'synthetic-topic']),/rate limited/)
 await pg.exec("reset role;update shiyi_remote_private.grants set recall_window=date_trunc('minute',clock_timestamp())-interval '1 minute';set role anon;select set_config('request.jwt.claim.sub','',false)")
 answer=await rpc("select public.shiyi_site_recall($1,$2,$3) as r",[claimed.capability,instance,'synthetic-topic'])
 assert.match(JSON.stringify(answer),/second synthetic/)
 await pg.exec("reset role")
 await assert.rejects(sql('integrations/chatgpt-private/sql-candidate/site_feature_flag_candidate.sql'),/capacity migration supersedes/)
 await pg.exec("rollback;set role authenticated;select set_config('request.jwt.claim.sub','"+owner+"',false)")
 assert.equal((await rpc("select public.shiyi_read(-1) as r")).requires_capacity,true)
 console.log('PASS combined Site + capacity SQL: dynamic readiness, exact 16 MiB update, stale projection fail-closed, refresh, per-cap rate limit, reject obsolete migration')
}finally{await pg.close()}
