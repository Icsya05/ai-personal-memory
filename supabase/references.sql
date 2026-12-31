-- Independent owner-only reference archive. Existing self & long-task RPCs cannot modify it.
begin;
create schema if not exists shiyi_references;
revoke all on schema shiyi_references from public,anon,authenticated;
grant usage on schema shiyi_references to authenticated;
create table if not exists shiyi_references.snapshots(
  owner uuid primary key references auth.users(id) on delete cascade,
  rev bigint not null check(rev>0),
  ciphertext text not null check(octet_length(ciphertext) between 40 and 4194304)
);
alter table shiyi_references.snapshots enable row level security;
revoke all on shiyi_references.snapshots from public,anon,authenticated;
grant select,insert,update(rev,ciphertext) on shiyi_references.snapshots to authenticated;
drop policy if exists reference_owner on shiyi_references.snapshots;
create policy reference_owner on shiyi_references.snapshots for all to authenticated
  using(owner=(select auth.uid()) and (select auth.jwt()->>'client_id') is null and coalesce((select auth.jwt()->>'is_anonymous'),'false')<>'true')
  with check(owner=(select auth.uid()) and (select auth.jwt()->>'client_id') is null and coalesce((select auth.jwt()->>'is_anonymous'),'false')<>'true');
create or replace function public.shiyi_reference_read(known bigint) returns jsonb
language plpgsql stable security invoker set search_path='' as $$
declare caller uuid:=auth.uid();
begin
 if caller is null or auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true' then raise insufficient_privilege;end if;
 return coalesce((select jsonb_build_object('rev',rev,'payload',case when rev is distinct from known then ciphertext end)
  from shiyi_references.snapshots where owner=caller),'{"rev":0}'::jsonb);
end$$;
create or replace function public.shiyi_reference_put(expected bigint,payload text) returns jsonb
language plpgsql security invoker set search_path='' as $$
declare caller uuid:=auth.uid();written bigint;
begin
 if caller is null or auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true' then raise insufficient_privilege;end if;
 if expected is null or expected<0 then raise invalid_parameter_value;end if;
 if expected=0 then
  insert into shiyi_references.snapshots values(caller,1,payload) on conflict(owner) do nothing returning rev into written;
 else
  update shiyi_references.snapshots set rev=rev+1,ciphertext=payload where owner=caller and rev=expected returning rev into written;
 end if;
 return jsonb_build_object('ok',written is not null,'rev',written);
end$$;
revoke all on function public.shiyi_reference_read(bigint),public.shiyi_reference_put(bigint,text) from public,anon;
grant execute on function public.shiyi_reference_read(bigint),public.shiyi_reference_put(bigint,text) to authenticated;
commit;
