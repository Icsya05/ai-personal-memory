import {execFileSync} from 'node:child_process';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {join} from 'node:path';
import assert from 'node:assert/strict';
import {createHandler} from '../integrations/chatgpt-private/site-template/worker/index.js';
const require=createRequire(process.env.SHIYI_PGLITE_FIXTURE_DIR?join(process.env.SHIYI_PGLITE_FIXTURE_DIR,'package.json'):import.meta.url);
const {PGlite}=await import(pathToFileURL(require.resolve('@electric-sql/pglite')).href);
const {pgcrypto}=await import(pathToFileURL(require.resolve('@electric-sql/pglite/contrib/pgcrypto')).href);
const {planTaskPendingWrites,exchangeTasks,exchangeTaskInbox,derive}=createRequire(import.meta.url)('../personal_memory/web/cloud.js');
const db=new PGlite({extensions:{pgcrypto}});
const A='10000000-0000-4000-8000-000000000001',B='20000000-0000-4000-8000-000000000002',site='d'.repeat(32);
const H={id:'TABCDEF123456',title:'Synthetic project',goal:'Learn ceramics',status:'active',updated_at:'2026-12-30T07:00:00.000Z'};
const M={id:'a'.repeat(32),task_id:H.id,kind:'milestone',title:'First stage',body:'Practice',occurred_on:'2026-12-30',milestone_state:'active',updated_at:H.updated_at};
const call=async(q,p=[]) => (await db.query(q,p)).rows[0].r;
async function native(owner,q,p=[]){await db.exec('set role authenticated');try{await db.query("select set_config('request.jwt.claim.sub',$1,false)",[owner]);await db.exec("select set_config('request.jwt.claims','{}',false)");return await call(q,p)}finally{await db.exec('reset role')}}
async function remote(q,p=[]){await db.exec('set role anon');try{return await call(q,p)}finally{await db.exec('reset role')}}
async function pair(owner,permission){
 const u=await native(owner,'select public.shiyi_site_v2_begin($1,1,\'all_self\',$2,null) as r',[site,permission]);
 const p=await native(owner,'select public.shiyi_site_v2_publish($1::uuid,0,0) as r',[u.upload]);
 const g=await remote('select public.shiyi_site_v2_claim($1,$2) as r',[p.code,site]);
 return {...g,gid:(await db.query('select grant_id from shiyi_remote_private.v2_links where owner=$1',[owner])).rows[0].grant_id};
}
try{
 for(const path of ['./fixtures/account_wide_auth.sql','../integrations/chatgpt-private/sql-candidate/private_pairing_hardened_candidate.sql','../integrations/chatgpt-private/sql-candidate/account_wide_projection_v2.sql','../supabase/tasks.sql','../integrations/chatgpt-private/sql-candidate/structured_task_v1.sql'])await db.exec(await readFile(new URL(path,import.meta.url),'utf8'));
 const a=await pair(A,'writer'),b=await pair(B,'reader');
 await db.query('insert into shiyi_tasks.snapshots values($1,1,$2),($3,1,$2)',[A,'x'.repeat(40),B]);
 const auth='select public.shiyi_site_task_v1_authorize($1,$2::uuid,$3) as r';
 const pub='select public.shiyi_site_task_v1_publish($1,$2::uuid,$3,$4::jsonb) as r';
 const list='select public.shiyi_site_task_v1_read($1,$2,$3,0,20) as r';
 await assert.rejects(remote(list,[a.capability,site,null]),'ordinary grant alone must not read tasks');
 await assert.rejects(native(B,auth,[site,a.gid,'writer']));
 await assert.rejects(native(B,auth,[site,b.gid,'writer']));
 await native(A,auth,[site,a.gid,'writer']);
 await native(B,auth,[site,b.gid,'reader']);
 await assert.rejects(native(A,pub,[site,a.gid,0,JSON.stringify([H,M])]),'stale revision');
 await assert.rejects(native(A,pub,[site,a.gid,1,JSON.stringify([{...H,label_rules:'private'}])]),'protected labels');
 await assert.rejects(native(A,pub,[site,a.gid,1,JSON.stringify([{...H,goal:'password: fixture-secret'}])]),'explicit credential');
 await assert.rejects(native(A,pub,[site,a.gid,1,JSON.stringify([M])]),'missing parent');
 await native(A,pub,[site,a.gid,1,JSON.stringify([H,M])]);
 const hb={...H,id:'T123456789ABC',title:'B private'};
 await native(B,pub,[site,b.gid,1,JSON.stringify([hb])]);
 const l=await remote(list,[a.capability,site,null]);assert.equal(l.permission,'writer');assert.deepEqual(l.rows,[H]);
 assert.deepEqual((await remote(list,[a.capability,site,H.id])).rows,[M]);
 assert.deepEqual((await remote(list,[b.capability,site,null])).rows,[hb]);
 await assert.rejects(remote(list,[b.capability,site,H.id]));
 const write='select public.shiyi_site_task_v1_write($1,$2,$3::uuid,$4,$5,$6::jsonb) as r';
 const pending='select public.shiyi_site_task_v1_pending() as r';
 const ack='select public.shiyi_site_task_v1_ack($1::uuid,$2,$3) as r';
 const req='00000000-0000-4000-8000-000000000011';
 const create={title:'New task',goal:'Test pottery',occurred_on:'2026-12-30',milestones:[{title:'Practice',body:'One practice',milestone_state:'active'}]};
 await assert.rejects(remote(write,[b.capability,site,req,'create_task',1,JSON.stringify(create)]));
 await assert.rejects(remote(write,[a.capability,site,req,'create_task',0,JSON.stringify(create)]));
 await assert.rejects(remote(write,[a.capability,site,req,'create_task',1,JSON.stringify({...create,goal:'token: fixture-token'})]));
 await assert.rejects(remote(write,[a.capability,site,req,'create_task',1,JSON.stringify({...create,milestones:[{...create.milestones[0],milestone_state:'done'}]})]));
 const queued=await remote(write,[a.capability,site,req,'create_task',1,JSON.stringify(create)]);
 assert.equal(queued.status,'queued');assert.deepEqual(await remote(write,[a.capability,site,req,'create_task',1,JSON.stringify(create)]),queued);
 await assert.rejects(remote(write,[a.capability,site,req,'create_task',1,JSON.stringify({...create,goal:'Different'})]));
 await assert.rejects(remote(write,[a.capability,site,'00000000-0000-4000-8000-000000000012','update_task',1,JSON.stringify({task_id:hb.id,goal:'Wrong account'})]));
 await assert.rejects(remote(write,[a.capability,site,'00000000-0000-4000-8000-000000000012','set_milestone',1,JSON.stringify({task_id:H.id,entry_id:M.id,milestone_state:'done'})]));
 assert.equal((await native(B,pending)).operations.length,0);
 const ops=(await native(A,pending)).operations;assert.equal(ops.length,1);
 const applied=await planTaskPendingWrites([H,M],ops,1);
 assert.equal(applied.outcomes[0].outcome,'applied');assert.equal(applied.rows.length,4);
 await assert.rejects(native(B,ack,[req,1,'applied']));
 await assert.rejects(native(A,ack,[req,1,'applied']));
 await db.query('update shiyi_tasks.snapshots set rev=2 where owner=$1',[A]);
 await native(A,pub,[site,a.gid,2,JSON.stringify([H,M])]);
 await assert.rejects(native(A,ack,[req,2,'applied']),'no phantom applied receipt');
 await native(A,pub,[site,a.gid,2,JSON.stringify(applied.rows)]);
 assert.equal((await native(A,ack,[req,2,'applied'])).status,'applied');
 assert.equal((await remote(write,[a.capability,site,req,'create_task',1,JSON.stringify(create)])).status,'applied');
 assert.equal((await native(A,pending)).operations.length,0);
 const ids=['00000000-0000-4000-8000-000000000021','00000000-0000-4000-8000-000000000022','00000000-0000-4000-8000-000000000023'];
 const requests=[['update_task',{task_id:H.id,goal:'Updated goal'}],['add_progress',{task_id:H.id,title:'New progress',body:'Observed actual result',occurred_on:'2026-12-30',next_step:'Repeat'}],['set_milestone',{task_id:H.id,entry_id:M.id,milestone_state:'done',evidence:'  \tActual practice evidence\n '}]];
 for(let i=0;i<ids.length;i++)assert.equal((await remote(write,[a.capability,site,ids[i],requests[i][0],2,JSON.stringify(requests[i][1])])).status,'queued');
 const more=await planTaskPendingWrites(applied.rows,(await native(A,pending)).operations,2);
 assert.deepEqual(more.outcomes.map(x=>x.outcome),['applied','applied','applied']);
 await db.query('update shiyi_tasks.snapshots set rev=3 where owner=$1',[A]);
 await native(A,pub,[site,a.gid,3,JSON.stringify(more.rows)]);
 for(const id of ids)assert.equal((await native(A,ack,[id,3,'applied'])).status,'applied');
 assert.equal((await native(A,pending)).operations.length,0);
 const commit='select public.shiyi_site_task_v1_commit($1,$2,$3::jsonb) as r';
 const commitReq='00000000-0000-4000-8000-000000000031';
 await remote(write,[a.capability,site,commitReq,'create_task',3,JSON.stringify({...create,title:'Another new project'})]);
 const commitOps=(await native(A,pending)).operations.map(({request_id,grant_id,queued_at})=>({request_id,grant_id,queued_at}));
 await assert.rejects(native(B,commit,[1,'a'.repeat(40),JSON.stringify(commitOps)]));
 await assert.rejects(native(A,commit,[3,'a'.repeat(40),JSON.stringify([{...commitOps[0],queued_at:'wrong'}])]));
 assert.equal((await native(A,commit,[3,'a'.repeat(40),JSON.stringify(commitOps)])).rev,4);
 await native(A,pub,[site,a.gid,4,JSON.stringify(more.rows)]);
 await native(A,'select public.shiyi_site_task_v1_revoke($1,$2::uuid) as r',[site,a.gid]);
 await assert.rejects(native(A,commit,[4,'b'.repeat(40),JSON.stringify(commitOps)]));
 await native(A,auth,[site,a.gid,'writer']);
 await assert.rejects(native(A,commit,[4,'b'.repeat(40),JSON.stringify(commitOps)]));
 await db.query('update shiyi_tasks.snapshots set rev=5 where owner=$1',[A]);
 await assert.rejects(remote(list,[a.capability,site,null]),'stale task projection');
 await native(A,pub,[site,a.gid,5,JSON.stringify([H,M])]);
 await native(A,'select public.shiyi_site_task_v1_revoke($1,$2::uuid) as r',[site,a.gid]);
 await assert.rejects(remote(list,[a.capability,site,null]));
 await native(A,auth,[site,a.gid,'writer']);
 // Old projection must not reappear after authorizing again.
 await assert.rejects(remote(list,[a.capability,site,null]));
 await native(A,pub,[site,a.gid,5,JSON.stringify([H,M])]);
 await native(A,'select public.shiyi_site_v2_revoke($1) as r',[site]);
 await assert.rejects(remote(list,[a.capability,site,null]));
 assert.equal((await db.query('select count(*)::int n from shiyi_remote_private.task_v1_grants where owner=$1',[A])).rows[0].n,0);
 // Actual encrypted transport, native planner and exact SQL receipt, followed by
 // phone-style task sync against the very same snapshot.
 const anew=await pair(A,'writer');
 await native(A,auth,[site,anew.gid,'writer']);
 await db.query('delete from shiyi_tasks.snapshots where owner=$1',[A]);
 const session={binding:'test/'+A,key:await derive('synthetic-password',A)};
 const pc={rows:[{...H,label_rules:'方法：观察、记录'},M]},phone={rows:[]};
 const rpc=(name,args)=>native(A,'select public.'+name+'('+Object.keys(args).map((k,i)=>'$'+(i+1)+(Array.isArray(args[k])?'::jsonb':'')).join(',')+') as r',Object.values(args).map(x=>Array.isArray(x)?JSON.stringify(x):x));
 const commitLocal=async data=>{Object.assign(pc,data);return true};
 await exchangeTasks(session,pc,rpc,commitLocal);
 await exchangeTaskInbox(session,pc,rpc,commitLocal,async()=>true);
 assert.deepEqual((await remote(list,[anew.capability,site,null])).rows,[H]);
 const realReq='00000000-0000-4000-8000-000000000041';
 let siteRow={instance:site,sealed:null,expires:null,revision:0};
 const actor='synthetic-owner',origin='https://fixture.invalid';
 const handle=createHandler({store:{row:async()=>({...siteRow}),set:async(a,revision,sealed,expires)=>{assert.equal(a,actor);assert.equal(revision,siteRow.revision);siteRow={...siteRow,sealed,expires,revision:revision+1}},clear:async()=>{}},
   backend:{claimV2:async()=>({capability:anew.capability,refresh:anew.refresh,expires_in:900}),
      taskRead:(c,i,t,start,size)=>remote('select public.shiyi_site_task_v1_read($1,$2,$3,$4,$5) as r',[c,i,t,start,size]),
      taskWrite:(c,i,r,op,known,record)=>remote(write,[c,i,r,op,known,JSON.stringify(record)]),
      taskStatus:(c,i,r)=>remote('select public.shiyi_site_task_v1_status($1,$2,$3::uuid) as r',[c,i,r])},
   key:'d'.repeat(64),clock:()=>100});
 const request=(path,body)=>new Request(origin+path,{method:'POST',headers:{origin,'oai-authenticated-user-id':actor,'content-type':'application/json'},body:JSON.stringify(body)});
 const invoke=async(name,args)=>{const r=await (await handle(request('/mcp',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}}))).json();assert.equal(r.result.isError,undefined,JSON.stringify(r));return JSON.parse(r.result.content[0].text)};
 assert.equal((await handle(request('/api/link',{code:'v2-'+'9'.repeat(64)}))).status,200);
 assert.deepEqual((await invoke('shiyi_task_list',{})).rows,[H]);
 assert.deepEqual((await invoke('shiyi_task_open',{task_id:H.id})).rows,[M]);
 assert.equal((await invoke('shiyi_task_create',{...create,request_id:realReq,expected_revision:1})).status,'queued');
 assert.equal((await invoke('shiyi_task_status',{request_id:realReq})).status,'queued');
 await assert.rejects(exchangeTaskInbox(session,pc,rpc,async()=>false,async()=>true),'native commit failed');
 assert.equal((await remote(write,[anew.capability,site,realReq,'create_task',1,JSON.stringify(create)])).status,'queued');
 await exchangeTasks(session,pc,rpc,commitLocal);
 await exchangeTaskInbox(session,pc,rpc,commitLocal,async()=>true);
 assert.equal((await invoke('shiyi_task_status',{request_id:realReq})).status,'applied');
 await exchangeTasks(session,phone,rpc,async data=>{Object.assign(phone,data);return true});
 assert.equal(phone.rows.filter(x=>!x.task_id).length,2);
 assert.equal(phone.rows.filter(x=>x.kind==='milestone').length,2);
 assert.equal(phone.rows.find(x=>x.id===H.id).label_rules,'方法：观察、记录');

 // Verify actual Windows SQLite normalization before allowing the SQL receipt.
 const rid=n=>'00000000-0000-4000-8000-'+String(n).padStart(12,'0');
 const progress={task_id:H.id,title:' 记录\t',body:'\r\n第一行\n  第二行\r\n',next_step:' \t\u3000',occurred_on:M.occurred_on};
 const enqueue=(n,op,record)=>remote(write,[anew.capability,site,rid(n),op,pc.rev,JSON.stringify(record)]);
 const status=n=>invoke('shiyi_task_status',{request_id:rid(n)});
 await assert.rejects(enqueue(50,'add_progress',{...progress,body:'\t\u3000\n'}));
 await assert.rejects(enqueue(51,'update_task',{task_id:H.id,goal:'\u0085\u001c'}));
 await assert.rejects(enqueue(52,'set_milestone',{task_id:H.id,entry_id:M.id,milestone_state:'done',evidence:'\u3000'}));
 await assert.rejects(enqueue(53,'create_task',{...create,milestones:[{...create.milestones[0],title:'\r\n'}]}));
 assert.equal((await native(A,pending)).operations.length,0);
 assert.equal((await invoke('shiyi_task_add_progress',{...progress,request_id:rid(54),expected_revision:pc.rev})).status,'queued');
 await enqueue(55,'create_task',{...create,title:'\u3000窑炉\n',goal:'\t试烧\u0085',target_on:'  ',
   milestones:[{title:' 计划 ',body:'首轮\n',milestone_state:'planned',due_on:'\t'}]});
 await enqueue(56,'update_task',{task_id:H.id,title:' 新标题 ',goal:'\u001c新目标\n',target_on:'\u00a0'});
 await enqueue(57,'set_milestone',{task_id:H.id,entry_id:M.id,milestone_state:'done',evidence:'\u3000完成。\r\n'});
 await enqueue(58,'add_progress',{...progress,next_step:'\u00a0下一次\n'});
 const commitWindows=async data=>{
   const result=execFileSync(process.env.PYTHON_EXE||'python',['-B','-X','utf8','-c',String.raw`
import json, sys, tempfile
from pathlib import Path
from personal_memory import task_cloud
from personal_memory.workspace import Library
with tempfile.TemporaryDirectory() as folder:
    lib=Library(Path(folder)/'fixture.db')
    for snapshot in json.load(sys.stdin):
        with lib.connection(write=True) as db:
            snapshot['stamp']=task_cloud.read(db)['stamp']
            if not task_cloud.commit(db,snapshot)['ok']:
                raise RuntimeError('commit rejected')
    with lib.connection() as db:
        print(json.dumps(task_cloud.read(db)))
`],{cwd:new URL('../',import.meta.url),input:JSON.stringify([pc,data]),encoding:'utf8'});
   Object.assign(pc,JSON.parse(result));
   assert.equal((await status(54)).status,'queued');
   return true;
 };
 await exchangeTaskInbox(session,pc,rpc,commitWindows,async()=>true);
 for(const n of [54,55,56,57,58])assert.equal((await status(n)).status,'applied');
 const byId=id=>pc.rows.find(r=>r.id===id);
 const first=byId(rid(54).replaceAll('-',''));
 assert.equal(first.title,'记录');assert.equal(first.body,'第一行\n  第二行');assert.equal(first.next_step,'');
 assert.equal(byId(rid(58).replaceAll('-','')).next_step,'下一次');
 assert.equal(byId(H.id).title,'新标题');assert.equal(byId(H.id).goal,'新目标');
 assert.equal(byId(M.id).body,'Practice\n\n完成或状态变更依据：完成。');
 assert(pc.rows.some(x=>x.title==='窑炉'&&x.goal==='试烧'&&x.target_on===''));
 assert(pc.rows.some(x=>x.title==='计划'&&x.body==='首轮'&&x.due_on===''));
 const readback=await remote(list,[anew.capability,site,H.id]);
 assert(!Object.hasOwn(readback.rows.find(x=>x.id===first.id),'next_step'));
 // Rebuild all hashes from actual SQLite rows, verifying both base and decrypted snapshot.
 const noWrite=async()=>assert.fail('unexpected second commit');
 assert.equal((await exchangeTaskInbox(session,pc,rpc,noWrite,async()=>true)).changed,false);
 assert.equal((await exchangeTasks(session,phone,rpc,async data=>{Object.assign(phone,data);return true})).rev,pc.rev);
 assert.equal(phone.rows.find(r=>r.id===first.id).body,first.body);
 assert.deepEqual(phone.base,pc.base);
 // Model an older pending response at the transport boundary. Exercise real
 // conflict settlement, not just the planner, alongside a current operation.
 await enqueue(59,'add_progress',{...progress,title:'Legacy'});
 await enqueue(60,'add_progress',{...progress,title:'Current'});
 const legacyRpc=async(name,args)=>{
   const result=await rpc(name,args);
   if(name==='shiyi_site_task_v1_pending'){
     const old=result.operations.find(x=>x.request_id===rid(59));
     old.record.next_step=' \t';
   }
   return result;
 };
 await exchangeTaskInbox(session,pc,legacyRpc,commitLocal,async()=>true);
 assert.equal((await status(59)).status,'conflict');
 assert.equal((await status(60)).status,'applied');
 assert.equal((await native(A,pending)).operations.length,0);
 assert.equal(byId(rid(59).replaceAll('-','')),undefined);
 assert.equal(byId(rid(60).replaceAll('-','')).title,'Current');
 console.log('PASS: SQL task whitespace, SQLite commit/readback, exact receipts and phone hashes');
 console.log('PASS: encrypted native and phone-style task exchange, exact receipt, failed local commit recovery');
}catch(e){console.error(e.code??'',e.message);process.exitCode=1}finally{await db.close()}
