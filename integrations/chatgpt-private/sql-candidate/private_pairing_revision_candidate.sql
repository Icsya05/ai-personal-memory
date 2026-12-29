-- CANDIDATE for isolated role and transactional tests only. Do not deploy.
-- Only explicitly approved projection; no native vault or key access.
-- Production still needs reviewed projection-at-rest protection, refresh/version
-- handling, abuse limits and actual Sites owner identity validation.
begin;
create schema shiyi_remote_private;
revoke all on schema shiyi_remote_private from public,anon,authenticated;
grant usage on schema shiyi_remote_private to anon,authenticated;

create table shiyi_remote_private.grants (
  owner uuid not null references auth.users(id) on delete cascade,
  instance text not null check (instance ~ '^[a-f0-9]{32}$'),
  grant_id uuid not null default gen_random_uuid(),
  projection_revision bigint not null default 1 check (projection_revision>0),
  vault_revision bigint not null check(vault_revision>0),
  ids text[] not null check (cardinality(ids) between 1 and 100),
  projection jsonb not null check (jsonb_typeof(projection)='array' and octet_length(projection::text)<=262144),
  code_hash bytea unique,
  code_expires timestamptz,
  cap_hash bytea unique,
  cap_expires timestamptz,
  primary key(owner,instance)
);
alter table shiyi_remote_private.grants enable row level security;
revoke all on table shiyi_remote_private.grants from public,anon,authenticated;

create function shiyi_remote_private.native_owner() returns uuid
language plpgsql stable set search_path='' as $$
declare caller uuid:=auth.uid();
begin
  if caller is null or auth.jwt()->>'client_id' is not null then
    raise insufficient_privilege;
  end if;
  return caller;
end$$;

create function shiyi_remote_private.new_secret() returns text
language sql volatile set search_path='' as $$
select replace(gen_random_uuid()::text,'-','')||replace(gen_random_uuid()::text,'-','')
$$;

create function shiyi_remote_private.secret_digest(secret text) returns bytea
language plpgsql immutable set search_path='' as $$
begin
  if secret is null or secret !~ '^[a-f0-9]{64}$' then
    raise insufficient_privilege;
  end if;
  return sha256(convert_to(secret,'UTF8'));
end$$;

create function shiyi_remote_private.valid_projection(records jsonb) returns text[]
language plpgsql immutable set search_path='' as $$
declare item jsonb; ids text[]:='{}'; rid text;
begin
  if records is null or jsonb_typeof(records) is distinct from 'array' then
    raise invalid_parameter_value;
  end if;
  if jsonb_array_length(records)>100 or octet_length(records::text)>262144 then
    raise invalid_parameter_value;
  end if;
  for item in select value from jsonb_array_elements(records) loop
    if jsonb_typeof(item) is distinct from 'object' or
       not (item ?& array['id','topic','text','occurred_on']) or
       exists (select 1 from jsonb_object_keys(item) k where k not in ('id','topic','text','occurred_on')) or
       jsonb_typeof(item->'id') is distinct from 'string' or
       jsonb_typeof(item->'topic') is distinct from 'string' or
       jsonb_typeof(item->'text') is distinct from 'string' or
       jsonb_typeof(item->'occurred_on') is distinct from 'string' or
       item->>'id' !~ '^[a-f0-9]{32}$' or
       char_length(item->>'topic') not between 1 and 150 or
       char_length(item->>'text') not between 1 and 2000 or
       item->>'occurred_on' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' then
      raise invalid_parameter_value;
    end if;
    rid:=item->>'id';
    if rid=any(ids) then raise invalid_parameter_value; end if;
    ids:=array_append(ids,rid);
  end loop;
  return ids;
end$$;

create function shiyi_remote_private.require_vault_rev(caller uuid, known bigint) returns bigint
language plpgsql security definer set search_path='' as $$
declare current_rev bigint;
begin
  select rev into current_rev from shiyi_private.vaults where owner=caller for share;
  if current_rev is null or (known is not null and current_rev<>known) then
    raise serialization_failure;
  end if;
  return current_rev;
end$$;

