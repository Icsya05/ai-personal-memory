const {Client}=require('pg')
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict')
const root=path.resolve(__dirname,'..')
// Run only against a disposable local PostgreSQL cluster. This test creates
// cluster roles and a temporary database; never point it at production.
if(process.env.SHIYI_TEST_PG_DISPOSABLE!=='1'||!process.env.SHIYI_TEST_PG_PORT)
 throw Error('Set SHIYI_TEST_PG_DISPOSABLE=1 and SHIYI_TEST_PG_PORT for a disposable local cluster')
const dbName='shiyi_test_retention_'+require('node:crypto').randomBytes(6).toString('hex')
const cfg={host:'127.0.0.1',port:Number(process.env.SHIYI_TEST_PG_PORT),
 user:process.env.SHIYI_TEST_PG_USER||'shiyi',database:dbName,connectionTimeoutMillis:3000}
const A='10000000-0000-4000-8000-000000000001',B='20000000-0000-4000-8000-000000000002'
const files=['tests/fixtures/account_wide_auth.sql','supabase/capacity16-candidate.sql',
 'supabase/default-memory-quota-1mib.sql','supabase/tasks.sql','supabase/references.sql',
 'integrations/chatgpt-private/sql-candidate/private_pairing_hardened_candidate.sql',
 'integrations/chatgpt-private/sql-candidate/account_wide_projection_v2.sql',
 'integrations/chatgpt-private/sql-candidate/structured_task_v1.sql',
 'integrations/chatgpt-private/sql-candidate/structured_reference_v1.sql',
 'supabase/shared-storage-budget-v2-candidate.sql','supabase/associations-v1-candidate.sql',
 'supabase/task-native-auth-candidate.sql',
 'supabase/site-task-link-queue-candidate.sql','supabase/site-task-material-link-candidate.sql',
 'integrations/chatgpt-private/sql-candidate/whole_library_pairing_v1.sql',
 'integrations/chatgpt-private/sql-candidate/scoped_preference_context_candidate.sql',
 'supabase/retention-client-gate-candidate.sql']
