/* A task selection belongs to this page. An assistant opens its own independent run. */
const taskArea=$('#projects'), taskTypes={milestone:'里程碑',progress:'进度',attempt:'关键尝试',material:'资料',link:'关联记忆',ordinary:'普通库补充',archive:'历史题'};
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
    body.readers=new FormData(f).getAll('readers');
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
function taskEntry(kind,row){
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
    'body',row?.body,'area',kind==='material'?1500000:8000,kind!=='material'));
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
  if(kind==='progress')items.push(tInput('下次从这里继续（可选）','next_step',row?.next_step,'area',320,false));
  items.push(tInput('记录日期','occurred_on',row?.occurred_on||today(),'date'));
  if(row){
    const category=tSelect('分类','newKind',{milestone:'里程碑',progress:'进度',attempt:'关键尝试',material:'资料'},kind);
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
    if(kind==='material'&&!values.body?.trim()){
      if(!directMaterialURL(values.source))throw Error('请填写资料正文或直接 HTTPS 下载链接。');
      values.body='远程资料引用：使用时按需下载原文件。';
    }
    await api('/projects/entry',row?'PATCH':'POST',{...values,kind,task_id:id,id:row?.id,version:row?.version});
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
  const search=tInput('查找原有记忆','keyword','','search',120,false);
  const choices=node('select');choices.name='ref_id';choices.size=7;choices.required=true;
  const preview=node('small'),existing=new Set(links.map(x=>x.id));
  const update=()=>{
    const term=search.lastChild.value.toLowerCase().trim();choices.replaceChildren();
    for(const r of data.memories){
      if(r.subject!=='self'||state(r)||existing.has(r.id)||r.occurred_on>today())continue;
      if(![r.topic,r.text,r.method].some(x=>x?.toLowerCase().includes(term)))continue;
      choices.add(new Option(r.topic+' · '+r.text.slice(0,60),r.id));
    }
    choices.selectedIndex=-1;preview.textContent=choices.length?'选择一条查看原文':'没有可关联的有效本人记忆';
  };
  search.lastChild.oninput=update;update();
  choices.onchange=()=>preview.textContent=data.memories.find(x=>x.id===choices.value)?.text;
  const id=taskId;
  tDialog('关联已有记忆',[search,choices,preview,node('small','只关联一份原文。原记忆删除、过期或权限撤销后，AI 无法再从这里读到。')],async values=>{
    await api('/projects/entry','POST',{task_id:id,kind:'link',occurred_on:today(),ref_id:values.ref_id});
    taskTerm='';taskFacets={};taskTab='link';
  });
}

function taskBanner(title,subtitle,tag,action){
  const panel=tBox('taskHero',tBox('tHeading',node('small',tag),node('h1',title),node('p',subtitle)));
  if(action)panel.append(action);
  return panel;
}
function taskCard(t){
  const card=tButton('',()=>chooseTask(t.id),'tCard');
  card.append(tBox('taskLine',node('span',taskStatus[t.status],'tBadge'),node('small',t.id)),
    node('strong',t.title),node('p',t.goal),node('small',(t.target_on?t.target_on+' · ':'')+t.total+' 条内容　进入任务 →'));return card;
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
  if(r.next_step)b.append(node('p','下次继续　'+r.next_step,'tGap'));
  if(r.approach)b.append(node('p','当时的做法　'+r.approach));
  if(r.gap)b.append(node('p','暴露的问题　'+r.gap,'tGap'));
  if(r.reason)b.append(node('small',r.reason));
  if(r.source)b.append(node('small',r.source));
  if(r.matched_term)b.append(node('small','资料中使用的名称 · '+r.matched_term));
  // Fetch only a saved owner material by its ID/version. Server never trusts an arbitrary URL parameter.
  if(kind==='material'&&!expired&&r.version&&directMaterialURL(r.source)){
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
function taskHighlights(result){
  const box=tBox('tHighlights');
  const jump=async(id)=>{
    const requested=taskId;
    const r=await api('/projects/read','POST',{task_id:requested,id});
    if(requested===taskId&&view==='projects')taskEntry(r.kind,r);
  };
  const link=(label,id)=>tButton(label,e=>submit(e.currentTarget,()=>jump(id)));
  if(result.milestones.length){
    const section=tBox('tPanel',node('strong','阶段目标'));
    for(const m of result.milestones)section.append(link(
      milestones[m.milestone_state]+' · '+m.title+(m.due_on?'　'+m.due_on:''),m.id));
    box.append(section);
  }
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
    taskArea.replaceChildren(taskBanner('长任务','把目标、关键尝试和参考资料放在一起，让下一次对话接得上。','PROJECTS   /   任务空间',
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
    const progress=result.progress;
    const latest=tBox('tLatest',node('small','当前进度'+(progress?'  ·  '+progress.occurred_on:'')),
      node('strong',progress?.title||'还没有进度记录'),node('p',progress?.body||'记下做到哪一步，下次好接着继续。'));
    if(progress?.next_step)latest.append(node('p','下次从这里继续 · '+progress.next_step,'tResumeTarget'));
    const actions=tBox('taskLine',tButton('＋ 记录进度',()=>taskEntry('progress'),'primary'),
      tButton('记一次尝试',()=>taskEntry('attempt')),tButton('导入资料',()=>taskEntry('material')),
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
    taskArea.replaceChildren(top,hero,latest,actions,taskHighlights(result),searchBar,tabs,
      node('small',taskCloudStatus,'taskCloudStatus'),
      ...rows.map(r=>taskRow(r,t)));
    if(taskTab==='archive')taskArea.insertBefore(node('small','这些题默认不交给 AI。可打开原文，改为长期保留或自行删除。'),taskArea.querySelector('.taskRow'));
    if(!rows.length)taskArea.append(node('p',taskTerm?'任务和普通库均未查到证据，请尝试更短的关键词。':'这里还没有记录。','tEmpty'));
  }catch(e){if(turn===taskTurn){taskArea.replaceChildren(tButton('返回长任务',()=>chooseTask('')));report(e)}}
}
