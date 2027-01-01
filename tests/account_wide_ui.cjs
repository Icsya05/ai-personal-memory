const {chromium}=require(process.env.SHIYI_PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),{resolve}=require('node:path');
const ref='a'.repeat(20),project=ref+':sb_publishable_'+'z'.repeat(25),origin='https://native-v2-fixture.invalid/',backend='https://'+ref+'.supabase.co/';
const instance='d'.repeat(32),grant='f47ac10b-58cc-4372-a567-0e02b2c3d479',code='v2-'+'a'.repeat(64),writeId='10c1ee19-b6e7-4f36-9774-222222222222',taskReq='10c1ee19-b6e7-4f36-9774-333333333333',refReq='10c1ee19-b6e7-4f36-9774-444444444444';
const today='2026-12-29',row=(i,text='record '+i)=>({id:i.toString(16).padStart(32,'0'),topic:'Fixture',text,subject:'self',kind:'knowledge',occurred_on:today,valid_until:null});
const html='<meta charset="utf-8"><button id="cloudOpen">账号与同步</button><link rel="stylesheet" href="/cloud.css"><script src="/cloud.js"></script>';
async function run(browser,mobile){
 const ctx=await browser.newContext({serviceWorkers:'block',viewport:{width:mobile?390:1152,height:810}}),p=await ctx.newPage();p.setDefaultTimeout(6000);
 let session={},stamp=1,rows=Array.from({length:170},(_,i)=>row(i+1)),vault={rev:0},link=null,staging=[],pending=[],acks=[],errors=[],publications=[],tasks={rows:[],rev:0,base:null},taskVault={rev:0},taskGrant=null,taskOps=[],taskAcks=[],taskPublications=[],refState={rows:[],rev:0,base:null},refStamp=1,refVault={rev:0},refGrant=null,refOps=[],refAcks=[],refPublications=[];
 const bridge=(op,data)=>{
  if(op==='session'){if(!data)return session;if(session.generation!==data.previous)throw Error('generation');session=data;return {ok:true}}
  if(op==='tasks')return {...tasks,stamp};if(op==='taskstamp')return {stamp};
  if(op==='taskcommit'){if(data.stamp!==stamp)return {ok:false};tasks={rows:data.rows,rev:data.rev,base:data.base};stamp++;return {ok:true,stamp}}
  if(op==='references')return {...refState,stamp:refStamp};if(op==='referencestamp')return {stamp:refStamp};
  if(op==='referencecommit'){if(data.stamp!==refStamp)return {ok:false};refState={rows:data.rows,rev:data.rev,base:data.base};refStamp++;return {ok:true,stamp:refStamp}}
  if(op==='retention')return {rows:[],inactive:[],stamp:stamp}
    if(op==='stamp')return {stamp};if(op==='read')return {stamp,records:rows};
  if(op==='commit'){if(data.stamp!==stamp)return {ok:false};for(const c of data.changes){rows=rows.filter(r=>r.id!==c.id);rows.push(c)}if(data.changes.length)stamp++;return {ok:true,stamp}}
  throw Error('unexpected bridge '+op)
 };
 await p.exposeFunction('synthetic',bridge);await p.addInitScript(phone=>{window.refresh=async()=>{};window.reloadRows=async()=>{};window.refreshTasks=async()=>{};if(phone){window.Handset={};window.run=(op,data)=>synthetic(op.slice(5).toLowerCase(),data)}else window.api=(path,verb,data)=>synthetic(path.split('/').pop(),data)},mobile);
 await p.route('**/*',async route=>{
  const request=route.request(),url=request.url(),headers={'Access-Control-Allow-Origin':'*','Access-Control-Allow-Headers':'authorization,apikey,content-type'},send=json=>route.fulfill({headers,json});
  if(url===origin)return route.fulfill({contentType:'text/html',body:html});
  if(url===origin+'cloud.js'||url===origin+'cloud.css')return route.fulfill({path:resolve(__dirname,'../personal_memory/web',url.split('/').pop())});
  if(!url.startsWith(backend)){errors.push('unexpected origin');return route.abort()}
  if(request.method()==='OPTIONS')return route.fulfill({status:204,headers});
  const b=request.postDataJSON(),path=url.slice(backend.length);
  if(path.startsWith('auth/v1/token?'))return send({user:{id:'a',email:'fixture@example.invalid'},access_token:'fake-a',refresh_token:'fake-r',expires_in:3600});
  if(path==='rest/v1/rpc/shiyi_policy_read')return send({enabled:false,blocked:[],rev:0})
    if(path==='rest/v1/rpc/shiyi_read')return send({...vault,site_projection_ready:true,site_v2_ready:true});
  if(path==='rest/v1/rpc/shiyi_put'){vault={rev:b.expected+1,payload:b.payload};return send({ok:true,rev:vault.rev})}
  if(path==='rest/v1/rpc/shiyi_site_grants')return send({grants:[]});
  if(path==='rest/v1/rpc/shiyi_site_v2_list')return send({grants:link?[link]:[]});
  if(path==='rest/v1/rpc/shiyi_site_v2_begin'){staging=[];return send({upload:grant})}
  if(path==='rest/v1/rpc/shiyi_site_v2_chunk'){staging.push(...b.records);return send({ok:true})}
  if(path==='rest/v1/rpc/shiyi_site_v2_publish'){assert.equal(staging.length,b.record_count);publications.push(staging.slice());link={scope:'all_self',permission:'writer',instance,grant_id:grant,vault_revision:vault.rev,ids:[],count:staging.length,linked:true};return send({ok:true,count:staging.length,code:'a'.repeat(64)})}
  if(path==='rest/v1/rpc/shiyi_site_v2_authorize_domains'){assert.equal(b.pair_code,code.slice(3));assert.equal(b.instance_id,instance);if(b.include_tasks)taskGrant={grant_id:grant,instance,permission:link.permission,revision:null};if(b.include_references)refGrant={grant_id:grant,instance,permission:link.permission,revision:null};return send({ok:true,grant_id:grant})}
  if(path==='rest/v1/rpc/shiyi_site_v2_pending')return send({operations:pending});
  if(path==='rest/v1/rpc/shiyi_site_v2_ack'){acks.push(b);pending=[];return send({ok:true,status:b.outcome})}
  if(path==='rest/v1/rpc/shiyi_task_read')return send({...taskVault,site_task_v1_ready:true});
  if(path==='rest/v1/rpc/shiyi_task_put'){taskVault={rev:b.expected+1,payload:b.payload};return send({ok:true,rev:taskVault.rev})}
  if(path==='rest/v1/rpc/shiyi_site_task_v1_list')return send({grants:taskGrant?[taskGrant]:[]});
  if(path==='rest/v1/rpc/shiyi_site_task_v1_authorize'){assert.equal(b.expected,grant);taskGrant={grant_id:grant,instance,permission:b.access_permission,revision:null};return send({ok:true})}
  if(path==='rest/v1/rpc/shiyi_site_task_v1_pending')return send({operations:taskOps});
  if(path==='rest/v1/rpc/shiyi_site_task_v1_publish'){taskPublications.push(b.rows);taskGrant.revision=b.known;return send({ok:true,revision:b.known,count:b.rows.length})}
  if(path==='rest/v1/rpc/shiyi_site_task_v1_commit'){assert.equal(b.expected,taskVault.rev);assert.equal(b.requests[0].request_id,taskReq);taskVault={rev:b.expected+1,payload:b.payload};return send({ok:true,rev:taskVault.rev})}
  if(path==='rest/v1/rpc/shiyi_site_task_v1_ack'){taskAcks.push(b);taskOps=[];return send({status:b.outcome})}
  if(path==='rest/v1/rpc/shiyi_site_task_v1_revoke'){taskGrant=null;return send({ok:true})}
  if(path==='rest/v1/rpc/shiyi_reference_read')return send({...refVault,site_reference_v1_ready:true});
  if(path==='rest/v1/rpc/shiyi_reference_put'){refVault={rev:b.expected+1,payload:b.payload};return send({ok:true,rev:refVault.rev})}
  if(path==='rest/v1/rpc/shiyi_site_reference_v1_list')return send({grants:refGrant?[refGrant]:[],today:new Date().toISOString().slice(0,10)});
  if(path==='rest/v1/rpc/shiyi_site_reference_v1_authorize'){assert.equal(b.expected,grant);refGrant={grant_id:grant,instance,permission:b.access_permission,revision:null};return send({ok:true})}
  if(path==='rest/v1/rpc/shiyi_site_reference_v1_pending')return send({operations:refOps});
  if(path==='rest/v1/rpc/shiyi_site_reference_v1_publish'){refPublications.push(b.rows);refGrant.revision=b.known;refGrant.published_on=b.projection_day;return send({ok:true,revision:b.known,count:b.rows.length})}
  if(path==='rest/v1/rpc/shiyi_site_reference_v1_commit'){assert.equal(b.expected,refVault.rev);assert.equal(b.requests[0].request_id,refReq);refVault={rev:b.expected+1,payload:b.payload};return send({ok:true,rev:refVault.rev})}
  if(path==='rest/v1/rpc/shiyi_site_reference_v1_ack'){refAcks.push(b);refOps=[];return send({status:b.outcome})}
  if(path==='rest/v1/rpc/shiyi_site_reference_v1_revoke'){refGrant=null;return send({ok:true})}
  errors.push('unexpected path '+path);return route.abort()
 });
 p.on('pageerror',e=>errors.push(e.message));
 try{
  await p.goto(origin);await p.click('#cloudOpen');await p.locator('#syncSignIn:enabled').waitFor({state:'attached'});
  await p.fill('#syncProject',project);await p.fill('#syncEmail','fixture@example.invalid');await p.fill('#syncPass','fixture-password');await p.fill('#syncSecret','fixture-sync-secret');await p.check('#syncConsent');await p.click('#syncSignIn');
  await p.locator('#syncNow:enabled').waitFor({state:'visible'});
  await p.check('#syncTasks');await p.locator('#syncNow:enabled').waitFor();
  await p.check('#syncReferences');await p.locator('#syncNow:enabled').waitFor();
  await p.click('#shiyiPrivateSite summary');await p.click('#siteLoad');await p.locator('#siteV2Mode:not([hidden])').waitFor();
  assert.equal(await p.inputValue('#siteScope'),'all_self');assert.equal(await p.inputValue('#sitePermission'),'writer');
  assert.match(await p.locator('#siteSelected').innerText(),/170/);
  assert(await p.locator('#siteIncludeTasks').isChecked());assert(await p.locator('#siteIncludeReferences').isChecked());
  assert(await p.locator('#siteIncludeTasks').isEnabled());assert(await p.locator('#siteIncludeReferences').isEnabled());
  await p.fill('#siteInstance',instance);await p.click('#sitePreview');await p.locator('#sitePreviewRows p').first().waitFor();assert(await p.locator('#siteCreate').isDisabled());
  await p.check('#siteConsent');await p.click('#siteCreate');await p.waitForFunction(expected=>document.getElementById('siteCode').value===expected,code);assert.equal(publications[0].length,170);
  for(let n=0;n<120&&(taskGrant?.revision!==0||refGrant?.revision!==0);n++)await p.waitForTimeout(50);
  assert.equal(taskGrant?.revision,0);assert.equal(refGrant?.revision,0);
  rows.push(row(171,'new local record'));stamp++;await p.click('#syncNow');await p.waitForFunction(()=>document.getElementById('syncNow').disabled===false);
  for(let n=0;n<80&&publications.at(-1).length!==171;n++)await p.waitForTimeout(50);
  assert.equal(publications.at(-1).length,171);
  pending=[{request_id:writeId,operation:'append',base_rev:vault.rev,instance,record:{...row(172,'written by GPT'),id:writeId.replace(/-/g,'')}}];delete pending[0].record.subject;
  await p.click('#syncNow');for(let n=0;n<80&&!acks.length;n++)await p.waitForTimeout(50);
  assert.equal(acks[0]?.outcome,'applied');assert(rows.some(r=>r.text==='written by GPT'));assert(publications.at(-1).some(r=>r.text==='written by GPT'));
  await p.locator('#syncNow:enabled').waitFor();
  for(let n=0;n<100&&(!taskGrant||taskGrant.revision===null);n++)await p.waitForTimeout(50);
  assert.equal(taskGrant.revision,0);
  taskOps=[{request_id:taskReq,grant_id:grant,base_rev:0,queued_at:'2026-12-30T08:30:00.000Z',operation:'create_task',record:{title:'Fixture long task',goal:'Practice',occurred_on:'2026-12-30',milestones:[{title:'First step',body:'Do one exercise',milestone_state:'active'}]}}];
  await p.click('#syncNow');for(let n=0;n<100&&!taskAcks.length;n++)await p.waitForTimeout(50);
  assert.equal(taskAcks[0]?.outcome,'applied');assert.equal(tasks.rows.filter(r=>!r.task_id).length,1);assert.equal(tasks.rows.filter(r=>r.kind==='milestone').length,1);
  assert.equal(taskPublications.at(-1).length,2);assert(!rows.some(r=>r.topic==='Fixture long task'));
  await p.locator('#syncNow:enabled').waitFor();await p.getByRole('button',{name:'关闭长任务权限'}).waitFor();await p.getByRole('button',{name:'关闭长任务权限'}).click();
  for(let n=0;n<100&&taskGrant;n++)await p.waitForTimeout(50);assert.equal(taskGrant,null,await p.locator('#siteStatus').innerText());
  await p.locator('#syncNow:enabled').waitFor();
  for(let n=0;n<100&&(!refGrant||refGrant.revision===null);n++)await p.waitForTimeout(50);
  assert.equal(refGrant.revision,0);
  const queuedAt='2026-12-30T08:30:00.000Z';
  refOps=[{request_id:refReq,grant_id:grant,base_rev:0,queued_at:queuedAt,operation:'create',record:{id:refReq.replace(/-/g,''),subject:'reference',topic:'Fixture reference',kind:'knowledge',text:'Summary',body:'Original reference text',occurred_on:'2026-12-30',updated_at:queuedAt}}];
  await p.click('#syncNow');for(let n=0;n<100&&!refAcks.length;n++)await p.waitForTimeout(50);
  assert.equal(refAcks[0]?.outcome,'applied');assert.equal(refState.rows.length,1);assert.equal(refState.rows[0].subject,'reference');
  assert.equal(refPublications.at(-1).length,1);assert(!rows.some(r=>r.topic==='Fixture reference'));
  await p.locator('#syncNow:enabled').waitFor();await p.getByRole('button',{name:'关闭参考资料权限'}).click();
  for(let n=0;n<100&&refGrant;n++)await p.waitForTimeout(50);assert.equal(refGrant,null,await p.locator('#siteStatus').innerText());
  assert.deepEqual(errors,[]);console.log('PASS',mobile?'Android shared UI':'Windows shared UI','full 170, auto-new and actual sync write ack');
 }finally{await ctx.close()}
}
(async()=>{const browser=await chromium.launch(process.env.SHIYI_EDGE?{executablePath:process.env.SHIYI_EDGE,headless:true,args:['--no-sandbox']}:{channel:'msedge',headless:true});try{await run(browser,false);await run(browser,true)}finally{await browser.close()}})().catch(e=>{console.error(e.message);process.exitCode=1});
