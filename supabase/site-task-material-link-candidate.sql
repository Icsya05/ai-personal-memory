-- Candidate only, after structured_task_v1. Exposes ONLY explicitly registered
-- link metadata with a fixed body; never uploads or exposes local files.
begin;
set local lock_timeout='5s';
alter table shiyi_remote_private.task_v1_inbox drop constraint task_v1_inbox_operation_check;
alter table shiyi_remote_private.task_v1_inbox add constraint task_v1_inbox_operation_check
 check(operation in ('create_task','update_task','add_progress','set_milestone','add_material_link'));
create or replace function shiyi_remote_private.task_v1_validate(rows jsonb) returns void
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
      limits:=case when r->>'kind'='material' then
        '{"id":32,"task_id":13,"kind":12,"title":180,"body":8000,"occurred_on":10,"source":1000,"updated_at":64}'::jsonb else
        '{"id":32,"task_id":13,"kind":12,"title":180,"body":8000,"occurred_on":10,"next_step":320,"milestone_state":12,"due_on":10,"updated_at":64}'::jsonb end;
      if not(r ?& array['id','task_id','kind','title','body','occurred_on','updated_at']) or r->>'task_id' !~ '^T[A-F0-9]{12}$' or r->>'kind' not in ('milestone','progress','material') or nullif(btrim(r->>'body'),'') is null then raise invalid_parameter_value;end if;
      if r->>'kind'='milestone' and (not(r?'milestone_state') or r->>'milestone_state' not in ('active','planned','done') or r?'next_step') then raise invalid_parameter_value;end if;
      if r->>'kind'='progress' and (r?'milestone_state' or r?'due_on') then raise invalid_parameter_value;end if;
      if r->>'kind'='material' and (
        r->>'body' is distinct from '已登记下载链接，原文件不在云端。' or
        not(r?'source') or r->>'source' !~ '^https://[A-Za-z0-9][A-Za-z0-9.-]*[.][A-Za-z]{2,63}/[A-Za-z0-9_./%~-]+$' or
        r->>'source' ~* '^https://(localhost|[^/]*[.]local)(/|$)'
      ) then raise invalid_parameter_value;end if;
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
create or replace function shiyi_remote_private.task_v1_desired(request_id uuid,op text,record jsonb,stamp text,current_rows jsonb) returns jsonb
language plpgsql set search_path='' as $$
declare h jsonb; m jsonb; desired jsonb; result jsonb; checked jsonb; k text; allowed text[]; parent text; i integer:=0; evidence text;
begin
  if jsonb_typeof(record) is distinct from 'object' then raise invalid_parameter_value;end if;
  case op
    when 'create_task' then allowed:=array['title','goal','occurred_on','target_on','milestones'];
    when 'update_task' then allowed:=array['task_id','title','goal','status','target_on'];
    when 'add_progress' then allowed:=array['task_id','title','body','occurred_on','next_step'];
    when 'add_material_link' then allowed:=array['task_id','title','source','occurred_on'];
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
    elsif op='add_material_link' then
      if h->>'status'<>'active' or not(record ?& array['title','source','occurred_on']) then raise invalid_parameter_value;end if;
      desired:=shiyi_remote_private.task_v1_compact(record||jsonb_build_object(
        'id',replace(request_id::text,'-',''),'kind','material','body','已登记下载链接，原文件不在云端。','updated_at',stamp));
      if exists(select 1 from jsonb_array_elements(current_rows) r where r->>'id'=desired->>'id') then raise invalid_parameter_value;end if;
      result:=jsonb_build_array(desired);checked:=jsonb_build_array(h,desired);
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
revoke all on function shiyi_remote_private.task_v1_validate(jsonb),
 shiyi_remote_private.task_v1_desired(uuid,text,jsonb,text,jsonb) from public,anon,authenticated;
commit;
