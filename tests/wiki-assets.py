#!/usr/bin/env python3
"""Check same-site images, embeds, styles and downloads in a Hugo build."""

import argparse
import re
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urljoin, urlsplit


CSS_URL = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)'"]+))\s*\)""", re.I)
FILE_SUFFIXES = {
    ".7z", ".asta", ".c", ".csv", ".drawio", ".gif", ".gz", ".jpeg", ".jpg",
    ".json", ".log", ".patch", ".pdf", ".png", ".puml", ".py", ".sh",
    ".svg", ".tar", ".txt", ".webp", ".xlsx", ".xml", ".zip",
}


def css_urls(css):
    for match in CSS_URL.finditer(css):
        yield next(part.strip() for part in match.groups() if part is not None)


class PageResources(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references = set()
        self.in_style = False

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        href = attrs.get("href") or attrs.get("xlink:href")
        rel = (attrs.get("rel") or "").split()
        if tag == "style":
            self.in_style = True
        if tag in {"iframe", "img", "script", "audio", "video", "source", "embed"}:
            self.references.add(attrs.get("src"))
        if tag == "video":
            self.references.add(attrs.get("poster"))
        if tag == "object":
            self.references.add(attrs.get("data"))
        if tag in {"image", "use"} or tag == "link" and {
            "stylesheet", "icon", "apple-touch-icon", "mask-icon"
        }.intersection(rel):
            self.references.add(href)
        if tag == "a" and href:
            suffix = PurePosixPath(unquote(urlsplit(href).path)).suffix.lower()
            if "download" in attrs or suffix in FILE_SUFFIXES:
                self.references.add(href)
        self.references.update(css_urls(attrs.get("style") or ""))

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False

    def handle_data(self, data):
        if self.in_style:
            self.references.update(css_urls(data))


def main():
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("build", type=Path, help="Hugo output directory")
    command.add_argument("base_url", help="Published base URL, including the site prefix")
    args = command.parse_args()
    base = args.base_url.rstrip("/") + "/"
    site = urlsplit(base)
    root = args.build.resolve()
    pages = sorted(root.rglob("*.html"))
    if not pages:
        command.error(f"No HTML pages found in {root}")
    checked, missing = set(), set()

    for path in [*pages, *sorted(root.rglob("*.css")), *sorted(root.rglob("*.svg"))]:
        relative = path.relative_to(root).as_posix()
        page_url = urljoin(base, quote(relative))
        source = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix == ".css":
            refs = css_urls(source)
        else:
            parser = PageResources()
            parser.feed(source)
            refs = parser.references

        for ref in refs:
            if not ref or ref.startswith("#"):
                continue
            url = urlsplit(urljoin(page_url, ref))
            if url.scheme not in {"http", "https"} or url.netloc != site.netloc:
                continue
            resource = unquote(url.path)
            if not resource.startswith(site.path):
                missing.add((relative, ref))
                continue
            destination = (root / resource.removeprefix(site.path)).resolve()
            if destination.is_dir():
                destination /= "index.html"
            checked.add(resource)
            if not destination.is_relative_to(root) or not destination.is_file():
                missing.add((relative, ref))

    for relative, ref in sorted(missing):
        print(f"{relative}: missing {ref}")
    print(f"Checked {len(checked)} local resource URLs across {len(pages)} HTML files; "
          f"{len(missing)} missing references.")
    return bool(missing)


if __name__ == "__main__":
    raise SystemExit(main())
