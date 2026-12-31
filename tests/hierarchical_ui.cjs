// Real desktop Web UI with a disposable synthetic SQLite vault.
// Set SHIYI_PLAYWRIGHT_DIR to a directory containing playwright-core.
const {spawn,execFileSync}=require('node:child_process');
const {createRequire}=require('node:module');
const {mkdtempSync,rmSync}=require('node:fs');
const {tmpdir}=require('node:os');const {join,resolve}=require('node:path');
const {chromium}=createRequire(join(process.env.SHIYI_PLAYWRIGHT_DIR,'package.json'))('playwright-core');
const assert=require('node:assert/strict');
(async()=>{
 const dir=mkdtempSync(join(tmpdir(),'shiyi-hierarchy-ui-')),db=join(dir,'fixture.db');
 let server,browser;
 try{
  execFileSync('python',['-c',String.raw
`
from personal_memory.workspace import Library
from pathlib import Path
from datetime import date
import sys
lib=Library(Path(sys.argv[1]))
t=lib.dispatch('POST','/projects',dict(title='Fixture hierarchy',goal='Practice'))['id']
lib.dispatch('POST','/projects/entry',dict(task_id=t,kind='milestone',title='Stage Alpha',body='Criteria',occurred_on=date.today().isoformat(),milestone_state='active'))
`,db]);
  server=spawn('python',['memory_desktop.py','--no-browser','--db',db],{stdio:['ignore','pipe','pipe']});
  const link=await new Promise((ok,no)=>{server.stdout.once('data',b=>ok(b.toString().trim()));server.once('exit',c=>no(Error('server '+c)))});
  browser=await chromium.launch({...(process.env.SHIYI_CHROMIUM?{executablePath:process.env.SHIYI_CHROMIUM}:{}),headless:true,args:['--no-sandbox']});
  const page=await browser.newPage({viewport:{width:1280,height:900}});
  page.setDefaultTimeout(10000);const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(link);await page.locator('#taskNav').click();

  await page.locator('#projects .tCard').first().click();
  await page.getByRole('button',{name:/Stage Alpha/}).first().click();
  await page.getByRole('button',{name:'＋ 添加小进度'}).click();
  const form=page.locator('dialog[open] form').last();
  await form.locator('[name=title]').fill('Step Beta');
  await form.locator('[name=body]').fill('Complete the exercise');
  await form.getByRole('button',{name:'保存'}).click();
  await page.getByRole('button',{name:/Stage Alpha/}).first().click();
  await page.locator('dialog[open]').getByRole('button',{name:/Step Beta/}).click();
  await page.waitForFunction(()=>[...document.querySelectorAll('dialog[open] h2')].some(e=>e.textContent==='Step Beta'));
  assert.equal(await page.locator('dialog[open]').last().locator('p').first().textContent(),'Complete the exercise');
  assert.deepEqual(errors,[]);
  console.log('PASS real desktop UI: create and open nested progress');
 }finally{if(browser)await browser.close();if(server)server.kill();rmSync(dir,{recursive:true,force:true})}
})().catch(e=>{console.error(e.message);process.exitCode=1});
