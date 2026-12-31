-- Candidate reference domain: ordinary V2 scope is unchanged. Native vault key never reaches AI.
begin;
create table shiyi_remote_private.reference_v1_grants(
 grant_id uuid primary key references shiyi_remote_private.v2_links(grant_id) on delete cascade,
 owner uuid not null references auth.users(id) on delete cascade, instance text not null,
 permission text not null check(permission in ('reader','writer')),revision bigint check(revision>=0),sealed bytea,published_on date,
 check((revision is null)=(sealed is null)),check((revision is null)=(published_on is null))
);
create table shiyi_remote_private.reference_v1_inbox(
 owner uuid not null references auth.users(id) on delete cascade,
 grant_id uuid not null references shiyi_remote_private.reference_v1_grants(grant_id) on delete cascade,
 request_id uuid not null,operation text not null check(operation in ('create','update','remove')),
 base_rev bigint not null check(base_rev>=0),digest bytea not null,queued_at text not null,sealed bytea,
 state text not null default 'queued' check(state in ('queued','applied','conflict')),
 check((state='queued')=(sealed is not null)),primary key(owner,request_id)
);
alter table shiyi_remote_private.reference_v1_grants enable row level security;
alter table shiyi_remote_private.reference_v1_inbox enable row level security;
revoke all on shiyi_remote_private.reference_v1_grants,shiyi_remote_private.reference_v1_inbox from public,anon,authenticated;

create function shiyi_remote_private.reference_v1_revision(caller uuid,known bigint) returns bigint
language plpgsql set search_path='' as $$
declare actual bigint;
begin
 select rev into actual from shiyi_references.snapshots where owner=caller for share;
 actual:=coalesce(actual,0);
 if known is not null and known<>actual then raise serialization_failure;end if;
 return actual;
end$$;