create function shiyi_remote_private.pair_create(instance_id text, known bigint, records jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();
        selected text[]:=shiyi_remote_private.valid_projection(records);
        code text:=shiyi_remote_private.new_secret();
begin
  if instance_id is null or instance_id !~ '^[a-f0-9]{32}$' or cardinality(selected)=0 or known is null then
    raise invalid_parameter_value;
  end if;
  -- Serialize per owner to limit retained grants. Native client auth precedes this lock.
  perform 1 from auth.users where id=caller for update;
  perform shiyi_remote_private.require_vault_rev(caller,known);
  delete from shiyi_remote_private.grants g where g.owner=caller and
    (g.cap_expires is null or g.cap_expires<=now()) and
    (g.code_expires is null or g.code_expires<=now());
  if not exists(select 1 from shiyi_remote_private.grants g where g.owner=caller and g.instance=instance_id)
    and (select count(*) from shiyi_remote_private.grants g where g.owner=caller)>=8 then
    raise invalid_parameter_value;
  end if;
  insert into shiyi_remote_private.grants(owner,instance,vault_revision,ids,projection,code_hash,code_expires)
    values(caller,instance_id,known,selected,records,shiyi_remote_private.secret_digest(code),now()+interval '10 minutes')
  on conflict(owner,instance) do update set
    grant_id=gen_random_uuid(),projection_revision=1,vault_revision=known,
    ids=excluded.ids,projection=excluded.projection,code_hash=excluded.code_hash,
    code_expires=excluded.code_expires,cap_hash=null,cap_expires=null;
  return jsonb_build_object('code',code,'expires_in',600);
end$$;

create function shiyi_remote_private.pair_claim(pair_code text, instance_id text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare h bytea:=shiyi_remote_private.secret_digest(pair_code);
        cap text:=shiyi_remote_private.new_secret();
        claimed uuid;
begin
  if instance_id is null or instance_id !~ '^[a-f0-9]{32}$' then raise insufficient_privilege; end if;
  update shiyi_remote_private.grants g set code_hash=null,code_expires=null,
    cap_hash=shiyi_remote_private.secret_digest(cap),cap_expires=now()+interval '30 days'
    where g.code_hash=h and g.instance=instance_id and g.code_expires>now()
    returning g.owner into claimed;
  if claimed is null then raise insufficient_privilege; end if;
  return jsonb_build_object('capability',cap,'expires_in',2592000);
end$$;

create function shiyi_remote_private.grant_list() returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); results jsonb;
begin
  select coalesce(jsonb_agg(jsonb_build_object('instance',g.instance,'grant_id',g.grant_id,
    'ids',g.ids,'projection_revision',g.projection_revision,'vault_revision',g.vault_revision,
    'linked',g.cap_expires>now(),'expires_at',coalesce(g.cap_expires,g.code_expires))
    order by g.instance),'[]'::jsonb) into results from shiyi_remote_private.grants g
    where g.owner=caller and (g.cap_expires>now() or g.code_expires>now());
  return jsonb_build_object('grants',results);
end$$;

create function shiyi_remote_private.projection_update(instance_id text, expected_grant uuid,
  expected_version bigint, known bigint, records jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();
        selected text[]:=shiyi_remote_private.valid_projection(records);
        current_grant shiyi_remote_private.grants%rowtype;
begin
  if known is null or expected_grant is null or expected_version is null then raise invalid_parameter_value;end if;
  perform shiyi_remote_private.require_vault_rev(caller,known);
  select * into current_grant from shiyi_remote_private.grants g
    where g.owner=caller and g.instance=instance_id
    and (g.cap_expires>now() or g.code_expires>now()) for update;
  if not found or current_grant.grant_id<>expected_grant or not (selected<@current_grant.ids) then
    raise insufficient_privilege;
  end if;
  if current_grant.projection_revision<>expected_version then raise serialization_failure;end if;
  update shiyi_remote_private.grants g set projection=records,vault_revision=known,
    projection_revision=g.projection_revision+1
    where g.owner=caller and g.instance=instance_id;
  return jsonb_build_object('ok',true,'projection_revision',expected_version+1);
end$$;

create function shiyi_remote_private.pair_revoke(instance_id text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();
begin
  delete from shiyi_remote_private.grants g where g.owner=caller and g.instance=instance_id;
  return jsonb_build_object('ok',true);
end$$;

create function shiyi_remote_private.recall(capability text, instance_id text, query text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare h bytea:=shiyi_remote_private.secret_digest(capability);
        snapshot jsonb; q text:=lower(btrim(query)); evidence jsonb; owner_id uuid; actual_rev bigint; shared_rev bigint;
begin
  if instance_id is null or instance_id !~ '^[a-f0-9]{32}$' then raise insufficient_privilege; end if;
  if q is null or char_length(q) not between 1 and 200 then raise invalid_parameter_value; end if;
  select g.owner into owner_id from shiyi_remote_private.grants g
    where g.cap_hash=h and g.instance=instance_id and g.cap_expires>now();
  if owner_id is null then raise insufficient_privilege;end if;
  actual_rev:=shiyi_remote_private.require_vault_rev(owner_id,null);
  select g.projection,g.vault_revision into snapshot,shared_rev from shiyi_remote_private.grants g
    where g.cap_hash=h and g.instance=instance_id and g.cap_expires>now() and g.owner=owner_id for share;
  if snapshot is null then raise insufficient_privilege; end if;
  if actual_rev<>shared_rev then raise serialization_failure;end if;
  select coalesce(jsonb_agg(r),'[]'::jsonb) into evidence from (
    select jsonb_build_object('id',item->>'id','topic',item->>'topic',
      'text',left(item->>'text',800),'occurred_on',item->>'occurred_on') as r
    from jsonb_array_elements(snapshot) item
    where strpos(lower(item->>'topic'),q)>0 or strpos(lower(item->>'text'),q)>0
    order by item->>'occurred_on' desc,item->>'id' limit 6
  ) matches;
  return jsonb_build_object('evidence',evidence,'source','Shiyi explicitly shared records');
end$$;

revoke execute on all functions in schema shiyi_remote_private from public,anon,authenticated;
grant execute on function shiyi_remote_private.pair_create(text,bigint,jsonb),
  shiyi_remote_private.grant_list(),shiyi_remote_private.projection_update(text,uuid,bigint,bigint,jsonb),
  shiyi_remote_private.pair_revoke(text) to authenticated;
grant execute on function shiyi_remote_private.pair_claim(text,text),
  shiyi_remote_private.recall(text,text,text) to anon,authenticated;

create function public.shiyi_site_pair_create(instance_id text, known bigint, records jsonb) returns jsonb
language sql security invoker set search_path='' as $$
select shiyi_remote_private.pair_create(instance_id,known,records)
$$;
create function public.shiyi_site_pair_claim(pair_code text, instance_id text) returns jsonb
language sql security invoker set search_path='' as $$
select shiyi_remote_private.pair_claim(pair_code,instance_id)
$$;
create function public.shiyi_site_grants() returns jsonb language sql security invoker set search_path='' as $$
select shiyi_remote_private.grant_list()
$$;
create function public.shiyi_site_projection_update(instance_id text, expected_grant uuid, expected_version bigint, known bigint, records jsonb) returns jsonb
language sql security invoker set search_path='' as $$
select shiyi_remote_private.projection_update(instance_id,expected_grant,expected_version,known,records)
$$;
create function public.shiyi_site_pair_revoke(instance_id text) returns jsonb
language sql security invoker set search_path='' as $$
select shiyi_remote_private.pair_revoke(instance_id)
$$;
create function public.shiyi_site_recall(capability text, instance_id text, query text) returns jsonb
language sql security invoker set search_path='' as $$
select shiyi_remote_private.recall(capability,instance_id,query)
$$;
revoke all on function public.shiyi_site_pair_create(text,bigint,jsonb),public.shiyi_site_grants(),
public.shiyi_site_pair_claim(text,text),public.shiyi_site_projection_update(text,uuid,bigint,bigint,jsonb),
public.shiyi_site_pair_revoke(text),public.shiyi_site_recall(text,text,text)
from public,anon,authenticated;
grant execute on function public.shiyi_site_pair_create(text,bigint,jsonb),public.shiyi_site_grants(),
public.shiyi_site_projection_update(text,uuid,bigint,bigint,jsonb),public.shiyi_site_pair_revoke(text) to authenticated;
grant execute on function public.shiyi_site_pair_claim(text,text),public.shiyi_site_recall(text,text,text) to anon,authenticated;
commit;

