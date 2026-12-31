-- Candidate only. Structured tasks are independently opted in; ordinary grants
-- do not imply permission to read tasks. The native sync key never reaches here.
begin;
create table shiyi_remote_private.task_v1_grants(
  grant_id uuid primary key references shiyi_remote_private.v2_links(grant_id) on delete cascade,
  owner uuid not null references auth.users(id) on delete cascade,
  instance text not null,
  permission text not null check(permission in ('reader','writer')),
  revision bigint check(revision>=0),
  sealed bytea,
  check((revision is null)=(sealed is null))
);
alter table shiyi_remote_private.task_v1_grants enable row level security;
revoke all on shiyi_remote_private.task_v1_grants from public,anon,authenticated;

create function shiyi_remote_private.task_v1_revision(caller uuid,known bigint) returns bigint
language plpgsql set search_path='' as $$
declare actual bigint;
begin
  select rev into actual from shiyi_tasks.snapshots where owner=caller for share;
  actual:=coalesce(actual,0);
  if known is not null and actual<>known then raise serialization_failure;end if;
  return actual;
end$$;

create function shiyi_remote_private.task_v1_authorize(instance_id text,expected uuid,access_permission text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); g shiyi_remote_private.v2_links%rowtype;
begin
  if expected is null or access_permission is null or access_permission not in ('reader','writer') then raise invalid_parameter_value;end if;
  perform 1 from auth.users where id=caller for update;
  select * into g from shiyi_remote_private.v2_links where owner=caller and instance=instance_id and grant_id=expected for update;
  if not found or (access_permission='writer' and g.permission<>'writer') then raise insufficient_privilege;end if;
  insert into shiyi_remote_private.task_v1_grants(grant_id,owner,instance,permission) values(expected,caller,instance_id,access_permission)
  on conflict(grant_id) do nothing;
  if not exists(select 1 from shiyi_remote_private.task_v1_grants where grant_id=expected and owner=caller and instance=instance_id and permission=access_permission) then raise insufficient_privilege;end if;
  return jsonb_build_object('ok',true);
end$$;

create function shiyi_remote_private.task_v1_validate(rows jsonb) returns void
language plpgsql set search_path='' as $$
declare r jsonb; k text; ids text[]:='{}'; parents text[]:='{}'; children text[]:='{}'; rid text; limits jsonb; maxlen integer;
begin
  if jsonb_typeof(rows) is distinct from 'array' or octet_length(rows::text)>4194304 then raise invalid_parameter_value;end if;
  for r in select value from jsonb_array_elements(rows) loop
    if jsonb_typeof(r) is distinct from 'object' then raise invalid_parameter_value;end if;
    rid:=r->>'id';
    if rid is null or rid=any(ids) then raise invalid_parameter_value;end if;
    ids:=array_append(ids,rid);
    if rid~'^T[A-F0-9]{12}$' then
      limits:='{"id":13,"title":100,"goal":2000,"status":12,"target_on":10,"updated_at":64}'::jsonb;
      if not(r ?& array['id','title','goal','status','updated_at']) or r->>'status' not in ('active','paused','done') or nullif(btrim(r->>'goal'),'') is null then raise invalid_parameter_value;end if;
      parents:=array_append(parents,rid);
    elsif rid~'^[a-f0-9]{32}$' then
      limits:='{"id":32,"task_id":13,"kind":12,"title":180,"body":8000,"occurred_on":10,"next_step":320,"milestone_state":12,"due_on":10,"updated_at":64}'::jsonb;
      if not(r ?& array['id','task_id','kind','title','body','occurred_on','updated_at']) or r->>'task_id' !~ '^T[A-F0-9]{12}$' or r->>'kind' not in ('milestone','progress') or nullif(btrim(r->>'body'),'') is null then raise invalid_parameter_value;end if;
      if r->>'kind'='milestone' and (not(r?'milestone_state') or r->>'milestone_state' not in ('active','planned','done') or r?'next_step') then raise invalid_parameter_value;end if;
      if r->>'kind'='progress' and (r?'milestone_state' or r?'due_on') then raise invalid_parameter_value;end if;
      children:=array_append(children,r->>'task_id');
    else raise invalid_parameter_value;end if;
    if nullif(btrim(r->>'title'),'') is null or nullif(btrim(r->>'updated_at'),'') is null then raise invalid_parameter_value;end if;
    perform (r->>'updated_at')::timestamptz;
    if r->>'title' ~* '(登录密码|同步口令|恢复码|私钥|API.?密钥|身份证号?|银行卡|银行账号|验证码|password|private.?key|access.?token)' or
      concat_ws(' ',r->>'goal',r->>'body',r->>'next_step') ~* '((密码|口令|密钥|token|password|secret)[[:space:]]*[:=：][[:space:]]*[^[:space:]]{4,}|sk-[A-Za-z0-9_-]{16,}|Bearer[[:space:]]+[A-Za-z0-9._~-]{20,})' then raise invalid_parameter_value;end if;
    for k in select jsonb_object_keys(r) loop
      maxlen:=(limits->>k)::integer;
      if maxlen is null or jsonb_typeof(r->k) is distinct from 'string' or char_length(r->>k)>maxlen then raise invalid_parameter_value;end if;
      if k in ('target_on','occurred_on','due_on') then
        if r->>k !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' then raise invalid_parameter_value;end if;
        perform (r->>k)::date;
      end if;
    end loop;
  end loop;
  if not(children<@parents) then raise invalid_parameter_value;end if;
