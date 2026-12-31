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
const call=async(q,p=[]) => (await db.query(q,p)).rows[0].r;
async function native(owner,q,p=[]){await db.exec('set role authenticated');try{await db.query("select set_config('request.jwt.claim.sub',$1,false)",[owner]);await db.exec("select set_config('request.jwt.claims','{}',false)");return await call(q,p)}finally{await db.exec('reset role')}}
async function pair(owner,permission){
 const u=await native(owner,"select public.shiyi_site_v2_begin($1,1,'all_self',$2,null) as r",[site,permission]);
 return native(owner,'select public.shiyi_site_v2_publish($1::uuid,0,0) as r',[u.upload]);
}
const authorize='select public.shiyi_site_v2_authorize_domains($1,$2,$3,$4) as r';
try{
 for(const path of ['./fixtures/account_wide_auth.sql','../supabase/tasks.sql','../supabase/references.sql','../integrations/chatgpt-private/sql-candidate/private_pairing_hardened_candidate.sql','../integrations/chatgpt-private/sql-candidate/account_wide_projection_v2.sql','../integrations/chatgpt-private/sql-candidate/structured_task_v1.sql','../integrations/chatgpt-private/sql-candidate/structured_reference_v1.sql','../integrations/chatgpt-private/sql-candidate/whole_library_pairing_v1.sql'])
    await db.exec(await readFile(new URL(path,import.meta.url),'utf8'));
 const a=await pair(A,'writer'),b=await pair(B,'reader');
 await assert.rejects(native(B,authorize,[site,a.code,true,true]));
 await assert.rejects(native(A,authorize,[site,'a'.repeat(64),true,true]));
 assert.equal((await native(A,authorize,[site,a.code,true,true])).ok,true);
 assert.equal((await native(B,authorize,[site,b.code,false,true])).ok,true);
 const tasks=(await db.query('select owner,permission from shiyi_remote_private.task_v1_grants')).rows;
 const refs=(await db.query('select owner,permission from shiyi_remote_private.reference_v1_grants order by owner')).rows;
 assert.deepEqual(tasks,[{owner:A,permission:'writer'}]);assert.deepEqual(refs,[{owner:A,permission:'writer'},{owner:B,permission:'reader'}]);
 await db.exec('set role anon');await assert.rejects(call(authorize,[site,a.code,true,true]));await db.exec('reset role');
 await native(A,'select public.shiyi_site_v2_revoke($1) as r',[site]);
 await pair(A,'writer');
 await assert.rejects(native(A,authorize,[site,a.code,true,true]));
 assert.equal((await db.query('select count(*)::int n from shiyi_remote_private.task_v1_grants')).rows[0].n,0);
 console.log('PASS one-consent exact new grant bound to unclaimed code, explicit selections, A/B isolation, reader, obsolete code and anonymous denial');
}catch(e){console.error(e.code??'',e.message);process.exitCode=1}finally{await db.close()}
