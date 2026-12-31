import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {makeV2Connector}=createRequire(import.meta.url)('../personal_memory/web/cloud.js');
const today='2026-12-30',site='d'.repeat(32),grant='f47ac10b-58cc-4372-a567-0e02b2c3d479';
const row=i=>({id:i.toString(16).padStart(32,'0'),topic:'Knowledge',text:'entry '+i,subject:'self',kind:'knowledge',occurred_on:today});
test('explicit full scope preview and newly added record automatically included on verified sync',async()=>{
 let session={binding:'project/user',generation:'g',rev:1,key:'fixture',access:'fixture'};
 let snapshot={stamp:1,records:Array.from({length:170},(_,i)=>row(i+1))};
 const sent=[];
 const connector=makeV2Connector({getSession:async()=>session,getVerified:()=>({generation:session.generation,stamp:snapshot.stamp}),read:async()=>snapshot,readStamp:async()=>snapshot.stamp,date:()=>today,
 rpc:async(s,name,body)=>{sent.push({name,body});if(name==='shiyi_site_v2_begin')return {upload:grant};if(name==='shiyi_site_v2_chunk')return {ok:true};if(name==='shiyi_site_v2_publish')return {ok:true,count:body.record_count,code:'a'.repeat(64)};if(name==='shiyi_site_v2_list')return {grants:[{instance:site,grant_id:grant,scope:'all_self',permission:'writer',vault_revision:1,ids:[],count:170}]};throw Error('unexpected');}});
 const preview=await connector.preview({scope:'all_self',permission:'writer'});
 assert.equal(preview.projection.count,170);
 await assert.rejects(connector.create(site,preview,false));assert.equal(sent.length,0);
 const result=await connector.create(site,preview,true);assert.equal(result.code,'v2-'+'a'.repeat(64));assert.equal(sent.find(x=>x.name==='shiyi_site_v2_publish').body.record_count,170);
 session={...session,rev:2};snapshot={stamp:2,records:[...snapshot.records,row(171)]};
 await connector.refresh();assert.equal(sent.at(-1).body.record_count,171);
});
