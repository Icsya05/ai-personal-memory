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
const quotaFor=cloud=>{
  const limit=cloud?.account_payload_limit,effective=cloud?.effective_payload_limit;
  if(limit===undefined&&effective===undefined)return {};
  if(!Number.isSafeInteger(limit)||limit<1048576||limit>LARGE_CAPACITY||
     !Number.isSafeInteger(effective)||effective<limit||effective>LARGE_CAPACITY)
    throw Error('云端账号额度配置无效，已暂停同步。');
  return {accountLimit:limit,effectiveLimit:effective};
};
const protocolLimit=s=>s.capacityBytes===LARGE_CAPACITY?LARGE_CAPACITY:LEGACY_CAPACITY;
const sizeLimit=s=>s.associations?2*1024*1024:
  Number.isSafeInteger(s.effectiveLimit)?Math.min(protocolLimit(s),s.effectiveLimit):protocolLimit(s);
// A previously compressed vault can expand well beyond its ciphertext quota.
// Keep the established protocol's decompression ceiling for backward compatibility.
const clearLimit=s=>(s.associations?2*1024*1024:protocolLimit(s))*3/2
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
async function merge(local,remote,base,restoring,temporary=new Set()){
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
      // A copy gets a new ID and would lose the task-only policy.
      if(temporary.has(id))throw Error('临时记忆存在并发修改冲突，已保留两端原记录。')
      // Same-record concurrent edit. Retain the offline version outside current recall.
      const copy=(await digest('conflict/'+id+'/'+hash)).slice(0,32)
      if(!result.has(copy)&&!local.map.has(copy))result.set(copy,{...m,id:copy,superseded:true})
      copies.push(copy)
    }
  }
  const active=new Map()
  for(const m of result.values()){
    if(temporary.has(m.id))continue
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
async function exchange(s,records,rpc,commit,withheld=new Set(),temporary=new Set(),held=new Set(),staged=new Set()){
  // A local-only record must never turn into a tombstone or overwrite a prior upload.
  for(const id of withheld)if(s.base[id]&&!staged.has(id))throw Error('已有云端副本，无法仅在本机更改保留方式。同步已暂停，云端旧授权可能仍可读。')
  // A task-scoped cloud row may be preserved without local installation only if
  // this device has no copy. Existing copies need task reconciliation first.
  if(records.some(r=>held.has(r.id)))throw Error('本机已有任务记录，请开启长任务同步后核对。')
  records=records.filter(r=>!withheld.has(r.id)&&!held.has(r.id))
  const restoring=new Set(records.filter(r=>r.restoring).map(r=>r.id))
  const local=await snapshot(records.filter(r=>!r.deleted||s.base[r.id]||r.restoring))
  // A partial base is not a receipt for the complete vault, even at the
  // same revision. Re-fetch after opt-in, restart, or a policy-only change.
  // An older session without the marker needs one full read, including
  // when all deferred rows have since become durable.
  const known=s.partialVault===false&&!withheld.size&&!held.size&&!restoring.size&&equal(local.hashes,s.base)?s.rev:-1
  for(let i=0;i<4;i++){
    const cloud=await readMemoryCloud(rpc,known)
    const capacityBytes=capacityFor(cloud),quota=quotaFor(cloud)
    let rev=cloud.rev
    if(!Number.isSafeInteger(rev)||rev<s.rev)throw Error('云端版本回退，已暂停同步。')
    if(rev && rev===known && !cloud.payload)return sizeLimit(s)===capacityBytes?s:{...s,capacityBytes}
    const transfer={...s,capacityBytes}
    const raw=rev?await crypt(transfer,rev,cloud.payload,false):[]
    const remote=await snapshot(raw)
    const untouched=new Map(raw.filter(r=>held.has(r.id)).map(r=>[r.id,r]))
    if(staged.size){
      // Publish the retention policy first. Do not upload or import any ordinary
      // rows until its task and association revisions are acknowledged.
      if(rev!==s.rev||[...staged].some(id=>!s.base[id]||remote.hashes[id]!==s.base[id]||remote.map.get(id)?.deleted))
        throw Error('云端记录已变化，无法安全切换保留方式。请先核对。')
      return s
    }
    // A record whose owner changed locally must not be published again.
    for(const r of records)if(r.deleted && remote.map.has(r.id))local.map.set(r.id,{id:r.id,deleted:true})
    for(const id of withheld)if(remote.map.has(id))throw Error('云端已有同编号记录，无法安全合并。已保留本机数据。')
    if(records.some(r=>temporary.has(r.id)&&r.restoring&&remote.map.get(r.id)?.deleted))
      throw Error('临时记忆与云端删除记录冲突，已停止恢复。')
    const next=await merge(local,remote,s.base,restoring,new Set([...temporary,...held]))
    const pushed=!rev || !equal(next.hashes,remote.hashes)
    if(pushed){
      // Preserve extension fields of deferred records rather than round-tripping
      // through the current ordinary-memory schema.
      const payload=await crypt(transfer,rev+1,[...next.map.values()].map(r=>untouched.get(r.id)??r),true)
      const put=await rpc(capacityBytes===LARGE_CAPACITY?'shiyi_put_capacity':'shiyi_put',{expected:rev,payload})
      if(!put.ok)continue
      if(put.rev!==rev+1)throw Error('云端回执异常')
      rev=put.rev
    }
    const changes=[...next.map.values()].filter(r=>!held.has(r.id)&&local.hashes[r.id]!==next.hashes[r.id])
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
    const base={...next.hashes}
    for(const id of held){if(s.base[id])base[id]=s.base[id];else delete base[id]}
    return {...transfer,rev,base,partialVault:held.size>0,conflicts:(s.conflicts||0)+next.copies.length}
  }
  throw Error('另一台设备正在写入，将自动重试。')
}
// Task data never enters the ordinary memory envelope. Only these fields travel.
const headerId=/^T[A-F0-9]{12}$/, entryId=/^[0-9a-f]{32}$/
// A relation is an immutable add with a unique generation. Unlink tombstones
// only that generation, so an explicit re-link can get a fresh identity.
// Older parsers reject the L prefix before any write, including tombstones.
const linkId=/^L[0-9a-f]{32}$/
function taskRow(row){
  if(linkId.test(row.id)){
    if(row.deleted===true)return {id:row.id,deleted:true}
    const {id,task_id,kind,ref_id,occurred_on,updated_at}=row
    if(kind!=='link'||!headerId.test(task_id)||!entryId.test(ref_id)||
      ![id,task_id,ref_id,occurred_on,updated_at].every(x=>typeof x==='string')||
      !/^\d{4}-\d\d-\d\d$/.test(occurred_on)||occurred_on.startsWith('0000')||
      !Number.isFinite(Date.parse(occurred_on))||new Date(occurred_on).toISOString().slice(0,10)!==occurred_on||
      updated_at.length>64||!Number.isFinite(Date.parse(updated_at)))throw Error('任务关联格式无效')
    return {id,task_id,kind,ref_id,occurred_on,updated_at}
  }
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
    if(linkId.test(r.id))throw Error("任务 v1 不能含关联")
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
    if(linkId.test(id))continue // obsolete candidate base metadata cannot generate a v1 tombstone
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
    const children=[...side.map.values()].filter(r=>r.task_id===parent&&r.kind!=='link')
    const seed=await digest('task-copy/'+parent+'/'+side.hashes[parent]+'/'+children.map(r=>side.hashes[r.id]).sort().join('/'))
    const id='T'+seed.slice(0,12).toUpperCase()
    if(result.has(id))continue // idempotent retry after upload
    result.set(id,{...header,id,title:'离线副本 · '+Array.from(header.title).slice(0,90).join(''),status:'paused'})
    const remap=new Map();
    for(const item of children)remap.set(item.id,(await digest(seed+'/'+item.id)).slice(0,32));
    for(const item of children){
      const key=remap.get(item.id),copy={...item,id:key,task_id:id};
      const parent=item.kind==='milestone'&&item.body?.match(/^【所属阶段：([0-9a-f]{32})】\n/);
      if(parent){
        if(!remap.has(parent[1]))throw Error('离线副本缺少所属阶段');
        copy.body='【所属阶段：'+remap.get(parent[1])+'】\n'+item.body.slice(parent[0].length);
      }
      result.set(key,copy)
    }
    copies++
  }
  return {...await taskSnapshot([...result.values()]),copies}
}
// Match Python store.string and SQL task_v1_normalize_fields. New requests
// arrive canonical. Never silently trim a legacy request: its sealed desired
// projection still contains the original fields, so exact ack could never pass.
function checkTaskInboxFields(record){
  const space=/[\p{White_Space}\u001c-\u001f]/u;
  for(const key of ['title','goal','body','next_step','evidence','occurred_on','target_on','due_on']){
    if(!Object.hasOwn(record,key))continue;
    const value=record[key];
    if(typeof value!=='string'||(value&&(space.test(value[0])||space.test(value[value.length-1]))))throw Error('Noncanonical task field');
  }
}
async function planTaskPendingWrites(rows,operations,rev){
  if(!Array.isArray(operations)||!Number.isSafeInteger(rev)||rev<0)throw Error('Invalid task inbox');
  const initial=await taskSnapshot(rows), map=new Map(initial.map), outcomes=[],touched=new Set();
  const object=(x,keys)=>x&&typeof x==='object'&&!Array.isArray(x)&&Object.keys(x).every(k=>keys.includes(k));
  const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  const validDay=x=>typeof x==='string'&&/^\d{4}-\d\d-\d\d$/.test(x)&&!x.startsWith('0000')&&
      Number.isFinite(Date.parse(x))&&new Date(x).toISOString().slice(0,10)===x;
  const headerFor=id=>{const h=map.get(id);if(!headerId.test(id)||!h||h.deleted||h.task_id)throw Error('Task not found');return h};
  for(const op of operations){
    let outcome='conflict';
    try{
      if(!op||!uuidPattern.test(op.request_id)||!Number.isSafeInteger(op.base_rev)||op.base_rev<0||op.base_rev>rev||
         typeof op.queued_at!=='string'||!Number.isFinite(Date.parse(op.queued_at)))throw Error('Invalid operation');
      const stamp=new Date(op.queued_at).toISOString(),r=op.record;
      checkTaskInboxFields(r);
      if(op.operation==='create_task'){
        if(!object(r,['title','goal','occurred_on','target_on','milestones'])||!validDay(r.occurred_on)||
           !Array.isArray(r.milestones)||r.milestones.length>50)throw Error('Invalid plan');
        const id='T'+(await digest('shiyi-task-create-v1/'+op.request_id)).slice(0,12).toUpperCase();
        const requested=[taskRow({id,title:r.title,goal:r.goal,target_on:r.target_on,status:'active',updated_at:stamp})];
        for(let i=0;i<r.milestones.length;i++){
          const m=r.milestones[i];
          checkTaskInboxFields(m);
          if(!object(m,['title','body','milestone_state','due_on'])||!['planned','active'].includes(m.milestone_state))throw Error('Invalid milestone');
          const mid=(await digest('shiyi-task-milestone-v1/'+op.request_id+'/'+i)).slice(0,32);
          requested.push(taskRow({...m,id:mid,task_id:id,kind:'milestone',occurred_on:r.occurred_on,updated_at:stamp}));
        }
        // All-or-nothing. Never overwrite an existing task on a replay or collision.
        if(requested.every(x=>same(map.get(x.id),x)))outcome='applied';
        else if(requested.every(x=>!map.has(x.id))){for(const x of requested)map.set(x.id,x);outcome='applied'}
      }else if(op.operation==='update_task'){
        if(!object(r,['task_id','title','goal','status','target_on'])||Object.keys(r).length<2)throw Error('Invalid task update');
        const h=headerFor(r.task_id),{task_id,...changes}=r;
        const desired=taskRow({...h,...changes,updated_at:stamp});
        if(same(h,desired))outcome='applied';
        else if(op.base_rev===rev&&!touched.has(h.id)){map.set(h.id,desired);touched.add(h.id);outcome='applied'}
      }else if(op.operation==='add_progress'){
        if(!object(r,['task_id','title','body','occurred_on','next_step'])||!validDay(r.occurred_on))throw Error('Invalid progress');
        const h=headerFor(r.task_id),id=op.request_id.replace(/-/g,'');
        const desired=taskRow({...r,id,kind:'progress',updated_at:stamp});
        if(same(map.get(id),desired))outcome='applied';
        else if(h.status==='active'&&!map.has(id)){map.set(id,desired);outcome='applied'}
      }else if(op.operation==='add_material_link'){
        if(!object(r,['task_id','title','source','occurred_on'])||!validDay(r.occurred_on)||
           typeof r.source!=='string'||r.source.length>1000||
           !/^https:\/\/[A-Za-z0-9][A-Za-z0-9.-]*[.][A-Za-z]{2,63}\/[A-Za-z0-9_./%~-]+$/.test(r.source)||
           /^https:\/\/(?:localhost|[^/]*[.]local)\//i.test(r.source))throw Error('Invalid material link');
        const h=headerFor(r.task_id),id=op.request_id.replace(/-/g,'');
        const desired=taskRow({...r,id,kind:'material',body:'已登记下载链接，原文件不在云端。',updated_at:stamp});
        if(same(map.get(id),desired))outcome='applied';
        else if(h.status==='active'&&!map.has(id)){map.set(id,desired);outcome='applied'}
      }else if(op.operation==='set_milestone'){
        if(!object(r,['task_id','entry_id','milestone_state','evidence'])||!entryId.test(r.entry_id)||
           !['planned','active','done'].includes(r.milestone_state))throw Error('Invalid milestone update');
        const h=headerFor(r.task_id),m=map.get(r.entry_id),e=r.evidence??'';
        if(!m||m.deleted||m.task_id!==h.id||m.kind!=='milestone'||typeof e!=='string'||Array.from(e).length>2000||
           (r.milestone_state==='done'&&!e.trim()))throw Error('Invalid milestone evidence');
        const suffix=e?'\n\n完成或状态变更依据：'+e:'';
        if(m.updated_at===stamp&&m.milestone_state===r.milestone_state&&m.body.endsWith(suffix))outcome='applied';
        else if(op.base_rev===rev&&h.status==='active'&&!touched.has(m.id)){
          const desired=taskRow({...m,milestone_state:r.milestone_state,body:m.body+suffix,updated_at:stamp});
          map.set(m.id,desired);touched.add(m.id);outcome='applied';
        }
      }
    }catch{}
    outcomes.push({request_id:op?.request_id,outcome});
  }
  const snapshot=await taskSnapshot([...map.values()]);
  return {rows:[...snapshot.map.values()],outcomes};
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
    const deletedTasks=[...next.map.values()].filter(r=>r.deleted&&headerId.test(r.id)).map(r=>r.id)
    if(!await commit({rev,rows,base:saved,deletedTasks}))throw Error('本机长任务有新更改，稍后自动重试')
    return {rev,changed,copies:next.copies}
  }
  throw Error('长任务正在另一台设备写入，稍后重试')
}
// A generation can only transition from live to retired. Absence is never an
// unlink: old clients, restored backups and out-of-order parents omit edges.
// Versioned, explicit retention registers. Never resolve concurrent choices
// by a device clock. A durable reset is a value, not a missing row.
function retentionMap(rows){
  if(!Array.isArray(rows)||rows.length>100000)throw Error('保留策略格式无效')
  const out=new Map(),id=/^[0-9a-f]{32}$/
  for(const r of rows){
    if(!r||Object.keys(r).sort().join(',')!=='change_id,id,retention'||
      typeof r.id!=='string'||!id.test(r.id)||typeof r.change_id!=='string'||!id.test(r.change_id)||
      !['durable','task_only'].includes(r.retention)||out.has(r.id))throw Error('保留策略格式无效')
    out.set(r.id,{id:r.id,retention:r.retention,change_id:r.change_id})
  }
  return out
}
function sameRetention(a,b){
  const canonical=rows=>JSON.stringify([...retentionMap(rows).values()].sort((x,y)=>x.id.localeCompare(y.id)))
  return canonical(a)===canonical(b)
}
function mergeRetention(local,remote,base){
  const l=retentionMap(local),r=retentionMap(remote),b=retentionMap(base),out=new Map(r)
  const eq=(a,b)=>a===undefined&&b===undefined||!!a&&!!b&&a.retention===b.retention&&a.change_id===b.change_id
  for(const key of new Set([...l.keys(),...b.keys()])){
    const here=l.get(key),there=r.get(key),before=b.get(key)
    if(before&&!here)throw Error('本机保留策略缺失，已停止同步')
    if(eq(here,there)||eq(here,before)||!here)continue
    if(!eq(there,before)){
      // Equivalent concurrent choices converge on the acknowledged server change.
      if(there&&here.retention===there.retention)continue
      throw Error('两台设备同时修改了记忆保留方式，请先核对')
    }
    out.set(key,here)
  }
  for(const key of b.keys())if(!r.has(key))throw Error('云端保留策略缺失，已停止同步')
  return [...out.values()].sort((a,b)=>a.id.localeCompare(b.id))
}
async function exchangeRetention(session,base,readLocal,commitLocal,rpc,verify,associationRev,taskRev){
  const transport={binding:session.binding+'/retention-v1',key:session.key,associations:true,allowCompression:true}
  const same=sameRetention
  let state=await readLocal(),remote=await rpc('shiyi_policy_read',{known:-1}),localChanged=false
  validatePolicy(remote)
  if(remote.rev<(session.policyRev||0))throw Error('云端保留策略版本回退，已暂停同步')
  const theirs=remote.rev?await crypt(transport,remote.rev,remote.payload,false):[]
  const rows=mergeRetention(state.rows,theirs,base)
  if(!same(rows,state.rows)){
    if(!await commitLocal({stamp:state.stamp,rows}))throw Error('本机保留策略已变化，请稍后重试')
    state=await readLocal();localChanged=true
  }
  if(!same(state.rows,rows))throw Error('本机保留策略已变化，请稍后重试')
  if(!remote.enabled&&!rows.length)return {enabled:false,rev:0,rows,changed:false,localChanged}
  if(!associationRev||!taskRev||!session.rev)throw Error('请先完成长任务与关联同步')
  const blocked=[...state.inactive].sort()
  if(!blocked.every(id=>/^[0-9a-f]{32}$/.test(id)))throw Error('失效记忆编号无效')
  if(!same(rows,theirs)||JSON.stringify(blocked)!==JSON.stringify([...remote.blocked].sort())||!remote.enabled){
    const payload=await crypt(transport,remote.rev+1,rows,true)
    if(!await verify(state.stamp))throw Error('账号或保留策略已变化')
    const ack=await rpc('shiyi_policy_put',{expected:remote.rev,payload,vault_rev:session.rev,
      association_rev:associationRev,task_revision:taskRev,blocked})
    // The task/link revisions and inactive set were checked against one
    // policy. A CAS loss needs a complete new sync, not a blind rebase.
    if(!ack.ok)throw Error('云端保留策略已变化，请重新同步')
    if(ack.rev!==remote.rev+1)throw Error('保留策略回执异常')
    return {enabled:true,rev:ack.rev,rows,changed:true,localChanged}
  }
  if(!await verify(state.stamp))throw Error('账号或保留策略已变化')
  return {enabled:remote.enabled,rev:remote.rev,rows,changed:false,localChanged}
}
async function associationSnapshot(rows){
  if(!Array.isArray(rows))throw Error('关联格式无效')
  const map=new Map(),hashes={}
  for(const r of rows){
    if(!r||typeof r.id!=='string'||!linkId.test(r.id)||map.has(r.id))throw Error('关联编号无效')
    const row=taskRow(r)
    if(Object.keys(r).length!==Object.keys(row).length)throw Error('关联含额外字段')
    map.set(row.id,row)
  }
  await Promise.all([...map].map(async([id,row])=>{hashes[id]=await digest(JSON.stringify(row))}))
  return {map,hashes}
}
async function exchangeAssociations(s,state,rpc,commit,verify=async()=>true){
  const transport={binding:s.binding+'/associations-v1',associations:true,key:s.key,allowCompression:true}
  const local=await associationSnapshot(state.rows)
  const tasks=new Set(state.deletedTasks||[]),memories=new Set(state.deletedMemories||[])
  const retired=r=>!r.deleted&&(tasks.has(r.task_id)||memories.has(r.ref_id))
  const known=state.base&&equal(local.hashes,state.base)&&!state.rows.some(retired)?state.rev:-1
  for(let retry=0;retry<4;retry++){
    const cloud=await rpc('shiyi_association_read',{known})
    let rev=cloud.rev
    if(!Number.isSafeInteger(rev)||rev<(state.rev||0))throw Error('关联版本回退')
    // Even an empty first snapshot is required to authorize the Site's
    // initial link projection. Revision zero means no snapshot exists yet.
    if(rev>0&&rev===known&&!cloud.payload)return {rev,changed:false,publish:cloud.projection_pending===true}
    const remote=await associationSnapshot(rev?await crypt(transport,rev,cloud.payload,false):[])
    const result=new Map(remote.map)
    for(const [id,row] of local.map){
      const other=result.get(id)
      if(other?.deleted)continue
      if(other&&!row.deleted&&local.hashes[id]!==remote.hashes[id])throw Error('关联不可修改')
      result.set(id,row)
    }
    for(const [id,row] of result)if(retired(row))result.set(id,{id,deleted:true})
    // Retire duplicate generations deterministically on every replica.
    const pairs=new Map()
    for(const row of result.values()){
      if(row.kind!=='link')continue
      const pair=row.task_id+'/'+row.ref_id
      const old=pairs.get(pair)
      if(old){
        const loser=old<row.id?row.id:old
        result.set(loser,{id:loser,deleted:true})
      }
      if(!old||row.id<old)pairs.set(pair,row.id)
    }

    const rows=[...result.values()],{hashes:base}=await associationSnapshot(rows)
    if(!rev||!equal(base,remote.hashes)){
      const payload=await crypt(transport,rev+1,rows,true)
      if(!await verify())throw Error('关联状态已变更')
      const ack=await rpc('shiyi_association_put',{expected:rev,payload})
      if(!ack.ok)continue
      if(ack.rev!==rev+1)throw Error('关联版本回执异常')
      rev=ack.rev
    }
    if(!await verify()||!await commit({rev,rows,base,expected:state.rev}))throw Error('本机关联已变化，稍后重试')
    return {rev,changed:!equal(local.hashes,base),publish:true}
  }
  throw Error('另一台设备正在更改关联，稍后重试')
}
// Reference archive is a third, independent owner snapshot. Neither legacy
// ordinary-only nor task-only clients can publish an empty replacement here.
function referenceRow(r){
  if(!r||typeof r!=='object'||!idPattern.test(r.id))throw Error('Invalid reference ID');
  if(r.deleted===true){if(Object.keys(r).some(k=>!['id','deleted'].includes(k)))throw Error('Invalid reference tombstone');return {id:r.id,deleted:true}}
  const limits={subject:10,topic:150,kind:30,text:8000,body:1500000,section:150,occurred_on:10,valid_until:10,updated_at:64};
  if(Object.keys(r).some(k=>k!=='id'&&!Object.hasOwn(limits,k)))throw Error('Unexpected reference field');
  const result={id:r.id};
  for(const [field,max] of Object.entries(limits)){
    const value=r[field]??'';
    if(typeof value!=='string'||Array.from(value).length>max)throw Error('Invalid reference field '+field);
    if(value)result[field]=value;
  }
  if(result.subject!=='reference'||!result.topic?.trim()||!['skill','goal','time','constraint','experience','decision','preference','unclassified','background','exercise','knowledge','task'].includes(result.kind)||!result.text?.trim()||!result.body?.trim()||
     !result.updated_at||!Number.isFinite(Date.parse(result.updated_at)))throw Error('Invalid reference document');
  for(const day of [result.occurred_on,result.valid_until]){
    if(day&&(!/^\d{4}-\d\d-\d\d$/.test(day)||day.startsWith('0000')||!Number.isFinite(Date.parse(day))||
      new Date(day).toISOString().slice(0,10)!==day))throw Error('Invalid reference date');
  }
  if(!result.occurred_on)throw Error('Missing reference date');
  const privateTitle=/(?:登录密码|同步口令|恢复码|私钥|API.?密钥|身份证号?|银行卡|银行账号|验证码|account.?password|private.?key|access.?token)/iu;
  const sensitive=/(?:密码|口令|密钥|token|password|secret)\s*[:=：]\s*\S{4,}|\bsk-[A-Za-z0-9_-]{16,}|\bBearer\s+[A-Za-z0-9._~-]{20,}/iu;
  if(privateTitle.test(result.topic)||privateTitle.test(result.section||'')||[result.text,result.body,result.section].some(x=>sensitive.test(x||'')))throw Error('Credential in reference archive');
  return result;
}
async function referenceSnapshot(rows){
  if(!Array.isArray(rows))throw Error('Invalid reference archive');
  const map=new Map(),hashes={};
  for(const raw of rows){const row=referenceRow(raw);if(map.has(row.id))throw Error('Duplicate reference ID');map.set(row.id,row)}
  await Promise.all([...map].map(async([id,row])=>{hashes[id]=await digest(JSON.stringify(row))}));
  return {map,hashes};
}
async function referenceMerge(local,remote,base,restored){
  const result=new Map(remote.map);let copies=0;
  async function retain(row,hash){
    if(!row||row.deleted)return;
    const id=(await digest('reference-copy-v1/'+row.id+'/'+hash)).slice(0,32);
    const copy=referenceRow({...row,id,topic:'离线副本 · '+Array.from(row.topic).slice(0,135).join('')});
    if(result.has(id)){if(JSON.stringify(result.get(id))!==JSON.stringify(copy))throw Error('Reference conflict copy changed');return}
    result.set(id,copy);copies++;
  }
  // Absence never deletes a reference. A backup is not an offline edit:
  // existing cloud originals win, and historical deletions never upload.
  for(const [id,here] of local.map){
    const there=remote.map.get(id),lh=local.hashes[id],rh=remote.hashes[id];
    if(Object.hasOwn(restored,id)){
      if(!here.deleted&&!there&&!remote.map.has(restored[id]))result.set(id,here);
      continue;
    }
    if(lh===rh||lh===base[id])continue;
    if(!there||rh===base[id])result.set(id,here);
    else if(here.deleted){await retain(there,rh);result.set(id,here)}
    else await retain(here,lh);
  }
  return {...await referenceSnapshot([...result.values()]),copies};
}
async function exchangeReferences(s,state,rpc,commit){
  const local=await referenceSnapshot(state.rows),base=state.base||{},restored=state.restored??{};
  const known=!Object.keys(restored).length&&state.base!==null&&equal(local.hashes,base)?state.rev||0:-1;
  for(let i=0;i<4;i++){
    const cloud=await rpc('shiyi_reference_read',{known});
    let rev=cloud.rev;
    if(!Number.isSafeInteger(rev)||rev<0||rev<(state.rev||0))throw Error('Reference revision rolled back');
    if(rev===known&&!cloud.payload)return {rev,copies:0,changed:false};
    const transport={binding:s.binding+'/references-v1',key:s.key,allowCompression:true};
    const remote=await referenceSnapshot(rev?await crypt(transport,rev,cloud.payload,false):[]);
    const merged=await referenceMerge(local,remote,base,restored);
    if(!equal(merged.hashes,remote.hashes)){
      const payload=await crypt(transport,rev+1,[...merged.map.values()],true);
      const ack=await rpc('shiyi_reference_put',{expected:rev,payload});
      if(!ack?.ok)continue;
      if(ack.rev!==rev+1)throw Error('Invalid reference CAS receipt');
      rev=ack.rev;
    }
    const changed=!equal(local.hashes,merged.hashes);
    if(!await commit({rev,rows:[...merged.map.values()],base:merged.hashes}))throw Error('Native reference state changed');
    return {rev,changed,copies:merged.copies};
  }
  throw Error('Reference revision changed concurrently');
}
function referenceEligible(r,today){return !r.deleted&&r.occurred_on<=today&&(!r.valid_until||r.valid_until>=today)}
function referenceProjectionRows(rows,today=localDate()){
  return rows.map(referenceRow).filter(r=>referenceEligible(r,today));
}
async function planReferencePendingWrites(rows,operations,rev,today=localDate()){
  if(!Array.isArray(operations)||!Number.isSafeInteger(rev)||rev<0||!dayPattern.test(today))throw Error('Invalid reference inbox');
  const initial=await referenceSnapshot(rows),map=new Map(initial.map),outcomes=[],touched=new Set();
  for(const op of operations){
    let outcome='conflict';
    try{
      if(!op||!uuidPattern.test(op.request_id)||!['create','update','remove'].includes(op.operation)||
         !Number.isSafeInteger(op.base_rev)||op.base_rev<0||op.base_rev>rev||
         typeof op.queued_at!=='string'||!Number.isFinite(Date.parse(op.queued_at)))throw Error('Invalid reference operation');
      const desired=referenceRow(op.record),id=desired.id,current=map.get(id);
      if((op.operation==='remove')!==!!desired.deleted||(!desired.deleted&&desired.updated_at!==op.queued_at)||
         (op.operation==='create'&&id!==op.request_id.replace(/-/g,''))||
         (op.eligible_until!=null&&(!dayPattern.test(op.eligible_until)||op.eligible_until<today))||
         (!desired.deleted&&!referenceEligible(desired,today)))throw Error('Invalid or expired reference target');
      if(current&&JSON.stringify(current)===JSON.stringify(desired))outcome='applied';
      else if(op.operation==='create'&&!current){map.set(id,desired);touched.add(id);outcome='applied'}
      else if(op.operation!=='create'&&current&&referenceEligible(current,today)&&op.base_rev===rev&&!touched.has(id)){
        map.set(id,desired);touched.add(id);outcome='applied';
      }
    }catch{}
    outcomes.push({request_id:op?.request_id,outcome});
  }
  return {rows:[...map.values()],outcomes};
}
async function exchangeReferenceInbox(s,state,rpc,commit,verify){
  const ensure=async()=>{if(typeof verify!=='function'||!await verify())throw Error('Reference account or stamp changed')};
  const listing=await rpc('shiyi_site_reference_v1_list',{}),grants=listing?.grants,today=listing?.today;
  if(!Array.isArray(grants)||!dayPattern.test(today))throw Error('Invalid reference grants or UTC date');
  if(!grants.length)return {rev:state.rev,changed:false};
  await ensure();
  const local=await referenceSnapshot(state.rows),cloud=await rpc('shiyi_reference_read',{known:-1}),rev=cloud.rev;
  if(!Number.isSafeInteger(rev)||rev<0||rev!==state.rev||!equal(local.hashes,state.base||{}))throw Error('Sync references first');
  const transport={binding:s.binding+'/references-v1',key:s.key,allowCompression:true};
  const remote=await referenceSnapshot(rev?await crypt(transport,rev,cloud.payload,false):[]);
  if(!equal(local.hashes,remote.hashes))throw Error('Reference snapshot changed');
  const pending=(await rpc('shiyi_site_reference_v1_pending',{}))?.operations;
  if(!Array.isArray(pending))throw Error('Invalid reference inbox');
  const plan=await planReferencePendingWrites([...remote.map.values()],pending,rev,today),next=await referenceSnapshot(plan.rows);
  const changed=!equal(next.hashes,remote.hashes);let finalRev=rev;
  if(changed){
    const applied=new Set(plan.outcomes.filter(r=>r.outcome==='applied').map(r=>r.request_id));
    const requests=pending.filter(r=>applied.has(r.request_id)).map(({request_id,grant_id,queued_at})=>({request_id,grant_id,queued_at}));
    await ensure();
    const payload=await crypt(transport,rev+1,plan.rows,true),ack=await rpc('shiyi_site_reference_v1_commit',{expected:rev,payload,requests});
    if(!ack?.ok||ack.rev!==rev+1)throw Error('Reference inbox CAS failed');
    finalRev=ack.rev;
    if(!await commit({rev:finalRev,rows:plan.rows,base:next.hashes}))throw Error('Native reference commit not confirmed');
  }
  const projected=referenceProjectionRows(plan.rows,today);
  for(const g of grants){
    if(!uuidPattern.test(g.grant_id)||!idPattern.test(g.instance)||!['reader','writer'].includes(g.permission))throw Error('Invalid reference grant');
    if(g.revision===finalRev&&g.published_on===today)continue;
    await ensure();
    const result=await rpc('shiyi_site_reference_v1_publish',{instance_id:g.instance,expected:g.grant_id,known:finalRev,rows:projected,projection_day:today});
    if(!result?.ok||result.revision!==finalRev||result.count!==projected.length)throw Error('Reference projection not confirmed');
  }
  for(const outcome of plan.outcomes){
    await ensure();
    const op=pending.find(r=>r.request_id===outcome.request_id);
    if(outcome.outcome==='applied'&&op.base_rev>=finalRev)continue;
    await rpc('shiyi_site_reference_v1_ack',{request_id:outcome.request_id,known:finalRev,outcome:outcome.outcome});
  }
  return {rev:finalRev,changed};
}
// Remote task projection is strictly less than the owner's encrypted snapshot.
// Excludes local labels, materials, exercise details, deleted rows and credentials.
function taskProjectionRows(rows){
  const headerFields=['id','title','goal','status','target_on','updated_at'];
  const entryFields=['id','task_id','kind','title','body','occurred_on','next_step','milestone_state','due_on','updated_at'];
  const credentials=/(?:密码|口令|密钥|token|password|secret)\s*[:=：]\s*\S{4,}|\bsk-[A-Za-z0-9_-]{16,}|\bBearer\s+[A-Za-z0-9._~-]{20,}/iu;
  const privateTopic=/(?:登录密码|同步口令|恢复码|私钥|API.?密钥|身份证号?|银行卡|银行账号|验证码|password|private.?key|access.?token)/iu;
  const safe=r=>!privateTopic.test(r.title)&&![r.goal,r.body,r.next_step].some(x=>credentials.test(x||''));
  const take=(r,fields)=>Object.fromEntries(fields.filter(k=>r[k]!==undefined&&r[k]!=='').map(k=>[k,r[k]]));
  const active=rows.map(taskRow).filter(r=>!r.deleted&&safe(r));
  const headers=active.filter(r=>!r.task_id), ids=new Set(headers.map(r=>r.id));
  const publicLink=r=>r.kind==='material'&&r.body==='已登记下载链接，原文件不在云端。'&&
    typeof r.source==='string'&&/^https:\/\/[A-Za-z0-9][A-Za-z0-9.-]*[.][A-Za-z]{2,63}\/[A-Za-z0-9_./%~-]+$/.test(r.source)&&
    !/^https:\/\/(?:localhost|[^/]*[.]local)\//i.test(r.source);
  return [...headers.map(r=>take(r,headerFields)),
    ...active.filter(r=>ids.has(r.task_id)&&(['progress','milestone'].includes(r.kind)||publicLink(r)))
      .map(r=>take(r,publicLink(r)?[...entryFields,'source']:entryFields))];
}
// Call only after completing regular task sync, and verify the current native
// account/stamp around every durable step. The guarded CAS rechecks the exact
// pending grant before writing; the SQL ack checks the resulting projection.
async function exchangeTaskInbox(s,state,rpc,commit,verify){
  const ensure=async()=>{if(typeof verify!=='function'||!await verify())throw Error('Task account or stamp changed')};
  const grants=(await rpc('shiyi_site_task_v1_list',{}))?.grants;
  if(!Array.isArray(grants))throw Error('Invalid task grants');
  if(!grants.length)return {rev:state.rev,changed:false};
  await ensure();
  const local=await taskSnapshot(state.rows),cloud=await rpc('shiyi_task_read',{known:-1}),rev=cloud.rev;
  if(!Number.isSafeInteger(rev)||rev<0||rev!==state.rev||!equal(local.hashes,state.base||{}))throw Error('Sync tasks first');
  const transport={binding:s.binding+'/tasks-v1',key:s.key,allowCompression:true};
  const remote=await taskSnapshot(rev?await crypt(transport,rev,cloud.payload,false):[]);
  const liveHashes=Object.fromEntries([...remote.map.values()].filter(r=>!r.deleted).map(r=>[r.id,remote.hashes[r.id]]));
  if(!equal(local.hashes,liveHashes))throw Error('Task snapshot changed');
  const pending=(await rpc('shiyi_site_task_v1_pending',{}))?.operations;
  if(!Array.isArray(pending))throw Error('Invalid task inbox');
  const plan=await planTaskPendingWrites([...remote.map.values()],pending,rev);
  const next=await taskSnapshot(plan.rows),changed=!equal(next.hashes,remote.hashes);
  let finalRev=rev;
  if(changed){
    const applied=new Set(plan.outcomes.filter(r=>r.outcome==='applied').map(r=>r.request_id));
    const requests=pending.filter(r=>applied.has(r.request_id)).map(({request_id,grant_id,queued_at})=>({request_id,grant_id,queued_at}));
    await ensure();
    const payload=await crypt(transport,rev+1,plan.rows,true);
    const ack=await rpc('shiyi_site_task_v1_commit',{expected:rev,payload,requests});
    if(!ack?.ok||ack.rev!==rev+1)throw Error('Task inbox CAS failed');
    finalRev=ack.rev;
    const rows=plan.rows.filter(r=>!r.deleted),base=Object.fromEntries(rows.map(r=>[r.id,next.hashes[r.id]]));
    if(!await commit({rev:finalRev,rows,base}))throw Error('Native task commit not confirmed');
  }
  const projected=taskProjectionRows(plan.rows);
  for(const g of grants){
    if(!uuidPattern.test(g.grant_id)||!idPattern.test(g.instance)||!['reader','writer'].includes(g.permission))throw Error('Invalid task grant');
    if(g.revision===finalRev)continue;
    await ensure();
    const result=await rpc('shiyi_site_task_v1_publish',{instance_id:g.instance,expected:g.grant_id,known:finalRev,rows:projected});
    if(!result?.ok||result.revision!==finalRev||result.count!==projected.length)throw Error('Task projection not confirmed');
  }
  for(const outcome of plan.outcomes){
    await ensure();
    const op=pending.find(r=>r.request_id===outcome.request_id);
    if(outcome.outcome==='applied'&&op.base_rev>=finalRev)continue;
    await rpc('shiyi_site_task_v1_ack',{request_id:outcome.request_id,known:finalRev,outcome:outcome.outcome});
  }
  return {rev:finalRev,changed};
}
// Plan only explicit, server-authorized links. Never infer links from text.
// Revalidate local parents and the exact current account before committing.
function planSiteTaskLinks(state,tasks,ordinary,operations,today=localDate()){
  if(!Array.isArray(operations)||operations.length>25)throw Error('Invalid link inbox')
  const rows=structuredClone(state.rows), outcomes=[]
  const parents=new Set(tasks.rows.filter(r=>headerId.test(r.id)&&!r.deleted&&r.status==='active').map(r=>r.id))
  const memories=new Set(ordinary.records.filter(r=>!r.deleted&&!r.superseded&&!r.task_inactive&&r.subject==='self'&&
    typeof r.occurred_on==='string'&&dayPattern.test(r.occurred_on)&&r.occurred_on<=today&&
    (!r.valid_until||(dayPattern.test(r.valid_until)&&r.valid_until>=today))).map(r=>r.id))
  for(const op of operations){
    if(!op||!uuidPattern.test(op.request_id)||!headerId.test(op.task_id)||!entryId.test(op.ref_id)||
       typeof op.queued_at!=='string'||!Number.isFinite(Date.parse(op.queued_at)))throw Error('Invalid link request')
    if(!parents.has(op.task_id)||!memories.has(op.ref_id)){outcomes.push({request_id:op.request_id,outcome:'conflict'});continue}
    const id='L'+op.request_id.replace(/-/g,'')
    const prior=rows.find(r=>r.id===id)
    if(prior?.deleted){outcomes.push({request_id:op.request_id,outcome:'conflict'});continue}
    if(prior&&(prior.task_id!==op.task_id||prior.ref_id!==op.ref_id))throw Error('Link ID collision')
    if(!rows.some(r=>r.kind==='link'&&r.task_id===op.task_id&&r.ref_id===op.ref_id))
      rows.push({id,kind:'link',task_id:op.task_id,ref_id:op.ref_id,
        occurred_on:new Date(op.queued_at).toISOString().slice(0,10),updated_at:new Date(op.queued_at).toISOString()})
    outcomes.push({request_id:op.request_id,outcome:'applied'})
  }
  return {rows,outcomes}
}
// Site sees only pairs already visible through BOTH projections. No ordinary
// content is embedded in a task or sent through this third publication.
async function publishAssociations(session,ordinary,tasks,links,rpc,verify){
  if(!links.rev||!session.rev||!session.taskEnabled)return
  if(!equal((await associationSnapshot(links.rows)).hashes,links.base||{})||
     !equal((await taskSnapshot(tasks.rows)).hashes,tasks.base||{}))throw Error('请先同步任务与关联')
  const taskGrants=(await rpc('shiyi_site_task_v1_list',{})).grants
  if(!taskGrants.length)return
  const grants=(await rpc('shiyi_site_v2_list',{})).grants
  const visibleTasks=new Set(taskProjectionRows(tasks.rows).filter(r=>!r.task_id).map(r=>r.id))
  for(const t of taskGrants){
    const g=grants.find(x=>x.grant_id===t.grant_id&&x.instance===t.instance)
    if(!g||g.vault_revision!==session.rev||t.revision!==tasks.rev)continue
    const allowed=new Set(accountProjectionBatches(ordinary.records,g).batches.flat().map(r=>r.id))
    const pairs=links.rows.filter(r=>!r.deleted&&visibleTasks.has(r.task_id)&&allowed.has(r.ref_id))
      .map(({task_id,ref_id})=>({task_id,ref_id}))
    if(!await verify())throw Error('请先同步关联')
    const ack=await rpc('shiyi_site_association_v1_publish',{instance_id:g.instance,expected:g.grant_id,
      vault_rev:session.rev,task_revision:tasks.rev,link_rev:links.rev,pairs})
    if(!ack?.ok||ack.revision!==links.rev)throw Error('关联发布待确认')
  }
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
       (r.subject!==undefined&&r.subject!=='self')||r.task_inactive||r.valid_until)continue;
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
// V2 projection preparation. Only used by explicitly authorized account-wide grants;
// V1 grants keep their fixed scope. Batch size is a transport bound, not a record-count cap.
const ACCOUNT_PROJECTION_BATCH_BYTES=224*1024;
const ACCOUNT_PROJECTION_MAX_BYTES=16*1024*1024;
function accountProjectionBatches(records,grant,today=localDate()){
  if(!Array.isArray(records)||!grant||!['all_self','selected'].includes(grant.scope)||!dayPattern.test(today))
    throw Error('Invalid account projection scope');
  const makeIds=xs=>{
    if(!Array.isArray(xs)||xs.some(id=>!idPattern.test(id))||new Set(xs).size!==xs.length)
      throw Error('Invalid account projection IDs');
    return new Set(xs);
  };
  const selected=grant.scope==='selected'?makeIds(grant.ids):null;
  const excluded=makeIds(grant.excluded??[]),seen=new Set(),batches=[];
  // A record explicitly about credentials, identity numbers or payment details is
  // not an ordinary memory. The final owner scope preview remains authoritative.
  const privateTopic=/(?:登录密码|同步口令|恢复码|私钥|API.?密钥|身份证号?|银行卡|银行账号|学号|验证码|password|private.?key|access.?token)/iu;
  const credentialText=/(?:密码|口令|密钥|token|password|secret)\s*[:=：]\s*\S{4,}|\bsk-[A-Za-z0-9_-]{16,}|\bBearer\s+[A-Za-z0-9._~-]{20,}/iu;
  let batch=[],batchBytes=2,totalBytes=0,count=0;
  for(const r of records){
    if(!r||typeof r!=='object'||!idPattern.test(r.id)||r.deleted||r.superseded||r.restoring||
       (r.subject!==undefined&&r.subject!=='self')||r.task_inactive||excluded.has(r.id)||(selected&&!selected.has(r.id)))continue;
    if(typeof r.topic!=='string'||!r.topic.trim()||Array.from(r.topic).length>150||
       typeof r.text!=='string'||!r.text.trim()||Array.from(r.text).length>8000||
       !dayPattern.test(r.occurred_on)||r.occurred_on>today||
       (r.valid_until&&(!dayPattern.test(r.valid_until)||r.valid_until<today))||
       privateTopic.test(r.topic)||credentialText.test(r.text))continue;
    if(seen.has(r.id))throw Error('Duplicate account projection ID');
    seen.add(r.id);
    const record={id:r.id,topic:r.topic,text:r.text,occurred_on:r.occurred_on,valid_until:r.valid_until||null,
      kind:typeof r.kind==='string'&&r.kind.length<=30?r.kind:'unclassified'};
    // Method/fact labels are useful for queries and write conflict checks, not credentials.
    if(typeof r.method==='string'&&r.method.length<=300&&!credentialText.test(r.method))record.method=r.method;
    if(typeof r.fact_key==='string'&&/^[a-z0-9]+(?:[._-][a-z0-9]+)*$/.test(r.fact_key)&&r.fact_key.length<=80)record.fact_key=r.fact_key;
    const bytes=encoder.encode(JSON.stringify(record)).length;
    if(bytes+2>ACCOUNT_PROJECTION_BATCH_BYTES)throw Error('Account projection record exceeds transport size');
    if(batch.length&&batchBytes+1+bytes>ACCOUNT_PROJECTION_BATCH_BYTES){
      batches.push(batch);totalBytes+=batchBytes;batch=[];batchBytes=2;
    }
    batchBytes+=bytes+(batch.length?1:0);batch.push(record);count++;
  }
  if(batch.length){batches.push(batch);totalBytes+=batchBytes}
  if(totalBytes>ACCOUNT_PROJECTION_MAX_BYTES)throw Error('Account projection exceeds cloud byte capacity');
  return {batches,count,totalBytes};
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


// Plan remote AI operations against an already synchronized owner snapshot.
// This is a pure reviewable merge; the bridge still checks the stamp and account.
function planPendingWrites(records,operations,rev,today=localDate()){
  if(!Array.isArray(records)||!Array.isArray(operations)||!Number.isSafeInteger(rev)||rev<1)throw Error('Invalid pending write input');
  const byId=new Map(records.map(r=>[r.id,r])),touched=new Set(),changes=[],outcomes=[];
  const normal=r=>accountProjectionBatches([r],{scope:'all_self'},today).batches.flat()[0];
  for(const o of operations){
    let outcome='conflict';
    const record=o?.record,id=record?.id,existing=byId.get(id);
    if(!o||!idPattern.test(id)||!['append','replace','delete'].includes(o.operation)||!Number.isSafeInteger(o.base_rev)||o.base_rev>rev||touched.has(id)){
      outcomes.push({request_id:o?.request_id,outcome});continue;
    }
    touched.add(id);
    const current=existing?normal(existing):null,desired=o.operation==='delete'?null:normal({...record,subject:'self'});
    if(o.operation==='delete'){
      if(!existing||existing.deleted)outcome='applied';
      else if(o.base_rev===rev&&current){changes.push({id,deleted:true});outcome='applied'}
    }else if(desired){
      if(current&&JSON.stringify(current)===JSON.stringify(desired))outcome='applied';
      else if(o.operation==='append'&&!existing){
        changes.push({...desired,subject:'self'});outcome='applied';
      }else if(o.operation==='replace'&&o.base_rev===rev&&current){
        changes.push({...desired,subject:'self'});outcome='applied';
      }
    }
    outcomes.push({request_id:o.request_id,outcome});
  }
  return {changes,outcomes};
}

function makeV2Connector({getSession,getVerified,read,readStamp,rpc,date=localDate}){
  async function verify(session,stamp){
    const current=await getSession(),proof=getVerified();
    if(!sameAccount(session,current)||!Number.isSafeInteger(session.rev)||session.rev<1||
      proof?.generation!==session.generation||proof.stamp!==stamp||await readStamp()!==stamp)
      throw Error('Sync changed; refresh before publishing AI records');
  }
  async function current(){
    const session=await getSession();
    if(!activeAccount(session))throw Error('Sign in and sync first');
    const snapshot=await read();await verify(session,snapshot.stamp);return {session,snapshot};
  }
  function scopeOf(request){
    if(!request||!['all_self','selected'].includes(request.scope)||!['reader','writer'].includes(request.permission))
      throw Error('Invalid AI grant scope');
    if(request.scope==='selected'&&(!Array.isArray(request.ids)||!request.ids.length))throw Error('Select records');
    return {scope:request.scope,permission:request.permission,...(request.scope==='selected'?{ids:[...request.ids]}:{})};
  }
  function plan(session,snapshot,request){
    const scope=scopeOf(request);
    return {binding:session.binding,generation:session.generation,rev:session.rev,stamp:snapshot.stamp,
      ...scope,projection:accountProjectionBatches(snapshot.records,scope,date())};
  }
  async function preview(request){const {session,snapshot}=await current();return plan(session,snapshot,request)}
  async function upload(session,snapshot,instance,scope,projection,expected){
    validateInstance(instance);await verify(session,snapshot.stamp);
    const pending=await rpc(session,'shiyi_site_v2_begin',{instance_id:instance,known:session.rev,access_scope:scope.scope,access_permission:scope.permission,expected});
    if(!uuidPattern.test(pending?.upload))throw Error('Invalid projection staging receipt');
    for(let part=0;part<projection.batches.length;part++){
      await verify(session,snapshot.stamp);
      const reply=await rpc(session,'shiyi_site_v2_chunk',{upload:pending.upload,part,records:projection.batches[part]});
      if(!reply?.ok)throw Error('Projection chunk not accepted');
    }
    await verify(session,snapshot.stamp);
    const result=await rpc(session,'shiyi_site_v2_publish',{upload:pending.upload,parts:projection.batches.length,record_count:projection.count});
    if(!result?.ok||result.count!==projection.count)throw Error('Projection publish not confirmed');
    return result;
  }
  async function create(instance,previous,consent){
    if(consent!==true||!previous)throw Error('Confirm AI access first');
    const {session,snapshot}=await current(),fresh=plan(session,snapshot,previous);
    if(JSON.stringify(fresh)!==JSON.stringify(previous))throw Error('Preview changed; confirm again');
    const result=await upload(session,snapshot,instance,fresh,fresh.projection,null);
    if(!/^[a-f0-9]{64}$/.test(result.code))throw Error('Invalid pairing code');
    return {code:'v2-'+result.code};
  }
  async function list(session){
    const data=await rpc(session,'shiyi_site_v2_list',{});
    if(!Array.isArray(data?.grants)||data.grants.length>8)throw Error('Invalid AI grants');
    return data.grants.map(g=>{
      validateInstance(g.instance);
      if(!uuidPattern.test(g.grant_id)||!Number.isSafeInteger(g.vault_revision)||g.vault_revision<1)
        throw Error('Invalid AI grant state');
      scopeOf(g);return g;
    });
  }
  async function refresh(force=false){
    const {session,snapshot}=await current();let changed=0;
    for(const grant of await list(session)){
      if(!force&&grant.vault_revision===session.rev)continue;
      if(grant.vault_revision>session.rev)throw Error('Sync newer revision first');
      const scope=scopeOf(grant),projection=accountProjectionBatches(snapshot.records,scope,date());
      await upload(session,snapshot,grant.instance,scope,projection,grant.grant_id);changed++;
    }
    return changed;
  }
  return {preview,create,refresh,list:async()=>list(await getSession()),revoke:async instance=>{
    validateInstance(instance);const session=await getSession();if(!activeAccount(session))throw Error('Sign in first');
    const r=await rpc(session,'shiyi_site_v2_revoke',{instance_id:instance});if(!r?.ok)throw Error('Revoke unconfirmed');return true;
  }};
}

if(typeof document==='undefined'){module.exports={exchangeRetention,mergeRetention,retentionMap,quotaFor,sizeLimit,clearLimit,crypt,derive,planSiteTaskLinks,exchange,exchangeTasks,exchangeAssociations,publishAssociations,projectionChoices,makeProjection,accountProjectionBatches,makeNativeConnector,makeV2Connector,planPendingWrites,planTaskPendingWrites,taskProjectionRows,exchangeTaskInbox,exchangeReferences,referenceRow,referenceProjectionRows,planReferencePendingWrites,exchangeReferenceInbox,makeRecoveryCode,readRecoveryCode};return}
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
  '<section class="taskOpt"><label class="agree"><input id="syncReferences" type="checkbox">同步参考资料</label>'+
  '<p>知识笔记和参考正文使用独立加密存档（4 MiB）；不会变成个人事实，不含原始私人属性或凭证。关闭后保留本地资料及已有云端副本。</p>'+
  '<p id="syncReferenceInfo" role="status"></p></section>'+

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
let withheld=new Set(),temporary=new Set(),deferredRemote=new Set(),stagedRetention=new Set()
let policyMode=false,policyAvailable=false,retentionProjectionDirty=false,needsRetention=false,retentionWithoutTasks=false,projectedPolicyRev=0,pendingPolicyRev=0,policyCache=null;
let active={},busy=false,wakePending=false,last=0,dirtyTimer,verified,siteProjectionReady=false,siteV2Ready=false,siteTaskReady=false,siteReferenceReady=false,recoveryTimer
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
      if(data.code==='PGRST202'||response.status===404){
        const error=Error('云端尚未安装所需升级，请检查数据库脚本。');error.code='RPC_UNAVAILABLE';throw error
      }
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
  el('References').checked=!!(active.key&&active.referenceEnabled)
  if(!el('References').checked)el('ReferenceInfo').textContent='参考资料 · 未开启云同步'
  if(!el('Tasks').checked)el('TaskInfo').textContent='仅本机 · 未开启长任务同步'
  document.dispatchEvent(new CustomEvent('task-sync-status',{detail:el('TaskInfo').textContent}))
  el('Capacity').textContent=active.key&&active.accountLimit?
    '普通记忆额度 '+(active.accountLimit/1048576)+' MiB'+
    (active.effectiveLimit>active.accountLimit?' · 旧库保留，缩减前不可继续增长':'')+
    (active.payloadSize?' · 上次密文 '+(active.payloadSize/1024).toFixed(1)+' KiB':''):
    active.payloadSize?'云端密文 '+(active.payloadSize/1048576).toFixed(2)+' / '+(sizeLimit(active)/1048576)+' MiB'+(active.compressed?' · 已压缩':''):''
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
     ((name==='shiyi_policy_put'||name.startsWith('shiyi_association_')||name.startsWith('shiyi_site_association_')||name.startsWith('shiyi_task_')||(name.startsWith('shiyi_site_task_v1_')&&!['shiyi_site_task_v1_list','shiyi_site_task_v1_revoke'].includes(name)))&&!current.taskEnabled)||
     ((name.startsWith('shiyi_reference_')||(name.startsWith('shiyi_site_reference_v1_')&&!['shiyi_site_reference_v1_list','shiyi_site_reference_v1_revoke'].includes(name)))&&!current.referenceEnabled)){
    active=current
    throw Error('账号或同步设置已变更，已停止本次同步。')
  }
  const checked=policyMode&&['shiyi_put','shiyi_put_capacity'].includes(name)
  const wire=checked?'shiyi_retention_put_checked':policyMode?({shiyi_read:'shiyi_retention_read',shiyi_read_capacity:'shiyi_retention_read'}[name]||name):name
  const result=await request(s,'rest/v1/rpc/'+wire,checked?{...body,policy_revision:pendingPolicyRev}:body,true)
  if(name==='shiyi_reference_read')siteReferenceReady=result?.site_reference_v1_ready===true;
  if(name==='shiyi_task_read')siteTaskReady=result?.site_task_v1_ready===true;
  if(name==='shiyi_read'){siteProjectionReady=result?.site_projection_ready===true;siteV2Ready=result?.site_v2_ready===true}
  return result
}
// Owner-controlled private ChatGPT sharing. Isolated candidate; no public plugin needed.
const privateSite=makeNativeConnector({
  getSession:()=>bridge('Session'),getVerified:()=>verified,
  read:projectionRead,readStamp:async()=>(await bridge('Stamp')).stamp,
  rpc:(session,name,body)=>rpcFor(session)(name,body)
})
const privateSiteV2=makeV2Connector({
  getSession:()=>bridge('Session'),getVerified:()=>verified,read:projectionRead,
  readStamp:async()=>(await bridge('Stamp')).stamp,rpc:(session,name,body)=>rpcFor(session)(name,body)
})
const siteBox=document.createElement('details')
siteBox.id='shiyiPrivateSite'
siteBox.innerHTML='<summary>ChatGPT 私人插件（预览）</summary>'+
  '<p>Plus / Pro 等支持私人 Sites 的计划可连接。新版支持全部当前及未来有效普通记忆、长任务和参考资料，也可以自选范围。不共享登录密码、同步口令、原始文件或私密属性。</p>'+
  '<p id="siteStatus" role="status">打开此项并加载授权。</p>'+
  '<button id="siteLoad" type="button">加载授权记录与连接</button><div id="siteGrants"></div>'+
  '<div id="siteV2Mode" hidden><label>读取范围<select id="siteScope"><option value="all_self" selected>全部普通记忆（含未来新增）</option><option value="selected">自行选择记录</option></select></label>'+
  '<label>权限<select id="sitePermission"><option value="writer" selected>读写</option><option value="reader">只读</option></select></label>'+
  '<label class="agree"><input id="siteIncludeTasks" type="checkbox" checked disabled> 长任务（现在与未来的任务、里程碑、进度及与已授权记忆的关联）</label>'+
  '<label class="agree"><input id="siteIncludeReferences" type="checkbox" checked disabled> 参考资料（现在与未来的有效知识笔记、全文）</label><p id="siteExtraInfo"></p></div>'+
  '<label>私人站点连接编号<input id="siteInstance" autocomplete="off" maxlength="32" spellcheck="false" placeholder="来自自己的私人站点"></label>'+
  '<label>搜索可分享的记录<input id="siteSearch" autocomplete="off" placeholder="主题或关键词"></label>'+
  '<p id="siteSelected">已选择 0 条</p><div id="siteChoices"></div>'+
  '<button id="sitePreview" type="button">预览所选记忆</button><div id="sitePreviewRows"></div>'+
  '<label class="agree"><input id="siteConsent" type="checkbox"><span id="siteConsentText">我确认将预览记录提供给自己的私人 ChatGPT 插件；站点可读取这些选中内容，授权最多30天。同一条记录后续编辑会自动更新共享内容；删除、改成有限期或不再有效会停止共享。可随时在拾忆本页撤销，其余记忆保持独立加密。</span></label>'+
  '<button id="siteCreate" type="button" disabled>生成一次性配对码</button>'+
  '<label>配对码（10 分钟有效）<input id="siteCode" autocomplete="off" readonly spellcheck="false" placeholder="在自己的私人站点中粘贴，不要发送给他人"></label>'+
  '<button id="siteCopy" type="button" disabled>复制配对码</button>'
