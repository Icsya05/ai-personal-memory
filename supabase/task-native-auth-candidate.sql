-- Incremental candidate: enforce the native authenticated account boundary for existing task snapshots.
-- Do not recreate or delete the table. Apply after checking existing deployed policy and RPC signatures.
begin;
do $$ begin
  if exists(select 1 from pg_policy where polrelid='shiyi_tasks.snapshots'::regclass and polname<>'task_owner') then
    raise exception 'task authorization: unexpected existing policy, review before migration';
  end if;
end $$;
alter policy task_owner on shiyi_tasks.snapshots
  using (owner=(select auth.uid()) and (select auth.jwt()->>'client_id') is null and coalesce((select auth.jwt()->>'is_anonymous'),'false')<>'true') with check (owner=(select auth.uid()) and (select auth.jwt()->>'client_id') is null and coalesce((select auth.jwt()->>'is_anonymous'),'false')<>'true');

create or replace function public.shiyi_task_read(known bigint) returns jsonb
language plpgsql stable security invoker set search_path='' as $$
declare caller uuid := auth.uid();
begin
  if caller is null or auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true' then raise insufficient_privilege; end if;
  return coalesce((select jsonb_build_object('rev',rev,'payload',
     case when rev is distinct from known then ciphertext end)
     from shiyi_tasks.snapshots where owner=caller),'{"rev":0}'::jsonb);
end $$;

create or replace function public.shiyi_task_put(expected bigint,payload text) returns jsonb
language plpgsql security invoker set search_path='' as $$
declare caller uuid := auth.uid(); written bigint;
begin
  if caller is null or auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true' then raise insufficient_privilege; end if;
  if expected=0 then
    insert into shiyi_tasks.snapshots values(caller,1,payload)
    on conflict (owner) do nothing returning rev into written;
  else
    update shiyi_tasks.snapshots set rev=rev+1,ciphertext=payload
    where owner=caller and rev=expected returning rev into written;
  end if;
  return jsonb_build_object('ok',written is not null,'rev',written);
end $$;
revoke all on function public.shiyi_task_read(bigint),public.shiyi_task_put(bigint,text) from public,anon;
grant execute on function public.shiyi_task_read(bigint),public.shiyi_task_put(bigint,text) to authenticated;
commit;
