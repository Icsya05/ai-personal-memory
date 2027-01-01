/* A task selection belongs to this page. An assistant opens its own independent run. */
const taskArea=$('#projects'), taskTypes={milestone:'里程碑',progress:'旧版进度记录',attempt:'旧版尝试记录',material:'资料',link:'关联记忆',ordinary:'普通库补充',archive:'历史题'};
const milestones={planned:'待开始',active:'进行中',done:'已完成'};
const taskStatus={active:'进行中',paused:'已暂停',done:'已完成'};
let taskCloudStatus='可在「账号与同步」单独开启长任务同步';
document.addEventListener('task-sync-status',event=>{
  taskCloudStatus=event.detail;
  const label=taskArea.querySelector('.taskCloudStatus');
  if(label)label.textContent=taskCloudStatus;
});
let taskId='', taskTab='all', taskTerm='', taskTurn=0, taskFacets={};
const facetLabels={knowledge:'知识点',ability:'能力',method:'方法',family:'同型题'};
$('#taskNav').onclick=()=>chooseTask('');
function chooseTask(id){
  taskId=id;taskTab='all';taskTerm='';taskFacets={};go('projects');
}
function tButton(label,action,cls=''){
  const b=node('button',label,cls);b.type='button';b.onclick=action;return b;
}
function tBox(cls,...children){
  const box=node('div','',cls);box.append(...children);return box;
}
function tInput(label,name,value='',type='text',max=180,required=true){
  const l=node('label',label),input=node(type==='area'?'textarea':'input');
  if(type!=='area')input.type=type;
  input.required=required;input.name=name;input.value=value;input.maxLength=max;
  l.append(input);return l;
}
function tSelect(label,name,items,value){
  const l=node('label',label),input=node('select');input.name=name;input.required=true;
  for(const [k,v] of Object.entries(items))input.add(new Option(v,k));
  input.value=value;l.append(input);return l;
}
function tDialog(title,items,accept,remove){
  const d=node('dialog','','taskDialog'),f=node('form'),ok=node('button','保存','primary');
  const cancel=()=>{if(discard())d.close()};
  const actions=tBox('taskLine',node('span','','spacer'),tButton('取消',cancel),ok);
  if(remove)actions.prepend(tButton('删除',e=>{
    if(confirm(remove.warning))submit(e.currentTarget,async()=>{await remove.act();d.close();await refresh()});
  },'tDanger'));
  f.append(tBox('taskLine',node('h2',title),node('span','','spacer'),tButton('关闭',cancel)),
    tBox('taskFields',...items),actions);
  d.append(f);document.body.append(d);
  f.oninput=()=>dirty=true;
  f.onsubmit=e=>{e.preventDefault();submit(ok,async()=>{
    await accept(Object.fromEntries(new FormData(f)),f);
    d.close();await refresh();
  })};
  d.oncancel=e=>{if(!discard())e.preventDefault()};
  d.onclose=()=>{dirty=false;document.body.append($('#toast'));d.remove()};
  d.showModal();return f;
}
function taskEditor(t){
  const shares=tBox('tShares',node('b','允许哪些 AI 使用这个任务'));
  for(const g of data.connections.filter(x=>x.active)){
    const l=node('label'),c=node('input');c.type='checkbox';c.name='readers';c.value=g.id;
    c.checked=t?.readers.includes(g.id)||false;
    if(g.task_access){c.checked=true;c.disabled=true;}
    l.append(c,g.name+(g.role==='writer'?' · 可写入':' · 只读'));shares.append(l);
  }
  shares.append(node('small',shares.children.length===1?'先在「AI 连接」添加本机连接，随后可在这里授权。':'授权包括任务内全部资料。关联的个人记忆仍受原有权限限制。'));
  const names=node('details','','taskNames');
  const rules=tInput('每行一组，可用知识点、能力、方法或同型题','label_rules',t?.label_rules,'area',4000,false);
  rules.lastChild.placeholder='方法：回放核查、重看录像\n能力：识别前提、辨认前置条件';
  names.append(node('summary','任务内的同义标签 · 可选'),rules,
    node('small','常见别名已内置，如夹逼法和夹挤定理。额外名称只在本任务生效，保存后会重新分组，原文不变。删掉一行可取消该组设置。授权的 AI 可以查到使用中的标签。'));
  tDialog(t?'任务设置':'新建长任务',[
    tInput('任务名称','title',t?.title,'text',100),
    tInput('目标与约束','goal',t?.goal,'area',2000),
    tInput('目标日期（可选）','target_on',t?.target_on,'date',10,false),
    tSelect('状态','status',taskStatus,t?.status||'active'),names,shares
  ],async(body,f)=>{
    body.readers=[...new Set([...new FormData(f).getAll('readers'),...(t?.readers||[]).filter(id=>data.connections.some(g=>g.id===id&&g.task_access))])];
    if(t)Object.assign(body,{id:t.id,version:t.version});
    const saved=await api('/projects',t?'PATCH':'POST',body);
    taskId=saved.id;taskTerm='';taskFacets={};taskTab='all';
  },t&&{warning:'删除整个任务和任务内资料？仅取消关联，原记忆会保留。',act:async()=>{
    await api('/projects','DELETE',{id:t.id,version:t.version});taskId='';
  }});
}
function directMaterialURL(value){
  try{const u=new URL((value||'').trim());return u.protocol==='https:'&&!u.username&&!u.password&&(!u.port||u.port==='443')}
  catch{return false}
}
const taskFileMarker='【拾忆资料文件 v1】';
const taskFileRoute='/projects/local-materials/';