end$$;

create function shiyi_remote_private.task_v1_publish(instance_id text,expected uuid,known bigint,rows jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); g shiyi_remote_private.task_v1_grants%rowtype;
begin
  if known is null or known<0 then raise invalid_parameter_value;end if;
  perform 1 from auth.users where id=caller for update;
  select * into g from shiyi_remote_private.task_v1_grants where grant_id=expected and owner=caller and instance=instance_id for update;
  if not found then raise insufficient_privilege;end if;
  perform shiyi_remote_private.task_v1_revision(caller,known);
  perform shiyi_remote_private.task_v1_validate(rows);
  update shiyi_remote_private.task_v1_grants set revision=known,
    sealed=extensions.pgp_sym_encrypt(jsonb_build_object('owner',caller,'grant',expected,'instance',instance_id,'revision',known,'rows',rows)::text,
        shiyi_remote_private.projection_key(),'cipher-algo=aes256,compress-algo=1,disable-mdc=0')
  where grant_id=expected;
  return jsonb_build_object('ok',true,'revision',known,'count',jsonb_array_length(rows));
end$$;

create function shiyi_remote_private.task_v1_read(capability text,instance_id text,task_id text,start_at integer,page_size integer) returns jsonb
language plpgsql security definer set search_path='' as $$
declare base shiyi_remote_private.v2_links%rowtype; g shiyi_remote_private.task_v1_grants%rowtype; decoded jsonb; result jsonb; total integer;
begin
  if start_at is null or start_at<0 or page_size is null or page_size not between 1 and 50 or (task_id is not null and task_id !~ '^T[A-F0-9]{12}$') then raise invalid_parameter_value;end if;
  select * into base from shiyi_remote_private.v2_links where instance=instance_id and cap_hash=shiyi_remote_private.secret_digest(capability) and cap_expires>clock_timestamp() for share;
  if not found then raise insufficient_privilege;end if;
  select * into g from shiyi_remote_private.task_v1_grants where grant_id=base.grant_id and owner=base.owner and instance=base.instance for share;
  if not found or g.revision is null then raise insufficient_privilege;end if;
  perform shiyi_remote_private.task_v1_revision(base.owner,g.revision);
  decoded:=extensions.pgp_sym_decrypt(g.sealed,shiyi_remote_private.projection_key())::jsonb;
  if decoded->>'owner' is distinct from g.owner::text or decoded->>'grant' is distinct from g.grant_id::text or decoded->>'instance' is distinct from g.instance or (decoded->>'revision')::bigint is distinct from g.revision then raise insufficient_privilege;end if;
  if task_id is not null and not exists(select 1 from jsonb_array_elements(decoded->'rows') r where r->>'id'=task_id) then raise insufficient_privilege;end if;
  select count(*) into total from jsonb_array_elements(decoded->'rows') r where r->>'task_id' is not distinct from task_id;
  select coalesce(jsonb_agg(r order by r->>'id'),'[]'::jsonb) into result from
    (select r from jsonb_array_elements(decoded->'rows') r where r->>'task_id' is not distinct from task_id order by r->>'id' offset start_at limit page_size) p;
  return jsonb_build_object('revision',g.revision,'permission',g.permission,'rows',result,'task',(select r from jsonb_array_elements(decoded->'rows') r where r->>'id'=task_id),'next',case when start_at::bigint+page_size<total then start_at+page_size end);
