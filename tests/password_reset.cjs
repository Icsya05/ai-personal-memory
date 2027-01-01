// Isolated Edge smoke tests. All requests, including Auth, are intercepted.
const assert = require('node:assert/strict')
const {chromium} = require('playwright')
const {readFileSync} = require('node:fs')
const {resolve} = require('node:path')
const {execFileSync} = require('node:child_process')
const root = resolve(__dirname, '..')
const project = 'a'.repeat(20) + ':sb_publishable_' + 'z'.repeat(25)
const origin = 'https://' + 'a'.repeat(20) + '.supabase.co/auth/v1/'
const app = 'https://app.shiyi.invalid/'
const finish = 'https://confirm.shiyi.invalid/'
const email = 'fiction@example.invalid'
const password = 'Fiction-New-Password'
const token = 'synthetic.access.only'
const recovery = '#type=recovery&token_type=bearer&expires_in=3600&access_token='+token+'&refresh_token=fake-refresh'
const html = execFileSync(process.env.PYTHON || 'python', ['-B','-X','utf8','-c',
  "import sys; from tools.build_verification import render; sys.stdout.write(render(sys.argv[1]))",project],
  {cwd:root,encoding:'utf8'})
const signupOnly = readFileSync(resolve(root,'supabase/verification/index.html'),'utf8')
const shell = '<meta charset=utf-8><button id="cloudOpen">Account</button><link rel="stylesheet" href="/cloud.css"><script src="/cloud.js"></script>'
const cors = {'Access-Control-Allow-Origin':'*','Access-Control-Allow-Headers':'authorization,apikey,content-type',
  'Access-Control-Allow-Methods':'GET,POST,PUT,OPTIONS'}

