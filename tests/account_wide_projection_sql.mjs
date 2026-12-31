import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {join} from 'node:path';
import assert from 'node:assert/strict';
const require = createRequire(process.env.SHIYI_PGLITE_FIXTURE_DIR ? join(process.env.SHIYI_PGLITE_FIXTURE_DIR,'package.json') : import.meta.url);
const {PGlite}=await import(pathToFileURL(require.resolve('@electric-sql/pglite')).href);
const {pgcrypto}=await import(pathToFileURL(require.resolve('@electric-sql/pglite/contrib/pgcrypto')).href);
const db=new PGlite({extensions:{pgcrypto}});
const ownerA='10000000-0000-4000-8000-000000000001',ownerB='20000000-0000-4000-8000-000000000002',site='d'.repeat(32);
const rows=Array.from({length:170},(_,i)=>({id:(i+1).toString(16).padStart(32,'0'),topic:'synthetic',text:'record '+(i+1),kind:'knowledge',occurred_on:'2026-12-29',valid_until:null}));
const call=async(sql,params=[]) => (await db.query(sql,params)).rows[0].r;
async function native(owner,sql,params=[]){await db.exec('set role authenticated');try{await db.query("select set_config('request.jwt.claim.sub',$1,false)",[owner]);await db.exec("select set_config('request.jwt.claims','{}',false)");return await call(sql,params)}finally{await db.exec('reset role')}}
async function remote(sql,params=[]){await db.exec('set role anon');try{return await call(sql,params)}finally{await db.exec('reset role')}}
try {
 await db.exec(await readFile(new URL('./fixtures/account_wide_auth.sql',import.meta.url),'utf8'));
 await db.exec(await readFile(new URL('../integrations/chatgpt-private/sql-candidate/private_pairing_hardened_candidate.sql',import.meta.url),'utf8'));
 await db.exec(await readFile(new URL('../integrations/chatgpt-private/sql-candidate/account_wide_projection_v2.sql',import.meta.url),'utf8'));
 const u=await native(ownerA,"select public.shiyi_site_v2_begin($1,1,'all_self','writer',null) as r",[site]);
 await assert.rejects(native(ownerA,"select public.shiyi_site_v2_begin($1,1,'all_self','writer',null) as r",['a'.repeat(32)]));
 const put='select public.shiyi_site_v2_chunk($1::uuid,$2,$3::jsonb) as r';
 await assert.rejects(native(ownerB,put,[u.upload,0,JSON.stringify(rows.slice(0,80))]));
 await native(ownerA,put,[u.upload,0,JSON.stringify(rows.slice(0,80))]);
 await native(ownerA,put,[u.upload,1,JSON.stringify(rows.slice(80))]);
 await assert.rejects(native(ownerA,'select public.shiyi_site_v2_publish($1::uuid,3,170) as r',[u.upload]));
 const published=await native(ownerA,'select public.shiyi_site_v2_publish($1::uuid,2,170) as r',[u.upload]);
 assert.equal(published.count,170);assert.match(published.code,/^[a-f0-9]{64}$/);
 await assert.rejects(native(ownerB,'select public.shiyi_site_v2_publish($1::uuid,2,170) as r',[u.upload]));
 await db.exec('set role anon');await assert.rejects(db.query("select * from shiyi_remote_private.v2_chunks"));await db.exec('reset role');
 const claim='select public.shiyi_site_v2_claim($1,$2) as r';
 const g=await remote(claim,[published.code,site]);assert.match(g.capability,/^[a-f0-9]{64}$/);assert.match(g.refresh,/^[a-f0-9]{64}$/);
 await assert.rejects(remote(claim,[published.code,site]));
 const recall='select public.shiyi_site_v2_recall($1,$2,$3) as r';
 assert.equal((await remote(recall,[g.capability,site,'record 170'])).evidence[0].id,rows[169].id);
 await assert.rejects(remote(recall,[g.capability,'c'.repeat(32),'record 170']));
 await db.exec("update shiyi_remote_private.v2_links set cap_expires=clock_timestamp()-interval '1 second'");
 await assert.rejects(remote(recall,[g.capability,site,'record 170']));
 const rotate='select public.shiyi_site_v2_renew($1,$2,$3::uuid) as r', request='f47ac10b-58cc-4372-a567-0e02b2c3d479';
 const newer=await remote(rotate,[g.refresh,site,request]);assert.notEqual(newer.capability,g.capability);
 assert.deepEqual(await remote(rotate,[g.refresh,site,request]),newer);
 await assert.rejects(remote(rotate,[g.refresh,site,'10c1ee19-b6e7-4f36-9774-111111111111']));
 assert.equal((await remote(recall,[newer.capability,site,'record 170'])).evidence[0].id,rows[169].id);
 // Upload new records after successful ordinary sync; use same grant and keep old capability.
 const gid=(await db.query("select grant_id from shiyi_remote_private.v2_links")).rows[0].grant_id;
 await db.exec("update shiyi_private.vaults set rev=2 where owner='"+ownerA+"'");
 await assert.rejects(remote(recall,[newer.capability,site,'record 170']));
 const next=await native(ownerA,"select public.shiyi_site_v2_begin($1,2,'all_self','writer',$2::uuid) as r",[site,gid]);
 const appended={...rows[169],id:'e'.repeat(32),text:'brand-new record'};
 await native(ownerA,put,[next.upload,0,JSON.stringify([rows[0],appended])]);
 await native(ownerA,'select public.shiyi_site_v2_publish($1::uuid,1,2) as r',[next.upload]);
 assert.equal((await remote(recall,[newer.capability,site,'brand-new'])).evidence[0].id,appended.id);
 assert.equal((await remote(recall,[newer.capability,site,'record 170'])).evidence.length,0);
 // Writer may queue a new ordinary memory; only owning native sessions fetch or ack.
 const operation='10c1ee19-b6e7-4f36-9774-222222222222';
 const added={...rows[0],id:operation.replace(/-/g,''),text:'queued by GPT'};
 const write='select public.shiyi_site_v2_write($1,$2,$3::uuid,$4,$5,$6::jsonb) as r';
 const accepted=await remote(write,[newer.capability,site,operation,'append',2,JSON.stringify(added)]);
 assert.equal(accepted.status,'queued');
 assert.deepEqual(await remote(write,[newer.capability,site,operation,'append',2,JSON.stringify(added)]),accepted);
 await assert.rejects(remote(write,[newer.capability,site,operation,'append',2,JSON.stringify({...added,text:'changed'})]));
 const pending='select public.shiyi_site_v2_pending() as r';
 assert.equal((await native(ownerB,pending)).operations.length,0);
 const queued=(await native(ownerA,pending)).operations;
 assert.equal(queued.length,1);assert.equal(queued[0].record.text,'queued by GPT');
 const ack='select public.shiyi_site_v2_ack($1::uuid,$2,$3) as r';
 await assert.rejects(native(ownerB,ack,[operation,2,'applied']));
 await assert.rejects(native(ownerA,ack,[operation,2,'applied']));
 await db.exec("update shiyi_private.vaults set rev=3 where owner='"+ownerA+"'");
 const writeSync=await native(ownerA,"select public.shiyi_site_v2_begin($1,3,'all_self','writer',$2::uuid) as r",[site,gid]);
 await native(ownerA,put,[writeSync.upload,0,JSON.stringify([rows[0],appended,added])]);
 await native(ownerA,'select public.shiyi_site_v2_publish($1::uuid,1,3) as r',[writeSync.upload]);
 await native(ownerA,ack,[operation,3,'applied']);
 assert.equal((await native(ownerA,pending)).operations.length,0);

 await native(ownerA,'select public.shiyi_site_v2_revoke($1) as r',[site]);
 await assert.rejects(remote(recall,[newer.capability,site,'brand-new']));
 await assert.rejects(remote(rotate,[newer.refresh,site,request]));
 console.log('PASS: 170-record staged projection, new/deleted records, renewable access, one-use pairing, account/site isolation, stale/incomplete rejection and revoke');
}catch(e){console.error(e.code??"",e.message);process.exitCode=1;}finally{await db.close()}