end$$;

create function shiyi_remote_private.task_v1_revoke(instance_id text,expected uuid) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();
begin
  perform 1 from auth.users where id=caller for update;
  delete from shiyi_remote_private.task_v1_grants where owner=caller and instance=instance_id and grant_id=expected;
  return jsonb_build_object('ok',true);
end$$;

create function public.shiyi_site_task_v1_authorize(instance_id text,expected uuid,access_permission text) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_v1_authorize(instance_id,expected,access_permission)$$;
create function public.shiyi_site_task_v1_publish(instance_id text,expected uuid,known bigint,rows jsonb) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_v1_publish(instance_id,expected,known,rows)$$;
create function public.shiyi_site_task_v1_read(capability text,instance_id text,task_id text,start_at integer,page_size integer) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_v1_read(capability,instance_id,task_id,start_at,page_size)$$;
create function public.shiyi_site_task_v1_revoke(instance_id text,expected uuid) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_v1_revoke(instance_id,expected)$$;
revoke execute on function shiyi_remote_private.task_v1_revision(uuid,bigint),shiyi_remote_private.task_v1_validate(jsonb),
 shiyi_remote_private.task_v1_authorize(text,uuid,text),shiyi_remote_private.task_v1_publish(text,uuid,bigint,jsonb),shiyi_remote_private.task_v1_read(text,text,text,integer,integer),shiyi_remote_private.task_v1_revoke(text,uuid),
 public.shiyi_site_task_v1_authorize(text,uuid,text),public.shiyi_site_task_v1_publish(text,uuid,bigint,jsonb),public.shiyi_site_task_v1_read(text,text,text,integer,integer),public.shiyi_site_task_v1_revoke(text,uuid) from public,anon,authenticated;
grant execute on function shiyi_remote_private.task_v1_authorize(text,uuid,text),shiyi_remote_private.task_v1_publish(text,uuid,bigint,jsonb),shiyi_remote_private.task_v1_revoke(text,uuid),
 public.shiyi_site_task_v1_authorize(text,uuid,text),public.shiyi_site_task_v1_publish(text,uuid,bigint,jsonb),public.shiyi_site_task_v1_revoke(text,uuid) to authenticated;
grant execute on function shiyi_remote_private.task_v1_read(text,text,text,integer,integer),public.shiyi_site_task_v1_read(text,text,text,integer,integer) to anon,authenticated;
-- Encrypted inbox. A network acceptance does not mean a project was created.
create table shiyi_remote_private.task_v1_inbox(
  owner uuid not null references auth.users(id) on delete cascade,
  grant_id uuid not null references shiyi_remote_private.task_v1_grants(grant_id) on delete cascade,
  request_id uuid not null, operation text not null check(operation in ('create_task','update_task','add_progress','set_milestone')),
  base_rev bigint not null check(base_rev>=0),
  digest bytea not null, queued_at text not null, sealed bytea,
  state text not null default 'queued' check(state in ('queued','applied','conflict')),
  check((state='queued')=(sealed is not null)), primary key(owner,request_id)
);
alter table shiyi_remote_private.task_v1_inbox enable row level security;
revoke all on shiyi_remote_private.task_v1_inbox from public,anon,authenticated;

create function shiyi_remote_private.task_v1_compact(obj jsonb) returns jsonb
language sql immutable set search_path='' as $$
  select coalesce(jsonb_object_agg(key,value) filter(where value<>'""'::jsonb),'{}'::jsonb) from jsonb_each(obj)
$$;

