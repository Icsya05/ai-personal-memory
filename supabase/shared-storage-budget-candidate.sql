-- Optional production gate for an intentionally shared free project.
-- Apply only AFTER reviewed ordinary, task, and private Site schema migrations.
-- Logical encrypted payload accounting, not a measurement of physical database disk.
-- The proposed 300 MiB global budget reserves headroom within the free database allowance.
begin;
lock table shiyi_private.vaults, shiyi_tasks.snapshots, shiyi_remote_private.grants
  in share row exclusive mode;
create schema shiyi_quota_private;
revoke all on schema shiyi_quota_private from public,anon,authenticated;
create table shiyi_quota_private.budget (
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
 +coalesce((select sum(octet_length(projection)) from shiyi_remote_private.grants),0),
 314572800;

create function shiyi_quota_private.track_payload() returns trigger
language plpgsql security definer set search_path='' as $$
declare before_bytes bigint:=0; after_bytes bigint:=0; delta bigint;
begin
 if (tg_table_schema,tg_table_name) in (('shiyi_private','vaults'),('shiyi_tasks','snapshots')) then
   if tg_op<>'INSERT' then before_bytes:=octet_length(old.ciphertext);end if;
   if tg_op<>'DELETE' then after_bytes:=octet_length(new.ciphertext);end if;
 elsif (tg_table_schema,tg_table_name)=('shiyi_remote_private','grants') then
   if tg_op<>'INSERT' then before_bytes:=octet_length(old.projection);end if;
   if tg_op<>'DELETE' then after_bytes:=octet_length(new.projection);end if;
 else
   raise insufficient_privilege;
 end if;
 delta:=after_bytes-before_bytes;
 if delta=0 then return null;end if;
 -- AFTER triggers account for only actual writes (not failed ON CONFLICT inserts).
 -- Atomic predicate on a single row serializes competing increases across all owners.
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
create trigger shiyi_vault_budget after insert or update or delete on shiyi_private.vaults
  for each row execute function shiyi_quota_private.track_payload();
create trigger shiyi_task_budget after insert or update or delete on shiyi_tasks.snapshots
  for each row execute function shiyi_quota_private.track_payload();
create trigger shiyi_projection_budget after insert or update or delete on shiyi_remote_private.grants
  for each row execute function shiyi_quota_private.track_payload();
commit;
