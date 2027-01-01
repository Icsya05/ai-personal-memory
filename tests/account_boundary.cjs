// Isolated Edge exercise of the actual shared account panel. No live endpoints.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const {resolve}=require('node:path')
const ref='a'.repeat(20), project=ref+':sb_publishable_'+'z'.repeat(25)
const backend='https://'+ref+'.supabase.co/'
const origins=['https://window-a.invalid/','https://window-b.invalid/']
const html='<meta charset="utf-8"><button id="cloudOpen">账号与同步</button><link rel="stylesheet" href="/cloud.css"><script src="/cloud.js"></script>'
const headers={'Access-Control-Allow-Origin':'*','Access-Control-Allow-Headers':'authorization,apikey,content-type'}
const task={id:'T123456789ABC',title:'合成任务',goal:'仅测试',status:'active',updated_at:'2026-01-01T00:00:00Z'}
const record={id:'a'.repeat(32),topic:'合成',kind:'experience',text:'仅测试',occurred_on:'2026-01-01'}
async function exercise(browser,mobile,channel,disable=false){
  const ctx=await browser.newContext({serviceWorkers:'block',viewport:{width:mobile?360:1152,height:810}})
  ctx.setDefaultTimeout(4200)
  let session={}, stamp=0, gate, resume, wrongRefresh=false
  const writes=[],rpc=[],errors=[],vault={}
  const bridge=(op,data)=>{
    if(op==='session'){
      if(!data)return session
      if(session.generation!==data.previous||session.binding&&session.binding!==data.binding)
        throw Error('账号状态已变更')
      session=data
      return {ok:true}
    }
    if(op==='retention')return {rows:[],inactive:[],stamp:stamp}
    if(op==='stamp'||op==='taskstamp')return {stamp}
    if(op==='read')return {stamp,records:[{...record,text:record.text+stamp}]}
    if(op==='tasks')return {stamp,rows:disable&&!stamp?[]:[task],rev:0,base:null}
    if(op==='commit'||op==='taskcommit'){
      if(!session.key||session.generation!==data.generation)throw Error('账号状态已变更')
      return {ok:true,stamp}
    }
    throw Error('unexpected bridge op: '+op)
  }
  await ctx.exposeFunction('synthetic',bridge)
  await ctx.addInitScript(phone=>{
    if(phone){
      window.Handset={}
      window.run=(op,data)=>synthetic(op.slice(5).toLowerCase(),data)
    }else window.api=(path,verb,data)=>synthetic(path.split('/').pop(),data)
  },mobile)
  await ctx.route('**/*',async route=>{
    const req=route.request(),url=req.url()
    if(origins.includes(url))return route.fulfill({contentType:'text/html',body:html})
    if(origins.some(o=>url===o+'cloud.js'||url===o+'cloud.css'))
      return route.fulfill({path:resolve(__dirname,'../personal_memory/web',url.split('/').pop())})
    if(!url.startsWith(backend)){errors.push('destination');return route.abort()}
    if(req.method()==='OPTIONS')return route.fulfill({status:204,headers})
    const body=req.postDataJSON(),path=url.slice(backend.length)
    const send=json=>route.fulfill({headers,json})
    if(JSON.stringify(body).includes('only-local-secret'))errors.push('secret')
    if(path.startsWith('auth/v1/token?')){
      const id=wrongRefresh||body.email==='b@example.invalid'?'b':'a'
      return send({user:{id,email:id+'@example.invalid'},access_token:'fake-'+id,refresh_token:'test-'+id,expires_in:3600})
    }
    if(path==='auth/v1/logout?scope=local')return send({})
    if(!path.startsWith('rest/v1/rpc/')||req.headers().authorization!=='Bearer fake-a'){
      errors.push('unexpected RPC');return route.abort()
    }
    if(path==='rest/v1/rpc/shiyi_policy_read')return send({enabled:false,blocked:[],rev:0})
    const [name,action]=path.split('/').pop().split(/_(?=put$|read$)/)
    rpc.push(name)
    if(action==='read'){
      if(gate===name){gate=null;await new Promise(done=>{resume=done})}
      return send(vault[name]||{rev:0})
    }
    writes.push(name)
    if(body.expected!==(vault[name]?.rev||0)||!body.payload||body.payload.includes('仅测试'))errors.push('bad payload')
    vault[name]={rev:body.expected+1,payload:body.payload}
    return send({ok:true,rev:vault[name].rev})
  })
  async function open(origin){
    const p=await ctx.newPage()
    p.on('pageerror',e=>errors.push(e.name))
    await p.goto(origin)
    await p.click('#cloudOpen')
    await p.locator('#syncSignIn:enabled').waitFor({state:'attached'})
    return p
  }
  async function signIn(p,id){
    if(await p.isVisible('#syncProject'))await p.fill('#syncProject',project)
    await p.fill('#syncEmail',id+'@example.invalid')
    await p.fill('#syncPass','test-password')
    await p.fill('#syncSecret','only-local-secret')
    await p.check('#syncConsent')
    await p.click('#syncSignIn')
    await p.locator('#syncSignIn:enabled').waitFor({state:'attached'})
  }
  const a=await open(origins[0])
  await signIn(a,'a')
  assert.deepEqual(writes,['shiyi'])
  if(disable){
    await a.check('#syncTasks')
    await a.locator('#syncTasks:enabled').waitFor()
  }
  const b=await open(origins[1])
  await b.locator('#syncExit:enabled').waitFor()
  gate=channel
  if(channel==='shiyi'||disable){
    stamp++
    await a.click('#syncNow')
  }else await a.check('#syncTasks')
  for(let i=0;!resume&&i<100;i++)await a.waitForTimeout(20)
  assert(resume,'must be waiting for cloud read')
  if(disable){
    await b.locator('#syncTasks:enabled').waitFor()
    await b.uncheck('#syncTasks')
    await b.locator('#syncTasks:enabled').waitFor()
    assert(session.key&&!session.taskEnabled)
    const sent=writes.length
    resume()
    await a.locator('#syncNow:enabled').waitFor({state:'attached'})
    assert.equal(writes.length,sent)
    assert(!await a.isChecked('#syncTasks'))
    assert.deepEqual(errors,[])
    await ctx.close()
    console.log('PASS',mobile?'Android panel':'Windows panel','tasks disabled in flight')
    return
  }
  await b.click('#syncExit')
  await b.locator('#syncSignIn:enabled').waitFor()
  assert.equal(session.binding,ref+'/a')
  for(const k of ['key','access','refresh','taskEnabled'])assert(!(k in session))
  resume()
  await a.locator('#syncNow:enabled').waitFor({state:'attached'})
  assert.deepEqual(writes,['shiyi'],'no new upload after logout')
  const calls=rpc.length
  await signIn(b,'b')
  assert.match(await b.textContent('#syncStatus'),/绑定其他账号/)
  assert.equal(rpc.length,calls)
  assert(!session.key)
  assert.equal(await b.inputValue('#syncPass'),'')
  assert.equal(await b.inputValue('#syncSecret'),'')
  await signIn(b,'a')
  assert.equal(session.binding,ref+'/a')
  assert(session.key&&!session.taskEnabled)
  if(channel==='shiyi_task'){
    await b.check('#syncTasks')
    await b.locator('#syncNow:enabled').waitFor()
    assert.equal(writes.at(-1),channel)
  }else assert.equal(writes.length,2)
  const before=rpc.length
  session.expires=0
  wrongRefresh=true
  await b.click('#syncNow')
  await b.locator('#syncNow:enabled').waitFor()
  assert.match(await b.textContent('#syncStatus'),/绑定其他账号/)
  assert.equal(rpc.length,before)
  assert.equal(session.binding,ref+'/a')
  assert.deepEqual(errors,[])
  await ctx.close()
  console.log('PASS',mobile?'Android panel':'Windows panel',channel,'logout in flight, different user, re-login, wrong refresh identity')
}
;(async()=>{
  const browser=await chromium.launch(process.env.SHIYI_EDGE?{executablePath:process.env.SHIYI_EDGE,headless:true,args:['--no-sandbox']}:{channel:'msedge',headless:true})
  try{
    for(const phone of [false,true]){
      for(const channel of ['shiyi','shiyi_task'])await exercise(browser,phone,channel)
      await exercise(browser,phone,'shiyi_task',true)
    }
  }
  finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
