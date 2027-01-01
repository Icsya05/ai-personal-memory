'use strict';
const $ = s => document.querySelector(s);
const paths = {
  phone:'M7 2h10q2 0 2 2v16q0 2-2 2H7q-2 0-2-2V4q0-2 2-2m3 16h4',
  profile:'M12 12a4 4 0 1 0 0-8 4 4 0 1 0 0 8M4 21a8 7 0 0 1 16 0',
  practice:'M5 4h14v16H5zM9 8h6m-6 4h6m-6 4h3', notes:'M3 4h7l2 3h9v13H3zM8 12h8m-8 4h5',
  plans:'M4 4h16v17H4zM9 2v4m6-4v4M4 9h16m-12 5 3 3 5-5',
  notion:'M5 3h10l4 4v14H5zM14 3v5h5M9 17v-6l6 6v-6',
  panel:'M3 4h18v16H3zM9 4v16', search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',
  plus:'M12 5v14M5 12h14', x:'M6 6l12 12M6 18 18 6', right:'m9 6 6 6-6 6',
  refresh:'M20 10a8 8 0 1 0-2 8M20 4v6h-6', sort:'M7 4v16m-4-4 4 4 4-4M12 5h9m-9 5h6m-6 5h3',
  list:'M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11', grid:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  plug:'M8 3v5m8-5v5M5 8h14v3a7 7 0 0 1-14 0zM12 18v3', drive:'M3 13l3-9h12l3 9v7H3zM3 13h18M7 16.5h1m3 0h1',
  folder:'M3 5h7l2 3h9v12H3z', copy:'M8 8h12v13H8zM4 16V3h12', trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
  all:'m3 7 9-4 9 4-9 4zM3 12l9 4 9-4M3 17l9 4 9-4', mine:'m4 15 12-12 5 5-12 12-6 1zM13 6l5 5',
  ai:'M12 2c1 7 2 9 9 10-7 1-8 3-9 10-1-7-2-9-9-10 7-1 8-3 9-10M4 2v4M2 4h4',
  history:'M4 10a8 8 0 1 1 1 7M4 4v6h6m2-3v6l3 2',
  preference:'M12 20 4 12C-2 5 7 0 12 7c5-7 14-2 8 5z', goal:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  skill:'M12 6Q7 3 3 5v14q4-2 9 1 5-3 9-1V5q-4-2-9 1v14', experience:'M5 7h14a2 2 0 0 1 2 2v10H3V9a2 2 0 0 1 2-2M9 7V4h6v3M3 12h18M12 12v2',
  decision:'m12 3 9 9-9 9-9-9zM9 12l2 2 4-4', time:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 6v6l4 2',
  constraint:'M5 3v18M19 3v18M2 9h6m8 6h6M12 3v18M9 6h6', unclassified:'M3 12l4-8h10l4 8v8H3zM3 12h6l1 3h4l1-3h6'
};
function icon(key,size=18) {
  const el=document.createElementNS('http://www.w3.org/2000/svg','svg');
  el.setAttribute('aria-hidden','true');
  el.setAttribute('width',size); el.setAttribute('height',size);
  el.setAttribute('viewBox','0 0 24 24');
  el.innerHTML='<path d="'+paths[key]+'" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"/>';
  return el;
}
function node(tag,text='',className='') {
  const el=document.createElement(tag);
  el.textContent=text; el.className=className;
  return el;
}
document.querySelectorAll('[data-icon]').forEach(el=>el.prepend(icon(el.dataset.icon)));
const views={all:'全部记忆',mine:'我记录的',ai:'AI 记录的',notion:'Notion 导入',history:'历史记忆'};
const sections={profile:'个人档案',practice:'题目与作答',notes:'知识笔记',plans:'计划与任务'};
const kinds={background:'背景',exercise:'题目',knowledge:'知识',task:'任务',preference:'偏好',goal:'目标',skill:'能力',experience:'经历',decision:'决定',time:'时间',constraint:'限制条件',unclassified:'未分类'};
Object.assign(paths,{background:paths.profile,exercise:paths.practice,knowledge:paths.notes,task:paths.plans});
const labels={...views,...sections,...kinds,connect:'AI 连接',projects:'长任务'};
const editor=$('#editor'), fields=$('#editForm').elements, grant=$('#grantForm').elements;
const doc=m=>data.documents?.[m?.id];
const menu={}, query=$('#query'), topic=$('#topic'), sort=$('#sort');
let related=null, requestNumber=0;
function resetRecall(){
  requestNumber++;
  related=null;
  $('#recall').disabled=false;
}
async function recall(){
  const input=query.value.trim();
  if(!input){query.focus();toast('输入一段线索，再按回车');return}
  const turn=++requestNumber;
  $('#recall').disabled=true;
  $('#recap').hidden=false;
  $('#recap span').textContent='正在本机查找相关记忆…';
  try{
    const result=await api('/recall','POST',{query:input});
    if(turn!==requestNumber)return;
    related={strategy:result.strategy,hits:new Map(result.evidence.map((x,i)=>[x.id,{i,version:x.version,reason:x.reason,practice:x.practice}]))};
    view='all'; topic.value='';
  }catch(e){report(e)}
  finally{if(turn===requestNumber){$('#recall').disabled=false;render()}}
}
let view='all', layout='list', data={memories:[],connections:[]}, current, config, toastTimer, dirty=false;
const key=location.hash.slice(1) || sessionStorage.keyForLibrary;
sessionStorage.keyForLibrary=key;
history.replaceState(null,'','/');
function toast(msg){
  clearTimeout(toastTimer);
  const box=$('#toast');
  (document.querySelector('dialog[open]:not(#updateNotice)')||document.body).append(box);
  box.textContent=msg; box.hidden=false;
  toastTimer=setTimeout(()=>box.hidden=true,3500);
}
async function api(path,method='GET',body){
  const res=await fetch(path,{method,headers:{Authorization:'Bearer '+key,'Content-Type':'application/json'},body:JSON.stringify(body)});
  const result=await res.json();
  if (!res.ok){
    if (res.status===409 && result.error==='memory version changed') throw Error('记录已更新，请关闭编辑页并刷新后再试。');
    if (result.error.includes('valid_until')) throw Error('有效期不能早于发生日期。');
    if (result.error.includes('fact labels')) throw Error('事实标签可使用小写英文、数字和点、横线或下划线分隔。');
    throw Error(result.error);
  }
  if(method!=='GET'&&!path.startsWith('/cloud/')&&!path.startsWith('/update/')&&!['/projects/view','/projects/read','/projects/extract','/projects/labels','/projects/handoff','/projects/milestone-page','/projects/stage-children','/projects/local-materials/list'].includes(path))dispatchEvent(new Event('shiyi-write'));
  return result;
}
function report(err){toast(err instanceof TypeError?'连接中断，请重新打开记忆库。':err.message)}
function today(){const d=new Date();return new Date(d-d.getTimezoneOffset()*60000).toISOString().slice(0,10)}
function state(m){return (data.task_inactive||[]).includes(m.id)?'任务结束，已失效':m.superseded?'已替换':m.valid_until&&m.valid_until<today()?'已过期':m.shadowed?'当前未采用':''}
function fromNotion(m){
  return m?.app==='owner' && /^https:\/\/app\.notion\.com\/p\/[0-9a-f]{32}$/.test(m.source_id);
}
function source(m){return fromNotion(m)?'Notion':m.app==='owner'?'我':data.connections.find(g=>g.id===m.app)?.name||m.app}
function displayKind(m){return doc(m)?.group==='practice'&&m.kind==='experience'?'exercise':m.kind}
function matches(m,k){
  if(k==='history')return Boolean(state(m));
  if(m.superseded||m.shadowed||(data.task_inactive||[]).includes(m.id))return false;
  if(k==='all')return true;
  if(k in sections)return (doc(m)?.group||({exercise:'practice',knowledge:'notes',task:'plans'})[m.kind]||'profile')===k;
  if(k==='notion')return fromNotion(m);
  if(k==='mine')return m.app==='owner'&&!fromNotion(m);
  if(k==='ai')return m.app!=='owner';
  return k===displayKind(m);
}
function go(k){
  resetRecall();
  view=k; query.value=''; topic.value='';
  if(innerWidth<=860)document.body.classList.remove('collapsed');
  render();
}
for(const [k,label] of Object.entries({...views,...sections,...kinds})){
  const b=node('button');
  b.setAttribute('aria-label',label);
  const glyph=icon(k); glyph.setAttribute('class',k);
  b.append(glyph,label,node('small')); b.onclick=()=>go(k);
  $(k in kinds?'#categories':k in sections?'#sections':'#views').append(b); menu[k]=b;
  if(k in kinds)fields.kind.add(new Option(label,k));
}
const profileFields=['background','goal','skill','preference','time','constraint','decision'];

