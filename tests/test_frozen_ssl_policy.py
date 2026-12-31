import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from tools.frozen_ssl_policy import ssl_policy_data

class CustomContext:
    def __new__(cls):
        return "codex-rejected-cas.pem"

class StockContext:
    def __new__(cls):
        return object.__new__(cls)

class FrozenSslPolicy(unittest.TestCase):
    def test_stock_runtime_needs_no_extra_file(self):
        with tempfile.TemporaryDirectory() as d:
            mod=SimpleNamespace(__file__=str(Path(d)/"ssl.py"),SSLContext=StockContext)
            self.assertEqual(ssl_policy_data(mod),[])
    def test_custom_runtime_packages_exact_policy(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"codex-rejected-cas.pem"
            mod=SimpleNamespace(__file__=str(Path(d)/"ssl.py"),SSLContext=CustomContext)
            with self.assertRaises(FileNotFoundError): ssl_policy_data(mod)
            path.write_bytes(b"test policy")
            self.assertEqual(ssl_policy_data(mod),[(str(path.resolve()),".")])

if __name__=="__main__":unittest.main()

