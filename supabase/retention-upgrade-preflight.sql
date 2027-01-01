-- Read-only metadata check. This does not apply migrations or read user data.
-- A passing result is not approval to deploy; inspect the actual migration
-- history, function definitions, ownership and ACLs before any upgrade.
with required(name, kind, present) as (
 values
 ('ordinary vault', 'table', to_regclass('shiyi_private.vaults') is not null),
 ('task snapshots', 'table', to_regclass('shiyi_tasks.snapshots') is not null),
 ('association snapshots', 'table', to_regclass('shiyi_associations.snapshots') is not null),
 ('shared budget', 'table', to_regclass('shiyi_quota_private.budget') is not null),
 ('private Site grants', 'table', to_regclass('shiyi_remote_private.v2_links') is not null),
 ('Site task grants', 'table', to_regclass('shiyi_remote_private.task_v1_grants') is not null),
 ('Site reference grants', 'table', to_regclass('shiyi_remote_private.reference_v1_grants') is not null),
 ('native owner guard', 'function', to_regprocedure('shiyi_remote_private.native_owner()') is not null),
 ('capacity reader', 'function', to_regprocedure('public.shiyi_read_capacity(bigint)') is not null),
 ('capacity writer', 'function', to_regprocedure('public.shiyi_put_capacity(bigint,text)') is not null),
 ('association reader', 'function', to_regprocedure('public.shiyi_association_read(bigint)') is not null),
 ('task reader', 'function', to_regprocedure('public.shiyi_task_read(bigint)') is not null),
 ('Site preference reader', 'function', to_regprocedure('public.shiyi_site_v3_recall(text,text,text)') is not null)
), gate as (
 select to_regclass('shiyi_private.retention_client_gate') is not null as has_table,
        to_regprocedure('public.shiyi_policy_read(bigint)') is not null as has_reader,
        to_regprocedure('public.shiyi_retention_put_checked(bigint,text,bigint)') is not null as has_writer
)
select name as check_name, case when present then 'present' else 'missing' end as result
from required
union all
select 'retention gate state',
 case when has_table and has_reader and has_writer then 'installed: review definitions and ACLs'
      when not has_table and not has_reader and not has_writer then 'not installed: review prerequisites'
      else 'partial or unexpected: stop and inspect' end
from gate
order by check_name;
