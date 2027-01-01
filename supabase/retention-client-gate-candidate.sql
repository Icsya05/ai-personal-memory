-- OFFLINE CANDIDATE ONLY. Install once, after capacity16, private Site V2,
-- shared budget V2 and associations V1. See the lifecycle notes for assumptions.
begin;
set local lock_timeout='5s';
do $$
begin
 if not exists(select from shiyi_quota_private.budget where singleton)
    or not exists(select from pg_trigger where tgrelid='shiyi_remote_private.v2_chunks'::regclass
                  and tgname='shiyi_v2_chunk_budget' and tgenabled in ('O','A'))
    or not exists(select from pg_trigger where tgrelid='shiyi_associations.snapshots'::regclass
                  and tgname='association_budget' and tgenabled in ('O','A'))
    or to_regprocedure('shiyi_remote_private.native_owner()') is null
    or to_regprocedure('shiyi_remote_private.v2_begin(text,bigint,text,text,uuid)') is null
    or to_regprocedure('shiyi_remote_private.v2_list()') is null
 then raise exception 'missing retention prerequisites';end if;
end$$;

-- Presence is the gate. There is no separately callable enable or disable RPC.
create table shiyi_private.retention_client_gate (
 owner uuid primary key references auth.users(id) on delete cascade,
 rev bigint not null check(rev>0),
 ciphertext text not null check(octet_length(ciphertext) between 40 and 2097152),
 blocked text[] not null check(cardinality(blocked)<=65536),
 enabled_at timestamptz not null default now()
);
alter table shiyi_private.retention_client_gate enable row level security;
revoke all on shiyi_private.retention_client_gate from public,anon,authenticated;

-- Charge actual sidecar bytes plus the 32 ASCII bytes of each validated ID.
-- Keep existing V2/association counters, including any administrator limit.
create function shiyi_quota_private.track_retention() returns trigger
language plpgsql security definer set search_path='' as $$
declare delta bigint:=0;
begin
 if tg_relid<>'shiyi_private.retention_client_gate'::regclass then raise insufficient_privilege;end if;
 if tg_op<>'INSERT' then delta:=-octet_length(old.ciphertext)-32*cardinality(old.blocked);end if;
 if tg_op<>'DELETE' then delta:=delta+octet_length(new.ciphertext)+32*cardinality(new.blocked);end if;
 update shiyi_quota_private.budget set used_bytes=used_bytes+delta
 where singleton and used_bytes+delta>=0 and (delta<=0 or used_bytes+delta<=limit_bytes);
 if not found then raise exception 'shiyi_shared_storage_budget';end if;
 return null;
end$$;
revoke all on function shiyi_quota_private.track_retention() from public,anon,authenticated;
create trigger retention_budget after insert or update or delete on shiyi_private.retention_client_gate
 for each row execute function shiyi_quota_private.track_retention();

-- FOR SHARE conflicts with policy_put's FOR NO KEY UPDATE, even before the
-- first policy row exists. Read the gate in a fresh statement after waiting.
create function shiyi_private.retention_lock(owner_id uuid) returns void
language plpgsql security definer set search_path='' as $$
begin
 if current_setting('transaction_isolation')<>'read committed' then raise serialization_failure;end if;
 perform 1 from auth.users where id=owner_id for share;
 if not found then raise insufficient_privilege;end if;
end$$;
create function shiyi_private.retention_guard(want_enabled boolean) returns void
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();
begin
 perform shiyi_private.retention_lock(caller);
 if exists(select from shiyi_private.retention_client_gate where owner=caller) is distinct from want_enabled then
   raise insufficient_privilege using message='retention client upgrade required';
 end if;
end$$;
revoke all on function shiyi_private.retention_lock(uuid),shiyi_private.retention_guard(boolean) from public,anon,authenticated;

-- Retain the original implementation, constraints, budget checks and ACLs
-- behind non-callable entry points. This migration must not run on an unknown schema.
alter function public.shiyi_read(bigint) rename to shiyi_read_internal_retention;
alter function public.shiyi_put(bigint,text) rename to shiyi_put_internal_retention;
alter function public.shiyi_read_capacity(bigint) rename to shiyi_read_capacity_internal_retention;
alter function public.shiyi_put_capacity(bigint,text) rename to shiyi_put_capacity_internal_retention;
revoke all on function public.shiyi_read_internal_retention(bigint),
 public.shiyi_put_internal_retention(bigint,text),public.shiyi_read_capacity_internal_retention(bigint),
 public.shiyi_put_capacity_internal_retention(bigint,text) from public,anon,authenticated;