function earlierProfileRecord(record){
  if(!record?.valid_until||record.superseded||record.subject!=='self'||record.kind==='preference'||
     !profileFields.includes(record.kind)||!record.fact_key?.startsWith('profile.')||!record.topic_id)return null;
  const [latest,previous]=data.memories.filter(r=>r.subject==='self'&&r.topic_id===record.topic_id&&
    r.kind===record.kind&&r.fact_key===record.fact_key&&!r.superseded&&!r.valid_until&&
    r.occurred_on<record.occurred_on).sort((a,b)=>b.occurred_on.localeCompare(a.occurred_on));
  return latest&&latest.occurred_on!==previous?.occurred_on?latest:null;
}

function openSummaryPreview(title,lines,optional=[]){
  const dialog=node('dialog','','fdShare taskDialog');
  const text=node('textarea');text.readOnly=true;text.rows=7;text.setAttribute('aria-label','待分享文字');
  const status=node('p','');status.setAttribute('role','status');
  const options=node('div','','fdShareOptions');
  const checks=optional.map(([label,value])=>{
    const checkbox=node('input');checkbox.type='checkbox';
    const field=node('label');field.append(checkbox,label);options.append(field);
    return [checkbox,value];
  });
  const update=()=>{
    text.value=[...lines,...checks.filter(([box])=>box.checked).map(([,value])=>value)].join('\n');
    status.textContent='';
  };
  for(const [checkbox] of checks)checkbox.onchange=update;
  update();
  const close=node('button','关闭');close.onclick=()=>dialog.close();
  const copy=node('button','复制摘要','primary');
  copy.onclick=async()=>{
    try{await navigator.clipboard.writeText(text.value);status.textContent='已复制摘要。';}
    catch{status.textContent='无法访问剪贴板，可选中文字手动复制。';}
  };
  const titleNode=node('h2',title);titleNode.id='fd-share-title';dialog.setAttribute('aria-labelledby',titleNode.id);
  dialog.append(titleNode,node('p','请核对即将复制的内容。只包含下方预览中的字段。'),
    options,text,status,node('div','','fdActions'));
  dialog.lastChild.append(close,copy);
  dialog.addEventListener('close',()=>dialog.remove(),{once:true});
  document.body.append(dialog);dialog.showModal();
}