function taskFileEntry(id,row){
  tDialog(row?'编辑资料文件':'登记资料文件',[
    tInput('文件名（含扩展名）','title',row?.title,'text',120),
    tInput('直接 HTTPS 下载地址（可选）','source',row?.source,'text',1000,false),
    tInput('版本 / sha256:校验值（可选）','edition',row?.edition,'text',80,false),
    tInput('日期','occurred_on',row?.occurred_on||today(),'date',10),
    tInput('有效至（含当天，可选）','valid_until',row?.valid_until,'date',10,false),
    node('small','支持目录第一层的 PDF、TXT、MD、DOCX。同步只带文件名、链接等清单信息。没有链接时，换设备需自行复制原文件。')
  ],async values=>{
    await api('/projects/entry',row?'PATCH':'POST',{...values,kind:'material',body:taskFileMarker,
      task_id:id,id:row?.id,version:row?.version});
    taskTerm='';taskFacets={};taskTab='material';
  },row&&{warning:'移除这条资料登记？本机原文件保留。',act:()=>
    api('/projects/entry','DELETE',{task_id:id,id:row.id,version:row.version})});
}
async function taskFileFolder(id){
  const request=(endpoint,values={})=>api(taskFileRoute+endpoint,'POST',{task_id:id,...values});
  const state=await request('list');
  if(taskId!==id||view!=='projects')return;
  const list=tBox('taskFields');
  const hint=node('small','把准备共享给该任务的资料放进独立目录。获准 AI 可在本机读取已登记文件；路径和文件原件不参与同步。');
  const field=tInput('本机目录的绝对路径','path',state.path||'','text',1024,false);
  const refreshList=async info=>{
    list.replaceChildren(node('small',info.bound
      ?(info.folder_available?'已绑定目录。':'目录不可用，请重新绑定。'):'未绑定目录。'));
    for(const row of info.files){
      const status=node('small',row.local_present?'本机已有':row.source?'待下载':'本机缺少，无下载地址');
      const actions=tBox('taskLine',tButton(row.title,()=>{
        form.closest('dialog').close();taskFileEntry(id,row);
      }),status);
      if(info.folder_available&&row.source&&!row.local_present)actions.append(tButton('下载到目录',e=>
        submit(e.currentTarget,async()=>{
          await request('download',{id:row.id,version:row.version});
          status.textContent='已下载到目录';
        })));
      list.append(actions);
    }
    if(info.next_offset!==null)list.append(tButton('下一页',e=>
      submit(e.currentTarget,async()=>refreshList(await request('list',{offset:info.next_offset})))));
    if(!info.files.length)list.append(node('small','还没有资料文件登记。'));
  };
  const form=tDialog('资料文件夹',[hint,field,tBox('taskLine',
    tButton('解除目录绑定',e=>submit(e.currentTarget,async()=>{
      await request('bind',{path:''});form.closest('dialog').close();await refresh();
    })),tButton('登记资料文件',()=>{
      form.closest('dialog').close();taskFileEntry(id);
    })),list],async values=>request('bind',{path:values.path.trim()}));
  await refreshList(state);
}

