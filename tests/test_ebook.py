"""Tests for the ebook: the HTML transform and the built EPUB.

Run with `mise run test` (it builds the site and the ebook first).
"""

import pathlib
import posixpath
import sys
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_ebook  # noqa: E402

NS = {
    "opf": "http://www.idpf.org/2007/opf",
    "xhtml": "http://www.w3.org/1999/xhtml",
    "container": "urn:oasis:names:tc:opendocument:xmlns:container",
}

ARTICLE = """<html><body><nav>site nav</nav>
<article class="md-content__inner md-typeset"><a id="__skip" tabindex="-1"></a>
<h1 id="testing">Testing<a class="headerlink" href="#testing" title="Permanent link">&para;</a></h1>
<h2 id="table-tests">Table tests</h2>
<p>See <a href="../cli/#flags">flags</a>, <a href="#table-tests">above</a>, <a href="../cli/">the CLI</a>,
<a href="https://go.dev/">Go</a> and <a href="../../assets/favicon.svg">the icon</a>.</p>
<div class="language-go highlight"><span class="filename">main.go</span><pre><span></span><code><span id="__span-0-1"><a
id="__codelineno-0-1" href="#__codelineno-0-1"></a><span class="kd">func</span> <span class="nf">main</span>() {}
</span></code></pre></div>
<pre class="mermaid"><code>flowchart LR
  A --&gt; B</code></pre>
<details class="question"><summary>Why <code>t.Run</code>?</summary><p>Names.</p></details>
<p><span class="twemoji"><svg><path d="M0"/></svg></span> Icon gone.</p>
</article><footer>footer</footer></body></html>"""


class TestTransform(unittest.TestCase):
    def setUp(self):
        pages = {build_ebook.BASE_PATH + "go/cli/": "go-cli"}
        self.parser = build_ebook.PageTransformer("go/testing.md", 1, pages)
        self.parser.feed(ARTICLE)
        self.parser.close()
        self.html = "".join(self.parser.out)

    def test_keeps_only_the_article(self):
        for text in ("site nav", "footer", "__skip", "headerlink", "&para;", "<svg", "twemoji"):
            self.assertNotIn(text, self.html)
        self.assertIn("Icon gone.", self.html)

    def test_chapter_headings_move_down_with_unique_ids(self):
        self.assertTrue(self.parser.has_h1)
        self.assertIn('<h2 id="go-testing">Testing</h2>', self.html)
        self.assertIn('<h3 id="go-testing--table-tests">Table tests</h3>', self.html)

    def test_part_title_stays_h1_and_subheadings_move_down(self):
        parser = build_ebook.PageTransformer("go/testing.md", 0, {})
        parser.feed(ARTICLE)
        html = "".join(parser.out)
        self.assertIn('<h1 id="go-testing">Testing</h1>', html)
        self.assertIn('<h3 id="go-testing--table-tests">', html)

    def test_links(self):
        self.assertIn('<a href="#go-cli--flags">', self.html)
        self.assertIn('<a href="#go-testing--table-tests">', self.html)
        self.assertIn('<a href="#go-cli">', self.html)
        self.assertIn('<a href="https://go.dev/">', self.html)
        self.assertIn(f'<a href="{build_ebook.CONFIG["site_url"]}assets/favicon.svg">', self.html)

    def test_code_block_is_plain_text_with_language(self):
        self.assertIn(
            '<div class="filename">main.go</div><pre><code class="language-go">func main() {}</code></pre>', self.html
        )
        self.assertNotIn("codelineno", self.html)

    def test_mermaid_becomes_an_image(self):
        self.assertEqual(self.parser.diagrams, ["flowchart LR\n  A --> B"])
        self.assertIn('<img src="diagrams/go-testing-01.svg" alt="Diagram" />', self.html)
        self.assertNotIn("mermaid", self.html)

    def test_details_become_open_admonitions(self):
        self.assertIn(
            '<div class="admonition question"><div class="admonition-title">Why <code>t.Run</code>?</div>'
            "<p>Names.</p></div>",
            self.html,
        )

    def test_page_slugs(self):
        self.assertEqual(build_ebook.slug("index.md"), "home")
        self.assertEqual(build_ebook.slug("go/index.md"), "go")
        self.assertEqual(build_ebook.slug("go/cli.md"), "go-cli")