-- Python str.strip() (store.string), independent of the database locale.
-- Keep empty strings until compact(): an empty target_on explicitly clears a date.
-- Do not coerce types, trim IDs, or discard unknown fields before validation.
create function shiyi_remote_private.task_v1_normalize_fields(obj jsonb) returns jsonb
language plpgsql immutable set search_path='' as $$
declare k text; v jsonb;
  whitespace constant text:=U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000';
begin
  if jsonb_typeof(obj) is distinct from 'object' then raise invalid_parameter_value;end if;
  for k,v in select key,value from jsonb_each(obj) loop
    if k in ('title','goal','body','next_step','evidence','occurred_on','target_on','due_on') and jsonb_typeof(v)='string' then
      obj:=jsonb_set(obj,array[k],to_jsonb(btrim(obj->>k,whitespace)));
    end if;
  end loop;
  return obj;
end$$;

-- Validate both the request and its exact intended projected result before queuing.
-- The native planner independently validates against its authenticated full snapshot.
create function shiyi_remote_private.task_v1_desired(request_id uuid,op text,record jsonb,stamp text,current_rows jsonb) returns jsonb
language plpgsql set search_path='' as $$
declare h jsonb; m jsonb; desired jsonb; result jsonb; checked jsonb; k text; allowed text[]; parent text; i integer:=0; evidence text;
begin
  if jsonb_typeof(record) is distinct from 'object' then raise invalid_parameter_value;end if;
  case op
    when 'create_task' then allowed:=array['title','goal','occurred_on','target_on','milestones'];
    when 'update_task' then allowed:=array['task_id','title','goal','status','target_on'];
    when 'add_progress' then allowed:=array['task_id','title','body','occurred_on','next_step'];
    when 'set_milestone' then allowed:=array['task_id','entry_id','milestone_state','evidence'];
    else raise invalid_parameter_value;
  end case;
  for k in select jsonb_object_keys(record) loop
    if not(k=any(allowed)) or (k<>'milestones' and jsonb_typeof(record->k) is distinct from 'string') then raise invalid_parameter_value;end if;
  end loop;
  if op='create_task' then
    if not(record ?& array['title','goal','occurred_on','milestones']) or jsonb_typeof(record->'milestones') is distinct from 'array' or jsonb_array_length(record->'milestones')>50 or record->>'occurred_on' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' then raise invalid_parameter_value;end if;
    perform (record->>'occurred_on')::date;
    parent:='T'||upper(substr(encode(sha256(convert_to('shiyi-task-create-v1/'||request_id::text,'UTF8')),'hex'),1,12));
    if exists(select 1 from jsonb_array_elements(current_rows) r where r->>'id'=parent) then raise invalid_parameter_value;end if;
    h:=shiyi_remote_private.task_v1_compact((record-'occurred_on'-'milestones')||jsonb_build_object('id',parent,'status','active','updated_at',stamp));
    result:=jsonb_build_array(h);
    for m in select value from jsonb_array_elements(record->'milestones') loop
      if jsonb_typeof(m) is distinct from 'object' or not(m ?& array['title','body','milestone_state']) or m->>'milestone_state' not in ('planned','active') or exists(select 1 from jsonb_object_keys(m) j where j not in ('title','body','milestone_state','due_on')) then raise invalid_parameter_value;end if;
      desired:=m||jsonb_build_object('id',substr(encode(sha256(convert_to('shiyi-task-milestone-v1/'||request_id::text||'/'||i,'UTF8')),'hex'),1,32),
        'task_id',parent,'kind','milestone','occurred_on',record->>'occurred_on','updated_at',stamp);
      result:=result||jsonb_build_array(shiyi_remote_private.task_v1_compact(desired));i:=i+1;
    end loop;
    checked:=result;
  else
    parent:=record->>'task_id';
    select r into h from jsonb_array_elements(current_rows) r where r->>'id'=parent and not(r?'task_id');
    if h is null then raise insufficient_privilege;end if;
    if op='update_task' then
      if (record-'task_id')='{}'::jsonb then raise invalid_parameter_value;end if;
      desired:=shiyi_remote_private.task_v1_compact(h||(record-'task_id')||jsonb_build_object('updated_at',stamp));
      result:=jsonb_build_array(desired);checked:=result;
    elsif op='add_progress' then
      if h->>'status'<>'active' or not(record ?& array['title','body','occurred_on']) then raise invalid_parameter_value;end if;
      desired:=shiyi_remote_private.task_v1_compact(record||jsonb_build_object('id',replace(request_id::text,'-',''),'kind','progress','updated_at',stamp));
      if exists(select 1 from jsonb_array_elements(current_rows) r where r->>'id'=desired->>'id') then raise invalid_parameter_value;end if;
      result:=jsonb_build_array(desired);checked:=jsonb_build_array(h,desired);
    else
      if h->>'status'<>'active' or not(record ?& array['entry_id','milestone_state']) or record->>'milestone_state' not in ('planned','active','done') then raise invalid_parameter_value;end if;
      evidence:=coalesce(record->>'evidence','');
      if char_length(coalesce(record->>'evidence',''))>2000 or (record->>'milestone_state'='done' and evidence='') then raise invalid_parameter_value;end if;
      select r into m from jsonb_array_elements(current_rows) r where r->>'id'=record->>'entry_id' and r->>'task_id'=parent and r->>'kind'='milestone';
      if m is null then raise insufficient_privilege;end if;
      desired:=m||jsonb_build_object('milestone_state',record->>'milestone_state','updated_at',stamp,'body',m->>'body'||case when evidence='' then '' else E'\n\n'||U&'\5B8C\6210\6216\72B6\6001\53D8\66F4\4F9D\636E\FF1A'||evidence end);
      result:=jsonb_build_array(desired);checked:=jsonb_build_array(h,desired);
    end if;
  end if;
  perform shiyi_remote_private.task_v1_validate(checked);
  -- Each operation has a conservative transport byte budget, not a task count limit.
  if octet_length(record::text)>262144 then raise invalid_parameter_value;end if;
  return result;
