import {spawn,execFileSync} from 'node:child_process';
import {mkdtemp,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createInterface} from 'node:readline';
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';
const {exchange,exchangeTasks,exchangeAssociations,exchangeRetention,derive}=createRequire(import.meta.url)('../personal_memory/web/cloud.js');
const cp=process.env.SHIYI_ANDROID_CP;
assert.ok(cp,'Set SHIYI_ANDROID_CP to compiled SyncProbe + org.json');
const dir=await mkdtemp(join(tmpdir(),'shiyi-links-'));
const desktop=(op,args={})=>JSON.parse(execFileSync('python',['-c',String.raw`
from personal_memory.workspace import Library
from personal_memory import cloud,projects
import sys,json
from pathlib import Path
lib=Library(Path(sys.argv[1])/'pc.db')
cloud.session=lambda lib:dict(key='fixture',generation='test',taskEnabled=True)
op=sys.argv[2]
data=json.load(sys.stdin)
def post(path,**kw):return lib.dispatch('POST',path,kw)
if op=='seed':
    row=post('/memories',kind='experience',text='Synthetic workshop',topic='Ceramics',subject='self',occurred_on='2025-01-01',readers=[])
    for title in ('Exhibition','Practice'):
        task=post('/projects',title=title,goal='Clay')
        post('/projects/entry',task_id=task['id'],kind='link',ref_id=row['id'],occurred_on='2025-01-01')
    result=row['id']
elif op=='policy':
    result=post('/projects/memory-retention',**data)
elif op=='back':
    result=lib.dispatch('GET','/state',{})['task_links']
elif op=='recall':
    result=projects.inspect_task(lib,data['task_id'],'workshop')['linked']
elif data:
    result=post('/cloud/'+op,generation='test',**data)
else:
    result=lib.dispatch('GET','/cloud/'+op,{})
print(json.dumps(result))
`,dir,op],{input:JSON.stringify(args)}));
const start=()=>{
 const proc=spawn('java',['-cp',cp,'app.shiyi.memory.SyncProbe',join(dir,'m.json'),join(dir,'t.json')],{stdio:['pipe','pipe','inherit']});
 const lines=createInterface({input:proc.stdout})[Symbol.asyncIterator]();
 const run=async(op,args={})=>{
   proc.stdin.write(JSON.stringify({op,args})+'\n');
   const r=JSON.parse((await lines.next()).value);
   assert.ok(!r.error,op+' '+r.error);
   return r;
 };
 return {run,stop:()=>new Promise(resolve=>{proc.once('exit',resolve);proc.stdin.end()})};
};
let phone=start();
try{
 const m=desktop('seed');
 const s={key:await derive('synthetic-only','fixture'),binding:'fixture',base:{},rev:0};
 const vaults={};
 const rpc=async(name,args)=>{
    const k=name.replace(/_(read|put)$/,'');
    const old=vaults[k]||{rev:0};
    if(name.endsWith('_read'))return name==='shiyi_policy_read'?
      {enabled:old.rev>0,blocked:[],...old}:old;
    assert.equal(args.expected,old.rev);
    vaults[k]={rev:old.rev+1,payload:args.payload,...(name==='shiyi_policy_put'?{blocked:args.blocked,enabled:true}:{})};
    return {ok:true,rev:old.rev+1};
 };
 const task=desktop('tasks');
 assert.ok(!JSON.stringify(task).includes(m));
 await exchangeTasks(s,task,rpc,async data=>desktop('taskcommit',{...data,stamp:task.stamp}).ok);
 const syncPC=async()=>{
    const state=desktop('tasklinks');
    await exchangeAssociations(s,state,rpc,async data=>desktop('tasklinkcommit',{...data,stamp:state.stamp}).ok);
 };
 await syncPC();
 const fromPC=desktop('read');
 Object.assign(s,await exchange(s,fromPC.records,rpc,async changes=>changes.length===0));
 const syncPhone=async()=>{
    const state=await phone.run('cloudTasklinks');
    const ordinaryStamp=(await phone.run('cloudStamp')).stamp;
    await exchangeAssociations(s,state,rpc,async data=>(await phone.run('cloudTasklinkcommit',{...data,stamp:state.stamp,ordinaryStamp})).ok);
 };
 await syncPhone();
 assert.equal((await phone.run('cloudTasks')).links.length,0);
 assert.equal((await phone.run('cloudTasklinks')).rows.length,2);
 assert.equal(await phone.stop(),0);phone=start();
 const empty=await phone.run('cloudTasks');
 await exchangeTasks(s,empty,rpc,async data=>(await phone.run('cloudTaskcommit',{...data,stamp:empty.stamp})).ok);
 const loaded=await phone.run('cloudTasks');
 assert.equal(loaded.links.length,2);assert.equal(loaded.rows.length,2);
 assert.equal((await phone.run('list')).memories.length,0);
 const mem=await phone.run('cloudRead');
 await exchange(s,mem.records,rpc,async changes=>(await phone.run('cloudCommit',{changes,stamp:mem.stamp})).ok);
 assert.equal((await phone.run('list')).memories[0].id,m);
 // Real SQLite -> encrypted retention -> Android JVM, including a pending
 // policy arriving before the corresponding memory on a fresh device.
 desktop('policy',{memory_id:m,memory_version:1,retention:'task_only'});
 const pcPolicy=()=>Promise.resolve(desktop('retention'));
 const pcCommit=async data=>desktop('retentioncommit',data).ok;
 const phonePolicy=()=>phone.run('cloudRetention');
 const phoneCommit=async data=>(await phone.run('cloudRetentionCommit',data)).ok;
 const pcState=await pcPolicy();
 const policy=await exchangeRetention(s,[],pcPolicy,pcCommit,rpc,
   async stamp=>desktop('retention').stamp===stamp,1,1);
 assert.equal(policy.rev,1);
 await exchangeRetention(s,[],phonePolicy,phoneCommit,rpc,
   async stamp=>(await phonePolicy()).stamp===stamp,1,1);
 assert.equal((await phonePolicy()).rows[0].retention,'task_only');
 assert.equal((await phonePolicy()).inactive.length,0);
 const [first,other]=loaded.links;
 assert.equal((await phone.run('taskAttach',{expected_stamp:loaded.stamp,ref_id:m,ref_version:1,task_id:first.task_id})).created,false);
 assert.ok((await phone.run('taskRemove',{stamp:loaded.stamp,id:first.id})).ok);
 await syncPhone();await syncPC();
 assert.deepEqual(desktop('back')[m],[other.task_id]);
 assert.deepEqual(desktop('recall',first),[]);
 assert.equal(desktop('recall',other)[0].text,'Synthetic workshop');
 await phone.run('backupTasks');await phone.run('restoreTasks');
 const copied=await phone.run('cloudTasks');
 assert.equal(copied.links.length,1);
 assert.equal(copied.rows.length,4);
 assert.equal((await phone.run('cloudTasklinkcommit',{stamp:loaded.stamp,ordinaryStamp:(await phone.run('cloudStamp')).stamp})).ok,false);
 assert.equal((await phone.run('cloudTasklinkcommit',{stamp:copied.stamp,ordinaryStamp:'obsolete'})).ok,false);
 assert.ok((await phone.run('taskRemove',{id:other.task_id,stamp:copied.stamp})).ok);
 await syncPhone();await syncPC();
 assert.deepEqual(desktop('back'),{});
 assert.ok(desktop('tasklinks').rows.every(r=>r.deleted));
 const ended=await phonePolicy();
 assert.deepEqual(ended.inactive,[m]);
 const updated=await exchangeRetention(s,policy.rows,phonePolicy,phoneCommit,rpc,
   async stamp=>(await phonePolicy()).stamp===stamp,1,1);
 assert.equal(updated.rev,2);assert.deepEqual(vaults.shiyi_policy.blocked,[m]);
 await exchangeRetention(s,policy.rows,pcPolicy,pcCommit,rpc,
   async stamp=>desktop('retention').stamp===stamp,1,1);
 assert.deepEqual(desktop('retention').inactive,[m]);
 console.log('SQLite -> encrypted JS -> restarted Android JVM -> unlink -> SQLite and backup-copy isolation OK');
}finally{await phone.stop();await rm(dir,{recursive:true,force:true})}
