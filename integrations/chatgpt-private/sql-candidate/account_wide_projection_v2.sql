-- Candidate: account-wide encrypted projections. Isolated development only.
-- V1 remains unchanged; no production migration until client+Site+write path are verified.
begin;
create table shiyi_remote_private.v2_uploads(
 upload_id uuid primary key default gen_random_uuid(), owner uuid not null references auth.users(id) on delete cascade,
 instance text not null check(instance~'^[a-f0-9]{32}$'), vault_revision bigint not null check(vault_revision>0),
 scope text not null check(scope in ('all_self','selected')), permission text not null check(permission in ('reader','writer')),
 expected_grant uuid, expires_at timestamptz not null default(clock_timestamp()+interval '10 minutes'),
 published boolean not null default false
);
create index v2_uploads_owner_instance on shiyi_remote_private.v2_uploads(owner,instance);
create table shiyi_remote_private.v2_chunks(
 upload_id uuid not null references shiyi_remote_private.v2_uploads(upload_id) on delete cascade,
 ordinal integer not null check(ordinal>=0), ids text[] not null, clear_bytes integer not null check(clear_bytes between 2 and 262144),
 sealed bytea not null, primary key(upload_id,ordinal)
);
create table shiyi_remote_private.v2_links(
 owner uuid not null references auth.users(id) on delete cascade,
 instance text not null check(instance~'^[a-f0-9]{32}$'), grant_id uuid not null unique default gen_random_uuid(),
 upload_id uuid not null references shiyi_remote_private.v2_uploads(upload_id),
 scope text not null check(scope in ('all_self','selected')), permission text not null check(permission in ('reader','writer')),
 allowed_ids text[] not null default '{}',
 code_hash bytea unique, code_expires timestamptz, cap_hash bytea unique, cap_expires timestamptz,
 refresh_hash bytea unique, recall_window timestamptz, recall_hits integer not null default 0,
 primary key(owner,instance)
);
alter table shiyi_remote_private.v2_uploads enable row level security;
alter table shiyi_remote_private.v2_chunks enable row level security;
alter table shiyi_remote_private.v2_links enable row level security;
revoke all on shiyi_remote_private.v2_uploads,shiyi_remote_private.v2_chunks,shiyi_remote_private.v2_links from public,anon,authenticated;

