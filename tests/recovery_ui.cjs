const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const {resolve}=require('node:path')
const ref='a'.repeat(20),project=ref+':sb_publishable_'+'z'.repeat(25),backend='https://'+ref+'.supabase.co/'
const html='<meta charset="utf-8"><button id="cloudOpen">account</button><link rel="stylesheet" href="/cloud.css"><script src="/cloud.js"></script>'
const headers={'Access-Control-Allow-Origin':'*','Access-Control-Allow-Headers':'authorization,apikey,content-type'}
const fixture={id:'a'.repeat(32),topic:'fixture',kind:'experience',text:'synthetic recovery record',occurred_on:'2026-01-01'}
async function exercise(browser,mobile){
 let cloud={rev:0},captured=[],issues=[]
 async function open(records,host){
   const p=await browser.newPage({viewport:{width:mobile?390:1150,height:820}})
   const state={session:{},records:[...records],stamp:1}
   p.setDefaultTimeout(6000)
   const origin='https://'+host+'.invalid/'
   await p.exposeFunction('synthetic',(op,data)=>{
     if(op==='session'){if(!data)return state.session;if(data.previous!==state.session.generation)throw Error('generation');state.session=data;return {ok:true}}
     if(op==='stamp')return {stamp:state.stamp}
     if(op==='read')return {stamp:state.stamp,records:state.records}
     if(op==='commit'){for(const row of data.changes){state.records=state.records.filter(r=>r.id!==row.id);if(!row.deleted)state.records.push(row)}state.stamp++;return {ok:true}}
     throw Error('unknown bridge '+op)
   })
   await p.addInitScript(phone=>{window.refresh=window.reloadRows=async()=>{};if(phone){window.Handset={};window.run=(op,data)=>synthetic(op.slice(5).toLowerCase(),data)}else window.api=(path,verb,data)=>synthetic(path.split('/').pop(),data)},mobile)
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
     if(path==='rest/v1/rpc/shiyi_read')return send(cloud)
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
 const a=await open([fixture],'recover-a')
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
   other=await open([],'recover-other');await login(other.p,code,'other@example.invalid',true)
   assert(!other.state.session.key)
   assert(!JSON.stringify(captured).includes(code))
   assert(!JSON.stringify(captured).includes(key))
   assert(!JSON.stringify(captured).includes('SYR1-ordinary-existing-phrase'))
   assert.deepEqual(issues,[])
   console.log('PASS',mobile?'Android layout':'Windows layout','re-auth, hidden code, fresh-device decryption, wrong owner, no recovery key in requests')
 }finally{await a.p.close();if(b)await b.p.close();if(other)await other.p.close()}
}
;(async()=>{const b=await chromium.launch({channel:'msedge',headless:true});try{await exercise(b,false);await exercise(b,true)}finally{await b.close()}})().catch(e=>{console.error(e);process.exitCode=1})