async function connect(database=dbName){let c=new Client({...cfg,database});await c.connect();return c}
const q=async(c,s,p=[]) => (await c.query(s,p)).rows[0]?.r
async function as(c,id){await c.query('set role authenticated');await c.query("select set_config('request.jwt.claim.sub',$1,false),set_config('request.jwt.claims','{}',false)",[id]);await c.query("set statement_timeout='8s'")}
async function waitBlocked(admin,pid){
 for(let i=0;i<80;i++){
   let b=await q(admin,'select cardinality(pg_blocking_pids($1))>0 r',[pid])
   if(b)return
   await new Promise(r=>setTimeout(r,25))
 }
 throw Error('expected database lock wait not observed')
}
;(async()=>{
 const control=await connect('postgres')
 await control.query('create database "'+dbName+'"')
 const admin=await connect(),one=await connect(),two=await connect()
 try{
  const preflight=fs.readFileSync(path.join(root,'supabase/retention-upgrade-preflight.sql'),'utf8')
  const inspect=async()=>Object.fromEntries((await admin.query(preflight)).rows.map(r=>[r.check_name,r.result]))
  const empty=await inspect()
  assert.equal(empty['ordinary vault'],'missing')
  assert.equal(empty['retention gate state'],'not installed: review prerequisites')
  for(let i=0;i<files.length;i++){
   if(i===files.length-1){
    const ready=await inspect()
    assert.equal(ready['Site preference reader'],'present')
    assert.equal(ready['shared budget'],'present')
    assert.equal(ready['retention gate state'],'not installed: review prerequisites')
    assert.ok(Object.entries(ready).every(([k,v])=>k==='retention gate state'||v==='present'))
   }
   let sql=fs.readFileSync(path.join(root,files[i]),'utf8')
   // Roles are cluster-wide and may already exist from a previous test run.
   if(i===0)sql=sql.replace('create role anon nologin;', ()=>"do $$ begin if not exists(select from pg_roles where rolname='anon') then create role anon nologin; end if; end $$;")
     .replace('create role authenticated nologin;', ()=>"do $$ begin if not exists(select from pg_roles where rolname='authenticated') then create role authenticated nologin; end if; end $$;")
   await admin.query(sql)
   if(i===0)await admin.query(`alter table shiyi_private.vaults add column ciphertext text not null default repeat('x',40) check(octet_length(ciphertext) between 40 and 4194304);
     alter table shiyi_private.vaults add foreign key(owner) references auth.users(id) on delete cascade;`)
  }
  assert.equal((await inspect())['retention gate state'],'installed: review definitions and ACLs')
  console.log('PASS read-only preflight distinguishes empty, prerequisite and installed states')
  await as(one,A);await as(two,A)
  await q(one,"select public.shiyi_association_put(0,repeat('a',50)) r")
  await q(one,"select public.shiyi_task_put(0,repeat('t',50)) r")
  const policy="select public.shiyi_policy_put($1,repeat('p',50),$2,1,1,'{}'::text[]) r"
  const put="select public.shiyi_retention_put_checked($1,repeat('v',50),$2) r"
  assert.equal((await q(one,policy,[0,1])).rev,1)
  const pid=await q(two,'select pg_backend_pid() r')
  await one.query('begin')
  assert.equal((await q(one,put,[1,1])).rev,2)
  const waiting=q(two,policy,[1,1]).then(value=>({value}),error=>({error}))
  await waitBlocked(admin,pid)
  await one.query('commit')
  const conflict=await waiting
  assert.equal(conflict.error?.code,'40001','policy must reject stale vault after waiting')
  console.log('PASS checked write blocks policy change; stale vault rejected')
  await one.query('begin')
  assert.equal((await q(one,policy,[1,2])).rev,2)
  const old=q(two,put,[2,1]).then(value=>({value}),error=>({error}))
  await waitBlocked(admin,pid)
  await one.query('commit')
  assert.deepEqual((await old).value,{ok:false,rev:null})
  console.log('PASS policy change blocks old checked write; stale policy rejected')
  await one.query('begin')
  assert.equal((await q(one,put,[2,2])).rev,3)
  const competing=q(two,put,[2,2]).then(value=>({value}),error=>({error}))
  await waitBlocked(admin,pid)
  await one.query('commit')
  assert.deepEqual((await competing).value,{ok:false,rev:null})
  console.log('PASS competing vault writers use CAS without overwrite')
  // First activation must also wait for an in-flight legacy ordinary write.
  await admin.query('reset role')
  const third=await connect(),fourth=await connect()
  try{
   await as(third,B);await as(fourth,B)
   await q(third,"select public.shiyi_association_put(0,repeat('a',50)) r")
   await q(third,"select public.shiyi_task_put(0,repeat('t',50)) r")
   const p4=await q(fourth,'select pg_backend_pid() r')
   await third.query('begin')
   assert.equal((await q(third,"select public.shiyi_put_capacity(1,repeat('x',50)) r")).rev,2)
   const enable=q(fourth,policy,[0,1]).then(value=>({value}),error=>({error}))
   await waitBlocked(admin,p4)
   await third.query('commit')
   assert.equal((await enable).error?.code,'40001')
   console.log('PASS first policy activation waits for legacy write and rejects stale snapshot')
   await third.query('begin')
   assert.equal((await q(third,policy,[0,2])).rev,1)
   const legacy=q(fourth,"select public.shiyi_put_capacity(2,repeat('x',50)) r")
     .then(value=>({value}),error=>({error}))
   await waitBlocked(admin,p4)
   await third.query('commit')
   assert.equal((await legacy).error?.code,'42501')
   console.log('PASS legacy write after first activation is denied')
  }finally{await third.end();await fourth.end()}
 }finally{
  await one.end();await two.end();await admin.end()
  try{await control.query('drop database "'+dbName+'"')}finally{await control.end()}
 }
})().catch(e=>{console.error(e);process.exitCode=1})