create function shiyi_remote_private.v2_validate(records jsonb) returns text[]
language plpgsql stable set search_path='' as $$
declare item jsonb; rid text; ids text[]:='{}';
begin
 if records is null or jsonb_typeof(records) is distinct from 'array' or octet_length(records::text)>262144 then raise invalid_parameter_value;end if;
 for item in select value from jsonb_array_elements(records) loop
   if jsonb_typeof(item) is distinct from 'object' or not(item ?& array['id','topic','text','occurred_on','kind','valid_until']) or
      exists(select 1 from jsonb_object_keys(item) k where k not in ('id','topic','text','occurred_on','kind','valid_until','method','fact_key')) or
      jsonb_typeof(item->'id') is distinct from 'string' or item->>'id' !~ '^[a-f0-9]{32}$' or
      jsonb_typeof(item->'topic') is distinct from 'string' or char_length(item->>'topic') not between 1 and 150 or
      jsonb_typeof(item->'text') is distinct from 'string' or char_length(item->>'text') not between 1 and 8000 or
      jsonb_typeof(item->'kind') is distinct from 'string' or item->>'kind' not in ('skill','goal','time','constraint','experience','decision','preference','unclassified','background','exercise','knowledge','task') or
      jsonb_typeof(item->'occurred_on') is distinct from 'string' or item->>'occurred_on' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' or
      (item->>'occurred_on')::date>(current_timestamp at time zone 'UTC')::date or
      (item->>'valid_until' is not null and (item->>'valid_until' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' or (item->>'valid_until')::date<(current_timestamp at time zone 'UTC')::date)) or
      (item?'method' and (jsonb_typeof(item->'method') is distinct from 'string' or char_length(item->>'method')>300)) or
      item->>'topic' ~* '(登录密码|同步口令|恢复码|私钥|API.?密钥|身份证号?|银行卡|银行账号|学号|验证码|password|private.?key|access.?token)' or
      item->>'text' ~* '((密码|口令|密钥|token|password|secret)[[:space:]]*[:=：][[:space:]]*[^[:space:]]{4,}|sk-[A-Za-z0-9_-]{16,}|Bearer[[:space:]]+[A-Za-z0-9._~-]{20,})' or
      (item?'fact_key' and (jsonb_typeof(item->'fact_key') is distinct from 'string' or item->>'fact_key' !~ '^[a-z0-9]+([._-][a-z0-9]+)*$' or char_length(item->>'fact_key')>80)) then raise invalid_parameter_value;end if;
   rid:=item->>'id';
   if rid=any(ids) then raise invalid_parameter_value;end if;
   ids:=array_append(ids,rid);
 end loop;
 return ids;
end$$;

create function shiyi_remote_private.v2_begin(instance_id text,known bigint,access_scope text,access_permission text,expected uuid) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); u uuid; prior shiyi_remote_private.v2_links%rowtype;
begin
 if instance_id is null or instance_id !~ '^[a-f0-9]{32}$' or known is null or access_scope not in ('all_self','selected') or access_permission not in ('reader','writer') then raise invalid_parameter_value;end if;
 perform 1 from auth.users where id=caller for update;
 perform shiyi_remote_private.require_vault_rev(caller,known);
 select * into prior from shiyi_remote_private.v2_links where owner=caller and instance=instance_id for update;
 if expected is null and found then raise insufficient_privilege;end if;
 if expected is not null and (not found or prior.grant_id<>expected or prior.scope<>access_scope or prior.permission<>access_permission) then raise insufficient_privilege;end if;
 -- One pending snapshot per existing instance. A previously published snapshot remains readable.
 delete from shiyi_remote_private.v2_uploads where owner=caller and not published and (expires_at<=clock_timestamp() or instance=instance_id);
 if exists(select 1 from shiyi_remote_private.v2_uploads where owner=caller and not published) then raise serialization_failure;end if;
 if (select count(*) from shiyi_remote_private.v2_links where owner=caller)>=8 and expected is null then raise invalid_parameter_value;end if;
 insert into shiyi_remote_private.v2_uploads(owner,instance,vault_revision,scope,permission,expected_grant)
 values(caller,instance_id,known,access_scope,access_permission,expected) returning upload_id into u;
 return jsonb_build_object('upload',u,'expires_in',600);
end$$;

create function shiyi_remote_private.v2_chunk(upload uuid,part integer,records jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); u shiyi_remote_private.v2_uploads%rowtype; v_ids text[]; bytes integer; payload bytea;
begin
 if part is null or part<0 then raise invalid_parameter_value;end if;
 select * into u from shiyi_remote_private.v2_uploads where upload_id=upload and owner=caller for update;
 if not found or u.published or u.expires_at<=clock_timestamp() then raise insufficient_privilege;end if;
 v_ids:=shiyi_remote_private.v2_validate(records); bytes:=octet_length(records::text);
 if cardinality(v_ids)=0 then raise invalid_parameter_value;end if;
 if exists(select 1 from shiyi_remote_private.v2_chunks c where c.upload_id=upload and c.ordinal<>part and c.ids&&v_ids) then raise invalid_parameter_value;end if;
 if coalesce((select sum(clear_bytes) from shiyi_remote_private.v2_chunks where upload_id=upload and ordinal<>part),0)+bytes>16777216 then raise invalid_parameter_value;end if;
 payload:=extensions.pgp_sym_encrypt(jsonb_build_object('owner',caller,'instance',u.instance,'upload',upload,'ordinal',part,'vault_revision',u.vault_revision,'records',records)::text,shiyi_remote_private.projection_key(),'cipher-algo=aes256,compress-algo=1,disable-mdc=0');
 insert into shiyi_remote_private.v2_chunks(upload_id,ordinal,ids,clear_bytes,sealed) values(upload,part,v_ids,bytes,payload)
 on conflict(upload_id,ordinal) do update set ids=excluded.ids,clear_bytes=excluded.clear_bytes,sealed=excluded.sealed;
 return jsonb_build_object('ok',true,'count',cardinality(v_ids));
end$$;

create function shiyi_remote_private.v2_publish(upload uuid,parts integer,record_count integer) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); u shiyi_remote_private.v2_uploads%rowtype; prior shiyi_remote_private.v2_links%rowtype; n bigint; cnt bigint; maxpart integer; minpart integer; code text; old_upload uuid; total_bytes bigint;
begin
 if parts is null or parts<0 or record_count is null or record_count<0 then raise invalid_parameter_value;end if;
 perform 1 from auth.users where id=caller for update;
 select * into u from shiyi_remote_private.v2_uploads where upload_id=upload and owner=caller for update;
 if not found or u.published or u.expires_at<=clock_timestamp() then raise insufficient_privilege;end if;
 perform shiyi_remote_private.require_vault_rev(caller,u.vault_revision);
 select count(*),coalesce(sum(cardinality(ids)),0),max(ordinal),min(ordinal) into n,cnt,maxpart,minpart from shiyi_remote_private.v2_chunks where upload_id=upload;
 if n<>parts or cnt<>record_count or (parts>0 and (minpart<>0 or maxpart<>parts-1)) then raise invalid_parameter_value;end if;
 -- Account byte budget, not record count. Keep at most one extra staged snapshot for atomic replacement.
 select coalesce(sum(c.clear_bytes),0) into total_bytes from shiyi_remote_private.v2_chunks c
 where c.upload_id=upload or c.upload_id in (select l.upload_id from shiyi_remote_private.v2_links l where l.owner=caller and l.instance<>u.instance);
 if total_bytes>16777216 then raise invalid_parameter_value;end if;
 select * into prior from shiyi_remote_private.v2_links where owner=caller and instance=u.instance for update;
 if u.expected_grant is null then
   if found or (record_count=0 and u.scope='selected') then raise insufficient_privilege;end if;
   code:=shiyi_remote_private.new_secret();
   insert into shiyi_remote_private.v2_links(owner,instance,upload_id,scope,permission,allowed_ids,code_hash,code_expires)
   values(caller,u.instance,upload,u.scope,u.permission,case when u.scope='selected' then
     coalesce((select array_agg(id) from shiyi_remote_private.v2_chunks ch cross join lateral unnest(ch.ids) id where ch.upload_id=upload),'{}'::text[]) else '{}'::text[] end,
     shiyi_remote_private.secret_digest(code),clock_timestamp()+interval '10 minutes');
 else
   if not found or prior.grant_id<>u.expected_grant or prior.scope<>u.scope or prior.permission<>u.permission then raise insufficient_privilege;end if;
   -- Selected mode may shrink but must never expand without another explicit owner grant.
   if u.scope='selected' and exists(select 1 from shiyi_remote_private.v2_chunks c cross join lateral unnest(c.ids) id where c.upload_id=upload and not(id=any(prior.allowed_ids))) then raise insufficient_privilege;end if;
   old_upload:=prior.upload_id;
   update shiyi_remote_private.v2_links set upload_id=upload where owner=caller and instance=u.instance;
   delete from shiyi_remote_private.v2_uploads where upload_id=old_upload;
 end if;
 update shiyi_remote_private.v2_uploads set published=true where upload_id=upload;
 return jsonb_build_object('ok',true,'count',cnt,'code',code);