create function public.shiyi_read(known bigint) returns jsonb
language plpgsql security definer set search_path='' as $$
begin perform shiyi_private.retention_guard(false);return public.shiyi_read_internal_retention(known);end$$;
create function public.shiyi_put(expected bigint,payload text) returns jsonb
language plpgsql security definer set search_path='' as $$
begin perform shiyi_private.retention_guard(false);return public.shiyi_put_internal_retention(expected,payload);end$$;
create function public.shiyi_read_capacity(known bigint) returns jsonb
language plpgsql security definer set search_path='' as $$
begin perform shiyi_private.retention_guard(false);return public.shiyi_read_capacity_internal_retention(known);end$$;
create function public.shiyi_put_capacity(expected bigint,payload text) returns jsonb
language plpgsql security definer set search_path='' as $$
begin perform shiyi_private.retention_guard(false);return public.shiyi_put_capacity_internal_retention(expected,payload);end$$;

-- New clients use only the capacity RPCs after explicit activation.
create function public.shiyi_retention_read(known bigint) returns jsonb
language plpgsql security definer set search_path='' as $$
begin
 perform shiyi_private.retention_guard(true);
 -- The stable readers use a single statement snapshot. Probe the normal
 -- reader at the actual capacity revision to avoid a second ciphertext copy.
 -- Carry forward Site and entitlement flags without a legacy large-vault retry.
 return (with cap as materialized (
   select public.shiyi_read_capacity_internal_retention(known) as doc
 ) select (public.shiyi_read_internal_retention((doc->>'rev')::bigint)
           -array['rev','payload','requires_capacity']) || doc from cap);
end$$;
create function public.shiyi_retention_put(expected bigint,payload text) returns jsonb
language plpgsql security definer set search_path='' as $$
begin perform shiyi_private.retention_guard(true);return public.shiyi_put_capacity_internal_retention(expected,payload);end$$;

-- Serialize ordinary uploads against policy changes, including first creation.
create function public.shiyi_retention_put_checked(expected bigint,payload text,policy_revision bigint) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); current_rev bigint;
begin
 if policy_revision is null or policy_revision<1 or
    current_setting('transaction_isolation')<>'read committed' then raise serialization_failure;end if;
 perform shiyi_private.retention_lock(caller);
 select rev into current_rev from shiyi_private.retention_client_gate where owner=caller;
 if current_rev is distinct from policy_revision then return jsonb_build_object('ok',false,'rev',null);end if;
 return public.shiyi_put_capacity_internal_retention(expected,payload);
end$$;

-- Legacy ordinary Site is independent of task_v1_grants and reference_v1_grants,
-- which extend V2 links. Preserve those links and their entire consent scope.
create function shiyi_private.retention_guard_site() returns trigger
language plpgsql security definer set search_path='' as $$
begin
 perform shiyi_private.retention_lock(new.owner);
 if exists(select from shiyi_private.retention_client_gate where owner=new.owner) then
   raise insufficient_privilege using message='retention Site upgrade required';
 end if;
 return new;
end$$;
revoke all on function shiyi_private.retention_guard_site() from public,anon,authenticated;
create trigger retention_gate_legacy_site before insert or update of owner on shiyi_remote_private.grants
 for each row execute function shiyi_private.retention_guard_site();

-- Published snapshots with newly blocked IDs become inaccessible, never staged.
-- Keep all original bytes charged until normal replacement/revocation cascades.
alter table shiyi_remote_private.v2_uploads add column retention_pending boolean not null default false,
 add constraint retention_inactive_upload check(not retention_pending or
   (not published and expires_at='-infinity'::timestamptz));

