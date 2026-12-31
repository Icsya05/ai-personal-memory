-- Candidate only: shared free-project logical encrypted-payload accounting.
-- Install after every listed domain migration. This is not physical disk size.
-- Retain any configured limit; do not purge or truncate existing customer data.
begin;
set local lock_timeout='5s';
lock table shiyi_private.vaults,
  shiyi_tasks.snapshots,
  shiyi_references.snapshots,
  shiyi_remote_private.grants,
  shiyi_remote_private.v2_chunks,
  shiyi_remote_private.v2_links,
  shiyi_remote_private.v2_inbox,
  shiyi_remote_private.task_v1_grants,
  shiyi_remote_private.task_v1_inbox,
  shiyi_remote_private.reference_v1_grants,
  shiyi_remote_private.reference_v1_inbox in share row exclusive mode;
create schema if not exists shiyi_quota_private;
revoke all on schema shiyi_quota_private from public,anon,authenticated;
create table if not exists shiyi_quota_private.budget (
 singleton boolean primary key default true check(singleton),
 used_bytes bigint not null check(used_bytes>=0),
 limit_bytes bigint not null check(limit_bytes>0)
);
alter table shiyi_quota_private.budget enable row level security;
revoke all on shiyi_quota_private.budget from public,anon,authenticated;
insert into shiyi_quota_private.budget(singleton,used_bytes,limit_bytes)
select true,
 coalesce((select sum(octet_length(ciphertext)) from shiyi_private.vaults),0)
 +coalesce((select sum(octet_length(ciphertext)) from shiyi_tasks.snapshots),0)
 +coalesce((select sum(octet_length(ciphertext)) from shiyi_references.snapshots),0)
 +coalesce((select sum(octet_length(projection)) from shiyi_remote_private.grants),0)
 +coalesce((select sum(octet_length(sealed)) from shiyi_remote_private.v2_chunks),0)
 +coalesce((select sum(octet_length(refresh_retry_sealed)) from shiyi_remote_private.v2_links),0)
 +coalesce((select sum(octet_length(sealed)) from shiyi_remote_private.v2_inbox),0)
 +coalesce((select sum(octet_length(sealed)) from shiyi_remote_private.task_v1_grants),0)
 +coalesce((select sum(octet_length(sealed)) from shiyi_remote_private.task_v1_inbox),0)
 +coalesce((select sum(octet_length(sealed)) from shiyi_remote_private.reference_v1_grants),0)
 +coalesce((select sum(octet_length(sealed)) from shiyi_remote_private.reference_v1_inbox),0),314572800
on conflict(singleton) do update set used_bytes=excluded.used_bytes;
create or replace function shiyi_quota_private.track_payload() returns trigger
language plpgsql security definer set search_path='' as $$
declare before_bytes bigint:=0; after_bytes bigint:=0; delta bigint;
begin
 if (tg_table_schema,tg_table_name) in (('shiyi_private','vaults'),('shiyi_tasks','snapshots'),('shiyi_references','snapshots')) then
   if tg_op<>'INSERT' then before_bytes:=coalesce(octet_length(old.ciphertext),0);end if;
   if tg_op<>'DELETE' then after_bytes:=coalesce(octet_length(new.ciphertext),0);end if;
 elsif (tg_table_schema,tg_table_name) in (('shiyi_remote_private','grants')) then
   if tg_op<>'INSERT' then before_bytes:=coalesce(octet_length(old.projection),0);end if;
   if tg_op<>'DELETE' then after_bytes:=coalesce(octet_length(new.projection),0);end if;
 elsif (tg_table_schema,tg_table_name) in (('shiyi_remote_private','v2_chunks'),('shiyi_remote_private','v2_inbox'),('shiyi_remote_private','task_v1_grants'),('shiyi_remote_private','task_v1_inbox'),('shiyi_remote_private','reference_v1_grants'),('shiyi_remote_private','reference_v1_inbox')) then
   if tg_op<>'INSERT' then before_bytes:=coalesce(octet_length(old.sealed),0);end if;
   if tg_op<>'DELETE' then after_bytes:=coalesce(octet_length(new.sealed),0);end if;
 elsif (tg_table_schema,tg_table_name) in (('shiyi_remote_private','v2_links')) then
   if tg_op<>'INSERT' then before_bytes:=coalesce(octet_length(old.refresh_retry_sealed),0);end if;
   if tg_op<>'DELETE' then after_bytes:=coalesce(octet_length(new.refresh_retry_sealed),0);end if;
 else raise insufficient_privilege;
 end if;
 delta:=after_bytes-before_bytes;
 if delta=0 then return null;end if;
 -- Count real row writes only. A failed positive delta rolls back its write;
 -- decreases remain available even when existing storage exceeds the limit.
 update shiyi_quota_private.budget
 set used_bytes=used_bytes+delta
 where singleton and used_bytes+delta>=0
 and (delta<0 or used_bytes+delta<=limit_bytes);
 if not found then
   raise exception using errcode='P0001',message='shiyi_shared_storage_budget';
 end if;
 return null;