async function test(browser, mobile) {
  const page = await browser.newPage({viewport:mobile ? {width:320,height:660} : {width:1300,height:850},
    serviceWorkers:'block'})
  page.setDefaultTimeout(3500)
  const errors=[], calls=[]
  let mode='', template=html, changed=false
  page.on('pageerror', e=>errors.push(e.name))
  page.on('console', m=>{if(m.text().includes(token)||m.text().includes(password))errors.push('leak')})
  await page.addInitScript(phone=>{
    window.bridgeCalls=[]
    let session={}
    const bridge=async (path,data)=>{
      bridgeCalls.push(path)
      if(path.endsWith('session')){
        if(data)session=structuredClone(data)
        return structuredClone(session)
      }
      if(path.endsWith('retention'))return {rows:[],inactive:[],stamp:'empty'}
      if(path.endsWith('stamp'))return {stamp:'empty'}
      if(path.endsWith('read'))return {records:[],stamp:'empty'}
      if(path.endsWith('commit'))return {ok:true}
      return {}
    }
    window.api=(path,verb,data)=>bridge(path,data)
    if(phone){
      window.Handset={}
      window.run=(op,data)=>bridge(op.toLowerCase(),data)
    }
  },mobile)
  await page.route('**/*',async route=>{
    const r=route.request(), url=r.url()
    if(url===app)return route.fulfill({contentType:'text/html',body:shell})
    if(url===app+'cloud.js'||url===app+'cloud.css')
      return route.fulfill({path:resolve(root,'personal_memory/web',url.split('/').pop())})
    if(url.startsWith(finish)&&r.resourceType()==='document')
      return route.fulfill({contentType:'text/html; charset=utf-8',body:template})
    if(mode==='login' && url.startsWith(origin.replace('auth/v1/','rest/v1/rpc/')) &&
       r.headers().authorization==='Bearer fresh-login' && r.method()==='POST'){
      const name=url.split('/').pop()
      calls.push(name)
      if(name==='shiyi_policy_read')return route.fulfill({json:{enabled:false,blocked:[],rev:0},headers:cors})
      if(name==='shiyi_read')return route.fulfill({json:{rev:0},headers:cors})
      if(name==='shiyi_put')return route.fulfill({json:{rev:1,ok:true},headers:cors})
    }
    if(!url.startsWith(origin)){errors.push('unexpected destination');return route.abort()}
    if(r.method()==='OPTIONS')return route.fulfill({status:204,headers:cors})
    const path=url.slice(origin.length), op=r.method()+' '+path
    calls.push(op)
    const h=r.headers()
    const answer=(json,status=200)=>route.fulfill({json,status,headers:cors})
    try{
      assert.equal(h.apikey,project.split(':')[1])
      assert(!h.cookie && !h.referer)
      if(op==='POST recover'||op==='POST signup'||op==='POST token?grant_type=password'){
        assert(!h.authorization)
        assert.deepEqual(r.postDataJSON(),op==='POST recover'?{email}:{email,password})
        if(mode==='limit')return answer({error:'not-for-display'},429)
        if(op.endsWith('password')&&changed&&mode==='login')
          return answer({access_token:'fresh-login',refresh_token:'fresh-only',expires_in:3600,user:{id:'only-synthetic',email}})
        if(op.endsWith('password'))return answer({error_code:'email_not_confirmed'},400)
        return answer({})
      }
      assert.equal(h.authorization,'Bearer '+token)
      if(op==='GET user'){
        if(mode==='leave')await page.evaluate(()=>dispatchEvent(new Event('pagehide')))
        if(mode==='expired')return answer({error:'not-for-display'},401)
        return answer({id:'only-synthetic',email})
      }
      if(op==='PUT user'){
        assert.deepEqual(r.postDataJSON(),{password})
        if(mode==='weak')return answer({error:'not-for-display'},422)
        if(mode==='drop')return route.abort()
        if(mode==='ok')changed=true
        return answer(mode==='empty'?{}:{id:'only-synthetic'})
      }
      if(op==='POST logout?scope=local')return route.fulfill({status:204,headers:cors})
      throw Error()
    }catch{if(mode!=='leave')errors.push('bad contract');return route.abort()}
  })
  await page.goto(app)
  await page.click('#cloudOpen')
  await page.fill('#syncProject',project)
  await page.fill('#syncEmail',email)
  await page.fill('#syncSecret','not-for-network')
  await page.click('#syncForgot')
  await page.getByText(/如果该邮箱已注册/).waitFor()
  assert.deepEqual(calls,['POST recover'])
  assert.equal(await page.inputValue('#syncSecret'),'')
  assert(!await page.isChecked('#syncConsent'))
  assert(await page.locator('#cloudPanel').evaluate(p=>p.scrollWidth<=p.clientWidth))
  mode='limit'
  await page.click('#syncForgot')
  await page.getByText(/重置请求未完成/).waitFor()
  mode=''
  await page.fill('#syncPass',password)
  await page.fill('#syncSecret','not-for-network')
  await page.check('#syncConsent')
  await page.click('#syncSignUp')
  await page.getByText(/请打开最新的验证邮件/).waitFor()
  await page.click('#syncSignIn')
  await page.getByText(/请先点击邮箱里的验证链接/).waitFor()
  assert.deepEqual(calls,['POST recover','POST recover','POST signup','POST token?grant_type=password'])
  assert((await page.evaluate(()=>bridgeCalls)).every(op=>op===(mobile?'cloudsession':'/cloud/session')))
  const state=async name=>{
    await page.locator('html[data-state="'+name+'"]').waitFor()
    assert.equal(page.url(),finish)
    assert(!/synthetic\.access|fake-refresh|not-for-display/.test(await page.locator('body').innerText()))
    assert(await page.evaluate(()=>!localStorage.length&&!sessionStorage.length&&document.documentElement.scrollWidth<=innerWidth))
  }
  async function visit(suffix,name){
    calls.length=0
    await page.goto('about:blank')
    await page.goto(finish+suffix)
    await state(name)
    assert.deepEqual(calls,[])
  }
  for(template of [signupOnly,html]){
    await visit(recovery.replace('recovery','signup'),'confirmed')
    await visit('?error_code=otp_expired'+recovery,'expired')
    await visit('#error_description=not-for-display','failed')
    await visit('#type=signup','unknown')
    await visit('','unknown')
    if(template===signupOnly)await visit(recovery,'unknown')
  }
  await visit(recovery+'&type=signup','expired')
  await visit(recovery+'&expires_at=1','expired')
  await visit('#type=recovery','expired')
  await visit(recovery,'recovery')
  await page.reload()
  await state('unknown')
  await visit(recovery.replace('3600','1'),'recovery')
  await state('expired')
  assert.deepEqual(calls,[])
  for(mode of ['wrong','expired','weak','drop','empty','ok','leave']){
    await visit(recovery,'recovery')
    await page.fill('#email',mode==='wrong'?'other@example.invalid':email)
    await page.fill('#password',password)
    await page.fill('#confirm','not-equal')
    await page.click('#change')
    assert.deepEqual(calls,[])
    await page.fill('#confirm',password)
    await page.evaluate(()=>{const b=document.getElementById('change'); b.click(); b.click()})
    if(mode==='leave'){
      await state('uncertain')
      assert.deepEqual(calls,['GET user'])
      continue
    }
    const verified=!['wrong','expired'].includes(mode)
    await state(!verified?'invalid':mode==='ok'?'changed':'uncertain')
    assert.deepEqual(calls,['GET user',...(verified?['PUT user','POST logout?scope=local']:[])])
    assert(await page.evaluate(()=>Array.from(document.querySelectorAll('input')).every(input=>!input.value)))
  }
  mode='login'
  calls.length=0
  await page.goto(app)
  await page.click('#cloudOpen')
  await page.fill('#syncProject',project)
  await page.fill('#syncEmail',email)
  await page.fill('#syncPass',password)
  await page.fill('#syncSecret','not-for-network')
  await page.check('#syncConsent')
  await page.click('#syncSignIn')
  await page.locator('#syncStatus').filter({hasText:/已同步/}).waitFor()
  assert.deepEqual(calls,['POST token?grant_type=password','shiyi_policy_read','shiyi_read','shiyi_policy_read','shiyi_read','shiyi_put'])
  assert.deepEqual(errors,[])
  await page.close()
  console.log('PASS',mobile?'Android bridge layout':'Windows bridge layout','email request, signup/login, callback, expiry, identity, single submission, failure cleanup')
}
;(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true})
  try{for(const mobile of [false,true])await test(browser,mobile)}
  finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
