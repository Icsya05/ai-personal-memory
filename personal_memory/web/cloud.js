// Shared by the desktop owner page and Android. No network traffic until opt-in.
(() => {
'use strict'
const bytes=s=>new TextEncoder().encode(s)
function b64(data){
  let out='', buf=new Uint8Array(data)
  for(let i=0;i<buf.length;i+=16384) out+=String.fromCharCode(...buf.subarray(i,i+16384))
  return btoa(out)
}
const un64=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0))
const digest=async data=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes(data))),
  v=>v.toString(16).padStart(2,'0')).join('')
async function derive(pass,binding){
  const raw=await crypto.subtle.importKey('raw',bytes(pass),'PBKDF2',false,['deriveBits'])
  return b64(await crypto.subtle.deriveBits({name:'PBKDF2',salt:bytes('shiyi-v1/'+binding),
    hash:'SHA-256',iterations:600000},raw,256))
}
// A recovery code is an alternate representation of the protected vault key.
// It is never uploaded or recorded; normal account authentication is still required.
async function makeRecoveryCode(key,binding){
  const raw=un64(key)
  if(raw.length!==32||b64(raw)!==key||typeof binding!=='string'||!binding.includes('/'))throw Error('无效恢复密钥')
  const token=key.replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'')
  const check=(await digest('shiyi-recovery-v1/'+binding+'/'+token)).slice(0,12)
  return 'SYR1-'+token+'-'+check
}
async function readRecoveryCode(code,binding){
  const match=/^SYR1-([A-Za-z0-9_-]{43})-([a-f0-9]{12})$/.exec(code.trim())
  if(!match)throw Error('恢复码格式不正确')
  const key=match[1].replace(/-/g,'+').replace(/_/g,'/')+'='
  if(await makeRecoveryCode(key,binding)!==code.trim())throw Error('恢复码不属于此账号，或有输入错误')
  return key
}
const LEGACY_CAPACITY=4*1024*1024, LARGE_CAPACITY=16*1024*1024
const capacityFor=cloud=>cloud?.max_payload_bytes===LARGE_CAPACITY?LARGE_CAPACITY:LEGACY_CAPACITY
const sizeLimit=s=>s.capacityBytes===LARGE_CAPACITY?LARGE_CAPACITY:LEGACY_CAPACITY
const clearLimit=s=>sizeLimit(s)*3/2
async function readMemoryCloud(rpc,known){
  let cloud=await rpc('shiyi_read',{known})
  if(cloud.requires_capacity&&cloud.rev!==known){
    if(capacityFor(cloud)!==LARGE_CAPACITY)throw Error('云端版本需要较新客户端。')
    cloud=await rpc('shiyi_read_capacity',{known})
    if(capacityFor(cloud)!==LARGE_CAPACITY)throw Error('云端容量配置不一致，已停止同步。')
  }
  return cloud
}
async function gzipBytes(input,unpack=false,maxClear=6*1024*1024){
  const Codec=unpack?globalThis.DecompressionStream:globalThis.CompressionStream
  if(!Codec)throw Error('当前环境不支持压缩同步，请升级浏览器或系统 WebView。')
  const reader=new Blob([input]).stream().pipeThrough(new Codec('gzip')).getReader()
  const chunks=[]
  let size=0
  try{
    for(;;){
      const {value,done}=await reader.read()
      if(done)break
      size+=value.length
      if(size>maxClear)throw Error('同步内容超过 '+(maxClear/1048576)+' MiB，请先整理本机记录。')
      chunks.push(value)
    }
  }finally{await reader.cancel()}
  const result=new Uint8Array(size)
  let off=0
  for(const bytes of chunks){result.set(bytes,off);off+=bytes.length}
  return result
}
async function crypt(s,rev,input,encrypt){
  const limit=sizeLimit(s),maxClear=clearLimit(s)
  if(!encrypt&&(typeof input!=='string'||input.length>limit))throw Error('云端密文超过 '+(limit/1048576)+' MiB，已暂停同步。')
  const key=await crypto.subtle.importKey('raw',un64(s.key),'AES-GCM',false,['encrypt','decrypt'])
  const data=encrypt?null:un64(input)
  const iv=encrypt?crypto.getRandomValues(new Uint8Array(12)):data.slice(0,12)
  const options={name:'AES-GCM',iv,additionalData:bytes('shiyi-v1/'+s.binding+'/'+rev)}
  if(encrypt){
    // Keep the original schema and omit only fields that default identically on old clients.
    const rows=input.map(r=>{
      if(r.deleted)return r
      const m={...r}
      for(const k of ['method','valid_until','fact_key','superseded'])if(!m[k])delete m[k]
      return m
    })
    let clear=bytes(JSON.stringify({v:1,rows}))
    const oversized=clear.length+28>limit*3/4
    if(oversized&&!s.compressed&&!s.allowCompression)
      throw Error('同步库已超过 '+(limit/1048576)+' MiB。升级所有设备并备份后，可在同步设置允许压缩。')
    if(s.compressed||oversized){
      if(clear.length>maxClear)throw Error('同步内容超过 '+(maxClear/1048576)+' MiB，请先整理本机记录。')
      clear=await gzipBytes(clear,false,maxClear)
      s.compressed=true
    }
    const payload=b64(iv)+b64(await crypto.subtle.encrypt(options,key,clear))
    if(payload.length>limit)throw Error('压缩后的密文仍超过 '+(limit/1048576)+' MiB，本机记录仍会保留。')
    s.payloadSize=payload.length
    return payload
  }
  let clear
  try{clear=await crypto.subtle.decrypt(options,key,data.slice(12))}
  catch{throw Error('无法解密，请核对同步口令。云端数据未被覆盖。')}
  s.payloadSize=input.length
  s.compressed=new Uint8Array(clear)[0]===31
  if(s.compressed)clear=await gzipBytes(clear,true,maxClear)
  const obj=JSON.parse(new TextDecoder().decode(clear))
  if(obj.v!==1 || !Array.isArray(obj.rows)) throw Error('同步格式无法识别，请升级拾忆。')
  return obj.rows
}
function clean(r){
  const id=r.id
  if(!/^[0-9a-f]{32}$/.test(id)) throw Error('无效的记录编号')
  if(r.deleted===true) return {id,deleted:true}
  const out={id}
  for(const [field,max] of Object.entries({topic:150,text:8000,method:300,kind:30,fact_key:80,occurred_on:10,valid_until:10})){
    const value=r[field]??''
    if(typeof value!=='string'||Array.from(value).length>max) throw Error('记录格式不兼容')
    out[field]=value
  }
  if(!out.topic||!out.text||!out.occurred_on) throw Error('记录缺少主题、内容或时间')
  out.superseded=r.superseded===true
  return out
}
async function snapshot(rows){
  const map=new Map(), hashes={}
  for(const row of rows){
    const m=clean(row)
    if(map.has(m.id)) throw Error('记录编号重复')
    map.set(m.id,m)
  }
  await Promise.all([...map].map(async ([id,r])=>{hashes[id]=await digest(JSON.stringify(r))}))
  return {map,hashes}
}
function preference(m){
  if(m.deleted||m.superseded||m.valid_until||!['preference','unclassified'].includes(m.kind))return
  let key=m.fact_key?'key:'+m.fact_key:''
  if(key && m.kind!=='preference')return
  if(!key){
    const match=m.text.normalize('NFKC').trim().toLowerCase().match(/^(?:我(?:现在|如今|已经|最近)?|(?:现在|如今|最近)我?)?(?:不再|不太|很|非常|不)?喜欢([\u3400-\u9fff0-9a-z ]{1,40}?)了?[。.!！]?$/u)
    const target=match?.[1].trim().replace(/ +/g,' ')
    if(!target||/[吗呢吧么]$/.test(target))return
    key='like:'+target
  }
  return m.topic.toLowerCase()+'\n'+key
}
async function merge(local,remote,base,restoring){
  const recovered=new Map()
  const result=new Map(remote.map), copies=[]
  for(const [id,m] of local.map){
    const other=remote.map.get(id), hash=local.hashes[id]
    if(restoring.has(id)){
      // A backup tombstone is not a new request to delete.
      if(m.deleted)continue
      if(other?.deleted){
        // Stable across interrupted commits. Old devices retain the old tombstone.
        let copy=(await digest('restore/'+id+'/'+hash)).slice(0,32)
        while(result.get(copy)?.deleted)copy=(await digest('restore/'+copy+'/'+hash)).slice(0,32)
        if(!local.map.has(copy)){
          if(!result.has(copy))result.set(copy,{...m,id:copy})
          recovered.set(copy,id)
        }
        continue
      }
    }
    if(!other || m.deleted){result.set(id,m);continue}
    if(other.deleted || remote.hashes[id]===hash || (!restoring.has(id)&&base[id]===hash)) continue
    if(!restoring.has(id)&&base[id]===remote.hashes[id]) result.set(id,m)
    else {
      // Same-record concurrent edit. Retain the offline version outside current recall.
      const copy=(await digest('conflict/'+id+'/'+hash)).slice(0,32)
      if(!result.has(copy)&&!local.map.has(copy))result.set(copy,{...m,id:copy,superseded:true})
      copies.push(copy)
    }
  }
  const active=new Map()
  for(const m of result.values()){
    const k=preference(m)
    if(!k)continue
    const prior=active.get(k)
    const restored=recovered.has(m.id)||restoring.has(m.id)
    if(prior && (prior.occurred_on>m.occurred_on ||
       (prior.occurred_on===m.occurred_on&&restored&&remote.map.has(prior.id))))m.superseded=true
    else {if(prior)prior.superseded=true;active.set(k,m)}
  }
  return {...await snapshot([...result.values()]),copies,recovered}
}
const equal=(a,b)=>Object.keys(a).length===Object.keys(b).length && Object.keys(a).every(k=>b[k]===a[k])
async function exchange(s,records,rpc,commit){
  const restoring=new Set(records.filter(r=>r.restoring).map(r=>r.id))
  const local=await snapshot(records.filter(r=>!r.deleted||s.base[r.id]||r.restoring))
  const known=!restoring.size&&equal(local.hashes,s.base)?s.rev:-1
  for(let i=0;i<4;i++){
    const cloud=await readMemoryCloud(rpc,known)
    const capacityBytes=capacityFor(cloud)
    let rev=cloud.rev
    if(!Number.isSafeInteger(rev)||rev<s.rev)throw Error('云端版本回退，已暂停同步。')
    if(rev && rev===known && !cloud.payload)return sizeLimit(s)===capacityBytes?s:{...s,capacityBytes}
    const transfer={...s,capacityBytes}
    const remote=await snapshot(rev?await crypt(transfer,rev,cloud.payload,false):[])
    // A record whose owner changed locally must not be published again.
    for(const r of records)if(r.deleted && remote.map.has(r.id))local.map.set(r.id,{id:r.id,deleted:true})
    const next=await merge(local,remote,s.base,restoring)
    const pushed=!rev || !equal(next.hashes,remote.hashes)
    if(pushed){
      const payload=await crypt(transfer,rev+1,[...next.map.values()],true)
      const put=await rpc(capacityBytes===LARGE_CAPACITY?'shiyi_put_capacity':'shiyi_put',{expected:rev,payload})
      if(!put.ok)continue
      if(put.rev!==rev+1)throw Error('云端回执异常')
      rev=put.rev
    }
    const changes=[...next.map.values()].filter(r=>local.hashes[r.id]!==next.hashes[r.id])
    // Only the native transaction sees recovery metadata.
    for(const r of changes)if(next.recovered.has(r.id))r.recoveredFrom=next.recovered.get(r.id)
    if(!await commit(changes)){
      // A successful upload is the common ancestor only for records actually pushed.
      // Advancing the baseline for uncommitted downloads would undo remote changes.
      const base={...s.base}
      if(pushed)for(const [id,hash] of Object.entries(local.hashes)){
        if(next.hashes[id]===hash)base[id]=hash
      }
      return {...s,base,retry:true}
    }
    return {...transfer,rev,base:next.hashes,conflicts:(s.conflicts||0)+next.copies.length}
  }
  throw Error('另一台设备正在写入，将自动重试。')
}
// Task data never enters the ordinary memory envelope. Only these fields travel.
const headerId=/^T[A-F0-9]{12}$/, entryId=/^[0-9a-f]{32}$/
function taskRow(row){
  const header=headerId.test(row.id)
  if(!header&&!entryId.test(row.id))throw Error('长任务编号无效')
  if(row.deleted===true)return {id:row.id,deleted:true}
  const fields=header?{title:100,goal:2000,status:12,label_rules:4000,target_on:10}:
    {task_id:13,kind:12,title:180,body:row.kind==='material'?1500000:8000,occurred_on:10,
     source:1000,next_step:320,edition:80,valid_until:10,due_on:10,milestone_state:12,stage:20,approach:2000,gap:2000,review:12,knowledge:120,ability:120,method:120,family:120}
  const out={id:row.id}
  for(const [field,max] of Object.entries({...fields,updated_at:64})){
    const val=row[field]??''
    if(typeof val!=='string'||val.length>max*2||Array.from(val).length>max)throw Error('长任务内容超限或格式有误')
    if(val)out[field]=val
  }
  if(!out.title?.trim()||!out.updated_at||!Number.isFinite(Date.parse(out.updated_at)))throw Error('任务缺少名称或时间')
  if(header){
    if(out.target_on&&(out.target_on.startsWith('0000')||!/^\d{4}-\d\d-\d\d$/.test(out.target_on)||!Number.isFinite(Date.parse(out.target_on))||
       new Date(out.target_on).toISOString().slice(0,10)!==out.target_on))throw Error('目标日期无效')
    if(!out.goal?.trim()||!['active','paused','done'].includes(out.status))throw Error('任务缺少目标或状态有误')
  }else{
    if(!headerId.test(out.task_id)||!['attempt','progress','material','milestone'].includes(out.kind)||!out.body?.trim()||
       !/^\d{4}-\d\d-\d\d$/.test(out.occurred_on)||!Number.isFinite(Date.parse(out.occurred_on))||
       new Date(out.occurred_on).toISOString().slice(0,10)!==out.occurred_on)throw Error('任务条目格式无效')
    for(const d of [out.valid_until,out.due_on,out.occurred_on]){
      if(d&&(!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(d)||d.startsWith('0000')||
             !Number.isFinite(Date.parse(d))||new Date(d).toISOString().slice(0,10)!==d))throw Error('记录日期无效')
    }
    if(out.kind==='milestone'){
      if(!['active','planned','done'].includes(out.milestone_state))throw Error('里程碑状态无效')
    }else if(out.due_on||out.milestone_state)throw Error('仅里程碑可填写阶段属性')
    if(out.kind!=='progress'&&out.next_step)throw Error('下次起点仅用于进度')
    if(out.kind!=='material'&&(out.edition||out.valid_until||out.source))throw Error('仅资料可填写版本、有效期和出处')
    if(out.kind==='material'&&out.body.split('\f').length>1000)throw Error('资料请分成不超过 1000 页的章节')
    if(out.kind==='attempt'){
      if(!['独立完成','提示后完成','仍有疑问','看过答案','过程记录'].includes(out.stage)||
         !['normal','keep','resolved','archive'].includes(out.review))throw Error('尝试阶段或归档状态无效')
    }else for(const k of ['review','stage','method','family','knowledge','ability','gap','approach'])delete out[k]
  }
  return out
}
async function taskSnapshot(rows){
  const map=new Map(),hashes={}
  for(const r of rows){
    const row=taskRow(r)
    if(map.has(row.id))throw Error('长任务编号重复')
    map.set(row.id,row)
  }
  for(const row of map.values())if(row.task_id&&(!map.has(row.task_id)||map.get(row.task_id).deleted))
    throw Error('任务条目缺少对应任务，已保留本机内容')
  await Promise.all([...map].map(async([id,row])=>{hashes[id]=await digest(JSON.stringify(row))}))
  return {map,hashes}
}
async function taskMerge(local,remote,base){
  const result=new Map(remote.map),forks=new Map()
  function retain(side,row){
    const parent=row.task_id||row.id
    forks.set((side===local?'local/':'remote/')+parent,{side,parent})
  }
  for(const id of new Set([...local.map.keys(),...Object.keys(base)])){
    const here=local.map.get(id), there=remote.map.get(id)
    const lh=local.hashes[id],rh=remote.hashes[id]
    if(lh===rh||lh===base[id])continue
    if(!here){
      if(there&&!there.deleted&&rh!==base[id])retain(remote,there)
      result.set(id,{id,deleted:true})
    }else if(!there||rh===base[id])result.set(id,here)
    else retain(local,here)
  }
  // An offline addition under a deleted task belongs in a separate, paused copy.
  for(const [id,row] of result){
    if(!row.task_id||!result.get(row.task_id)?.deleted)continue
    if(local.hashes[id]!==base[id]&&local.map.has(id))retain(local,row)
    else if(remote.hashes[id]!==base[id]&&remote.map.has(id))retain(remote,row)
    result.set(id,{id,deleted:true})
  }
  let copies=0
  for(const {parent,side} of forks.values()){
    const header=side.map.get(parent)
    if(!header||header.deleted)throw Error('无法保留冲突副本，已停止写入')
    const children=[...side.map.values()].filter(r=>r.task_id===parent)
    const seed=await digest('task-copy/'+parent+'/'+side.hashes[parent]+'/'+children.map(r=>side.hashes[r.id]).sort().join('/'))
    const id='T'+seed.slice(0,12).toUpperCase()
    if(result.has(id))continue // idempotent retry after upload
    result.set(id,{...header,id,title:'离线副本 · '+Array.from(header.title).slice(0,90).join(''),status:'paused'})
    for(const item of children){
      const key=(await digest(seed+'/'+item.id)).slice(0,32)
      result.set(key,{...item,id:key,task_id:id})
    }
    copies++
  }
  return {...await taskSnapshot([...result.values()]),copies}
}
async function exchangeTasks(s,state,rpc,commit){
  const local=await taskSnapshot(state.rows),base=state.base||{}
  const known=state.base!==null&&equal(local.hashes,base)?state.rev||0:-1
  for(let i=0;i<4;i++){
    const cloud=await rpc('shiyi_task_read',{known})
    let rev=cloud.rev
    if(!Number.isSafeInteger(rev)||rev<(state.rev||0))throw Error('长任务云端版本回退，已停止写入')
    if(rev===known&&!cloud.payload)return {rev,copies:0}
    // Separate authenticated domain, same established vault key and compression limits.
    const transport={binding:s.binding+'/tasks-v1',key:s.key,allowCompression:true}
    const remote=await taskSnapshot(rev?await crypt(transport,rev,cloud.payload,false):[])
    const next=await taskMerge(local,remote,base)
    if(!equal(next.hashes,remote.hashes)){
      const payload=await crypt(transport,rev+1,[...next.map.values()],true)
      const ack=await rpc('shiyi_task_put',{expected:rev,payload})
      if(!ack.ok)continue
      if(ack.rev!==rev+1)throw Error('长任务版本回执异常')
      rev=ack.rev
    }
    const rows=[...next.map.values()].filter(r=>!r.deleted)
    const saved=Object.fromEntries(rows.map(r=>[r.id,next.hashes[r.id]]))
    const changed=!equal(local.hashes,saved)
    if(!await commit({rev,rows,base:saved}))throw Error('本机长任务有新更改，稍后自动重试')
    return {rev,changed,copies:next.copies}
  }
  throw Error('长任务正在另一台设备写入，稍后重试')
}
// Shared owner UI candidate: explicit selection of active local records only.
// The integration MUST pass cloudRead's owner-only output (desktop masks non-self).
// Does not load any actual vault by itself. No token, method, fact_key, grants, or files exported.
const idPattern=/^[a-f0-9]{32}$/;
const uuidPattern=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const dayPattern=/^\d{4}-\d{2}-\d{2}$/;
const encoder=new TextEncoder();
const clip=(s,n)=>Array.from(s).slice(0,n).join('');
function localDate(){
  // Private projection dates use UTC consistently with the server.
  return new Date().toISOString().slice(0,10);
}
function projectionChoices(records,today=localDate()){
  if(!Array.isArray(records)||!dayPattern.test(today))throw Error('无法读取可分享记录。');
  const result=[],seen=new Set();
  for(const r of records){
    if(!r||typeof r!=='object'||!idPattern.test(r.id)||r.deleted||r.superseded||r.restoring||
       (r.subject!==undefined&&r.subject!=='self')||r.valid_until)continue;
    if(typeof r.topic!=='string'||!r.topic.trim()||Array.from(r.topic).length>150||
       typeof r.text!=='string'||!r.text.trim()||typeof r.occurred_on!=='string'||!dayPattern.test(r.occurred_on)||r.occurred_on>today)continue;
    if(seen.has(r.id))throw Error('记录编号冲突，请先检查同步。');
    seen.add(r.id);
    result.push({id:r.id,topic:r.topic,text:clip(r.text,2000),occurred_on:r.occurred_on,truncated:Array.from(r.text).length>2000});
  }
  return result;
}
function makeProjection(records,selected,today=localDate(),{dropMissing=false}={}){
  if(!Array.isArray(selected)||selected.length>100||(!dropMissing&&!selected.length)||
    new Set(selected).size!==selected.length||selected.some(i=>!idPattern.test(i)))throw Error('请选择1至100条独立记录。');
  const byId=new Map(projectionChoices(records,today).map(r=>[r.id,r]));
  const result=[];
  for(const id of selected){
    const r=byId.get(id);
    if(!r){if(dropMissing)continue;throw Error('记录已变更，重新选择后确认。');}
    result.push({id:r.id,topic:r.topic,text:r.text,occurred_on:r.occurred_on});
  }
  if(encoder.encode(JSON.stringify(result)).length>240*1024)throw Error('授权文字较多，请减少本次选择。');
  return result;
}
const activeAccount=s=>!!(s?.key&&s.access&&typeof s.binding==='string'&&s.binding&&typeof s.generation==='string'&&s.generation);
const sameAccount=(a,b)=>activeAccount(b)&&a.binding===b.binding&&a.generation===b.generation&&a.rev===b.rev;
const validateInstance=id=>{if(typeof id!=='string'||!idPattern.test(id))throw Error('私人站点连接编号格式不正确。');return id;};
function validateGrant(g){
  if(!g||!idPattern.test(g.instance)||!uuidPattern.test(g.grant_id)||!Array.isArray(g.ids)||g.ids.length>100||!g.ids.length||
     new Set(g.ids).size!==g.ids.length||g.ids.some(i=>!idPattern.test(i))||
     !Number.isSafeInteger(g.projection_revision)||g.projection_revision<1||
     !Number.isSafeInteger(g.vault_revision)||g.vault_revision<1)throw Error('授权信息异常，请检查版本。');
  return g;
}
// rpc(session,name,args) must delegate to existing cloud.js rpcFor(session),
// which checks the current local account and generation immediately before sending.
function makeNativeConnector({getSession,getVerified,read,readStamp,rpc,date=localDate}){
  async function verify(s,stamp){
    const current=await getSession(),proof=getVerified();
    if(!sameAccount(s,current)||!Number.isSafeInteger(s.rev)||s.rev<1||
       proof?.generation!==s.generation||proof.stamp!==stamp||await readStamp()!==stamp)
      throw Error('请先完成本机记忆同步，再连接或更新私人插件。');
  }
  async function synced(){
    const session=await getSession();
    if(!activeAccount(session))throw Error('请先登录拾忆账号。');
    const snapshot=await read();
    await verify(session,snapshot.stamp);
    return {session,snapshot};
  }
  function safePreview(session,snapshot,ids){
    return {binding:session.binding,generation:session.generation,rev:session.rev,stamp:snapshot.stamp,
      ids:[...ids],records:makeProjection(snapshot.records,ids,date())};
  }
  async function preview(ids){
    const {session,snapshot}=await synced();
    return safePreview(session,snapshot,ids);
  }
  async function create(instance,previous,consented){
    validateInstance(instance);
    if(consented!==true||!previous||!Array.isArray(previous.ids))throw Error('请确认明确分享所选记录。');
    const {session,snapshot}=await synced();
    const fresh=safePreview(session,snapshot,previous.ids);
    if(JSON.stringify(fresh)!==JSON.stringify(previous))throw Error('所选记忆或账号已变化，请重新预览并确认。');
    await verify(session,snapshot.stamp);
    const result=await rpc(session,'shiyi_site_pair_create',{instance_id:instance,known:session.rev,records:fresh.records});
    await verify(session,snapshot.stamp);
    if(!result||typeof result.code!=='string'||!/^[a-f0-9]{64}$/.test(result.code))throw Error('配对码生成失败。');
    return {code:result.code,expires_in:result.expires_in??600};
  }
  async function list(session){
    if(!activeAccount(session))throw Error('请先登录拾忆账号。');
    const data=await rpc(session,'shiyi_site_grants',{});
    if(!Array.isArray(data?.grants)||data.grants.length>8)throw Error('授权列表格式不正确。');
    return data.grants.map(validateGrant);
  }
  async function refresh(){
    const {session,snapshot}=await synced();
    const grants=await list(session);
    let updated=0;
    for(const g of grants){
      if(g.vault_revision===session.rev)continue;
      if(g.vault_revision>session.rev)throw Error('另一设备已更新，请重新同步。');
      await verify(session,snapshot.stamp);
      const records=makeProjection(snapshot.records,g.ids,date(),{dropMissing:true});
      const result=await rpc(session,'shiyi_site_projection_update',{instance_id:g.instance,
        expected_grant:g.grant_id,expected_version:g.projection_revision,known:session.rev,records});
      if(!result?.ok)throw Error('授权记录更新未确认。');
      updated++;
    }
    return updated;
  }
  async function revoke(instance){
    validateInstance(instance);
    const session=await getSession();
    if(!activeAccount(session))throw Error('请先登录拾忆账号。');
    const result=await rpc(session,'shiyi_site_pair_revoke',{instance_id:instance});
    if(!result?.ok)throw Error('撤销未确认。');
    return true;
  }
  return {preview,create,refresh,list:async()=>list(await getSession()),revoke};
}


