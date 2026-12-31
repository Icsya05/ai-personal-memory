import base64,json,tempfile,unittest
from pathlib import Path
from personal_memory.workspace import Library
from personal_memory import backup,reference_archive

P="synthetic archival password"
def add(lib,title,body):
    state=lib.dispatch("GET","/references/archive",{})
    return lib.dispatch("POST","/references/save",dict(stamp=state["stamp"],topic=title,text=title,body=body,kind="knowledge",occurred_on="2025-01-01"))["id"]
def rows(lib):return {r["id"]:r for r in lib.dispatch("GET","/references/archive",{})["rows"]}
def transfer(src,dst):
    req=dict(src.dispatch("POST","/backup/export",dict(password=P)),password=P)
    preview=dst.dispatch("POST","/backup/preview",req)
    dst.dispatch("POST","/backup/restore",dict(req,confirm=preview["confirm"]))
    return req

class ReferenceBackup(unittest.TestCase):
    def test_canonical_notes_survive_encrypted_backup_and_old_restore(self):
        with tempfile.TemporaryDirectory() as d:
            src=Library(Path(d)/"source.db")
            dst=Library(Path(d)/"dest.db")
            old=Library(Path(d)/"legacy.db")
            ident=add(src,"Study","Long source text")
            local=add(dst,"Existing","Keep current note")
            req=transfer(src,dst)
            data=json.loads(backup.unlock(base64.b64decode(req["file"]),P))
            self.assertEqual(data["format"],6)
            self.assertEqual({ident,local},set(rows(dst)))
            self.assertEqual(rows(dst)[ident]["body"],"Long source text")
            transfer(old,dst)
            self.assertEqual({ident,local},set(rows(dst)))
            dst.dispatch("POST","/references/remove",dict(stamp=dst.dispatch("GET","/references/archive",{})["stamp"],id=ident))
            transfer(src,dst)
            self.assertEqual(rows(dst)[ident],dict(id=ident,deleted=True))
    def test_legacy_overlay_does_not_replace_canonical_remote_edit(self):
        with tempfile.TemporaryDirectory() as d:
            src=Library(Path(d)/"source.db")
            dst=Library(Path(d)/"dest.db")
            ident=src.dispatch("POST","/memories",dict(topic="Legacy",text="Summary",subject="reference",kind="knowledge",occurred_on="2025-01-01"))["id"]
            with src.connection(write=True) as db:db.execute("INSERT INTO notion_documents VALUES(?,?,?,?)",(ident,"notes","{}","Original"))
            transfer(src,dst)
            state=dst.dispatch("GET","/references/archive",{})
            dst.dispatch("POST","/references/save",dict(stamp=state["stamp"],id=ident,body="Edited locally"))
            transfer(src,dst)
            self.assertEqual(rows(dst)[ident]["body"],"Edited locally")
            self.assertNotIn(ident,dst.dispatch("GET","/references/archive",{})["restored"])
            self.assertTrue(any(x.get("body")=="Original" for x in rows(dst).values()))

    def test_restore_provenance_survives_restart_and_reexport_until_sync(self):
        with tempfile.TemporaryDirectory() as d:
            src=Library(Path(d)/"source.db")
            dst=Library(Path(d)/"destination.db")
            ident=add(src,"Shared reference","Historical body")
            removed=add(src,"Removed in old backup","Historical deletion")
            src.dispatch("POST","/references/remove",dict(
                stamp=src.dispatch("GET","/references/archive",{})["stamp"],id=removed))
            transfer(src,dst)
            state=dst.dispatch("GET","/references/archive",{})
            self.assertEqual(state["restored"],{ident:ident,removed:removed})
            initial=rows(dst)
            latest=dict(initial[ident],id=removed,topic="Current reference",body="Current cloud body")
            independent=add(dst,"Independent","Independent local record")
            reconciled=[dict(id=ident,deleted=True),latest,rows(dst)[independent]]
            with dst.connection(write=True) as db:
                self.assertTrue(reference_archive.commit(db,dict(
                    stamp=reference_archive.read(db)["stamp"],rev=1,rows=reconciled,
                    base={r["id"]:reference_archive.digest(r) for r in reconciled}))["ok"])
            transfer(src,dst)
            reopened=Library(dst.path)
            self.assertEqual(rows(reopened),{r["id"]:r for r in reconciled})
            self.assertEqual(reopened.dispatch("GET","/references/archive",{})["restored"],{})
            self.assertEqual(reopened.dispatch("GET","/references/archive",{})["rev"],1)

            active=Library(Path(d)/"active.db")
            transfer(src,active)
            state=active.dispatch("GET","/references/archive",{})
            current=dict(rows(active)[ident],body="Changed authoritative body")
            received=[current,initial[removed]]
            with active.connection(write=True) as db:
                self.assertTrue(reference_archive.commit(db,dict(
                    stamp=state["stamp"],rev=2,rows=received,
                    base={r["id"]:reference_archive.digest(r) for r in received}))["ok"])
            transfer(src,active)
            state=active.dispatch("GET","/references/archive",{})
            copy=next(r for r in state["rows"] if r.get("body")=="Historical body")
            self.assertNotEqual(copy["id"],ident)
            self.assertEqual(state["restored"],{copy["id"]:ident})
            reexported=Library(Path(d)/"reexported.db")
            transfer(active,reexported)
            self.assertEqual(reexported.dispatch("GET","/references/archive",{})["restored"][copy["id"]],ident)
            with active.connection(write=True) as db:
                self.assertTrue(reference_archive.commit(db,dict(
                    stamp=state["stamp"],rev=2,rows=received,base=state["base"]))["ok"])
            self.assertEqual(rows(active),{r["id"]:r for r in received})
