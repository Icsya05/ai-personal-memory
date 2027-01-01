'use strict';
let taskOpenId='',taskFilter='',taskQuery='',taskStamp=0,taskState={rows:[]},taskMemoryTarget=null
const taskNames={link:'关联记忆',milestone:'里程碑',header:'长任务',progress:'旧版进度',attempt:'旧版尝试',material:'资料'}
const taskStatusText={active:'进行中',paused:'已暂停',done:'已完成'}
const milestoneStates={planned:'待开始',active:'进行中',done:'已完成'}
const taskFields={completion_evidence:'完成依据（标记完成时填写）',edition:'资料版本 / sha256:校验值',valid_until:'有效至（含当天）',due_on:'计划完成日期',title:'标题',goal:'目标与约束',target_on:'目标日期',body:'内容',source:'出处或直接下载链接',next_step:'下一步',
  knowledge:'知识点',method:'实际方法',family:'同型题',ability:'能力',gap:'遇到的困难',approach:'我当时怎么做的',occurred_on:'日期'}
const taskKinds=['过程记录','独立完成','提示后完成','仍有疑问','看过答案']
const taskFileMarker='【拾忆资料文件 v1】'
const taskFileRecord=row=>row?.kind==='material'&&row.body===taskFileMarker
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
    data.rows=data.rows.concat(data.links||[])
    const linked=data.rows.some(r=>r.kind==='link')
    const memories=linked?(await run('list')).memories:[]
    if(turn!==taskStamp||mode!=='tasks')return
    taskState={...data,memories:new Map(memories.filter(m=>linkableMemory(m)||(m.subject==='self'&&m.task_inactive)).map(m=>[m.id,m]))}
    if(!el('taskEdit').open&&!el('taskDetail').open)renderTasks()
  }catch(err){notify(err.message)}
}
function taskHero(kicker,title,description){
  const hero=taskBox('sky taskSky',node('div','','sun'),node('i'),node('i'),node('i'),
    taskBox('heading',node('small',kicker),node('h1',title),node('p',description)))
  return hero
}
function linkableMemory(m){
  return m.subject==='self'&&!m.deleted&&!m.superseded&&!m.shadowed&&!m.task_inactive&&m.occurred_on<=today()&&
    (!m.valid_until||m.valid_until>=today())
}
function taskEntries(id){
  const entries=[]
  for(const r of taskState.rows){
    if(r.task_id!==id)continue
    if(r.kind!=='link'){entries.push(r);continue}
    const memory=taskState.memories?.get(r.ref_id)
    if(memory&&(linkableMemory(memory)||memory.task_inactive))entries.push({...r,task_retention:memory.task_retention,task_inactive:memory.task_inactive,title:memory.topic,body:memory.text,
      method:memory.method,occurred_on:memory.occurred_on})
  }
  return entries.sort((a,b)=>
    b.occurred_on.localeCompare(a.occurred_on)||b.updated_at.localeCompare(a.updated_at))
}
function taskNewMemory(task){
  taskMemoryTarget={id:task.id,title:task.title}
  edit()
  el('topic').value=task.title
  el('editTitle').textContent='记录并关联记忆'
}
el('edit').addEventListener('close',()=>{taskMemoryTarget=null})
async function mobileLinkDialog(task,edge){
  const stamp=taskState.stamp,box=el('taskDetail')
  try{
    const allMemories=(await run('list')).memories
    const memories=allMemories.filter(m=>linkableMemory(m)||(m.subject==='self'&&m.task_inactive&&!m.superseded&&!m.shadowed&&(!m.valid_until||m.valid_until>=today())))
    if(mode!=='tasks'||taskOpenId!==task.id||taskState.stamp!==stamp)return
    clear(box)
    const close=taskButton('关闭',()=>box.close())
    async function save(action,payload){
      try{
        const result=await run(action,payload)
        if(!result.ok){
          box.close()
          await refreshTasks()
          return notify('任务已改变，请重新选择')
        }
        box.close()
        taskQuery='';taskFilter='link'
        await refreshTasks()
        dispatchEvent(new Event('shiyi-write'))
      }catch(error){notify(error.message)}
    }
    if(edge){
      const memory=allMemories.find(m=>m.id===edge.ref_id&&m.subject==='self')
      if(!memory){await refreshTasks();return notify('记忆已改变，请重新打开')}
      box.append(taskBox('line',node('strong',memory.topic),close),node('small','关联记忆 · '+memory.occurred_on),
        node('p',memory.text),node('small',memory.task_inactive?'任务结束，已失效':memory.task_retention==='task_only'?'仅任务期间有效':'长期保留'),
        taskButton(memory.task_retention==='task_only'?'改为长期保留':'仅任务期间有效',async()=>{
          try{
            const retention=memory.task_retention==='task_only'?'durable':'task_only'
            if(retention==='task_only'&&!confirm('全部关联任务结束后退出当前检索，原文保留。继续？'))return
            await run('taskRetention',{memory_id:memory.id,memory_version:memory.version,retention})
            box.close();await refreshTasks();dispatchEvent(new Event('shiyi-write'))
          }catch(e){notify(e.message)}
        }),taskButton('取消关联',()=>save('taskRemove',{stamp,id:edge.id})))
    }else{
      const existing=new Set(taskState.rows.filter(r=>r.task_id===task.id&&r.kind==='link').map(r=>r.ref_id))
      const input=node('input'),items=node('div')
      input.type='search';input.placeholder='搜索当前本人记忆'
      function search(){
        const term=input.value.trim().toLowerCase()
        clear(items)
        const found=memories.filter(m=>!existing.has(m.id)&&[m.topic,m.text,m.method].some(x=>x?.toLowerCase().includes(term)))
        if(!found.length)items.append(node('p','没有可关联的记忆'))
        for(const m of found.slice(0,40)){
          const pick=taskButton('',()=>save('taskAttach',{task_id:task.id,expected_stamp:stamp,
            ref_id:m.id,ref_version:m.version}),'row')
          pick.append(node('strong',(m.task_inactive?'[已失效] ':'')+m.topic),node('p',m.text),node('time',m.occurred_on))
          items.append(pick)
        }
        if(found.length>40)items.append(node('small','显示前 40 条，请缩小搜索范围'))
      }
      input.oninput=search
      box.append(taskBox('line',node('strong','选择记忆进行关联'),close),input,items)
      search()
    }
    box.addEventListener('close',()=>{if(taskState.stamp!==stamp)refreshTasks()},{once:true})
    box.showModal()
  }catch(error){notify(error.message)}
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
function taskCompletionEvidence(body){
  if(typeof body==='string')body=mobileStageParts(body).text;
  if(typeof body!=='string'||body.startsWith('【AI 建议】\n'))return false;
  const parts=body.split(/\n\n(?:【完成依据】\n|完成或状态变更依据：)/);
  return parts.length>1&&!!parts[0].trim()&&!!parts[parts.length-1].trim();
}
function mobileStageParts(body=''){
  const m=body.match(/^【所属阶段：([0-9a-f]{32})】\n/);
  return {parent:m?.[1]||null,text:m?body.slice(m[0].length):body};
}
function actualTaskMilestones(rows){
  const day=today();
  return rows.filter(r=>r.kind==='milestone'&&r.occurred_on<=day&&!mobileStageParts(r.body).text.startsWith('【AI 建议】\n'));
}
function mobileTaskProgress(rows){
  const phases=actualTaskMilestones(rows).filter(r=>!mobileStageParts(r.body).parent);
  const done=phases.filter(r=>r.milestone_state==='done');
  const all=actualTaskMilestones(rows);
  const confirmed=done.filter(r=>taskCompletionEvidence(r.body)&&all.filter(c=>mobileStageParts(c.body).parent===r.id)
    .every(c=>c.milestone_state==='done'&&taskCompletionEvidence(c.body))).length,total=phases.length;
  const box=taskBox('taskProgressEvidence');
  if(!total){box.append(node('small','未设置里程碑'));return box}
  const percent=Math.round(confirmed*100/total),bar=document.createElement('progress');
  bar.max=100;bar.value=percent;bar.setAttribute('aria-label','已确认里程碑完成比例');
  box.append(taskBox('line',node('strong',confirmed+'/'+total+' 已确认完成'),node('span',percent+'%')),bar);
  if(done.length>confirmed)box.append(node('small',(done.length-confirmed)+' 项旧完成记录待核实'));
  return box;
}
function renderTasks(){
  const panel=el('taskScreen')
  const headers=taskState.rows.filter(r=>r.status)
  const t=headers.find(r=>r.id===taskOpenId)
  clear(panel)
  if(!t){
    taskOpenId=''
    panel.append(taskHero('TASKS   /   我的空间','长任务','目标、里程碑与实际进度。'),
      taskBox('line',node('strong','我的任务 · '+headers.length),taskButton('＋ 新建任务',()=>taskEditor('header'),'primary')))
    if(!headers.length)panel.append(node('p','在这里新建任务，或在两台设备的「账号与同步」中开启长任务同步。','hint'))
    for(const h of headers.sort((a,b)=>b.updated_at.localeCompare(a.updated_at))){
      const rows=taskEntries(h.id),progress=rows.find(r=>r.kind==='progress'&&r.occurred_on<=today())
      const card=taskButton('',()=>openMobileTask(h.id),'row')
      card.append(node('strong',h.title),node('p',progress?.next_step?'下一步 · '+progress.next_step:h.goal),
        mobileTaskProgress(rows),node('span',taskStatusText[h.status]),node('time',rows.length+' 条记录'))
      panel.append(card)
    }
    return
  }
  const rows=taskEntries(t.id),progress=rows.find(r=>r.kind==='progress'&&r.occurred_on<=today())
  panel.append(taskBox('line',taskButton('‹ 全部任务',()=>openMobileTask('')),taskButton('任务设置',()=>taskEditor('header',t))),
    taskHero(taskStatusText[t.status]+'   /   '+t.id,t.title,t.goal+(t.target_on?'\n目标日期 · '+t.target_on:'')))
  panel.append(mobileTaskProgress(rows),taskButton('资料目录',()=>taskFolderDialog(t)));
  const point=taskBox('taskPoint',node('small',progress?'当前进度 · '+progress.occurred_on:'还没有进度'),
    node('strong',progress?.title||'记录第一步'),node('p',(progress?.body||'从一个小目标开始。').slice(0,150)))
  if(progress?.next_step)point.append(node('div','下一步 · '+progress.next_step,'taskNext'))
  panel.append(point)
  const goals=actualTaskMilestones(rows).filter(r=>r.milestone_state!=='done')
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
  if(t.status==='active')panel.append(taskBox('line taskActions',
    taskButton('＋ 记录并关联记忆',()=>taskNewMemory(t),'primary'),
    ...['material','milestone'].map(k=>taskButton('＋ '+taskNames[k],()=>taskEditor(k)))))
  if(t.status==='active')panel.append(taskButton('关联已有记忆',()=>mobileLinkDialog(t)))
  const input=node('input');input.type='search';input.placeholder='搜任务内容或关联记忆';input.value=taskQuery
  const list=taskBox('taskItems'),tabs=taskBox('taskTabs')
  function results(){
    clear(list);clear(tabs)
    for(const k of ['','link','progress','attempt','material','milestone']){
      tabs.append(taskButton(taskNames[k]||'全部',()=>{taskFilter=k;results()},taskFilter===k?'active':''))
    }
    const term=taskQuery.trim().toLowerCase()
    const found=rows.filter(r=>(term||r.kind!=='milestone'||!mobileStageParts(r.body).parent)&&(!taskFilter||taskFilter===r.kind)&&
      (!term||Object.keys(taskFields).some(k=>r[k]?.toLowerCase().includes(term))))
    if(!found.length)list.append(node('p',term?'没有匹配内容':'还没有记录','hint'))
    let offset=0
    function more(){
      const limit=Math.min(offset+24,found.length)
      while(offset<limit){
        const r=found[offset++],index=term?r.body.toLowerCase().indexOf(term):-1
        const start=Math.max(0,index-36)
        const card=taskButton('',()=>r.kind==='link'?mobileLinkDialog(t,r):taskDetail(t,r,index),'row')
        const badge=r.review==='archive'?'已归档':r.review==='resolved'?'已解决':r.stage||taskNames[r.kind]
        card.append(node('strong',r.title),node('p',taskFileRecord(r)?'已登记文件':(start?'…':'')+r.body.slice(start,start+130)),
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
function taskFolderDialog(task,entry){
  const dialog=el('taskDetail');
  clear(dialog);
  const fileQuery=node('input');fileQuery.type='search';fileQuery.placeholder='按文件名查找';fileQuery.maxLength=120;
  fileQuery.value=entry?.title||'';
  const actions=taskBox('line'),items=taskBox('taskLocalFiles'),hint=node('p','','hint');
  let sequence=0;
  const inView=()=>dialog.open&&items.isConnected&&taskOpenId===task.id&&mode==='tasks';
  async function show(offset=0){
    const turn=++sequence;
    try{
      const result=await run('taskFolderList',{task_id:task.id,query:fileQuery.value,offset});
      if(!inView()||turn!==sequence)return;
      const reference={task_id:task.id,stamp:result.stamp};
      async function bind(op,question){
        if(question&&!confirm(question))return;
        try{
          await run(op,reference);
          if(op!=='taskFolderChoose')await show();
        }catch(e){notify(e.message)}
      }
      actions.replaceChildren(taskButton('选系统目录',()=>bind('taskFolderChoose')),
        taskButton('使用应用目录',()=>bind('taskFolderUseManaged','改用本任务的应用目录？原目录中的文件保留。')));
      if(result.folder!=='unbound')actions.append(taskButton('解除绑定',()=>bind('taskFolderUnbind','解除本机目录授权？原文件保留。')));
      if(task.status==='active')actions.append(taskButton('登记文件',()=>{
        dialog.close();taskEditor('material',undefined,true)
      }));
      hint.textContent=result.folder==='managed'?'已使用应用目录，可以按文件下载补齐。':
        result.folder==='saf'
          ?(result.folder_available?'已绑定系统目录。下载先校验到缓存，再可手动分享副本。':'系统目录不可用，请重新授权。')
          :'请选择任务专用目录。目录授权和原件不随任务同步。';
      items.replaceChildren();
      for(const row of result.files){
        const local={present:'本机已有',missing:'本机缺少',unbound:'未绑定目录',unavailable:'目录不可用',
          duplicate:'清单有同名登记',duplicate_or_unavailable:'同名或无法读取',too_large:'超过本机正文读取上限'};
        const details=taskBox('taskLocalFile',node('strong',row.title),node('small',local[row.local_status]||'状态未知'));
        if(!row.reader_supported)details.append(node('small','PDF 请用阅读器查看'));
        if(task.status==='active'){
          const old=taskState.rows.find(r=>r.id===row.id);
          if(old)details.append(taskButton('编辑登记',()=>{dialog.close();taskEditor('material',old,true)}));
        }
        if(row.source&&row.local_status==='missing'&&result.folder_available){
          const button=taskButton('校验并下载',async()=>{
            if(!confirm('下载这一个文件？最多 256 MiB，会使用网络和本机空间。'))return;
            button.disabled=true;
            try{
              const restored=await run('taskFolderDownload',{...reference,id:row.id,version:row.version});
              if(!inView()||turn!==sequence)return;
              if(restored.status==='manual'){
                details.append(node('small','已校验并保存在缓存。请自行把副本放进系统目录。'),
                  taskButton('分享缓存副本',async()=>{
                    try{
                      const shared=await run('taskFolderShare',{...reference,id:row.id,version:row.version});
                      if(shared.status==='existing')await show(offset);
                    }catch(e){notify(e.message)}
                  }));
                button.remove();
              }else await show(offset);
            }catch(e){notify(e.message)}
            finally{button.disabled=false}
          });
          details.append(button);
        }
        items.append(details);
      }
      if(!result.files.length)items.append(node('small','没有可用的文件登记。'));
      if(offset>0)items.append(taskButton('上一页',()=>show(Math.max(0,offset-12))));
      if(result.next_offset!==null)items.append(taskButton('下一页',()=>show(result.next_offset)));
    }catch(e){if(inView()&&turn===sequence){items.replaceChildren();hint.textContent=e.message}}
  }
  const reload=()=>show();
  addEventListener('shiyi-task-folder',reload);
  dialog.addEventListener('close',()=>removeEventListener('shiyi-task-folder',reload),{once:true});
  fileQuery.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)show()};
  dialog.append(taskBox('line',node('h2','资料目录'),taskButton('关闭',()=>dialog.close())),
    hint,actions,taskBox('line',fileQuery,taskButton('查找',()=>show())),items);
  dialog.showModal();dialog.scrollTop=0;show();
}
function taskDetail(t,r,index){
  if(taskFileRecord(r)){
    if(r.valid_until&&r.valid_until<today()&&t.status==='active')return taskEditor('material',r,true);
    return taskFolderDialog(t,r);
  }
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
  if(r.kind==='milestone'){
    const relation=mobileStageParts(r.body);body.textContent=relation.text;
    if(!relation.parent){
      const children=actualTaskMilestones(taskEntries(t.id)).filter(c=>mobileStageParts(c.body).parent===r.id);
      const confirmed=children.filter(c=>c.milestone_state==='done'&&taskCompletionEvidence(c.body)).length;
      const nested=taskBox('taskProgressEvidence',node('strong','小进度 · '+confirmed+' / '+children.length+' 有据完成'));
      if(children.length){const bar=document.createElement('progress');bar.max=100;bar.value=Math.round(confirmed*100/children.length);nested.append(bar);}
      for(const child of children)nested.append(taskButton(child.title+' · '+milestoneStates[child.milestone_state],()=>{
        box.close();taskDetail(t,child,-1);
      }));
      if(t.status==='active'&&r.milestone_state!=='done')nested.append(taskButton('＋ 添加小进度',()=>{
        box.close();taskEditor('milestone',undefined,false,r);
      }));
      box.append(nested);
    }
  }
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
function taskEditor(kind,old,fileRegistration=false,parent=null){
  const form=el('taskForm'),fields=el('taskFields'),editingStamp=taskState.stamp
  clear(fields)
  const dialog=el('taskEdit')
  el('taskFormTitle').textContent=fileRegistration?(old?'编辑文件登记':'登记资料文件'):(old?'编辑':'新建')+taskNames[kind]
  function input(k,max,area=0,required=false){
    const name=k==='title'?(kind==='header'?'任务名称':fileRegistration?'文件名（含扩展名）':taskFields[k]):taskFields[k];
    const label=node('label',name+(required?'':'（可选）'))
    const field=node(area?'textarea':'input');field.name=k;field.maxLength=max;field.required=required
    if(area)field.rows=area
    if(['occurred_on','target_on','due_on','valid_until'].includes(k))field.type='date'
    field.value=k==='body'&&kind==='milestone'?mobileStageParts(old?.body||'').text:(old?.[k]||(k==='occurred_on'?today():''))
    label.append(field);fields.append(label)
  }
  function choice(k,name,options,value){
    const label=node('label',name),f=node('select');f.name=k
    for(const [key,text] of Object.entries(options))f.add(new Option(text,key))
    f.value=old?.[k]||value;label.append(f);fields.append(label)
  }
  input('title',kind==='header'?100:fileRegistration?120:180,0,true)
  if(kind==='header'){
    input('goal',2000,3,true);input('target_on',10);choice('status','任务状态',taskStatusText,'active')
  }else{
    if(!fileRegistration)input('body',kind==='material'?1500000:8000,4,kind!=='material')
    if(kind==='progress')input('next_step',320,2)
    if(kind==='material'){input('source',1000);input('edition',80);input('valid_until',10);fields.append(node('small',fileRegistration?'登记第一层文件名。可填直接 HTTPS 地址和 sha256: 校验值，原件留在本机。':'仅链接资料可不填正文；版本可附 sha256: 后跟64位校验值。'))}
    if(kind==='milestone'&&parent)fields.append(node('small','所属大阶段 · '+parent.title));
    if(kind==='milestone'){choice('milestone_state','阶段状态',milestoneStates,'planned');input('due_on',10);input('completion_evidence',2000,2)}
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
      const completion=(new FormData(form).get('completion_evidence')||'').trim();
      for(const [key,value] of new FormData(form)){
        if(key==='completion_evidence')continue;
        const v=key==='body'&&kind==='material'?value.replace(/^[ \t\n\r]+|[ \t\n\r]+$/g,''):value.trim()
        if(v)item[key]=v;else delete item[key]
      }
      if(kind==='milestone'&&parent)item.body='【所属阶段：'+parent.id+'】\n'+(item.body||'');
      else if(kind==='milestone'&&old){const prior=mobileStageParts(old.body);if(prior.parent)item.body='【所属阶段：'+prior.parent+'】\n'+(item.body||'');}
      if(kind==='milestone'&&item.milestone_state==='done'){
        if(old?.milestone_state!=='done'&&!completion)throw Error('请填写实际完成依据');
        if(completion)item.body=(item.body||'')+'\n\n【完成依据】\n'+completion;
      }
      if(fileRegistration)item.body=taskFileMarker;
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