if(typeof document==='undefined'){module.exports={exchange,derive,exchangeTasks,projectionChoices,makeProjection,makeNativeConnector,makeRecoveryCode,readRecoveryCode};return}
const phone=typeof Handset!=='undefined'
if(phone)window.validateTaskRow=taskRow
const bridge=(op,data)=>phone?run('cloud'+op,data):api('/cloud/'+op.toLowerCase(),data?'POST':'GET',data)
const panel=document.createElement('dialog')
panel.id='cloudPanel'
panel.innerHTML='<div class="syncTop"><h2>账号与同步</h2><button id="syncClose" aria-label="关闭">×</button></div>'+
  '<p id="syncStatus" role="status">本机模式</p>'+
  '<section id="syncLogin"><details id="syncProjectSettings" open><summary>高级项目设置</summary><label>项目连接码<input id="syncProject" placeholder="项目 ID:sb_publishable_…" autocomplete="off" spellcheck="false"></label></details>'+
  '<label>账号邮箱<input id="syncEmail" type="email" autocomplete="email" placeholder="两端使用同一个邮箱"></label>'+
  '<label>登录密码<input id="syncPass" type="password" autocomplete="off" placeholder="至少 8 位"></label>'+
  '<label>独立同步口令<input id="syncSecret" type="password" autocomplete="off" placeholder="至少 10 位，请另外妥善保存"></label>'+
  '<label class="agree"><input type="checkbox" id="syncRecoveryMode">使用恢复码登录（仅已有账号，非注册）</label>'+
  '<p>同步口令和登录密码不同。忘记同步口令，可在仍登录的设备验证账号后取得恢复码；也可使用事先保存的恢复码登录。首次登录会绑定本地库，日常自动同步无需重复输入口令。</p>'+
  '<label class="agree"><input type="checkbox" id="syncConsent">我同意加密同步本机全部本人记忆、历史和后续删除。</label>'+
  '<div class="syncButtons"><button id="syncSignIn">登录并同步</button><button id="syncSignUp">注册账号</button></div>'+
  '<div class="syncButtons"><button id="syncForgot">忘记登录密码？发送重置邮件</button></div>'+
  '<p>找回密码只需填写账号邮箱，不会开启同步，也不能找回独立同步口令。</p></section>'+
  '<section id="syncActive" hidden><p id="syncAccount"></p><p id="syncDetails"></p>'+
  '<section class="taskOpt"><label class="agree"><input id="syncTasks" type="checkbox">同步长任务</label>'+
  '<p>本机所有长任务、进度、作答、别名、资料文字和删除会单独加密同步。原文件、关联关系、对话编号和 AI 授权留在本机。各设备分别开启，关闭后云端副本仍保留。</p>'+
  '<p id="syncTaskInfo" role="status"></p></section>'+
  '<details id="syncRecovery"><summary>忘记同步口令？查看恢复码</summary><p>仍登录的可信设备可在重新验证账号后生成恢复码。它等同于同步口令，请保存在密码管理器或离线安全位置，不要分享。邮箱可找回账号密码，但不能单独解密记忆。</p>'+
  '<label>重新输入账号登录密码<input id="syncRecoveryPass" type="password" autocomplete="off"></label>'+
  '<div class="syncButtons"><button id="syncMakeRecovery">验证并显示恢复码</button></div>'+
  '<div id="syncRecoveryResult" hidden><label>恢复码（60 秒后隐藏）<input id="syncRecoveryCode" type="text" readonly autocomplete="off" spellcheck="false"></label><div class="syncButtons"><button id="syncCopyRecovery">复制恢复码</button><button id="syncHideRecovery">隐藏</button></div><p>新设备登录时，把恢复码填到「独立同步口令」栏。恢复码不会显示原口令，也不能仅凭邮件找回。</p></div></details>'+
  '<div class="syncButtons"><button id="syncNow">立即同步</button><button id="syncExit">退出登录</button></div>'+
  '<p id="syncCapacity"></p><label class="agree"><input id="syncCompress" type="checkbox">容量不足时允许压缩。请先备份，并确认所有设备均已升级到 0.6.0。首次压缩后旧版无法读写此库。</label>'+
  '<p>打开或回到拾忆后自动同步，也可主动点「立即同步」。应用关闭时不会同步。退出后保留本机副本和账号绑定，停止自动同步。</p></section>'+
  '<details><summary>同步范围与设置</summary><p>只使用自己信任的 Supabase 项目。连接码由项目 ID、英文冒号和 Publishable key 组成。项目管理员需先运行 supabase/setup.sql，长任务另需运行 supabase/tasks.sql。请勿输入管理密钥。</p>'+
  '<p>仅在拾忆打开时自动同步。本人记忆包括导入的本人摘要，不含 Notion 原文附件、他人记录、AI 密钥或授权。各设备原有的 AI 访问范围仍然有效。</p>'+
  '<p>同条记录冲突时云端版本生效，本机修改留在历史。普通删除优先。主动恢复备份后，云端已删记录会以新编号恢复，同编号有不同内容时备份版本留在历史。</p></details>'
