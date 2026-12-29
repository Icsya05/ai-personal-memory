-- CANDIDATE: apply only after reviewed private pairing API is available.
-- Check deployed shiyi_read definition and grants first; preserve any newer security checks.
-- Adds an optional capability flag; legacy clients can ignore it.
begin;
create or replace function public.shiyi_read(known bigint) returns jsonb
language plpgsql stable security definer set search_path='' as $$
declare caller uuid:=auth.uid();
begin
  if caller is null then raise insufficient_privilege;end if;
  return coalesce((select jsonb_build_object('rev',rev,'payload',
    case when rev is distinct from known then ciphertext end)
    from shiyi_private.vaults where owner=caller),'{"rev":0}'::jsonb)
    || jsonb_build_object('site_projection_ready',true);
end$$;
revoke all on function public.shiyi_read(bigint) from public,anon;
grant execute on function public.shiyi_read(bigint) to authenticated;
commit;

