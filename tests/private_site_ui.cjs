// Isolated browser exercise of the owner-only private Site sharing UI.
// All origins, tokens, projected records, and RPC responses are fixtures.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const {resolve}=require('node:path')
const ref='a'.repeat(20), project=ref+':sb_publishable_'+'z'.repeat(25)
const origin='https://native-fixture.invalid/',backend='https://'+ref+'.supabase.co/'
const html='<meta charset="utf-8"><button id="cloudOpen">账号与同步</button><link rel="stylesheet" href="/cloud.css"><script src="/cloud.js"></script>'
const headers={'Access-Control-Allow-Origin':'*','Access-Control-Allow-Headers':'authorization,apikey,content-type'}
const id='a'.repeat(32), other='b'.repeat(32), instance='c'.repeat(32), code='d'.repeat(64)
const grantId='f47ac10b-58cc-4372-a567-0e02b2c3d479'
async function run(browser,mobile){
 const ctx=await browser.newContext({serviceWorkers:'block',viewport:{width:mobile?390:1152,height:810}})
 const p=await ctx.newPage();p.setDefaultTimeout(6000)
 let session={},stamp=1,vault={rev:0},grants=[],selectedText='APPROVED-FIXTURE',calls=[],errors=[]
 const bridge=(op,data)=>{
  if(op==='session'){if(!data)return session;if(session.generation!==data.previous)throw Error('generation');session=data;return {ok:true}}
  if(op==='retention')return {rows:[],inactive:[],stamp:stamp}
    if(op==='stamp')return {stamp}
  if(op==='read')return {stamp,records:[
    {id,topic:'APPROVED-TOPIC',kind:'experience',text:selectedText,occurred_on:'2026-01-01'},
    {id:other,topic:'PRIVATE-TOPIC',kind:'experience',text:'PRIVATE-FIXTURE',occurred_on:'2026-01-01'}]}
  if(op==='commit')return {ok:true,stamp}
  throw Error('unexpected op '+op)
 }
 await p.exposeFunction('synthetic',bridge)
 await p.addInitScript(phone=>{if(phone){window.Handset={};window.run=(op,data)=>synthetic(op.slice(5).toLowerCase(),data)}else window.api=(path,verb,data)=>synthetic(path.split('/').pop(),data)},mobile)
 await p.route('**/*',async route=>{
  const req=route.request(),url=req.url(),send=json=>route.fulfill({headers,json})
  if(url===origin)return route.fulfill({contentType:'text/html',body:html})
  if(url===origin+'cloud.js'||url===origin+'cloud.css')return route.fulfill({path:resolve(__dirname,'../personal_memory/web',url.split('/').pop())})
  if(!url.startsWith(backend)){errors.push('unexpected destination');return route.abort()}
  if(req.method()==='OPTIONS')return route.fulfill({status:204,headers})
  const body=req.postDataJSON(),path=url.slice(backend.length)
  if(path.startsWith('auth/v1/token?'))return send({user:{id:'a',email:'fixture@example.invalid'},access_token:'fake-a',refresh_token:'fake-r',expires_in:3600})
  if(path==='rest/v1/rpc/shiyi_policy_read')return send({enabled:false,blocked:[],rev:0})
    if(path==='rest/v1/rpc/shiyi_read')return send({...vault,site_projection_ready:true})
  if(path==='rest/v1/rpc/shiyi_put'){vault={rev:body.expected+1,payload:body.payload};return send({ok:true,rev:vault.rev})}
  if(path==='rest/v1/rpc/shiyi_site_grants')return send({grants})
  if(path==='rest/v1/rpc/shiyi_site_pair_create'){
    calls.push(['create',body]);grants=[{instance,grant_id:grantId,ids:[id],projection_revision:1,vault_revision:body.known,linked:false}];return send({code,expires_in:600})
  }
  if(path==='rest/v1/rpc/shiyi_site_projection_update'){
    calls.push(['update',body]);grants[0]={...grants[0],projection_revision:body.expected_version+1,vault_revision:body.known};return send({ok:true})
  }
  if(path==='rest/v1/rpc/shiyi_site_pair_revoke'){calls.push(['revoke',body]);grants=[];return send({ok:true})}
  errors.push('unexpected path '+path);return route.abort()
 })
 p.on('pageerror',e=>errors.push(e.name))
 try{
  await p.goto(origin);await p.click('#cloudOpen')
  await p.locator('#syncSignIn:enabled').waitFor({state:'attached'})
  await p.fill('#syncProject',project);await p.fill('#syncEmail','fixture@example.invalid')
  await p.fill('#syncPass','fixture-password');await p.fill('#syncSecret','fixture-sync-secret')
  await p.check('#syncConsent');await p.click('#syncSignIn')
  await p.locator('#syncNow:enabled').waitFor({state:'visible'})
  await p.click('#shiyiPrivateSite summary');await p.click('#siteLoad')
  await p.locator('#siteChoices .siteChoice').first().waitFor()
  await p.fill('#siteInstance',instance)
  await p.locator('#siteChoices .siteChoice').filter({hasText:'APPROVED-TOPIC'}).locator('input').check()
  await p.click('#sitePreview');await p.locator('#sitePreviewRows p').waitFor()
  assert.match(await p.locator('#sitePreviewRows').innerText(),/APPROVED-FIXTURE/)
  assert.doesNotMatch(await p.locator('#sitePreviewRows').innerText(),/PRIVATE-FIXTURE/)
  assert(await p.locator('#siteCreate').isDisabled());assert.equal(calls.length,0)
  await p.check('#siteConsent');await p.click('#siteCreate')
  for(let n=0;n<40&&(await p.inputValue('#siteCode'))!==code;n++)await p.waitForTimeout(50)
  assert.equal(await p.inputValue('#siteCode'),code)
  assert.equal(calls[0][0],'create');assert.deepEqual(calls[0][1].records.map(r=>r.id),[id])
  assert.doesNotMatch(JSON.stringify(calls[0][1]),/PRIVATE-FIXTURE|fixture-sync-secret/)
  // Real shared UI's post-sync hook refreshes the explicitly approved projection.
  selectedText='APPROVED-UPDATED';stamp++
  await p.click('#syncNow');await p.locator('#syncNow:enabled').waitFor({state:'visible'})
  for(let n=0;n<40&&!calls.some(c=>c[0]==='update');n++)await p.waitForTimeout(50)
  const update=calls.find(c=>c[0]==='update')
  assert(update,'expected automatic projection refresh');assert.equal(update[1].records[0].text,'APPROVED-UPDATED')
  assert.equal(update[1].records.length,1);assert.equal(update[1].known,2)
  await p.locator('#siteGrants button').first().click()
  for(let n=0;n<40&&!calls.some(c=>c[0]==='revoke');n++)await p.waitForTimeout(50)
  assert(calls.some(c=>c[0]==='revoke'));assert.deepEqual(errors,[])
  console.log('PASS',mobile?'Android-layout private Site UI':'Windows-layout private Site UI','explicit preview, consent, pair, auto-update, revoke')
 }finally{await ctx.close()}
}
;(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});try{await run(browser,false);await run(browser,true)}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1})
