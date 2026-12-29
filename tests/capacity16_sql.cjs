const {PGlite}=require('@electric-sql/pglite')
const assert=require('node:assert/strict')
const fs=require('node:fs')
;(async()=>{const db=new PGlite();try{
  await db.exec(`create schema auth;create role anon;create role authenticated;
    create table auth.users(id uuid primary key);
    insert into auth.users values('10000000-0000-4000-8000-000000000001'),('20000000-0000-4000-8000-000000000002');
    create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
    create function auth.jwt() returns jsonb language sql stable as $$ select coalesce(nullif(current_setting('request.jwt.claims',true),'')::jsonb,'{}'::jsonb) $$;
    grant usage on schema auth to anon,authenticated; grant execute on function auth.uid(),auth.jwt() to anon,authenticated;`)
  await db.exec(fs.readFileSync('supabase/setup.sql','utf-8'))
  await db.exec(fs.readFileSync('supabase/capacity16-candidate.sql','utf-8'))
  await db.exec(`set role authenticated;select set_config('request.jwt.claim.sub','10000000-0000-4000-8000-000000000001',false);
    select set_config('request.jwt.claims','{}',false);`)
  let x=await db.query("select public.shiyi_put_capacity(0,repeat('x',16777216)) as r")
  assert.equal(x.rows[0].r.rev,1)
  x=await db.query("select public.shiyi_read(-1) as r")
  assert.equal(x.rows[0].r.requires_capacity,true);assert.equal(x.rows[0].r.payload,null)
  x=await db.query("select octet_length(public.shiyi_read_capacity(-1)->>'payload') as n")
  assert.equal(x.rows[0].n,16777216)
  await assert.rejects(db.query("select public.shiyi_put(1,repeat('x',100))"),/capacity/i)
  await assert.rejects(db.query("select public.shiyi_put_capacity(1,repeat('x',16777217))"),/capacity/)
  x=await db.query("select public.shiyi_put_capacity(0,repeat('x',100)) as r")
  assert.equal(x.rows[0].r.ok,false)
  await db.exec("select set_config('request.jwt.claim.sub','20000000-0000-4000-8000-000000000002',false)")
  x=await db.query("select public.shiyi_read_capacity(-1) as r");assert.equal(x.rows[0].r.rev,0)
  await db.exec("select set_config('request.jwt.claim.sub','10000000-0000-4000-8000-000000000001',false);select set_config('request.jwt.claims','{\"client_id\":\"third-party\"}',false)")
  await assert.rejects(db.query("select public.shiyi_read_capacity(-1)"),/insufficient_privilege|permission denied/)
  await db.exec("select set_config('request.jwt.claims','{}',false)")
  x=await db.query("select public.shiyi_put_capacity(1,repeat('y',100)) as r");assert.equal(x.rows[0].r.rev,2)
  x=await db.query("select public.shiyi_read(-1) as r");assert.equal(x.rows[0].r.payload,'y'.repeat(100))
  console.log('PASS 16 MiB SQL exact cap, v1 fail-closed on large existing data, v2 CAS and account isolation')
 }finally{await db.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