function stageBody(body=''){
  const match=body.match(/^【所属阶段：([0-9a-f]{32})】\n/);
  return {parent:match?.[1]||null,text:match?body.slice(match[0].length):body};
}
function taskEntry(kind,row,parent=null){
  if(kind==='material'&&row?.body===taskFileMarker){taskFileEntry(taskId,row);return;}
  const id=taskId,items=[tInput('标题','title',row?.title)];
  if(kind==='material'){
    const file=node('input');file.type='file';file.accept='.md,.txt,.pdf';
    const input=node('label','导入文件或在下方粘贴原文');input.append(file);
    items.push(input,node('small','导入文字版 PDF、TXT、Markdown（最多12 MiB），或仅填直接 HTTPS 下载链接，原文件按需保存在本机，不占云端文件空间。'),
      tInput('出处或直接下载链接','source',row?.source,'text',1000,false),
      tBox('tDimensions',tInput('资料版本 / sha256:校验值（可选）','edition',row?.edition,'text',80,false),
        tInput('有效至（含当天）','valid_until',row?.valid_until,'date',10,false)),
      node('small','仅链接资料可不填正文；可在版本字段中加入 sha256: 后跟64位校验值。需要登录的网盘地址可能不能直接下载。过期后仍可在资料列表查看，AI 不再引用。'));
    file.onchange=async()=>{
      const doc=file.files[0];if(!doc)return;
      const f=file.form,ok=f.querySelector('.primary');ok.disabled=file.disabled=true;
      try{
        if(doc.size>12*1024*1024)throw Error('超过 12 MiB，请拆分章节再导入');
        if(f.elements.body.value&&!confirm('用文件文字替换当前正文？'))return;
        const payload=await new Promise((resolve,reject)=>{
          const r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=reject;r.readAsDataURL(doc);
        });
        const parsed=await api('/projects/extract','POST',{file:payload});
        if(!f.isConnected)return;
        f.elements.body.value=parsed.body;
        f.elements.title.value||=doc.name.slice(0,180);f.elements.source.value||=doc.name;
        dirty=true;toast('已提取 '+parsed.body.length+' 字，请核对后保存');
      }catch(err){report(err)}finally{file.disabled=ok.disabled=false}
    };
  }
  if(kind==='milestone')items.push(tBox('tDimensions',
    tSelect('阶段状态','milestone_state',milestones,row?.milestone_state||'planned'),
    tInput('计划完成日期（可选）','due_on',row?.due_on,'date',10,false)));
  items.push(tInput(({milestone:'完成标准或说明',material:'资料正文',progress:'进展、卡点与下次起点',attempt:'问题与实际作答'})[kind],
    'body',kind==='milestone'?stageBody(row?.body).text:row?.body,'area',kind==='material'?1500000:8000,kind!=='material'));
  if(kind==='milestone'&&parent)items.unshift(node('small','所属大阶段 · '+parent.title));
  if(kind==='milestone')items.push(tInput('完成依据（标记完成时填写）','completion_evidence','','area',2000,false));
  if(kind==='attempt'){
    const states=['过程记录','独立完成','提示后完成','仍有疑问','看过答案'];
    items.push(tBox('tDimensions',
      tSelect('完成情况','stage',Object.fromEntries(states.map(x=>[x,x])),row?.stage||states[0]),
      tSelect('日常检索','review',{normal:'自动筛选',keep:'长期保留',resolved:'问题已解决',archive:'归入历史'},row?.review||'normal'),
      tInput('知识点','knowledge',row?.knowledge,'text',120,false),
      tInput('考察能力','ability',row?.ability,'text',120,false),
      tInput('使用方法','method',row?.method,'text',120,false),
      tInput('同型题名称','family',row?.family,'text',120,false)),
      node('small','条件和思路一致时沿用同型题名称。三个维度也相同时优先选代表题，三年前的普通题可在历史题中查看。'),
      tInput('我当时怎么做的','approach',row?.approach,'area',2000,false),
      tInput('暴露的问题','gap',row?.gap,'area',2000,false));
  }
  if(kind==='progress')items.push(tInput('下一步（可选）','next_step',row?.next_step,'area',320,false));
  items.push(tInput('记录日期','occurred_on',row?.occurred_on||today(),'date'));
  if(row){
    const category=tSelect('分类','newKind',{milestone:'里程碑',progress:'旧版进度记录',attempt:'旧版尝试记录',material:'资料'},kind);
    items.unshift(category);
    category.lastChild.onchange=()=>{
      const next=category.lastChild.value;
      if(next===kind)return;
      const f=category.closest('form');
      const fields=Object.fromEntries(new FormData(f));
      const details=[milestones[fields.milestone_state],fields.due_on,fields.edition,fields.valid_until,fields.next_step,fields.source,fields.approach,fields.gap,fields.stage,fields.knowledge,fields.ability,fields.method,fields.family].filter(Boolean);
      const body=[fields.body,...details].join('\n');
      if(next!=='material'&&body.length>8000){
        category.lastChild.value=kind;toast('正文超过 8000 字，请先拆分再改分类');return;
      }
      const dialog=f.closest('dialog');
      dialog.addEventListener('close',()=>{
        taskEntry(next,{...row,...fields,body,stage:'过程记录',gap:'',approach:'',source:''});
        dirty=true;
      });
      dialog.close();
    };
  }
  const form=tDialog((row?'编辑':'添加')+taskTypes[kind],items,async values=>{
    delete values.newKind;
    const completion=(values.completion_evidence||'').trim();delete values.completion_evidence;
    if(kind==='milestone'&&values.milestone_state==='done'){
      if(row?.milestone_state!=='done'&&!completion)throw Error('请填写实际完成依据');
      if(completion)values.body=values.body+'\n\n【完成依据】\n'+completion;
    }
    if(kind==='material'&&!values.body?.trim()){
      if(!directMaterialURL(values.source))throw Error('请填写资料正文或直接 HTTPS 下载链接。');
      values.body='远程资料引用：使用时按需下载原文件。';
    }
    await api('/projects/entry',row?'PATCH':'POST',{...values,kind,task_id:id,id:row?.id,version:row?.version,
      ...(kind==='milestone'&&parent?{parent_id:parent.id}:{})});
    taskTerm='';taskFacets={};taskTab=kind;
  },row&&{warning:'删除这条任务记录？',act:()=>api('/projects/entry','DELETE',{task_id:id,id:row.id,version:row.version})});
  if(kind==='attempt'){
    api('/projects/labels','POST',{task_id:id}).then(options=>{
      if(!form.isConnected||taskId!==id)return;
      for(const key of Object.keys(facetLabels)){
        if(!options[key]?.length)continue;
        const list=node('datalist');
        list.id='taskOptions-'+key;
        for(const text of options[key])list.append(new Option(text,text));
        form.append(list);
        form.elements.namedItem(key).setAttribute('list',list.id);
      }
    }).catch(e=>{if(form.isConnected)report(e)});
  }
}
function taskLink(links){
  const candidates=data.memories;
  const search=tInput('查找原有记忆','keyword','','search',120,false);
  const choices=node('select');choices.name='ref_id';choices.size=7;choices.required=true;
  const preview=node('small'),existing=new Set(links.map(x=>x.id));
  const update=()=>{
    const term=search.lastChild.value.toLowerCase().trim();choices.replaceChildren();
    for(const r of candidates){
      if(r.subject!=='self'||r.superseded||r.shadowed||(r.valid_until&&r.valid_until<today())||existing.has(r.id)||r.occurred_on>today())continue;
      if(![r.topic,r.text,r.method].some(x=>x?.toLowerCase().includes(term)))continue;
      choices.add(new Option(((data.task_inactive||[]).includes(r.id)?'[已失效] ':'')+r.topic+' · '+r.text.slice(0,60),r.id));
    }
    choices.selectedIndex=-1;preview.textContent=choices.length?'选择一条查看原文':'没有可关联的有效本人记忆';
  };
  search.lastChild.oninput=update;update();
  choices.onchange=()=>preview.textContent=candidates.find(x=>x.id===choices.value)?.text;
  const id=taskId;
  tDialog('关联已有记忆',[search,choices,preview,node('small','只关联一份原文。原记忆删除、过期或权限撤销后，AI 无法再从这里读到。')],async values=>{
    const memory=candidates.find(m=>m.id===values.ref_id);
    if(!memory)throw Error('请重新选择有效记忆');
    await api('/projects/entry','POST',{task_id:id,kind:'link',occurred_on:today(),ref_id:memory.id,ref_version:memory.version});
    taskTerm='';taskFacets={};taskTab='link';
  });
}