class TestEpub(unittest.TestCase):
    """Checks on the EPUB that `mise run ebook` wrote."""

    @classmethod
    def setUpClass(cls):
        path = build_ebook.DEFAULT_OUTPUT
        if not path.is_file():
            raise AssertionError(f"{path.relative_to(ROOT)} is missing; run `mise run ebook` first")
        cls.zip = zipfile.ZipFile(path)
        cls.names = cls.zip.namelist()
        container = ET.fromstring(cls.zip.read("META-INF/container.xml"))
        cls.opf_path = container.find(".//container:rootfile", NS).get("full-path")
        cls.opf = ET.fromstring(cls.zip.read(cls.opf_path))
        cls.base = posixpath.dirname(cls.opf_path)
        cls.manifest = {
            item.get("id"): posixpath.join(cls.base, item.get("href")) for item in cls.opf.iterfind(".//opf:item", NS)
        }
        cls.spine = [cls.manifest[ref.get("idref")] for ref in cls.opf.iterfind(".//opf:itemref", NS)]
        cls.docs = {name: ET.fromstring(cls.zip.read(name)) for name in cls.names if name.endswith(".xhtml")}

    @classmethod
    def tearDownClass(cls):
        cls.zip.close()

    def test_mimetype_comes_first_uncompressed(self):
        first = self.zip.infolist()[0]
        self.assertEqual(first.filename, "mimetype")
        self.assertEqual(first.compress_type, zipfile.ZIP_STORED)
        self.assertEqual(self.zip.read("mimetype"), b"application/epub+zip")

    def test_manifest_matches_the_files(self):
        files = {n for n in self.names if n != "mimetype" and not n.startswith("META-INF/") and n != self.opf_path}
        self.assertEqual(set(self.manifest.values()), files)

    def test_svg_is_xml(self):
        svgs = [n for n in self.names if n.endswith(".svg")]
        self.assertGreater(len(svgs), 200)
        for name in svgs:
            with self.subTest(name=name):
                ET.fromstring(self.zip.read(name))

    def test_every_nav_page_is_a_chapter_in_nav_order(self):
        # Pandoc wraps each h1 (part) and h2 (chapter) in a <section> with its id.
        sections = [
            el.get("id")
            for name in self.spine
            for el in self.docs[name].iter(f"{{{NS['xhtml']}}}section")
            if el.get("class") in ("level1", "level2")
        ]
        expected = [build_ebook.slug(md) for _, md, _ in build_ebook.nav_chapters(build_ebook.CONFIG["nav"])]
        self.assertEqual(sections, ["about", *expected])

    def test_internal_links_and_images_resolve(self):
        ids = {name: {el.get("id") for el in doc.iter() if el.get("id")} for name, doc in self.docs.items()}
        for name, doc in self.docs.items():
            for el in doc.iter():
                target = el.get("href") if el.tag == f"{{{NS['xhtml']}}}a" else el.get("src")
                if not target or urllib.parse.urlsplit(target).scheme:
                    continue
                path, _, fragment = target.partition("#")
                file = posixpath.normpath(posixpath.join(posixpath.dirname(name), path)) if path else name
                with self.subTest(page=name, target=target):
                    self.assertIn(file, self.names)
                    if fragment:
                        self.assertIn(fragment, ids.get(file, set()))

    def test_no_site_leftovers(self):
        for name in self.docs:
            text = self.zip.read(name).decode()
            for leftover in ('class="mermaid"', "headerlink", "twemoji", "__codelineno", "md-content"):
                self.assertNotIn(leftover, text, name)

    def test_states_version_ai_notice_and_license(self):
        version = (ROOT / "version.txt").read_text(encoding="utf-8").strip()
        about = next(n for n, doc in self.docs.items() if any(el.get("id") == "about" for el in doc.iter()))
        text = self.zip.read(about).decode()
        self.assertIn(f"version {version}", text)
        self.assertIn("Written by AI", text)
        self.assertIn("CC0 1.0", text)
        self.assertIn("CC0 1.0", self.zip.read(self.opf_path).decode())  # dc:rights


if __name__ == "__main__":
    unittest.main()
