from html.parser import HTMLParser
from pathlib import Path
import re
import unittest
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
FORBIDDEN_TAGS = {"script", "form", "input", "textarea", "iframe", "object", "embed", "video", "audio", "img", "source"}
FORBIDDEN_HREF = re.compile(r"(?:^|/)(?:admin|api|auth|contact|store|donate|checkout|login)(?:/|$)", re.I)

class Page(HTMLParser):
    def __init__(self, raw):
        super().__init__()
        self.tags, self.anchors, self.hrefs, self.ids = set(), [], [], []
        self.feed(raw)

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        fields = dict(attrs)
        assert not any(key.startswith("on") or key.startswith("data-") for key in fields)
        self.ids.extend([fields["id"]] if "id" in fields else [])
        if "href" in fields:
            self.hrefs.append(fields["href"])

class Release(unittest.TestCase):
    def test_scope_and_navigation(self):
        pages = list(SITE.rglob("index.html"))
        self.assertEqual(len(pages), 12)
        for path in pages:
            with self.subTest(route=path.relative_to(SITE)):
                raw = path.read_text()
                p = Page(raw)
                self.assertIn("main", p.tags)
                self.assertIn("h1", p.tags)
                self.assertFalse(p.tags.intersection(FORBIDDEN_TAGS))
                self.assertEqual(len(p.ids), len(set(p.ids)))
                for href in p.hrefs:
                    u = urlsplit(href)
                    self.assertFalse(u.username or u.password)
                    self.assertNotRegex(u.path, FORBIDDEN_HREF)
                    self.assertIn(u.scheme, ("", "https"))
                    if href.startswith("/") and not href.startswith("//"):
                        local = SITE / u.path.strip("/")
                        if local.is_dir():
                            local /= "index.html"
                        self.assertTrue(local.is_file(), href)
                        if u.fragment:
                            self.assertIn(u.fragment, Page(local.read_text()).ids)
                    elif href.startswith("#"):
                        self.assertIn(u.fragment, p.ids)

    def test_no_embedded_services_or_private_material(self):
        for path in SITE.rglob("*"):
            if not path.is_file():
                continue
            self.assertIn(path.suffix, (".html", ".css"))
            raw = path.read_text()
            self.assertNotRegex(raw, r"__NEXT_DATA__|workers\.dev|BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY|(?i:api[_-]?key|admin[_-]?token)")
            if path.suffix == ".css":
                self.assertNotRegex(raw, r"(?i)url\s*\(|@import")

if __name__ == "__main__":
    unittest.main()
