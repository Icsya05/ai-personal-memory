const {PGlite}=require('@electric-sql/pglite')
const fs=require('node:fs'),assert=require('node:assert/strict')
const sync=require('../personal_memory/web/cloud.js')
const task={id:'T123456789ABC',title:'仅测试标题',status:'active',goal:'达到目标',updated_at:'2026-01-01T00:00:00Z'}
function item(n,body='仅测试正文'){return {id:n.repeat(32),task_id:task.id,kind:'progress',title:'进展',body,occurred_on:'2026-01-01',updated_at:task.updated_at}}
async function test(){
  const sql=new PGlite()
  const a='00000000-0000-0000-0000-000000000001',b=a.slice(0,-1)+'2'
  await sql.exec(`create schema auth;create role anon;create role authenticated;
    create table auth.users(id uuid primary key);insert into auth.users values ('${a}'),('${b}');
    create function auth.uid() returns uuid language sql as $$
    select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
    create function auth.jwt() returns jsonb language sql stable as $$select coalesce(nullif(current_setting('request.jwt.claims',true),'')::jsonb,'{}'::jsonb)$$;
    grant usage on schema auth to authenticated`)
  const setup=fs.readFileSync('supabase/tasks.sql','utf8')
  await sql.exec(setup); await sql.exec(setup)
  const use=uid=>sql.exec(`set role authenticated; set request.jwt.claim.sub='${uid}'`)
  const rpc=async(name,args)=>(await sql.query(name==='shiyi_task_read'?'select public.shiyi_task_read($1) r':'select public.shiyi_task_put($1,$2) r',Object.values(args))).rows[0].r
  const read=()=>rpc('shiyi_task_read',{known:-1})
  await sql.exec('set role anon');await assert.rejects(read)
  await use('');await assert.rejects(read)
  await use(a)
  const s={binding:'test/'+a,key:await sync.derive('synthetic-password',a)}
  const pc={rows:[task,item('a')]},phone={rows:[]}
  const go=async (client,server=rpc)=>sync.exchangeTasks(s,client,server,async incoming=>{Object.assign(client,incoming);return true})
  await go(pc)
  assert.equal((await read()).rev,1)
  assert.ok(!(await read()).payload.includes("仅测试"))
  assert.equal((await rpc('shiyi_task_put',{expected:0,payload:'a'.repeat(50)})).ok,false)
  await use(b);assert.equal((await read()).rev,0)
  assert.equal((await sql.query('select * from shiyi_tasks.snapshots')).rows.length,0)
  await use(a)
  await go(phone)
  assert.equal(phone.rows.length,2)
  const restored={rows:[],base:null,rev:pc.rev}
  await go(restored)
  assert.deepEqual(restored.rows,pc.rows,'restoring a pre-task backup must download unchanged cloud revision')
  phone.rows.push(item('b','离线补记'))
  pc.rows.push(item('c'))
  await go(pc);await go(phone);await go(pc)
  assert.equal(pc.rows.length,4)
  assert.equal(pc.rows.find(x=>x.id===item('b').id).body,'离线补记')
  phone.rows.find(x=>x.id===item('a').id).body='手机修改'
  pc.rows.find(x=>x.id===item('a').id).body='电脑修改'
  await go(pc);await go(phone);await go(pc)
  assert.equal(pc.rows.filter(x=>x.status==='paused').length,1)
  assert.ok(pc.rows.find(x=>x.body==='手机修改'))
  assert.ok(pc.rows.find(x=>x.body==='电脑修改'))
  const rev=(await read()).rev
  await go(phone);await go(pc)
  assert.equal((await read()).rev,rev)
  pc.rows=pc.rows.filter(x=>x.id!==item('c').id)
  await go(pc);await go(phone)
  assert.ok(!phone.rows.find(x=>x.id===item('c').id))
  const other={...s,key:await sync.derive('wrong password',a)}
  await assert.rejects(sync.exchangeTasks(other,{rows:[]},rpc,async()=>true),/解密/)
  await assert.rejects(sync.exchangeTasks(s,{rows:[],rev:900},rpc,async()=>true),/回退/)
  const offline=structuredClone(pc)
  pc.rows=pc.rows.filter(x=>x.task_id!==task.id&&x.id!==task.id)
  offline.rows.push(item('d','断网时记下的新进度'))
  await go(pc);await go(offline);await go(pc)
  assert.ok(!pc.rows.some(x=>x.id===task.id))
  assert.ok(pc.rows.some(x=>x.body==='断网时记下的新进度'))
  await go(phone)
  assert.ok(!phone.rows.some(x=>x.task_id===task.id))
  // A pair of edits and opposite deletions must preserve both variants.
  const left={rows:[{...task,id:'T111111111111'},...['e','f'].map(n=>({...item(n),task_id:'T111111111111'}))]}
  await go(left)
  const right=structuredClone(left)
  left.rows=left.rows.filter(r=>r.id!==item('e').id)
  right.rows=right.rows.filter(r=>r.id!==item('f').id)
  left.rows.find(r=>r.id===item('f').id).body='修改甲'
  right.rows.find(r=>r.id===item('e').id).body='修改乙'
  await go(left);await go(right);await go(left)
  for(const body of ['修改甲','修改乙'])assert.ok(left.rows.some(r=>r.body===body),body)
  await assert.rejects(go({rows:[task,{id:'L'+'f'.repeat(32),deleted:true}]}))
  await sql.close()
  console.log('OK task SQL isolation, CAS, offline merges, protected conflicts, deletion, wrong key and rollback')
}
test().catch(e=>{console.error(e);process.exitCode=1})
