-- Candidate only. Requires structured_task_v1, associations-v1 and shared budget v2.
-- An explicit link request never carries memory text or a device encryption key.
begin;
set local lock_timeout='5s';
create table shiyi_remote_private.task_link_inbox(
 owner uuid not null references auth.users(id) on delete cascade,
 grant_id uuid not null references shiyi_remote_private.task_v1_grants(grant_id) on delete cascade,
 request_id uuid not null, task_id text not null check(task_id ~ '^T[A-F0-9]{12}$'),
 ref_id text not null check(ref_id ~ '^[a-f0-9]{32}$'), upload_id uuid not null,
 task_rev bigint not null, queued_at timestamptz not null default clock_timestamp(),
 state text not null default 'queued' check(state in ('queued','applied','conflict')),
 primary key(owner,request_id)
);
alter table shiyi_remote_private.task_link_inbox enable row level security;
revoke all on shiyi_remote_private.task_link_inbox from public,anon,authenticated;
-- Account for bounded metadata as well as encrypted payloads in the shared ledger.
create function shiyi_quota_private.track_task_link_inbox() returns trigger
language plpgsql security definer set search_path='' as $$
declare delta bigint:=0;
begin
 if tg_op<>'INSERT' then delta:=delta-octet_length(old.task_id||old.ref_id||old.state)-96;end if;
 if tg_op<>'DELETE' then delta:=delta+octet_length(new.task_id||new.ref_id||new.state)+96;end if;
 update shiyi_quota_private.budget set used_bytes=used_bytes+delta
 where singleton and used_bytes+delta>=0 and (delta<=0 or used_bytes+delta<=limit_bytes);
 if not found then raise exception 'shiyi_shared_storage_budget';end if;
 return null;
end$$;
revoke all on function shiyi_quota_private.track_task_link_inbox() from public,anon,authenticated;
create trigger task_link_inbox_budget after insert or update or delete on shiyi_remote_private.task_link_inbox
 for each row execute function shiyi_quota_private.track_task_link_inbox();

create function shiyi_remote_private.task_link_enqueue(capability text,instance_id text,
 request_id uuid,task_id text,ref_id text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare g shiyi_remote_private.v2_links%rowtype; t shiyi_remote_private.task_v1_grants%rowtype;
 oldq shiyi_remote_private.task_link_inbox%rowtype; decoded jsonb; actual bigint;
begin
 if request_id is null or task_id is null or task_id !~ '^T[A-F0-9]{12}$'
    or ref_id is null or ref_id !~ '^[a-f0-9]{32}$' then raise invalid_parameter_value;end if;
 select * into g from shiyi_remote_private.v2_links where instance=instance_id
    and cap_hash=shiyi_remote_private.secret_digest(capability) and cap_expires>clock_timestamp() for update;
 if not found or g.permission<>'writer' then raise insufficient_privilege;end if;
 actual:=shiyi_remote_private.require_vault_rev(g.owner,null);
 if not exists(select from shiyi_remote_private.v2_uploads u where u.upload_id=g.upload_id
   and u.owner=g.owner and u.instance=g.instance and u.published and u.vault_revision=actual
   and u.scope=g.scope and u.permission=g.permission) then raise serialization_failure;end if;
 if not (g.scope='all_self' or ref_id=any(g.allowed_ids)) or not exists(
    select from shiyi_remote_private.v2_chunks c where c.upload_id=g.upload_id and ref_id=any(c.ids)) then
    raise insufficient_privilege;end if;
 select * into t from shiyi_remote_private.task_v1_grants where grant_id=g.grant_id
   and owner=g.owner and instance=g.instance for share;
 if not found or t.permission<>'writer' or t.revision is null then raise insufficient_privilege;end if;
 perform shiyi_remote_private.task_v1_revision(g.owner,t.revision);
 decoded:=extensions.pgp_sym_decrypt(t.sealed,shiyi_remote_private.projection_key())::jsonb;
 if decoded-'rows' is distinct from jsonb_build_object('owner',g.owner,'grant',g.grant_id,
   'instance',g.instance,'revision',t.revision) or not exists(
     select from jsonb_array_elements(decoded->'rows') r where r->>'id'=task_id and not r?'task_id'
       and r->>'status'='active') then raise insufficient_privilege;end if;
 -- Require a current association projection, even if it contains no pairs.
 if not exists(select from shiyi_remote_private.association_v1 a join shiyi_associations.snapshots s
    on s.owner=a.owner and s.rev=a.association_rev where a.grant_id=g.grant_id and a.owner=g.owner
    and a.upload_id=g.upload_id and a.task_rev=t.revision
    and a.task_digest=encode(extensions.digest(t.sealed,'sha256'),'hex')) then raise serialization_failure;end if;
 select * into oldq from shiyi_remote_private.task_link_inbox q where q.owner=g.owner
    and q.request_id=task_link_enqueue.request_id for update;
 if found then
   if oldq.grant_id<>g.grant_id or oldq.task_id<>task_id or oldq.ref_id<>ref_id then raise invalid_parameter_value;end if;
   return jsonb_build_object('status',oldq.state,'request_id',request_id);
 end if;
 if (select count(*) from shiyi_remote_private.task_link_inbox q where q.owner=g.owner and q.state='queued')>=256 then
   raise sqlstate 'PT429';end if;
 insert into shiyi_remote_private.task_link_inbox(owner,grant_id,request_id,task_id,ref_id,upload_id,task_rev)
 values(g.owner,g.grant_id,request_id,task_id,ref_id,g.upload_id,t.revision);
 return jsonb_build_object('status','queued','request_id',request_id);
end$$;

create function shiyi_remote_private.task_link_pending() returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); q shiyi_remote_private.task_link_inbox%rowtype;
 result jsonb:='[]';
