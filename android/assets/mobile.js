'use strict';
const el=id=>document.getElementById(id);
const types={preference:'偏好',experience:'经历',skill:'能力',goal:'目标',time:'时间',constraint:'约束',decision:'决定',exercise:'题目',background:'背景',task:'任务',unclassified:'未分类'};
const waiting=new Map();
let showingHistory=false, serial=0,mode='local',records=[],filter='',editing,role='',connection,stamp=0,tip;
function notify(s){
  const box=el('message');
  (document.querySelector('dialog[open]:not(#updateNotice):last-of-type')||document.querySelector('dialog[open]:not(#updateNotice)')||document.body).append(box);
  box.textContent=s;box.hidden=false;clearTimeout(tip);tip=setTimeout(()=>box.hidden=true,3500);
}
function run(action,args={}){
  return new Promise((ok,no)=>{
    const id=++serial,body=JSON.stringify(args);waiting.set(id,{ok,no,action});
    try{
      if(body.length<=48000||!Handset.sendPiece)Handset.send(id,action,body);
      else for(let at=0;at<body.length;){
        let end=Math.min(at+48000,body.length);
        if(end<body.length&&/[\uD800-\uDBFF]/.test(body[end-1]))end--;
        Handset.sendPiece(id,action,body.slice(at,end),at===0,end===body.length);at=end;
      }
    }catch(e){waiting.delete(id);no(e)}
  });
}
function receivePart(id,s,last){
  const p=waiting.get(id);if(!p)return;
  if(!p.parts)p.parts=[];
  p.parts.push(s);
  if(last)receive(id,p.parts.join(''),false);
}
function receive(id,s,error){
  const p=waiting.get(id);if(!p)return;waiting.delete(id);
  if(!error&&['save','delete'].includes(p.action))dispatchEvent(new Event('shiyi-write'));
  if(error)p.no(Error(s));else p.ok(JSON.parse(s));
}
function press(id,fn){
  el(id).onclick=async()=>{
    el(id).disabled=true;
    try{await fn()}catch(e){notify(e.message)}finally{el(id).disabled=false}
  };
}
function node(tag,value,cls=''){const n=document.createElement(tag);n.textContent=value;n.className=cls;return n}
function clear(n){while(n.firstChild)n.removeChild(n.firstChild)}
function clearVault(){
  el('vaultPassword').value=el('vaultRepeat').value='';
}
function chooseBackup(exporting,kind='memory'){
  const password=el('vaultPassword').value;
  if([...password.trim()].length<10)throw Error('请输入至少 10 个字符的密码。');
  if(exporting&&password!==el('vaultRepeat').value)throw Error('两次输入的密码不一致。');
  if(kind==='memory'&&!exporting&&connection)throw Error('恢复前请先停止本机 MCP。');
  clearVault();
  if(kind==='reference')Handset.referenceArchive(exporting,password);else if(kind==='task')Handset.taskArchive(exporting,password);else Handset.archive(exporting,password);
}
press('exportTasks',()=>chooseBackup(true,'task'));
press('importTasks',()=>chooseBackup(false,'task'));
press('exportReferences',()=>chooseBackup(true,'reference'));
press('importReferences',()=>chooseBackup(false,'reference'));
press('exportVault',()=>chooseBackup(true));
press('importVault',()=>chooseBackup(false));
press('previousVault',()=>Handset.previous());
function tab(next){
  clearVault();
  mode=next;showingHistory=false;filter='';el('query').value='';
  document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('active',next===b.dataset.tab));
  el('library').hidden=mode==='settings'||mode==='tasks';
  el('connections').hidden=mode!=='settings';el('tasks').hidden=mode!=='tasks';
  if(mode==='tasks'){stamp++;el('status').textContent='长任务';refreshTasks();return}
  el('heading').textContent=mode==='local'?'手机记忆':'电脑记忆';
  el('status').textContent=mode==='local'?'保存在手机':mode==='pc'?'电脑实时读取':'连接管理';
  records=[];render();reloadRows();
}
async function reloadRows(){
  const turn=++stamp;
  if(mode==='settings'||mode==='tasks')return;
  if(mode==='pc'&&!role){render();return}
  try{
    const q=el('query').value.trim();
    const d=await run(mode==='local'?'list':q?'remoteSearch':'remoteList',{query:q});
    if(turn!==stamp)return;
    records=d.memories||d.evidence||[];
    render();
  }catch(e){if(turn===stamp){records=[];render();notify(e.message)}}
}
function render(){
  const q=el('query').value.toLowerCase().trim();
  const historical=m=>!!(m.shadowed||m.superseded||m.task_inactive||(m.valid_until&&m.valid_until<today()));
  const hasHistory=records.some(historical);
  if(!hasHistory)showingHistory=false;
  el('history').hidden=!hasHistory;
  el('history').textContent=showingHistory?'返回当前记忆':'查看历史';
  const visible=records.filter(m=>historical(m)===showingHistory&&(!filter||m.kind===filter)&&(mode==='pc'||(m.topic+' '+m.text+' '+(m.method||'')).toLowerCase().includes(q)));
  el('count').textContent=visible.length+' 条记录';
  el('new').hidden=showingHistory||(mode==='pc'&&role!=='writer');
  const filters=el('filters'),list=el('rows');clear(filters);clear(list);
  ['',...new Set(records.map(m=>m.kind))].forEach(k=>{
    const b=node('button',types[k]||'全部',k===filter?'active':'');
    b.onclick=()=>{filter=k;render()};filters.appendChild(b);
  });
  if(!visible.length){
    const msg=mode==='pc'&&!role?'请到「连接」扫码或粘贴电脑配对码。':q?'没有匹配的记忆':'这里还没有记录。';
    list.appendChild(node('p',msg,'hint'));
  }
  visible.forEach(m=>{
    const b=node('button','','row');
    b.append(node('strong',(historical(m)?'历史 · ':'')+m.topic),node('p',m.text),node('span',types[m.kind]||'记忆'),node('time',m.occurred_on));
    b.onclick=()=>edit(m);list.appendChild(b);
  });
}
function today(){const d=new Date();return new Date(+d-d.getTimezoneOffset()*60000).toISOString().slice(0,10)}
function edit(m){
  const fresh=!m;editing=m||{kind:filter||'unclassified',occurred_on:today(),source_id:'phone-'+Date.now()};
  const locked=mode==='pc'&&!fresh;
  el('editTitle').textContent=fresh?'新建记忆':locked?'电脑记忆':'编辑记忆';
  for(const [id,k] of Object.entries({topic:'topic',text:'text',method:'method',kind:'kind',date:'occurred_on',until:'valid_until'})){
    el(id).value=editing[k]||'';el(id).disabled=locked;
  }
  el('fact').value=editing.fact_key||'';el('fact').disabled=locked;
  showFact();
  el('share').checked=!!editing.share;
  el('shareLine').hidden=mode==='pc';el('delete').hidden=fresh||locked;
  el('save').hidden=locked;el('ask').hidden=fresh;
  el('noteInfo').textContent=mode==='local'?'开启云同步后，本人记录也会同步到同账号设备。分享给 MCP 后，已启用的本机客户端可检索这条记录。':locked?'请在电脑端修改或删除。':'保存到电脑的当前连接，默认记录本人经历。';
  el('taskBacklinks')?.remove();
  if(mode==='local'&&m&&linkableMemory(m)){
    const links=node('div','','line');
    links.id='taskBacklinks';
    el('noteInfo').after(links);
    run('cloudTasks').then(state=>{
      if(!links.isConnected||editing!==m||mode!=='local')return;
      const ids=new Set((state.links||state.rows).filter(r=>r.kind==='link'&&r.ref_id===m.id).map(r=>r.task_id));
      for(const task of state.rows.filter(r=>r.status&&ids.has(r.id))){
        links.append(taskButton('所属长任务 · '+task.title,()=>{
          if(!confirm('关闭记忆编辑并查看长任务？尚未保存的修改会丢失。'))return;
          el('edit').close();taskOpenId=task.id;taskFilter='link';taskQuery='';tab('tasks');
        }));
      }
    }).catch(error=>notify(error.message));
  }
  el('edit').showModal();
}
function showFact(){
  const pref=el('kind').value==='preference';
  el('factHint').textContent=pref?'同一偏好沿用相同标签，临时变化请填写有效期。':'同一目标可沿用 profile.target。练习和基础按知识点共用标签，例如 skill.dp。';
  el('fact').placeholder=pref?'例如 drink.coffee':'例如 profile.target 或 skill.dp';
}
el('kind').onchange=showFact;
press('history',()=>{showingHistory=!showingHistory;filter='';render()});
function payload(){
  const o={topic:el('topic').value.trim(),text:el('text').value.trim(),kind:el('kind').value,occurred_on:el('date').value,subject:'self'};
  if(!o.topic||!o.text||!o.occurred_on)throw Error('请填好主题、内容和日期');
  const method=el('method').value.trim();
  if(method&&(method!==editing.method||o.text===editing.text))o.method=method;
  else if(editing.id&&mode==='local')o.method='';
  if(el('until').value)o.valid_until=el('until').value;
  if(el('fact').value.trim())o.fact_key=el('fact').value.trim();
  return o;
}
for(const [k,name] of Object.entries(types))el('kind').add(new Option(name,k));
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>tab(b.dataset.tab));
document.querySelectorAll('.close').forEach(b=>b.onclick=()=>b.closest('dialog').close());
function backPage(){
  if(typeof window.closeReferenceLibrary==='function'&&window.closeReferenceLibrary())return true;
  if(el("cloudPanel")?.open){el("cloudPanel").close();return true}
  for(const k of ['ai','taskEdit','taskDetail','edit'])if(el(k).open){el(k).close();return true}
  if(mode==='tasks'&&taskOpenId){openMobileTask('');return true}
  if(mode!=='local'){tab('local');return true}
  return false;
}
press('new',()=>edit());
press('search',reloadRows);el('query').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)reloadRows()};
el('query').oninput=()=>{filter='';if(mode==='local')render();else if(!el('query').value)reloadRows()};
press('save',async()=>{
  const o=payload();
  let saved;
  if(mode==='pc'){o.source_id=editing.source_id;saved=await run('remoteSave',o)}
  else{if(editing.id){o.id=editing.id;o.version=editing.version}o.share=el('share').checked;saved=await run('save',o)}
  const target=typeof taskMemoryTarget!=='undefined'?taskMemoryTarget:null
  if(target&&mode==='tasks'&&saved.id){
    // The ordinary record is already saved. Never retry creation if linking fails.
    let linked=false
    try{
      const state=await run('cloudTasks'),memory=(await run('list')).memories.find(m=>m.id===saved.id)
      const task=state.rows.find(r=>r.id===target.id&&!r.task_id&&r.status==='active')
      if(!memory||!task)throw Error('任务或记忆已变更')
      const receipt=await run('taskAttach',{task_id:target.id,expected_stamp:state.stamp,ref_id:memory.id,ref_version:memory.version})
      linked=!!receipt.ok
    }catch{}
    el('edit').close();await refreshTasks();dispatchEvent(new Event('shiyi-write'))
    notify(linked?'记忆已保存并关联':'记忆已保存，关联未完成；请在任务中选择关联已有记忆')
    return
  }
  el('edit').close();tab(mode);notify(saved.superseded?'已存入历史，已有较新的偏好':'已保存');
});
press('delete',async()=>{
  if(!confirm('确认永久删除这条记录？'))return;
  await run('delete',{id:editing.id,version:editing.version});el('edit').close();tab(mode);
});
press('scan',()=>Handset.scan());
function scanned(code){el('pair').value=code;el('pairBtn').click()}
function stopped(){
  connection=null;el('server').hidden=true;el('start').hidden=false;
  el('scope').disabled=el('write').disabled=false;
  el('taskAccess').disabled=el('referenceAccess').disabled=el('scope').value==='pc';
}
press('pairBtn',async()=>{
  const result=await run('pair',{code:el('pair').value.trim()});
  role=result.role;el('pair').value='';el('disconnect').hidden=false;stopped();tab('pc');
});
press('disconnect',async()=>{await run('disconnect');role='';stopped();el('disconnect').hidden=true;notify('已断开本机连接，电脑端可撤销配对码。')});
el('scope').onchange=()=>{el('taskAccess').disabled=el('referenceAccess').disabled=el('scope').value==='pc'};
press('start',async()=>{
  const desktop=el('scope').value==='pc';
  connection=await run('start',{desktop,write:el('write').checked,all_self:el('scope').value==='local_all',tasks:!desktop&&el('taskAccess').checked,references:!desktop&&el('referenceAccess').checked});
  el('url').textContent='http://127.0.0.1:'+connection.port+'/mcp';
  el('start').hidden=true;el('server').hidden=false;el('scope').disabled=el('write').disabled=el('taskAccess').disabled=el('referenceAccess').disabled=true;
});
function copy(value){Handset.copy(value);notify('已复制')}
mountMemoryRules(el('memoryRules'),copy,notify);
press('copyToken',()=>copy('Bearer '+connection.token));
press('copyUrl',()=>copy(el('url').textContent));
press('stop',async()=>{await run('stop');stopped()});
let taskAiPreview=null
function showAi(context,task=null){
  taskAiPreview=task
  el('context').value=context
  el('question').value='';el('answer').textContent=''
  el('taskAiRepeat').hidden=!task?.repeatAvailable
  el('includeRepeat').checked=false
  el('taskAiPage').hidden=!task?.pageAvailable
  el('includePage').checked=false
  el('ai').showModal()
}
press('ask',()=>showAi(editing.topic+'\n'+editing.text))
function updateTaskPreview(){
  const previous=taskAiPreview
  try{
    if(!previous||el('context').value!==previous.text)
      throw Error('预览已编辑。需要切换附加内容时，请重新打开预览。')
    if(previous.stamp!==taskState.stamp)throw Error('任务记录已变化，请重新预览。')
    taskAiPreview=buildTaskHandoff(taskState,previous.taskId,previous.entryId,today(),
      el('includeRepeat').checked,previous.displayPage,el('includePage').checked)
    el('context').value=taskAiPreview.text
  }catch(e){
    el('includeRepeat').checked=Boolean(previous?.repeatId)
    el('includePage').checked=previous?.pageIndex!=null
    notify(e.message)
  }
}
el('includeRepeat').onchange=updateTaskPreview
el('includePage').onchange=updateTaskPreview
el('ai').onclose=()=>{taskAiPreview=null;el('key').value='';el('answer').textContent=''}
el('provider').onchange=()=>{
  const p=el('provider').value;
  el('key').value='';el('credentials').hidden=p==='share';
  el('model').value=p==='gpt'?'gpt-4.1-mini':'deepseek-flash';
  el('send').textContent=p==='share'?'系统分享':'调用 API';
};
function outgoing(){return el('context').value+'\n\n'+el('question').value}
function handoffTask(action,params){
  const {taskId,entryId,progressId,repeatId,pageIndex,stamp}=taskAiPreview
  const context=el('context').value,question=el('question').value
  if(!context.trim()||(context+(question?'\n\n'+question:'')).length>1200)
    throw Error('任务预览及问题合计最多 1200 字符。')
  return run('taskHandoff',{...params,action,context,question,taskId,entryId,progressId,repeatId,pageIndex,stamp})
}
press('copyText',async()=>{
  if(!taskAiPreview){copy(outgoing());return}
  await handoffTask('copy');notify('已复制')
});
press('send',async()=>{
  const provider=el('provider').value;
  if(provider==='share'){
    if(taskAiPreview)await handoffTask('share')
    else Handset.share(outgoing())
    return
  }
  const params={provider,context:el('context').value,question:el('question').value,key:el('key').value.trim(),model:el('model').value.trim()};
  if(!params.key||!params.question)throw Error('请填写问题和密钥。');
  el('key').value='';el('answer').textContent='正在等待模型回复…';
  try{el('answer').textContent=(await (taskAiPreview?handoffTask('ask',params):run('ask',params))).answer}catch(e){el('answer').textContent='';throw e}
});
tab('local');
