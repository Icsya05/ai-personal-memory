// Actual shared owner account panel on isolated Edge; no hosted network or real memory.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const {resolve}=require('node:path')
const origin='https://capacity-fixture.invalid/', ref='a'.repeat(20),project=ref+':sb_publishable_'+'z'.repeat(25),backend='https://'+ref+'.supabase.co/'
const html='<meta charset="utf-8"><button id="cloudOpen">账号与同步</button><link rel="stylesheet" href="/cloud.css"><script src="/cloud.js"></script>'
const headers={'Access-Control-Allow-Origin':'*','Access-Control-Allow-Headers':'authorization,apikey,content-type'}
async function test(browser,mobile,large,sharedFull=false){
 const p=await browser.newPage({viewport:{width:mobile?390:1152,height:810}})
 p.setDefaultTimeout(6000);let session={},stamp=1,vault={rev:0},calls=[],errors=[],commits=0,full=sharedFull
 const row={id:'a'.repeat(32),topic:'fixture',kind:'experience',text:'synthetic record',occurred_on:'2026-01-01'}
 await p.exposeFunction('synthetic',(op,data)=>{
   if(op==='session'){if(!data)return session;if(data.previous!==session.generation)throw Error('generation');session=data;return {ok:true}}
   if(op==='retention')return {rows:[],inactive:[],stamp:stamp}
    if(op==='stamp')return {stamp}
   if(op==='read')return {stamp,records:[row]}
   if(op==='commit'){commits++;return {ok:true,stamp}}
   throw Error('unexpected bridge '+op)
 })
 await p.addInitScript(phone=>{if(phone){window.Handset={};window.run=(op,data)=>synthetic(op.slice(5).toLowerCase(),data)}else window.api=(path,verb,data)=>synthetic(path.split('/').pop(),data)},mobile)
 await p.route('**/*',async route=>{
   const req=route.request(),url=req.url(),send=json=>route.fulfill({headers,json})
   if(url===origin)return route.fulfill({contentType:'text/html',body:html})
   if(url===origin+'cloud.js'||url===origin+'cloud.css')return route.fulfill({path:resolve(__dirname,'../personal_memory/web',url.split('/').pop())})
   if(!url.startsWith(backend)){errors.push('destination');return route.abort()}
   if(req.method()==='OPTIONS')return route.fulfill({status:204,headers})
   const body=req.postDataJSON(),path=url.slice(backend.length)
   calls.push(path)
   if(path.startsWith('auth/v1/token?'))return send({user:{id:'a',email:'fixture@example.invalid'},access_token:'fake-a',refresh_token:'fake-r',expires_in:3600})
   if(path==='auth/v1/logout?scope=local')return send({})
   if(path==='rest/v1/rpc/shiyi_policy_read')return send({enabled:false,blocked:[],rev:0})
    if(path==='rest/v1/rpc/shiyi_read'){
     if(!large)return send(vault)
     return send({rev:vault.rev,max_payload_bytes:16777216,requires_capacity:vault.rev>0,payload:null})
   }
   if(path==='rest/v1/rpc/shiyi_read_capacity')return send({...vault,max_payload_bytes:16777216})
   if(path==='rest/v1/rpc/shiyi_put'||path==='rest/v1/rpc/shiyi_put_capacity'){
     assert.equal(path.endsWith('_capacity'),large)
     assert.equal(body.expected,vault.rev);assert.ok(body.payload&&!body.payload.includes(row.text))
     if(full)return route.fulfill({status:400,headers,json:{code:'P0001',message:'shiyi_shared_storage_budget'}})
     vault={rev:body.expected+1,payload:body.payload};return send({ok:true,rev:vault.rev})
   }
   errors.push('unexpected '+path);return route.abort()
 })
 p.on('pageerror',e=>errors.push(e.name))
 async function login(){
  await p.locator('#syncSignIn:enabled').waitFor()
  await p.locator('#syncProjectSettings summary').click({trial:true}).catch(()=>{})
  if(!await p.isVisible('#syncProject'))await p.locator('#syncProjectSettings summary').click()
  if(await p.locator('#syncProject').isEditable())await p.fill('#syncProject',project);else assert.equal(await p.inputValue('#syncProject'),project)
  await p.fill('#syncEmail','fixture@example.invalid');await p.fill('#syncPass','fixture-password');await p.fill('#syncSecret','only-local-secret')
  await p.check('#syncConsent');await p.click('#syncSignIn')
  await p.locator('#syncNow:enabled').waitFor({state:'visible'})
  if(!full)assert.match(await p.textContent('#syncCapacity'),new RegExp('/ '+(large?16:4)+' MiB'))
 }
 try{
  await p.goto(origin);await p.click('#cloudOpen');await login()
  if(sharedFull){
    assert.match(await p.textContent('#syncStatus'),/共享云空间暂已达到总容量上限/)
    assert.equal(vault.rev,0);assert.equal(commits,0)
    full=false;await p.click('#syncNow');await p.locator('#syncNow:enabled').waitFor()
    assert.equal(vault.rev,1);assert.ok(vault.payload&&!vault.payload.includes(row.text))
    assert.deepEqual(errors,[]);console.log('PASS shared budget refusal preserves local data, later sync retries successfully');return
  }
  if(large){
    await p.click('#syncExit');await p.locator('#syncSignIn:enabled').waitFor()
    await login();assert(calls.some(x=>x.endsWith('/shiyi_read_capacity')))
  }
  assert.deepEqual(errors,[])
  console.log('PASS',mobile?'Android layout':'Windows layout',large?'negotiated 16 MiB / v2 re-login':'legacy 4 MiB')
 }finally{await p.close()}
}
;(async()=>{const b=await chromium.launch({channel:'msedge',headless:true});try{await test(b,false,true);await test(b,true,true);await test(b,false,false);await test(b,false,true,true)}finally{await b.close()}})().catch(e=>{console.error(e);process.exitCode=1})
