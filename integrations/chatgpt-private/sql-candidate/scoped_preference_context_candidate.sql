-- Candidate only. Apply after account_wide_projection_v2.sql in an isolated DB.
-- Keep the v2 endpoint unchanged for older Sites and write revision checks.
create function shiyi_remote_private.v3_recall(capability text,instance_id text,query text)
returns jsonb language plpgsql security definer set search_path='' as $$
declare
  result jsonb; g shiyi_remote_private.v2_links%rowtype;
  c shiyi_remote_private.v2_chunks%rowtype; decoded jsonb;
  topic_name text; topic_count integer; extras jsonb:='[]'; evidence jsonb;
begin
  -- This authenticates the capability, verifies the live vault revision, checks
  -- expiry and locks the grant. Never read outside that validated projection.
  result:=shiyi_remote_private.v2_recall(capability,instance_id,query);
  evidence:=result->'evidence';
  select count(distinct lower(item->>'topic')),min(lower(item->>'topic'))
    into topic_count,topic_name from jsonb_array_elements(evidence) item;
  -- Ambiguous or empty matches cannot establish a topic.
  if topic_count<>1 then return result;end if;
  select * into g from shiyi_remote_private.v2_links l
    where l.cap_hash=shiyi_remote_private.secret_digest(capability)
      and l.instance=instance_id and l.cap_expires>clock_timestamp();
  if not found then raise insufficient_privilege;end if;
  for c in select * from shiyi_remote_private.v2_chunks ch
      where ch.upload_id=g.upload_id order by ch.ordinal loop
    decoded:=extensions.pgp_sym_decrypt(c.sealed,shiyi_remote_private.projection_key())::jsonb;
    if decoded->>'owner' is distinct from g.owner::text or
       decoded->>'instance' is distinct from g.instance or
       decoded->>'upload' is distinct from g.upload_id::text or
       decoded->>'ordinal' is distinct from c.ordinal::text or
       decoded->>'vault_revision' is distinct from result->>'vault_revision' then
      raise insufficient_privilege;
    end if;
    select coalesce(jsonb_agg(item),'[]'::jsonb) into extras from (
      select item from jsonb_array_elements(extras||(decoded->'records')) item
      where item->>'kind'='preference' and (lower(item->>'topic')=topic_name
        or coalesce(item->>'fact_key','') like 'preference.global.%')
        and (item->>'occurred_on')::date<=(clock_timestamp() at time zone 'UTC')::date
        and (item->>'valid_until' is null or
             (item->>'valid_until')::date>=(clock_timestamp() at time zone 'UTC')::date)
        and not exists(select 1 from jsonb_array_elements(evidence) e where e->>'id'=item->>'id')
      order by (lower(item->>'topic')=topic_name) desc,item->>'occurred_on' desc,item->>'id' desc limit 2
    ) ranked;
  end loop;
  if g.cap_expires<=clock_timestamp() then raise insufficient_privilege;end if;
  if jsonb_array_length(extras)=0 then return result;end if;
  -- Preserve the direct match, then bounded contextual preferences.
  select jsonb_agg(item order by ord) into evidence from (
    select item,ord from jsonb_array_elements(
      jsonb_build_array(evidence->0)||extras||
      (select coalesce(jsonb_agg(x),'[]') from jsonb_array_elements(evidence) with ordinality t(x,n) where n>1)
    ) with ordinality t(item,ord) where ord<=6
  ) ranked;
  return jsonb_set(result,'{evidence}',evidence);
end$$;
revoke all on function shiyi_remote_private.v3_recall(text,text,text) from public,anon,authenticated;
grant execute on function shiyi_remote_private.v3_recall(text,text,text) to anon,authenticated;
create function public.shiyi_site_v3_recall(capability text,instance_id text,query text)
returns jsonb language sql security invoker set search_path='' as
$$select shiyi_remote_private.v3_recall(capability,instance_id,query)$$;
revoke all on function public.shiyi_site_v3_recall(text,text,text) from public,anon,authenticated;
grant execute on function public.shiyi_site_v3_recall(text,text,text) to anon,authenticated;