document.body.append(panel)
const el=id=>document.getElementById('sync'+id)
const defaultProject='' // Optional public client configuration for private builds only.
if(defaultProject){el('Project').value=defaultProject;el('ProjectSettings').open=false}
const entry=document.getElementById('cloudOpen')
function status(msg,warning=false){
  el('Status').textContent=msg
  entry.classList.toggle('syncWarning',warning)
  entry.title=warning?'同步未完成，打开查看原因':msg
}
let active={},busy=false,wakePending=false,last=0,dirtyTimer,verified,siteProjectionReady=false,recoveryTimer
const projectPattern=/^([a-z0-9]{20}):sb_publishable_[A-Za-z0-9_-]{12,200}$/
async function request(s,path,body,auth=false){
  const match=projectPattern.exec(s.project)
  if(!match)throw Error('请检查项目连接码，只接受 Supabase 的公开发布密钥。')
  const headers={'Content-Type':'application/json',apikey:s.project.split(':')[1]}
  if(auth)headers.Authorization='Bearer '+s.access
  const abort=new AbortController(),timeout=setTimeout(()=>abort.abort(),/shiyi_(read|put)_capacity$/.test(path)?60000:15000)
  try{
    const response=await fetch('https://'+match[1]+'.supabase.co/'+path,{
      method:'POST',headers,body:JSON.stringify(body),credentials:'omit',redirect:'error',
      cache:'no-store',referrerPolicy:'no-referrer',signal:abort.signal})
    if(response.status===204)return {}
    let data
    try{data=await response.json()}catch{throw Error('云端响应异常，请检查项目状态。')}
    if(!response.ok){
      if(data.code==='P0001'&&data.message==='shiyi_shared_storage_budget')throw Error('共享云空间暂已达到总容量上限，本机数据保留不变。请稍后重试。');
      if(response.status===429)throw Error('请求次数过多，请稍后重试。')
      if(data.code==='PGRST202'||response.status===404)throw Error('请检查项目连接码和数据库安装脚本。')
      if(path.includes('refresh_token')||response.status===401)throw Error('登录已过期，请退出后重新登录。')
      if(data.error_code==='email_not_confirmed')throw Error('请先点击邮箱里的验证链接。')
      if(path.includes('signup'))throw Error('注册失败，请检查密码强度和项目的邮件发送限制。')
      if(auth)throw Error('云端同步失败，将稍后重试。')
      throw Error('登录失败，请检查账号、密码和邮箱验证状态。')
    }
    return data
  }finally{clearTimeout(timeout)}
}
function tokens(s,auth){
  if(typeof auth?.user?.id!=='string'||!auth.user.id.trim())throw Error('登录信息不完整')
  const binding=s.project.split(':')[0]+'/'+auth.user.id
  if(s.binding&&s.binding!==binding)throw Error('本机库已绑定其他账号，请使用原账号。')
  if(!auth.access_token||!auth.refresh_token)throw Error('登录信息不完整')
  return {...s,binding,email:auth.user.email,access:auth.access_token,refresh:auth.refresh_token,
    expires:Date.now()+auth.expires_in*1000}
}
async function save(state){
  const next={...state,previous:active.generation,generation:b64(crypto.getRandomValues(new Uint8Array(16)))}
  await bridge('Session',next)
  active=next
}
function render(){
  if(!active.key&&typeof resetPrivateSite==='function')resetPrivateSite()
  if(!active.key)clearRecovery()
  el('Active').hidden=!active.key
  el('Login').hidden=!!active.key
  el('Account').textContent=active.email||''
  el('Tasks').checked=!!(active.key&&active.taskEnabled)
  if(!el('Tasks').checked)el('TaskInfo').textContent='仅本机 · 未开启长任务同步'
  document.dispatchEvent(new CustomEvent('task-sync-status',{detail:el('TaskInfo').textContent}))
  el('Capacity').textContent=active.payloadSize?'云端密文 '+(active.payloadSize/1048576).toFixed(2)+' / '+(sizeLimit(active)/1048576)+' MiB'+(active.compressed?' · 已压缩':''):''
  el('Compress').checked=!!(active.allowCompression||active.compressed)
  el('Compress').disabled=!!active.compressed||!globalThis.CompressionStream
  el('Details').textContent='云端版本 '+(active.rev||0)+(active.conflicts?' · 已保留 '+active.conflicts+' 份冲突历史':'')
  if(active.project){
    el('Project').value=active.project
    el('ProjectSettings').open=false
  }else if(active.binding && defaultProject &&
      defaultProject.split(':')[0]!==active.binding.split('/')[0]){
    if(el('Project').value===defaultProject)el('Project').value=''
    el('ProjectSettings').open=true
  }
  el('Project').readOnly=!!active.project
  if(active.email&&!el('Email').value)el('Email').value=active.email
}
const rpcFor=s=>async(name,body)=>{
  // Another window can sign out or disable tasks during fetch/merge/encryption.
  // Native commit checks happen after upload. Check each sync request, including retries.
  const current=await bridge('Session')
  if(!current.key||!s.generation||current.generation!==s.generation||
     current.binding!==s.binding||current.project!==s.project||
     (name.startsWith('shiyi_task_')&&!current.taskEnabled)){
    active=current
    throw Error('账号或同步设置已变更，已停止本次同步。')
  }
  const result=await request(s,'rest/v1/rpc/'+name,body,true)
  if(name==='shiyi_read')siteProjectionReady=result?.site_projection_ready===true
  return result
}
// Owner-controlled private ChatGPT sharing. Isolated candidate; no public plugin needed.
const privateSite=makeNativeConnector({
  getSession:()=>bridge('Session'),getVerified:()=>verified,
  read:()=>bridge('Read'),readStamp:async()=>(await bridge('Stamp')).stamp,
  rpc:(session,name,body)=>rpcFor(session)(name,body)
})
const siteBox=document.createElement('details')
siteBox.id='shiyiPrivateSite'
siteBox.innerHTML='<summary>ChatGPT 私人插件（预览）</summary>'+
  '<p>Plus / Pro 等支持私人 Sites 的计划可连接。仅共享你主动勾选的本人记忆；不共享登录密码、同步口令、原文件或整库。不要选择健康、支付、凭证等敏感信息。临时有效期记录与未来日期记录暂不支持分享到私人插件。</p>'+
  '<p id="siteStatus" role="status">打开此项并加载授权。</p>'+
  '<button id="siteLoad" type="button">加载授权记录与连接</button><div id="siteGrants"></div>'+
  '<label>私人站点连接编号<input id="siteInstance" autocomplete="off" maxlength="32" spellcheck="false" placeholder="来自自己的私人站点"></label>'+
  '<label>搜索可分享的记录<input id="siteSearch" autocomplete="off" placeholder="主题或关键词"></label>'+
  '<p id="siteSelected">已选择 0 条</p><div id="siteChoices"></div>'+
  '<button id="sitePreview" type="button">预览所选记忆</button><div id="sitePreviewRows"></div>'+
  '<label class="agree"><input id="siteConsent" type="checkbox">我确认将预览记录提供给自己的私人 ChatGPT 插件；站点可读取这些选中内容，授权最多30天。同一条记录后续编辑会自动更新共享内容；删除、改成有限期或不再有效会停止共享。可随时在拾忆本页撤销，其余记忆保持独立加密。</label>'+
  '<button id="siteCreate" type="button" disabled>生成一次性配对码</button>'+
  '<label>配对码（10 分钟有效）<input id="siteCode" autocomplete="off" readonly spellcheck="false" placeholder="在自己的私人站点中粘贴，不要发送给他人"></label>'+
  '<button id="siteCopy" type="button" disabled>复制配对码</button>'
