"""Build an EPUB from the built site in site/.

The site already holds the final HTML: admonitions, collapsible blocks and
highlighted code. This script takes the article of every nav page, in nav
order, and makes one HTML book from it. Mermaid diagrams are drawn to SVG by
headless Chrome (scripts/render_mermaid.mjs). Pandoc then writes the EPUB.

Run with `mise run ebook`. It needs `mise run build` first.
"""

import argparse
import html
import html.parser
import os
import pathlib
import re
import shutil
import subprocess
import tomllib
import urllib.parse
import uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
CONFIG = tomllib.loads((ROOT / "zensical.toml").read_text(encoding="utf-8"))["project"]
BASE_PATH = urllib.parse.urlsplit(CONFIG["site_url"]).path
DEFAULT_OUTPUT = ROOT / ".cache/ebook/software-engineering-tutor.epub"

# Elements that make no sense on paper: dropped with all their content.
DROP = {"script", "style", "svg", "button", "input", "label", "nav", "form"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def nav_chapters(entries):
    """Yield (nav label, Markdown path, depth) for every nav page, in order.

    Depth 0 is a part of the book (the home page and the section index pages),
    depth 1 a chapter (the other pages of a section).
    """
    for entry in entries:
        for label, value in entry.items():
            if isinstance(value, str):
                yield label, value, 0
            else:
                for i, page in enumerate(value):
                    yield label, page, 0 if i == 0 else 1


def page_url(md_path):
    """The URL path of a page, relative to the site root: go/index.md -> go/."""
    path = md_path.removesuffix(".md")
    if path == "index" or path.endswith("/index"):
        path = path.removesuffix("index")
    else:
        path += "/"
    return path


def slug(md_path):
    """An id prefix that is unique per page: go/index.md -> go, go/cli.md -> go-cli."""
    return page_url(md_path).strip("/").replace("/", "-") or "home"


def attrs_html(attrs):
    return "".join(f' {k}="{html.escape(v, quote=True)}"' for k, v in attrs if v is not None)


class PageTransformer(html.parser.HTMLParser):
    """Turn the <article> of one built page into book HTML.

    - ids get the page slug as prefix, so they are unique in the whole book;
    - links to other pages point to their ids in the book; other site links
      become absolute URLs;
    - the page title (h1) becomes h1 for a part, h2 for a chapter; all other
      headings move one level down, so the book splits per page;
    - highlighted code becomes a plain <pre><code class="language-x">;
    - Mermaid sources are collected and replaced by an <img> of the SVG;
    - collapsible blocks (<details>) become open admonitions.
    """

    def __init__(self, md_path, depth, pages):
        super().__init__(convert_charrefs=True)
        self.prefix = slug(md_path)
        self.url = BASE_PATH + page_url(md_path)
        self.depth = depth
        self.pages = pages  # site URL path -> slug, for every nav page
        self.out = []
        self.diagrams = []  # Mermaid sources, in page order
        self.has_h1 = False
        self._in_article = 0  # element depth inside <article>, 0 = outside
        self._drop = 0  # depth inside a dropped element
        self._code = None  # collects text of a code block or diagram
        self._code_kind = None  # "code" or "mermaid"
        self._code_lang = ""
        self._filename = None  # title of a code block, from span.filename
        self._stack = []  # end tags to write, one per open start tag

    # --- helpers -------------------------------------------------------

    def _id(self, value):
        return f"{self.prefix}--{value}"

    def _href(self, href):
        parts = urllib.parse.urlsplit(href)
        if parts.scheme or parts.netloc:
            return href
        if not parts.path:  # same page: "#anchor"
            return "#" + self._id(parts.fragment) if parts.fragment else href
        target = urllib.parse.urljoin(self.url, parts.path)
        if not target.endswith("/") and not pathlib.PurePosixPath(target).suffix:
            target += "/"
        page = self.pages.get(target)
        if page is None:  # an asset or a file that is not a chapter
            return urllib.parse.urljoin(CONFIG["site_url"], target.removeprefix(BASE_PATH)) + (
                "#" + parts.fragment if parts.fragment else ""
            )
        return f"#{page}--{parts.fragment}" if parts.fragment else f"#{page}"

    def _emit_start(self, tag, attrs):
        self.out.append(f"<{tag}{attrs_html(attrs)}>")
        if tag not in VOID:
            self._stack.append(f"</{tag}>")

    # --- parser callbacks ----------------------------------------------

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if not self._in_article:
            if tag == "article" and "md-content__inner" in classes:
                self._in_article = 1
            return
        if tag not in VOID:
            self._in_article += 1
        if self._drop:
            if tag not in VOID:
                self._drop += 1
            return
        # Things that do not belong in a book.
        if (
            tag in DROP
            or (tag == "a" and ("headerlink" in classes or a.get("id") == "__skip"))
            or (tag == "span" and "twemoji" in classes)
        ):
            if tag not in VOID:
                self._drop = 1
            return
        # Inside a code block: collect text only.
        if self._code is not None:
            if tag not in VOID:
                self._stack.append("")
            return
        if tag == "span" and "filename" in classes:
            self._filename = []
            self._stack.append("")
            return
        if tag == "pre" and "mermaid" in classes:
            self._code, self._code_kind = [], "mermaid"
            self._stack.append("")
            return
        if tag == "pre":
            self._code, self._code_kind = [], "code"
            self._stack.append("")
            return
        if tag == "div" and "highlight" in classes:
            self._code_lang = next((c.removeprefix("language-") for c in classes if c.startswith("language-")), "")
            self._stack.append("")
            return
        # Wrappers without meaning in a book: keep the content only.
        if (tag == "div" and ("grid" in classes or "tx-home" in classes)) or (
            tag == "span" and "arithmatex" in classes
        ):
            self._stack.append("")
            return
        if tag == "details":
            kind = " ".join(c for c in classes if c != "open") or "note"
            self._emit_start("div", [("class", f"admonition {kind}")])
            return
        if tag == "summary" or (tag == "p" and "admonition-title" in classes):
            self._emit_start("div", [("class", "admonition-title")])
            return
        if re.fullmatch(r"h[1-6]", tag):
            level = 1 + self.depth if tag == "h1" else min(int(tag[1]) + 1, 6)
            if tag == "h1":
                self.has_h1 = True
                # The chapter's own anchor, for links to the page without a fragment.
                attrs = [("id", self.prefix)]
            else:
                attrs = [("id", self._id(a["id"]))] if a.get("id") else []
            self._emit_start(f"h{level}", attrs)
            return
        new = []
        for k, v in attrs:
            if k == "id":
                new.append((k, self._id(v)))
            elif k == "href" and tag == "a":
                new.append((k, self._href(v)))
            elif k in ("class", "src", "alt", "title", "colspan", "rowspan", "start", "type"):
                new.append((k, v))
        self._emit_start(tag, new)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if not self._in_article or tag in VOID:
            return
        self._in_article -= 1
        if not self._in_article:
            return
        if self._drop:
            self._drop -= 1
            return
        if not self._stack:
            return
        end = self._stack.pop()
        if isinstance(self._filename, list):  # span.filename holds text only
            self._filename = "".join(self._filename).strip()
        elif tag == "pre" and self._code is not None:  # a <pre> never nests
            self._flush_code()
        else:
            self.out.append(end)

    def _flush_code(self):
        text = "".join(self._code)
        if self._code_kind == "mermaid":
            self.diagrams.append(text)
            name = f"diagrams/{self.prefix}-{len(self.diagrams):02d}.svg"
            self.out.append(f'<p><img src="{name}" alt="Diagram" /></p>')
        else:
            if self._filename:
                self.out.append(f'<div class="filename">{html.escape(self._filename)}</div>')
            lang = f' class="language-{html.escape(self._code_lang)}"' if self._code_lang else ""
            self.out.append(f"<pre><code{lang}>{html.escape(text.rstrip(chr(10)))}</code></pre>")
        self._code = self._code_kind = self._filename = None
        self._code_lang = ""

    def handle_data(self, data):
        if not self._in_article or self._drop:
            return
        if self._code is not None:
            self._code.append(data)
        elif isinstance(self._filename, list):
            self._filename.append(data)
        else:
            self.out.append(html.escape(data, quote=False))


def transform(md_path, depth, pages, title):
    """Return (book HTML, Mermaid sources) for one page."""
    page_file = SITE / page_url(md_path) / "index.html"
    parser = PageTransformer(md_path, depth, pages)
    parser.feed(page_file.read_text(encoding="utf-8"))
    parser.close()
    body = "".join(parser.out).strip()
    if not parser.has_h1:  # the home page has its title in the template
        level = 1 + depth
        body = f'<h{level} id="{parser.prefix}">{html.escape(title)}</h{level}>\n{body}'
    return body, parser.diagrams


def text_of(fragment):
    """Plain text of an HTML fragment (used for the copyright line)."""
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def about(version):
    """The first part of the book: what it is, which version, and the AI notice."""
    link = lambda url: f'<a href="{html.escape(url)}">{html.escape(url)}</a>'  # noqa: E731
    return (
        '<h1 id="about">About this ebook</h1>\n'
        f"<p>This ebook is version {html.escape(version)} of the {html.escape(CONFIG['site_name'])}. "
        f"The same content is online at {link(CONFIG['site_url'])}. "
        f"The source is at {link(CONFIG['repo_url'])}.</p>\n"
        f"<p>{html.escape(text_of(CONFIG['copyright']))}</p>"
    )


def build_book(work, version):
    """Write work/book.html and work/diagrams/*.mmd; return the number of diagrams."""
    chapters = list(nav_chapters(CONFIG["nav"]))
    pages = {BASE_PATH + page_url(md): slug(md) for _, md, _ in chapters}
    diagram_dir = work / "diagrams"
    diagram_dir.mkdir(parents=True)
    parts, count = [about(version)], 0
    for label, md, depth in chapters:
        title = "Introduction" if md == "index.md" else label
        body, diagrams = transform(md, depth, pages, title)
        for i, source in enumerate(diagrams, 1):
            (diagram_dir / f"{slug(md)}-{i:02d}.mmd").write_text(source, encoding="utf-8")
        count += len(diagrams)
        parts.append(body)
    book = (
        '<!DOCTYPE html>\n<html lang="en">\n<head><meta charset="utf-8" />'
        f"<title>{html.escape(CONFIG['site_name'])}</title></head>\n<body>\n"
        + "\n".join(parts)
        + "\n</body>\n</html>\n"
    )
    (work / "book.html").write_text(book, encoding="utf-8")
    return count


def metadata(version):
    """Pandoc metadata as YAML. The identifier is stable for one version."""
    site = CONFIG["site_url"]
    q = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'  # noqa: E731
    return "\n".join(
        [
            "---",
            f"title: {q(CONFIG['site_name'])}",
            f"subtitle: {q(CONFIG['site_description'])}",
            f"identifier: {q(uuid.uuid5(uuid.NAMESPACE_URL, f'{site}#{version}').urn)}",
            "lang: en",
            f"rights: {q(text_of(CONFIG['copyright']))}",
            f"description: {q(f'Version {version} of {site}, as an ebook.')}",
            "---",
            "",
        ]
    )


def source_date_epoch():
    """The last commit time: the same commit gives the same EPUB."""
    if "SOURCE_DATE_EPOCH" in os.environ:
        return os.environ["SOURCE_DATE_EPOCH"]
    result = subprocess.run(["git", "log", "-1", "--format=%ct"], cwd=ROOT, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("-o", "--output", type=pathlib.Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    if not (SITE / "index.html").is_file():
        parser.error("site/ is not built; run `mise run build` first")

    version = (ROOT / "version.txt").read_text(encoding="utf-8").strip()
    work = args.output.parent / "build"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    count = build_book(work, version)
    print(f"ebook: {count} diagrams to draw", flush=True)
    subprocess.run(["bun", str(ROOT / "scripts/render_mermaid.mjs"), str(work / "diagrams")], cwd=ROOT, check=True)
    (work / "metadata.yaml").write_text(metadata(version), encoding="utf-8")

    env = os.environ | {"SOURCE_DATE_EPOCH": source_date_epoch()}
    subprocess.run(
        [
            "pandoc",
            "--from=html",
            "--to=epub3",
            f"--output={args.output.resolve()}",
            "--metadata-file=metadata.yaml",
            f"--css={ROOT / 'scripts/ebook.css'}",
            "--toc",
            "--toc-depth=2",
            "--split-level=2",
            "--fail-if-warnings",
            "book.html",
        ],
        cwd=work,
        env=env,
        check=True,
    )
    print(f"ebook: wrote {args.output.relative_to(ROOT) if args.output.is_relative_to(ROOT) else args.output}")


if __name__ == "__main__":
    main()
