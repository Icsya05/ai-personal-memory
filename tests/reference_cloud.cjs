const {PGlite}=require('@electric-sql/pglite');
const fs=require('node:fs'),assert=require('node:assert/strict');
const {exchangeReferences,derive,referenceProjectionRows}=require('../personal_memory/web/cloud.js');
const A='10000000-0000-4000-8000-000000000001',B='20000000-0000-4000-8000-000000000002';
const id='a'.repeat(32),stamp='2026-12-30T08:00:00Z';
const doc={id,subject:'reference',topic:'Synthetic knowledge',kind:'knowledge',text:'summary',body:'原始参考资料\n'.repeat(2200),section:'Synthetic source',occurred_on:'2026-12-29',updated_at:stamp};
async function test(){
 const db=new PGlite();
 try{
  await db.exec("create schema auth;create role anon;create role authenticated;create table auth.users(id uuid primary key);insert into auth.users values ('"+A+"'),('"+B+"');create function auth.uid() returns uuid language sql as $$select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid$$;create function auth.jwt() returns jsonb language sql as $$select coalesce(nullif(current_setting('request.jwt.claims',true),'')::jsonb,'{}'::jsonb)$$;grant usage on schema auth to authenticated");
  const sql=fs.readFileSync('supabase/references.sql','utf8');await db.exec(sql);await db.exec(sql);
  const use=async(uid,claims='{}')=>{await db.exec('set role authenticated');await db.query("select set_config('request.jwt.claim.sub',$1,false),set_config('request.jwt.claims',$2,false)",[uid,claims])};
  const rpc=async(name,args)=>(await db.query('select public.'+name+'('+Object.keys(args).map((k,i)=>'$'+(i+1)).join(',')+') r',Object.values(args))).rows[0].r;
  await db.exec('set role anon');await assert.rejects(rpc('shiyi_reference_read',{known:-1}));
  await use(A,'{"client_id":"external"}');await assert.rejects(rpc('shiyi_reference_read',{known:-1}));
  await use(A,'{"is_anonymous":true}');await assert.rejects(rpc('shiyi_reference_read',{known:-1}));
  await use(A);
  const s={binding:'test/'+A,key:await derive('synthetic-password',A)};
  const pc={rows:[doc],rev:0,base:null},phone={rows:[],rev:0,base:null};
  const go=(x,c=async next=>{Object.assign(x,next,{restored:{}});return true})=>exchangeReferences(s,x,rpc,c);
  await go(pc);
  const cloud=await rpc('shiyi_reference_read',{known:-1});assert.equal(cloud.rev,1);
  assert(!cloud.payload.includes('原始参考资料'));
  await assert.rejects(exchangeReferences({...s,key:await derive('wrong',A)},phone,rpc,async()=>true));
  await use(B);assert.equal((await rpc('shiyi_reference_read',{known:-1})).rev,0);
  assert.equal((await db.query('select count(*)::int n from shiyi_references.snapshots')).rows[0].n,0);
  await use(A);
  await go(phone);assert.equal(phone.rows[0].body,doc.body);
  const restored={rows:[],rev:pc.rev,base:pc.base};await go(restored);assert.equal(restored.rows[0].body,doc.body);
  assert.equal((await rpc('shiyi_reference_put',{expected:0,payload:'x'.repeat(40)})).ok,false);
  pc.rows[0].body='PC changed';phone.rows[0].body='Phone changed';
  await go(pc);await go(phone);await go(pc);
  assert.equal(pc.rows.length,2);assert.deepEqual(new Set(pc.rows.map(x=>x.body)),new Set(['PC changed','Phone changed']));
  const rev=pc.rev;await go(phone);await go(pc);assert.equal(pc.rev,rev);
  const stale=structuredClone(phone);
  pc.rows=pc.rows.map(x=>x.id===id?{id,deleted:true}:x);
  await go(pc);stale.rows.find(x=>x.id===id).body='Offline version';
  await go(stale);await go(pc);
  assert(pc.rows.find(x=>x.id===id).deleted);
  assert(pc.rows.some(x=>x.body==='Offline version'));
  const empty={rows:[],base:null,rev:0};await go(empty);
  assert(empty.rows.find(x=>x.id===id).deleted);
  assert.equal(empty.rows.length,pc.rows.length);
  pc.rows.push({...doc,id:'b'.repeat(32),body:'Another reference'});
  await assert.rejects(go(pc,async()=>false));
  await go(pc);assert.equal(pc.rows.filter(x=>x.id==='b'.repeat(32)).length,1);
  await use(B);
  const cloudLive='c'.repeat(32), cloudDeleted='d'.repeat(32), unrelated='e'.repeat(32),
    oldCopy='f'.repeat(32), historicalOnly='1'.repeat(32), independent='2'.repeat(32);
  const authoritative={rows:[{...doc,id:cloudLive,body:'Current cloud body'},
    {id:cloudDeleted,deleted:true}],base:null,rev:0};
  await go(authoritative);
  const imports={rows:[
    {id:cloudLive,deleted:true},{...doc,id:cloudDeleted,body:'Stale backup body'},
    {...doc,id:unrelated,body:'Independent backup reference'},
    {...doc,id:oldCopy,body:'Stale re-exported backup copy'},
    {id:historicalOnly,deleted:true},{...doc,id:independent,body:'Independent device reference'}],
    restored:{[cloudLive]:cloudLive,[cloudDeleted]:cloudDeleted,[unrelated]:unrelated,
      [oldCopy]:cloudDeleted,[historicalOnly]:historicalOnly}};
  const restoredDevice={...structuredClone(imports),base:null,rev:0};
  await go(restoredDevice);
  assert.equal(restoredDevice.rev,2);
  const expectedProjection=new Set(['Current cloud body','Independent backup reference','Independent device reference']);
  const visible=x=>new Set(referenceProjectionRows(x.rows,'2027-01-01').map(row=>row.body));
  assert.deepEqual(visible(restoredDevice),expectedProjection);
  assert.deepEqual(new Set(restoredDevice.rows.map(row=>row.id)),new Set([cloudLive,cloudDeleted,unrelated,independent]));
  assert(restoredDevice.rows.find(row=>row.id===cloudDeleted).deleted);
  const fresh={rows:[],base:null,rev:0};await go(fresh);
  assert.deepEqual(visible(fresh),expectedProjection);
  const repeated={...fresh,rows:[...fresh.rows,...imports.rows.filter(row=>[oldCopy,historicalOnly].includes(row.id))],
    restored:{[oldCopy]:cloudDeleted,[historicalOnly]:historicalOnly}};
  await go(repeated);
  assert.deepEqual(visible(repeated),expectedProjection);
  assert.deepEqual(repeated.rows,fresh.rows);
  assert.equal(repeated.rev,2);
  console.log('PASS old backup tombstones, live rows, re-exported copies, independent records and repeated restores');
  console.log('PASS reference archive encrypted sync, independent revision, account/OAuth isolation, no missing-row delete, conflict copies, tombstone, failed commit retry');
 }finally{await db.close()}
}
test().catch(e=>{console.error(e.code??'',e.message);process.exitCode=1});