end$$;
revoke all on function shiyi_quota_private.track_payload() from public,anon,authenticated;
drop trigger if exists shiyi_vault_budget on shiyi_private.vaults;
create trigger shiyi_vault_budget after insert or update or delete on shiyi_private.vaults
 for each row execute function shiyi_quota_private.track_payload();
drop trigger if exists shiyi_task_budget on shiyi_tasks.snapshots;
create trigger shiyi_task_budget after insert or update or delete on shiyi_tasks.snapshots
 for each row execute function shiyi_quota_private.track_payload();
drop trigger if exists shiyi_reference_budget on shiyi_references.snapshots;
create trigger shiyi_reference_budget after insert or update or delete on shiyi_references.snapshots
 for each row execute function shiyi_quota_private.track_payload();
drop trigger if exists shiyi_projection_budget on shiyi_remote_private.grants;
create trigger shiyi_projection_budget after insert or update or delete on shiyi_remote_private.grants
 for each row execute function shiyi_quota_private.track_payload();
drop trigger if exists shiyi_v2_chunk_budget on shiyi_remote_private.v2_chunks;
create trigger shiyi_v2_chunk_budget after insert or update or delete on shiyi_remote_private.v2_chunks
 for each row execute function shiyi_quota_private.track_payload();
drop trigger if exists shiyi_v2_refresh_budget on shiyi_remote_private.v2_links;
create trigger shiyi_v2_refresh_budget after insert or update or delete on shiyi_remote_private.v2_links
 for each row execute function shiyi_quota_private.track_payload();
drop trigger if exists shiyi_v2_inbox_budget on shiyi_remote_private.v2_inbox;
create trigger shiyi_v2_inbox_budget after insert or update or delete on shiyi_remote_private.v2_inbox
 for each row execute function shiyi_quota_private.track_payload();
drop trigger if exists shiyi_task_projection_budget on shiyi_remote_private.task_v1_grants;
create trigger shiyi_task_projection_budget after insert or update or delete on shiyi_remote_private.task_v1_grants
 for each row execute function shiyi_quota_private.track_payload();
drop trigger if exists shiyi_task_inbox_budget on shiyi_remote_private.task_v1_inbox;
create trigger shiyi_task_inbox_budget after insert or update or delete on shiyi_remote_private.task_v1_inbox
 for each row execute function shiyi_quota_private.track_payload();
drop trigger if exists shiyi_reference_projection_budget on shiyi_remote_private.reference_v1_grants;
create trigger shiyi_reference_projection_budget after insert or update or delete on shiyi_remote_private.reference_v1_grants
 for each row execute function shiyi_quota_private.track_payload();
drop trigger if exists shiyi_reference_inbox_budget on shiyi_remote_private.reference_v1_inbox;
create trigger shiyi_reference_inbox_budget after insert or update or delete on shiyi_remote_private.reference_v1_inbox
 for each row execute function shiyi_quota_private.track_payload();
commit;