// The overview is an explicitly designated background record, not an inferred score.
function isPersonalOverview(r){
  return r.kind==='background'&&(r.fact_key==='profile.global.overview'||
    r.topic==='个人概览｜新对话入口');
}

const portraitLabel=kind=>kind==='skill'?'能力观察':kinds[kind];
let portraitKind='',portraitPage=0;
function portrait(rows){
  const box=$('#portrait');
  box.replaceChildren();
  box.hidden=view!=='profile'||Boolean(related);
  if(box.hidden)return;
  const current=rows.filter(r=>r.subject==='self'&&!r.deleted&&!r.restoring&&!state(r)&&r.occurred_on<=today()&&profileFields.includes(r.kind))
    .sort((a,b)=>b.occurred_on.localeCompare(a.occurred_on)||b.updated_at.localeCompare(a.updated_at)||a.id.localeCompare(b.id));
  const byKind=new Map();
  for(const r of current){
    if(!byKind.has(r.kind))byKind.set(r.kind,[]);
    byKind.get(r.kind).push(r);
  }
  const filters=node('div','','fdFilters');
  filters.setAttribute('role','group');filters.setAttribute('aria-label','画像分类');
  const cards=node('div','','fdProfileRecords');
  const history=node('button','查看历史');history.onclick=()=>go('history');
  const share=node('button','分享画像摘要');
  const sourced=current.filter(fromNotion).length;
  share.onclick=()=>openSummaryPreview('分享画像摘要',['画像记录摘要','有效本人记录 '+current.length+' 条'],
    byKind.size?[['附上类别统计',profileFields.filter(k=>byKind.has(k)).map(k=>portraitLabel(k)+' '+byKind.get(k).length+' 条').join(' · ')]]:[]);
  const hero=node('div','','fdHero fdProfileHero');
  const metrics=node('div','','fdMetrics');
  metrics.append(node('strong',String(current.length),'fdNumber'),node('span','条当前有效本人记录'));
  const actions=node('div','','fdActions');actions.append(history,share);
  const heading=node('div');
  heading.append(node('h2','当前画像'),metrics,node('p',sourced?'其中 '+sourced+' 条有 Notion 导入出处':'点击记录可查看时间和保存来源'));
  hero.append(heading,actions);
  function paint(){
    if(portraitKind&&!byKind.has(portraitKind))portraitKind='';
    const visible=portraitKind?byKind.get(portraitKind):current, size=6;
    portraitPage=Math.min(portraitPage,Math.max(0,Math.ceil(visible.length/size)-1));
    filters.replaceChildren();
    for(const [kind,label,count] of [
      ['', '全部',current.length],...profileFields.filter(k=>byKind.has(k)).map(k=>[k,portraitLabel(k),byKind.get(k).length])
    ]){
      const button=node('button',label+' '+count);
      button.setAttribute('aria-pressed',String(kind===portraitKind));
      button.onclick=()=>{portraitKind=kind;portraitPage=0;paint();filters.querySelector('[aria-pressed="true"]')?.focus();};
      filters.append(button);
    }
    cards.replaceChildren();
    if(!visible.length)cards.append(node('p','当前筛选下没有有效的本人记录。','fdEmpty'));
    for(const r of visible.slice(portraitPage*size,(portraitPage+1)*size)){
      const card=node('button','','fdRecord');
      const origin=fromNotion(r)?'Notion 导入':r.app==='owner'?'我记录的':source(r)||'来源未记录';
      card.append(node('span',portraitLabel(r.kind)+' · '+r.topic,'fdRecordLabel'),
        node('strong',r.text),node('small',r.occurred_on+' · '+origin+(r.valid_until?' · 有效至 '+r.valid_until:'')));
      card.onclick=()=>edit(r);
      cards.append(card);
    }
    if(visible.length>size){
      const page=node('div','','fdPager');
      const previous=node('button','上一页'),next=node('button','下一页');
      previous.disabled=portraitPage===0;next.disabled=(portraitPage+1)*size>=visible.length;
      previous.onclick=()=>{portraitPage--;paint();cards.firstElementChild?.focus()};
      next.onclick=()=>{portraitPage++;paint();cards.firstElementChild?.focus()};
      page.append(previous,node('small','第 '+(portraitPage+1)+' / '+Math.ceil(visible.length/size)+' 页'),next);
      cards.append(page);
    }
  }
  // Keep the entry used by AI visible without mixing it into evidence or sharing it by default.
  const overview=current.find(isPersonalOverview);
  box.append(hero);
  if(overview){
    const panel=node('section','','fdOverview');
    const label=node('small','个人概览 · 初步印象');
    const title=node('h3','个人概览');
    const body=node('p',overview.text,'fdOverviewText');
    const open=node('button','查看或编辑概览');
    open.onclick=()=>edit(overview);
    panel.append(label,title,body,node('small',overview.occurred_on+' · '+(source(overview)||'来源未记录')+' · 可随记录更新'),open);
    box.append(panel);
  }
  box.append(filters,cards);paint();
}

