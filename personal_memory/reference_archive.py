"""Independent native reference archive and non-destructive legacy overlay."""
import json
import re
from datetime import date,datetime
from uuid import uuid4
from . import reference_catalog
from .store import Problem,KINDS,now

LIMITS={"subject":10,"topic":150,"kind":30,"text":8000,"body":1500000,
        "section":150,"occurred_on":10,"valid_until":10,"updated_at":64}
ID=re.compile(r"[0-9a-f]{32}")
HASH=re.compile(r"[0-9a-f]{64}")


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS reference_archive_rows(
        id TEXT PRIMARY KEY,record TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS reference_archive_state(
        id INTEGER PRIMARY KEY CHECK(id=1),rev INTEGER NOT NULL,base TEXT NOT NULL,
        serial INTEGER NOT NULL,legacy TEXT NOT NULL)""")
    db.execute("INSERT OR IGNORE INTO reference_archive_state VALUES (1,0,'null',0,'{}')")
    db.execute("""CREATE TABLE IF NOT EXISTS reference_archive_restored(
        id TEXT PRIMARY KEY,source_id TEXT NOT NULL)""")


def validate(row):
    if not isinstance(row,dict) or not isinstance(row.get("id"),str) or not ID.fullmatch(row["id"]):
        raise Problem(400,"Invalid reference ID")
    if row.get("deleted") is True:
        if set(row)!={"id","deleted"}:raise Problem(400,"Invalid reference tombstone")
        return {"id":row["id"],"deleted":True}
    if set(row)-({"id"}|LIMITS.keys()):raise Problem(400,"Unexpected reference fields")
    out={"id":row["id"]}
    for key,limit in LIMITS.items():
        value=row.get(key)
        if value is None:value=""
        if not isinstance(value,str) or len(value)>limit:raise Problem(400,"Invalid reference "+key)
        if value:out[key]=value
    if out.get("subject")!="reference" or out.get("kind") not in KINDS or any(not out.get(k,"").strip() for k in ("topic","text","body","occurred_on","updated_at")):
        raise Problem(400,"Incomplete reference document")
    try:
        for key in ("occurred_on","valid_until"):
            if key in out and date.fromisoformat(out[key]).isoformat()!=out[key]:raise ValueError()
        if datetime.fromisoformat(out["updated_at"].replace("Z","+00:00")).tzinfo is None:raise ValueError()
        json.dumps(out,ensure_ascii=False).encode("utf-8")
    except (ValueError,UnicodeError):
        raise Problem(400,"Invalid reference date or text") from None
    if reference_catalog.contains_credentials(out):raise Problem(400,"Credentials cannot enter shared references")
    return out


def dump(row):
    return json.dumps(row,ensure_ascii=False,separators=(",",":"),allow_nan=False)


def digest(row):
    # Field insertion order matches the shared JS referenceRow serializer.
    return reference_catalog.sha(dump(validate(row)))


def _state(db):
    rev,base,serial,legacy=db.execute("SELECT rev,base,serial,legacy FROM reference_archive_state WHERE id=1").fetchone()
    known=json.loads(legacy)
    rows={r["id"]:validate(json.loads(r["record"])) for r in db.execute("SELECT id,record FROM reference_archive_rows")}
    sources,blocked=reference_catalog.legacy_documents(db)
    for ident,source in sources.items():
        row=validate(source)
        fingerprint=reference_catalog.sha(dump({k:v for k,v in row.items() if k!="updated_at"}))
        # A remote edit remains canonical as long as the untouched legacy source
        # does not change. Local edits to the source are new, legitimate inputs.
        if known.get(ident)!=fingerprint:
            rows[ident]=row
        known[ident]=fingerprint
    for ident in blocked:
        if known.get(ident) not in (None,"excluded"):
            rows[ident]={"id":ident,"deleted":True}
            known[ident]="excluded"
    # Missing rows are NEVER deletion requests (old backup, old native device).
    # Only an actual local row explicitly removed/reclassified can tombstone.
    for r in db.execute("SELECT id,subject,deleted,superseded_by FROM memories WHERE user_id='local'"):
        ident=r["id"]
        if ident not in known or ident in sources or ident in blocked:continue
        if r["deleted"] or r["subject"]!="reference" or r["superseded_by"] is not None:
            if known[ident]!="removed":
                rows[ident]={"id":ident,"deleted":True}
                known[ident]="removed"
    n=db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0]
    restored=dict(db.execute("SELECT id,source_id FROM reference_archive_restored"))
    return dict(stamp=f"{n}:{serial}",rev=rev,base=json.loads(base),restored=restored,
                rows=[rows[k] for k in sorted(rows)],excluded_credentials=len(blocked)),known


def read(db):
    return _state(db)[0]


def _persist(db,state,known,rows,rev,base,*,restored=None):
    parsed=[validate(r) for r in rows]
    if len({r["id"] for r in parsed})!=len(parsed):raise Problem(400,"Duplicate reference ID")
    if len(dump(parsed).encode("utf-8"))>12*1024*1024:raise Problem(413,"Reference archive exceeds local capacity")
    before={r["id"]:r for r in state["rows"]}
    actual={r["id"]:r for r in parsed}
    db.execute("DELETE FROM reference_archive_rows")
    db.executemany("INSERT INTO reference_archive_rows VALUES (?,?)",[(r["id"],dump(r)) for r in parsed])
    if restored is not None:
        db.execute("DELETE FROM reference_archive_restored")
        db.executemany("INSERT INTO reference_archive_restored VALUES (?,?)",restored.items())
    db.execute("UPDATE reference_archive_state SET rev=?,base=?,serial=serial+1,legacy=? WHERE id=1",
               (rev,dump(base),dump(known)))
    if before!=actual:db.execute("UPDATE vault_revision SET n=n+1 WHERE id=1")
    return {"ok":True,"stamp":read(db)["stamp"]}


def commit(db,data):
    state,known=_state(db)
    if data.get("stamp")!=state["stamp"]:return {"ok":False}
    rev,base,rows=data.get("rev"),data.get("base"),data.get("rows")
    if type(rev) is not int or rev<state["rev"] or not isinstance(rows,list) or not isinstance(base,dict):
        raise Problem(409,"Reference version conflict")
    parsed=[validate(r) for r in rows]
    hashes={r["id"]:digest(r) for r in parsed}
    if len(hashes)!=len(parsed) or hashes!=base:
        raise Problem(400,"Reference snapshot receipt mismatch")
    for row in state["rows"]:
        ident=row["id"]
        if ident in hashes:
            continue
        source=state["restored"].get(ident)
        if source is None or (not row.get("deleted") and source not in hashes):
            raise Problem(400,"Reference snapshot receipt mismatch")
    return _persist(db,state,known,parsed,rev,base,restored={})


def _after_edit(restored,old,new):
    ident=new["id"]
    if ident in restored and not new.get("deleted") and old is not None:
        if {k:v for k,v in new.items() if k!="updated_at"}!={k:v for k,v in old.items() if k!="updated_at"}:
            return {k:v for k,v in restored.items() if k!=ident}
    return None


def save(db,data,remove=False):
    state,known=_state(db)
    if data.get("stamp")!=state["stamp"]:return {"ok":False}
    rows={r["id"]:r for r in state["rows"]}
    ident=data.get("id")
    old=rows.get(ident)
    if remove:
        if set(data)!={"stamp","id"} or ident not in rows or rows[ident].get("deleted"):
            raise Problem(404,"Reference unavailable")
        rows[ident]={"id":ident,"deleted":True}
    else:
        if set(data)-({"stamp","id"}|{k for k in LIMITS if k not in ("subject","updated_at")}):
            raise Problem(400,"Unexpected reference edit field")
        if ident is not None and (old is None or old.get("deleted")):raise Problem(404,"Reference unavailable")
        ident=ident or uuid4().hex
        row={**(old or {}),**{k:v for k,v in data.items() if k!="stamp"},
             "id":ident,"subject":"reference","updated_at":now()}
        rows[ident]=validate(row)
    restored=_after_edit(state["restored"],old,rows[ident])
    result=_persist(db,state,known,list(rows.values()),state["rev"],state["base"],restored=restored)
    result["id"]=ident
    return result


def _ai_access(db,client,write=False):
    row=db.execute("SELECT role,reference_access FROM workspace_grants WHERE id=? AND active=1",(client["app"],)).fetchone()
    if not row or not row["reference_access"] or (write and row["role"]!="writer"):
        raise Problem(403,"Reference access unavailable")

def _eligible(row):
    today=date.today().isoformat()
    return not row.get("deleted") and row["occurred_on"]<=today and row.get("valid_until","9999-12-31")>=today

def _metadata(row):
    return dict(document_id=row["id"],subject="reference",topic=row["topic"],kind=row["kind"],section=row.get("section",""),
                occurred_on=row["occurred_on"],updated_at=row["updated_at"],version=digest(row))

def ai_search(lib,client,query="",offset=0,limit=6):
    if not isinstance(query,str) or len(query)>200 or type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=6:
        raise Problem(400,"Invalid reference query")
    q=query.strip().casefold()
    with lib.connection() as db:
        db.execute("BEGIN");_ai_access(db,client);state=read(db)
        found=[]
        for row in state["rows"]:
            if not _eligible(row):continue
            topic,text,body,section=(row.get(k,"").casefold() for k in ("topic","text","body","section"))
            if q and not any(q in x for x in (topic,text,body,section)):continue
            pos=max(0,body.find(q)-150) if q else 0
            rank=0 if not q or q in topic else 1 if q in text else 2
            found.append((rank,row,pos))
        found.sort(key=lambda x:(x[0],x[1]["topic"],x[1]["id"]))
        return dict(results=[{**_metadata(r),"excerpt":r["body"][pos:pos+1200]} for _,r,pos in found[offset:offset+limit]],
                    next_offset=offset+limit if offset+limit<len(found) else None,stamp=state["stamp"])

def ai_read(lib,client,document_id,offset=0,limit=3000,expected_version=None):
    if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=3000 or (offset>0 and not expected_version):
        raise Problem(400,"Invalid reference page")
    with lib.connection() as db:
        db.execute("BEGIN");_ai_access(db,client);state=read(db)
        row=next((r for r in state["rows"] if r["id"]==document_id and _eligible(r)),None)
        if not row:raise Problem(404,"Reference unavailable")
        version=digest(row)
        if expected_version is not None and expected_version!=version:raise Problem(409,"Reference changed; restart reading")
        if offset>len(row["body"]):raise Problem(400,"Invalid reference offset")
        return dict(**_metadata(row),text=row["body"][offset:offset+limit],next_offset=offset+limit if offset+limit<len(row["body"]) else None)

def ai_create(lib,client,request_id,fields):
    if not isinstance(request_id,str) or not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",request_id):
        raise Problem(400,"Invalid reference request ID")
    ident=request_id.replace("-","")
    desired=validate(dict(fields,id=ident,subject="reference",updated_at=now()))
    if not _eligible(desired):raise Problem(400,"Reference dates are unavailable")
    with lib.connection(write=True) as db:
        _ai_access(db,client,True)
        state,known=_state(db);rows={r["id"]:r for r in state["rows"]};old=rows.get(ident)
        if old is not None:
            if old.get("deleted") or {k:v for k,v in old.items() if k!="updated_at"}!={k:v for k,v in desired.items() if k!="updated_at"}:
                raise Problem(409,"Reference request conflicts")
            return dict(document_id=ident,created=False,status="saved",scope="local",version=digest(old))
        rows[ident]=desired
        _persist(db,state,known,list(rows.values()),state["rev"],state["base"])
        return dict(document_id=ident,created=True,status="saved",scope="local",version=digest(desired))

def ai_modify(lib,client,document_id,expected_version,fields,remove=False):
    with lib.connection(write=True) as db:
        _ai_access(db,client,True)
        state,known=_state(db);rows={r["id"]:r for r in state["rows"]};old=rows.get(document_id)
        if old is None or not _eligible(old):raise Problem(404,"Reference unavailable")
        if not isinstance(expected_version,str) or digest(old)!=expected_version:raise Problem(409,"Reference changed")
        if remove:desired={"id":document_id,"deleted":True}
        else:
            if not fields:raise Problem(400,"No reference changes")
            desired=validate({**old,**fields,"updated_at":now()})
            if not _eligible(desired):raise Problem(400,"Reference dates are unavailable")
        rows[document_id]=desired
        restored=_after_edit(state["restored"],old,desired)
        _persist(db,state,known,list(rows.values()),state["rev"],state["base"],restored=restored)
        return dict(document_id=document_id,status="saved",scope="local",version=digest(desired),deleted=remove)