begin
 perform 1 from auth.users where id=caller for update;
 for q in select * from shiyi_remote_private.task_link_inbox x where x.owner=caller and x.state='queued'
    order by x.queued_at,x.request_id limit 25 for update loop
   if not exists(select from shiyi_remote_private.v2_links g join shiyi_remote_private.task_v1_grants t
       on t.grant_id=g.grant_id and t.owner=g.owner and t.instance=g.instance
       join shiyi_remote_private.v2_uploads u on u.upload_id=g.upload_id
       where g.owner=caller and g.grant_id=q.grant_id and g.permission='writer' and t.permission='writer'
       and g.upload_id=q.upload_id and t.revision=q.task_rev and u.published
       and u.vault_revision=shiyi_remote_private.require_vault_rev(caller,null)) then
     update shiyi_remote_private.task_link_inbox set state='conflict' where owner=caller and request_id=q.request_id;
   else
     result:=result||jsonb_build_array(jsonb_build_object('request_id',q.request_id,'task_id',q.task_id,
        'ref_id',q.ref_id,'queued_at',q.queued_at));
   end if;
 end loop;
 return jsonb_build_object('operations',result);
end$$;

create function shiyi_remote_private.task_link_ack(request_id uuid,outcome text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); q shiyi_remote_private.task_link_inbox%rowtype;
 a shiyi_remote_private.association_v1%rowtype; decoded jsonb;
begin
 if outcome is null or outcome not in ('applied','conflict') then raise invalid_parameter_value;end if;
 perform 1 from auth.users where id=caller for update;
 select * into q from shiyi_remote_private.task_link_inbox x where x.owner=caller
   and x.request_id=task_link_ack.request_id for update;
 if not found then raise insufficient_privilege;end if;
 if q.state<>'queued' then
   if q.state<>outcome then raise serialization_failure;end if;
   return jsonb_build_object('status',q.state);
 end if;
 if outcome='applied' then
   select p.* into a from shiyi_remote_private.association_v1 p
     join shiyi_associations.snapshots s on s.owner=p.owner and s.rev=p.association_rev
     join shiyi_remote_private.task_v1_grants t on t.grant_id=p.grant_id and t.owner=p.owner
     join shiyi_remote_private.v2_links g on g.grant_id=p.grant_id and g.owner=p.owner
     where p.owner=caller and p.grant_id=q.grant_id and p.upload_id=q.upload_id
       and p.task_rev=q.task_rev and t.revision=p.task_rev and t.permission='writer'
       and g.permission='writer' and g.upload_id=p.upload_id
       and p.task_digest=encode(extensions.digest(t.sealed,'sha256'),'hex') for share of p;
   if not found then raise serialization_failure;end if;
   decoded:=extensions.pgp_sym_decrypt(a.sealed,shiyi_remote_private.projection_key())::jsonb;
   if not exists(select from jsonb_array_elements(decoded->'pairs') p
      where p->>'task_id'=q.task_id and p->>'ref_id'=q.ref_id) then raise serialization_failure;end if;
 end if;
 update shiyi_remote_private.task_link_inbox x set state=outcome where x.owner=caller and x.request_id=q.request_id;
 return jsonb_build_object('status',outcome);
end$$;

create function shiyi_remote_private.task_link_status(capability text,instance_id text,request_id uuid) returns jsonb
language plpgsql security definer set search_path='' as $$
declare g shiyi_remote_private.v2_links%rowtype; st text;
begin
 select * into g from shiyi_remote_private.v2_links where instance=instance_id
   and cap_hash=shiyi_remote_private.secret_digest(capability) and cap_expires>clock_timestamp();
 if not found then raise insufficient_privilege;end if;
 select q.state into st from shiyi_remote_private.task_link_inbox q where q.owner=g.owner
   and q.grant_id=g.grant_id and q.request_id=task_link_status.request_id;
 if not found then raise insufficient_privilege;end if;
 return jsonb_build_object('status',st,'request_id',request_id);
end$$;

create function public.shiyi_site_task_link_enqueue(capability text,instance_id text,request_id uuid,task_id text,ref_id text)
 returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_link_enqueue(capability,instance_id,request_id,task_id,ref_id)$$;
create function public.shiyi_site_task_link_status(capability text,instance_id text,request_id uuid)
 returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_link_status(capability,instance_id,request_id)$$;
create function public.shiyi_task_link_pending() returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_link_pending()$$;
create function public.shiyi_task_link_ack(request_id uuid,outcome text) returns jsonb language sql security invoker set search_path='' as $$select shiyi_remote_private.task_link_ack(request_id,outcome)$$;
revoke all on function shiyi_remote_private.task_link_enqueue(text,text,uuid,text,text),shiyi_remote_private.task_link_status(text,text,uuid),
 shiyi_remote_private.task_link_pending(),shiyi_remote_private.task_link_ack(uuid,text),
 public.shiyi_site_task_link_enqueue(text,text,uuid,text,text),public.shiyi_site_task_link_status(text,text,uuid),
 public.shiyi_task_link_pending(),public.shiyi_task_link_ack(uuid,text) from public,anon,authenticated;
grant execute on function shiyi_remote_private.task_link_enqueue(text,text,uuid,text,text),shiyi_remote_private.task_link_status(text,text,uuid),
 public.shiyi_site_task_link_enqueue(text,text,uuid,text,text),public.shiyi_site_task_link_status(text,text,uuid) to anon,authenticated;
grant execute on function shiyi_remote_private.task_link_pending(),shiyi_remote_private.task_link_ack(uuid,text),
 public.shiyi_task_link_pending(),public.shiyi_task_link_ack(uuid,text) to authenticated;
commit;
