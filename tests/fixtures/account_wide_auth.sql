-- Separate SQL candidate test: revision/identity/staleness behavior.

create role anon nologin;
create role authenticated nologin;
create schema auth;
create table auth.users(id uuid primary key);
insert into auth.users values('10000000-0000-4000-8000-000000000001'),('20000000-0000-4000-8000-000000000002');
create function auth.uid() returns uuid language sql stable as $$select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid$$;
create function auth.jwt() returns jsonb language sql stable as $$select coalesce(nullif(current_setting('request.jwt.claims',true),'')::jsonb,'{}'::jsonb)$$;
grant usage on schema auth to anon,authenticated;
grant execute on function auth.uid(),auth.jwt() to anon,authenticated;
create schema shiyi_private;
create table shiyi_private.vaults(owner uuid primary key,rev bigint not null);
insert into shiyi_private.vaults values('10000000-0000-4000-8000-000000000001',1),('20000000-0000-4000-8000-000000000002',1);
revoke all on schema shiyi_private from public,anon,authenticated;
create schema extensions;
create extension pgcrypto with schema extensions;
create schema vault;
create table vault.decrypted_secrets(name text primary key,decrypted_secret text not null);
insert into vault.decrypted_secrets values('shiyi_remote_projection_v1',repeat('9',64));
revoke all on schema vault from public,anon,authenticated;
revoke all on vault.decrypted_secrets from public,anon,authenticated;
