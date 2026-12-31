-- Candidate migration. Requires capacity16-candidate.sql (or equivalent deployed
-- capacity RPCs). No ciphertext is rewritten or deleted. Existing larger vaults
-- may shrink but cannot grow beyond their current size until within quota.
begin;
set local lock_timeout='5s';
lock table shiyi_private.vaults in share row exclusive mode;
create table shiyi_private.memory_quotas(
 owner uuid primary key references auth.users(id) on delete cascade,
 limit_bytes integer not null check(limit_bytes between 1048576 and 16777216)
);
alter table shiyi_private.memory_quotas enable row level security;
revoke all on shiyi_private.memory_quotas from public,anon,authenticated;

create function shiyi_private.memory_limit(owner_id uuid) returns integer
language sql stable security definer set search_path='' as $$
 select coalesce((select limit_bytes from shiyi_private.memory_quotas where owner=owner_id),1048576)
$$;
create function shiyi_private.guard_memory_quota() returns trigger
language plpgsql security definer set search_path='' as $$
declare ceiling integer:=shiyi_private.memory_limit(new.owner);
begin
 if tg_op='UPDATE' then ceiling:=greatest(ceiling,octet_length(old.ciphertext));end if;
 if octet_length(new.ciphertext)>ceiling then
   raise invalid_parameter_value using message='capacity: account memory quota exceeded; existing data preserved';
 end if;
 return new;
end$$;
revoke all on function shiyi_private.memory_limit(uuid),shiyi_private.guard_memory_quota() from public,anon,authenticated;
create trigger shiyi_memory_quota before insert or update of ciphertext on shiyi_private.vaults
 for each row execute function shiyi_private.guard_memory_quota();

-- Preserve wire-level max_payload_bytes=16 MiB for protocol negotiation.
-- account_payload_limit is a separate, server-enforced account entitlement.
create or replace function public.shiyi_read(known bigint) returns jsonb
language plpgsql stable security definer set search_path='' as $$
declare caller uuid:=auth.uid(); lim integer; existing integer;
begin
 if caller is null or auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true' then raise insufficient_privilege;end if;
 lim:=shiyi_private.memory_limit(caller);
 select octet_length(ciphertext) into existing from shiyi_private.vaults where owner=caller;
 return coalesce((select jsonb_build_object('rev',rev,'requires_capacity',octet_length(ciphertext)>4194304,
    'payload',case when rev is distinct from known and octet_length(ciphertext)<=4194304 then ciphertext end)
    from shiyi_private.vaults where owner=caller),'{"rev":0,"requires_capacity":false}'::jsonb)
   ||jsonb_build_object('max_payload_bytes',16777216,'account_payload_limit',lim,
      'effective_payload_limit',greatest(lim,coalesce(existing,0)),
      'site_projection_ready',to_regprocedure('public.shiyi_site_grants()') is not null);
end$$;
create or replace function public.shiyi_read_capacity(known bigint) returns jsonb
language plpgsql stable security definer set search_path='' as $$
declare caller uuid:=auth.uid(); lim integer; existing integer;
begin
 if caller is null or auth.jwt()->>'client_id' is not null or coalesce(auth.jwt()->>'is_anonymous','false')='true' then raise insufficient_privilege;end if;
 lim:=shiyi_private.memory_limit(caller);
 select octet_length(ciphertext) into existing from shiyi_private.vaults where owner=caller;
 return coalesce((select jsonb_build_object('rev',rev,'payload',case when rev is distinct from known then ciphertext end)
    from shiyi_private.vaults where owner=caller),'{"rev":0}'::jsonb)
   ||jsonb_build_object('max_payload_bytes',16777216,'account_payload_limit',lim,
      'effective_payload_limit',greatest(lim,coalesce(existing,0)),
      'site_projection_ready',to_regprocedure('public.shiyi_site_grants()') is not null);
end$$;
revoke all on function public.shiyi_read(bigint),public.shiyi_read_capacity(bigint) from public,anon;
grant execute on function public.shiyi_read(bigint),public.shiyi_read_capacity(bigint) to authenticated;
commit;