function taskNewMemory(task){
  const sourceId=crypto.randomUUID().replaceAll('-','');
  const kindsForSelf={experience:'经历',exercise:'作答',decision:'决定',skill:'能力',
    goal:'目标',time:'时间',constraint:'限制条件',preference:'偏好',background:'背景',unclassified:'未分类'};
  tDialog('记录记忆并关联任务',[
    tInput('主题','topic',task.title,'text',150),tInput('记忆内容','text','','area',8000),
    tSelect('类型','kind',kindsForSelf,'experience'),tInput('记录日期','occurred_on',today(),'date',10),
    node('small','保存为普通记忆并关联此任务，不会另建一份尝试记录。')
  ],async values=>{
    await api('/projects/memory-create','POST',{task_id:task.id,task_version:task.version,
      memory:{...values,subject:'self',source_id:sourceId}});
    taskTab='link';taskTerm='';taskFacets={};
  });
}

function taskBanner(title,subtitle,tag,action){
  const panel=tBox('taskHero',tBox('tHeading',node('small',tag),node('h1',title),node('p',subtitle)));
  if(action)panel.append(action);
  return panel;
}
function taskProgressView(stats){
  const box=tBox('taskProgressEvidence');
  if(!stats||!stats.total){box.append(node('small','未设置里程碑'));return box}
  const bar=document.createElement('progress');bar.max=100;bar.value=stats.percent;
  bar.setAttribute('aria-label','已确认里程碑完成比例');
  box.append(tBox('taskLine',node('strong',stats.confirmed+'/'+stats.total+' 已确认完成'),node('span',stats.percent+'%')),bar);
  if(stats.unverified)box.append(node('small',stats.unverified+' 项旧完成记录待核实'));
  return box;
}
function taskCard(t){
  const card=tButton('',()=>chooseTask(t.id),'tCard');
  card.append(tBox('taskLine',node('span',taskStatus[t.status],'tBadge'),node('small',t.id)),
    node('strong',t.title),node('p',t.goal),taskProgressView(t.milestone_progress),node('small',(t.target_on?t.target_on+' · ':'')+t.total+' 条内容　进入任务 →'));return card;
}
function taskRow(r,task){
  const linked=!!r.link_id,kind=linked?'link':r.kind;
  const row=tBox('taskRow'),meta=tBox('taskLine',node('span',taskTypes[kind],'tBadge'),node('small',r.occurred_on));
  const expired=r.valid_until&&r.valid_until<today();
  if(r.edition)meta.append(node('small','版本 · '+r.edition));
  if(r.valid_until)meta.append(node('small',(expired?'已过期 · ':'有效至 ')+r.valid_until,expired?'tExpired':''));
  if(r.milestone_state)meta.append(node('small',milestones[r.milestone_state]+(r.due_on?' · 计划 '+r.due_on:'')));
  if(r.stage)meta.append(node('small',r.stage));
  if(r.archive_reason)meta.append(node('small',r.archive_reason));
  if(r.review==='keep')meta.append(node('small','长期保留'));
  if(r.part)meta.append(node('small','第 '+r.part.split('.')[0]+' 页 · 段 '+r.part.split('.')[1]));
  if(r.app)meta.append(node('small',source(r)));
  const editRow=async()=>{
    if(linked||kind==='ordinary'){
      const original=data.memories.find(x=>x.id===r.id);if(original)edit(original);
    }else {
      const requested=taskId;
      const saved=await api('/projects/read','POST',{id:r.id,task_id:requested});
      if(taskId===requested&&view==='projects')taskEntry(saved.kind,saved);
    }
  };
  const b=tButton('',e=>submit(e.currentTarget,editRow),'tText');
  b.append(node('strong',r.title||r.topic),node('p',r.excerpt||r.preview||r.body||r.text));
  if(r.next_step)b.append(node('p','下一步　'+r.next_step,'tGap'));
  if(r.approach)b.append(node('p','当时的做法　'+r.approach));
  if(r.gap)b.append(node('p','暴露的问题　'+r.gap,'tGap'));
  if(r.reason)b.append(node('small',r.reason));
  if(r.source)b.append(node('small',r.source));
  if(r.matched_term)b.append(node('small','资料中使用的名称 · '+r.matched_term));
  // Fetch only a saved owner material by its ID/version. Server never trusts an arbitrary URL parameter.
  if(kind==='material'&&!expired&&r.version&&directMaterialURL(r.source)&&
     ![r.body,r.preview,r.excerpt].includes(taskFileMarker)){
    const fileStatus=node('small','','tMaterialFileResult');
    const extract=tButton('下载并解压 ZIP',e=>submit(e.currentTarget,()=>fetchLocalFile(true)));
    const fetchLocalFile=async unpack=>{
      const requested=taskId;
      const result=await api('/projects/material-'+(unpack?'extract':'download'),'POST',{task_id:requested,id:r.id,version:r.version});
      if(taskId!==requested||view!=='projects')return;
      fileStatus.replaceChildren(node('span',(result.extracted?'已解压：':'已下载：')+result.path));
      fileStatus.append(tButton('复制本地路径',async()=>{try{await navigator.clipboard.writeText(result.path);toast('已复制本地路径')}catch{toast('请手动复制显示的路径')}}));
      extract.hidden=!result.can_extract;
      toast(result.extracted?'资料已安全解压到本地':'资料已下载到本地缓存');
    };
    const download=tButton('下载原文件',e=>submit(e.currentTarget,()=>fetchLocalFile(false)));
    extract.hidden=!/\.zip(?:$|[?#])/i.test(r.source)&&!/\.zip$/i.test(r.title||'');
    meta.append(download,extract);
    row.append(fileStatus);
  }
  if(linked){
    const temporary=(data.task_only||[]).includes(r.id);
    meta.append(node('small',r.task_inactive?'任务结束，已失效':temporary?'仅任务期间有效':'长期保留'),
      tButton(temporary?'改为长期保留':'仅任务期间有效',e=>submit(e.currentTarget,async()=>{
        if(!temporary&&!confirm('任务全部结束后，这条记忆将退出当前检索，原文仍保留。继续？'))return;
        await api('/projects/memory-retention','POST',{memory_id:r.id,memory_version:r.version,
          retention:temporary?'durable':'task_only'});await refresh();
      })));
  }
  if(linked)meta.append(node('span','','spacer'),tButton('取消关联',e=>submit(e.currentTarget,async()=>{
    await api('/projects/entry','DELETE',{task_id:taskId,id:r.link_id,version:r.link_version});await refresh();
  })));
  if(['attempt','material'].includes(kind)&&!expired&&!r.archive_reason&&r.occurred_on<=today()&&r.version){
    const action=kind==='attempt'?'从这题接续':r.part?'从这段接续':'从资料接续';
    meta.append(node('span','','spacer'),tButton(action,()=>taskPrompt(task,r),'tResume'));
  }
  row.prepend(meta,b);
  if(kind==='attempt'){
    if(r.practice){
      const p=r.practice;
      const line=tBox('tEvidence',
        node('strong',r.selection_reason),
        node('span','同组 '+p.attempts+' 次 · '+(p.difficulty_on?'卡点后':'')+'独立完成 '+p.independent_days+' 天'));
      if(r.matched_alias)line.append(node('span','检索别名 · '+r.matched_alias));
      if(p.prior_gap)line.append(node('span','此前卡点 · '+p.prior_gap));
      row.append(line);
    }
    const chips=tBox('taskLine tChips');
    for(const [name,label] of Object.entries(facetLabels)){
      if(r[name])chips.append(tButton(label+' · '+r[name],()=>{
        taskFacets[name]=r[name];taskTerm=r[name];taskTab='attempt';renderProjects();
      }));
    }
    if(chips.childElementCount)row.append(chips);
  }
  return row;
}
function taskDossier(task,result,turn){
  const wrap=tBox('fdDossier'),left=tBox('fdPanel fdPhases'),right=tBox('fdRail');
  const stats=tBox('fdMetrics'),meter=node('progress');
  meter.max=100;meter.setAttribute('aria-label','有完成依据的里程碑比例');
  const steps=node('ol','','fdSteps'),pager=tBox('fdPager'),status=node('p','','fdEmpty');
  status.setAttribute('role','status');
  let request=0,currentStats=result.milestone_progress;
  const current=()=>taskTurn===turn&&taskId===task.id&&view==='projects'&&wrap.isConnected;
  function showStats(data){
    currentStats=data;
    stats.replaceChildren(node('strong',String(data.confirmed),'fdNumber'),
      node('span','/ '+data.total+' 项有据完成'));
    if(data.unverified)stats.append(node('small',data.unverified+' 项完成记录待核实','fdReview'));
    meter.hidden=!data.total;meter.value=data.percent??0;
  }
  showStats(currentStats);
  async function openStage(stage){
    const detail=await api('/projects/read','POST',{task_id:task.id,id:stage.id});
    if(!current())return;
    if(detail.version!==stage.version)throw Error('阶段已更新，请刷新后查看。');
    const dialog=node('dialog','','taskDialog fdStageDialog');
    const relation=stageBody(detail.body);
    const parts=relation.text.split(/\n\n(?:【完成依据】\n|完成或状态变更依据：)/);
    const fields=tBox('taskFields',node('h2',detail.title),
      node('small',stageLabel(stage)+(stage.due_on?' · 计划 '+stage.due_on:'')));
    fields.append(node('p',parts[0]||detail.body));
    if(stage.confirmed&&parts.length>1)fields.append(node('strong','完成依据'),node('p',parts.at(-1)));
    else if(stage.milestone_state==='done')fields.append(node('p','这条完成记录尚无可核实的依据。'));
    if(!relation.parent){
      const children=tBox('fdChildStages'),childStatus=node('small');
      async function childPage(offset=0){
        const data=await api('/projects/stage-children','POST',{task_id:task.id,parent_id:stage.id,offset});
        if(!dialog.isConnected)return;
        children.replaceChildren(node('strong','小进度 · '+data.progress.confirmed+' / '+data.progress.total+' 有据完成'));
        if(data.progress.total){const bar=node('progress');bar.max=100;bar.value=data.progress.percent||0;children.append(bar);}
        for(const child of data.milestones)children.append(tButton(child.title+' · '+stageLabel(child),
          e=>submit(e.currentTarget,()=>openStage(child)),'fdChildRow'));
        if(data.next_offset!==null)children.append(tButton('更多小进度',e=>submit(e.currentTarget,()=>childPage(data.next_offset))));
        if(offset)children.append(tButton('返回第一页',e=>submit(e.currentTarget,()=>childPage())));
        if(stage.milestone_state!=='done')children.append(tButton('＋ 添加小进度',()=>{
          dialog.close();taskEntry('milestone',null,{id:stage.id,title:stage.title});
        }));
      }
      fields.append(children);
      queueMicrotask(()=>childPage().catch(e=>{childStatus.textContent=e.message;children.append(childStatus,tButton('重试',()=>childPage()));}));
    }
    fields.append(tBox('fdActions',tButton('关闭',()=>dialog.close()),tButton('编辑阶段',()=>{
      dialog.close();taskEntry('milestone',detail);
    },'primary')));
    dialog.append(fields);dialog.addEventListener('close',()=>dialog.remove(),{once:true});
    document.body.append(dialog);dialog.showModal();
  }
  const stageLabel=r=>r.milestone_state==='done'?(r.confirmed?'有据完成':'完成待核实'):milestones[r.milestone_state];
  async function page(offset=0,moveFocus=false){
    const sequence=++request;
    status.textContent='正在读取阶段…';
    try{
      const data=await api('/projects/milestone-page','POST',{task_id:task.id,offset});
      if(!current()||sequence!==request)return;
      if(offset&&!data.milestones.length){await page(0,moveFocus);return;}
      showStats(data.progress);
      steps.replaceChildren();pager.replaceChildren();
      for(const stage of data.milestones){
        const item=node('li','','fdStep');
        const button=tButton('',e=>submit(e.currentTarget,()=>openStage(stage)),stage.confirmed?'isConfirmed':stage.milestone_state==='active'?'isActive':stage.milestone_state==='done'?'isReview':'');
        const mark=node('span',stage.confirmed?'✓':stage.milestone_state==='active'?'↑':stage.milestone_state==='done'?'?':'–','fdMark');
        mark.setAttribute('aria-hidden','true');
        button.append(mark,node('strong',stage.title),node('small',stageLabel(stage)));
        if(stage.children_progress?.total){
          const c=stage.children_progress,bar=node('progress');bar.max=100;bar.value=c.percent||0;
          bar.setAttribute('aria-label','小进度有据完成比例');
          button.append(node('small','小进度 '+c.confirmed+' / '+c.total),bar);
        }
        item.append(button);steps.append(item);
      }
      status.textContent=data.milestones.length?'':'尚未设置里程碑。';
      if(offset||data.next_offset!==null){
        const back=tButton('上一页',()=>page(Math.max(0,offset-data.page_size),true));
        const forward=tButton('下一页',()=>page(data.next_offset,true));
        back.disabled=offset===0;forward.disabled=data.next_offset===null;
        pager.append(back,node('small','第 '+(Math.floor(offset/data.page_size)+1)+' / '+Math.ceil(data.progress.total/data.page_size)+' 页'),forward);
      }
      if(moveFocus)steps.querySelector('button')?.focus();
    }catch(e){
      if(current()&&sequence===request){steps.replaceChildren();pager.replaceChildren(tButton('重试',()=>page(offset)));status.textContent=e.message;}
    }
  }
  const share=()=>openSummaryPreview('分享任务进度',['长任务进度',
    currentStats.confirmed+' / '+currentStats.total+' 项有据完成'],[
    ['附上任务名称','任务 · '+task.title],
    ...(task.target_on?[['附上目标日期','目标日期 · '+task.target_on]]:[]),
    ...(task.goal?[['附上任务目标','目标 · '+task.goal.slice(0,240)]]:[])
  ]);
  const headline=tBox('fdHeading',node('h2','里程碑路线'),tButton('分享进度',share));
  left.append(headline,stats,meter,steps,status,pager);
  const memory=tBox('fdPanel fdSources');
  const linkData=result.linked_summary;
  memory.append(tBox('fdHeading',node('h2','关联记忆'),node('small',linkData.total+' 条有效关联')));
  for(const item of linkData.items){
    memory.append(tButton(item.topic,()=>{
      const record=data.memories.find(r=>r.id===item.id&&r.version===item.version&&!state(r));
      if(record)edit(record);
      else{toast('原记录已更新，请刷新后再看。');}
    },'fdSourceRow'));
  }
  if(!linkData.total)memory.append(node('p','没有有效关联。','fdEmpty'));
  if(linkData.total>linkData.items.length)memory.append(tButton('查看全部关联',()=>{
    taskTerm='';taskFacets={};taskTab='link';renderProjects();
  }));
  const files=tBox('fdPanel fdSources');
  const folder=tButton('管理目录',e=>submit(e.currentTarget,()=>taskFileFolder(task.id)));
  const fileRows=tBox('fdSourceRows');
  files.append(tBox('fdHeading',node('h2','本机资料'),folder),fileRows);
  fileRows.append(node('p','正在核对目录…','fdEmpty'));
  async function showFiles(){
    try{
      const list=await api('/projects/local-materials/list','POST',{task_id:task.id});
      if(!current())return;
      const state=!list.bound?'未绑定目录':list.folder_available?'本机目录已绑定':'目录不可用';
      fileRows.replaceChildren(node('small',state));
      for(const file of list.files.slice(0,3)){
        const title=node('strong',file.title);
        const availability=file.local_present?'本机已有':!list.folder_available?'未核对本机文件':file.source?'可按链接补齐':'需自行复制';
        fileRows.append(tBox('fdFileRow',title,node('small',availability)));
      }
      if(!list.files.length)fileRows.append(node('p','没有有效的文件登记。','fdEmpty'));
    }catch(e){if(current())fileRows.replaceChildren(node('p',e.message,'fdEmpty'),tButton('重试',showFiles));}
  }
  right.append(memory,files);wrap.append(left,right);
  return {element:wrap,load:()=>{page();showFiles();}};
}

function taskHighlights(result){
  const box=tBox('tHighlights');
  const jump=async(id)=>{
    const requested=taskId;
    const r=await api('/projects/read','POST',{task_id:requested,id});
    if(requested===taskId&&view==='projects')taskEntry(r.kind,r);
  };
  const link=(label,id)=>tButton(label,e=>submit(e.currentTarget,()=>jump(id)));
  if(result.ability_changes.length){
    const section=tBox('tPanel',node('strong','能力变化'),node('small','按知识点和能力查看最近的卡点与后续作答'));
    for(const a of result.ability_changes){
      const line=tBox('tTrail',node('b',[a.knowledge,a.ability].filter(Boolean).join(' · ')),
        node('span',a.state),link(a.difficulty_on+'　'+(a.gap||'当时的卡点'),a.evidence_id));
      if(a.latest_id)line.append(link(a.last_independent+'　卡点后独立完成 '+a.independent_days+' 天',a.latest_id));
      section.append(line);
    }
    box.append(section);
  }
  return box;
}
function taskPrompt(t,r=null){
  const d=node('dialog','','taskDialog');
  const input=node('textarea');
  input.name='handoff';
  input.setAttribute('aria-label','接续指令预览');
  input.maxLength=1200;
  input.disabled=true;
  const status=node('small','正在生成预览…','tResumeTarget');
  status.setAttribute('role','status');
  const args={task_id:t.id,task_version:t.version};
  if(r)Object.assign(args,{entry_id:r.id,entry_version:r.version,part:r.part||undefined});
  const preview=options=>api('/projects/handoff','POST',{...args,...options});
  const unverified='无法核对任务或记录，请重新打开预览。';
  let original,locator,stamp,withPage=false,busy=false,stale=false,revision=0;
  input.oninput=()=>revision++;
  const page=node('input');page.type='checkbox';
  const option=node('label','','tHandoffPage');option.append(page,'附上当前页节选');option.hidden=true;
  const setActions=disabled=>{copy.disabled=locate.disabled=page.disabled=disabled};
  const write=async value=>{
    if(busy||stale||!stamp)return;
    if(!value.trim()||value.length>input.maxLength){status.textContent='请编辑为 1 至 1,200 字符后再复制。';return}
    const before=revision;
    busy=true;setActions(true);
    try{
      await preview({stamp});
    }catch{
      stale=true;
      status.textContent=unverified;
    }
    try{
      if(stale||!d.open)return;
      if(before!==revision){status.textContent='预览文字已编辑，请确认后重新复制。';return}
      await navigator.clipboard.writeText(value);
      if(d.open){d.close();toast('已复制，请核对将要粘贴的文字')}
    }catch{
      status.textContent='剪贴板不可用，请检查浏览器剪贴板权限后重试。';
    }finally{
      busy=false;setActions(stale);
    }
  };
  const copy=tButton('复制预览',()=>write(input.value),'primary');
  const locate=tButton('只复制定位指令',()=>write(locator));
  setActions(true);
  input.oncopy=input.oncut=e=>{
    e.preventDefault();
    if(!stale)status.textContent='请使用下方复制按钮，复制前会核对记录。';
  };
  page.onchange=async()=>{
    if(input.value!==original){
      page.checked=withPage;
      status.textContent='已保留手动编辑。要调整附页，请关闭后重新预览。';
      return;
    }
    const include=page.checked;
    busy=true;setActions(true);
    try{
      const next=await preview({stamp,include_page:include});
      if(!d.open)return;
      if(input.value!==original){
        page.checked=withPage;
        status.textContent='已保留手动编辑。要调整附页，请关闭后重新预览。';
        return;
      }
      withPage=include;input.value=original=next.text;
      status.textContent=include?'请检查即将复制的页码、节选与出处。':'可编辑预览，再复制。';
    }catch{
      stale=true;page.checked=withPage;
      status.textContent=unverified;
    }finally{
      busy=false;setActions(stale);
    }
  };
  d.append(tBox('taskFields',node('h2','在对话中接续任务'),node('p',t.readers.length?
    '请只发给已加载拾忆工具且获准访问此任务的 AI。':
    '请先在任务设置中为相应 AI 连接授权，再发送指令。'),
    node('p','预览含任务与作答信息，以及你选附的资料文字。粘贴后对方可见；撤销连接不能收回已发文字。只想发送任务和条目的定位，可选「只复制定位指令」。'),
    input,option,status,tBox('taskLine',tButton('关闭',()=>d.close()),locate,copy)));
  document.body.append(d);d.onclose=()=>{document.body.append($('#toast'));d.remove()};d.showModal();
  preview({}).then(result=>{
    if(!d.open)return;
    input.value=original=result.text;locator=result.locator;stamp=result.stamp;
    option.hidden=!result.page_available;
    status.textContent='可编辑预览，再复制。';
    input.disabled=false;setActions(false);
  }).catch(()=>{if(d.open)status.textContent=unverified});
}
async function renderProjects(){
  const turn=++taskTurn,tasks=data.projects||[];
  if(!tasks.some(t=>t.id===taskId))taskId='';
  if(!taskId){
    taskArea.replaceChildren(taskBanner('长任务','把相关记忆、资料和阶段计划放在一起，方便查看与继续规划。','PROJECTS   /   任务空间',
      tButton('＋ 新建长任务',()=>taskEditor())),
      tBox('taskLine',node('h2','我的任务'),node('small',tasks.length+' 个 · 已纳入电脑备份')),
      node('small',taskCloudStatus,'taskCloudStatus'),tBox('taskGrid',...tasks.map(taskCard)));
    if(!tasks.length)taskArea.append(tBox('taskIntro',...[
      ['01','设定目标','备赛、做项目或学一门语言，都可以有独立的记录。'],
      ['02','带上资料','导入教材和经验帖，关联以前的关键经历。'],
      ['03','连接对话','让获准访问的 AI 查看进度，接着上次的难点继续。']
    ].map(([num,label,text])=>tBox('tStep',node('small',num),node('h3',label),node('p',text)))));
    return;
  }
  try{
    const result=await api('/projects/view','POST',{task_id:taskId,query:taskTerm,facets:taskFacets});
    if(turn!==taskTurn||view!=='projects')return;
    const t=result.task;
    const top=tBox('taskLine',tButton('← 全部长任务',()=>chooseTask('')),node('span','','spacer'),
      tButton('任务设置',()=>taskEditor(t)),tButton('连接对话',()=>taskPrompt(t),'primary'));
    const hero=taskBanner(t.title,t.goal,taskStatus[t.status]+'    /    '+t.id+(t.target_on?'    /    目标日期 '+t.target_on:''));
    hero.classList.add('fdHero','fdTaskHero');
    const dossier=taskDossier(t,result,turn);
    const progress=result.progress;
    const latest=tBox('tLatest',node('small','当前进度'+(progress?'  ·  '+progress.occurred_on:'')),
      node('strong',progress?.title||'还没有进度记录'),node('p',progress?.body||'暂无进度记录。'));
    if(progress?.next_step)latest.append(node('p','下一步 · '+progress.next_step,'tResumeTarget'));
    const actions=tBox('taskLine',tButton('＋ 记录并关联记忆',()=>taskNewMemory(t),'primary'),
      tButton('导入资料',()=>taskEntry('material')),
      tButton('资料文件夹',e=>submit(e.currentTarget,()=>taskFileFolder(t.id))),
      tButton('加里程碑',()=>taskEntry('milestone')),tButton('关联记忆',()=>taskLink(result.linked)));
    const input=node('input');input.type='search';input.placeholder='搜知识点或做法 · 任务优先，同时查普通记忆';
    input.value=taskTerm;input.maxLength=500;
    const search=()=>{taskTerm=input.value.trim();if(!taskTerm)taskFacets={};taskTab=Object.keys(taskFacets).length?'attempt':'all';renderProjects()};
    input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)search()};
    const searchBar=tBox('taskLine tSearch',input,tButton('搜索',search));
    if(taskTerm)searchBar.append(tButton('清除',()=>{taskTerm='';taskFacets={};taskTab='all';renderProjects()}));
    const filters=tBox('taskLine tFilters');
    for(const [name,value] of Object.entries(taskFacets)){
      filters.append(tButton(facetLabels[name]+' · '+value+' ×',()=>{
        delete taskFacets[name];
        if(taskTerm===value)taskTerm=Object.values(taskFacets).at(-1)||'';
        renderProjects();
      }));
    }
    if(filters.childElementCount)searchBar.append(filters);
    let entries=result.entries;
    if(taskTerm){
      entries=[];
      for(const [key,kind] of [['attempts','attempt'],['materials','material'],['history','progress'],['milestone_hits','milestone']])
        entries.push(...result[key].map(r=>({...r,kind})));
      if(progress&&[progress.title,progress.body].some(x=>x.toLowerCase().includes(taskTerm.toLowerCase())))
        entries.unshift({...progress,kind:'progress'});
    }
    const archive=entries.filter(x=>x.archive_reason);
    const all=[...entries.filter(x=>!x.archive_reason),...result.linked.map(x=>({...x,kind:'link'}))];
    if(taskTerm)all.push(...result.supplement.map(x=>({...x,kind:'ordinary'})));
    const tabs=tBox('taskLine tTabs');
    for(const [k,v] of Object.entries({all:'全部',...taskTypes})){
      if(k==='ordinary'&&!taskTerm||k==='archive'&&taskTerm)continue;
      const count=k==='archive'?archive.length:k==='all'?all.length:all.filter(x=>x.kind===k).length;
      tabs.append(tButton(v+' '+count,()=>{taskTab=k;renderProjects()},taskTab===k?'chosen':''));
    }
    const rows=taskTab==='archive'?archive:all.filter(x=>taskTab==='all'||x.kind===taskTab);
    taskArea.replaceChildren(top,hero,dossier.element,latest,actions,taskHighlights(result),searchBar,tabs,
      node('small',taskCloudStatus,'taskCloudStatus'),
      ...rows.map(r=>taskRow(r,t)));
    dossier.load();
    if(taskTab==='archive')taskArea.insertBefore(node('small','这些题默认不交给 AI。可打开原文，改为长期保留或自行删除。'),taskArea.querySelector('.taskRow'));
    if(!rows.length)taskArea.append(node('p',taskTerm?'任务和普通库均未查到证据，请尝试更短的关键词。':'这里还没有记录。','tEmpty'));
  }catch(e){if(turn===taskTurn){taskArea.replaceChildren(tButton('返回长任务',()=>chooseTask('')));report(e)}}
}