function render(){
  const connecting=view==='connect',tasks=view==='projects';
  $('#taskNav').classList.toggle('active',tasks);
  $('#taskNav small').textContent=data.projects?.length||'';
  $('#projects').hidden=!tasks;
  $('.headline').hidden=tasks;
  $('#links').hidden=$('#add').hidden=!connecting;
  $('#recall').hidden=connecting||tasks;
  $('#library').hidden=$('#new').hidden=$('.search').hidden=connecting||tasks;
  $('#connect').classList.toggle('active',connecting);
  $('#current').textContent=$('h1').textContent=labels[view];
  for(const [k,b] of Object.entries(menu)){
    b.classList.toggle('active',k===view);
    const n=data.memories.filter(m=>matches(m,k)).length;
    b.lastChild.textContent=n;
    b.hidden=k in kinds && n===0 && view!==k;
  }
  menu.notion.hidden=view!=='notion'&&!data.memories.some(fromNotion);
  $('#summary').textContent=connecting?'独立授权 · 随时撤销':'本机保存 · '+data.connections.filter(x=>x.active).length+' 个授权连接';
  if(tasks)return renderProjects();
  if(connecting)return connections();
  const term=query.value.trim().toLowerCase();
  $('#recap').hidden=!related;
  sort.parentElement.hidden=!!related;
  if(related)$('#recap span').textContent=(related.strategy==='hybrid'?'本机向量 + 关键词':'关键词')+' · 按相关性展示最多 20 条有效本人记忆';
  const rows=data.memories.filter(m=>matches(m,view)&&(!topic.value||m.topic===topic.value)&&
    (related?related.hits.get(m.id)?.version===m.version:
      [m.topic,m.text,m.method,m.fact_key,kinds[displayKind(m)],source(m),doc(m)?.body,doc(m)?.properties?.关键词].some(t=>t?.toLowerCase().includes(term))))
    .sort((a,b)=>related?related.hits.get(a.id).i-related.hits.get(b.id).i:b[sort.value].localeCompare(a[sort.value]));
  portrait(rows);
  $('#count').textContent=rows.length+' 条';
  const list=$('#rows'), grid=layout==='grid';
  $('#list').classList.toggle('active',!grid); $('#grid').classList.toggle('active',grid);
  list.className=grid?'cards':''; list.replaceChildren();
  $('.empty').hidden=rows.length>0;
  if(!rows.length){
    const first=!data.memories.length&&!term;
    $('.empty h2').textContent=first?'从第一条记忆开始':'没有找到记忆';
    $('.empty p').textContent=first?'亲手记下一段经历，或连接 AI，让它在对话中帮你记录。':'换个关键词或回到全部记忆看看。';
    $('#emptyAction').textContent=first?'连接 AI':'查看全部记忆';
    $('#emptyAction').onclick=()=>go(first?'connect':'all');
    return;
  }
  if(!grid){
    const head=node('div','','line head');
    ['主题与内容','分类','来源',sort.value==='occurred_on'?'发生日期':'最近更新'].forEach((t,i)=>head.append(node('span',t,i>1?'meta':'')));
    list.append(head);
  }
  for(const m of rows){
    const b=node('button','',grid?'card':'line'), text=node('div');
    text.append(node('b',m.topic,'title'),node('span',m.text,'preview'));
    const hit=related?.hits.get(m.id);
    if(hit?.reason){
      const p=hit.practice;
      const note=p?' · '+p.independent_days+' 天独立完成'+(p.needs_review?' · 需要复核':''):'';
      text.append(node('small',hit.reason+note,'matchReason'));
    }
    const kind=displayKind(m);
    const label=node('span'), tag=node('div',kinds[kind],'tag '+kind);
    const tile=node('i','','tile '+kind); tile.append(icon(kind,20));
    label.append(tag);
    const when=sort.value==='occurred_on'?m.occurred_on:new Date(m.updated_at).toLocaleDateString('sv-SE');
    const info=[source(m),state(m)].filter(Boolean).join(' · ');
    if(grid)b.append(tile,label,text,node('span',info+'　'+when,'meta'));
    else b.append(tile,text,label,node('span',info,'meta'),node('span',when,'meta'),icon('right',15));
    b.onclick=()=>edit(m); list.append(b);
  }
}
let generation=0;
async function refresh(){
  const turn=++generation, next=await api('/state');
  if(turn!==generation)return;
  data=next; $('#dbPath').textContent=data.path;
  $('#local').classList.toggle('backupWarning',!!data.backup_error);
  $('#local').title=data.backup_error||'管理还原点和加密副本';
  if(data.backup_error)$('#local').setAttribute('aria-label','备份与恢复 · 部分备份未完成');
  else $('#local').removeAttribute('aria-label');
  const prev=topic.value;
  topic.replaceChildren(new Option('全部主题','')); $('#topics').replaceChildren();
  for(const t of new Set(data.memories.map(m=>m.topic))){
    topic.add(new Option(t,t)); $('#topics').append(new Option(t,t));
  }
  topic.value=prev; if(!topic.value)topic.selectedIndex=0;
  render();
}
function share(){
  const box=$('#sharing'); box.replaceChildren();
  if(fields.subject.value!=='self'){box.append(node('small','此记录不会进入 AI 主动检索。'));return}
  for(const g of data.connections.filter(g=>g.active)){
    const l=node('label'), c=node('input');
    c.type='checkbox'; c.value=g.id;
    const writer=current?.app===g.id;
    c.disabled=writer||g.scope==='all_self';
    c.checked=c.disabled||current?.readers.includes(g.id);
    l.append(c,g.name+(writer?'（记录者）':c.disabled?'（全部本人记忆）':''));
    box.append(l);
  }
  box.append(node('small',box.children.length?'AI 只检索有效的本人记忆。固定授权可在「AI 连接」里撤销。':'当前没有授权给任何 AI。'));
}
function preferenceHint(){
  const pref=fields.kind.value==='preference'&&fields.subject.value==='self';
  $('#preferenceHint').hidden=!pref;
  const topicName=fields.topic.value.trim().toLowerCase();
  const keys=data.memories.filter(m=>m.topic.toLowerCase()===topicName&&m.kind===fields.kind.value&&m.fact_key&&!state(m))
    .map(m=>m.fact_key);
  $('#knownFacts').replaceChildren(...[...new Set(keys)].map(k=>new Option(k,k)));
}
function edit(m){
  current=m; dirty=false;
  $('#editForm').reset();
  const raw=doc(m), panel=$('#document');
  panel.hidden=!raw;panel.open=false;
  panel.querySelector('pre').textContent=raw?.body||'该页仅含属性。';
  const props=panel.querySelector('dl');props.replaceChildren();
  for(const [k,v] of Object.entries(raw?.properties||{})){
    if(!v||['id','url'].includes(k)||k.endsWith('is_datetime'))continue;
    props.append(node('dt',k.replace(/^date:|:start$/g,'')),node('dd',String(v)));
  }
  const kind=({practice:'exercise',notes:'knowledge',plans:'task'})[view]||(view in kinds?view:'unclassified');
  const fresh={kind,subject:kind==='knowledge'?'reference':'self',occurred_on:today(),topic:topic.value};
  for(const key of ['topic','text','kind','subject','occurred_on','valid_until','method','fact_key'])
    fields[key].value=(m||fresh)[key]||'';
  preferenceHint();
  $('#extra').open=!!(m?.method||m?.fact_key);
  $('#remove').hidden=!m;
  const origin=$('#origin'), imported=fromNotion(m);
  origin.hidden=!imported;
  const link=origin.querySelector('a');
  if(imported)link.href=m.source_id;
  else link.removeAttribute('href');
  $('#source').textContent=m?[state(m),imported?'来自 Notion':'记录者 '+source(m),
    imported?'':'来源 '+m.source_id,'版本 '+m.version].filter(Boolean).join(' · '):'';
  const baseline=$('#profileBaseline'), earlier=earlierProfileRecord(m);
  baseline.hidden=!earlier;baseline.open=false;
  baseline.querySelector('p').textContent=earlier?.text||'';
  baseline.querySelector('small').textContent=earlier?'记录于 '+earlier.occurred_on+' · 记录者 '+source(earlier)+
    ' · AI 可见范围由授权决定。':'';
  $('#taskBacklinks')?.remove();
  const linkedTasks=(data.task_links?.[m?.id]||[]).map(id=>data.projects.find(t=>t.id===id)).filter(Boolean);
  if(linkedTasks.length){
    const links=node('div','','taskLine');
    links.id='taskBacklinks';
    links.append(node('small','所属长任务'));
    for(const task of linkedTasks)links.append(tButton(task.title,()=>{
      if(discard()){editor.close();chooseTask(task.id)}
    }));
    $('#source').after(links);
  }
  $('#editTitle').textContent=m?'编辑记忆':'新建记忆';
  $('#save').textContent=m?'保存修改':'保存记忆';
  share(); editor.showModal();
}
function discard(){return !dirty||confirm('放弃还没保存的修改？')}
editor.oncancel=e=>{if(!discard())e.preventDefault()};
editor.onclose=()=>dirty=false;
$('#editForm').oninput=()=>dirty=true;
document.querySelectorAll('.close').forEach(b=>b.onclick=()=>{
  const box=b.closest('dialog'); if(box!==editor||discard())box.close();
});
window.onbeforeunload=e=>{if(dirty){e.preventDefault();e.returnValue=''}};
async function submit(button,action){
  button.disabled=true;
  try{await action()}catch(e){report(e)}finally{button.disabled=false}
}
$('#editForm').onsubmit=e=>{
  e.preventDefault();
  submit($('#save'),async()=>{
    const body=Object.fromEntries(new FormData(e.target));
    if(!body.text.trim()||!body.topic.trim())throw Error('请填写主题和内容。');
    body.readers=Array.from(document.querySelectorAll('#sharing input:checked:not(:disabled)'),c=>c.value);
    for(const field of ['valid_until','fact_key','method'])body[field]=body[field].trim()||null;
    let saved;
    if(current){
      body.version=current.version;
      if(current.text!==body.text && current.method===body.method)delete body.method;
      await api('/memories/'+current.id,'PATCH',body);
    }else saved=await api('/memories','POST',body);
    editor.close(); dirty=false;
    if(!current)go('all');
    await refresh(); toast(saved?.superseded?'已存入历史，已有较新的偏好': '记忆已保存');
  });
};
$('#remove').onclick=()=>{
  if(!confirm('永久删除这条记忆？删除后无法恢复。'))return;
  submit($('#remove'),async()=>{
    await api('/memories/'+current.id,'DELETE',{version:current.version});
    editor.close(); dirty=false; await refresh(); toast('记忆已删除');
  });
};
function connections(){
  const active=data.connections.filter(g=>g.active);
  $('#count').textContent=active.length+' 个';
  const box=$('#grants'); box.replaceChildren();
  for(const g of active){
    const row=node('div','','grant'), detail=node('div'), del=node('button','撤销');
    detail.append(node('b',g.name),node('small',(g.role==='writer'?'读写':'只读')+' · '+(g.scope==='all_self'?'全部有效的本人记忆':'指定和自己写入的记忆')));
    const actions={list:'上次浏览',remember:'上次写入',recall:'上次查询',check_evidence:'上次核对证据',
      task_labels:'上次查询任务标签',task_open:'上次打开任务',task_add:'上次写入长任务',task_recall:'上次查询长任务',task_read:'上次阅读资料'};
    const status=g.last_used_at?actions[g.last_tool]+' · '+new Date(g.last_used_at).toLocaleString('zh-CN'):'尚无成功调用';
    detail.append(node('br'),node('small',status,g.last_used_at?'experience':''));
    del.onclick=()=>{
      if(confirm('撤销「'+g.name+'」的访问权限？已写入的记忆会保留。'))submit(del,async()=>{
        await api('/connections/'+g.id,'DELETE'); await refresh(); toast('已撤销连接');
      });
    };
    const refs=node('button',g.reference_access?'关闭参考资料':'连接参考资料');
    refs.onclick=()=>{
      if(!g.reference_access&&!confirm('允许 '+g.name+' 读取当前及未来有效参考资料'+(g.role==='writer'?'并写入':'')+'？不包含凭证与私人原始属性。'))return;
      submit(refs,async()=>{await api('/connections/'+g.id+'/references','POST',{enabled:!g.reference_access});await refresh();toast('参考资料权限已更新')});
    };
    const tasks=node('button',g.task_access?'关闭全部长任务':'连接全部长任务');
    tasks.onclick=()=>{
      if(!g.task_access&&!confirm('允许 '+g.name+' 读取当前及未来全部长任务'+(g.role==='writer'?'并写入':'')+'？'))return;
      submit(tasks,async()=>{await api('/connections/'+g.id+'/tasks','POST',{enabled:!g.task_access});await refresh();toast('长任务权限已更新')});
    };
    row.append(icon('plug',22),detail,node('div','','spacer'),tasks,refs,del); box.append(row);
  }
}
function hint(){
  $('#scopeHint').textContent=grant.scope.value==='selected'?'在记忆编辑页勾选这个连接，就能分享单条记忆。':'这个连接可以查到之前和以后记录的所有有效本人记忆。';
}
const grantError=$('#grantError');
$('#add').onclick=()=>{$('#grantForm').reset();grantError.hidden=true;hint();$('#grant').showModal()};
$('#grantForm').oninput=()=>grantError.hidden=true;
grant.scope.onchange=hint;
function format(){
  const c=config.config, id='memory_'+config.id.slice(0,10);
  $('#config').value=$('#format').value==='json'?JSON.stringify({mcpServers:{[id]:c}},null,2):
    '[mcp_servers.'+id+']\ncommand = '+JSON.stringify(c.command)+'\nargs = '+JSON.stringify(c.args)+
    '\nenv = { MEMORY_TOKEN = '+JSON.stringify(c.env.MEMORY_TOKEN)+' }';
}
$('#format').onchange=format;
$('#grantForm').onsubmit=e=>{
  e.preventDefault();
  submit(e.submitter,async()=>{
    grantError.hidden=true;
    try{
      const fields=Object.fromEntries(new FormData(e.target));
      fields.reference_access=e.target.elements.reference_access.checked;
      fields.task_access=e.target.elements.task_access.checked;
      config=await api('/connections','POST',fields);
    }catch(error){
      if(error instanceof TypeError)throw error;
      grantError.textContent=error.message;
      grantError.hidden=false;
      return;
    }
    $('#grant').close(); format(); $('#secret').showModal(); await refresh();
  });
};
$('#secret').onclose=()=>{config=null;$('#config').value=''};
mountMemoryRules($('#memoryRules'), async text=>{
  try{
    await navigator.clipboard.writeText(text);
    toast('已复制通用规则');
  }catch{
    const preview=$('#memoryRules textarea');
    preview.hidden=false;
    preview.select();
    toast('请按 Ctrl+C 复制规则');
  }
},toast);
$('#copy').onclick=async()=>{
  try{await navigator.clipboard.writeText($('#config').value);toast('配置已复制')}
  catch{$('#config').select();toast('请按 Ctrl+C 复制')}
};
$('#recall').onclick=recall;
$('#literal').onclick=query.oninput=()=>{resetRecall();render()};
query.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)recall()};
topic.onchange=sort.onchange=render;
for(const id of ['grid','list'])$('#'+id).onclick=()=>{layout=id;render()};
$('#toggle').onclick=$('#shade').onclick=()=>document.body.classList.toggle('collapsed');

