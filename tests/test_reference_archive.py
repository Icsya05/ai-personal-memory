import tempfile
import unittest
from pathlib import Path
from personal_memory.workspace import Library
from personal_memory import reference_archive
from personal_memory.store import Problem

class ReferenceArchive(unittest.TestCase):
    def test_legacy_overlay_and_remote_edit_do_not_rewrite_original(self):
        with tempfile.TemporaryDirectory() as folder:
            lib=Library(Path(folder)/"synthetic.db")
            ident=lib.dispatch("POST","/memories",dict(topic="Source",text="Summary",subject="reference",kind="knowledge",occurred_on="2025-01-01"))["id"]
            with lib.connection(write=True) as db:db.execute("INSERT INTO notion_documents VALUES(?,?,?,?)",(ident,"notes","{}", "Original text"))
            local=lib.dispatch("GET","/references/archive",{})
            self.assertEqual(local["rows"][0]["body"],"Original text")
            self.assertIsNone(local["base"])
            remote=dict(local["rows"][0],body="Remote corrected text")
            with lib.connection(write=True) as db:
                ack=reference_archive.commit(db,dict(stamp=local["stamp"],rev=1,rows=[remote],base={ident:reference_archive.digest(remote)}))
            self.assertTrue(ack["ok"])
            self.assertEqual(lib.dispatch("GET","/references/archive",{})["rows"],[remote])
            self.assertEqual(lib.dispatch("GET","/references/catalog",{})["chunks"][0]["text"],"Remote corrected text")
            with lib.connection() as db:self.assertEqual(db.execute("SELECT body FROM notion_documents WHERE memory_id=?",(ident,)).fetchone()[0],"Original text")
            # A legacy source edit is a genuine new local input, but raw properties survive.
            with lib.connection(write=True) as db:db.execute("UPDATE notion_documents SET body=? WHERE memory_id=?",("Legacy local correction",ident))
            current=lib.dispatch("GET","/references/archive",{})
            self.assertNotEqual(current["stamp"],local["stamp"])
            self.assertEqual(current["rows"][0]["body"],"Legacy local correction")
            with lib.connection(write=True) as db:
                self.assertEqual(reference_archive.commit(db,dict(stamp=local["stamp"],rev=2,rows=[remote],base={ident:reference_archive.digest(remote)})),{"ok":False})
            # New canonical notes are separate, and explicit tombstones prevent resurrection.
            added=lib.dispatch("POST","/references/save",dict(stamp=current["stamp"],topic="Standalone",kind="knowledge",text="Summary",body="New long note",occurred_on="2025-01-01"))
            after=lib.dispatch("GET","/references/archive",{})
            self.assertEqual(len(after["rows"]),2)
            result=lib.dispatch("POST","/references/remove",dict(stamp=after["stamp"],id=ident))
            self.assertTrue(result["ok"])
            self.assertTrue(next(x for x in lib.dispatch("GET","/references/archive",{})["rows"] if x["id"]==ident)["deleted"])
            self.assertEqual({r["document_id"] for r in lib.dispatch("GET","/references/catalog",{})["documents"]},{added["id"]})
            self.assertEqual(len(lib.dispatch("GET","/cloud/read",{})["records"]),1)
            with self.assertRaises(Problem):lib.dispatch("POST","/references/save",dict(stamp=lib.dispatch("GET","/references/archive",{})["stamp"],topic="Credential",kind="knowledge",text="Summary",body="password: synthetic-secret",occurred_on="2025-01-01"))
