const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs')
const src=fs.readFileSync('personal_memory/web/cloud.js','utf8')
const fn=src.slice(src.indexOf('async function prepareRetention(transition){'),src.indexOf('async function syncRetention('))
async function run(local,remote,records=[]){
 const context={verified:null,withheld:new Set(),temporary:new Set(),deferredRemote:new Set(),stagedRetention:new Set(),
   validatePolicy:p=>{if(!p.enabled)throw Error('policy')},active:{taskEnabled:false,binding:'test',key:'test'},
   bridge:async op=>op==='Read'?{records}:local,
   rpcFor:()=>null,readPolicyCached:async()=>remote,crypt:async()=>remote.rows||[],
   retentionMap:rows=>new Map(rows.map(r=>[r.id,r])),
   mergeRetention:(a,b)=>[...new Map([...a,...b].map(r=>[r.id,r])).values()],sameRetention:(a,b)=>JSON.stringify(a)===JSON.stringify(b)}
 vm.createContext(context)
 vm.runInContext('let policyMode=false,policyAvailable=false,needsRetention=false,retentionWithoutTasks=false,policyCache=null,projectedPolicyRev=0,pendingPolicyRev=0,retentionProjectionDirty=false;'+fn+';this.prepare=prepareRetention',context)
 await context.prepare();return {held:[...context.deferredRemote],withheld:[...context.withheld]}
}
;(async()=>{
 const id='a'.repeat(32),other='b'.repeat(32),task={id,retention:'task_only'},durable={id:other,retention:'durable'}
 assert.deepEqual(await run({rows:[]},{enabled:true,rev:0,blocked:[]}),{held:[],withheld:[]})
 assert.deepEqual(await run({rows:[task]},{enabled:true,rev:0,blocked:[]}),{held:[],withheld:[id]})
 assert.deepEqual(await run({rows:[]},{enabled:true,rev:2,blocked:[],rows:[task,durable]}),{held:[id],withheld:[]})
 assert.deepEqual(await run({rows:[]},{enabled:true,rev:2,blocked:[id],rows:[task]}),{held:[id],withheld:[]})
 await assert.rejects(()=>run({rows:[]},{enabled:true,rev:2,blocked:[],rows:[task]},[{id}]),/开启长任务同步/)
 await run({rows:[durable]},{enabled:true,rev:2,blocked:[],rows:[durable]})
 const context={withheld:new Set(),temporary:new Set(),deferredRemote:new Set(),stagedRetention:new Set(),
   active:{taskEnabled:true,binding:'test',key:'test',base:{[id]:'hash'}},
   bridge:async()=>({rows:[task]}),rpcFor:()=>null,
   readPolicyCached:async()=>({enabled:false,rev:0,blocked:[]}),validatePolicy:()=>{},
   retentionMap:rows=>new Map(rows.map(r=>[r.id,r]))}
 vm.createContext(context)
 vm.runInContext('let policyMode=false,policyAvailable=false,needsRetention=false,retentionWithoutTasks=false,policyCache=null,projectedPolicyRev=0,pendingPolicyRev=0,retentionProjectionDirty=false;'+fn+';this.prepare=prepareRetention',context)
 await context.prepare()
 assert.deepEqual([...context.stagedRetention],[id])
 console.log('PASS task-disabled policy isolation: 6 cases')
})().catch(e=>{console.error(e);process.exit(1)})
