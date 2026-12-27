const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')

const box = {addEventListener(){}}
const ctx = vm.createContext({document:{addEventListener(){}},el:()=>box})
vm.runInContext(fs.readFileSync('android/assets/tasks.js','utf8'),ctx)

const parent = {id:'T123456789ABC',title:'虚构任务',goal:'识别哪一步先做',status:'active'}
const attempt = {id:'a'.repeat(32),task_id:parent.id,kind:'attempt',title:'分桶题',knowledge:'计数',
  occurred_on:'2026-12-10',ability:'限时口试',stage:'提示后完成',gap:'漏了一类',
  body:'标准答案哨兵',method:'隐去的方法',approach:'隐去的旧解法'}
const progress = {id:'b'.repeat(32),task_id:parent.id,kind:'progress',occurred_on:'2026-12-12',next_step:'先检查分类是否重叠'}
const retest = {...attempt,id:'c'.repeat(32),occurred_on:'2026-12-11',stage:'独立完成',gap:''}
const different = {...retest,id:'d'.repeat(32),occurred_on:'2026-12-20',ability:'书面作答'}
const answer = {...retest,id:'e'.repeat(32),occurred_on:'2026-12-21',stage:'看过答案'}
const day = '2026-12-23'
const fixture = (...rows)=>({stamp:'synthetic-stamp',rows:[parent,...rows]})
const build = (state,includeRepeat=false)=>ctx.buildTaskHandoff(state,parent.id,attempt.id,day,includeRepeat)

const state = fixture(attempt,progress,retest,different,answer)
const basic = build(state)
assert.match(basic.text,/限时口试.*\n.*提示后完成/)
assert.match(basic.text,/先检查分类是否重叠/)
assert.match(basic.text,/漏了一类/)
assert.doesNotMatch(basic.text,/标准答案哨兵|隐去的方法|隐去的旧解法|独立复测：/)
assert.equal(basic.repeatAvailable,true)
const opted = build(state,true)
assert.match(opted.text,/独立复测：2026-12-11/)
assert.doesNotMatch(opted.text,/2026-12-20|2026-12-21/)
assert.equal(opted.repeatId,retest.id)
assert.equal(build(fixture({...attempt,ability:''},retest),true).repeatAvailable,false)
assert.doesNotMatch(build(fixture({...attempt,ability:'复合函数求导'})).text,/复合函数求导/)
const seen = build(fixture({...attempt,stage:'看过答案'},answer))
assert.match(seen.text,/看过答案/)
assert.equal(seen.repeatAvailable,false)
assert.throws(()=>build(fixture(progress)),/重新预览/)
assert.throws(()=>build(fixture({...attempt,valid_until:'2026-12-22'})),/重新预览/)
assert.throws(()=>build(fixture({...attempt,task_id:'T111111111111'})),/重新预览/)
const material = build(fixture({...attempt,kind:'material',valid_until:day,stage:'',gap:''}))
assert.match(material.text,/资料：分桶题/)
assert.doesNotMatch(material.text,/标准答案哨兵|作答阶段|作答条件/)
const sheet = {...attempt,kind:'material',stage:'',gap:'',body:'第一页哨兵\f第二页哨兵',source:'虚构讲义'}
const materialAt = (page,include=false,row=sheet)=>ctx.buildTaskHandoff(fixture(row),parent.id,attempt.id,day,false,page,include)
for(const page of [0,1])assert.doesNotMatch(materialAt(page).text,/第一页哨兵|第二页哨兵/)
assert.match(materialAt(0,true).text,/第 1 页.*\n出处：虚构讲义\n第一页哨兵/)
assert.match(materialAt(1,true).text,/第 2 页.*\n出处：虚构讲义\n第二页哨兵/)
assert.doesNotMatch(materialAt(1,true).text,/第一页哨兵/)
assert.equal(materialAt(1,true).pageIndex,1)
assert.throws(()=>materialAt(1,true,{...sheet,valid_until:'2026-12-22'}),/重新预览/)
const longPage=materialAt(1,true,{...sheet,body:'第一页哨兵\f'+'🌱'.repeat(1500)})
assert.ok(longPage.text.length<=1200)
assert.doesNotMatch(longPage.text,/第一页哨兵/)
const large = build(fixture({...attempt,title:'题'.repeat(400),gap:'🌱'.repeat(2000)},
  {...progress,next_step:'起'.repeat(400)},retest),true)
