-- Candidate: ordinary-memory 16 MiB encrypted payload, long-task channel stays separate 4 MiB.
-- Verify deployed constraint names and existing RPC definitions before applying.
-- v1 reads/puts remain bounded so older apps cannot truncate a large upgraded vault.
begin;
do $$ begin
  if not exists(select 1 from pg_constraint
    where conrelid='shiyi_private.vaults'::regclass and conname='vaults_ciphertext_check'
      and contype='c' and convalidated
      and regexp_replace(pg_get_constraintdef(oid),'[[:space:]()]','','g')=
        'CHECKoctet_lengthciphertext>=40ANDoctet_lengthciphertext<=4194304')
    or exists(select 1 from pg_constraint
      where conrelid='shiyi_private.vaults'::regclass and contype='c'
        and conname<>'vaults_ciphertext_check' and pg_get_constraintdef(oid) like '%ciphertext%') then
    raise exception 'capacity: deployed legacy ciphertext constraint does not match expected';
  end if;
end $$;
alter table shiyi_private.vaults drop constraint vaults_ciphertext_check;
alter table shiyi_private.vaults add constraint vaults_ciphertext_capacity16_check
  check (octet_length(ciphertext) between 40 and 16777216);

create or replace function public.shiyi_read(known bigint) returns jsonb
language plpgsql stable security definer set search_path='' as $$
declare caller uuid:=auth.uid();
begin
  if caller is null or (auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true') then raise insufficient_privilege;end if;
  return coalesce((select jsonb_build_object('rev',rev,'requires_capacity',octet_length(ciphertext)>4194304,
      'payload',case when rev is distinct from known and octet_length(ciphertext)<=4194304 then ciphertext end)
    from shiyi_private.vaults where owner=caller),'{"rev":0,"requires_capacity":false}'::jsonb)
    || jsonb_build_object('max_payload_bytes',16777216,'site_projection_ready',to_regprocedure('public.shiyi_site_grants()') is not null);
end$$;

create or replace function public.shiyi_put(expected bigint,payload text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=auth.uid();written bigint;
begin
  if caller is null or (auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true') then raise insufficient_privilege;end if;
  if payload is null or octet_length(payload) not between 40 and 4194304 then
    raise invalid_parameter_value using message='capacity: legacy client limit 4 MiB';
  end if;
  if expected=0 then
    insert into shiyi_private.vaults values(caller,1,payload)
      on conflict(owner) do nothing returning rev into written;
  else
    update shiyi_private.vaults set ciphertext=payload,rev=rev+1
      where owner=caller and rev=expected and octet_length(ciphertext)<=4194304 returning rev into written;
    if written is null and exists(select 1 from shiyi_private.vaults
      where owner=caller and rev=expected and octet_length(ciphertext)>4194304) then
      raise invalid_parameter_value using message='capacity: upgrade client before syncing this vault';
    end if;
  end if;
  return jsonb_build_object('ok',written is not null,'rev',written);
end$$;

create function public.shiyi_read_capacity(known bigint) returns jsonb
language plpgsql stable security definer set search_path='' as $$
declare caller uuid:=auth.uid();
begin
  if caller is null or (auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true') then raise insufficient_privilege;end if;
  return coalesce((select jsonb_build_object('rev',rev,'payload',case when rev is distinct from known then ciphertext end)
    from shiyi_private.vaults where owner=caller),'{"rev":0}'::jsonb)
    || jsonb_build_object('max_payload_bytes',16777216,'site_projection_ready',to_regprocedure('public.shiyi_site_grants()') is not null);
end$$;

create function public.shiyi_put_capacity(expected bigint,payload text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=auth.uid();written bigint;
begin
  if caller is null or (auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true') then raise insufficient_privilege;end if;
  if payload is null or octet_length(payload) not between 40 and 16777216 then
    raise invalid_parameter_value using message='capacity: maximum 16 MiB';
  end if;
  if expected=0 then
    insert into shiyi_private.vaults values(caller,1,payload)
      on conflict(owner) do nothing returning rev into written;
  else
    update shiyi_private.vaults set ciphertext=payload,rev=rev+1
      where owner=caller and rev=expected returning rev into written;
  end if;
  return jsonb_build_object('ok',written is not null,'rev',written);
end$$;
revoke all on function public.shiyi_read(bigint),public.shiyi_put(bigint,text),
  public.shiyi_read_capacity(bigint),public.shiyi_put_capacity(bigint,text) from public,anon;
grant execute on function public.shiyi_read(bigint),public.shiyi_put(bigint,text),
  public.shiyi_read_capacity(bigint),public.shiyi_put_capacity(bigint,text) to authenticated;
commit;
