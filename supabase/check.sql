-- Synthetic identities exist only within this transaction.
begin;
do $$
declare a uuid := gen_random_uuid(); b uuid := gen_random_uuid();
begin
  if has_function_privilege('anon','public.shiyi_read(bigint)','EXECUTE')
    or has_function_privilege('anon','public.shiyi_put(bigint,text)','EXECUTE')
    or has_table_privilege('authenticated','shiyi_private.vaults','SELECT')
    or not has_function_privilege('authenticated','public.shiyi_put(bigint,text)','EXECUTE')
  then raise exception 'unexpected grants'; end if;
  insert into auth.users(id) values(a),(b);
  execute 'set local role authenticated';
  perform set_config('request.jwt.claim.sub',a::text,true);
  if public.shiyi_put(0,repeat('X',60))->>'rev' is distinct from '1'
  then raise exception 'initial write failed'; end if;
  if public.shiyi_put(0,repeat('Y',60))->>'ok' is distinct from 'false'
  then raise exception 'stale write accepted'; end if;
  if public.shiyi_read(-1)->>'payload' is distinct from repeat('X',60)
    or public.shiyi_read(1)->>'payload' is not null
  then raise exception 'revision test failed'; end if;
  perform set_config('request.jwt.claim.sub',b::text,true);
  if public.shiyi_read(-1)->>'rev' is distinct from '0'
    or public.shiyi_put(1,repeat('Z',60))->>'ok' is distinct from 'false'
  then raise exception 'account isolation failed'; end if;
end $$;
rollback;
select 'shiyi-isolation-ok' as result;
