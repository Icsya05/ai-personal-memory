// Same owner-only reference archive UI on Windows and Android.
(() => {
'use strict';
const button=document.getElementById('referenceOpen');
if(!button)return;
const phone=typeof Handset!=='undefined';
const call=(op,payload)=>phone?run({read:'referenceArchive',save:'referenceSave',remove:'referenceRemove'}[op],payload):
  api('/references/'+{read:'archive',save:'save',remove:'remove'}[op],op==='read'?'GET':'POST',payload);
const make=(name,text='',cls='')=>{const n=document.createElement(name);n.textContent=text;n.className=cls;return n};
const action=(text,fn,cls='')=>{const b=make('button',text,cls);b.type='button';b.onclick=fn;return b};
const dialog=make('dialog','','referenceLibrary');dialog.id='referenceLibrary';
const heading=make('div','','referenceHeading');
heading.append(make('h2','参考资料'),action('关闭',()=>closeLibrary()));
const status=make('p','','referenceStatus');status.setAttribute('role','status');
const body=make('div','','referenceBody');
dialog.append(heading,status,body);document.body.append(dialog);
let state,editing=false,dirty=false,turn=0,offset=0,query='';
function report(e){status.textContent=e instanceof Error?e.message:'参考资料操作失败';}
function closeLibrary(){if(!dirty||confirm('放弃未保存的修改？'))dialog.close()}
dialog.addEventListener('cancel',e=>{if(dirty&&!confirm('放弃未保存的修改？'))e.preventDefault()});
dialog.addEventListener('close',()=>{editing=false;dirty=false;turn++});
const day=()=>new Date().toISOString().slice(0,10);
function list(){
  editing=false;dirty=false;body.replaceChildren();
  const toolbar=make('div','','referenceToolbar'),search=make('input');
  search.type='search';search.placeholder='搜索标题、正文或来源';search.value=query;
  search.oninput=()=>{query=search.value;offset=0;renderRows()};
  toolbar.append(search,action('新建资料',()=>editor(null),'primary'));
  const items=make('div','','referenceRows');
  body.append(toolbar,items);
  function renderRows(){
    items.replaceChildren();
    const q=query.trim().toLocaleLowerCase();
    const rows=(state?.rows||[]).filter(r=>!r.deleted&&(!q||[r.topic,r.text,r.body,r.section].some(v=>String(v||'').toLocaleLowerCase().includes(q))))
      .sort((a,b)=>String(b.updated_at).localeCompare(String(a.updated_at)));
    status.textContent=rows.length+' 份资料'+(state?.excluded_credentials?' · '+state.excluded_credentials+' 份凭证资料仅留在原始本地库':'');
    for(const r of rows.slice(offset,offset+30)){
      const row=action('',()=>editor(r),'referenceRow');
      row.append(make('strong',r.topic),make('small',[r.section||'参考资料',r.occurred_on,r.valid_until&&r.valid_until<day()?'已过期':''].filter(Boolean).join(' · ')),
        make('p',Array.from(r.text||r.body||'').slice(0,100).join('')));
      items.append(row);
    }
    if(!rows.length)items.append(make('p','没有匹配的参考资料。'));
    if(offset||rows.length>offset+30){
      const pager=make('div','','referenceToolbar');
      const prev=action('上一页',()=>{offset=Math.max(0,offset-30);renderRows()});prev.disabled=offset===0;
      const next=action('下一页',()=>{offset+=30;renderRows()});next.disabled=rows.length<=offset+30;
      pager.append(prev,make('span',(offset+1)+'–'+Math.min(offset+30,rows.length)),next);items.append(pager);
    }
  }
  renderRows();
}
function editor(row){
  editing=true;dirty=false;body.replaceChildren();status.textContent='参考正文与个人事实分开保存。';
  const form=make('form','','referenceForm');form.noValidate=false;
  const add=(label,key,value,max,area=false,type='text')=>{
    const wrap=make('label',label),f=make(area?'textarea':'input');
    if(!area)f.type=type;f.name=key;f.value=value||'';f.maxLength=max;
    if(['topic','text','body','occurred_on'].includes(key))f.required=true;
    if(area)f.rows=key==='body'?12:3;
    wrap.append(f);form.append(wrap);
  };
  add('标题','topic',row?.topic,150);add('来源或分类','section',row?.section,150);
  add('简短摘要','text',row?.text,8000,true);add('参考正文','body',row?.body,1500000,true);
  add('记录日期','occurred_on',row?.occurred_on||day(),10,false,'date');
  add('有效期（可选）','valid_until',row?.valid_until,10,false,'date');
  const buttons=make('div','','referenceToolbar');
  const save=make('button','保存','primary');save.type='submit';
  buttons.append(action('返回资料列表',()=>{if(!dirty||confirm('放弃未保存的修改？'))list()}),save);
  if(row)buttons.append(action('删除资料',async()=>{
    if(!confirm('确定删除这份参考资料？同步后其他新版设备也会移除此条；原始导入档案不被改写。'))return;
    try{const ack=await call('remove',{stamp:state.stamp,id:row.id});if(!ack?.ok)throw Error('资料已变化，请重新打开。');dirty=false;editing=false;await refresh();dispatchEvent(new Event('shiyi-write'))}catch(e){report(e)}
  },'danger'));
  form.append(buttons);form.oninput=()=>dirty=true;
  form.onsubmit=async e=>{
    e.preventDefault();save.disabled=true;
    try{
      const fields=Object.fromEntries(new FormData(form));
      const payload={...fields,kind:row?.kind||'knowledge',stamp:state.stamp,...(row?{id:row.id}:{})};
      const ack=await call('save',payload);
      if(!ack?.ok)throw Error('资料已在另一处修改，请保留本次内容并重新打开。');
      dirty=false;editing=false;await refresh();dispatchEvent(new Event('shiyi-write'));
    }catch(e){report(e)}finally{save.disabled=false}
  };
  body.append(form);
}
async function refresh(){
  if(!dialog.open||editing)return;
  const current=++turn;
  try{
    const data=await call('read');
    if(current!==turn||!dialog.open||editing)return;
    state=data;list();
  }catch(e){if(current===turn)report(e)}
}
window.refreshReferenceLibrary=refresh;
window.closeReferenceLibrary=()=>{if(!dialog.open)return false;closeLibrary();return true};
button.onclick=()=>{if(!dialog.open){query='';offset=0;dialog.showModal()}refresh()};
})();
