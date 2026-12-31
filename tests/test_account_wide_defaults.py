from html.parser import HTMLParser
from pathlib import Path
import unittest

class Selects(HTMLParser):
    def __init__(self):
        super().__init__(); self.current=None; self.options={}
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag=="select": self.current=a.get("name")
        elif tag=="option" and self.current:
            self.options.setdefault(self.current,[]).append((a.get("value"),"selected" in a))
    def handle_endtag(self,tag):
        if tag=="select": self.current=None
    def default(self,name):
        o=self.options[name]; return next((v for v,s in o if s),o[0][0])

class AccountWideDefaults(unittest.TestCase):
    def test_new_connections_default_read_write_and_all_self(self):
        p=Selects(); p.feed((Path(__file__).resolve().parents[1]/"personal_memory/web/index.html").read_text(encoding="utf8"))
        for role,scope in [("role","scope"),("mobileRole","mobileScope")]:
            self.assertEqual(p.default(role),"writer")
            self.assertEqual(p.default(scope),"all_self")
            self.assertIn("reader",[v for v,s in p.options[role]])
            self.assertIn("selected",[v for v,s in p.options[scope]])

if __name__=="__main__": unittest.main()
