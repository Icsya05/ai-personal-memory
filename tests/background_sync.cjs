'use strict';
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=fs.readFileSync(require('node:path').join(__dirname,'../personal_memory/web/cloud.js'),'utf8');
const tail=source.slice(source.indexOf('function wake('),source.lastIndexOf('})()'));
function scenario(phone){
  const events={};
  const env={phone,active:{key:'fixture'},busy:false,wakePending:false,document:{hidden:true,addEventListener(){}},sync:()=>{},calls:0,
      perform(fn){if(fn===env.sync)env.calls++},addEventListener:(name,fn)=>events[name]=fn,setInterval(){},clearTimeout(){},setTimeout(){}};
  vm.runInNewContext(tail,env);
  env.calls=0;
  events['online']?.({type:'online'});assert.equal(env.calls,0);
  events['shiyi-resume']?.({type:'shiyi-resume'});assert.equal(env.calls,0);
  events['shiyi-background-pulse']?.({type:'shiyi-background-pulse'});
  assert.equal(env.calls,phone?0:1);
  env.active={};events['shiyi-background-pulse']?.({});assert.equal(env.calls,phone?0:1);
  env.active={key:'fixture'};env.busy=true;events['shiyi-background-pulse']?.({});assert.equal(env.wakePending,phone?false:'background');
}
scenario(false);scenario(true);
console.log('PASS only explicit Windows background heartbeat wakes hidden authenticated sync; ordinary events and Android do not');
