import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {join,resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
const root=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const require=createRequire(process.env.SHIYI_PGLITE_FIXTURE_DIR ? join(process.env.SHIYI_PGLITE_FIXTURE_DIR,'package.json') : import.meta.url);
const {PGlite}=await import(pathToFileURL(require.resolve('@electric-sql/pglite')).href);
const {pgcrypto}=await import(pathToFileURL(require.resolve('@electric-sql/pglite/contrib/pgcrypto')).href);
const db=new PGlite({extensions:{pgcrypto}});
const owner='10000000-0000-4000-8000-000000000001',site='d'.repeat(32);
const call=async(sql,params=[]) => (await db.query(sql,params)).rows[0].r;
async function native(sql,params=[]){await db.exec('set role authenticated');try{await db.query("select set_config('request.jwt.claim.sub',$1,false)",[owner]);await db.exec("select set_config('request.jwt.claims','{}',false)");return await call(sql,params)}finally{await db.exec('reset role')}}
async function remote(sql,params=[]){await db.exec('set role anon');try{return await call(sql,params)}finally{await db.exec('reset role')}}
try{
 for(const f of ['tests/fixtures/account_wide_auth.sql','integrations/chatgpt-private/sql-candidate/private_pairing_hardened_candidate.sql','integrations/chatgpt-private/sql-candidate/account_wide_projection_v2.sql','integrations/chatgpt-private/sql-candidate/scoped_preference_context_candidate.sql']) await db.exec(await readFile(join(root,f),'utf8'));
 const rows=[
 {id:'1'.repeat(32),topic:'算法学习',text:'二分查找每次排除一半候选范围',kind:'experience',occurred_on:'2026-12-30',valid_until:null},
 {id:'2'.repeat(32),topic:'算法学习',text:'我希望先讲动机和关键观察，再讲代码',kind:'preference',fact_key:'learning.explanation',occurred_on:'2026-12-30',valid_until:null},
 {id:'3'.repeat(32),topic:'旅游',text:'我喜欢先给旅游景点照片',kind:'preference',occurred_on:'2026-12-30',valid_until:null}
 ];
 const u=await native("select public.shiyi_site_v2_begin($1,1,'all_self','reader',null) as r",[site]);
 await native('select public.shiyi_site_v2_chunk($1::uuid,0,$2::jsonb) as r',[u.upload,JSON.stringify(rows)]);
 const p=await native('select public.shiyi_site_v2_publish($1::uuid,1,3) as r',[u.upload]);
 const g=await remote('select public.shiyi_site_v2_claim($1,$2) as r',[p.code,site]);
 const out=await remote('select public.shiyi_site_v3_recall($1,$2,$3) as r',[g.capability,site,'二分查找']);

 await assert.rejects(remote('select public.shiyi_site_v3_recall($1,$2,$3) as r',[g.capability,'c'.repeat(32),'二分查找']));
 await native('select public.shiyi_site_v2_revoke($1) as r',[site]);
 await assert.rejects(remote('select public.shiyi_site_v3_recall($1,$2,$3) as r',[g.capability,site,'二分查找']));
 const checks={relevant_preference_present:out.evidence.some(r=>r.id===rows[1].id),
 unrelated_preference_excluded:!out.evidence.some(r=>r.id===rows[2].id)};
 for(const [k,v] of Object.entries(checks))console.log(v?'PASS':'FAIL',k);
 if(!Object.values(checks).every(Boolean))process.exitCode=1;
}finally{await db.close()}