$('#refresh').onclick=()=>refresh().then(()=>toast('已刷新')).catch(report);
$('#connect').onclick=()=>go('connect');
$('#new').onclick=()=>edit(null);
document.onkeydown=e=>{
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&!document.querySelector('dialog[open]:not(#updateNotice)')){
    e.preventDefault(); if(view==='connect'||view==='projects')go('all'); query.focus();
  }
};
window.onfocus=()=>{if(!document.querySelector('dialog[open]:not(#updateNotice)'))refresh().catch(report)};
async function watch(){
  try{
    const ping=await api('/ping');
    if(!document.hidden&&!document.querySelector('dialog[open]:not(#updateNotice)')&&ping.revision!==data.revision)
      await refresh();
  }catch(e){report(e)}
  finally{setTimeout(watch,document.hidden?30000:4000)}
}
setTimeout(watch,4000);
fields.topic.oninput=preferenceHint;
fields.subject.onchange=()=>{share();preferenceHint()};
fields.kind.onchange=()=>{
  if(fields.kind.value==='knowledge'){fields.subject.value='reference';share()}
  preferenceHint()
};
let pairId;
const pairing=$('#pairForm'), paired=$('#paired');
$('#phone').onclick=async()=>{
  try{
    const status=await api('/phone');
    pairId=status.active;
    pairing.elements.address.replaceChildren(...status.addresses.map(ip=>new Option(ip,ip)));
    if(!status.addresses.length&&!pairId){toast('没有找到局域网地址，请连接 Wi-Fi 后重试');return}
    pairing.hidden=!!pairId;paired.hidden=!pairId;
    if(!pairId){$('#pairCode').value='';pairing.reset()}
    $('#pair').showModal();
  }catch(e){report(e)}
};
pairing.onsubmit=e=>{
  e.preventDefault();
  submit(e.submitter,async()=>{
    const result=await api('/phone','POST',{address:pairing.elements.address.value,role:pairing.elements.mobileRole.value,scope:pairing.elements.mobileScope.value,name:'安卓手机 · '+Date.now().toString().slice(-5)});
    pairId=result.id;pairing.hidden=true;paired.hidden=false;
    $('#pairCode').value=result.code;
    const qr=$('#qr'), matrix=result.matrix;
    qr.width=qr.height=matrix.length*6;
    const ctx=qr.getContext('2d');ctx.fillStyle='white';ctx.fillRect(0,0,qr.width,qr.height);ctx.fillStyle='#151639';
    matrix.forEach((row,y)=>row.forEach((bit,x)=>{if(bit)ctx.fillRect(x*6,y*6,6,6)}));
    await refresh();
  })
};
$('#copyPair').onclick=async()=>{try{await navigator.clipboard.writeText($('#pairCode').value);toast('已复制')}catch{$('#pairCode').select()}};
$('#unpair').onclick=()=>submit($('#unpair'),async()=>{
  await api('/connections/'+pairId,'DELETE');$('#pairCode').value='';$('#pair').close();await refresh();toast('已断开手机')
});
function landscape(){
  let s='<defs><linearGradient id="dawn" x2="1" y2=".18"><stop stop-color="#37309b"/><stop offset=".38" stop-color="#5751cc"/><stop offset=".73" stop-color="#9285fa"/><stop offset="1" stop-color="#f5adbe"/></linearGradient><radialGradient id="halo"><stop stop-color="#ffd9a8"/><stop offset="1" stop-color="#ffb28e" stop-opacity="0"/></radialGradient></defs><path fill="url(#dawn)" d="M0 0h1200v190H0z"/><ellipse fill="url(#halo)" cx="843" cy="100" rx="236" ry="132"/><circle cx="843" cy="96" r="53" fill="#ffefd0"/>';
  for(let i=0;i<60;i++)s+='<circle cx="'+(320+i*313%880)+'" cy="'+(i*89%122)+'" r="'+(.45+i%3*.25)+'" fill="white" opacity=".67"/>';
  ['#a287f0','#7a71dc','#514ac0','#3937a5','#292581'].forEach((color,j)=>{
    function curve(t){
      let d='';
      for(let x=0;x<=1200;x+=6){
        const y=109+j*20+Math.sin(x/87+j*1.27+t/96)*26+Math.cos(x/49-j*.83)*9+Math.sin(x/193+j)*20+t;
        d+=(x?'L':'M')+x+' '+y.toFixed(1);
      }
      return d;
    }
    s+='<path d="'+curve(0)+'V250H0Z" fill="'+color+'"/>';
    for(let k=0;k<14;k++)s+='<path d="'+curve(k*4)+'" fill="none" stroke="#e0d8ff" stroke-width=".7" opacity="'+(k===0?.5:.19)+'"/>';
  });
  $('#landscape').innerHTML=s;
}
landscape();
refresh().catch(report);
