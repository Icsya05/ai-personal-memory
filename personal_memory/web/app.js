'use strict';
const $ = s => document.querySelector(s);
const paths = {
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
const kinds={preference:'偏好',goal:'目标',skill:'能力',experience:'经历',decision:'决定',time:'时间',constraint:'限制条件',unclassified:'未分类'};
const labels={...views,...kinds,connect:'AI 连接'};
const editor=$('#editor'), fields=$('#editForm').elements, grant=$('#grantForm').elements;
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
    related={strategy:result.strategy,hits:new Map(result.evidence.map((x,i)=>[x.id,{i,version:x.version}]))};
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
  (document.querySelector('dialog[open]')||document.body).append(box);
  box.textContent=msg; box.hidden=false;
  toastTimer=setTimeout(()=>box.hidden=true,3500);
}
async function api(path,method='GET',body){
  const res=await fetch(path,{method,headers:{Authorization:'Bearer '+key,'Content-Type':'application/json'},body:JSON.stringify(body)});
  const result=await res.json();
  if (!res.ok){
    if (res.status===409 && path.startsWith('/memories')) throw Error('记录已更新，请关闭编辑页并刷新后再试。');
    if (result.error.includes('valid_until')) throw Error('有效期不能早于发生日期。');
    if (result.error.includes('fact labels')) throw Error('事实标签可使用小写英文、数字和点、横线或下划线分隔。');
    throw Error(result.error);
  }
  return result;
}
function report(err){toast(err instanceof TypeError?'连接中断，请重新打开记忆库。':err.message)}
function today(){const d=new Date();return new Date(d-d.getTimezoneOffset()*60000).toISOString().slice(0,10)}
function state(m){return m.superseded?'已替换':m.valid_until&&m.valid_until<today()?'已过期':''}
function fromNotion(m){
  return m?.app==='owner' && /^https:\/\/app\.notion\.com\/p\/[0-9a-f]{32}$/.test(m.source_id);
}
function source(m){return fromNotion(m)?'Notion':m.app==='owner'?'我':data.connections.find(g=>g.id===m.app)?.name||m.app}
function matches(m,k){
  if(k==='all')return true;
  if(k==='notion')return fromNotion(m);
  if(k==='mine')return m.app==='owner'&&!fromNotion(m);
  if(k==='ai')return m.app!=='owner';
  if(k==='history')return Boolean(state(m));
  return k===m.kind;
}
function go(k){
  resetRecall();
  view=k; query.value=''; topic.value='';
  if(innerWidth<=860)document.body.classList.remove('collapsed');
  render();
}
for(const [k,label] of Object.entries({...views,...kinds})){
  const b=node('button');
  b.setAttribute('aria-label',label);
  const glyph=icon(k); glyph.setAttribute('class',k);
  b.append(glyph,label,node('small')); b.onclick=()=>go(k);
  $(k in kinds?'#categories':'#views').append(b); menu[k]=b;
  if(k in kinds)fields.kind.add(new Option(label,k));
}
function render(){
  const connecting=view==='connect';
  $('#links').hidden=$('#add').hidden=!connecting;
  $('#recall').hidden=connecting;
  $('#library').hidden=$('#new').hidden=$('.search').hidden=connecting;
  $('#connect').classList.toggle('active',connecting);
  $('#current').textContent=$('h1').textContent=labels[view];
  for(const [k,b] of Object.entries(menu)){
    b.classList.toggle('active',k===view);
    b.lastChild.textContent=data.memories.filter(m=>matches(m,k)).length;
  }
  menu.notion.hidden=view!=='notion'&&!data.memories.some(fromNotion);
  if(connecting)return connections();
  const term=query.value.trim().toLowerCase();
  $('#recap').hidden=!related;
  sort.parentElement.hidden=!!related;
  if(related)$('#recap span').textContent=(related.strategy==='hybrid'?'本机向量 + 关键词':'关键词')+' · 按相关性展示最多 20 条有效本人记忆';
  const rows=data.memories.filter(m=>matches(m,view)&&(!topic.value||m.topic===topic.value)&&
    (related?related.hits.get(m.id)?.version===m.version:
      [m.topic,m.text,m.method,m.fact_key,kinds[m.kind],source(m)].some(t=>t?.toLowerCase().includes(term))))
    .sort((a,b)=>related?related.hits.get(a.id).i-related.hits.get(b.id).i:b[sort.value].localeCompare(a[sort.value]));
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
    const label=node('span'), tag=node('div',kinds[m.kind],'tag '+m.kind);
    label.append(tag);
    const when=sort.value==='occurred_on'?m.occurred_on:new Date(m.updated_at).toLocaleDateString('sv-SE');
    const info=[source(m),state(m)].filter(Boolean).join(' · ');
    if(grid)b.append(label,text,node('span',info+'　'+when,'meta'));
    else b.append(text,label,node('span',info,'meta'),node('span',when,'meta'),icon('right',15));
    b.onclick=()=>edit(m); list.append(b);
  }
}
let generation=0;
async function refresh(){
  const turn=++generation, next=await api('/state');
  if(turn!==generation)return;
  data=next; $('#dbPath').textContent=data.path;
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
function edit(m){
  current=m; dirty=false;
  $('#editForm').reset();
  const fresh={kind:view in kinds?view:'unclassified',subject:'self',occurred_on:today(),topic:topic.value};
  for(const key of ['topic','text','kind','subject','occurred_on','valid_until','method','fact_key'])
    fields[key].value=(m||fresh)[key]||'';
  $('details').open=!!(m?.method||m?.fact_key);
  $('#remove').hidden=!m;
  const origin=$('#origin'), imported=fromNotion(m);
  origin.hidden=!imported;
  const link=origin.querySelector('a');
  if(imported)link.href=m.source_id;
  else link.removeAttribute('href');
  $('#source').textContent=m?[state(m),imported?'来自 Notion':'记录者 '+source(m),
    imported?'':'来源 '+m.source_id,'版本 '+m.version].filter(Boolean).join(' · '):'';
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
    if(current){
      body.version=current.version;
      if(current.text!==body.text && current.method===body.method)delete body.method;
      await api('/memories/'+current.id,'PATCH',body);
    }else await api('/memories','POST',body);
    editor.close(); dirty=false;
    if(!current||view!=='notion')go('all');
    await refresh(); toast('记忆已保存');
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
    const actions={remember:'上次写入',recall:'上次查询',check_evidence:'上次核对证据'};
    const status=g.last_used_at?actions[g.last_tool]+' · '+new Date(g.last_used_at).toLocaleString('zh-CN'):'尚无成功调用';
    detail.append(node('br'),node('small',status,g.last_used_at?'experience':''));
    del.onclick=()=>{
      if(confirm('撤销「'+g.name+'」的访问权限？已写入的记忆会保留。'))submit(del,async()=>{
        await api('/connections/'+g.id,'DELETE'); await refresh(); toast('已撤销连接');
      });
    };
    row.append(icon('plug',22),detail,node('div','','spacer'),del); box.append(row);
  }
}
function hint(){
  $('#scopeHint').textContent=grant.scope.value==='selected'?'在记忆编辑页勾选这个连接，就能分享单条记忆。':'这个连接可以查到之前和以后记录的所有有效本人记忆。';
}
$('#add').onclick=()=>{$('#grantForm').reset();hint();$('#grant').showModal()};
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
    config=await api('/connections','POST',Object.fromEntries(new FormData(e.target)));
    $('#grant').close(); format(); $('#secret').showModal(); await refresh();
  });
};
$('#secret').onclose=()=>{config=null;$('#config').value=''};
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
$('#local').onclick=()=>$('#disk').showModal();
$('#refresh').onclick=()=>refresh().then(()=>toast('已刷新')).catch(report);
$('#connect').onclick=()=>go('connect');
$('#new').onclick=()=>edit(null);
document.onkeydown=e=>{
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&!document.querySelector('dialog[open]')){
    e.preventDefault(); if(view==='connect')go('all'); query.focus();
  }
};
window.onfocus=()=>{if(!document.querySelector('dialog[open]'))refresh().catch(report)};
async function watch(){
  try{
    const ping=await api('/ping');
    if(!document.hidden&&!document.querySelector('dialog[open]')&&ping.revision!==data.revision)
      await refresh();
  }catch(e){report(e)}
  finally{setTimeout(watch,document.hidden?30000:4000)}
}
setTimeout(watch,4000);
refresh().catch(report);