end$$;

revoke execute on function shiyi_remote_private.v2_validate(jsonb),shiyi_remote_private.v2_begin(text,bigint,text,text,uuid),
 shiyi_remote_private.v2_chunk(uuid,integer,jsonb),shiyi_remote_private.v2_publish(uuid,integer,integer) from public,anon,authenticated;
grant execute on function shiyi_remote_private.v2_begin(text,bigint,text,text,uuid),shiyi_remote_private.v2_chunk(uuid,integer,jsonb),
 shiyi_remote_private.v2_publish(uuid,integer,integer) to authenticated;
create function public.shiyi_site_v2_begin(instance_id text,known bigint,access_scope text,access_permission text,expected uuid) returns jsonb
language sql security invoker set search_path='' as $$select shiyi_remote_private.v2_begin(instance_id,known,access_scope,access_permission,expected)$$;
create function public.shiyi_site_v2_chunk(upload uuid,part integer,records jsonb) returns jsonb
language sql security invoker set search_path='' as $$select shiyi_remote_private.v2_chunk(upload,part,records)$$;
create function public.shiyi_site_v2_publish(upload uuid,parts integer,record_count integer) returns jsonb
language sql security invoker set search_path='' as $$select shiyi_remote_private.v2_publish(upload,parts,record_count)$$;
revoke all on function public.shiyi_site_v2_begin(text,bigint,text,text,uuid),public.shiyi_site_v2_chunk(uuid,integer,jsonb),public.shiyi_site_v2_publish(uuid,integer,integer) from public,anon,authenticated;
grant execute on function public.shiyi_site_v2_begin(text,bigint,text,text,uuid),public.shiyi_site_v2_chunk(uuid,integer,jsonb),public.shiyi_site_v2_publish(uuid,integer,integer) to authenticated;
-- Renewable, revocable grants. A short access token is internal; the user does not re-pair monthly.
alter table shiyi_remote_private.v2_links add column previous_refresh_hash bytea, add column refresh_request uuid,
 add column refresh_retry_until timestamptz, add column refresh_retry_sealed bytea;