el('Active').append(siteBox)
const siteEl=id=>siteBox.querySelector('#site'+id)
let siteRows=[],siteSelected=new Set(),sitePreviewValue=null,siteBusy=false,siteAccount='',siteAutoMark=null
const siteInfo=s=>{siteEl('Status').textContent=s}
function clearSitePreview(){
  sitePreviewValue=null;siteEl('PreviewRows').replaceChildren()
  siteEl('Consent').checked=false;siteEl('Create').disabled=true
  siteEl('Code').value='';siteEl('Copy').disabled=true
}
function resetPrivateSite(){
  siteRows=[];siteSelected.clear();clearSitePreview();siteEl('Choices').replaceChildren()
  siteEl('Grants').replaceChildren();siteEl('Instance').value='';siteEl('Search').value=''
  siteEl('Selected').textContent='已选择 0 条';siteBox.open=false;siteAccount=''
}
function drawSiteChoices(){
  const q=siteEl('Search').value.trim().toLocaleLowerCase()
  const matching=siteRows.filter(r=>!q||(r.topic+' '+r.text).toLocaleLowerCase().includes(q))
  const root=siteEl('Choices');root.replaceChildren()
  for(const r of matching.slice(0,100)){
    const label=document.createElement('label');label.className='siteChoice'
    const checkbox=document.createElement('input');checkbox.type='checkbox';checkbox.checked=siteSelected.has(r.id)
    checkbox.onchange=()=>{
      if(checkbox.checked&&siteSelected.size>=100){checkbox.checked=false;siteInfo('一次最多选择100条；可缩小范围后重选。');return}
      if(checkbox.checked)siteSelected.add(r.id);else siteSelected.delete(r.id)
      clearSitePreview();siteEl('Selected').textContent='已选择 '+siteSelected.size+' 条'
    }
    const text=document.createElement('span');text.textContent=r.topic+' · '+r.occurred_on+' · '+clip(r.text,85)+(r.truncated?'（仅分享前2000字）':'')
    label.append(checkbox,text);root.append(label)
  }
  if(matching.length>100){const p=document.createElement('p');p.textContent='显示前100条，使用搜索查看其他记录。';root.append(p)}
  if(!matching.length){const p=document.createElement('p');p.textContent='没有匹配的有效本人记录。';root.append(p)}
  siteEl('Selected').textContent='已选择 '+siteSelected.size+' 条'
}
function drawSiteGrants(grants){
  const root=siteEl('Grants');root.replaceChildren()
  for(const g of grants){
    const row=document.createElement('div');row.className='siteGrant'
    const info=document.createElement('span')
    info.textContent='连接 '+g.instance.slice(0,8)+'… · '+g.ids.length+' 条 · '+(g.linked?'已配对':'待配对')
    const button=document.createElement('button');button.type='button';button.textContent='撤销此授权'
    button.onclick=()=>siteAction(async()=>{await privateSite.revoke(g.instance);drawSiteGrants(await privateSite.list());siteInfo('已撤销此连接，远程插件之后不可读取。')})
    row.append(info,button);root.append(row)
  }
}
async function siteAction(action){
  if(siteBusy||busy){siteInfo('正在同步，请稍候再试。');return}
  siteBusy=true
  const original=await bridge('Session').catch(()=>null)
  if(!original?.key){siteBusy=false;siteInfo('请先登录拾忆。');return}
  if(siteAccount&&siteAccount!==original.binding)resetPrivateSite()
  siteAccount=original.binding
  try{await action()}
  catch(e){siteInfo(e instanceof Error?e.message:'私人插件暂不可用。')}
  finally{siteBusy=false}
}
siteEl('Load').onclick=()=>siteAction(async()=>{
  const snapshot=await bridge('Read')
  siteRows=projectionChoices(snapshot.records)
  const allowed=new Set(siteRows.map(r=>r.id))
  siteSelected=new Set([...siteSelected].filter(id=>allowed.has(id)))
  clearSitePreview();drawSiteChoices()
  try{drawSiteGrants(await privateSite.list());siteInfo('选择需要共享的记录；现有连接可以随时撤销。')}
  catch{siteInfo('当前服务器尚未安装私人插件接口；记录不会自动上传。')}
})
siteEl('Search').oninput=drawSiteChoices
siteEl('Instance').oninput=clearSitePreview
siteEl('Preview').onclick=()=>siteAction(async()=>{
  clearSitePreview()
  sitePreviewValue=await privateSite.preview([...siteSelected])
  for(const r of sitePreviewValue.records){
    const p=document.createElement('p');p.textContent=r.topic+' · '+r.occurred_on+'：'+r.text
    siteEl('PreviewRows').append(p)
  }
  siteInfo('请检查预览内容，勾选同意后生成配对码。')
})
siteEl('Consent').onchange=()=>{siteEl('Create').disabled=!(sitePreviewValue&&siteEl('Consent').checked)}
siteEl('Create').onclick=()=>siteAction(async()=>{
  if(!sitePreviewValue||!siteEl('Consent').checked)return
  const result=await privateSite.create(siteEl('Instance').value.trim(),sitePreviewValue,true)
  siteEl('Code').value=result.code;siteEl('Copy').disabled=false
  siteEl('Consent').checked=false;siteEl('Create').disabled=true;sitePreviewValue=null
  siteInfo('配对码已生成，在自己的私人站点粘贴并连接；不必发送给 AI 聊天。')
  try{drawSiteGrants(await privateSite.list())}catch{}
})
siteEl('Copy').onclick=async()=>{
  try{await navigator.clipboard.writeText(siteEl('Code').value);siteInfo('已复制一次性配对码。')}
  catch{siteEl('Code').select();siteInfo('请手动复制配对码。')}
}
async function refreshPrivateSiteAfterSync(){
  // A shared snapshot is published only after ordinary sync proves local stamp.
  // Old/self-hosted servers without this API retain normal sync.
  if(!siteProjectionReady||!verified||verified.generation!==active.generation||!active.rev)return
  const now=Date.now()
  if(siteAutoMark?.binding===active.binding&&siteAutoMark.rev===active.rev&&now-siteAutoMark.time<300000)return
  siteAutoMark={binding:active.binding,rev:active.rev,time:now}
  try{
    const updated=await privateSite.refresh()
    if(updated&&siteBox.open)siteInfo('已更新私人插件授权记录。')
  }catch{
    if(siteBox.open)siteInfo('私人插件暂未更新，普通记忆同步不受影响。')
  }
}


