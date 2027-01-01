const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const {resolve}=require('node:path')
const ref='a'.repeat(20),project=ref+':sb_publishable_'+'z'.repeat(25),backend='https://'+ref+'.supabase.co/'
const html='<meta charset="utf-8"><button id="cloudOpen">account</button><link rel="stylesheet" href="/cloud.css"><script src="/cloud.js"></script>'
const headers={'Access-Control-Allow-Origin':'*','Access-Control-Allow-Headers':'authorization,apikey,content-type'}
const fixture={id:'a'.repeat(32),topic:'fixture',kind:'experience',text:'synthetic recovery record',occurred_on:'2026-01-01'}
async function exercise(browser,mobile){
 let activateOnRead, cloud={rev:0},captured=[],issues=[],policy,protectedReads=0,staleOnWrite=false,checkedWrites=0
 async function open(records,host){
   const p=await browser.newPage({viewport:{width:mobile?390:1150,height:820}})
   const state={session:{},records:[...records],stamp:1}
   p.setDefaultTimeout(6000)
   const origin='https://'+host+'.invalid/'
   await p.exposeFunction('synthetic',(op,data)=>{
     if(op==='session'){if(!data)return state.session;if(data.previous!==state.session.generation)throw Error('generation');state.session=data;return {ok:true}}
     if(state.staged&&['tasks','tasklinks'].includes(op))return {rows:[],stamp:state.stamp,rev:1,base:{}}
     if(state.staged&&op==='taskstamp')return {stamp:state.stamp}
     if(op==='retentioncommit'){
       assert.equal(data.generation,state.session.generation);assert.equal(data.stamp,state.stamp)
       state.policy=data.rows;state.stamp++;return {ok:true}
     }
     if(op==='retention')return {rows:state.policy||[],inactive:[],stamp:state.stamp}
    if(op==='stamp')return {stamp:state.stamp}
     if(op==='read')return {stamp:state.stamp,records:state.records}
     if(op==='commit'){
       if(policy&&data.changes.length&&!state.policy)state.unguarded=true
       else if(policy&&data.changes.length)assert.equal(state.policy[0].id,data.changes[0].id)
       for(const row of data.changes){state.records=state.records.filter(r=>r.id!==row.id);if(!row.deleted)state.records.push(row)}state.stamp++;return {ok:true}}
     throw Error('unknown bridge '+op)
   })
   await p.addInitScript(phone=>{window.refresh=window.reloadRows=window.refreshTasks=async()=>{};if(phone){window.Handset={};window.run=(op,data)=>synthetic(op.slice(5).toLowerCase(),data)}else window.api=(path,verb,data)=>synthetic(path.split('/').pop(),data)},mobile)
   await p.route('**/*',async route=>{
     const req=route.request(),url=req.url(),send=json=>route.fulfill({headers,json})
     if(url===origin)return route.fulfill({contentType:'text/html',body:html})
     if(url===origin+'cloud.js'||url===origin+'cloud.css')return route.fulfill({path:resolve(__dirname,'../personal_memory/web',url.split('/').pop())})
     if(!url.startsWith(backend)){issues.push('wrong destination');return route.abort()}
     if(req.method()==='OPTIONS')return route.fulfill({status:204,headers})
     const body=req.postDataJSON(),path=url.slice(backend.length);captured.push(body)
     if(path.startsWith('auth/v1/token?')){
       if(body.password&&body.password!=='fixture-password')return route.fulfill({headers,status:400,json:{error:'Invalid password'}})
       const id=body.email==='other@example.invalid'?'other':'owner'
       return send({user:{id,email:id+'@example.invalid'},access_token:'fake-'+id,refresh_token:'refresh-'+id,expires_in:3600})
     }
     if(path==='auth/v1/logout?scope=local')return send({})
     if(state.staged){
       const rpc=path.split('/').pop()
       if(['shiyi_task_read','shiyi_association_read'].includes(rpc)){
         state.calls.push(rpc);assert.equal(body.known,1);return send({rev:1,payload:null})
       }
       if(rpc==='shiyi_policy_put'){
         state.calls.push(rpc)
         assert.equal(body.expected,0);assert.equal(body.vault_rev,cloud.rev)
         assert.equal(body.association_rev,1);assert.equal(body.task_revision,1)
         // The other device promoted the record after this transaction committed.
         policy=state.staged
         return send({ok:true,rev:1})
       }
     }
     if(path==='rest/v1/rpc/shiyi_policy_read')return send(policy||{enabled:false,blocked:[],rev:0})
     if(path==='rest/v1/rpc/shiyi_retention_read'){
       protectedReads++
       return send(body.known===cloud.rev?{rev:cloud.rev,payload:null}:cloud)
     }
     if(policy&&path==='rest/v1/rpc/shiyi_retention_put_checked'){
       checkedWrites++
       if(staleOnWrite){staleOnWrite=false;policy={...policy,rev:policy.rev+1}}
       if(body.policy_revision!==policy.rev||body.expected!==cloud.rev)return send({ok:false,rev:null})
       cloud={rev:cloud.rev+1,payload:body.payload};return send({ok:true,rev:cloud.rev})
     }
     if(policy&&path==='rest/v1/rpc/shiyi_task_read')return route.fulfill({status:503,headers,json:{}})
     if(policy){issues.push('legacy fallback or unexpected write');return route.abort()}
    if(path==='rest/v1/rpc/shiyi_read'){
       // Simulate the first policy being enabled after the legacy read took
       // its snapshot but before the native transaction receives the rows.
       if(activateOnRead&&state.session.key){policy=activateOnRead;activateOnRead=null}
       return send(cloud)
     }
     if(path==='rest/v1/rpc/shiyi_put'){assert.equal(body.expected,cloud.rev);cloud={rev:body.expected+1,payload:body.payload};return send({ok:true,rev:cloud.rev})}
     issues.push(path);return route.abort()
   })
   p.on('pageerror',e=>issues.push(e.name))
   await p.goto(origin);await p.click('#cloudOpen');await p.locator('#syncSignIn:enabled').waitFor()
   return {p,state}
 }
 async function login(p,secret,email='owner@example.invalid',recovery=false){
   if(await p.locator('#syncProject').isEditable())await p.fill('#syncProject',project)
   await p.fill('#syncEmail',email);await p.fill('#syncPass','fixture-password');await p.fill('#syncSecret',secret);if(recovery)await p.check('#syncRecoveryMode');await p.check('#syncConsent');await p.click('#syncSignIn')
   await p.locator('#syncSignIn:enabled').waitFor({state:'attached'})
 }
 const local={...fixture,id:'b'.repeat(32),text:'task-only fixture'}
 const a=await open([fixture,local],'recover-a')
 a.state.policy=[{id:local.id,retention:'task_only',change_id:'c'.repeat(32)}]
 let b,other
 try{
   await login(a.p,'SYR1-ordinary-existing-phrase')
   await a.p.locator('#syncNow:enabled').waitFor()
   await a.p.click('#syncRecovery summary')
   await a.p.fill('#syncRecoveryPass','wrong-password');await a.p.click('#syncMakeRecovery')
   await a.p.locator('#syncMakeRecovery:enabled').waitFor()
   assert(await a.p.locator('#syncRecoveryResult').isHidden())
   await a.p.fill('#syncRecoveryPass','fixture-password');await a.p.click('#syncMakeRecovery')
   await a.p.locator('#syncRecoveryResult').waitFor()
   const code=await a.p.inputValue('#syncRecoveryCode')
   assert.match(code,/^SYR1-/);assert.equal(await a.p.inputValue('#syncRecoveryPass'),'')
   const key=a.state.session.key
   await a.p.click('#syncHideRecovery');assert.equal(await a.p.inputValue('#syncRecoveryCode'),'')
   b=await open([],'recover-b');await login(b.p,code,'owner@example.invalid',true);await b.p.locator('#syncNow:enabled').waitFor()
   assert.equal(b.state.session.key,key);assert.equal(b.state.records[0].text,fixture.text)
   assert.equal(b.state.records.length,1);assert.equal(a.state.records.length,2)
   assert(!a.state.session.taskEnabled);assert(!JSON.stringify(captured).includes(local.id))
   const prior=cloud.rev
   a.state.policy.push({id:fixture.id,retention:'task_only',change_id:'d'.repeat(32)})
   a.state.stamp++
   await a.p.click('#syncNow');await a.p.locator('#syncNow:enabled').waitFor()
   assert.match(await a.p.textContent('#syncStatus'),/已有云端副本/)
   assert.equal(cloud.rev,prior);assert.equal(a.state.records.length,2)
   other=await open([],'recover-other');await login(other.p,code,'other@example.invalid',true)
   assert(!other.state.session.key)
   assert(!JSON.stringify(captured).includes(code))
   assert(!JSON.stringify(captured).includes(key))
   assert(!JSON.stringify(captured).includes('SYR1-ordinary-existing-phrase'))
   // A new device can sync ordinary rows without installing task-only rows locally.
   // Enabling task sync installs the policy before the matching body.
   const {crypt}=require('../personal_memory/web/cloud.js')
   const row={id:fixture.id,retention:'task_only',change_id:'e'.repeat(32)}
   const payload=await crypt({binding:a.state.session.binding+'/retention-v1',key,associations:true,allowCompression:true},1,[row],true)
   // B changes an already-synced record to task-only. Device A then makes
   // the previous cloud text durable before B has sent the private edit.
   const promoted={...row,retention:'durable',change_id:'9'.repeat(32)}
   const promotedPayload=await crypt({binding:b.state.session.binding+'/retention-v1',key,associations:true,allowCompression:true},2,[promoted],true)
   b.state.staged={enabled:true,rev:2,blocked:[],payload:promotedPayload}
   b.state.calls=[];b.state.policy=[row];b.state.stamp++
   b.state.records[0].text='only for the task'
   const oldPayload=cloud.payload
   await b.p.check('#syncTasks');await b.p.locator('#syncNow:enabled').waitFor()
   assert.deepEqual(b.state.calls,['shiyi_task_read','shiyi_association_read','shiyi_policy_put'])
   assert.match(await b.p.textContent('#syncStatus'),/保留策略已变化/)
   assert.equal(b.state.session.policyRev,1)
   assert.deepEqual(b.state.policy,[row]);assert.equal(cloud.payload,oldPayload)
   await b.p.click('#syncNow');await b.p.locator('#syncNow:enabled').waitFor()
   assert.equal(checkedWrites,0);assert.equal(cloud.payload,oldPayload)
   assert.deepEqual(b.state.policy,[row]);assert.equal(b.state.records[0].text,'only for the task')
   assert.match(await b.p.textContent('#syncStatus'),/本机临时记忆/)
   // An explicit local durable choice resolves the conflict. The ordinary
   // write must still pin the cloud policy revision.
   b.state.policy=[{...promoted,change_id:'8'.repeat(32)}];b.state.stamp++
   await b.p.click('#syncNow');await b.p.locator('#syncNow:enabled').waitFor()
   assert.equal(checkedWrites,1);assert.equal(cloud.rev,prior+1)
   assert.deepEqual(b.state.policy,[promoted])
   const published=await crypt({binding:b.state.session.binding,key},cloud.rev,cloud.payload,false)
   assert.equal(published.find(r=>r.id===fixture.id).text,'only for the task')
   await b.p.close();b=null
   cloud={rev:prior,payload:oldPayload};checkedWrites=0
   policy=undefined
   activateOnRead={enabled:true,rev:1,blocked:[fixture.id],payload}
   const race=await open([],'first-activation')
   try{
     await login(race.p,code,'owner@example.invalid',true)
     await race.p.locator('#syncNow:enabled').waitFor()
     assert.equal(activateOnRead,null)
     assert.equal(race.state.records.length,0)
     assert.equal(race.state.unguarded,undefined)
     assert.match(await race.p.textContent('#syncStatus'),/保留策略已变化/)
     assert.equal(race.state.session.rev,0)
   }finally{await race.p.close()}
   const c=await open([],'recover-policy')
   try{
     await login(c.p,code,'owner@example.invalid',true)
     await c.p.locator('#syncNow:enabled').waitFor()
     assert.ok(protectedReads>=2);assert.equal(c.state.records.length,0)
     assert.match(await c.p.textContent('#syncStatus'),/云端任务记录/)
     assert.equal(c.state.session.policyRev,1)
     assert.equal(c.state.session.partialVault,true)
     assert.equal(c.state.session.base[fixture.id],undefined)
     // A policy change between client preflight and SQL write cancels
     // the vault write. Neither the deferred body nor the new record is lost.
     const extra={...fixture,id:'f'.repeat(32),text:'ordinary after opt-out'}
     c.state.records.push(extra);c.state.stamp++
     staleOnWrite=true
     const before=cloud.payload
     await c.p.click('#syncNow');await c.p.locator('#syncNow:enabled').waitFor()
     assert.equal(checkedWrites,1);assert.equal(cloud.payload,before)
     assert.deepEqual(c.state.records,[extra])
     assert.match(await c.p.textContent('#syncStatus'),/保留策略已变化/)
     policy.payload=await crypt({binding:a.state.session.binding+'/retention-v1',key,associations:true,allowCompression:true},policy.rev,[row],true)
     await c.p.click('#syncNow');await c.p.locator('#syncNow:enabled').waitFor()
     assert.equal(checkedWrites,2);assert.equal(cloud.rev,prior+1)
     const complete=await crypt({binding:a.state.session.binding,key},cloud.rev,cloud.payload,false)
     assert.deepEqual(new Set(complete.map(r=>r.text)),new Set([extra.text,fixture.text]))
     assert.deepEqual(c.state.records,[extra])
     assert.equal(c.state.session.partialVault,true)
     assert.equal(c.state.session.policyRev,2)
     // Logout must keep the incomplete-vault marker and reject an older policy
     // even when no in-memory policy cache survives.
     await c.p.click('#syncExit');await c.p.locator('#syncSignIn:enabled').waitFor()
     assert.equal(c.state.session.partialVault,true)
     const latest=policy
     policy={...policy,rev:1,payload}
     await login(c.p,code,'owner@example.invalid',true)
     assert.match(await c.p.textContent('#syncStatus'),/版本回退/)
     assert(!c.state.session.key);assert.equal(c.state.records.length,1)
     policy=latest
     await login(c.p,code,'owner@example.invalid',true);await c.p.locator('#syncNow:enabled').waitFor()
     assert.equal(c.state.records.length,1)
     await c.p.check('#syncTasks');await c.p.locator('#syncNow:enabled').waitFor()
     assert.deepEqual(c.state.policy,[row]);assert.ok(c.state.records.some(r=>r.id===fixture.id))
     assert.equal(c.state.session.partialVault,false)
     assert.match(await c.p.textContent('#syncStatus'),/暂停云端更新/)
     assert.equal(cloud.rev,prior+1)
   }finally{await c.p.close()}
   assert.deepEqual(issues,[])
   console.log('PASS',mobile?'Android layout':'Windows layout','re-auth, hidden code, fresh-device decryption, wrong owner, protected CAS rejection + retry, same-revision rejoin')
 }finally{await a.p.close();if(b)await b.p.close();if(other)await other.p.close()}
}
;(async()=>{const b=await chromium.launch(process.env.SHIYI_EDGE?{executablePath:process.env.SHIYI_EDGE,headless:true,args:['--no-sandbox']}:{channel:'msedge',headless:true});try{await exercise(b,false);await exercise(b,true)}finally{await b.close()}})().catch(e=>{console.error(e);process.exitCode=1})
