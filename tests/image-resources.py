"""Verify the URLs and actual published file behind the Markdown image fixtures."""

from html.parser import HTMLParser
from pathlib import Path
import sys
from urllib.parse import urljoin, urlsplit


class Resources(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = {}
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "img":
            self.images[attrs.get("alt")] = attrs["src"]
        elif tag == "a" and "href" in attrs:
            self.links.append(attrs["href"])


output = Path(sys.argv[1])
original = Path(sys.argv[2]).read_bytes()
mount = sys.argv[3]
asset = urljoin(mount, "images/netflix-verification.png")
expected = {
    "Legacy": asset,
    "Netflix": asset,
    "With suffix": asset + "?size=large&variant=1#detail",
    "Relative": asset,
    "External": "https://cdn.example.test/static/poster.png",
    "Protocol relative": "https://cdn.example.test/static/poster.png",
}

for kind in ("article", "series"):
    page = output / "compatibility" / kind / "index.html"
    page_url = urljoin(mount, f"compatibility/{kind}/")
    resources = Resources()
    resources.feed(page.read_text(encoding="utf-8"))
    for label, url in expected.items():
        actual = urljoin(page_url, resources.images[label])
        assert actual == url, f"{kind}, {label}: {actual} != {url}"
        if actual.startswith(mount):
            relative_path = urlsplit(actual).path.removeprefix(urlsplit(mount).path)
            published = output / relative_path
            assert published.is_file(), f"{page}: {actual} maps to missing {published}"
            assert published.read_bytes() == original, f"Unexpected image data at {actual}"

    assert asset in {urljoin(page_url, href) for href in resources.links}, f"{page}: broken asset link"

print("Published image paths, PNG bytes, and external URLs passed for both page types.")
