'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const src=fs.readFileSync(require('node:path').join(__dirname,'../personal_memory/web/update.js'),'utf8');
class El{
  constructor(tag){this.tag=tag;this.children=[];this.events={};this._text='';this.open=false}
  set textContent(v){this._text=String(v);this.children=[]}
  get textContent(){return this._text+this.children.map(x=>x.textContent).join('')}
  append(...x){this.children.push(...x)}
  setAttribute(){}
  addEventListener(key,fn){this.events[key]=fn}
  show(){this.open=true}
  showModal(){this.open=true}
  close(){this.open=false;this.events.close?.()}
}
const all=e=>[e,...e.children.flatMap(all)];
async function run({mobile=false,enabled=true,latest='0.7.0-preview.10',notice=true,fail=false}={}){
  const body=new El('body'),entry=new El('button');entry.id='updateOpen';body.append(entry);
  const calls=[],timers=[],markup=()=>all(body);
  const state={current:'0.7.0-preview.9',enabled,available:null,size:0,notice:false};
  const found={...state,available:latest,size:3,notice:!!latest&&notice};
  async function call(action,data){
    calls.push({action,data});
    if(action==='info')return state;
    if(action==='check'){if(fail)throw Error('network');return found}
    if(action==='dismiss'){assert.equal(data.version,latest);return {...found,notice:false}}
    if(action==='install'){assert.equal(data.version,latest);return mobile?{permission_required:true}:{launched:true}}
    throw Error(action);
  }
  const ctx={document:{body,getElementById:id=>markup().find(x=>x.id===id),createElement:tag=>new El(tag),
                  querySelector:sel=>sel==='dialog[open]'?markup().find(x=>x.tag==='dialog'&&x.open):null,
                  addEventListener:()=>{}},
    setTimeout:fn=>timers.push(fn),window:mobile?{Handset:{}}:{},confirm:()=>true,
    api:(url,method,data)=>call(url.split('/').pop(),data),run:(op,data)=>call(op.slice(6).toLowerCase(),data)};
  vm.runInNewContext(src,ctx);await timers[0]();
  const banner=markup().find(x=>x.id==='updateNotice'),dialog=markup().find(x=>x.id==='updateDialog');
  assert.equal(!!banner?.open,enabled&&!!latest&&notice&&!fail);
  if(banner?.open){
    await markup().find(x=>x.textContent==='稍后').onclick();
    assert.equal(banner.open,false);
    assert.equal(calls.filter(x=>x.action==='dismiss').length,1);
    await entry.onclick();assert(dialog.open);
    await markup().find(x=>x.textContent==='检查更新').onclick();
    const install=markup().find(x=>x.textContent==='下载并安装');await install.onclick();
    assert(calls.some(x=>x.action==='install'));
  }
  if(!enabled)assert.equal(calls.filter(x=>x.action==='check').length,0);
}
(async()=>{await run();await run({mobile:true});await run({latest:null});await run({notice:false});await run({fail:true});await run({enabled:false});console.log('PASS startup notice: native verified version, both platforms, dismissal, manual install, no false prompts')})().catch(e=>{console.error(e);process.exitCode=1});
