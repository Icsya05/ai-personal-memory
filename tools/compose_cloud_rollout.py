"""Compose exactly reviewed cloud migrations into one atomic rollout, without secret material."""
from pathlib import Path
import re
ROOT=Path(__file__).resolve().parents[1]
FILES=("supabase/task-native-auth-candidate.sql",
       "integrations/chatgpt-private/sql-candidate/private_pairing_hardened_candidate.sql",
       "supabase/capacity16-candidate.sql",
       "supabase/shared-storage-budget-candidate.sql")

def body(file):
    text=(ROOT/file).read_text(encoding="utf-8")
    text,n=re.subn(r"(?mi)^begin;\s*$","",text,count=1)
    text,m=re.subn(r"(?mi)^commit;\s*$","",text,count=1)
    if n!=1 or m!=1:raise ValueError("Expected one transaction wrapper: "+file)
    return text.strip()

# This measures only counts/size and hashes of encrypted snapshots, never decrypting or returning records.
def snapshot():
    return """select 'ordinary' as channel,count(*) as n,coalesce(sum(octet_length(ciphertext)),0) as bytes,
 encode(sha256(convert_to(coalesce(string_agg(owner::text||':'||rev::text||':'||encode(sha256(convert_to(ciphertext,'UTF8')),'hex'),'|' order by owner),''),'UTF8')),'hex') as fingerprint
 from shiyi_private.vaults
 union all
 select 'task',count(*),coalesce(sum(octet_length(ciphertext)),0),
 encode(sha256(convert_to(coalesce(string_agg(owner::text||':'||rev::text||':'||encode(sha256(convert_to(ciphertext,'UTF8')),'hex'),'|' order by owner),''),'UTF8')),'hex')
 from shiyi_tasks.snapshots"""

def compose():
    start="""-- Atomic reviewed native-auth, private Site, capacity and quota rollout.
-- No secret is included in the file; PostgreSQL creates it directly in Vault.
begin;
set local lock_timeout='10s';
set local statement_timeout='120s';
lock table shiyi_private.vaults, shiyi_tasks.snapshots in share row exclusive mode;
create temporary table shiyi_rollout_before on commit drop as
"""+snapshot()+";"
    vault="""-- Fail if a previous deployment already created the key/schema.
do $$ begin
  if to_regnamespace('shiyi_remote_private') is not null or
     exists(select 1 from vault.secrets where name='shiyi_remote_projection_v1') then
    raise exception 'Existing private Site schema/key; inspect before deploying';
  end if;
  perform vault.create_secret(encode(extensions.gen_random_bytes(32),'hex'),
    'shiyi_remote_projection_v1','Shiyi explicitly selected private Site projection encryption',null);
end $$;"""
    finish="""create temporary table shiyi_rollout_after on commit drop as
"""+snapshot()+""";
do $$ begin
  if exists((select * from pg_temp.shiyi_rollout_before except select * from pg_temp.shiyi_rollout_after)
      union all (select * from pg_temp.shiyi_rollout_after except select * from pg_temp.shiyi_rollout_before)) then
    raise exception 'Existing ciphertext changed during rollout; rollback';
  end if;
end $$;
commit;"""
    return "\n\n".join((start,body(FILES[0]),vault,*[body(p) for p in FILES[1:]],finish))+"\n"

if __name__=="__main__":print(compose(),end="")