async function syncMemories(){
  if(!active.key)return
  if(active.expires<Date.now()+90000)
    await save(tokens(active,await request(active,'auth/v1/token?grant_type=refresh_token',{refresh_token:active.refresh})))
  if(verified?.generation===active.generation && verified.stamp===(await bridge('Stamp')).stamp){
    const cloud=await readMemoryCloud(rpcFor(active),active.rev)
    if(cloud.rev===active.rev){
      const cap=capacityFor(cloud)
      if(sizeLimit(active)!==cap){await save({...active,capacityBytes:cap});verified={stamp:verified.stamp,generation:active.generation}}
      last=Date.now()
      return
    }
  }
  verified=undefined
  const {records,stamp}=await bridge('Read')
  let changed=false
  const next=await exchange(active,records,rpcFor(active),async changes=>{
    const result=await bridge('Commit',{changes,stamp,generation:active.generation})
    changed=result.ok&&changes.length>0
    return result.ok
  })
  if(next.retry){
    delete next.retry
    await save(next)
    clearTimeout(dirtyTimer)
    dirtyTimer=setTimeout(wake,1500)
    throw Error('同步期间本机有修改，将重新合并。')
  }
  if(next!==active)await save(next)
  if(!changed)verified={stamp,generation:active.generation}
  if(changed)await (phone?reloadRows():refresh())
  last=Date.now()
}
let checkedTasks
async function syncTasks(){
  const rpc=rpcFor(active)
  if(checkedTasks?.generation===active.generation){
    const stamp=(await bridge(phone?'Taskstamp':'Stamp')).stamp
    if(stamp===checkedTasks.stamp){
      const remote=await rpc('shiyi_task_read',{known:checkedTasks.rev})
      if(remote.rev===checkedTasks.rev)return checkedTasks.rev
    }
  }
  checkedTasks=undefined
  const state=await bridge('Tasks')
  let stamp=state.stamp
  const result=await exchangeTasks(active,state,rpc,async data=>{
    const ack=await bridge('Taskcommit',{...data,stamp:state.stamp,generation:active.generation})
    stamp=ack.stamp
    return ack.ok
  })
  if(stamp!==undefined)checkedTasks={stamp,rev:result.rev,generation:active.generation}
  if(result.changed){
    if(phone)await refreshTasks()
    else await refresh()
  }
  if(result.copies)el('TaskInfo').dataset.copies=' · 已保留离线副本'
  return result.rev
}
async function sync(){
  if(!active.key)return
  if(active.taskEnabled)el('TaskInfo').textContent='长任务待同步 · 正在连接'
  try{await syncMemories()}catch(error){
    if(active.taskEnabled)el('TaskInfo').textContent='长任务待同步 · 请检查账号和普通记忆同步状态'
    throw error
  }
  if(active.taskEnabled){
    try{
      const rev=await syncTasks()
      el('TaskInfo').textContent='长任务已同步 · 版本 '+rev+(el('TaskInfo').dataset.copies||'')
    }catch(error){
      el('TaskInfo').textContent='长任务待同步 · '+(error instanceof TypeError?'连接失败':error.message)
      throw Error('普通记忆已同步。'+el('TaskInfo').textContent)
    }
  }
  status('已同步 · '+new Date().toLocaleTimeString()+' · 打开时自动更新')
  await refreshPrivateSiteAfterSync()
}
async function forgotPassword(){
  const project=el('Project').value.trim(),email=el('Email').value.trim()
  if(active.key||!panel.open)return
  if(!email||!el('Email').checkValidity())throw Error('请先填写有效的账号邮箱。')
  if(active.binding && project.split(':')[0]!==active.binding.split('/')[0])throw Error('请使用本机绑定的项目。')
  if(!projectPattern.test(project))throw Error('请检查项目连接码。')
  el('Pass').value=el('Secret').value='';el('RecoveryMode').checked=false
  el('Consent').checked=false
  // With no redirect_to or referrer, Auth uses the project's configured Site URL.
  // Never turn a recovery request into a local session or a sync operation.
  try{
    await request({project},'auth/v1/recover',{email})
  }catch(e){
    if(e instanceof TypeError||e.name==='AbortError')throw e
    throw Error('重置请求未完成，请稍后重试或检查邮件服务设置。')
  }
  status('如果该邮箱已注册，请打开最新重置邮件设置登录密码，再回到拾忆登录。独立同步口令不变。')
}
function clearRecovery(){
  clearTimeout(recoveryTimer)
  el('RecoveryPass').value=el('RecoveryCode').value=''
  el('RecoveryResult').hidden=true
}
async function showRecovery(){
  const password=el('RecoveryPass').value
  clearRecovery()
  if(!active.key||!panel.open||password.length<8)throw Error('请在已登录设备上输入账号登录密码')
  const before=active.generation
  const auth=await request({project:active.project},'auth/v1/token?grant_type=password',{email:active.email,password})
  const next=tokens(active,auth)
  const code=await makeRecoveryCode(active.key,active.binding)
  if(before!==active.generation||!panel.open)throw Error('账号已变化，请重新操作')
  await save(next)
  if(!panel.open)return
  el('RecoveryCode').value=code
  el('RecoveryResult').hidden=false
  recoveryTimer=setTimeout(clearRecovery,60000)
  status('已验证账号。请安全保存恢复码。')
}
async function login(register){
  const project=el('Project').value.trim(),email=el('Email').value.trim()
  const password=el('Pass').value,secret=el('Secret').value,recover=el('RecoveryMode').checked
  if(!el('Consent').checked)throw Error('开启前请确认同步范围。')
  if(!email||!el('Email').checkValidity()||password.length<8)throw Error('请填写邮箱和至少 8 位的登录密码。')
  if(secret.trim().length<10||secret===password)throw Error('同步口令至少 10 位，并且应与登录密码不同。')
  if(active.binding && project.split(':')[0]!==active.binding.split('/')[0])throw Error('请使用本机绑定的项目。')
  if(register&&recover)throw Error('恢复码仅用于登录已有账号')
  const auth=await request({project},register?'auth/v1/signup':'auth/v1/token?grant_type=password',{email,password})
  if(!auth.access_token && register){status('请打开最新的验证邮件，确认邮箱后回到拾忆点「登录并同步」。已确认过邮箱可以直接登录。');return}
  // Do not leave another account's password or consent in a bound login panel.
  el('Pass').value=el('Secret').value='';el('RecoveryMode').checked=false
  el('Consent').checked=false
  const s=tokens({...active,project},auth)
  s.key=recover?await readRecoveryCode(secret,s.binding):await derive(secret,s.binding)
  // Read-only sign-in check precedes the first persisted session.
  const remote=await readMemoryCloud((name,args)=>request(s,'rest/v1/rpc/'+name,args,true),-1)
  s.capacityBytes=capacityFor(remote)
  if(recover&&!remote.rev)throw Error('该账号还没有云端加密记忆，不能使用恢复码建立新库，请使用原同步口令。')
  if(remote.rev)await crypt(s,remote.rev,remote.payload,false)
  if(remote.rev<(s.rev||0))throw Error('云端版本回退，已暂停同步。')
  s.base=s.base||{};s.rev=s.rev||0
  await save(s)
  await sync()
}
async function logout(){
  clearRecovery()
  const {project,binding,email,rev,base,conflicts}=active
  const old=active
  await save({project,binding,email,rev,base,conflicts})
  siteProjectionReady=false;siteAutoMark=null
  status('已退出，记忆仍保存在本机。')
  try{await request(old,'auth/v1/logout?scope=local',{},true)}
  catch{status('本机已退出，云端会话未能撤销。')}
}
async function perform(fn){
  if(busy)return
  busy=true
  el('Tasks').disabled=true
  panel.querySelectorAll('.syncButtons button').forEach(b=>b.disabled=true)
  try{
    const work=async()=>{
      active=await bridge('Session')
      if(fn===sync&&!active.key){status(active.binding?'已退出，记忆仍保存在本机。':'本机模式');return}
      el('Status').textContent='正在连接…'
      await fn()
    }
    if(navigator.locks)await navigator.locks.request('shiyi-account',work)
    else await work()
  }catch(e){
    const offline=e instanceof TypeError||e.name==='AbortError'
    status(offline?(active.key?'连接失败，本机数据保留。联网后将自动重试。':'连接失败，请检查网络和项目连接码。'):e.message,!!active.key)
  }finally{
    busy=false;el('Tasks').disabled=false;render()
    panel.querySelectorAll('.syncButtons button').forEach(b=>b.disabled=false)
    if(wakePending){wakePending=false;queueMicrotask(wake)}
  }
}
entry.onclick=()=>{render();panel.showModal()}
el('Close').onclick=()=>panel.close()
panel.addEventListener('close',()=>{el('Secret').value=el('Pass').value='';el('RecoveryMode').checked=false;el('Consent').checked=false;resetPrivateSite();clearRecovery()})
el('SignIn').onclick=()=>perform(()=>login(false))
el('SignUp').onclick=()=>perform(()=>login(true))
el('Forgot').onclick=()=>perform(forgotPassword)
el('MakeRecovery').onclick=()=>perform(showRecovery)
el('HideRecovery').onclick=clearRecovery
el('CopyRecovery').onclick=async()=>{
  const code=el('RecoveryCode').value
  if(!code||el('RecoveryResult').hidden)return
  try{if(phone)Handset.copy(code);else await navigator.clipboard.writeText(code);status('已复制恢复码，请妥善保存。')}
  catch{status('复制失败，可以在恢复码栏手动选择复制。',true)}
}
el('Now').onclick=()=>perform(sync)
el('Tasks').onchange=()=>{
  const on=el('Tasks').checked
  perform(async()=>{
    if(!active.key)return
    await save({...active,taskEnabled:on})
    checkedTasks=undefined
    el('TaskInfo').dataset.copies=''
    await sync()
  })
}
el('Compress').onchange=()=>perform(async()=>{
  if(!active.key||active.compressed)return
  await save({...active,allowCompression:el('Compress').checked})
  await sync()
})
el('Exit').onclick=()=>perform(logout)
function wake(){
  if(document.hidden||!active.key)return
  if(busy){wakePending=true;return}
  perform(sync)
}
addEventListener('focus',wake)
addEventListener('shiyi-resume',wake)
addEventListener('online',wake)
addEventListener('offline',()=>{if(active.key)status('暂时离线，联网后将自动同步。',true)})
document.addEventListener('visibilitychange',wake)
addEventListener('shiyi-write',()=>{clearTimeout(dirtyTimer);dirtyTimer=setTimeout(wake,1400)})
setInterval(()=>{if(Date.now()-last>25000)wake()},30000)
perform(sync)
})()
