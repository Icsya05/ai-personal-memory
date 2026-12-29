begin;
create schema if not exists shiyi_private;
revoke all on schema shiyi_private from public, anon, authenticated;
create table if not exists shiyi_private.vaults (
  owner uuid primary key references auth.users(id) on delete cascade,
  rev bigint not null check (rev > 0),
  ciphertext text not null check (octet_length(ciphertext) between 40 and 4194304)
);
alter table shiyi_private.vaults enable row level security;
revoke all on shiyi_private.vaults from public, anon, authenticated;

create or replace function public.shiyi_read(known bigint) returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare caller uuid := auth.uid();
begin
  if caller is null or auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true' then raise insufficient_privilege; end if;
  return coalesce((select jsonb_build_object('rev',rev,'payload',
    case when rev is distinct from known then ciphertext end)
    from shiyi_private.vaults where owner=caller), '{"rev":0}'::jsonb);
end $$;

create or replace function public.shiyi_put(expected bigint, payload text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare caller uuid := auth.uid(); written bigint;
begin
  if caller is null or auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true' then raise insufficient_privilege; end if;
  if expected=0 then
    insert into shiyi_private.vaults values(caller,1,payload)
    on conflict (owner) do nothing returning rev into written;
  else
    update shiyi_private.vaults set ciphertext=payload, rev=rev+1
    where owner=caller and rev=expected returning rev into written;
  end if;
  return jsonb_build_object('ok',written is not null,'rev',written);
end $$;
revoke all on function public.shiyi_read(bigint), public.shiyi_put(bigint,text) from public, anon;
grant execute on function public.shiyi_read(bigint), public.shiyi_put(bigint,text) to authenticated;
commit;
