// Offline only. Fake identities and vault secret, real repo RPCs and pgcrypto.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';
const require=createRequire(process.env.SHIYI_PGLITE_FIXTURE_DIR
  ? join(process.env.SHIYI_PGLITE_FIXTURE_DIR,'package.json') : process.env.SHIYI_PGLITE_MODULE || import.meta.url);
const {PGlite}=await import(process.env.SHIYI_PGLITE_MODULE || pathToFileURL(require.resolve('@electric-sql/pglite')).href);
const {pgcrypto}=await import(pathToFileURL(require.resolve('@electric-sql/pglite/contrib/pgcrypto')).href);
const db=new PGlite({extensions:{pgcrypto}});
const A='10000000-0000-4000-8000-000000000001', B='20000000-0000-4000-8000-000000000002';
const file=p=>readFile(new URL(p,import.meta.url),'utf8');
const q=async(sql,args=[])=>(await db.query(sql,args)).rows[0]?.r;
async function as(owner,sql,args=[],jwt={}){
  await db.exec(owner===null?'set role anon':'set role authenticated');
  try {
    await q("select set_config('request.jwt.claim.sub',$1,false),set_config('request.jwt.claims',$2,false)",[owner??'',JSON.stringify(jwt)]);
    return await q(sql,args);
  } finally {await db.exec('reset role')}
}
const native=(sql,args)=>as(A,sql,args);
const denied=(promise,code='42501')=>assert.rejects(promise,{code});
const budget=()=>q('select used_bytes::int r from shiyi_quota_private.budget');
const read='select public.shiyi_policy_read($1) r';
const put='select public.shiyi_policy_put(expected=>$1,payload=>$2,vault_rev=>$3,association_rev=>$4,task_revision=>$5,blocked=>$6::text[]) r';
const state=(known=-1)=>native(read,[known]);
const empty={rev:0,payload:null,enabled:false,blocked:[]};
const cipher='P'.repeat(60);
const row=c=>({id:c.repeat(32),topic:'example',text:'record '+c,occurred_on:'2020-01-01'});
const one={...row('1'),kind:'knowledge',valid_until:null},two={...row('2'),kind:'knowledge',valid_until:null};
const site='a'.repeat(32),other='b'.repeat(32);
const start=async(instance,gid=null)=> (await native("select public.shiyi_site_v2_begin($1,1,'selected','reader',$2) r",[instance,gid])).upload;
const chunk=(u,records)=>native('select public.shiyi_site_v2_chunk($1,0,$2::jsonb) r',[u,JSON.stringify(records)]);
const publish=(u,n)=>native('select public.shiyi_site_v2_publish($1,1,$2) r',[u,n]);
const grant=async instance=>(await native('select public.shiyi_site_v2_list() r')).grants.find(g=>g.instance===instance);
const recall=({capability,instance})=>as(null,"select public.shiyi_site_v2_recall($1,$2,'record') r",[capability,instance]);
async function pair(instance,rows){
  const u=await start(instance);
  await chunk(u,rows);
  const {code}=await publish(u,rows.length);
  return {...await as(null,'select public.shiyi_site_v2_claim($1,$2) r',[code,instance]),instance};
}
try {
  await db.exec(await file('./fixtures/account_wide_auth.sql'));
  await db.exec(`alter table shiyi_private.vaults add column ciphertext text not null default repeat('x',40)
    check(octet_length(ciphertext) between 40 and 4194304);
    alter table shiyi_private.vaults add foreign key(owner) references auth.users(id) on delete cascade;`);
  const siteSQL='../integrations/chatgpt-private/sql-candidate/';
  for(const path of ['../supabase/capacity16-candidate.sql','../supabase/default-memory-quota-1mib.sql',
    '../supabase/tasks.sql','../supabase/references.sql',siteSQL+'private_pairing_hardened_candidate.sql',
    siteSQL+'account_wide_projection_v2.sql',siteSQL+'structured_task_v1.sql',siteSQL+'structured_reference_v1.sql',
    '../supabase/shared-storage-budget-v2-candidate.sql','../supabase/associations-v1-candidate.sql'])
    await db.exec(await file(path));

  // The repo quota migration lacks site_v2_ready. Simulate a newer legacy
  // reader advertising additional metadata absent from the capacity reader.
  await db.exec(`alter function public.shiyi_read(bigint) set schema shiyi_private;
    create function public.shiyi_read(known bigint) returns jsonb
    language sql stable security definer set search_path='' as $$
      select shiyi_private.shiyi_read(known) ||
        '{"site_v2_ready":true,"extra_quota_flag":7}'::jsonb
    $$;`);
  // Real V1 and V2 pairing before migration, including a domain attached to V2.
  const v1='select public.shiyi_site_pair_create($1,1,$2::jsonb) r';
  const v1args=['c'.repeat(32),JSON.stringify([row('1')])];
  await native(v1,v1args);
  await native("select public.shiyi_association_put(0,repeat('a',50)) r");
  await native("select public.shiyi_task_put(0,repeat('t',50)) r");
  const mixed=await pair(site,[one,two]),clean=await pair(other,[two]);
  const gid=(await grant(site)).grant_id;
  await native("select public.shiyi_site_task_v1_authorize($1,$2,'reader') r",[site,gid]);
  const task={id:'TABCDEF123456',title:'Synthetic',goal:'Testing',status:'active',updated_at:'2020-01-01T00:00:00Z'};
  await native("select public.shiyi_site_task_v1_publish($1,$2,1,$3::jsonb) r",[site,gid,JSON.stringify([task])]);
  await native('select public.shiyi_site_association_v1_publish($1,$2,1,1,1,$3::jsonb) r',
    [site,gid,JSON.stringify([{task_id:task.id,ref_id:one.id}])]);
  const lookup=()=>as(null,"select public.shiyi_site_association_v1_read($1,$2,$3,'',0,6) r",[mixed.capability,site,task.id]);
  assert.equal((await lookup()).rows[0].id,one.id);
  const staged=await start(site,gid);
  await chunk(staged,[one]);
  const before=await budget();
  await db.exec(process.argv[2]?await readFile(process.argv[2],'utf8'):await file('../supabase/retention-client-gate-candidate.sql'));
  assert.equal(await budget(),before);
  const args=[0,cipher,1,1,1,[one.id]];
  assert.deepEqual(await state(),empty);
  await denied(as(null,read,[-1]));
  await denied(as(null,put,args));
  for(const claims of [{client_id:'app'},{is_anonymous:true}]){
    await denied(as(A,read,[-1],claims));
    await denied(as(A,put,args,claims));
  }
  await denied(as('',put,args));
  await denied(native('select * from shiyi_private.retention_client_gate'));
  await denied(native('select public.shiyi_retention_read(-1) r'));
  await denied(native("select public.shiyi_retention_put(1,repeat('x',40)) r"));
  assert.equal((await native('select public.shiyi_read(0) r')).rev,1);
  await denied(native(put,args));
  assert.equal((await native('select public.shiyi_site_grants() r')).grants.length,1);
  assert.deepEqual(await state(),empty);
  assert.equal(await budget(),before);
  await native('select public.shiyi_site_pair_revoke($1) r',[v1args[0]]);
  for(const bad of [null,['invalid'],[null],[one.id,one.id],[[one.id]]])
    await denied(native(put,[0,cipher,1,1,1,bad]),'22023');
  await denied(native(put,[0,'short',1,1,1,[]]),'22023');
  await denied(native(put,[0,cipher,2,1,1,[]]),'40001');
  await denied(native(put,[0,cipher,1,2,1,[]]),'40001');
  await denied(native(put,[0,cipher,1,1,2,[]]),'40001');
  await denied(as(B,put,args),'40001');
  await denied(native(put,[0,cipher,1,1,null,[]]),'22023');
  await denied(native(put,[0,cipher,1,1,0,[]]),'22023');
  await denied(native("select public.shiyi_policy_put(0,repeat('x',2097153),1,1,1,'{}') r"),'22023');
  await denied(native("select public.shiyi_policy_put(0,repeat('x',40),1,1,1,array_fill(repeat('a',32),array[65537])) r"),'22023');
  assert.deepEqual(await state(),empty);
  const base=await budget();
  const cap=async n=>q('update shiyi_quota_private.budget set limit_bytes=$1',[n]);
  await cap(base+91);
  await assert.rejects(native(put,args),/shiyi_shared_storage_budget/);
  assert.deepEqual(await state(),empty);
  assert.equal((await recall(mixed)).evidence.length,2);
  assert.equal(await budget(),base);
  await cap(base+92);
  assert.deepEqual(await native(put,args),{ok:true,rev:1,enabled:true});
  assert.equal(await budget(),base+92);
  assert.deepEqual(await state(),{rev:1,enabled:true,payload:cipher,blocked:[one.id]});
  assert.deepEqual(await state(1),{rev:1,enabled:true,payload:null,blocked:[one.id]});
  assert.deepEqual(await native(put,args),{ok:false,rev:null});
  assert.deepEqual(await as(B,read,[-1]),empty);
  assert.equal((await as(B,'select public.shiyi_read(-1) r')).rev,1);
  await denied(native(v1,v1args));
  for(const fn of ['read','read_capacity','put','put_capacity']){
    const params=fn.startsWith('read')?'-1':"1,repeat('x',40)";
    for(const suffix of ['','_internal_retention'])await denied(native('select public.shiyi_'+fn+suffix+'('+params+') r'));
  }
  const capacity=await native('select public.shiyi_retention_read(-1) r');
  assert.equal(capacity.site_v2_ready,true);
  assert.equal(capacity.extra_quota_flag,7);
  assert.equal(capacity.site_projection_ready,true);
  assert.equal(capacity.max_payload_bytes,16777216);
  assert.equal(capacity.account_payload_limit,1048576);
  await denied(native("select public.shiyi_retention_put(1,repeat('x',40)) r"));
  await denied(native("select public.shiyi_retention_put_checked(1,repeat('x',1048577),1) r"),'22023');
  await denied(recall(mixed),'40001');
  await denied(lookup(),'40001');
  assert.equal((await recall(clean)).evidence[0].id,two.id);
  assert.equal((await grant(site)).retention_pending,true);
  assert.equal((await grant(other)).retention_pending,false);
  assert.equal((await grant(site)).grant_id,gid);
  assert.equal((await native('select public.shiyi_site_task_v1_list() r')).grants[0].grant_id,gid);

  // An old staged upload cannot flip published. Replacement rolls back its
  // attempted link swap, prior upload cascade and all corresponding charges.
  await denied(publish(staged,1));
  assert.equal(await budget(),base+92);
  assert.equal((await grant(site)).retention_pending,true);
  await denied(chunk(staged,[one]));
  await cap(314572800);
  const replacement=await start(site,gid);
  await denied(chunk(replacement,[one,two]));
  await chunk(replacement,[two]);
  await denied(chunk(replacement,[one]));
  await publish(replacement,1);
  assert.equal((await grant(site)).retention_pending,false);
  assert.deepEqual((await recall(mixed)).evidence,[two]);
  assert.equal((await grant(site)).grant_id,gid);
  assert.deepEqual((await grant(site)).ids.sort(),[one.id,two.id]);
  const added=await pair('d'.repeat(32),[two]);
  assert.deepEqual((await recall(added)).evidence,[two]);
  await native("select public.shiyi_site_v2_revoke($1) r",[added.instance]);
  await denied(recall(added));

  // Another device commits a task change after policy derivation.
  await native("select public.shiyi_task_put(1,repeat('t',50)) r");
  const prior=await budget();
  await denied(native(put,[1,cipher,1,1,1,[two.id]]),'40001');
  assert.equal((await state()).rev,1);
  assert.deepEqual((await recall(mixed)).evidence,[two]);
  assert.equal((await native(put,[1,cipher,1,1,2,[one.id,two.id]])).rev,2);
  assert.equal(await budget(),prior+32);
  await denied(recall(mixed),'40001');
  await denied(recall(clean),'40001');
  await cap(prior-100);
  assert.equal((await native(put,[2,'p'.repeat(40),1,1,2,[]])).rev,3);
  assert.equal(await budget(),prior-52);
  await denied(recall(mixed),'40001'); // Unblocking never restores stale bytes.
  await cap(314572800);
  const restored=await start(site,gid);
  await chunk(restored,[one,two]);
  await publish(restored,2);
  assert.equal((await recall(mixed)).evidence.length,2);
  assert.deepEqual(await native("select public.shiyi_retention_put_checked(1,repeat('x',60),3) r"),{ok:true,rev:2});
  assert.equal((await native('select public.shiyi_retention_read(2) r')).payload,null);
  await denied(native(put,[3,cipher,1,1,2,[]]),'40001');
  // Above 4 MiB the original read deliberately has no payload. Test actual
  // capacity bytes, including a known-revision hit and a quota increase.
  await q('insert into shiyi_private.memory_quotas values ($1,16777216)',[A]);
  assert.deepEqual(await native("select public.shiyi_retention_put_checked(2,repeat('z',4194305),3) r"),{ok:true,rev:3});
  const large=await native('select public.shiyi_retention_read(2) r');
  assert.equal(large.rev,3);
  assert.equal(large.payload.length,4194305);
  assert.equal(large.account_payload_limit,16777216);
  assert.equal(large.site_v2_ready,true);
  assert.equal(large.site_projection_ready,true);
  assert.ok(!large.requires_capacity);
  assert.equal((await native('select public.shiyi_retention_read(3) r')).payload,null);
  const checked='select public.shiyi_retention_put_checked($1,$2,$3) r';
  await denied(as(null,checked,[3,cipher,3]));
  await denied(as(A,checked,[3,cipher,3],{client_id:'app'}));
  assert.deepEqual(await native(checked,[3,cipher,2]),{ok:false,rev:null});
  assert.deepEqual(await native(checked,[3,cipher,3]),{ok:true,rev:4});
  assert.deepEqual(await native(checked,[3,cipher,3]),{ok:false,rev:null});
  await q('delete from auth.users where id=$1',[A]);
  assert.equal(await budget(),40); // Only the second synthetic owner's vault.
  console.log('PASS retention policy CAS, identity, three revisions, legacy gate, V2 staging, association reads, replacement, budget and cascade');
} finally {await db.close()}