-- Same V2 begin and list contracts. Exclude retained, invalid uploads from
-- staging cleanup and expose a retry hint even when vault_revision is unchanged.
create or replace function shiyi_remote_private.v2_begin(instance_id text,known bigint,access_scope text,access_permission text,expected uuid) returns jsonb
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
 delete from shiyi_remote_private.v2_uploads where owner=caller and not published and not retention_pending and (expires_at<=clock_timestamp() or instance=instance_id);
 if exists(select 1 from shiyi_remote_private.v2_uploads where owner=caller and not published and not retention_pending) then raise serialization_failure;end if;
 if (select count(*) from shiyi_remote_private.v2_links where owner=caller)>=8 and expected is null then raise invalid_parameter_value;end if;
 insert into shiyi_remote_private.v2_uploads(owner,instance,vault_revision,scope,permission,expected_grant)
 values(caller,instance_id,known,access_scope,access_permission,expected) returning upload_id into u;
 return jsonb_build_object('upload',u,'expires_in',600);
end$$;

create or replace function shiyi_remote_private.v2_list() returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();result jsonb;
begin
 select coalesce(jsonb_agg(jsonb_build_object('instance',g.instance,'grant_id',g.grant_id,'vault_revision',u.vault_revision,
 'retention_pending',u.retention_pending,'scope',g.scope,'permission',g.permission,'linked',g.refresh_hash is not null,'count',coalesce((select sum(cardinality(c.ids)) from shiyi_remote_private.v2_chunks c where c.upload_id=g.upload_id),0),
 'ids',case when g.scope='selected' then to_jsonb(g.allowed_ids) else '[]'::jsonb end)),'[]'::jsonb) into result
 from shiyi_remote_private.v2_links g join shiyi_remote_private.v2_uploads u on u.upload_id=g.upload_id where g.owner=caller;
 return jsonb_build_object('grants',result);
end$$;

-- V2 chunk takes its upload row lock before computing authoritative ids from
-- records. Take the same lock here, then read policy in a separate statement.
-- Do NOT acquire auth.users after an upload lock (publish takes them in reverse).
create function shiyi_private.retention_guard_chunk() returns trigger
language plpgsql security definer set search_path='' as $$
declare owner_id uuid;
begin
 if current_setting('transaction_isolation')<>'read committed' then raise serialization_failure;end if;
 select owner into owner_id from shiyi_remote_private.v2_uploads
 where upload_id=new.upload_id and not published and not retention_pending for update;
 if not found or exists(
   select from shiyi_private.retention_client_gate p
     cross join lateral unnest(p.blocked) b(id) join unnest(new.ids) x(id) using(id)
   where p.owner=owner_id)
 then raise insufficient_privilege using message='retention projection denied';end if;
 return new;
end$$;
create trigger retention_chunk before insert or update on shiyi_remote_private.v2_chunks
 for each row execute function shiyi_private.retention_guard_chunk();

-- A whole staged upload may predate the policy. V2 publish holds auth.users
-- and the upload lock; rejecting this final flip rolls back link changes too.
create function shiyi_private.retention_guard_publish() returns trigger
language plpgsql security definer set search_path='' as $$
begin
 if current_setting('transaction_isolation')<>'read committed' then raise serialization_failure;end if;
 if exists(
   select from shiyi_private.retention_client_gate p cross join lateral unnest(p.blocked) b(id)
   join (select unnest(c.ids) id from shiyi_remote_private.v2_chunks c
         where c.upload_id=new.upload_id) x using(id)
   where p.owner=new.owner)
 then raise insufficient_privilege using message='retention projection denied';end if;
 return new;
end$$;
create trigger retention_publish before insert or update of published on shiyi_remote_private.v2_uploads
 for each row when (new.published) execute function shiyi_private.retention_guard_publish();
revoke all on function shiyi_private.retention_guard_chunk(),shiyi_private.retention_guard_publish()
 from public,anon,authenticated;

create function public.shiyi_policy_read(known bigint) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();
begin
 perform shiyi_private.retention_lock(caller);
 return coalesce((select jsonb_build_object('rev',p.rev,'enabled',true,'blocked',p.blocked,
    'payload',case when p.rev is distinct from known then p.ciphertext end)
   from shiyi_private.retention_client_gate p where p.owner=caller),
   '{"rev":0,"enabled":false,"blocked":[],"payload":null}'::jsonb);
end$$;