end$$;

create function shiyi_remote_private.task_v1_write(capability text,instance_id text,request_id uuid,operation text,known bigint,record jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare base shiyi_remote_private.v2_links%rowtype; g shiyi_remote_private.task_v1_grants%rowtype;
  old shiyi_remote_private.task_v1_inbox%rowtype; decoded jsonb; desired jsonb; d bytea; stamp text;
begin
  if request_id is null or known is null or known<0 or operation is null then raise invalid_parameter_value;end if;
  select * into base from shiyi_remote_private.v2_links where instance=instance_id and cap_hash=shiyi_remote_private.secret_digest(capability) and cap_expires>clock_timestamp() for update;
  if not found or base.permission<>'writer' then raise insufficient_privilege;end if;
  select * into g from shiyi_remote_private.task_v1_grants where grant_id=base.grant_id and owner=base.owner and instance=base.instance for share;
  if not found or g.permission<>'writer' or g.revision is null then raise insufficient_privilege;end if;
  d:=sha256(convert_to(jsonb_build_object('operation',operation,'known',known,'record',record)::text,'UTF8'));
  select * into old from shiyi_remote_private.task_v1_inbox i where i.owner=base.owner and i.request_id=task_v1_write.request_id;
  if found then
    if old.grant_id<>g.grant_id or old.digest<>d then raise invalid_parameter_value;end if;
    return jsonb_build_object('status',old.state,'request_id',request_id);
  end if;
  if g.revision<>known then raise serialization_failure;end if;
  perform shiyi_remote_private.task_v1_revision(g.owner,known);
  decoded:=extensions.pgp_sym_decrypt(g.sealed,shiyi_remote_private.projection_key())::jsonb;
  if decoded->>'owner' is distinct from g.owner::text or decoded->>'grant' is distinct from g.grant_id::text or decoded->>'instance' is distinct from g.instance or (decoded->>'revision')::bigint is distinct from known then raise insufficient_privilege;end if;
  -- Keep the original request digest for exact retries, but seal the same
  -- canonical fields for both the native planner and the expected receipt.
  if record is null or octet_length(record::text)>262144 then raise invalid_parameter_value;end if;
  record:=shiyi_remote_private.task_v1_normalize_fields(record);
  if jsonb_typeof(record->'milestones')='array' then
    if jsonb_array_length(record->'milestones')>50 then raise invalid_parameter_value;end if;
    record:=jsonb_set(record,'{milestones}',(select coalesce(jsonb_agg(
      shiyi_remote_private.task_v1_normalize_fields(m) order by pos),'[]'::jsonb)
      from jsonb_array_elements(record->'milestones') with ordinality as items(m,pos)));
  end if;
  stamp:=to_char(clock_timestamp() at time zone 'UTC','YYYY-MM-DD"T"HH24:MI:SS.MS"Z"');
  desired:=shiyi_remote_private.task_v1_desired(request_id,operation,record,stamp,decoded->'rows');
  if (select count(*) from shiyi_remote_private.task_v1_inbox i where i.owner=g.owner and i.state='queued')>=256 or
    coalesce((select sum(octet_length(i.sealed)) from shiyi_remote_private.task_v1_inbox i where i.owner=g.owner and i.state='queued'),0)>2097152 then raise sqlstate 'PT429';end if;
  insert into shiyi_remote_private.task_v1_inbox(owner,grant_id,request_id,operation,base_rev,digest,queued_at,sealed)
    values(g.owner,g.grant_id,request_id,operation,known,d,stamp,extensions.pgp_sym_encrypt(jsonb_build_object(
      'owner',g.owner,'grant',g.grant_id,'request_id',request_id,'operation',operation,'known',known,'queued_at',stamp,'record',record,'desired',desired)::text,
      shiyi_remote_private.projection_key(),'cipher-algo=aes256,compress-algo=1,disable-mdc=0'));
  return jsonb_build_object('status','queued','request_id',request_id);
end$$;

create function shiyi_remote_private.task_v1_pending() returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); i shiyi_remote_private.task_v1_inbox%rowtype; decoded jsonb; result jsonb:='[]';
begin
  for i in select q.* from shiyi_remote_private.task_v1_inbox q join shiyi_remote_private.task_v1_grants g on g.grant_id=q.grant_id and g.owner=q.owner
    where q.owner=caller and q.state='queued' and g.permission='writer' order by q.queued_at,q.request_id limit 25 loop
    decoded:=extensions.pgp_sym_decrypt(i.sealed,shiyi_remote_private.projection_key())::jsonb;
    if decoded->>'owner' is distinct from caller::text or decoded->>'grant' is distinct from i.grant_id::text or decoded->>'request_id' is distinct from i.request_id::text
      or decoded->>'operation' is distinct from i.operation or decoded->>'known' is distinct from i.base_rev::text or decoded->>'queued_at' is distinct from i.queued_at then raise insufficient_privilege;end if;
    result:=result||jsonb_build_array(jsonb_build_object('request_id',i.request_id,'operation',i.operation,'base_rev',i.base_rev,'queued_at',i.queued_at,'grant_id',i.grant_id,'record',decoded->'record'));
  end loop;
  return jsonb_build_object('operations',result);
