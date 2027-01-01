// Candidate only. Rollout requires a new authenticated encrypted transport and
// a server-side minimum-client gate; do not feed these rows to legacy sync.
const id=/^[0-9a-f]{32}$/;
function snapshot(rows) {
  if(!Array.isArray(rows)||rows.length>100000)throw Error('Invalid retention rows');
  const out=new Map();
  for(const r of rows){
    if(!r||Object.keys(r).sort().join(',')!=='change_id,id,retention'||
       typeof r.id!=='string'||!id.test(r.id)||typeof r.change_id!=='string'||!id.test(r.change_id)||
       !['durable','task_only'].includes(r.retention)||out.has(r.id))throw Error('Invalid retention row');
    out.set(r.id,{id:r.id,retention:r.retention,change_id:r.change_id});
  }
  return out;
}
function merge(local,remote,base){
  const l=snapshot(local),r=snapshot(remote),b=snapshot(base),out=new Map(r);
  const equal=(a,b)=>a===undefined&&b===undefined||!!a&&!!b&&a.retention===b.retention&&a.change_id===b.change_id;
  for(const key of new Set([...l.keys(),...b.keys()])){
    const here=l.get(key),there=r.get(key),before=b.get(key);
    // Missing rows never mean deletion. Durable is an explicit register value.
    if(before&&!here)throw Error('Missing local retention register');
    if(equal(here,there)||equal(here,before))continue;
    if(!here)continue;
    if(!equal(there,before))throw Error('Concurrent retention change; owner review required');
    out.set(key,here);
  }
  for(const key of b.keys())if(!r.has(key))throw Error('Missing remote retention register');
  return [...out.values()].sort((a,b)=>a.id.localeCompare(b.id));
}
module.exports={snapshot,merge};
