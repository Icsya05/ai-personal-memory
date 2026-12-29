"""Two independent Windows library instances must not both bind the same vault."""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase, skipUnless
from unittest.mock import patch

from personal_memory import backup
from personal_memory.store import Problem
from personal_memory.workspace import Library


@skipUnless(sys.platform == "win32", "Windows vault lock")
class AccountBoundary(TestCase):
    def test_first_binding_and_late_session_save(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.db"
            first, second = Library(path), Library(path)
            paused, release, started = Event(), Event(), Event()
            original = backup.write_file

            def delayed_write(target, data):
                if not paused.is_set():
                    paused.set()
                    self.assertTrue(release.wait(5))
                original(target, data)

            def bind_b():
                started.set()
                second.dispatch("POST", "/cloud/session", dict(binding="test/b", generation="b"))

            # Exercise real dispatch, file locking and replacement, without OS credentials.
            with patch.object(backup, "protect", lambda value, *args: value):
                with patch.object(backup, "write_file", delayed_write), ThreadPoolExecutor(2) as pool:
                    a = pool.submit(first.dispatch, "POST", "/cloud/session",
                                    dict(binding="test/a", generation="a", key="synthetic"))
                    try:
                        self.assertTrue(paused.wait(5))
                        b = pool.submit(bind_b)
                        self.assertTrue(started.wait(5))
                    finally:
                        release.set()
                    a.result()
                    with self.assertRaises(Problem):
                        b.result()
                signed_out = dict(binding="test/a", previous="a", generation="out")
                second.dispatch("POST", "/cloud/session", signed_out)
                with self.assertRaises(Problem):
                    first.dispatch("POST", "/cloud/session",
                                   dict(binding="test/a", previous="a", generation="late", key="synthetic"))
                self.assertEqual(first.dispatch("GET", "/cloud/session", {}), signed_out)
