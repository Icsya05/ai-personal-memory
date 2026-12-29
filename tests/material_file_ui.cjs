// Actual desktop task UI, isolated browser and synthetic local REST responses.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const {resolve}=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true})
 try{
  const p=await browser.newPage();p.setDefaultTimeout(5000)
  await p.setContent('<div id="projects"></div><button id="taskNav"></button><div id="toast"></div>')
  await p.evaluate(()=>{
   window.$=s=>document.querySelector(s);
   window.node=(tag,text='',cls='')=>{const n=document.createElement(tag);n.textContent=text;n.className=cls;return n};
   window.view='projects';window.dirty=false;window.data={memories:[],connections:[]};
   window.today=()=>'2026-12-29';window.source=()=>'source';window.go=()=>{};window.refresh=async()=>{};
   window.discard=()=>true;window.toast=()=>{};window.report=e=>{throw e};
   window.submit=async(btn,fn)=>{btn.disabled=true;try{await fn()}finally{btn.disabled=false}};
   window.calls=[];window.api=async(path,method,body)=>{
    calls.push({path,method,body});
    if(path==='/projects/material-download')return {path:'C:\\Fixture\\book.zip',sha256:'a'.repeat(64),bytes:100,can_extract:true,extracted:false};
    if(path==='/projects/material-extract')return {path:'C:\\Fixture\\unzipped',sha256:'a'.repeat(64),bytes:100,can_extract:true,extracted:true};
    if(path==='/projects/entry')return {ok:true,id:'a'.repeat(32)};
    throw Error('unexpected path '+path);
   };
  });
  await p.addScriptTag({path:resolve(__dirname,'../personal_memory/web/projects.js')})
  await p.evaluate(()=>{
    taskId='T123456789ABC';
    const row={id:'a'.repeat(32),version:2,kind:'material',title:'资料.zip',body:'远程资料引用',source:'https://example.com/book.zip',occurred_on:'2026-12-29'};
    document.querySelector('#projects').append(taskRow(row,{id:taskId,version:1}));
  })
  await p.getByRole('button',{name:'下载原文件'}).click()
  await p.getByText('已下载：C:\\Fixture\\book.zip',{exact:true}).waitFor()
  await p.getByRole('button',{name:'下载并解压 ZIP'}).click()
  await p.getByText('已解压：C:\\Fixture\\unzipped',{exact:true}).waitFor()
  const ops=await p.evaluate(()=>calls)
  assert.deepEqual(ops[0],{path:'/projects/material-download',method:'POST',body:{task_id:'T123456789ABC',id:'a'.repeat(32),version:2}})
  assert.deepEqual(ops[1],{path:'/projects/material-extract',method:'POST',body:{task_id:'T123456789ABC',id:'a'.repeat(32),version:2}})
  await p.evaluate(()=>taskEntry('material'))
  await p.locator('dialog input[name="title"]').fill('仅链接教材')
  await p.locator('dialog input[name="source"]').fill('https://example.com/book.zip')
  await p.locator('dialog .primary').click()
  await p.locator('dialog').waitFor({state:'detached'})
  const add=(await p.evaluate(()=>calls)).at(-1)
  assert.equal(add.path,'/projects/entry');assert.equal(add.body.source,'https://example.com/book.zip')
  assert.match(add.body.body,/按需下载/)
  console.log('PASS Windows actual task UI: saved material download/extract, local path, link-only creation')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
