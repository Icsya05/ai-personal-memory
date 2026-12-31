import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {join} from 'node:path';
const require=createRequire(process.env.SHIYI_PGLITE_FIXTURE_DIR?join(process.env.SHIYI_PGLITE_FIXTURE_DIR,'package.json'):import.meta.url);
const {PGlite}=await import(pathToFileURL(require.resolve('@electric-sql/pglite')).href);
const db=new PGlite(),A='10000000-0000-4000-8000-000000000001',B='20000000-0000-4000-8000-000000000002';
const q=async(sql,p=[]) => (await db.query(sql,p)).rows[0].r;
const load=async p=>db.exec(await readFile(new URL(p,import.meta.url),'utf8'));
async function user(id,claims='{}'){
 await db.exec('reset role;set role authenticated');
 await db.query("select set_config('request.jwt.claim.sub',$1,false),set_config('request.jwt.claims',$2,false)",[id,claims]);
}
try{
 await db.exec(`create schema auth;create role anon;create role authenticated;
 create table auth.users(id uuid primary key);insert into auth.users values('${A}'),('${B}');
 create function auth.uid() returns uuid language sql stable as $$select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid$$;
 create function auth.jwt() returns jsonb language sql stable as $$select coalesce(nullif(current_setting('request.jwt.claims',true),'')::jsonb,'{}'::jsonb)$$;
 grant usage on schema auth to authenticated,anon;grant execute on function auth.uid(),auth.jwt() to authenticated,anon;`);
 await load('../supabase/setup.sql');await load('../supabase/capacity16-candidate.sql');
 // Preexisting oversized vault is preserved byte-for-byte.
 await user(A);assert.equal((await q("select public.shiyi_put_capacity(0,repeat('a',2097152)) r")).rev,1);
 await db.exec('reset role');await load('../supabase/default-memory-quota-1mib.sql');
 await user(A);let a=await q('select public.shiyi_read_capacity(-1) r');
 assert.equal(a.payload.length,2097152);assert.equal(a.account_payload_limit,1048576);assert.equal(a.effective_payload_limit,2097152);
 await assert.rejects(q("select public.shiyi_put_capacity(1,repeat('b',2097153)) r"),/quota/);
 assert.equal((await q("select public.shiyi_put_capacity(1,repeat('b',1500000)) r")).rev,2);
 await assert.rejects(q("select public.shiyi_put_capacity(2,repeat('b',1500001)) r"),/quota/);
 assert.equal((await q("select public.shiyi_put_capacity(2,repeat('b',1048576)) r")).rev,3);
 await assert.rejects(q("select public.shiyi_put(3,repeat('x',1048577)) r"),/quota/);
 assert.equal((await q('select public.shiyi_read(-1) r')).effective_payload_limit,1048576);
 await user(B);assert.equal((await q('select public.shiyi_read_capacity(-1) r')).rev,0);
 await assert.rejects(q("select public.shiyi_put_capacity(0,repeat('x',1048577)) r"),/quota/);
 assert.equal((await q("select public.shiyi_put(0,repeat('x',1048576)) r")).rev,1);
 await assert.rejects(q('select count(*) r from shiyi_private.memory_quotas'));
 await user(B,'{"client_id":"third-party"}');await assert.rejects(q('select public.shiyi_read_capacity(-1) r'));
 await db.exec('reset role');await db.query('insert into shiyi_private.memory_quotas values($1,4194304)',[B]);
 await user(B);assert.equal((await q('select public.shiyi_read_capacity(-1) r')).account_payload_limit,4194304);
 assert.equal((await q("select public.shiyi_put_capacity(1,repeat('z',2097152)) r")).rev,2);
 console.log('PASS default quota, legacy enforcement, grandfather shrink, account isolation and operator override');
}catch(e){console.error('FAIL',e.message,e.where||'');process.exitCode=1}finally{await db.close()}