create function shiyi_remote_private.v2_claim(pair_code text,instance_id text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare h bytea:=shiyi_remote_private.secret_digest(pair_code);cap text:=shiyi_remote_private.new_secret();refresh text:=shiyi_remote_private.new_secret();found_owner uuid;
begin
 if instance_id is null or instance_id !~ '^[a-f0-9]{32}$' then raise insufficient_privilege;end if;
 update shiyi_remote_private.v2_links set code_hash=null,code_expires=null,
 cap_hash=shiyi_remote_private.secret_digest(cap),cap_expires=clock_timestamp()+interval '15 minutes',
 refresh_hash=shiyi_remote_private.secret_digest(refresh)
 where code_hash=h and instance=instance_id and code_expires>clock_timestamp()
 returning owner into found_owner;
 if found_owner is null then raise insufficient_privilege;end if;
 return jsonb_build_object('capability',cap,'refresh',refresh,'expires_in',900);
end$$;

create function shiyi_remote_private.v2_renew(refresh_token text,instance_id text,request_id uuid) returns jsonb
language plpgsql security definer set search_path='' as $$
declare h bytea:=shiyi_remote_private.secret_digest(refresh_token);g shiyi_remote_private.v2_links%rowtype;
 cap text:=shiyi_remote_private.new_secret();refresh text:=shiyi_remote_private.new_secret();result jsonb;retry jsonb;
begin
 if instance_id is null or instance_id !~ '^[a-f0-9]{32}$' or request_id is null then raise insufficient_privilege;end if;
 select * into g from shiyi_remote_private.v2_links
 where instance=instance_id and (refresh_hash=h or previous_refresh_hash=h) for update;
 if not found then raise insufficient_privilege;end if;
 if g.previous_refresh_hash=h then
   if g.refresh_request is distinct from request_id or g.refresh_retry_until<=clock_timestamp() then raise insufficient_privilege;end if;
   retry:=extensions.pgp_sym_decrypt(g.refresh_retry_sealed,shiyi_remote_private.projection_key())::jsonb;
   if retry->>'grant_id' is distinct from g.grant_id::text or retry->>'instance' is distinct from instance_id or retry->>'request_id' is distinct from request_id::text then raise insufficient_privilege;end if;
   return retry->'result';
 end if;
 result:=jsonb_build_object('capability',cap,'refresh',refresh,'expires_in',900);
 update shiyi_remote_private.v2_links set cap_hash=shiyi_remote_private.secret_digest(cap),cap_expires=clock_timestamp()+interval '15 minutes',
 previous_refresh_hash=h,refresh_hash=shiyi_remote_private.secret_digest(refresh),refresh_request=request_id,
 refresh_retry_until=clock_timestamp()+interval '2 minutes',
 refresh_retry_sealed=extensions.pgp_sym_encrypt(jsonb_build_object('grant_id',g.grant_id,'instance',instance_id,'request_id',request_id,'result',result)::text,shiyi_remote_private.projection_key(),'cipher-algo=aes256,disable-mdc=0')
 where owner=g.owner and instance=g.instance;
 return result;
end$$;

create function shiyi_remote_private.v2_recall(capability text,instance_id text,query text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare h bytea:=shiyi_remote_private.secret_digest(capability);g shiyi_remote_private.v2_links%rowtype;u shiyi_remote_private.v2_uploads%rowtype;
 c shiyi_remote_private.v2_chunks%rowtype;decoded jsonb; candidates jsonb:='[]';evidence jsonb;
 q text:=lower(btrim(query));actual bigint;owner_id uuid;minute_window timestamptz;
begin
 if instance_id is null or instance_id !~ '^[a-f0-9]{32}$' or q is null or char_length(q) not between 1 and 200 then raise invalid_parameter_value;end if;
 select owner into owner_id from shiyi_remote_private.v2_links where cap_hash=h and instance=instance_id and cap_expires>clock_timestamp();
 if owner_id is null then raise insufficient_privilege;end if;
 actual:=shiyi_remote_private.require_vault_rev(owner_id,null);
 select * into g from shiyi_remote_private.v2_links where owner=owner_id and instance=instance_id and cap_hash=h and cap_expires>clock_timestamp() for update;
 if not found then raise insufficient_privilege;end if;
 select * into u from shiyi_remote_private.v2_uploads where upload_id=g.upload_id and owner=g.owner and instance=g.instance and published;
 if not found or u.vault_revision<>actual then raise serialization_failure;end if;
 minute_window:=date_trunc('minute',clock_timestamp());
 if g.recall_window=minute_window and g.recall_hits>=60 then raise sqlstate 'PT429';end if;
 update shiyi_remote_private.v2_links set recall_window=minute_window,recall_hits=case when g.recall_window=minute_window then g.recall_hits+1 else 1 end where owner=g.owner and instance=g.instance;
 for c in select * from shiyi_remote_private.v2_chunks where upload_id=g.upload_id order by ordinal loop
  decoded:=extensions.pgp_sym_decrypt(c.sealed,shiyi_remote_private.projection_key())::jsonb;
  if decoded->>'owner' is distinct from g.owner::text or decoded->>'instance' is distinct from g.instance or decoded->>'upload' is distinct from g.upload_id::text or
     decoded->>'ordinal' is distinct from c.ordinal::text or decoded->>'vault_revision' is distinct from actual::text or jsonb_typeof(decoded->'records') is distinct from 'array' then raise insufficient_privilege;end if;
  -- Keep only the top six across chunks rather than constructing the full clear projection.
  select coalesce(jsonb_agg(item),'[]'::jsonb) into candidates from (
    select item from jsonb_array_elements(candidates||(decoded->'records')) item
    where (item->>'valid_until' is null or (item->>'valid_until')::date >= (clock_timestamp() at time zone 'UTC')::date)
      and (strpos(lower(item->>'topic'),q)>0 or strpos(lower(item->>'text'),q)>0 or strpos(lower(coalesce(item->>'method','')),q)>0)
    order by (strpos(lower(item->>'topic'),q)>0) desc,item->>'occurred_on' desc,item->>'id' limit 6
  ) ranked;
 end loop;
 if g.cap_expires<=clock_timestamp() then raise insufficient_privilege;end if;
 return jsonb_build_object('evidence',candidates,'source','Shiyi account-wide authorized records','vault_revision',actual);
end$$;

create function shiyi_remote_private.v2_revoke(instance_id text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();
begin
 perform 1 from auth.users where id=caller for update;
 delete from shiyi_remote_private.v2_links where owner=caller and instance=instance_id;
 delete from shiyi_remote_private.v2_uploads where owner=caller and instance=instance_id;
 return jsonb_build_object('ok',true);
end$$;
create function shiyi_remote_private.v2_list() returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();result jsonb;
begin
 select coalesce(jsonb_agg(jsonb_build_object('instance',g.instance,'grant_id',g.grant_id,'vault_revision',u.vault_revision,
 'scope',g.scope,'permission',g.permission,'linked',g.refresh_hash is not null,'count',coalesce((select sum(cardinality(c.ids)) from shiyi_remote_private.v2_chunks c where c.upload_id=g.upload_id),0),
 'ids',case when g.scope='selected' then to_jsonb(g.allowed_ids) else '[]'::jsonb end)),'[]'::jsonb) into result
 from shiyi_remote_private.v2_links g join shiyi_remote_private.v2_uploads u on u.upload_id=g.upload_id where g.owner=caller;
 return jsonb_build_object('grants',result);
end$$;
revoke execute on function shiyi_remote_private.v2_claim(text,text),shiyi_remote_private.v2_renew(text,text,uuid),
 shiyi_remote_private.v2_recall(text,text,text),shiyi_remote_private.v2_revoke(text),shiyi_remote_private.v2_list() from public,anon,authenticated;
grant execute on function shiyi_remote_private.v2_claim(text,text),shiyi_remote_private.v2_renew(text,text,uuid),shiyi_remote_private.v2_recall(text,text,text) to anon,authenticated;
grant execute on function shiyi_remote_private.v2_revoke(text),shiyi_remote_private.v2_list() to authenticated;
create function public.shiyi_site_v2_claim(pair_code text,instance_id text) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.v2_claim(pair_code,instance_id)$$;
create function public.shiyi_site_v2_renew(refresh_token text,instance_id text,request_id uuid) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.v2_renew(refresh_token,instance_id,request_id)$$;
create function public.shiyi_site_v2_recall(capability text,instance_id text,query text) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.v2_recall(capability,instance_id,query)$$;
create function public.shiyi_site_v2_revoke(instance_id text) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.v2_revoke(instance_id)$$;
create function public.shiyi_site_v2_list() returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.v2_list()$$;
revoke execute on function public.shiyi_site_v2_claim(text,text),public.shiyi_site_v2_renew(text,text,uuid),public.shiyi_site_v2_recall(text,text,text),public.shiyi_site_v2_revoke(text),public.shiyi_site_v2_list() from public,anon,authenticated;
grant execute on function public.shiyi_site_v2_claim(text,text),public.shiyi_site_v2_renew(text,text,uuid),public.shiyi_site_v2_recall(text,text,text) to anon,authenticated;
grant execute on function public.shiyi_site_v2_revoke(text),public.shiyi_site_v2_list() to authenticated;

-- Encrypted remote write inbox. A successful submit is QUEUED, not a native sync receipt.
create table shiyi_remote_private.v2_inbox(
 owner uuid not null references auth.users(id) on delete cascade, instance text not null, grant_id uuid not null,
 request_id uuid not null, operation text not null check(operation in ('append','replace','delete')),
 base_rev bigint not null check(base_rev>0), target_id text not null check(target_id~'^[a-f0-9]{32}$'),
 digest bytea not null, sealed bytea, state text not null default 'queued' check(state in ('queued','applied','conflict')),
 check ((state='queued' and sealed is not null) or (state<>'queued' and sealed is null)),
 created_at timestamptz not null default clock_timestamp(), applied_rev bigint, primary key(owner,request_id)
);
create index v2_inbox_pending on shiyi_remote_private.v2_inbox(owner,created_at) where state='queued';
alter table shiyi_remote_private.v2_inbox enable row level security;
revoke all on shiyi_remote_private.v2_inbox from public,anon,authenticated;

create function shiyi_remote_private.v2_write(capability text,instance_id text,request_id uuid,operation text,known bigint,record jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare h bytea:=shiyi_remote_private.secret_digest(capability);g shiyi_remote_private.v2_links%rowtype;u shiyi_remote_private.v2_uploads%rowtype;
 owner_id uuid;actual bigint;rid text;old shiyi_remote_private.v2_inbox%rowtype;d bytea;body jsonb;
begin
 if request_id is null or known is null or operation not in ('append','replace','delete') or jsonb_typeof(record) is distinct from 'object' then raise invalid_parameter_value;end if;
 rid:=record->>'id';
 if rid is null or rid !~ '^[a-f0-9]{32}$' then raise invalid_parameter_value;end if;
 if operation='delete' then
  if exists(select 1 from jsonb_object_keys(record) k where k<>'id') then raise invalid_parameter_value;end if;
 else
  perform shiyi_remote_private.v2_validate(jsonb_build_array(record));
  if record->>'topic' ~* '(登录密码|同步口令|恢复码|私钥|API.?密钥|身份证号?|银行卡|银行账号|学号|验证码|password|private.?key|access.?token)' then raise invalid_parameter_value;end if;
  if operation='append' and rid<>replace(request_id::text,'-','') then raise invalid_parameter_value;end if;
 end if;
 select owner into owner_id from shiyi_remote_private.v2_links where cap_hash=h and instance=instance_id and cap_expires>clock_timestamp();
 if owner_id is null then raise insufficient_privilege;end if;
 actual:=shiyi_remote_private.require_vault_rev(owner_id,null);
 select * into g from shiyi_remote_private.v2_links where owner=owner_id and instance=instance_id and cap_hash=h and cap_expires>clock_timestamp() for update;
 if not found or g.permission<>'writer' then raise insufficient_privilege;end if;
 d:=sha256(convert_to(jsonb_build_object('operation',operation,'known',known,'record',record)::text,'UTF8'));
 select * into old from shiyi_remote_private.v2_inbox i where i.owner=owner_id and i.request_id=v2_write.request_id;
 if found then
   if old.instance<>g.instance or old.grant_id<>g.grant_id or old.digest<>d then raise invalid_parameter_value;end if;
   return jsonb_build_object('status',old.state,'request_id',request_id);
 end if;
 select * into u from shiyi_remote_private.v2_uploads where upload_id=g.upload_id and published;
 if not found or u.vault_revision<>actual or actual<>known then raise serialization_failure;end if;
 if operation<>'append' and not exists(select 1 from shiyi_remote_private.v2_chunks c where c.upload_id=g.upload_id and rid=any(c.ids)) then raise insufficient_privilege;end if;
 if operation='append' and exists(select 1 from shiyi_remote_private.v2_chunks c where c.upload_id=g.upload_id and rid=any(c.ids)) then raise invalid_parameter_value;end if;
 -- Selected-scope writers may change currently authorized rows. New records need an explicit scope policy.
 if operation='append' and g.scope<>'all_self' then raise insufficient_privilege;end if;
 if (select count(*) from shiyi_remote_private.v2_inbox i where i.owner=owner_id and i.state='queued')>=256 or
    coalesce((select sum(octet_length(i.sealed)) from shiyi_remote_private.v2_inbox i where i.owner=owner_id and i.state='queued'),0)>2097152 then raise sqlstate 'PT429';end if;
 body:=jsonb_build_object('owner',g.owner,'instance',g.instance,'grant_id',g.grant_id,'request_id',request_id,'operation',operation,'known',known,'record',record);
 insert into shiyi_remote_private.v2_inbox(owner,instance,grant_id,request_id,operation,base_rev,target_id,digest,sealed)
 values(g.owner,g.instance,g.grant_id,request_id,operation,known,rid,d,extensions.pgp_sym_encrypt(body::text,shiyi_remote_private.projection_key(),'cipher-algo=aes256,compress-algo=1,disable-mdc=0'));
 return jsonb_build_object('status','queued','request_id',request_id);
end$$;

create function shiyi_remote_private.v2_pending() returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();i shiyi_remote_private.v2_inbox%rowtype;decoded jsonb;out jsonb:='[]';
begin
 for i in select inbox.* from shiyi_remote_private.v2_inbox inbox
 join shiyi_remote_private.v2_links g on g.owner=inbox.owner and g.instance=inbox.instance and g.grant_id=inbox.grant_id
 where inbox.owner=caller and inbox.state='queued' and g.permission='writer' order by inbox.created_at,inbox.request_id limit 25 loop
   decoded:=extensions.pgp_sym_decrypt(i.sealed,shiyi_remote_private.projection_key())::jsonb;
   if decoded->>'owner' is distinct from caller::text or decoded->>'instance' is distinct from i.instance or decoded->>'grant_id' is distinct from i.grant_id::text or
      decoded->>'request_id' is distinct from i.request_id::text or decoded->>'operation' is distinct from i.operation or decoded->>'known' is distinct from i.base_rev::text or
      decoded->'record'->>'id' is distinct from i.target_id then raise insufficient_privilege;end if;
   out:=out||jsonb_build_array(jsonb_build_object('request_id',i.request_id,'operation',i.operation,'base_rev',i.base_rev,'instance',i.instance,'record',decoded->'record'));
 end loop;
 return jsonb_build_object('operations',out);
end$$;

create function shiyi_remote_private.v2_ack(request_id uuid,known bigint,outcome text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();i shiyi_remote_private.v2_inbox%rowtype;g shiyi_remote_private.v2_links%rowtype;u shiyi_remote_private.v2_uploads%rowtype;
 c shiyi_remote_private.v2_chunks%rowtype;decoded jsonb;desired jsonb;actual jsonb;
begin
 if request_id is null or known is null or outcome not in ('applied','conflict') then raise invalid_parameter_value;end if;
 perform shiyi_remote_private.require_vault_rev(caller,known);
 select * into i from shiyi_remote_private.v2_inbox x where x.owner=caller and x.request_id=v2_ack.request_id for update;
 if not found then raise insufficient_privilege;end if;
 select * into g from shiyi_remote_private.v2_links where owner=caller and instance=i.instance and grant_id=i.grant_id;
 if not found then raise insufficient_privilege;end if;
 if i.state<>'queued' then
  if i.state<>outcome then raise invalid_parameter_value;end if;
  return jsonb_build_object('ok',true,'status',i.state);
 end if;
 if outcome='applied' then
   if known<=i.base_rev then raise serialization_failure;end if;
   select * into u from shiyi_remote_private.v2_uploads where upload_id=g.upload_id and published;
   if not found or u.vault_revision<>known then raise serialization_failure;end if;
   select * into c from shiyi_remote_private.v2_chunks ch where ch.upload_id=g.upload_id and i.target_id=any(ch.ids);
   if i.operation='delete' then
    if found then raise serialization_failure;end if;
   else
    if not found then raise serialization_failure;end if;
    decoded:=extensions.pgp_sym_decrypt(c.sealed,shiyi_remote_private.projection_key())::jsonb;
    if decoded->>'owner' is distinct from caller::text or decoded->>'upload' is distinct from g.upload_id::text or decoded->>'instance' is distinct from g.instance or decoded->>'vault_revision' is distinct from known::text then raise insufficient_privilege;end if;
    select value into actual from jsonb_array_elements(decoded->'records') where value->>'id'=i.target_id;
    desired:=(extensions.pgp_sym_decrypt(i.sealed,shiyi_remote_private.projection_key())::jsonb)->'record';
    if actual is distinct from desired then raise serialization_failure;end if;
   end if;
 end if;
 update shiyi_remote_private.v2_inbox x set state=outcome,applied_rev=known,sealed=null where x.owner=caller and x.request_id=v2_ack.request_id;
 return jsonb_build_object('ok',true,'status',outcome);
end$$;
create or replace function shiyi_remote_private.v2_revoke(instance_id text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();
begin
 perform 1 from auth.users where id=caller for update;
 update shiyi_remote_private.v2_inbox set state='conflict',sealed=null where owner=caller and instance=instance_id and state='queued';
 delete from shiyi_remote_private.v2_links where owner=caller and instance=instance_id;
 delete from shiyi_remote_private.v2_uploads where owner=caller and instance=instance_id;
 return jsonb_build_object('ok',true);
end$$;
create function public.shiyi_site_v2_write(capability text,instance_id text,request_id uuid,operation text,known bigint,record jsonb) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.v2_write(capability,instance_id,request_id,operation,known,record)$$;
create function public.shiyi_site_v2_pending() returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.v2_pending()$$;
create function public.shiyi_site_v2_ack(request_id uuid,known bigint,outcome text) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.v2_ack(request_id,known,outcome)$$;
revoke execute on function shiyi_remote_private.v2_write(text,text,uuid,text,bigint,jsonb),shiyi_remote_private.v2_pending(),shiyi_remote_private.v2_ack(uuid,bigint,text),
 public.shiyi_site_v2_write(text,text,uuid,text,bigint,jsonb),public.shiyi_site_v2_pending(),public.shiyi_site_v2_ack(uuid,bigint,text) from public,anon,authenticated;
grant execute on function shiyi_remote_private.v2_write(text,text,uuid,text,bigint,jsonb),public.shiyi_site_v2_write(text,text,uuid,text,bigint,jsonb) to anon,authenticated;
grant execute on function shiyi_remote_private.v2_pending(),shiyi_remote_private.v2_ack(uuid,bigint,text),public.shiyi_site_v2_pending(),public.shiyi_site_v2_ack(uuid,bigint,text) to authenticated;

commit;
