-- Read-only catalog audit for the pre-retention candidate baseline.
-- No user rows are read. "ok" is NOT approval to migrate: definitions, owners,
-- migration history and real client compatibility still require review.
with roles as (
 select (select oid from pg_roles where rolname='anon') as anon,
        (select oid from pg_roles where rolname='authenticated') as auth
), expected_tables(name) as (
 values ('shiyi_private.vaults'),('shiyi_associations.snapshots'),
 ('shiyi_quota_private.budget'),('shiyi_remote_private.v2_uploads'),
 ('shiyi_remote_private.v2_chunks'),('shiyi_remote_private.v2_links')
), tables as (
 select name,to_regclass(name) as oid from expected_tables
), expected_functions(signature,definer,anon_allowed) as (
 values ('public.shiyi_read(bigint)',true,false),
 ('public.shiyi_put(bigint,text)',true,false),
 ('public.shiyi_read_capacity(bigint)',true,false),
 ('public.shiyi_put_capacity(bigint,text)',true,false),
 ('public.shiyi_site_v3_recall(text,text,text)',false,true)
), funcs as (
 select signature,definer,anon_allowed,to_regprocedure(signature) as oid from expected_functions
), triggers(name,table_name) as (
 values ('shiyi_v2_chunk_budget','shiyi_remote_private.v2_chunks'),
        ('association_budget','shiyi_associations.snapshots')
)
select 'table:'||t.name as check_name,
 case when t.oid is null then 'missing'
      when r.anon is null or r.auth is null then 'unsafe'
      when not c.relrowsecurity or
        has_table_privilege(r.anon,t.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') or
        has_table_privilege(r.auth,t.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') or
        has_any_column_privilege(r.anon,t.oid,'SELECT,INSERT,UPDATE,REFERENCES') or
        has_any_column_privilege(r.auth,t.oid,'SELECT,INSERT,UPDATE,REFERENCES')
      then 'unsafe' else 'ok' end as result
from tables t cross join roles r left join pg_class c on c.oid=t.oid
union all
select 'function:'||f.signature,
 case when f.oid is null then 'missing'
      when r.anon is null or r.auth is null then 'unsafe'
      when p.prosecdef is distinct from f.definer
        or has_function_privilege(r.anon,f.oid,'EXECUTE') is distinct from f.anon_allowed
        or not has_function_privilege(r.auth,f.oid,'EXECUTE')
      then 'unsafe' else 'ok' end
from funcs f cross join roles r left join pg_proc p on p.oid=f.oid
union all
select 'trigger:'||t.table_name||'.'||t.name,
 case when to_regclass(t.table_name) is null then 'missing'
      when exists(select from pg_trigger g where g.tgrelid=to_regclass(t.table_name)
        and g.tgname=t.name and not g.tgisinternal and g.tgenabled in ('O','A'))
      then 'ok' else 'unsafe' end
from triggers t
order by check_name;
