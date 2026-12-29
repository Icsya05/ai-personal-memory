'use strict';
let taskOpenId='',taskFilter='',taskQuery='',taskStamp=0,taskState={rows:[]}
const taskNames={milestone:'里程碑',header:'长任务',progress:'进度',attempt:'尝试',material:'资料'}
const taskStatusText={active:'进行中',paused:'已暂停',done:'已完成'}
const milestoneStates={planned:'待开始',active:'进行中',done:'已完成'}
const taskFields={edition:'资料版本 / sha256:校验值',valid_until:'有效至（含当天）',due_on:'计划完成日期',title:'标题',goal:'目标与约束',target_on:'目标日期',body:'内容',source:'出处或直接下载链接',next_step:'下次从这里继续',
  knowledge:'知识点',method:'实际方法',family:'同型题',ability:'能力',gap:'遇到的困难',approach:'我当时怎么做的',occurred_on:'日期'}
const taskKinds=['过程记录','独立完成','提示后完成','仍有疑问','看过答案']
const taskBox=(cls,...nodes)=>{const box=node('div','',cls);box.append(...nodes);return box}
function taskButton(text,fn,cls=''){
  const b=node('button',text,cls);b.type='button';b.onclick=fn;return b
}
document.addEventListener('task-sync-status',e=>{el('taskStatus').textContent=e.detail})
function openMobileTask(id){
  taskOpenId=id;taskFilter='';taskQuery='';renderTasks();scrollTo(0,0)
}
async function refreshTasks(){
  if(mode!=='tasks')return
  const turn=++taskStamp
  try{
    const data=await run('cloudTasks')
    if(turn!==taskStamp||mode!=='tasks')return
    taskState=data
    if(!el('taskEdit').open&&!el('taskDetail').open)renderTasks()
  }catch(err){notify(err.message)}
}
function taskHero(kicker,title,description){
  const hero=taskBox('sky taskSky',node('div','','sun'),node('i'),node('i'),node('i'),
    taskBox('heading',node('small',kicker),node('h1',title),node('p',description)))
  return hero
}
function taskEntries(id){
  return taskState.rows.filter(r=>r.task_id===id).sort((a,b)=>
    b.occurred_on.localeCompare(a.occurred_on)||b.updated_at.localeCompare(a.updated_at))
}
function taskTrends(rows){
  const groups=new Map(),now=today()
  const year=Number(now.slice(0,4))-3
  const cutoff=year+(now.endsWith('02-29')?'-02-28':now.slice(4))
  for(const r of rows){
    if(r.kind!=='attempt'||!r.ability||r.occurred_on>now||
       (r.review!=='keep'&&(r.review!=='normal'||r.occurred_on<cutoff)))continue
    const key=JSON.stringify([r.knowledge||'',r.ability].map(v=>v.normalize().trim().replace(/\s+/g,' ')))
    if(!groups.has(key))groups.set(key,[])
    groups.get(key).push(r)
  }
  const changes=[]
  for(const records of groups.values()){
    const last=records.find(r=>r.gap||['提示后完成','仍有疑问'].includes(r.stage))
    if(!last)continue
    const wins=records.filter(r=>r.stage==='独立完成'&&r.occurred_on>last.occurred_on)
    const days=new Set(wins.map(r=>r.occurred_on)).size
    const stale=days&&Date.parse(now)-Date.parse(wins[0].occurred_on)>90*86400000
    changes.push({last,win:wins[0],days,stale})
  }
  return changes.sort((a,b)=>(b.win||b.last).occurred_on.localeCompare((a.win||a.last).occurred_on)).slice(0,3)
}
function taskMetadata(r){
  if(r.kind==='milestone')return [milestoneStates[r.milestone_state],r.due_on&&'计划 '+r.due_on].filter(Boolean).join(' · ')
  if(r.kind==='material')return [r.edition,r.valid_until&&(r.valid_until<today()?'已过期，仅供回顾 · ':'有效至 ')+r.valid_until].filter(Boolean).join(' · ')
  return ''
}
function renderTasks(){
  const panel=el('taskScreen')
  const headers=taskState.rows.filter(r=>r.status)
  const t=headers.find(r=>r.id===taskOpenId)
  clear(panel)
  if(!t){
    taskOpenId=''
    panel.append(taskHero('TASKS   /   我的空间','长任务','记下现在做到哪，下次直接接着来。'),
      taskBox('line',node('strong','我的任务 · '+headers.length),taskButton('＋ 新建任务',()=>taskEditor('header'),'primary')))
    if(!headers.length)panel.append(node('p','在这里新建任务，或在两台设备的「账号与同步」中开启长任务同步。','hint'))
    for(const h of headers.sort((a,b)=>b.updated_at.localeCompare(a.updated_at))){
      const rows=taskEntries(h.id),progress=rows.find(r=>r.kind==='progress'&&r.occurred_on<=today())
      const card=taskButton('',()=>openMobileTask(h.id),'row')
      card.append(node('strong',h.title),node('p',progress?.next_step?'下次继续 · '+progress.next_step:h.goal),
        node('span',taskStatusText[h.status]),node('time',rows.length+' 条记录'))
      panel.append(card)
    }
    return
  }
  const rows=taskEntries(t.id),progress=rows.find(r=>r.kind==='progress'&&r.occurred_on<=today())
  panel.append(taskBox('line',taskButton('‹ 全部任务',()=>openMobileTask('')),taskButton('任务设置',()=>taskEditor('header',t))),
    taskHero(taskStatusText[t.status]+'   /   '+t.id,t.title,t.goal+(t.target_on?'\n目标日期 · '+t.target_on:'')))
  const point=taskBox('taskPoint',node('small',progress?'当前进度 · '+progress.occurred_on:'还没有进度'),
    node('strong',progress?.title||'记录第一步'),node('p',(progress?.body||'从一个小目标开始。').slice(0,150)))
  if(progress?.next_step)point.append(node('div','下次继续 · '+progress.next_step,'taskNext'))
  panel.append(point)
  const goals=rows.filter(r=>r.kind==='milestone'&&r.milestone_state!=='done'&&r.occurred_on<=today())
    .sort((a,b)=>Number(b.milestone_state==='active')-Number(a.milestone_state==='active')||
        (a.due_on||'z').localeCompare(b.due_on||'z')).slice(0,2)
  for(const m of goals)point.append(taskButton(taskMetadata(m)+'　'+m.title,()=>taskDetail(t,m,-1),'taskJump'))
  const changes=taskTrends(rows)
  if(changes.length){
    const panelChanges=node('details','','taskChanges')
    panelChanges.append(node('summary','能力变化 · '+changes.length+' 组近期记录'),node('small','按相同知识点和能力标签对照'))
    for(const {last,win,days,stale} of changes){
      panelChanges.append(node('strong',[last.knowledge,last.ability].filter(Boolean).join(' · ')),
        taskButton(last.occurred_on+'　'+(last.gap||last.stage).slice(0,80),()=>taskDetail(t,last,-1),'taskJump'))
      if(win)panelChanges.append(taskButton(win.occurred_on+'　独立完成 '+days+' 天'+(stale?' · 已超过 90 天':''),
        ()=>taskDetail(t,win,-1),'taskJump'))
      else panelChanges.append(node('small','卡点待复查'))
    }
    panel.append(panelChanges)
  }
  if(t.status==='active')panel.append(taskBox('line taskActions',...['progress','attempt','material','milestone'].map(k=>
    taskButton('＋ '+taskNames[k],()=>taskEditor(k),k==='progress'?'primary':''))))
  const input=node('input');input.type='search';input.placeholder='搜题目、知识点、做法或资料';input.value=taskQuery
  const list=taskBox('taskItems'),tabs=taskBox('taskTabs')
  function results(){
    clear(list);clear(tabs)
    for(const k of ['','progress','attempt','material','milestone']){
      tabs.append(taskButton(taskNames[k]||'全部',()=>{taskFilter=k;results()},taskFilter===k?'active':''))
    }
    const term=taskQuery.trim().toLowerCase()
    const found=rows.filter(r=>(!taskFilter||taskFilter===r.kind)&&
      (!term||Object.keys(taskFields).some(k=>r[k]?.toLowerCase().includes(term))))
    if(!found.length)list.append(node('p',term?'没有匹配内容':'还没有记录','hint'))
    let offset=0
    function more(){
      const limit=Math.min(offset+24,found.length)
      while(offset<limit){
        const r=found[offset++],index=term?r.body.toLowerCase().indexOf(term):-1
        const start=Math.max(0,index-36)
        const card=taskButton('',()=>taskDetail(t,r,index),'row')
        const badge=r.review==='archive'?'已归档':r.review==='resolved'?'已解决':r.stage||taskNames[r.kind]
        card.append(node('strong',r.title),node('p',(start?'…':'')+r.body.slice(start,start+130)),
          node('span',badge),node('time',r.occurred_on))
        if(taskMetadata(r))card.append(node('p',taskMetadata(r),'taskMeta'))
        list.append(card)
      }
      if(offset<found.length){
        const b=taskButton('查看更多',()=>{b.remove();more()});list.append(b)
      }
    }
    more()
  }
  input.oninput=()=>{taskQuery=input.value;results()}
  panel.append(input,tabs,list);results()
}
function buildTaskHandoff(state,taskId,entryId,day,includeRepeat=false,displayPage=null,includePage=false){
  const live=r=>r.occurred_on&&r.occurred_on<=day&&(!r.valid_until||r.valid_until>=day)&&r.review!=='archive'
  const task=state.rows.find(r=>r.id===taskId&&r.status)
  const rows=state.rows.filter(r=>r.task_id===taskId&&live(r))
  const entry=rows.find(r=>r.id===entryId)
  if(!task||!entry)throw Error('任务记录已变化或过期，请重新预览。')
  const compact=(value,max)=>String(value||'').trim().slice(0,max).replace(/[\uD800-\uDBFF]$/,'')
  const mode=r=>{
    const value=(r.ability||'').trim().replace(/\s+/g,' ')
    return /^(?:(?:明确)?(?:限时|不限时)\s*)?(?:口述(?:作答)?|口试|书面(?:作答)?|笔试)$/.test(value)?value:''
  }
  const order=(a,b)=>b.occurred_on.localeCompare(a.occurred_on)||b.id.localeCompare(a.id)
  const progress=rows.filter(r=>r.kind==='progress'&&r.next_step?.trim()).sort(order)[0]
  const condition=entry.kind==='attempt'?mode(entry):''
  const knowledge=(entry.knowledge||'').trim()
  const repeat=condition&&knowledge&&rows.filter(r=>r.kind==='attempt'&&r.stage==='独立完成'&&
    !r.gap?.trim()&&r.occurred_on>entry.occurred_on&&mode(r)===condition&&r.knowledge?.trim()===knowledge).sort(order)[0]
  const lines=[
    '任务：'+compact(task.title,100),
    '目标：'+compact(task.goal,210),
    progress&&'下次起点：'+compact(progress.next_step,180),
    taskNames[entry.kind]+'：'+compact(entry.title,180)+' · '+entry.occurred_on,
    entry.kind==='attempt'&&'作答条件：'+(condition||'未记录明确方式'),
    taskKinds.includes(entry.stage)&&'作答阶段：'+entry.stage,
    entry.gap?.trim()&&'当时的卡点：'+compact(entry.gap,230),
    includeRepeat&&repeat&&'独立复测：'+repeat.occurred_on+' · '+condition+' · '+compact(repeat.title,100)
  ]
  let text=lines.filter(Boolean).join('\n')
  const pages=entry.kind==='material'?entry.body.split('\f'):[]
  const pageAvailable=Number.isInteger(displayPage)&&Boolean(pages[displayPage]?.trim())
  if(includePage){
    if(!pageAvailable)throw Error('资料页已变化，请重新预览。')
    const source=entry.source?.trim()?'出处：'+compact(entry.source,140)+'\n':''
    const header='\n第 '+(displayPage+1)+' 页节选\n'+source
    text+=header+compact(pages[displayPage],1200-text.length-header.length)
  }
  return {text,stamp:state.stamp,taskId,entryId,displayPage,pageAvailable,pageIndex:includePage?displayPage:null,
    progressId:progress?.id||'',repeatId:includeRepeat&&repeat?repeat.id:'',repeatAvailable:Boolean(repeat)}
}
function taskDirectURL(value){
  try{const u=new URL((value||'').trim());return u.protocol==='https:'&&!u.username&&!u.password&&(!u.port||u.port==='443')}
  catch{return false}
}
function taskDetail(t,r,index){
  const box=el('taskDetail'),opened=taskState.stamp;clear(box)
  const header=taskBox('line',node('h2',r.title),taskButton('关闭',()=>box.close()))
  const body=node('pre'),pageLabel=node('small')
  const pages=r.body.split('\f')
  let page=index>0?r.body.slice(0,index).split('\f').length-1:Math.max(0,pages.findIndex(p=>p.trim()))
  const prev=taskButton('上一页',()=>{page--;show()})
  const next=taskButton('下一页',()=>{page++;show()})
  function show(){
    prev.disabled=!page;next.disabled=page===pages.length-1
    pageLabel.textContent='第 '+(page+1)+' / '+pages.length+' 页'
    body.textContent=pages[page]||'本页无可提取文字'
  }
  show()
  const actions=taskBox('line',taskButton('交给 AI',()=>{
    try{
      if(opened!==taskState.stamp)throw Error('任务记录已变化，请重新打开后预览。')
      const initial=buildTaskHandoff(taskState,t.id,r.id,today(),false,page)
      showAi(initial.text,initial)
    }catch(e){notify(e.message)}
  },'primary'))
  if(r.valid_until&&r.valid_until<today())actions.replaceChildren(node('small','已过期 · 不交给 AI'))
  if(t.status==='active')actions.append(taskButton('编辑',()=>{box.close();if(opened!==taskState.stamp)return notify('记录已同步，请重新打开后编辑');taskEditor(r.kind,r)}))
  box.append(header,node('small',r.occurred_on+' · '+(r.stage||taskNames[r.kind])),actions)
  if(taskMetadata(r))box.append(node('p',taskMetadata(r),'taskMeta'))
  if(pages.length>1)box.append(taskBox('line',prev,pageLabel,next))
  box.append(body)
  for(const k of ['next_step','source','knowledge','ability','method','family','approach','gap'])
    if(r[k])box.append(node('p',taskFields[k]+' · '+r[k]))
  if(r.kind==='material'&&(!r.valid_until||r.valid_until>=today())&&taskDirectURL(r.source)){
    const files=taskBox('taskLocalFiles');
    const message=node('small','原文件按需下载到本机，不占云端文件空间。只支持直接 HTTPS 地址；不自动运行文件。');
    let fetching=false;
    const download=taskButton('下载原文件',()=>fetchMaterial(false));
    const unzip=taskButton('下载并解压 ZIP',()=>fetchMaterial(true));
    unzip.hidden=!/\.zip(?:$|[?#])/i.test(r.source)&&!/\.zip$/i.test(r.title||'');
    async function fetchMaterial(extract){
      if(fetching)return;
      if(opened!==taskState.stamp)return notify('任务已变更，请重新打开资料。');
      fetching=true;download.disabled=unzip.disabled=true;message.textContent=extract?'正在下载并安全解压…':'正在下载…';
      try{
        const result=await run('taskMaterialFetch',{task_id:t.id,id:r.id,stamp:opened,updated_at:r.updated_at,extract});
        if(!box.open||taskState.stamp!==opened)return;
        clear(files);
        for(const f of result.files||[]){
          const row=taskBox('line taskLocalFile',node('span',f.name));
          if(f.openable)row.append(taskButton('打开',async()=>{try{await run('taskMaterialOpen',{token:f.token})}catch(e){notify(e.message)}}));
          row.append(taskButton('另存到手机',async()=>{try{await run('taskMaterialExport',{token:f.token})}catch(e){notify(e.message)}}));
          files.append(row);
        }
        unzip.hidden=!result.can_extract;
        message.textContent=(result.extracted?'已安全解压':'已下载到本地缓存')+(result.truncated?' · 显示前100个文件':'');
      }catch(e){message.textContent=e.message;notify(e.message)}
      finally{fetching=false;download.disabled=unzip.disabled=false}
    }
    box.append(taskBox('line',download,unzip),message,files);
  }
  box.showModal();box.scrollTop=0
}
function taskEditor(kind,old){
  const form=el('taskForm'),fields=el('taskFields'),editingStamp=taskState.stamp
  clear(fields)
  const dialog=el('taskEdit')
  el('taskFormTitle').textContent=(old?'编辑':'新建')+taskNames[kind]
  function input(k,max,area=0,required=false){
    const label=node('label',(k==='title'&&kind==='header'?'任务名称':taskFields[k])+(required?'':'（可选）'))
    const field=node(area?'textarea':'input');field.name=k;field.maxLength=max;field.required=required
    if(area)field.rows=area
    if(['occurred_on','target_on','due_on','valid_until'].includes(k))field.type='date'
    field.value=old?.[k]||(k==='occurred_on'?today():'')
    label.append(field);fields.append(label)
  }
  function choice(k,name,options,value){
    const label=node('label',name),f=node('select');f.name=k
    for(const [key,text] of Object.entries(options))f.add(new Option(text,key))
    f.value=old?.[k]||value;label.append(f);fields.append(label)
  }
  input('title',kind==='header'?100:180,0,true)
  if(kind==='header'){
    input('goal',2000,3,true);input('target_on',10);choice('status','任务状态',taskStatusText,'active')
  }else{
    input('body',kind==='material'?1500000:8000,4,kind!=='material')
    if(kind==='progress')input('next_step',320,2)
    if(kind==='material'){input('source',1000);input('edition',80);input('valid_until',10);fields.append(node('small','仅链接资料可不填正文；版本可附 sha256: 后跟64位校验值。'))}
    if(kind==='milestone'){choice('milestone_state','阶段状态',milestoneStates,'planned');input('due_on',10)}
    if(kind==='attempt'){
      choice('stage','完成情况',Object.fromEntries(taskKinds.map(v=>[v,v])),taskKinds[0])
      input('approach',2000,2);input('gap',2000,2)
      for(const k of ['knowledge','ability','method','family'])input(k,120)
      choice('review','日常检索',{normal:'自动筛选',keep:'长期保留',archive:'归入历史',resolved:'已解决'},'normal')
    }
    input('occurred_on',10,0,true)
  }
  if(old)fields.append(taskButton(kind==='header'?'删除此任务及全部内容':'删除此记录',async()=>{
    if(!confirm('确定删除吗？联网同步后，其余设备也会移除这份内容。'))return
    try{
      const ack=await run('taskRemove',{stamp:editingStamp,id:old.id})
      if(!ack.ok)throw Error('任务有新改动，请刷新后重试。')
      dialog.close();await refreshTasks();dispatchEvent(new Event('shiyi-write'));notify('已从手机移除')
    }catch(e){notify(e.message)}
  },'danger'))
  form.onsubmit=async event=>{
    event.preventDefault()
    const b=el('taskSave');b.disabled=true
    try{
      const id=Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('')
      const item=old?{...old}:kind==='header'?{id:'T'+id.slice(0,12).toUpperCase()}:{id,kind,task_id:taskOpenId}
      for(const [key,value] of new FormData(form)){
        const v=key==='body'&&kind==='material'?value.replace(/^[ \t\n\r]+|[ \t\n\r]+$/g,''):value.trim()
        if(v)item[key]=v;else delete item[key]
      }
      if(kind==='material'&&!item.body?.trim()){
        if(!taskDirectURL(item.source))throw Error('请填写正文或直接 HTTPS 下载链接。');
        item.body='远程资料引用：使用时按需下载原文件。';
      }
      if(!item.title||!(kind==='header'?item.goal:item.body?.trim()))throw Error('请补全标题和内容')
      if(item.stage==='看过答案'&&item.method&&!old?.method)throw Error('仅看过答案时请将本人实际方法留空')
      item.updated_at=new Date().toISOString()
      window.validateTaskRow(item)
      const ack=await run('taskSave',{stamp:editingStamp,item})
      if(!ack.ok)throw Error('记录有更新，请先复制改动，关闭后重新编辑。')
      el('taskEdit').close()
      taskOpenId=kind==='header'?item.id:item.task_id
      taskFilter='';taskQuery=''
      await refreshTasks()
      el('taskStatus').textContent='已保存在手机 · 云同步需在连接中开启'
      dispatchEvent(new Event('shiyi-write'))
      notify('已保存在手机')
    }catch(e){notify(e.message)}finally{b.disabled=false}
  }
  el('taskEdit').showModal();el('taskEdit').scrollTop=0
}
for(const id of ['taskDetail','taskEdit'])el(id).addEventListener('close',()=>{if(mode==='tasks')renderTasks()})
