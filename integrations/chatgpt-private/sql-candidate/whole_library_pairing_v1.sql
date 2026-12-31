-- Candidate: this native-only RPC adds selected scopes to the precise new
-- unclaimed V2 grant. A replaced, expired, or consumed pairing code cannot
-- authorize a different grant sharing the same instance identifier.
begin;
create function shiyi_remote_private.v2_authorize_domains(instance_id text,pair_code text,include_tasks boolean,include_references boolean) returns jsonb
language plpgsql security definer set search_path='' as $$
declare caller uuid:=shiyi_remote_private.native_owner();g shiyi_remote_private.v2_links%rowtype;
begin
 if instance_id is null or instance_id !~ '^[a-f0-9]{32}$' or pair_code is null or pair_code !~ '^[a-f0-9]{64}$'
   or include_tasks is null or include_references is null or not(include_tasks or include_references) then raise invalid_parameter_value;end if;
 perform 1 from auth.users where id=caller for update;
 select * into g from shiyi_remote_private.v2_links
 where owner=caller and instance=instance_id and code_hash=shiyi_remote_private.secret_digest(pair_code) and code_expires>clock_timestamp() for update;
 if not found then raise insufficient_privilege;end if;
 if include_tasks then perform shiyi_remote_private.task_v1_authorize(instance_id,g.grant_id,g.permission);end if;
 if include_references then perform shiyi_remote_private.reference_v1_authorize(instance_id,g.grant_id,g.permission);end if;
 return jsonb_build_object('ok',true,'grant_id',g.grant_id);
end$$;
create function public.shiyi_site_v2_authorize_domains(instance_id text,pair_code text,include_tasks boolean,include_references boolean) returns jsonb
language sql security invoker set search_path='' as $$select shiyi_remote_private.v2_authorize_domains(instance_id,pair_code,include_tasks,include_references)$$;
revoke execute on function shiyi_remote_private.v2_authorize_domains(text,text,boolean,boolean),public.shiyi_site_v2_authorize_domains(text,text,boolean,boolean) from public,anon,authenticated;
grant execute on function shiyi_remote_private.v2_authorize_domains(text,text,boolean,boolean),public.shiyi_site_v2_authorize_domains(text,text,boolean,boolean) to authenticated;
commit;
