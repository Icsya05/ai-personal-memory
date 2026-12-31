-- Offline candidate only. Requires task_v1, ordinary V2 and shared budget V2.
-- Additive: no backfill, replacement of existing RPCs or reinitialization of the ledger.
begin;
set local lock_timeout='5s';
do $$begin
 if not exists(select 1 from shiyi_quota_private.budget where singleton) then raise insufficient_privilege;end if;
end$$;
create schema shiyi_associations;
revoke all on schema shiyi_associations from public,anon,authenticated;
create table shiyi_associations.snapshots(
 owner uuid primary key references auth.users(id) on delete cascade,
 rev bigint not null check(rev>0),
 ciphertext text not null check(octet_length(ciphertext) between 40 and 2097152)
);
alter table shiyi_associations.snapshots enable row level security;
revoke all on shiyi_associations.snapshots from public,anon,authenticated;
-- No direct table grants. The only writer must pass the native-owner and revision checks.
create table shiyi_remote_private.association_v1(
 grant_id uuid primary key references shiyi_remote_private.task_v1_grants(grant_id) on delete cascade,
 upload_id uuid not null references shiyi_remote_private.v2_uploads(upload_id) on delete cascade,
 owner uuid not null references shiyi_associations.snapshots(owner) on delete cascade,
 task_rev bigint not null, association_rev bigint not null,
 task_digest text not null check(task_digest ~ '^[a-f0-9]{64}$'),
 sealed bytea not null check(octet_length(sealed) between 40 and 2097152)
);
alter table shiyi_remote_private.association_v1 enable row level security;
revoke all on shiyi_remote_private.association_v1 from public,anon,authenticated;

-- Dedicated trigger leaves the v2 allowlist and every existing counter untouched.
create function shiyi_quota_private.track_associations() returns trigger
language plpgsql security definer set search_path='' as $$
declare delta bigint:=0;
begin
 if tg_relid='shiyi_associations.snapshots'::regclass then
   if tg_op<>'INSERT' then delta:=-octet_length(old.ciphertext);end if;
   if tg_op<>'DELETE' then delta:=delta+octet_length(new.ciphertext);end if;
 elsif tg_relid='shiyi_remote_private.association_v1'::regclass then
   if tg_op<>'INSERT' then delta:=-octet_length(old.sealed);end if;
   if tg_op<>'DELETE' then delta:=delta+octet_length(new.sealed);end if;
 else raise insufficient_privilege;end if;
 update shiyi_quota_private.budget set used_bytes=used_bytes+delta
 where singleton and used_bytes+delta>=0 and (delta<=0 or used_bytes+delta<=limit_bytes);
 if not found then raise exception 'shiyi_shared_storage_budget';end if;
 return null;
end$$;
revoke all on function shiyi_quota_private.track_associations() from public,anon,authenticated;
create trigger association_budget after insert or update or delete on shiyi_associations.snapshots
 for each row execute function shiyi_quota_private.track_associations();
create trigger association_projection_budget after insert or update or delete on shiyi_remote_private.association_v1
 for each row execute function shiyi_quota_private.track_associations();

create function shiyi_remote_private.association_read(known bigint) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();
begin
 return coalesce((select jsonb_build_object('rev',s.rev,'payload',case when s.rev is distinct from known then s.ciphertext end,
   'projection_pending',exists(
     select from shiyi_remote_private.task_v1_grants t join shiyi_remote_private.v2_links g
       on g.grant_id=t.grant_id and g.owner=t.owner and g.instance=t.instance
     where t.owner=caller and t.revision is not null and not exists(
       select from shiyi_remote_private.association_v1 a where a.grant_id=t.grant_id and a.owner=caller
         and a.upload_id=g.upload_id and a.task_rev=t.revision and a.association_rev=s.rev
         and a.task_digest=encode(extensions.digest(t.sealed,'sha256'),'hex'))))
   from shiyi_associations.snapshots s where s.owner=caller),'{"rev":0}'::jsonb);