end$$;

create function shiyi_remote_private.task_v1_ack(request_id uuid,known bigint,outcome text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); i shiyi_remote_private.task_v1_inbox%rowtype; g shiyi_remote_private.task_v1_grants%rowtype; decoded jsonb; wanted jsonb; row jsonb;
begin
  if known is null or request_id is null or outcome is null or outcome not in ('applied','conflict') then raise invalid_parameter_value;end if;
  perform 1 from auth.users where id=caller for update;
  select * into i from shiyi_remote_private.task_v1_inbox q where q.owner=caller and q.request_id=task_v1_ack.request_id for update;
  if not found then raise insufficient_privilege;end if;
  select * into g from shiyi_remote_private.task_v1_grants where grant_id=i.grant_id and owner=caller and permission='writer' for share;
  if not found then raise insufficient_privilege;end if;
  if i.state<>'queued' then
    if i.state<>outcome then raise invalid_parameter_value;end if;
    return jsonb_build_object('status',i.state);
  end if;
  perform shiyi_remote_private.task_v1_revision(caller,known);
  if outcome='applied' then
    if known<=i.base_rev or g.revision is distinct from known then raise serialization_failure;end if;
    decoded:=extensions.pgp_sym_decrypt(g.sealed,shiyi_remote_private.projection_key())::jsonb;
    if decoded->>'owner' is distinct from caller::text or decoded->>'grant' is distinct from g.grant_id::text or decoded->>'instance' is distinct from g.instance or (decoded->>'revision')::bigint is distinct from known then raise insufficient_privilege;end if;
    wanted:=extensions.pgp_sym_decrypt(i.sealed,shiyi_remote_private.projection_key())::jsonb;
    if wanted->>'owner' is distinct from caller::text or wanted->>'grant' is distinct from g.grant_id::text or wanted->>'request_id' is distinct from i.request_id::text then raise insufficient_privilege;end if;
    for row in select value from jsonb_array_elements(wanted->'desired') loop
      if not exists(select 1 from jsonb_array_elements(decoded->'rows') r where r=row) then raise serialization_failure;end if;
    end loop;
  end if;
  update shiyi_remote_private.task_v1_inbox q set state=outcome,sealed=null where q.owner=caller and q.request_id=i.request_id;
  return jsonb_build_object('status',outcome);
