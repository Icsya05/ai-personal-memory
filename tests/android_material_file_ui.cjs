// Actual phone task UI in an isolated browser, bridge and paths are synthetic.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const {resolve}=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true})
 try{
  const p=await browser.newPage({viewport:{width:390,height:810}});p.setDefaultTimeout(5000)
  await p.setContent('<div id="taskScreen"></div><p id="taskStatus"></p><dialog id="taskDetail"></dialog><dialog id="taskEdit"><form id="taskForm"><h2 id="taskFormTitle"></h2><div id="taskFields"></div><button id="taskSave">保存</button></form></dialog>')
  await p.evaluate(()=>{
   window.el=id=>document.getElementById(id);window.clear=n=>n.replaceChildren();
   window.node=(tag,text='',cls='')=>{const n=document.createElement(tag);n.textContent=text;n.className=cls;return n};
   window.today=()=>'2026-12-29';window.notify=()=>{};window.mode='tasks';window.validateTaskRow=()=>{};
   window.calls=[];window.parentFixture={id:'T123456789ABC',title:'测试任务',goal:'记录资料',status:'active',updated_at:'2026-12-29'};
   window.rowFixture={id:'a'.repeat(32),task_id:parentFixture.id,title:'教材.zip',kind:'material',body:'外部资料引用',source:'https://example.com/book.zip',occurred_on:'2026-12-29',updated_at:'2026-12-29T00:00:00Z'};
   window.run=async(op,body)=>{
    calls.push({op,body});
    if(op==='taskMaterialFetch')return {files:[{token:'fixture-token',name:body.extract?'chapter.txt':'教材.zip',openable:true}],sha256:'b'.repeat(64),bytes:100,can_extract:true,extracted:body.extract};
    if(op==='taskMaterialOpen'||op==='taskMaterialExport'||op==='taskSave')return {ok:true};
    if(op==='cloudTasks')return {stamp:'fixture-stamp',rows:[parentFixture,rowFixture]};
    throw Error('unexpected bridge '+op);
   };
  })
  await p.addScriptTag({path:resolve(__dirname,'../android/assets/tasks.js')})
  await p.evaluate(()=>{taskState={stamp:'fixture-stamp',rows:[parentFixture,rowFixture]};taskOpenId=parentFixture.id;taskDetail(parentFixture,rowFixture,-1)})
  await p.getByRole('button',{name:'下载原文件'}).click()
  await p.getByText('已下载到本地缓存',{exact:true}).waitFor()
  await p.getByRole('button',{name:'打开',exact:true}).click()
  await p.getByRole('button',{name:'另存到手机'}).click()
  await p.getByRole('button',{name:'下载并解压 ZIP'}).click()
  await p.getByText('已安全解压',{exact:true}).waitFor()
  let ops=await p.evaluate(()=>calls)
  assert.deepEqual(ops[0],{op:'taskMaterialFetch',body:{task_id:'T123456789ABC',id:'a'.repeat(32),stamp:'fixture-stamp',updated_at:'2026-12-29T00:00:00Z',extract:false}})
  assert.deepEqual(ops[1],{op:'taskMaterialOpen',body:{token:'fixture-token'}})
  assert.deepEqual(ops[2],{op:'taskMaterialExport',body:{token:'fixture-token'}})
  assert.equal(ops[3].body.extract,true)
  await p.locator('#taskDetail').evaluate(n=>n.close())
  await p.evaluate(()=>taskEditor('material'))
  await p.locator('#taskEdit input[name="title"]').fill('仅链接资料')
  await p.locator('#taskEdit input[name="source"]').fill('https://example.com/book.zip')
  await p.locator('#taskSave').click()
  await p.locator('#taskEdit').waitFor({state:'hidden'})
  ops=await p.evaluate(()=>calls)
  const add=ops.find(x=>x.op==='taskSave')
  assert.equal(add.body.item.source,'https://example.com/book.zip');assert.match(add.body.item.body,/按需下载/)
  console.log('PASS Android actual task UI: saved material download/extract, open/export, link-only creation')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