assert.ok(large.text.length<=1200)
assert.match(large.text,/提示后完成/)
assert.match(large.text,/当时的卡点/)
console.log('PASS task preview allowlist, actual stages, exact conditions, one opt-in retest, expiry, 1200')

async function exits(){
  const fields = new Map()
  const controls = {}
  const sent = []
  const ordinary = []
  let state = fixture(attempt,progress,retest)
  const el = id=>{
    if(!fields.has(id))fields.set(id,{value:'',textContent:'',showModal(){}})
    return fields.get(id)
  }
  const channel = vm.createContext({
    buildTaskHandoff:ctx.buildTaskHandoff,today:()=>day,
    el, press:(id,handler)=>{controls[id]=handler}, copy:value=>ordinary.push(['copy',value]),
    Handset:{share:value=>ordinary.push(['share',value])},notify(){},editing:{topic:'普通',text:'记录'},
    run:async (op,params)=>{
      if(op==='ask'){ordinary.push(['ask',params]);return {answer:'ordinary'}}
      assert.equal(op,'taskHandoff')
      if(params.stamp!==state.stamp||!state.rows.some(r=>r.id===params.entryId&&(!r.valid_until||r.valid_until>=day)))
        throw Error('请重新预览')
      sent.push({...params})
      return {answer:'fixture'}
    },
  })
  const mobile = fs.readFileSync('android/assets/mobile.js','utf8')
  vm.runInContext(mobile.slice(mobile.indexOf('let taskAiPreview=null'),mobile.lastIndexOf("tab('local')")),channel)
  const open = ()=>channel.showAi(basic.text,basic)
  const ask = ()=>{
    el('provider').value='gpt'
    el('question').value='虚构问题'
    el('key').value='synthetic-unused'
    return controls.send()
  }
  open()
  el('provider').value='share'
  el('context').value+='（本人确认）'
  await controls.copyText()
  await controls.send()
  await ask()
  assert.deepEqual(sent.map(r=>r.action),['copy','share','ask'])
  assert.ok(sent.every(r=>r.context.endsWith('（本人确认）')&&r.stamp===basic.stamp))
  assert.equal(el('answer').textContent,'fixture')

  open();el('context').value='🌱'.repeat(601)
  await assert.rejects(controls.copyText(),/1200/)
  state = {...state,stamp:'now-stale'}
  open();el('provider').value='share'
  await assert.rejects(controls.copyText(),/重新预览/)
  await assert.rejects(controls.send(),/重新预览/)
  await assert.rejects(ask(),/重新预览/)
  state = fixture(progress)
  open()
  await assert.rejects(controls.copyText(),/重新预览/)
  assert.equal(sent.length,3)

  controls.ask()
  el('provider').value='share'
  await controls.copyText()
  await controls.send()
  await ask()
  assert.deepEqual(ordinary.map(r=>r[0]),['copy','share','ask'])
  assert.equal(sent.length,3)
  const startPage=materialAt(1)
  state=fixture(sheet)
  channel.taskState=state
  channel.showAi(startPage.text,startPage)
  assert.equal(el('includePage').checked,false)
  el('includePage').checked=true
  el('includePage').onchange()
  el('context').value+='（保留的编辑）'
  el('includePage').checked=false
  el('includePage').onchange()
  assert.equal(el('includePage').checked,true)
  assert.match(el('context').value,/保留的编辑/)
  el('provider').value='share'
  await controls.copyText()
  await controls.send()
  await ask()
  for(const item of sent.slice(3)){
    assert.equal(item.pageIndex,1)
    assert.match(item.context,/第二页哨兵/)
    assert.doesNotMatch(item.context,/第一页哨兵/)
  }
  el('context').value='🌱'.repeat(601)
  await assert.rejects(controls.copyText(),/1200/)
  el('provider').value='share'
  await assert.rejects(controls.send(),/1200/)
  await assert.rejects(ask(),/1200/)
  const optedPage=materialAt(1,true)
  channel.showAi(optedPage.text,optedPage)
  state=fixture({...sheet,valid_until:'2026-12-22'})
  el('provider').value='share'
  await assert.rejects(controls.send(),/重新预览/)
  state=fixture()
  await assert.rejects(ask(),/重新预览/)
  assert.equal(sent.length,6)
  console.log('PASS actual mobile handlers preserve edits, block stale copies/shares/API, and preserve ordinary routes')
}
exits().catch(e=>{console.error(e);process.exitCode=1})