end$$;

create function public.shiyi_site_task_v1_write(capability text,instance_id text,request_id uuid,operation text,known bigint,record jsonb) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_v1_write(capability,instance_id,request_id,operation,known,record)$$;
create function public.shiyi_site_task_v1_pending() returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_v1_pending()$$;
create function public.shiyi_site_task_v1_ack(request_id uuid,known bigint,outcome text) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_v1_ack(request_id,known,outcome)$$;
revoke execute on function shiyi_remote_private.task_v1_normalize_fields(jsonb),shiyi_remote_private.task_v1_compact(jsonb),shiyi_remote_private.task_v1_desired(uuid,text,jsonb,text,jsonb),
 shiyi_remote_private.task_v1_write(text,text,uuid,text,bigint,jsonb),shiyi_remote_private.task_v1_pending(),shiyi_remote_private.task_v1_ack(uuid,bigint,text),
 public.shiyi_site_task_v1_write(text,text,uuid,text,bigint,jsonb),public.shiyi_site_task_v1_pending(),public.shiyi_site_task_v1_ack(uuid,bigint,text) from public,anon,authenticated;
grant execute on function shiyi_remote_private.task_v1_write(text,text,uuid,text,bigint,jsonb),public.shiyi_site_task_v1_write(text,text,uuid,text,bigint,jsonb) to anon,authenticated;
grant execute on function shiyi_remote_private.task_v1_pending(),shiyi_remote_private.task_v1_ack(uuid,bigint,text),public.shiyi_site_task_v1_pending(),public.shiyi_site_task_v1_ack(uuid,bigint,text) to authenticated;
-- Native commit uses the same encrypted snapshot CAS as normal task sync, but
-- first locks and verifies all exact queued receipts against revocation.
-- Do not use the unguarded shiyi_task_put for data originating in this inbox.
create function shiyi_remote_private.task_v1_commit(expected bigint,payload text,requests jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); req jsonb; rid uuid; gid uuid; found_id uuid; ids uuid[]:='{}';
begin
  if expected is null or expected<0 or jsonb_typeof(requests) is distinct from 'array' or jsonb_array_length(requests) not between 1 and 25 then raise invalid_parameter_value;end if;
  perform 1 from auth.users where id=caller for update;
  for req in select value from jsonb_array_elements(requests) loop
    if jsonb_typeof(req) is distinct from 'object' or not(req?&array['request_id','grant_id','queued_at']) or exists(select 1 from jsonb_object_keys(req) k where k not in ('request_id','grant_id','queued_at')) then raise invalid_parameter_value;end if;
    rid:=(req->>'request_id')::uuid;gid:=(req->>'grant_id')::uuid;
    if rid is null or gid is null or rid=any(ids) then raise invalid_parameter_value;end if;
    ids:=array_append(ids,rid);
    select q.request_id into found_id from shiyi_remote_private.task_v1_inbox q
      join shiyi_remote_private.task_v1_grants g on g.grant_id=q.grant_id and g.owner=q.owner
      where q.owner=caller and q.request_id=rid and q.grant_id=gid and q.queued_at=req->>'queued_at' and
        q.state='queued' and g.permission='writer' and q.base_rev<=expected for update of q;
    if not found then raise insufficient_privilege;end if;
  end loop;
  return public.shiyi_task_put(expected,payload);