el('Active').append(siteBox)
const siteEl=id=>siteBox.querySelector('#site'+id)
const siteFull=()=>siteV2Ready&&siteEl('Scope').value==='all_self';
const legacyConsent=siteEl('ConsentText').textContent;
let siteRows=[],siteSelected=new Set(),sitePreviewValue=null,siteExtraPreview=null,sitePreviewEpoch=0,siteBusy=false,siteAccount='',siteAutoMark=null
const siteInfo=s=>{siteEl('Status').textContent=s}
function clearSitePreview(){
  sitePreviewValue=null;siteExtraPreview=null;sitePreviewEpoch++;siteEl('PreviewRows').replaceChildren()
  siteEl('Consent').checked=false;siteEl('Create').disabled=true
  siteEl('Code').value='';siteEl('Copy').disabled=true
}
function resetPrivateSite(){
  siteRows=[];siteSelected.clear();clearSitePreview();siteEl('Choices').replaceChildren()
  siteEl('Grants').replaceChildren();siteEl('Instance').value='';siteEl('Search').value=''
  siteEl('IncludeTasks').checked=true;siteEl('IncludeReferences').checked=true
  siteEl('Selected').textContent='已选择 0 条';siteBox.open=false;siteAccount=''
}
function drawSiteChoices(){
  siteEl('V2Mode').hidden=!siteV2Ready;
  siteEl('IncludeTasks').disabled=!(siteV2Ready&&siteTaskReady&&active.taskEnabled);
  siteEl('IncludeReferences').disabled=!(siteV2Ready&&siteReferenceReady&&active.referenceEnabled);
  siteEl('ExtraInfo').textContent=(siteEl('IncludeTasks').disabled||siteEl('IncludeReferences').disabled)?'灰色选项尚未开启对应同步或服务器接口；可在启用后为原连接补充授权。':'可取消任一资料库；勾选范围会随同步持续更新。';
  if(siteV2Ready){
    siteEl('ConsentText').textContent='我同意此私人 GPT 连接使用所选权限。全部范围含现在与以后新增的普通有效记忆，以及上方勾选的长任务和参考资料；写入会随拾忆同步生效，可随时撤销。登录密码、同步密钥与原文件不属于此权限。';
  }else siteEl('ConsentText').textContent=legacyConsent;
  if(siteFull()){
    siteEl('Choices').replaceChildren();
    siteEl('Selected').textContent='全部 '+siteRows.length+' 条当前普通记忆，未来新增自动纳入';
    return;
  }
  const q=siteEl('Search').value.trim().toLocaleLowerCase()
  const matching=siteRows.filter(r=>!q||(r.topic+' '+r.text).toLocaleLowerCase().includes(q))
  const root=siteEl('Choices');root.replaceChildren()
  for(const r of matching.slice(0,100)){
    const label=document.createElement('label');label.className='siteChoice'
    const checkbox=document.createElement('input');checkbox.type='checkbox';checkbox.checked=siteSelected.has(r.id)
    checkbox.onchange=()=>{
      if(!siteV2Ready&&checkbox.checked&&siteSelected.size>=100){checkbox.checked=false;siteInfo('一次最多选择100条；可缩小范围后重选。');return}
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
async function taskGrantAction(g,enable){
  if(!siteTaskReady)throw Error('长任务连接暂未启用。');
  const session=await bridge('Session');
  if(enable){
    if(!session.taskEnabled)throw Error('请先开启长任务同步。');
    // An ordinary-memory pairing does not itself authorize existing or future tasks.
    if(!window.confirm('允许此 AI 连接读取所有当前及以后新增的长任务、里程碑和进度（'+(g.permission==='writer'?'并可创建和更新':'仅查看')+'）？原始资料、标签和同步密钥不包含在此授权中。'))return;
    const reply=await rpcFor(session)('shiyi_site_task_v1_authorize',{instance_id:g.instance,expected:g.grant_id,access_permission:g.permission});
    if(!reply?.ok)throw Error('长任务授权未确认。');
    await syncTasks();
    await syncStructuredTaskInbox();
  }else{
    const reply=await rpcFor(session)('shiyi_site_task_v1_revoke',{instance_id:g.instance,expected:g.grant_id});
    if(!reply?.ok)throw Error('长任务授权撤销未确认。');
  }
  drawSiteGrants(await listSiteGrants());
  siteInfo(enable?'长任务已连接。':'长任务已断开，普通记忆连接不受影响。');
}
async function referenceGrantAction(g,enable){
  if(!siteReferenceReady)throw Error('参考资料连接暂未启用。');
  const session=await bridge('Session');
  if(enable){
    if(!session.referenceEnabled)throw Error('请先开启参考资料同步。');
    const state=await bridge('References'),count=referenceProjectionRows(state.rows).length;
    if(!window.confirm('允许此 AI 连接读取 '+count+' 份当前有效参考资料及以后新增的有效资料'+(g.permission==='writer'?'，并可创建、修改或按要求删除':'（只读）')+'？不包含私人凭证或原始属性。'))return;
    const reply=await rpcFor(session)('shiyi_site_reference_v1_authorize',{instance_id:g.instance,expected:g.grant_id,access_permission:g.permission});
    if(!reply?.ok)throw Error('参考资料授权未确认。');
    await syncReferences();await syncReferenceInbox();
  }else{
    const reply=await rpcFor(session)('shiyi_site_reference_v1_revoke',{instance_id:g.instance,expected:g.grant_id});
    if(!reply?.ok)throw Error('参考资料授权撤销未确认。');
  }
  drawSiteGrants(await listSiteGrants());
  siteInfo(enable?'参考资料已连接。':'参考资料已断开，其他连接不受影响。');
}
function drawSiteGrants(grants){
  const root=siteEl('Grants');root.replaceChildren()
  for(const g of grants){
    const row=document.createElement('div');row.className='siteGrant'
    const info=document.createElement('span')
    info.textContent='连接 '+g.instance.slice(0,8)+' · '+(g.scope==='all_self'?'全部普通记忆':(g.count??g.ids.length)+' 条')+' · '+(g.permission==='writer'?'读写 · ':'')+(g.linked?'已连接':'待配对')
    const button=document.createElement('button');button.type='button';button.textContent='撤销此授权'
    button.onclick=()=>siteAction(async()=>{await (g.scope?privateSiteV2:privateSite).revoke(g.instance);drawSiteGrants(await listSiteGrants());siteInfo('已撤销此连接，远程插件之后不可读取。')})
    row.append(info,button);
    if(g.scope&&siteTaskReady){
      const task=document.createElement('button');task.type='button';
      task.textContent=g.taskGrant?'关闭长任务权限':'连接长任务';
      task.dataset.taskGrant=g.grant_id;
      task.disabled=!active.taskEnabled&&!g.taskGrant;
      task.onclick=()=>siteAction(async()=>taskGrantAction(g,!g.taskGrant));
      row.append(task);
    }
    if(g.scope&&siteReferenceReady){
      const reference=document.createElement('button');reference.type='button';
      reference.textContent=g.referenceGrant?'关闭参考资料权限':'连接参考资料';
      reference.dataset.referenceGrant=g.grant_id;
      reference.disabled=!active.referenceEnabled&&!g.referenceGrant;
      reference.onclick=()=>siteAction(async()=>referenceGrantAction(g,!g.referenceGrant));
      row.append(reference);
    }
    root.append(row)
  }
}
async function listSiteGrants(){
  const old=await privateSite.list();
  if(!siteV2Ready)return old;
  const current=await privateSiteV2.list();
  if(siteTaskReady){
    const tasks=(await rpcFor(await bridge('Session'))('shiyi_site_task_v1_list',{}))?.grants;
    if(!Array.isArray(tasks))throw Error('长任务授权列表无效。');
    for(const g of current)g.taskGrant=tasks.find(t=>t.grant_id===g.grant_id);
  }
  if(siteReferenceReady){
    const refs=(await rpcFor(await bridge('Session'))('shiyi_site_reference_v1_list',{}))?.grants;
    if(!Array.isArray(refs))throw Error('参考资料授权列表无效。');
    for(const g of current)g.referenceGrant=refs.find(r=>r.grant_id===g.grant_id);
  }
  return [...old,...current];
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
  const snapshot=await projectionRead()
  siteRows=siteV2Ready?accountProjectionBatches(snapshot.records,{scope:'all_self'}).batches.flat():projectionChoices(snapshot.records)
  const allowed=new Set(siteRows.map(r=>r.id))
  siteSelected=new Set([...siteSelected].filter(id=>allowed.has(id)))
  clearSitePreview();drawSiteChoices()
  try{drawSiteGrants(await listSiteGrants());siteInfo(siteV2Ready?'选择权限后预览，现有连接可以随时撤销。':'选择需要共享的记录；现有连接可以随时撤销。')}
  catch{siteInfo('当前服务器尚未安装私人插件接口；记录不会自动上传。')}
})
siteEl('Scope').onchange=()=>{clearSitePreview();drawSiteChoices()};
siteEl('Permission').onchange=clearSitePreview;
siteEl('IncludeTasks').onchange=siteEl('IncludeReferences').onchange=clearSitePreview;
siteEl('Search').oninput=drawSiteChoices
siteEl('Instance').oninput=clearSitePreview
siteEl('Preview').onclick=()=>siteAction(async()=>{
  clearSitePreview()
  const epoch=sitePreviewEpoch;
  const preview=siteV2Ready?await privateSiteV2.preview({scope:siteEl('Scope').value,permission:siteEl('Permission').value,ids:[...siteSelected]}):await privateSite.preview([...siteSelected])
  const session=await bridge('Session'),extra={binding:session.binding,generation:session.generation,instance:siteEl('Instance').value.trim(),task:null,reference:null};
  if(siteV2Ready&&!siteEl('IncludeTasks').disabled&&siteEl('IncludeTasks').checked){
    const state=await bridge('Tasks'),records=taskProjectionRows(state.rows);
    extra.task={stamp:state.stamp,count:records.filter(r=>!r.task_id).length};
  }
  if(siteV2Ready&&!siteEl('IncludeReferences').disabled&&siteEl('IncludeReferences').checked){
    const state=await bridge('References');
    extra.reference={stamp:state.stamp,count:referenceProjectionRows(state.rows).length};
  }
  if(epoch!==sitePreviewEpoch)throw Error('授权选择已改变，请重新预览。');
  sitePreviewValue=preview;siteExtraPreview=extra;
  const rows=siteV2Ready?sitePreviewValue.projection.batches.flat():sitePreviewValue.records;
  if(siteV2Ready){const p=document.createElement('p');p.textContent='本次授权 '+rows.length+' 条当前记录'+(siteFull()?'，以及未来新增的普通记忆。':'。');siteEl('PreviewRows').append(p)}
  if(extra.task){const p=document.createElement('p');p.textContent='长任务：'+extra.task.count+' 项当前有效任务，含里程碑、进度和未来新增。';siteEl('PreviewRows').append(p)}
  if(extra.reference){const p=document.createElement('p');p.textContent='参考资料：'+extra.reference.count+' 份当前有效资料，含全文和未来新增。';siteEl('PreviewRows').append(p)}
  for(const r of rows.slice(0,siteV2Ready?250:100)){
    const p=document.createElement('p');p.textContent=r.topic+' · '+r.occurred_on+'：'+r.text
    siteEl('PreviewRows').append(p)
  }
  siteInfo('请检查预览内容，勾选同意后生成配对码。')
})
siteEl('Consent').onchange=()=>{siteEl('Create').disabled=!(sitePreviewValue&&siteEl('Consent').checked)}
async function verifySiteExtras(extra){
  const session=await bridge('Session');
  if(!extra||session.binding!==extra.binding||session.generation!==extra.generation||
      (extra.task&&(!session.taskEnabled||!siteTaskReady||(await bridge('Tasks')).stamp!==extra.task.stamp))||
      (extra.reference&&(!session.referenceEnabled||!siteReferenceReady||(await bridge('References')).stamp!==extra.reference.stamp)))
    throw Error('同步范围或资料已改变，请重新预览。');
  return session;
}
siteEl('Create').onclick=()=>siteAction(async()=>{
  if(!sitePreviewValue||!siteEl('Consent').checked)return
  const preview=sitePreviewValue,extra=siteExtraPreview,isV2=siteV2Ready,epoch=sitePreviewEpoch;
  const instance=siteEl('Instance').value.trim();
  if(isV2){
    if(!extra||extra.instance!==instance)throw Error('连接编号已改变，请重新预览。');
    await verifySiteExtras(extra);
    if(epoch!==sitePreviewEpoch||!siteEl('Consent').checked)throw Error('授权选择已改变，请重新预览。');
  }
  const result=await (isV2?privateSiteV2:privateSite).create(instance,preview,true)
  siteEl('Consent').checked=false;siteEl('Create').disabled=true;sitePreviewValue=null;siteExtraPreview=null;
  let extrasFailed=false;
  if(isV2&&(extra.task||extra.reference)){
    try{
      const session=await verifySiteExtras(extra);
      const receipt=await rpcFor(session)('shiyi_site_v2_authorize_domains',{instance_id:instance,pair_code:result.code.slice(3),include_tasks:!!extra.task,include_references:!!extra.reference});
      if(!receipt?.ok||!uuidPattern.test(receipt.grant_id))throw Error('附加资料库授权未确认。');
      if(extra.task)try{await syncTasks();await syncStructuredTaskInbox()}catch{extrasFailed=true}
      if(extra.reference)try{await syncReferences();await syncReferenceInbox()}catch{extrasFailed=true}
    }catch{extrasFailed=true}
  }
  const current=await bridge('Session');
  if(isV2&&(current.binding!==extra.binding||current.generation!==extra.generation))throw Error('账户已切换，配对码不再显示。');
  siteEl('Code').value=result.code;siteEl('Copy').disabled=false
  siteInfo(extrasFailed?'普通记忆配对码已生成；部分附加资料库尚未完成授权或同步，可在连接列表中查看并补充。':'配对码已生成，在自己的私人站点粘贴并连接；不必发送给 AI 聊天。')
  try{drawSiteGrants(await listSiteGrants())}catch{}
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
  if(!retentionProjectionDirty&&siteAutoMark?.binding===active.binding&&siteAutoMark.rev===active.rev&&now-siteAutoMark.time<300000)return
  siteAutoMark={binding:active.binding,rev:active.rev,time:now}
  try{
    const updated=await privateSite.refresh()+(siteV2Ready?await privateSiteV2.refresh(retentionProjectionDirty):0)
    if(siteV2Ready){retentionProjectionDirty=false;projectedPolicyRev=pendingPolicyRev}
    if(updated&&siteBox.open)siteInfo('已更新私人插件授权记录。')
  }catch{
    if(siteBox.open)siteInfo('私人插件暂未更新，普通记忆同步不受影响。')
  }
}


async function syncRemoteAIWrites(){
  if(!siteV2Ready||!verified||verified.generation!==active.generation||!active.rev)return;
  const session=await bridge('Session'),snapshot=await bridge('Read');
  if(!sameAccount(session,active)||verified.stamp!==snapshot.stamp)return;
  const data=await rpcFor(session)('shiyi_site_v2_pending',{});
  if(!Array.isArray(data?.operations)||!data.operations.length)return;
  const plan=planPendingWrites(snapshot.records,data.operations,session.rev);
  if(plan.changes.length){
    const current=await bridge('Session');
    if(!sameAccount(session,current)||(await bridge('Stamp')).stamp!==snapshot.stamp)throw Error('Account or memory changed');
    const receipt=await bridge('Commit',{changes:plan.changes,stamp:snapshot.stamp,generation:session.generation});
    if(!receipt?.ok)throw Error('Memory changed during AI write');
    verified=undefined;
    await syncMemories();
    if(!verified||verified.generation!==active.generation)await syncMemories();
  }
  if(!verified||verified.generation!==active.generation||verified.stamp!==(await bridge('Stamp')).stamp)return;
  await privateSiteV2.refresh();
  for(const result of plan.outcomes){
    const op=data.operations.find(o=>o.request_id===result.request_id);
    // An applied receipt must follow a newer durable ordinary vault and projection.
    if(result.outcome==='applied'&&active.rev<=op.base_rev)continue;
    await rpcFor(active)('shiyi_site_v2_ack',{request_id:result.request_id,known:active.rev,outcome:result.outcome});
  }
  if(plan.changes.length){await refreshOrdinaryViews();siteAutoMark=null}
}
async function refreshOrdinaryViews(){
  if(!phone)return refresh()
  await reloadRows()
  // Ordinary revisions may arrive independently of an unchanged task snapshot.
  await refreshTasks()
}
async function syncMemories(transition){
  if(!active.key)return
  if(active.expires<Date.now()+90000)
    await save(tokens(active,await request(active,'auth/v1/token?grant_type=refresh_token',{refresh_token:active.refresh})))
  try{await prepareRetention(transition)}catch(error){verified=undefined;throw error}
  if(!active.partialVault&&verified?.generation===active.generation && verified.stamp===(await bridge('Stamp')).stamp){
    const cloud=await readMemoryCloud(rpcFor(active),active.rev)
    if(cloud.rev===active.rev){
      const cap=capacityFor(cloud),quota=quotaFor(cloud)
      if(active.capacityBytes!==cap||active.accountLimit!==quota.accountLimit||active.effectiveLimit!==quota.effectiveLimit){
        await save({...active,capacityBytes:cap,...quota});verified={stamp:verified.stamp,generation:active.generation}
      }
      last=Date.now()
      return
    }
  }
  verified=undefined
  const {records,stamp}=await bridge('Read')
  let changed=false
  const guard=await bridge('Retention')
  const protectedIds=new Set(guard.rows.filter(r=>r.retention==='task_only').map(r=>r.id))
  if(protectedIds.size!==temporary.size||[...protectedIds].some(id=>!temporary.has(id)))
    throw Error('保留策略已变化，请重新同步')
  const session=active,send=rpcFor(session)
  const guarded=async(name,args)=>{
    if(name.startsWith('shiyi_put')){
      if((await bridge('Retention')).stamp!==guard.stamp||(await bridge('Stamp')).stamp!==stamp)
        throw Error('本机记录已变化，已取消上传')
      if(policyAvailable&&(await send('shiyi_policy_read',{known:pendingPolicyRev})).rev!==pendingPolicyRev)
        throw Error('云端保留策略已变化，已取消上传')
    }
    return send(name,args)
  }
  const next=await exchange(active,records,guarded,async changes=>{
    if(policyAvailable&&(await send('shiyi_policy_read',{known:pendingPolicyRev})).rev!==pendingPolicyRev)
      throw Error('云端保留策略已变化，已取消合并')
    const result=await bridge('Commit',{changes,stamp,generation:active.generation})
    changed=result.ok&&changes.length>0
    return result.ok
  },withheld,temporary,deferredRemote,stagedRetention)
  if(next.retry){
    delete next.retry
    await save(next)
    clearTimeout(dirtyTimer)
    dirtyTimer=setTimeout(wake,1500)
    throw Error('同步期间本机有修改，将重新合并。')
  }
  // Retain the policy high-water mark even while task sync is off. A partial
  // vault cannot attest to a complete Site projection or process its inbox.
  if(policyMode&&pendingPolicyRev!==(active.policyRev||0))
    await save({...next,policyRev:pendingPolicyRev})
  else if(next!==active)await save(next)
  if(!changed&&!stagedRetention.size&&!active.partialVault)verified={stamp,generation:active.generation}
  if(changed)await refreshOrdinaryViews()
  last=Date.now()
}
let checkedTasks,policyAssociationRev=0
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
  // Android rotates its task stamp even on an upload-only commit.
  if(result.changed||(phone&&stamp!==state.stamp)){
    if(phone)await refreshTasks()
    else await refresh()
  }
  if(result.copies)el('TaskInfo').dataset.copies=' · 已保留离线副本'
  return result.rev
}
async function syncAssociations(){
  const session=await bridge('Session')
  if(!sameAccount(session,active)||!session.taskEnabled)throw Error('请重新同步长任务')
  const state=await bridge('Tasklinks'),ordinary=await bridge('Read')
  state.deletedMemories=ordinary.records.filter(r=>r.deleted&&!r.restoring).map(r=>r.id)
  const verify=async()=>{
    const current=await bridge('Session')
    return sameAccount(session,current)&&current.taskEnabled&&ordinary.stamp===(await bridge('Stamp')).stamp&&
      state.stamp===(await bridge(phone?'Taskstamp':'Stamp')).stamp
  }
  const result=await exchangeAssociations(session,state,rpcFor(session),async data=>{
    const ack=await bridge('Tasklinkcommit',{...data,stamp:state.stamp,ordinaryStamp:ordinary.stamp,generation:session.generation})
    return ack.ok
  },verify)
  if(result.changed){
    if(phone)await refreshTasks()
    else await refresh()
  }
  policyAssociationRev=result.rev
  return result.publish?result.rev:0
}
async function syncSiteTaskLinkInbox(){
  const session=await bridge('Session'),rpc=rpcFor(session)
  const pending=(await rpc('shiyi_task_link_pending',{}))?.operations
  if(!Array.isArray(pending))throw Error('Invalid link inbox')
  if(!pending.length)return false
  const state=await bridge('Tasklinks'),tasks=await bridge('Tasks'),ordinary=await bridge('Read')
  const verify=async()=>{
    const current=await bridge('Session')
    return sameAccount(session,current)&&current.taskEnabled&&
      state.stamp===(await bridge(phone?'Taskstamp':'Stamp')).stamp&&
      ordinary.stamp===(await bridge('Stamp')).stamp&&tasks.stamp===state.stamp
  }
  if(!await verify())throw Error('Link state changed')
  const plan=planSiteTaskLinks(state,tasks,ordinary,pending)
  if(plan.rows.length!==state.rows.length){
    // Recheck the remote grant immediately before the encrypted/local commit.
    const stillAuthorized=async()=>{
      const current=(await rpc('shiyi_task_link_pending',{}))?.operations;
      return Array.isArray(current)&&pending.every(p=>current.some(q=>
        q.request_id===p.request_id&&q.task_id===p.task_id&&q.ref_id===p.ref_id));
    };
    state.rows=plan.rows
    await exchangeAssociations(session,state,rpc,async data=>{
      const ack=await bridge('Tasklinkcommit',{...data,stamp:state.stamp,ordinaryStamp:ordinary.stamp,generation:session.generation})
      return ack?.ok===true
    },async()=>await verify()&&await stillAuthorized())
    // The next sync publishes the new intersection before acknowledging it.
    return true
  }
  for(const op of plan.outcomes){
    if(!await verify())throw Error('Link state changed')
    await rpc('shiyi_task_link_ack',op)
  }
  return false
}
async function syncStructuredTaskInbox(){
  if(!siteTaskReady||!active.taskEnabled)return {rev:checkedTasks?.rev,changed:false};
  const session=await bridge('Session'),state=await bridge('Tasks');
  let stamp=state.stamp;
  const verify=async()=>{
    const current=await bridge('Session');
    return sameAccount(session,current)&&current.taskEnabled&&(await bridge(phone?'Taskstamp':'Stamp')).stamp===stamp;
  };
  const result=await exchangeTaskInbox(session,state,rpcFor(session),async data=>{
    const ack=await bridge('Taskcommit',{...data,stamp,generation:session.generation});
    if(!ack?.ok)return false;
    stamp=ack.stamp;
    checkedTasks={stamp,rev:data.rev,generation:session.generation};
    verified=undefined;
    return true;
  },verify);
  if(result.changed){
    if(phone)await refreshTasks();
    else await refresh();
  }
  return result;
}
let checkedReferences;
async function syncReferences(){
  const session=await bridge('Session'),rpc=rpcFor(session);
  if(checkedReferences?.generation===session.generation){
    const stamp=(await bridge('Referencestamp')).stamp;
    if(stamp===checkedReferences.stamp){
      const remote=await rpc('shiyi_reference_read',{known:checkedReferences.rev});
      if(remote.rev===checkedReferences.rev)return checkedReferences.rev;
    }
  }
  checkedReferences=undefined;
  const state=await bridge('References');let stamp=state.stamp;
  const result=await exchangeReferences(session,state,rpc,async data=>{
    const ack=await bridge('Referencecommit',{...data,stamp:state.stamp,generation:session.generation});
    if(!ack?.ok)return false;stamp=ack.stamp;return true;
  });
  checkedReferences={stamp,rev:result.rev,generation:session.generation};
  if(result.changed){
    verified=undefined;
    if(typeof window.refreshReferenceLibrary==='function')await window.refreshReferenceLibrary();
  }
  if(result.copies)el('ReferenceInfo').dataset.copies=' · 已保留离线副本';
  return result.rev;
}
async function syncReferenceInbox(){
  if(!siteReferenceReady||!active.referenceEnabled)return {rev:checkedReferences?.rev,changed:false};
  const session=await bridge('Session'),state=await bridge('References');let stamp=state.stamp;
  const verify=async()=>{
    const current=await bridge('Session');
    return sameAccount(session,current)&&current.referenceEnabled&&(await bridge('Referencestamp')).stamp===stamp;
  };
  const result=await exchangeReferenceInbox(session,state,rpcFor(session),async data=>{
    const ack=await bridge('Referencecommit',{...data,stamp,generation:session.generation});
    if(!ack?.ok)return false;
    stamp=ack.stamp;checkedReferences={stamp,rev:data.rev,generation:session.generation};verified=undefined;
    return true;
  },verify);
  if(result.changed&&typeof window.refreshReferenceLibrary==='function')await window.refreshReferenceLibrary();
  return result;
}
async function readPolicyCached(rpc,session){
  const key=session.binding
  if(!policyCache||policyCache.key!==key)policyCache=null
  const known=policyCache?.value.rev??-1
  const fresh=await rpc('shiyi_policy_read',{known})
  if(!Number.isSafeInteger(fresh.rev)||fresh.rev<0||fresh.rev<known)throw Error('保留策略版本无效')
  if(fresh.rev===known&&policyCache&&fresh.payload==null)
    fresh.payload=policyCache.value.payload
  policyCache={key,value:fresh}
  return fresh
}
async function projectionRead(){
  const snapshot=await bridge('Read')
  return {...snapshot,records:snapshot.records.filter(r=>!withheld.has(r.id)&&!deferredRemote.has(r.id)&&!(temporary.has(r.id)&&r.kind==='preference'))}
}
async function probePolicy(rpc){
  try{
    const policy=await rpc('shiyi_policy_read',{known:-1})
    validatePolicy(policy)
    return policy
  }catch(error){
    if(error.code!=='RPC_UNAVAILABLE')throw error
    return {enabled:false,rev:0,blocked:[]}
  }
}
function validatePolicy(policy){
  if(!policy||!Number.isSafeInteger(policy.rev)||policy.rev<0||policy.enabled!==(policy.rev>0)||
    !Array.isArray(policy.blocked)||!policy.blocked.every(id=>idPattern.test(id))||
    (policy.enabled&&!policy.payload))throw Error('云端保留策略接口无效')
}
async function prepareRetention(transition){
  const local=await bridge('Retention')
  policyMode=false;policyAvailable=false
  withheld=new Set();temporary=new Set();deferredRemote=new Set();stagedRetention=new Set()
  if(!Array.isArray(local?.rows))throw Error('无法核对本机保留策略')
  // Probe only the versioned endpoint. Never interpret a connection failure
  // as an old server when local policies need to be protected.
  let remote
  try{remote=await readPolicyCached(rpcFor(active),active)}
  catch(e){
    if(e.code!=='RPC_UNAVAILABLE'||active.retentionBase?.length||policyCache?.value.enabled)throw e
    remote={enabled:false,rev:0,blocked:[],legacy:true}
  }
  validatePolicy(remote)
  if(remote.rev<(active.policyRev||0))throw Error('云端保留策略版本回退，已暂停同步')
  // Do not silently promote a staged local edit to durable in the gap
  // between the policy receipt and the second ordinary pass.
  if(transition&&remote.rev!==transition.rev)throw Error('云端保留策略已变化，请重新同步')
  policyMode=remote.enabled;policyAvailable=!remote.legacy;pendingPolicyRev=remote.rev
  if(remote.enabled&&projectedPolicyRev!==remote.rev)retentionProjectionDirty=true
  needsRetention=remote.enabled||(active.taskEnabled&&policyAvailable&&local.rows.length>0)
  retentionWithoutTasks=!active.taskEnabled
  let rows=local.rows,theirs=[]
  // Install remote policy before downloading ordinary records, so a newly
  // arrived task-only memory cannot briefly enter current local recall.
  if(remote.enabled&&remote.rev){
    const transport={binding:active.binding+'/retention-v1',key:active.key,associations:true,allowCompression:true}
    theirs=await crypt(transport,remote.rev,remote.payload,false)
    if(transition){
      const here=retentionMap(local.rows),there=retentionMap(theirs)
      for(const id of transition.ids)
        if(here.get(id)?.retention!=='task_only'||there.get(id)?.retention!=='task_only')
          throw Error('保留方式尚未确认，普通记忆更新已暂停。')
    }
    if(!active.taskEnabled){
      // Preserve cloud task-only rows in place, without installing them or
      // changing their policy. Existing local copies need task reconciliation.
      const policies=retentionMap(theirs)
      deferredRemote=new Set([...remote.blocked,...[...policies.values()].filter(r=>r.retention==='task_only').map(r=>r.id)])
      if(deferredRemote.size){
        const localRecords=await bridge('Read')
        if(localRecords.records.some(r=>deferredRemote.has(r.id)))
          throw Error('本机已有云端任务记录，请开启长任务同步后核对。普通数据与云端均未改动。')
      }
    }
    rows=mergeRetention(local.rows,theirs,active.retentionBase||[])
    if(!active.taskEnabled)rows=local.rows
    if(!sameRetention(rows,local.rows)){
      // A durable choice on another device applies to the acknowledged text.
      // It cannot authorize an unsent task-only edit, including after restart.
      const merged=retentionMap(rows)
      const promoted=new Set(local.rows.filter(r=>r.retention==='task_only'&&
        merged.get(r.id)?.retention==='durable').map(r=>r.id))
      if(promoted.size){
        const records=(await bridge('Read')).records.filter(r=>promoted.has(r.id)&&!r.deleted)
        const {hashes}=await snapshot(records)
        if(records.some(r=>r.restoring||hashes[r.id]!==active.base?.[r.id]))
          throw Error('本机临时记忆有未同步修改，其他设备已改为长期。请先核对本机保留方式。')
      }
      const ack=await bridge('RetentionCommit',{stamp:local.stamp,rows,generation:active.generation})
      if(!ack?.ok)throw Error('本机保留策略已变化，请稍后重试')
      retentionProjectionDirty=true;siteAutoMark=null
    }
  }
  const published=retentionMap(theirs)
  for(const row of rows)if(row.retention==='task_only'){
    temporary.add(row.id)
    if(published.get(row.id)?.retention!=='task_only'){
      withheld.add(row.id)
      if(active.taskEnabled&&policyAvailable&&active.base?.[row.id])stagedRetention.add(row.id)
    }
  }
  if(withheld.size||deferredRemote.size||remote.rev!==(active.policyRev||0))verified=undefined
  if(!active.taskEnabled&&remote.blocked.length&&!deferredRemote.size)throw Error('快照无法安全合并，已暂停同步')
  return remote
}
async function syncRetention(associationRev,taskRev){
  const session=active, raw=rpcFor(session)
  const rpc=async(name,args)=>{
    if(name==='shiyi_policy_read'){
      const remote=await readPolicyCached(raw,session)
      if(remote.rev!==pendingPolicyRev)throw Error('云端保留策略已变化，请重新同步')
      return remote
    }
    const result=await raw(name,args)
    if(name==='shiyi_policy_put'&&result.ok)policyCache=null
    return result
  }
  const result=await exchangeRetention(session,session.retentionBase||[],
    async()=>{
      const state=await bridge('Retention')
      // Task/link commits can change the native stamp and inactive set,
      // but must not introduce an unverified policy transition.
      const ids=new Set(state.rows.filter(r=>r.retention==='task_only').map(r=>r.id))
      if(ids.size!==temporary.size||[...ids].some(id=>!temporary.has(id)))
        throw Error('本机保留策略已变化，请重新同步')
      return state
    },
    async data=>(await bridge('RetentionCommit',{...data,generation:session.generation})).ok,
    rpc,async stamp=>sameAccount(session,await bridge('Session'))&&
      stamp===(await bridge('Retention')).stamp,associationRev,taskRev)
  if(result.enabled){policyMode=true;pendingPolicyRev=result.rev}
  if(result.changed){retentionProjectionDirty=true;siteAutoMark=null}
  if(!sameRetention(session.retentionBase||[],result.rows)||result.enabled&&active.policyRev!==result.rev)
    await save({...active,retentionBase:result.rows,policyRev:result.rev})
  return result.changed||result.localChanged
}
async function sync(){
  if(!active.key)return
  if(active.expires<Date.now()+90000)
    await save(tokens(active,await request(active,'auth/v1/token?grant_type=refresh_token',{refresh_token:active.refresh})))
  const warnings=[];
  let associationRev,policyTaskRev
  policyAssociationRev=0
  if(active.referenceEnabled)el('ReferenceInfo').textContent='参考资料待同步 · 正在连接';
  if(active.taskEnabled)el('TaskInfo').textContent='长任务待同步 · 正在连接'
  try{await syncMemories()}catch(error){
    if(active.taskEnabled)el('TaskInfo').textContent='长任务待同步 · 请检查账号和普通记忆同步状态'
    throw error
  }
  if(deferredRemote.size)warnings.push("云端任务记录未写入本机，私人插件更新待完整同步")
  try{await syncRemoteAIWrites()}catch(e){if(siteBox.open)siteInfo('AI 写入待同步，普通记忆未受影响。')}
  if(active.taskEnabled){
    try{
      let rev=await syncTasks()
      if(siteTaskReady){
        try{rev=(await syncStructuredTaskInbox()).rev??rev}catch{if(siteBox.open)siteInfo('AI 长任务写入待同步；已保存的长任务不会丢失。')}
      }
      policyTaskRev=rev
      el('TaskInfo').textContent='长任务已同步 · 版本 '+rev+(el('TaskInfo').dataset.copies||'')
      try{associationRev=await syncAssociations()}catch{
        el('TaskInfo').textContent+=' · 关联待同步'
        warnings.push('长任务关联待同步')
      }
    }catch(error){
      el('TaskInfo').textContent='长任务待同步 · '+(error instanceof TypeError?'连接失败':error.message)
      warnings.push(el('TaskInfo').textContent)
    }
  }
  if(active.taskEnabled&&policyAssociationRev&&policyAvailable){
    const policyChanged=await syncRetention(policyAssociationRev,policyTaskRev)
    if(policyChanged||stagedRetention.size){
      const transition=stagedRetention.size?{rev:active.policyRev,ids:stagedRetention}:undefined
      verified=undefined;await syncMemories(transition)
      if(stagedRetention.size)throw Error('保留方式尚未确认，普通记忆更新已暂停。')
    }
  }else if((policyMode||needsRetention)&&!retentionWithoutTasks){
    throw Error('关联或策略尚未确认，已暂停云端更新。本机记录保留。')
  }
  if(withheld.size)warnings.push("临时记录仅保留在本机")
  try{await syncRemoteAIWrites()}catch(e){if(siteBox.open)siteInfo('AI 写入待同步，普通记忆未受影响。')}
  if(active.referenceEnabled){
    try{
      let rev=await syncReferences();
      if(siteReferenceReady){
        try{rev=(await syncReferenceInbox()).rev??rev}catch{if(siteBox.open)siteInfo('AI 参考资料写入待同步；已经保存的资料未丢失。')}
      }
      el('ReferenceInfo').textContent='参考资料已同步 · 版本 '+rev+(el('ReferenceInfo').dataset.copies||'');
    }catch(error){
      el('ReferenceInfo').textContent='参考资料待同步 · '+(error instanceof TypeError?'连接失败':error.message);
      warnings.push(el('ReferenceInfo').textContent);
    }
  }
  status(warnings.length?'普通记忆已同步。'+warnings.join('；'):'已同步 · '+new Date().toLocaleTimeString(),warnings.length>0)
  if(associationRev&&siteTaskReady&&siteV2Ready){
    try{
      // A successful task/association commit can advance the desktop vault stamp.
      // Recheck the ordinary domain before projecting the intersection.
      if(!verified||verified.stamp!==(await bridge('Stamp')).stamp)await syncMemories()
    }catch{verified=undefined}
  }
  await refreshPrivateSiteAfterSync()
  if(active.taskEnabled&&policyAssociationRev&&siteTaskReady&&siteV2Ready&&verified?.generation===active.generation){
    try{
      const session=await bridge('Session'),ordinary=await bridge('Read')
      const tasks=await bridge('Tasks'),links=await bridge('Tasklinks')
      const verify=async()=>sameAccount(session,active)&&sameAccount(session,await bridge('Session'))&&
        session.taskEnabled&&links.rev===policyAssociationRev&&links.stamp===tasks.stamp&&
        tasks.stamp===(await bridge(phone?'Taskstamp':'Stamp')).stamp&&
        verified?.generation===session.generation&&verified.stamp===ordinary.stamp&&ordinary.stamp===(await bridge('Stamp')).stamp
      if(associationRev&&await verify())await publishAssociations(session,ordinary,tasks,links,rpcFor(session),verify)
      if(await verify()){
        try{if(await syncSiteTaskLinkInbox())setTimeout(()=>wake(),100)}
        catch{if(siteBox.open)siteInfo('任务关联写入待同步。')}
      }
    }catch{if(siteBox.open)siteInfo('私人插件的长任务关联待同步。')}
  }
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
  const rpc=(name,args)=>request(s,'rest/v1/rpc/'+name,args,true)
  const policy=await probePolicy(rpc)
  if(policy.rev<(s.policyRev||0))throw Error('云端保留策略版本回退')
  const remote=await readMemoryCloud(policy.enabled?(_,args)=>rpc('shiyi_retention_read',args):rpc,-1)
  s.capacityBytes=capacityFor(remote)
  Object.assign(s,quotaFor(remote))
  if(recover&&!remote.rev)throw Error('该账号还没有云端加密记忆，不能使用恢复码建立新库，请使用原同步口令。')
  if(remote.rev)await crypt(s,remote.rev,remote.payload,false)
  if(remote.rev<(s.rev||0))throw Error('云端版本回退，已暂停同步。')
  s.base=s.base||{};s.rev=s.rev||0
  await save(s)
  await sync()
}
async function logout(){
  clearRecovery()
  const {project,binding,email,rev,base,conflicts,retentionBase,policyRev,partialVault}=active
  const old=active
  await save({project,binding,email,rev,base,conflicts,retentionBase,policyRev,partialVault})
  verified=undefined;policyCache=null;withheld.clear();temporary.clear();deferredRemote.clear();stagedRetention.clear()
  policyMode=false;policyAvailable=false;needsRetention=false;retentionWithoutTasks=false
  projectedPolicyRev=0;pendingPolicyRev=0;retentionProjectionDirty=false
  checkedReferences=undefined;checkedTasks=undefined
  siteProjectionReady=false;siteV2Ready=false;siteTaskReady=false;siteReferenceReady=false;siteAutoMark=null
  status('已退出，记忆仍保存在本机。')
  try{await request(old,'auth/v1/logout?scope=local',{},true)}
  catch{status('本机已退出，云端会话未能撤销。')}
}
async function perform(fn){
  if(busy)return
  busy=true
  el('Tasks').disabled=el('References').disabled=true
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
    busy=false;el('Tasks').disabled=el('References').disabled=false;render()
    panel.querySelectorAll('.syncButtons button').forEach(b=>b.disabled=false)
    if(wakePending){const background=wakePending==='background';wakePending=false;queueMicrotask(()=>wake(background))}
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
el('References').onchange=()=>{
  const on=el('References').checked;
  perform(async()=>{
    if(!active.key)return;
    await save({...active,referenceEnabled:on});
    checkedReferences=undefined;el('ReferenceInfo').dataset.copies='';
    await sync();
  })
};
el('Compress').onchange=()=>perform(async()=>{
  if(!active.key||active.compressed)return
  await save({...active,allowCompression:el('Compress').checked})
  await sync()
})
el('Exit').onclick=()=>perform(logout)
function wake(background=false){
  // Windows embedded window explicitly stays alive while in the notification area.
  // Ordinary browser/Android hidden events must still not initiate sync.
  const hiddenAllowed=background===true&&!phone
  if((document.hidden&&!hiddenAllowed)||!active.key)return
  if(busy){wakePending=hiddenAllowed?'background':wakePending||true;return}
  perform(sync)
}
addEventListener('focus',wake)
addEventListener('shiyi-resume',wake)
addEventListener('shiyi-background-pulse',()=>{if(!phone)wake(true)})
addEventListener('online',wake)
addEventListener('offline',()=>{if(active.key)status('暂时离线，联网后将自动同步。',true)})
document.addEventListener('visibilitychange',wake)
addEventListener('shiyi-write',()=>{clearTimeout(dirtyTimer);dirtyTimer=setTimeout(wake,1400)})
setInterval(()=>{if(Date.now()-last>25000)wake()},30000)
perform(sync)
})()
