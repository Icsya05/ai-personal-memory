const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
async function test(browser,mobile,enabled){
  const p=await browser.newPage({viewport:{width:mobile?390:1100,height:800}});
  const operations=[];
  await p.exposeFunction('fixture',async(action,data)=>{
    operations.push({action,data});
    if(action==='info')return {current:'0.7.0-preview.8',enabled,available:null,size:0};
    if(action==='check')return {current:'0.7.0-preview.8',enabled,available:'0.7.0-preview.9',size:7*1024*1024};
    if(action==='install'){assert.deepEqual(data,{version:'0.7.0-preview.9'});return mobile?{permission_required:true}:{launched:true}}
    throw Error(action);
  });
  await p.addInitScript(mob=>{
    if(mob){window.Handset={};window.run=(action,data)=>fixture(action.slice(6).toLowerCase(),data);}
    else window.api=(name,method,data)=>fixture(name.split('/').pop(),data);
  },mobile);
  await p.route('https://update-fixture.invalid/**',r=>{
    if(r.request().url().endsWith('/update.js'))return r.fulfill({path:path.resolve(__dirname,'../personal_memory/web/update.js'),contentType:'text/javascript'});
    return r.fulfill({contentType:'text/html',body:'<meta charset="utf-8"><button id="updateOpen">软件更新</button><script src="update.js"></script>'});
  });
  p.on('dialog',dialog=>dialog.accept());
  try{
    await p.goto('https://update-fixture.invalid/');
    await p.click('#updateOpen');
    const d=p.locator('#updateDialog');
    await d.getByText('当前版本：0.7.0-preview.8').waitFor();
    if(!enabled){
      assert.equal(await d.getByRole('button',{name:'检查更新'}).isDisabled(),true);
      assert.equal(operations.some(x=>x.action==='check'||x.action==='install'),false);
      console.log('PASS unconfigured updates fail closed');return;
    }
    await d.getByRole('button',{name:'检查更新'}).click();
    await d.getByText(/发现新版本/).waitFor();
    await d.getByRole('button',{name:'下载并安装'}).click();
    await d.getByText(mobile?/系统页面允许拾忆/:/安装界面已打开/).waitFor();
    assert(operations.some(x=>x.action==='install'));
    console.log('PASS',mobile?'Android permission flow':'Windows install flow');
  }finally{await p.close()}
}
(async()=>{const b=await chromium.launch({channel:'msedge',headless:true});try{await test(b,false,true);await test(b,true,true);await test(b,false,false)}finally{await b.close()}})().catch(e=>{console.error(e);process.exitCode=1});
