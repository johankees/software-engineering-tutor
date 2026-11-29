"""Tests for the site: its source in docs/ and the build in site/.

Run with `mise run test` (it builds the site first), or
`python -m unittest discover -s tests` after `mise run build`.
"""

import html.parser
import pathlib
import re
import tomllib
import unittest
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
SITE = ROOT / "site"
CONFIG = tomllib.loads((ROOT / "zensical.toml").read_text(encoding="utf-8"))["project"]

BASE_PATH = urllib.parse.urlsplit(CONFIG["site_url"]).path
DISCLAIMER = "written by AI"

# Statements about the machine a page was written on. Readers use Linux, macOS or
# Windows (WSL2), so pages name those platforms, never "this machine" or "the
# author's setup". Text in double quotes is skipped: it quotes a reader's problem
# ("works on my laptop").
HOST_STATEMENT = re.compile(
    r"\b(this|our|my)( WSL2?)? (machine|laptop|setup|box)\b"
    r"|\b(a|this) WSL2? (machine|laptop)\b"
    r"|\bauthor's (own |real )?(dotfiles|setup|machine|laptop|key|YubiKey|allowed signers)\b"
    r"|\b(ran|run|runs|running|written|measured) (on|under) WSL"
    r"|\bon WSL2? Ubuntu\b",
    re.IGNORECASE,
)
QUOTED = re.compile(r'"[^"\n]*"')


def nav_pages(entries):
    """Yield every Markdown path in the nav, in order."""
    for entry in entries:
        if isinstance(entry, str):
            yield entry
        elif isinstance(entry, dict):
            for value in entry.values():
                yield from nav_pages([value] if isinstance(value, str) else value)


class PageParser(html.parser.HTMLParser):
    """Collect the ids and the link targets (a, link, img, script) of one HTML page."""

    def __init__(self):
        super().__init__()
        self.ids = set()
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        target = attrs.get("href") if tag in ("a", "link") else attrs.get("src") if tag in ("img", "script") else None
        if target:
            self.links.append(target)


def parse(path):
    parser = PageParser()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser


def built_file(path):
    """Map a URL path inside site/ to the file the server would send."""
    if path.is_dir():
        return path / "index.html"
    return path


class TestSource(unittest.TestCase):
    def test_nav_entries_exist(self):
        missing = [p for p in nav_pages(CONFIG["nav"]) if not (DOCS / p).is_file()]
        self.assertEqual(missing, [], "nav lists pages that do not exist")

    def test_every_page_is_in_nav(self):
        listed = set(nav_pages(CONFIG["nav"]))
        pages = {p.relative_to(DOCS).as_posix() for p in DOCS.rglob("*.md")}
        self.assertEqual(sorted(pages - listed), [], "pages missing from the nav")

    def test_nav_has_no_duplicates(self):
        pages = list(nav_pages(CONFIG["nav"]))
        dupes = sorted({p for p in pages if pages.count(p) > 1})
        self.assertEqual(dupes, [])

    def test_home_page_links_every_chapter(self):
        home = (DOCS / "index.md").read_text(encoding="utf-8")
        chapters = [p for p in nav_pages(CONFIG["nav"]) if p.endswith("/index.md")]
        missing = [c for c in chapters if f"]({c})" not in home]
        self.assertEqual(missing, [], "chapters without a card on the home page")

    def test_readme_states_ai_disclaimer(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(DISCLAIMER, readme)

    def test_content_is_public_domain(self):
        # The content is CC0; the footer of every page says so.
        self.assertIn("CC0 1.0 Universal", (ROOT / "LICENSE-CONTENT").read_text(encoding="utf-8"))
        self.assertIn("[CC0 1.0](LICENSE-CONTENT)", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("creativecommons.org/publicdomain/zero/1.0/", CONFIG["copyright"])

    def test_home_page_states_ai_disclaimer(self):
        home = (DOCS / "index.md").read_text(encoding="utf-8")
        self.assertIn(f'!!! warning "All content on this site was {DISCLAIMER}"', home)

    def test_pages_make_no_statements_about_the_host(self):
        hits = []
        for path in [ROOT / "README.md", *sorted(DOCS.rglob("*.md"))]:
            name = path.relative_to(ROOT).as_posix()
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if match := HOST_STATEMENT.search(QUOTED.sub('""', line)):
                    hits.append(f"{name}:{number}: {match.group(0)}")
        self.assertEqual(hits, [], "say which platform (Linux, macOS, WSL2), not which machine")


@unittest.skipUnless((SITE / "index.html").is_file(), "site not built: run `mise run build`")
class TestBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = {p: parse(p) for p in SITE.rglob("*.html")}

    def test_every_nav_page_is_built(self):
        missing = []
        for page in nav_pages(CONFIG["nav"]):
            stem = page.removesuffix(".md")
            target = SITE / (stem.removesuffix("index") if stem.endswith("index") else stem + "/")
            if not (target / "index.html").is_file():
                missing.append(page)
        self.assertEqual(missing, [])

    def test_internal_links_resolve(self):
        broken = []
        for page, parsed in self.pages.items():
            for href in parsed.links:
                url = urllib.parse.urlsplit(href)
                if url.scheme or url.netloc or href.startswith("mailto:"):
                    continue
                path = urllib.parse.unquote(url.path)
                if path.startswith("/"):
                    # Absolute links (404.html uses them) start at site_url.
                    if not path.startswith(BASE_PATH):
                        broken.append(f"{page.relative_to(SITE)}: {href} (outside site_url)")
                        continue
                    target = built_file(SITE / path.removeprefix(BASE_PATH))
                elif path:
                    target = built_file((page.parent / path).resolve())
                else:
                    target = page
                where = f"{page.relative_to(SITE)}: {href}"
                if not target.is_file():
                    broken.append(where)
                elif url.fragment and target.suffix == ".html":
                    ids = self.pages[target].ids if target in self.pages else parse(target).ids
                    if urllib.parse.unquote(url.fragment) not in ids:
                        broken.append(where + " (missing anchor)")
        self.assertEqual(broken, [], f"{len(broken)} broken internal links")

    def test_home_page_shows_ai_disclaimer(self):
        home = (SITE / "index.html").read_text(encoding="utf-8")
        self.assertIn('class="tx-hero__note"', home)
        self.assertIn(DISCLAIMER, home)


if __name__ == "__main__":
    unittest.main()
