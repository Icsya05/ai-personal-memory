// Disposable in-memory catalog checks only. No network or production connection.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';
const require=createRequire(process.env.SHIYI_PGLITE_FIXTURE_DIR
  ? join(process.env.SHIYI_PGLITE_FIXTURE_DIR,'package.json') : import.meta.url);
const {PGlite}=await import(pathToFileURL(require.resolve('@electric-sql/pglite')).href);
const {pgcrypto}=await import(pathToFileURL(require.resolve('@electric-sql/pglite/contrib/pgcrypto')).href);
const db=new PGlite({extensions:{pgcrypto}});
const read=p=>readFile(new URL('../'+p,import.meta.url),'utf8');
const inspect=async()=>Object.fromEntries((await db.query(await read('supabase/retention-security-preflight.sql'))).rows.map(r=>[r.check_name,r.result]));
try {
 const empty=await inspect();
 assert.equal(empty['table:shiyi_private.vaults'],'missing');
 const fixture='integrations/chatgpt-private/sql-candidate/';
 for(const file of ['tests/fixtures/account_wide_auth.sql','supabase/capacity16-candidate.sql',
   'supabase/default-memory-quota-1mib.sql','supabase/tasks.sql','supabase/references.sql',
   fixture+'private_pairing_hardened_candidate.sql',fixture+'account_wide_projection_v2.sql',
   fixture+'structured_task_v1.sql',fixture+'structured_reference_v1.sql',
   'supabase/shared-storage-budget-v2-candidate.sql','supabase/associations-v1-candidate.sql',
   'supabase/task-native-auth-candidate.sql','supabase/site-task-link-queue-candidate.sql',
   'supabase/site-task-material-link-candidate.sql',fixture+'whole_library_pairing_v1.sql',
   fixture+'scoped_preference_context_candidate.sql']) {
   await db.exec(await read(file));
   if(file==='tests/fixtures/account_wide_auth.sql') await db.exec(`alter table shiyi_private.vaults add column ciphertext text not null default repeat('x',40) check(octet_length(ciphertext) between 40 and 4194304);
    alter table shiyi_private.vaults add foreign key(owner) references auth.users(id) on delete cascade;
    alter table shiyi_private.vaults enable row level security;`);
 }
 const healthy=await inspect();
 assert.ok(Object.values(healthy).every(v=>v==='ok'),JSON.stringify(healthy));
 await db.exec('begin; alter table shiyi_private.vaults disable row level security; grant select on shiyi_private.vaults to authenticated;');
 const drift=await inspect();
 assert.equal(drift['table:shiyi_private.vaults'],'unsafe');
 await db.exec('rollback;');
 assert.equal((await inspect())['table:shiyi_private.vaults'],'ok');
 await db.exec('begin; grant execute on function public.shiyi_read(bigint) to anon;');
 assert.equal((await inspect())['function:public.shiyi_read(bigint)'],'unsafe');
 await db.exec('rollback;');
 await db.exec('begin; grant select(ciphertext) on shiyi_private.vaults to authenticated;');
 assert.equal((await inspect())['table:shiyi_private.vaults'],'unsafe');
 await db.exec('rollback; begin; alter table shiyi_remote_private.v2_chunks disable trigger shiyi_v2_chunk_budget;');
 assert.equal((await inspect())['trigger:shiyi_remote_private.v2_chunks.shiyi_v2_chunk_budget'],'unsafe');
 await db.exec('rollback;');
 assert.ok(Object.values(await inspect()).every(v=>v==='ok'));
 console.log('PASS catalog preflight: missing, baseline, RLS, table/column ACL, function ACL, trigger drift, rollback');
} finally {await db.close();}