end$$;
create function shiyi_remote_private.association_put(expected bigint,payload text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); written bigint;
begin
 if expected=0 then
   insert into shiyi_associations.snapshots values(caller,1,payload)
   on conflict(owner) do nothing returning rev into written;
 else
   update shiyi_associations.snapshots set rev=rev+1,ciphertext=payload
   where owner=caller and rev=expected returning rev into written;
 end if;
 return jsonb_build_object('ok',written is not null,'rev',written);
end$$;

create function shiyi_remote_private.association_v1_publish(instance_id text,expected uuid,
 vault_rev bigint,task_revision bigint,link_rev bigint,pairs jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner(); g shiyi_remote_private.v2_links%rowtype;
 t shiyi_remote_private.task_v1_grants%rowtype; filtered jsonb; envelope jsonb;
begin
 if jsonb_typeof(pairs) is distinct from 'array' or octet_length(pairs::text)>4194304 or
    vault_rev is null or task_revision is null or link_rev is null then raise invalid_parameter_value;end if;
 perform 1 from auth.users where id=caller for update;
 perform shiyi_remote_private.require_vault_rev(caller,vault_rev);
 select * into g from shiyi_remote_private.v2_links where owner=caller and instance=instance_id and grant_id=expected for share;
 if not found or not exists(select from shiyi_remote_private.v2_uploads where upload_id=g.upload_id and owner=caller
    and instance=g.instance and published and vault_revision=vault_rev) then raise insufficient_privilege;end if;
 select * into t from shiyi_remote_private.task_v1_grants where grant_id=g.grant_id and owner=caller and instance=g.instance for share;
 if not found or t.revision is distinct from task_revision then raise insufficient_privilege;end if;
 perform shiyi_remote_private.task_v1_revision(caller,task_revision);
 perform 1 from shiyi_associations.snapshots where owner=caller and rev=link_rev for share;
 if not found then raise serialization_failure;end if;
 if exists(select from jsonb_array_elements(pairs) p where jsonb_typeof(p)<>'object'
    or not(p ?& array['task_id','ref_id']) or p-array['task_id','ref_id']<>'{}'
    or jsonb_typeof(p->'task_id')<>'string' or p->>'task_id' !~ '^T[A-F0-9]{12}$'
    or jsonb_typeof(p->'ref_id')<>'string' or p->>'ref_id' !~ '^[a-f0-9]{32}$') then raise invalid_parameter_value;end if;
 -- Bind to the exact published ordinary upload, not just its vault revision.
 -- Old Native clients can replace an upload at the same revision.
 select coalesce(jsonb_agg(distinct p),'[]') into filtered from jsonb_array_elements(pairs) p
 where (g.scope='all_self' or p->>'ref_id'=any(g.allowed_ids))
 and p->>'ref_id' in (select unnest(ids) from shiyi_remote_private.v2_chunks where upload_id=g.upload_id)
 and p->>'task_id' in (select r->>'id' from jsonb_array_elements(
     extensions.pgp_sym_decrypt(t.sealed,shiyi_remote_private.projection_key())::jsonb->'rows') r where not r?'task_id');
 envelope:=jsonb_build_object('owner',caller,'instance',instance_id,'grant',expected,'upload',g.upload_id,
    'vault',vault_rev,'tasks',task_revision,'links',link_rev,'pairs',filtered);
 insert into shiyi_remote_private.association_v1 values(expected,g.upload_id,caller,task_revision,link_rev,
   encode(extensions.digest(t.sealed,'sha256'),'hex'),
   extensions.pgp_sym_encrypt(envelope::text,shiyi_remote_private.projection_key(),'cipher-algo=aes256,compress-algo=1,disable-mdc=0'))
 on conflict(grant_id) do update set upload_id=excluded.upload_id,task_rev=excluded.task_rev,
   association_rev=excluded.association_rev,task_digest=excluded.task_digest,sealed=excluded.sealed;
 return jsonb_build_object('ok',true,'revision',link_rev);
end$$;

create function shiyi_remote_private.association_v1_read(capability text,instance_id text,target text,
 query text,start_at integer,page_size integer) returns jsonb
language plpgsql security definer set search_path='' as $$
declare g shiyi_remote_private.v2_links%rowtype; t shiyi_remote_private.task_v1_grants%rowtype;
 a shiyi_remote_private.association_v1%rowtype; c shiyi_remote_private.v2_chunks%rowtype;
 actual bigint; decoded jsonb; pairs jsonb; headers jsonb; wanted text[]; result jsonb:='[]'; total integer:=0;
 forward boolean:=target~'^T[A-F0-9]{12}$'; q text:=lower(btrim(query)); owner_id uuid;
 today date:=(clock_timestamp() at time zone 'UTC')::date; minute_window timestamptz;
begin
 if target is null or (not forward and target!~'^[a-f0-9]{32}$') or q is null or char_length(q)>200
    or start_at is null or start_at<0 or page_size is null or page_size not between 1 and 6 then raise invalid_parameter_value;end if;
 select owner into owner_id from shiyi_remote_private.v2_links where instance=instance_id
   and cap_hash=shiyi_remote_private.secret_digest(capability) and cap_expires>clock_timestamp();
 if not found then raise insufficient_privilege;end if;
 actual:=shiyi_remote_private.require_vault_rev(owner_id,null);
 select * into g from shiyi_remote_private.v2_links where owner=owner_id and instance=instance_id
   and cap_hash=shiyi_remote_private.secret_digest(capability) and cap_expires>clock_timestamp() for update;
 if not found then raise insufficient_privilege;end if;
 if not exists(select from shiyi_remote_private.v2_uploads where upload_id=g.upload_id and owner=g.owner
    and instance=g.instance and published and vault_revision=actual and scope=g.scope and permission=g.permission)
    then raise serialization_failure;end if;
 select * into t from shiyi_remote_private.task_v1_grants where grant_id=g.grant_id and owner=g.owner and instance=g.instance for share;
 if not found or t.revision is null then raise insufficient_privilege;end if;
 perform shiyi_remote_private.task_v1_revision(g.owner,t.revision);
 select p.* into a from shiyi_remote_private.association_v1 p join shiyi_associations.snapshots s on s.owner=p.owner and s.rev=p.association_rev
    where p.grant_id=g.grant_id and p.owner=g.owner and p.upload_id=g.upload_id and p.task_rev=t.revision
      and p.task_digest=encode(extensions.digest(t.sealed,'sha256'),'hex') for share;
 if not found then raise serialization_failure;end if;
 minute_window:=date_trunc('minute',clock_timestamp());
 if g.recall_window=minute_window and g.recall_hits>=60 then raise sqlstate 'PT429';end if;
 update shiyi_remote_private.v2_links set recall_window=minute_window,recall_hits=case when g.recall_window=minute_window then g.recall_hits+1 else 1 end
 where grant_id=g.grant_id;
 decoded:=extensions.pgp_sym_decrypt(a.sealed,shiyi_remote_private.projection_key())::jsonb;
 if decoded-'pairs' is distinct from jsonb_build_object('owner',g.owner,'instance',g.instance,'grant',g.grant_id,
    'upload',g.upload_id,'vault',actual,'tasks',t.revision,'links',a.association_rev) then raise insufficient_privilege;end if;
 pairs:=decoded->'pairs';
 decoded:=extensions.pgp_sym_decrypt(t.sealed,shiyi_remote_private.projection_key())::jsonb;
 if decoded-'rows' is distinct from jsonb_build_object('owner',g.owner,'grant',g.grant_id,'instance',g.instance,'revision',t.revision)
    then raise insufficient_privilege;end if;
 select coalesce(jsonb_agg(r order by r->>'id'),'[]') into headers from jsonb_array_elements(decoded->'rows') r
 where not r?'task_id' and (forward and r->>'id'=target or not forward and
   r->>'id' in (select p->>'task_id' from jsonb_array_elements(pairs) p where p->>'ref_id'=target)
   and (strpos(lower(r->>'title'),q)>0 or strpos(lower(r->>'goal'),q)>0));
 select array_agg(distinct p->>'ref_id') into wanted from jsonb_array_elements(pairs) p
 where (case when forward then p->>'task_id'=target else p->>'ref_id'=target end)
   and (g.scope='all_self' or p->>'ref_id'=any(g.allowed_ids)) and jsonb_array_length(headers)>0;
 -- Only decrypt matching chunks. Paginate the filtered, still-readable rows.
 for c in select * from shiyi_remote_private.v2_chunks ch where upload_id=g.upload_id and ch.ids && wanted order by ordinal loop
   decoded:=extensions.pgp_sym_decrypt(c.sealed,shiyi_remote_private.projection_key())::jsonb;
   if decoded->>'owner' is distinct from g.owner::text or decoded->>'instance' is distinct from g.instance
      or decoded->>'upload' is distinct from g.upload_id::text or decoded->>'ordinal' is distinct from c.ordinal::text
      or decoded->>'vault_revision' is distinct from actual::text then raise insufficient_privilege;end if;
   for decoded in select r from jsonb_array_elements(decoded->'records') r where r->>'id'=any(wanted)
     and (r->>'occurred_on')::date<=today and (r->>'valid_until' is null or (r->>'valid_until')::date>=today)
     and (not forward or strpos(lower(r->>'topic'),q)>0 or strpos(lower(r->>'text'),q)>0 or strpos(lower(coalesce(r->>'method','')),q)>0)
     order by r->>'id' loop
     if not forward then
       total:=jsonb_array_length(headers);
       select coalesce(jsonb_agg(r order by r->>'id'),'[]') into result from
        (select r from jsonb_array_elements(headers) r order by r->>'id' offset start_at limit page_size) page;
     else
       if total>=start_at and jsonb_array_length(result)<page_size then result:=result||jsonb_build_array(decoded);end if;
       total:=total+1;
     end if;
   end loop;
 end loop;
 if g.cap_expires<=clock_timestamp() or (clock_timestamp() at time zone 'UTC')::date<>today then raise insufficient_privilege;end if;
 return jsonb_build_object('vault_revision',actual,'revision',t.revision,'association_revision',a.association_rev,
    'permission',t.permission,'rows',result,'next',case when start_at::bigint+page_size<total then start_at+page_size end);
end$$;

create function public.shiyi_association_read(known bigint) returns jsonb
language sql security invoker set search_path='' as $$select shiyi_remote_private.association_read(known)$$;
revoke all on function shiyi_remote_private.association_read(bigint),public.shiyi_association_read(bigint) from public,anon,authenticated;
grant execute on function shiyi_remote_private.association_read(bigint),public.shiyi_association_read(bigint) to authenticated;

create function public.shiyi_association_put(expected bigint,payload text) returns jsonb
language sql security invoker set search_path='' as $$select shiyi_remote_private.association_put(expected,payload)$$;
revoke all on function shiyi_remote_private.association_put(bigint,text),public.shiyi_association_put(bigint,text) from public,anon,authenticated;
grant execute on function shiyi_remote_private.association_put(bigint,text),public.shiyi_association_put(bigint,text) to authenticated;

create function public.shiyi_site_association_v1_publish(instance_id text,expected uuid,vault_rev bigint,task_revision bigint,link_rev bigint,pairs jsonb) returns jsonb
language sql security invoker set search_path='' as $$select shiyi_remote_private.association_v1_publish(instance_id,expected,vault_rev,task_revision,link_rev,pairs)$$;
revoke all on function shiyi_remote_private.association_v1_publish(text,uuid,bigint,bigint,bigint,jsonb),public.shiyi_site_association_v1_publish(text,uuid,bigint,bigint,bigint,jsonb) from public,anon,authenticated;
grant execute on function shiyi_remote_private.association_v1_publish(text,uuid,bigint,bigint,bigint,jsonb),public.shiyi_site_association_v1_publish(text,uuid,bigint,bigint,bigint,jsonb) to authenticated;

create function public.shiyi_site_association_v1_read(capability text,instance_id text,target text,query text,start_at integer,page_size integer) returns jsonb
language sql security invoker set search_path='' as $$select shiyi_remote_private.association_v1_read(capability,instance_id,target,query,start_at,page_size)$$;
revoke all on function shiyi_remote_private.association_v1_read(text,text,text,text,integer,integer),public.shiyi_site_association_v1_read(text,text,text,text,integer,integer) from public,anon,authenticated;
grant execute on function shiyi_remote_private.association_v1_read(text,text,text,text,integer,integer),public.shiyi_site_association_v1_read(text,text,text,text,integer,integer) to anon,authenticated;
commit;
