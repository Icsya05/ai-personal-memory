// NODE_PATH can point at an external install of @electric-sql/pglite.
const {PGlite} = require('@electric-sql/pglite')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const id = 'a'.repeat(32), second='b'.repeat(32)
const row = (text, key=id) => ({id:key, text, topic:'饮食', kind:'preference', occurred_on:'2026-01-01'})
async function main() {
  const sql = new PGlite()
  const a='00000000-0000-0000-0000-000000000001', b=a.slice(0,-1)+'2'
  await sql.exec(`create schema auth; create role anon; create role authenticated;
    create table auth.users(id uuid primary key); insert into auth.users values ('${a}'), ('${b}');
    create function auth.uid() returns uuid language sql as $$
    select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
    create function auth.jwt() returns jsonb language sql stable as $$select coalesce(nullif(current_setting('request.jwt.claims',true),'')::jsonb,'{}'::jsonb)$$;`)
  const migration=fs.readFileSync('supabase/setup.sql','utf8')
  await sql.exec(migration); await sql.exec(migration)
  const use=uid=>sql.exec(`set role authenticated; set request.jwt.claim.sub='${uid}'`)
  const rpc=async (name,args)=> (await sql.query(
    name==='shiyi_read'?'select public.shiyi_read($1) as r':'select public.shiyi_put($1,$2) as r',Object.values(args))).rows[0].r
  await sql.exec('set role anon')
  await assert.rejects(rpc('shiyi_read',{known:0}), /permission denied/)
  await use('')
  await assert.rejects(rpc('shiyi_read',{known:0}))
  await use(a)
  await assert.rejects(sql.query('select * from shiyi_private.vaults'),/permission denied/)
  assert.equal((await rpc('shiyi_read',{known:0})).rev,0)
  const c=require('../personal_memory/web/cloud.js')
  const session=async secret=>({binding:'test/'+a,key:await c.derive(secret,'test/'+a),base:{},rev:0})
  const pc=await session('long passphrase'), phone=await session('long passphrase')
  let desktop=[row('我喜欢茶')], mobile=[]
  async function sync(s,rows,transport=rpc) {
    let saved=[]
    const state=await c.exchange(s,rows,transport,async changes=>{saved=changes;return true})
    Object.assign(s,state)
    for(const change of saved) {
      let idx=rows.findIndex(r=>r.id===change.id)
      if(idx<0) rows.push(change);else rows[idx]=change
    }
  }
  await sync(pc,desktop)
  const raw=await rpc('shiyi_read',{known:-1})
  assert.equal(raw.rev,1);assert.ok(!raw.payload.includes('喜欢'))
  assert.equal((await rpc('shiyi_read',{known:1})).payload,null)
  assert.equal((await rpc('shiyi_put',{expected:0,payload:raw.payload})).ok,false)
  await use(b)
  assert.equal((await rpc('shiyi_read',{known:0})).rev,0)
  assert.equal((await rpc('shiyi_put',{expected:1,payload:raw.payload})).ok,false)
  await use(a)
  await assert.rejects(sync(await session('wrong password'),[]),/口令/)
  await sync(phone,mobile);assert.equal(mobile[0].text,'我喜欢茶')
  desktop[0].text='我更喜欢红茶';mobile[0].text='我更喜欢白茶'
  await sync(pc,desktop);await sync(phone,mobile);await sync(pc,desktop)
  assert.equal(mobile.length,2);assert.equal(desktop.length,2)
  assert.ok(mobile.find(r=>r.superseded && r.text==='我更喜欢白茶'))
  desktop[0]={id,deleted:true};mobile[0].text='离线修改'
  await sync(pc,desktop);await sync(phone,mobile)
  assert.equal(mobile[0].deleted,true)
  desktop.push(row('我喜欢橙子',second))
  mobile.push({...row('我不喜欢橙子','c'.repeat(32)),occurred_on:'2026-01-02'})
  let race=true
  await sync(pc,desktop,async(name,args)=>{
    if(name==='shiyi_put'&&race){race=false;await sync(phone,mobile)}
    return rpc(name,args)
  })
  await sync(phone,mobile)
  assert.equal(mobile.find(r=>r.id===second).superseded,true)
  assert.equal(mobile.filter(r=>!r.deleted&&!r.superseded).length,1)
  const rev=phone.rev
  await sync(phone,mobile);assert.equal(phone.rev,rev)
  // Edit while the first device is uploading and another device's download is pending.
  desktop.push(row('同步期间的第一版','d'.repeat(32)))
  const pending=await c.exchange(pc,desktop,rpc,async()=>false)
  assert.equal(pending.retry,true)
  delete pending.retry
  desktop.at(-1).text='同步期间的第二版'
  await sync(pending,desktop);await sync(phone,mobile)
  assert.ok(mobile.some(r=>r.text==='同步期间的第二版' && !r.superseded))
  assert.ok(!mobile.some(r=>r.text==='同步期间的第一版'))
  await sql.close()
  console.log('PASS PostgreSQL isolation, CAS race, encrypted restore, conflict history, deletion, preferences, idle polling')
}
main().catch(e=>{console.error(e);process.exitCode=1})
