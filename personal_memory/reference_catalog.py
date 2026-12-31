"""Owner-only reference catalog, independent of personal memory sync.

Imported document bodies stay intact in their original archive. This is a
lossless, scoped read projection, not a native sync or a public AI grant.
"""
from datetime import date
import hashlib
import json
import re

MAX_CHARS = 7500
MAX_BYTES = 24000
PRIVATE_TITLE = re.compile(r"登录密码|同步口令|恢复码|私钥|API.?密钥|身份证号?|银行卡|银行账号|验证码|account.?password|private.?key|access.?token", re.I)
CREDENTIAL = re.compile(r"(?:密码|口令|密钥|token|password|secret)\s*[:=：]\s*\S{4,}|\bsk-[A-Za-z0-9_-]{16,}|\bBearer\s+[A-Za-z0-9._~-]{20,}",re.I)
HEADING = re.compile(r"^#{1,6}\s+([^\n]+)$",re.M)


def sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def chunks(text, document_id):
    """Split at paragraph boundaries where possible; every byte is retained."""
    cursor=0
    headings=list(HEADING.finditer(text))
    heading_index=0
    heading=""
    rows=[]
    while cursor<len(text):
        limit=min(len(text),cursor+MAX_CHARS)
        if len(text[cursor:limit].encode("utf-8"))>MAX_BYTES:
            low,high=cursor+1,limit
            while low<high:
                middle=(low+high+1)//2
                if len(text[cursor:middle].encode("utf-8"))<=MAX_BYTES:low=middle
                else:high=middle-1
            limit=low
        if limit<len(text):
            boundary=text.rfind("\n\n",cursor+(limit-cursor)//2,limit)
            if boundary>=cursor:limit=boundary+2
        while heading_index<len(headings) and headings[heading_index].start()<=cursor:
            heading=headings[heading_index].group(1).strip()[:180]
            heading_index+=1
        n=len(rows)+1
        rows.append(dict(id=sha("shiyi-reference-v1/"+document_id+"/"+str(n))[:32],
                         document_id=document_id,part=n,heading=heading,text=text[cursor:limit]))
        cursor=limit
    for row in rows:row["total_parts"]=len(rows)
    return rows


def contains_credentials(row):
    return bool(PRIVATE_TITLE.search(row.get("topic") or "") or PRIVATE_TITLE.search(row.get("section") or "") or
        any(CREDENTIAL.search(row.get(k) or "") for k in ("text","body","section")))


def legacy_documents(db):
    """Read the original source archive without rewriting or exporting properties."""
    rows={};blocked=set()
    for r in db.execute("""SELECT m.id,m.topic,m.text,m.kind,m.occurred_on,m.valid_until,m.updated_at,
               d.section AS section,d.body AS document
        FROM memories m LEFT JOIN notion_documents d ON d.memory_id=m.id
        WHERE m.user_id='local' AND m.subject='reference' AND m.deleted=0
        AND m.superseded_by IS NULL ORDER BY m.id"""):
        body=r["document"] if r["document"] is not None and r["document"].strip() else r["text"]
        if not body or not body.strip():continue
        row=dict(id=r["id"],subject="reference",topic=r["topic"],kind=r["kind"],text=r["text"],body=body,
                 section=(r["section"] or "Reference")[:150],occurred_on=r["occurred_on"],updated_at=r["updated_at"])
        if r["valid_until"]:row["valid_until"]=r["valid_until"]
        if contains_credentials(row):blocked.add(row["id"])
        else:rows[row["id"]]=row
    return rows,blocked


def catalog(db,today=None):
    from . import reference_archive
    day=(today or date.today()).isoformat()
    state=reference_archive.read(db)
    records=[];pieces=[]
    for r in state["rows"]:
        if r.get("deleted") or r["occurred_on"]>day or r.get("valid_until","9999-12-31")<day:continue
        body=r["body"]
        record=dict(document_id=r["id"],subject="reference",topic=r["topic"],kind=r["kind"],section=r.get("section","Reference"),
                    summary=r["text"],occurred_on=r["occurred_on"],valid_until=r.get("valid_until"),
                    version=reference_archive.digest(r),updated_at=r["updated_at"],body_sha256=sha(body),characters=len(body))
        document_chunks=chunks(body,r["id"])
        record["parts"]=len(document_chunks)
        records.append(record);pieces.extend(document_chunks)
    content=dict(documents=records,chunks=pieces)
    return dict(stamp=state["stamp"],catalog_sha256=sha(json.dumps(content,sort_keys=True,ensure_ascii=False,separators=(",",":"))),
                excluded_credentials=state["excluded_credentials"],**content)