create function public.shiyi_policy_put(expected bigint,payload text,vault_rev bigint,association_rev bigint,task_revision bigint,blocked text[])
returns jsonb language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); previous bigint; written bigint;
begin
 if expected is null or expected<0 or payload is null or octet_length(payload) not between 40 and 2097152
    or vault_rev is null or vault_rev<1 or association_rev is null or association_rev<1
    or task_revision is null or task_revision<1
    or blocked is null or cardinality(blocked)>65536 or array_ndims(blocked)>1
    or exists(select from unnest(blocked) x where x is null or x !~ '^[a-f0-9]{32}$')
    or cardinality(blocked)<>(select count(distinct x) from unnest(blocked) x)
 then raise invalid_parameter_value using message='invalid retention snapshot';end if;
 if current_setting('transaction_isolation')<>'read committed' then raise serialization_failure;end if;
 -- Same first row as V1 create and V2 begin/publish/revoke. NO KEY UPDATE
 -- conflicts with their UPDATE lock and other policy writers, while permitting
 -- FK KEY SHARE checks of an inbox writer already holding the link row.
 perform 1 from auth.users where id=caller for no key update;
 if not found then raise insufficient_privilege;end if;
 select rev into previous from shiyi_private.retention_client_gate where owner=caller;
 if coalesce(previous,0)<>expected then return jsonb_build_object('ok',false,'rev',null);end if;
 perform 1 from shiyi_private.vaults v where v.owner=caller and v.rev=vault_rev for share;
 if not found then raise serialization_failure;end if;
 perform 1 from shiyi_associations.snapshots a where a.owner=caller and a.rev=association_rev for share;
 if not found then raise serialization_failure;end if;
 perform 1 from shiyi_tasks.snapshots t where t.owner=caller and t.rev=task_revision for share;
 if not found then raise serialization_failure;end if;
 if exists(select from shiyi_remote_private.grants where owner=caller) then
   raise insufficient_privilege using message='retention Site upgrade required';
 end if;

 -- Drain in-flight recall/association readers and chunk writers before taking
 -- a fresh snapshot of IDs. Never hold the shared budget while waiting for them.
 perform 1 from shiyi_remote_private.v2_links where owner=caller order by instance for update;
 perform 1 from shiyi_remote_private.v2_uploads where owner=caller order by upload_id for update;
 -- Change the corresponding link tuple version as well, without changing
 -- grant/credential values. A reader with a pre-existing repeatable snapshot
 -- must fail its SELECT FOR UPDATE on the link instead of seeing old chunks.
 with invalidated as (
 update shiyi_remote_private.v2_uploads u
 set retention_pending=true,published=false,expires_at='-infinity'
 where u.owner=caller and u.published and u.upload_id in (
   select x.upload_id from (
     select c.upload_id,unnest(c.ids) id from shiyi_remote_private.v2_chunks c
     join shiyi_remote_private.v2_uploads s using(upload_id) where s.owner=caller and s.published
   ) x join unnest(blocked) b(id) using(id)
 ) returning u.upload_id
 )
 update shiyi_remote_private.v2_links g set upload_id=g.upload_id
 from invalidated i where g.owner=caller and i.upload_id=g.upload_id;

 if expected=0 then
   insert into shiyi_private.retention_client_gate(owner,rev,ciphertext,blocked)
   values(caller,1,payload,shiyi_policy_put.blocked) returning rev into written;
 else
   update shiyi_private.retention_client_gate p
   set rev=p.rev+1,ciphertext=payload,blocked=shiyi_policy_put.blocked
   where p.owner=caller and p.rev=expected returning rev into written;
 end if;
 if written is null then raise serialization_failure;end if;
 return jsonb_build_object('ok',true,'rev',written,'enabled',true);
end$$;

revoke all on function public.shiyi_read(bigint),public.shiyi_put(bigint,text),
 public.shiyi_read_capacity(bigint),public.shiyi_put_capacity(bigint,text),
 public.shiyi_retention_read(bigint),public.shiyi_retention_put(bigint,text),public.shiyi_retention_put_checked(bigint,text,bigint),
 public.shiyi_policy_read(bigint),public.shiyi_policy_put(bigint,text,bigint,bigint,bigint,text[]) from public,anon,authenticated;
-- No client may upload to an activated vault without pinning the policy revision.
grant execute on function public.shiyi_read(bigint),public.shiyi_put(bigint,text),
 public.shiyi_read_capacity(bigint),public.shiyi_put_capacity(bigint,text),
 public.shiyi_retention_read(bigint),public.shiyi_retention_put_checked(bigint,text,bigint),
 public.shiyi_policy_read(bigint),public.shiyi_policy_put(bigint,text,bigint,bigint,bigint,text[]) to authenticated;
commit;
