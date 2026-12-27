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
    el, press:(id,handler)=>{controls[id]=handler}, copy:value=>ordinary.push(['copy',value]),
    Handset:{share:value=>ordinary.push(['share',value])},notify(){},editing:{topic:'普通',text:'记录'},
    run:async (op,params)=>{
      if(op==='ask'){ordinary.push(['ask',params]);return {answer:'ordinary'}}
      assert.equal(op,'taskHandoff')
      if(params.stamp!==state.stamp||!state.rows.some(r=>r.id===params.entryId))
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
  console.log('PASS actual mobile handlers preserve edits, block stale copies/shares/API, and preserve ordinary routes')
}
exits().catch(e=>{console.error(e);process.exitCode=1})