end$$;
create function public.shiyi_site_task_v1_commit(expected bigint,payload text,requests jsonb) returns jsonb
language sql security invoker set search_path='' as $$select shiyi_remote_private.task_v1_commit(expected,payload,requests)$$;
revoke execute on function shiyi_remote_private.task_v1_commit(bigint,text,jsonb),public.shiyi_site_task_v1_commit(bigint,text,jsonb) from public,anon,authenticated;
grant execute on function shiyi_remote_private.task_v1_commit(bigint,text,jsonb),public.shiyi_site_task_v1_commit(bigint,text,jsonb) to authenticated;
create function shiyi_remote_private.task_v1_list() returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); result jsonb;
begin
  select coalesce(jsonb_agg(jsonb_build_object('grant_id',g.grant_id,'instance',g.instance,'permission',g.permission,'revision',g.revision) order by g.instance),'[]'::jsonb)
    into result from shiyi_remote_private.task_v1_grants g where owner=caller;
  return jsonb_build_object('grants',result);
end$$;
create function public.shiyi_site_task_v1_list() returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_v1_list()$$;
revoke execute on function shiyi_remote_private.task_v1_list(),public.shiyi_site_task_v1_list() from public,anon,authenticated;
grant execute on function shiyi_remote_private.task_v1_list(),public.shiyi_site_task_v1_list() to authenticated;
create function shiyi_remote_private.task_v1_status(capability text,instance_id text,request_id uuid) returns jsonb
language plpgsql security definer set search_path='' as $$
declare base shiyi_remote_private.v2_links%rowtype; g shiyi_remote_private.task_v1_grants%rowtype; i shiyi_remote_private.task_v1_inbox%rowtype;
begin
 select * into base from shiyi_remote_private.v2_links where instance=instance_id and cap_hash=shiyi_remote_private.secret_digest(capability) and cap_expires>clock_timestamp() for share;
 if not found then raise insufficient_privilege;end if;
 select * into g from shiyi_remote_private.task_v1_grants where grant_id=base.grant_id and owner=base.owner and instance=base.instance and permission='writer' for share;
 if not found then raise insufficient_privilege;end if;
 select * into i from shiyi_remote_private.task_v1_inbox q where q.owner=g.owner and q.grant_id=g.grant_id and q.request_id=task_v1_status.request_id;
 if not found then raise insufficient_privilege;end if;
 return jsonb_build_object('status',i.state,'request_id',i.request_id);
end$$;
create function public.shiyi_site_task_v1_status(capability text,instance_id text,request_id uuid) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_v1_status(capability,instance_id,request_id)$$;
revoke execute on function shiyi_remote_private.task_v1_status(text,text,uuid),public.shiyi_site_task_v1_status(text,text,uuid) from public,anon,authenticated;
grant execute on function shiyi_remote_private.task_v1_status(text,text,uuid),public.shiyi_site_task_v1_status(text,text,uuid) to anon,authenticated;
-- Capability advertised only when the complete structured-task RPC set exists.
-- Preserve existing native account and OAuth-client checks.
create or replace function public.shiyi_task_read(known bigint) returns jsonb
language plpgsql stable security invoker set search_path='' as $$
declare caller uuid:=auth.uid();
begin
  if caller is null or auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true' then raise insufficient_privilege;end if;
  return coalesce((select jsonb_build_object('rev',rev,'payload',case when rev is distinct from known then ciphertext end)
    from shiyi_tasks.snapshots where owner=caller),'{"rev":0}'::jsonb)||jsonb_build_object('site_task_v1_ready',true);
end$$;
revoke all on function public.shiyi_task_read(bigint) from public,anon;
grant execute on function public.shiyi_task_read(bigint) to authenticated;
commit;