create function shiyi_remote_private.reference_v1_validate(rows jsonb) returns void
language plpgsql set search_path='' as $$
declare r jsonb;k text;ids text[]:='{}';rid text;lim jsonb:='{"id":32,"subject":10,"topic":150,"kind":30,"text":8000,"body":1500000,"section":150,"occurred_on":10,"valid_until":10,"updated_at":64}'; maxlen integer;today date:=(current_timestamp at time zone 'UTC')::date;
begin
 if jsonb_typeof(rows) is distinct from 'array' or octet_length(rows::text)>4194304 then raise invalid_parameter_value;end if;
 for r in select value from jsonb_array_elements(rows) loop
  if jsonb_typeof(r) is distinct from 'object' or not(r?&array['id','subject','topic','kind','text','body','occurred_on','updated_at']) then raise invalid_parameter_value;end if;
  rid:=r->>'id';
  if rid is null or rid !~ '^[a-f0-9]{32}$' or rid=any(ids) or r->>'subject'<>'reference' or r->>'kind' not in ('skill','goal','time','constraint','experience','decision','preference','unclassified','background','exercise','knowledge','task') then raise invalid_parameter_value;end if;
  ids:=array_append(ids,rid);
  for k in select jsonb_object_keys(r) loop
   maxlen:=(lim->>k)::integer;
   if maxlen is null or jsonb_typeof(r->k) is distinct from 'string' or char_length(r->>k)>maxlen then raise invalid_parameter_value;end if;
  end loop;
  if nullif(btrim(r->>'topic'),'') is null or nullif(btrim(r->>'text'),'') is null or nullif(btrim(r->>'body'),'') is null or
    r->>'occurred_on' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' or (r->>'occurred_on')::date>today or
    (r?'valid_until' and (r->>'valid_until' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' or (r->>'valid_until')::date<today)) or nullif(r->>'updated_at','') is null then raise invalid_parameter_value;end if;
  perform (r->>'updated_at')::timestamptz;
  if concat_ws(' ',r->>'topic',r->>'section') ~* '(登录密码|同步口令|恢复码|私钥|API.?密钥|身份证号?|银行卡|银行账号|验证码|account.?password|private.?key|access.?token)' or
     concat_ws(' ',r->>'text',r->>'body',r->>'section') ~* '((密码|口令|密钥|token|password|secret)[[:space:]]*[:=：][[:space:]]*[^[:space:]]{4,}|sk-[A-Za-z0-9_-]{16,}|Bearer[[:space:]]+[A-Za-z0-9._~-]{20,})' then raise invalid_parameter_value;end if;
 end loop;
end$$;

create function shiyi_remote_private.reference_v1_authorize(instance_id text,expected uuid,access_permission text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();g shiyi_remote_private.v2_links%rowtype;
begin
 if expected is null or access_permission is null or access_permission not in ('reader','writer') then raise invalid_parameter_value;end if;
 perform 1 from auth.users where id=caller for update;
 select * into g from shiyi_remote_private.v2_links where owner=caller and instance=instance_id and grant_id=expected for update;
 if not found or (access_permission='writer' and g.permission<>'writer') then raise insufficient_privilege;end if;
 insert into shiyi_remote_private.reference_v1_grants(grant_id,owner,instance,permission) values(expected,caller,instance_id,access_permission) on conflict(grant_id) do nothing;
 if not exists(select 1 from shiyi_remote_private.reference_v1_grants where grant_id=expected and owner=caller and instance=instance_id and permission=access_permission) then raise insufficient_privilege;end if;
 return jsonb_build_object('ok',true);
end$$;

create function shiyi_remote_private.reference_v1_publish(instance_id text,expected uuid,known bigint,rows jsonb,projection_day date) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();g shiyi_remote_private.reference_v1_grants%rowtype;
begin
 if known is null or known<0 then raise invalid_parameter_value;end if;
 if projection_day is distinct from (current_timestamp at time zone 'UTC')::date then raise serialization_failure;end if;
 perform 1 from auth.users where id=caller for update;
 select * into g from shiyi_remote_private.reference_v1_grants where owner=caller and instance=instance_id and grant_id=expected for update;
 if not found then raise insufficient_privilege;end if;
 perform shiyi_remote_private.reference_v1_revision(caller,known);
 perform shiyi_remote_private.reference_v1_validate(rows);
 update shiyi_remote_private.reference_v1_grants set revision=known,published_on=projection_day,sealed=extensions.pgp_sym_encrypt(
   jsonb_build_object('owner',caller,'grant',expected,'instance',instance_id,'revision',known,'rows',rows)::text,
   shiyi_remote_private.projection_key(),'cipher-algo=aes256,compress-algo=1,disable-mdc=0') where grant_id=expected;
 return jsonb_build_object('ok',true,'revision',known,'count',jsonb_array_length(rows));
end$$;

create function shiyi_remote_private.reference_v1_list() returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();result jsonb;
begin
 select coalesce(jsonb_agg(jsonb_build_object('grant_id',g.grant_id,'instance',g.instance,'permission',g.permission,'revision',g.revision,'published_on',g.published_on) order by g.instance),'[]'::jsonb)
 into result from shiyi_remote_private.reference_v1_grants g where g.owner=caller;
 return jsonb_build_object('grants',result,'today',(current_timestamp at time zone 'UTC')::date);
end$$;

create function shiyi_remote_private.reference_v1_revoke(instance_id text,expected uuid) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();
begin
 perform 1 from auth.users where id=caller for update;
 delete from shiyi_remote_private.reference_v1_grants where owner=caller and instance=instance_id and grant_id=expected;
 return jsonb_build_object('ok',true);
end$$;

-- Internal capability validation. Not callable by native or anonymous roles.
create function shiyi_remote_private.reference_v1_context(capability text,instance_id text,current_required boolean) returns jsonb
language plpgsql set search_path='' as $$
declare b shiyi_remote_private.v2_links%rowtype;g shiyi_remote_private.reference_v1_grants%rowtype;decoded jsonb;
begin
 select * into b from shiyi_remote_private.v2_links where instance=instance_id and cap_hash=shiyi_remote_private.secret_digest(capability) and cap_expires>clock_timestamp() for update;
 if not found then raise insufficient_privilege;end if;
 select * into g from shiyi_remote_private.reference_v1_grants where grant_id=b.grant_id and owner=b.owner and instance=b.instance for share;
 if not found or g.revision is null then raise insufficient_privilege;end if;
 if current_required then perform shiyi_remote_private.reference_v1_revision(g.owner,g.revision);end if;
 decoded:=extensions.pgp_sym_decrypt(g.sealed,shiyi_remote_private.projection_key())::jsonb;
 if decoded->>'owner' is distinct from g.owner::text or decoded->>'grant' is distinct from g.grant_id::text or decoded->>'instance' is distinct from g.instance or (decoded->>'revision')::bigint is distinct from g.revision then raise insufficient_privilege;end if;
 return decoded||jsonb_build_object('permission',g.permission);
end$$;

create function shiyi_remote_private.reference_v1_search(capability text,instance_id text,query text,start_at integer,page_size integer) returns jsonb
language plpgsql security definer set search_path='' as $$
declare context jsonb;result jsonb;total integer;q text:=lower(btrim(query));today date:=(current_timestamp at time zone 'UTC')::date;
begin
 if q is null or char_length(q)>200 or start_at is null or start_at<0 or page_size is null or page_size not between 1 and 6 then raise invalid_parameter_value;end if;
 context:=shiyi_remote_private.reference_v1_context(capability,instance_id,true);
 with candidates as (
 select r,case when q='' or strpos(lower(r->>'topic'),q)>0 then 0 when strpos(lower(r->>'text'),q)>0 then 1 else 2 end rank,
  greatest(1,strpos(lower(r->>'body'),q)-150) as start
 from jsonb_array_elements(context->'rows') r
 where (r->>'occurred_on')::date<=today and (not(r?'valid_until') or (r->>'valid_until')::date>=today)
 and (q='' or strpos(lower(concat_ws(' ',r->>'topic',r->>'text',r->>'body',r->>'section')),q)>0))
 select count(*) into total from candidates;
 select coalesce(jsonb_agg(x),'[]'::jsonb) into result from (
 select jsonb_build_object('document_id',r->>'id','subject','reference','topic',r->>'topic','kind',r->>'kind','section',coalesce(r->>'section',''),
   'occurred_on',r->>'occurred_on','updated_at',r->>'updated_at','version',encode(sha256(convert_to(r::text,'UTF8')),'hex'),
   'excerpt',substring(r->>'body' from greatest(1,strpos(lower(r->>'body'),q)-150) for 1200)) x
 from jsonb_array_elements(context->'rows') r
 where (r->>'occurred_on')::date<=today and (not(r?'valid_until') or (r->>'valid_until')::date>=today)
 and (q='' or strpos(lower(concat_ws(' ',r->>'topic',r->>'text',r->>'body',r->>'section')),q)>0)
 order by case when q='' or strpos(lower(r->>'topic'),q)>0 then 0 when strpos(lower(r->>'text'),q)>0 then 1 else 2 end,r->>'updated_at' desc,r->>'id'
 offset start_at limit page_size) page;
 return jsonb_build_object('revision',(context->>'revision')::bigint,'permission',context->>'permission','results',result,'next_offset',case when start_at::bigint+page_size<total then start_at+page_size end);
end$$;

create function shiyi_remote_private.reference_v1_read(capability text,instance_id text,document_id text,start_at integer,page_size integer) returns jsonb
language plpgsql security definer set search_path='' as $$
declare context jsonb;row jsonb;len integer;today date:=(current_timestamp at time zone 'UTC')::date;
begin
 if document_id is null or document_id !~ '^[a-f0-9]{32}$' or start_at is null or start_at<0 or page_size is null or page_size not between 1 and 3000 then raise invalid_parameter_value;end if;
 context:=shiyi_remote_private.reference_v1_context(capability,instance_id,true);
 select r into row from jsonb_array_elements(context->'rows') r where r->>'id'=document_id and (r->>'occurred_on')::date<=today and (not(r?'valid_until') or (r->>'valid_until')::date>=today);
 if row is null then raise insufficient_privilege;end if;
 len:=char_length(row->>'body');if start_at>len then raise invalid_parameter_value;end if;
 return jsonb_build_object('revision',(context->>'revision')::bigint,'document_id',document_id,'subject','reference','topic',row->>'topic',
  'section',coalesce(row->>'section',''),'occurred_on',row->>'occurred_on','version',encode(sha256(convert_to(row::text,'UTF8')),'hex'),
  'text',substring(row->>'body' from start_at+1 for page_size),'next_offset',case when start_at::bigint+page_size<len then start_at+page_size end);
end$$;

create function shiyi_remote_private.reference_v1_compact(obj jsonb) returns jsonb
language sql immutable set search_path='' as $$select coalesce(jsonb_object_agg(key,value) filter(where value<>'""'::jsonb),'{}'::jsonb) from jsonb_each(obj)$$;

create function shiyi_remote_private.reference_v1_write(capability text,instance_id text,request_id uuid,operation text,known bigint,record jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare c jsonb;owner_id uuid;gid uuid;old shiyi_remote_private.reference_v1_inbox%rowtype;desired jsonb;prior jsonb;rid text;d bytea;stamp text;k text;today date:=(current_timestamp at time zone 'UTC')::date;eligible_until date;
begin
 if request_id is null or known is null or known<0 or operation is null or operation not in ('create','update','remove') or jsonb_typeof(record) is distinct from 'object' or octet_length(record::text)>262144 then raise invalid_parameter_value;end if;
 c:=shiyi_remote_private.reference_v1_context(capability,instance_id,false);
 owner_id:=(c->>'owner')::uuid;gid:=(c->>'grant')::uuid;
 if c->>'permission'<>'writer' then raise insufficient_privilege;end if;
 d:=sha256(convert_to(jsonb_build_object('operation',operation,'known',known,'record',record)::text,'UTF8'));
 select * into old from shiyi_remote_private.reference_v1_inbox q where q.owner=owner_id and q.request_id=reference_v1_write.request_id;
 if found then
  if old.grant_id<>gid or old.digest<>d then raise invalid_parameter_value;end if;
  return jsonb_build_object('status',old.state,'request_id',request_id);
 end if;
 if (c->>'revision')::bigint<>known then raise serialization_failure;end if;
 perform shiyi_remote_private.reference_v1_revision(owner_id,known);
 for k in select jsonb_object_keys(record) loop
  if k not in ('document_id','topic','kind','text','body','section','occurred_on','valid_until') or jsonb_typeof(record->k) is distinct from 'string' then raise invalid_parameter_value;end if;
 end loop;
 stamp:=to_char(clock_timestamp() at time zone 'UTC','YYYY-MM-DD"T"HH24:MI:SS.MS"Z"');
 if operation='create' then
  if record?'document_id' or not(record?&array['topic','text','body','occurred_on']) then raise invalid_parameter_value;end if;
  rid:=replace(request_id::text,'-','');
  if exists(select 1 from jsonb_array_elements(c->'rows') r where r->>'id'=rid) then raise invalid_parameter_value;end if;
  desired:=shiyi_remote_private.reference_v1_compact(jsonb_build_object('kind','knowledge')||record||jsonb_build_object('id',rid,'subject','reference','updated_at',stamp));
 else
  rid:=record->>'document_id';
  select r into prior from jsonb_array_elements(c->'rows') r where r->>'id'=rid and (r->>'occurred_on')::date<=today and (not(r?'valid_until') or (r->>'valid_until')::date>=today);
  if prior is null then raise insufficient_privilege;end if;
  if operation='remove' then
   if record<>jsonb_build_object('document_id',rid) then raise invalid_parameter_value;end if;
   desired:=jsonb_build_object('id',rid,'deleted',true);
  else
   if record-'document_id'='{}'::jsonb then raise invalid_parameter_value;end if;
   desired:=shiyi_remote_private.reference_v1_compact(prior||(record-'document_id')||jsonb_build_object('updated_at',stamp));
  end if;
 end if;
 if operation<>'remove' then perform shiyi_remote_private.reference_v1_validate(jsonb_build_array(desired));end if;
 -- Neither a queued update extending its own expiry nor a remove may outlive the record authorized at enqueue.
 eligible_until:=least((prior->>'valid_until')::date,(desired->>'valid_until')::date);
 if (select count(*) from shiyi_remote_private.reference_v1_inbox q where q.owner=owner_id and q.state='queued')>=256 or coalesce((select sum(octet_length(q.sealed)) from shiyi_remote_private.reference_v1_inbox q where q.owner=owner_id and q.state='queued'),0)>2097152 then raise sqlstate 'PT429';end if;
 insert into shiyi_remote_private.reference_v1_inbox(owner,grant_id,request_id,operation,base_rev,digest,queued_at,sealed)
 values(owner_id,gid,request_id,operation,known,d,stamp,extensions.pgp_sym_encrypt(jsonb_build_object(
  'owner',owner_id,'grant',gid,'request_id',request_id,'operation',operation,'known',known,'queued_at',stamp,'record',desired,'eligible_until',eligible_until)::text,
  shiyi_remote_private.projection_key(),'cipher-algo=aes256,compress-algo=1,disable-mdc=0'));
 return jsonb_build_object('status','queued','request_id',request_id);
end$$;

create function shiyi_remote_private.reference_v1_status(capability text,instance_id text,request_id uuid) returns jsonb
language plpgsql security definer set search_path='' as $$
declare c jsonb;i shiyi_remote_private.reference_v1_inbox%rowtype;
begin
 c:=shiyi_remote_private.reference_v1_context(capability,instance_id,false);
 if c->>'permission'<>'writer' then raise insufficient_privilege;end if;
 select * into i from shiyi_remote_private.reference_v1_inbox q where q.owner=(c->>'owner')::uuid and q.grant_id=(c->>'grant')::uuid and q.request_id=reference_v1_status.request_id;
 if not found then raise insufficient_privilege;end if;
 return jsonb_build_object('status',i.state,'request_id',i.request_id);
end$$;

create function shiyi_remote_private.reference_v1_pending() returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();i shiyi_remote_private.reference_v1_inbox%rowtype;decoded jsonb;result jsonb:='[]';
begin
 for i in select q.* from shiyi_remote_private.reference_v1_inbox q join shiyi_remote_private.reference_v1_grants g on g.grant_id=q.grant_id and g.owner=q.owner
 where q.owner=caller and q.state='queued' and g.permission='writer' order by q.queued_at,q.request_id limit 25 loop
  decoded:=extensions.pgp_sym_decrypt(i.sealed,shiyi_remote_private.projection_key())::jsonb;
  if decoded->>'owner' is distinct from caller::text or decoded->>'grant' is distinct from i.grant_id::text or decoded->>'request_id' is distinct from i.request_id::text or
     decoded->>'operation' is distinct from i.operation or decoded->>'known' is distinct from i.base_rev::text or decoded->>'queued_at' is distinct from i.queued_at then raise insufficient_privilege;end if;
  result:=result||jsonb_build_array(jsonb_build_object('request_id',i.request_id,'operation',i.operation,'base_rev',i.base_rev,'queued_at',i.queued_at,'grant_id',i.grant_id,'record',decoded->'record','eligible_until',decoded->'eligible_until'));
 end loop;
 return jsonb_build_object('operations',result);
end$$;

create function shiyi_remote_private.reference_v1_commit(expected bigint,payload text,requests jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();req jsonb;rid uuid;gid uuid;found_id uuid;ids uuid[]:='{}';decoded jsonb;today date:=(current_timestamp at time zone 'UTC')::date;
begin
 if expected is null or expected<0 or jsonb_typeof(requests) is distinct from 'array' or jsonb_array_length(requests) not between 1 and 25 then raise invalid_parameter_value;end if;
 perform 1 from auth.users where id=caller for update;
 for req in select value from jsonb_array_elements(requests) loop
  if jsonb_typeof(req) is distinct from 'object' or not(req?&array['request_id','grant_id','queued_at']) or exists(select 1 from jsonb_object_keys(req) k where k not in ('request_id','grant_id','queued_at')) then raise invalid_parameter_value;end if;
  rid:=(req->>'request_id')::uuid;gid:=(req->>'grant_id')::uuid;
  if rid is null or gid is null or rid=any(ids) then raise invalid_parameter_value;end if;ids:=array_append(ids,rid);
  select q.request_id,extensions.pgp_sym_decrypt(q.sealed,shiyi_remote_private.projection_key())::jsonb into found_id,decoded from shiyi_remote_private.reference_v1_inbox q join shiyi_remote_private.reference_v1_grants g on g.grant_id=q.grant_id and g.owner=q.owner
   where q.owner=caller and q.request_id=rid and q.grant_id=gid and q.queued_at=req->>'queued_at' and q.state='queued' and g.permission='writer' and q.base_rev<=expected for update of q;
  if not found then raise insufficient_privilege;end if;
   if decoded->>'owner' is distinct from caller::text or decoded->>'grant' is distinct from gid::text or decoded->>'request_id' is distinct from rid::text or decoded->>'queued_at' is distinct from req->>'queued_at' then raise insufficient_privilege;end if;
   if (decoded->>'eligible_until')::date<today or (decoded->'record'->>'valid_until')::date<today or (decoded->'record'->>'occurred_on')::date>today then raise serialization_failure;end if;
 end loop;
 return public.shiyi_reference_put(expected,payload);
end$$;

create function shiyi_remote_private.reference_v1_ack(request_id uuid,known bigint,outcome text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();i shiyi_remote_private.reference_v1_inbox%rowtype;g shiyi_remote_private.reference_v1_grants%rowtype;decoded jsonb;wanted jsonb;desired jsonb;
begin
 if known is null or request_id is null or outcome is null or outcome not in ('applied','conflict') then raise invalid_parameter_value;end if;
 perform 1 from auth.users where id=caller for update;
 select * into i from shiyi_remote_private.reference_v1_inbox q where q.owner=caller and q.request_id=reference_v1_ack.request_id for update;
 if not found then raise insufficient_privilege;end if;
 select * into g from shiyi_remote_private.reference_v1_grants where grant_id=i.grant_id and owner=caller and permission='writer' for share;
 if not found then raise insufficient_privilege;end if;
 if i.state<>'queued' then
  if i.state<>outcome then raise invalid_parameter_value;end if;
  return jsonb_build_object('status',i.state);
 end if;
 perform shiyi_remote_private.reference_v1_revision(caller,known);
 if outcome='applied' then
  if known<=i.base_rev or g.revision is distinct from known then raise serialization_failure;end if;
  decoded:=extensions.pgp_sym_decrypt(g.sealed,shiyi_remote_private.projection_key())::jsonb;
  if decoded->>'owner' is distinct from caller::text or decoded->>'grant' is distinct from g.grant_id::text or decoded->>'instance' is distinct from g.instance or (decoded->>'revision')::bigint is distinct from known then raise insufficient_privilege;end if;
  wanted:=extensions.pgp_sym_decrypt(i.sealed,shiyi_remote_private.projection_key())::jsonb;
  if wanted->>'owner' is distinct from caller::text or wanted->>'grant' is distinct from g.grant_id::text or wanted->>'request_id' is distinct from i.request_id::text then raise insufficient_privilege;end if;
  desired:=wanted->'record';
  if i.operation='remove' then
   if exists(select 1 from jsonb_array_elements(decoded->'rows') r where r->>'id'=desired->>'id') then raise serialization_failure;end if;
  elsif not exists(select 1 from jsonb_array_elements(decoded->'rows') r where r=desired) then raise serialization_failure;end if;
 end if;
 update shiyi_remote_private.reference_v1_inbox q set state=outcome,sealed=null where q.owner=caller and q.request_id=i.request_id;
 return jsonb_build_object('status',outcome);
end$$;
create function public.shiyi_site_reference_v1_authorize(instance_id text,expected uuid,access_permission text) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.reference_v1_authorize(instance_id,expected,access_permission)$$;
revoke execute on function shiyi_remote_private.reference_v1_authorize(text,uuid,text),public.shiyi_site_reference_v1_authorize(text,uuid,text) from public,anon,authenticated;
grant execute on function shiyi_remote_private.reference_v1_authorize(text,uuid,text),public.shiyi_site_reference_v1_authorize(text,uuid,text) to authenticated;
create function public.shiyi_site_reference_v1_publish(instance_id text,expected uuid,known bigint,rows jsonb,projection_day date) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.reference_v1_publish(instance_id,expected,known,rows,projection_day)$$;
revoke execute on function shiyi_remote_private.reference_v1_publish(text,uuid,bigint,jsonb,date),public.shiyi_site_reference_v1_publish(text,uuid,bigint,jsonb,date) from public,anon,authenticated;
grant execute on function shiyi_remote_private.reference_v1_publish(text,uuid,bigint,jsonb,date),public.shiyi_site_reference_v1_publish(text,uuid,bigint,jsonb,date) to authenticated;
create function public.shiyi_site_reference_v1_list() returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.reference_v1_list()$$;
revoke execute on function shiyi_remote_private.reference_v1_list(),public.shiyi_site_reference_v1_list() from public,anon,authenticated;
grant execute on function shiyi_remote_private.reference_v1_list(),public.shiyi_site_reference_v1_list() to authenticated;
create function public.shiyi_site_reference_v1_revoke(instance_id text,expected uuid) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.reference_v1_revoke(instance_id,expected)$$;
revoke execute on function shiyi_remote_private.reference_v1_revoke(text,uuid),public.shiyi_site_reference_v1_revoke(text,uuid) from public,anon,authenticated;
grant execute on function shiyi_remote_private.reference_v1_revoke(text,uuid),public.shiyi_site_reference_v1_revoke(text,uuid) to authenticated;
create function public.shiyi_site_reference_v1_search(capability text,instance_id text,query text,start_at integer,page_size integer) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.reference_v1_search(capability,instance_id,query,start_at,page_size)$$;
revoke execute on function shiyi_remote_private.reference_v1_search(text,text,text,integer,integer),public.shiyi_site_reference_v1_search(text,text,text,integer,integer) from public,anon,authenticated;
grant execute on function shiyi_remote_private.reference_v1_search(text,text,text,integer,integer),public.shiyi_site_reference_v1_search(text,text,text,integer,integer) to anon,authenticated;
create function public.shiyi_site_reference_v1_read(capability text,instance_id text,document_id text,start_at integer,page_size integer) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.reference_v1_read(capability,instance_id,document_id,start_at,page_size)$$;
revoke execute on function shiyi_remote_private.reference_v1_read(text,text,text,integer,integer),public.shiyi_site_reference_v1_read(text,text,text,integer,integer) from public,anon,authenticated;
grant execute on function shiyi_remote_private.reference_v1_read(text,text,text,integer,integer),public.shiyi_site_reference_v1_read(text,text,text,integer,integer) to anon,authenticated;
create function public.shiyi_site_reference_v1_write(capability text,instance_id text,request_id uuid,operation text,known bigint,record jsonb) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.reference_v1_write(capability,instance_id,request_id,operation,known,record)$$;
revoke execute on function shiyi_remote_private.reference_v1_write(text,text,uuid,text,bigint,jsonb),public.shiyi_site_reference_v1_write(text,text,uuid,text,bigint,jsonb) from public,anon,authenticated;
grant execute on function shiyi_remote_private.reference_v1_write(text,text,uuid,text,bigint,jsonb),public.shiyi_site_reference_v1_write(text,text,uuid,text,bigint,jsonb) to anon,authenticated;
create function public.shiyi_site_reference_v1_status(capability text,instance_id text,request_id uuid) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.reference_v1_status(capability,instance_id,request_id)$$;
revoke execute on function shiyi_remote_private.reference_v1_status(text,text,uuid),public.shiyi_site_reference_v1_status(text,text,uuid) from public,anon,authenticated;
grant execute on function shiyi_remote_private.reference_v1_status(text,text,uuid),public.shiyi_site_reference_v1_status(text,text,uuid) to anon,authenticated;
create function public.shiyi_site_reference_v1_pending() returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.reference_v1_pending()$$;
revoke execute on function shiyi_remote_private.reference_v1_pending(),public.shiyi_site_reference_v1_pending() from public,anon,authenticated;
grant execute on function shiyi_remote_private.reference_v1_pending(),public.shiyi_site_reference_v1_pending() to authenticated;
create function public.shiyi_site_reference_v1_commit(expected bigint,payload text,requests jsonb) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.reference_v1_commit(expected,payload,requests)$$;
revoke execute on function shiyi_remote_private.reference_v1_commit(bigint,text,jsonb),public.shiyi_site_reference_v1_commit(bigint,text,jsonb) from public,anon,authenticated;
grant execute on function shiyi_remote_private.reference_v1_commit(bigint,text,jsonb),public.shiyi_site_reference_v1_commit(bigint,text,jsonb) to authenticated;
create function public.shiyi_site_reference_v1_ack(request_id uuid,known bigint,outcome text) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.reference_v1_ack(request_id,known,outcome)$$;
revoke execute on function shiyi_remote_private.reference_v1_ack(uuid,bigint,text),public.shiyi_site_reference_v1_ack(uuid,bigint,text) from public,anon,authenticated;
grant execute on function shiyi_remote_private.reference_v1_ack(uuid,bigint,text),public.shiyi_site_reference_v1_ack(uuid,bigint,text) to authenticated;
revoke execute on function shiyi_remote_private.reference_v1_revision(uuid,bigint),shiyi_remote_private.reference_v1_validate(jsonb),shiyi_remote_private.reference_v1_context(text,text,boolean),shiyi_remote_private.reference_v1_compact(jsonb) from public,anon,authenticated;
create or replace function public.shiyi_reference_read(known bigint) returns jsonb
language plpgsql stable security invoker set search_path='' as $$
declare caller uuid:=auth.uid();
begin
 if caller is null or auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true' then raise insufficient_privilege;end if;
 return coalesce((select jsonb_build_object('rev',rev,'payload',case when rev is distinct from known then ciphertext end) from shiyi_references.snapshots where owner=caller),'{"rev":0}'::jsonb)||jsonb_build_object('site_reference_v1_ready',true);
end$$;
revoke all on function public.shiyi_reference_read(bigint) from public,anon;
grant execute on function public.shiyi_reference_read(bigint) to authenticated;
commit;
