import {createRequire} from 'node:module'
const require=createRequire(import.meta.url)
const {PGlite}=require('@electric-sql/pglite')
const {pgcrypto}=require('@electric-sql/pglite/contrib/pgcrypto')
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {execFileSync} from 'node:child_process'
const pg=new PGlite({extensions:{pgcrypto}})
const owner='10000000-0000-4000-8000-000000000001'
try{
 await pg.exec(`create schema auth;create role anon;create role authenticated;
 create table auth.users(id uuid primary key);insert into auth.users values('${owner}');
 create function auth.uid() returns uuid language sql stable as $$select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid$$;
 create function auth.jwt() returns jsonb language sql stable as $$select coalesce(nullif(current_setting('request.jwt.claims',true),'')::jsonb,'{}'::jsonb)$$;
 grant usage on schema auth to anon,authenticated;grant execute on function auth.uid(),auth.jwt() to anon,authenticated;
 create schema extensions;create extension pgcrypto with schema extensions;
 create schema vault;create table vault.secrets(id uuid primary key,name text unique,fixture_secret text);
 create view vault.decrypted_secrets as select name,fixture_secret as decrypted_secret from vault.secrets;
 create function vault.create_secret(new_secret text,new_name text,new_description text,new_key_id uuid) returns uuid language plpgsql as $$declare result uuid;begin
 insert into vault.secrets values(gen_random_uuid(),new_name,new_secret) returning id into result;return result;end$$;`)
 await pg.exec(await readFile('supabase/setup.sql','utf8'));await pg.exec(await readFile('supabase/tasks.sql','utf8'))
 await pg.query("insert into shiyi_private.vaults values($1,1,repeat('o',123));",[owner])
 await pg.query("insert into shiyi_tasks.snapshots values($1,1,repeat('t',55));",[owner])
 const statement=execFileSync(process.env.PYTHON_EXE||'python',['-m','tools.compose_cloud_rollout'],{encoding:'utf8'})
 await pg.exec(statement)
 const original=(await pg.query("select rev,octet_length(ciphertext) n from shiyi_private.vaults")).rows[0]
 assert.equal(Number(original.rev),1);assert.equal(original.n,123)
 assert.equal(Number((await pg.query("select used_bytes from shiyi_quota_private.budget")).rows[0].used_bytes),178)
 assert.equal((await pg.query("select count(*)::int n from vault.secrets where name='shiyi_remote_projection_v1'")).rows[0].n,1)
 await pg.exec("set role authenticated;select set_config('request.jwt.claim.sub','"+owner+"',false)")
 assert.equal((await pg.query("select public.shiyi_read(-1)->>'max_payload_bytes' cap")).rows[0].cap,'16777216')
 await pg.exec('reset role')
 await assert.rejects(pg.exec(statement),/already exists|existing|constraint/i)
 await pg.exec('rollback')
 assert.equal((await pg.query("select count(*)::int n from vault.secrets where name='shiyi_remote_projection_v1'")).rows[0].n,1)
 console.log('PASS composed atomic production rollout on synthetic old database, key exists, ciphertext intact, ledger correct, duplicate rollout fails')
}finally{await pg.close()}
