"""Exercise the public CLI with a fresh, self-contained knowledge base per test."""

import base64
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


BUILDER = Path(__file__).resolve().parents[1] / "kb_build.py"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class BuilderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "project" / "knowledge"
        self.out = self.root / "site"

    def write(self, path, data):
        dest = self.src / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data if isinstance(data, bytes) else data.encode())

    def article(self, path, body, extra=""):
        self.write(path, f"---\ntitle: {path}\npublish: true\n{extra}---\n\n{body}\n")

    def cli(self, command="build", *, out=None, preview=False, fails=False, extra=()):
        args = [
            sys.executable, "-B", str(BUILDER), command,
            "--src", str(self.src), "--base-prefix", "/ethenslab",
        ]
        if command == "build":
            args += ["--out", str(out or self.out)]
        if preview:
            args.append("--preview")
        args.extend(extra)
        result = subprocess.run(args, cwd=self.root, capture_output=True, text=True, timeout=30)
        self.assertNotIn("Traceback (most recent call last)", result.stderr, result.stderr)
        self.assertEqual(result.returncode == 0, not fails, result.stdout + result.stderr)
        return result

    def test_navigation_links_redirects_and_repeatability(self):
        self.article("README.md", "ROOT_BODY_MARKER")
        self.article("domains/audio/README.md", "[机制](../../platform/audio.md)")
        self.article("platform/audio.md", "![图](./images/foo.png)", "url: /old/audio/\n")
        self.write("platform/images/foo.png", PNG)
        before = snapshot(self.root)
        self.cli("check")
        self.assertEqual(snapshot(self.root), before)
        self.cli()
        home = (self.out / "index.html").read_text()
        self.assertIn("ROOT_BODY_MARKER", home)
        self.assertIn("/ethenslab/platform/", home)  # No platform/README.md
        target = "/ethenslab/platform/audio/"
        self.assertIn(target, (self.out / "domains/audio/index.html").read_text())
        self.assertIn(target, (self.out / "old/audio/index.html").read_text())
        page = (self.out / "platform/audio/index.html").read_text()
        image = re.search(r"""<img\b[^>]*\bsrc=["']/ethenslab/([^"'?#]+)""", page)
        self.assertIsNotNone(image)
        self.assertEqual((self.out / image[1]).read_bytes(), PNG)
        index = json.loads((self.out / "kb-index.json").read_text())
        docs = {d["source_path"]: d for d in index["documents"]}
        self.assertEqual(docs["domains/audio/README.md"]["references"], ["platform/audio.md"])
        self.assertIn("platform/audio", (self.out / "assets/search-index.js").read_text())
        first = snapshot(self.out)
        self.assertNotIn(b"/ethenslab/ethenslab/", b"".join(first.values()))
        self.cli()
        self.assertEqual(snapshot(self.out), first)

    def test_public_and_preview_are_isolated(self):
        self.article("live.md", "PUBLIC_BODY")
        self.write("notes.md", "# Notes\n\nUNMARKED_BODY")
        self.article("draft.md", "DRAFT_BODY", "status: reviewed\ndraft: true\n")
        self.article("proposal.md", "PROPOSAL_BODY", "status: draft\n")
        for path in ("inbox/secret.md", "AGENTS.md", ".hidden.md", ".local/note.md"):
            self.article(path, "FORBIDDEN_BODY")
        self.write("images/unused.png", PNG)
        for preview in (False, True):
            out = self.root / ("preview" if preview else "public")
            self.cli(out=out, preview=preview)
            first = snapshot(out)
            contents = b"".join(first.values())
            self.assertIn(b"PUBLIC_BODY", contents)
            self.assertNotIn(b"FORBIDDEN_BODY", contents)
            self.assertNotIn(PNG, contents)
            for marker in (b"UNMARKED_BODY", b"DRAFT_BODY", b"PROPOSAL_BODY"):
                self.assertEqual(marker in contents, preview)
            self.cli(out=out, preview=not preview, fails=True)
            self.assertEqual(snapshot(out), first)

    def test_failed_build_preserves_last_good_output(self):
        self.article("audio.md", "Valid page")
        self.cli()
        first = snapshot(self.out)
        self.article("audio.md", "[Broken](missing.md)")
        self.cli(fails=True)
        self.assertEqual(snapshot(self.out), first)

    def test_install_rolls_back_when_final_rename_fails(self):
        with patch.object(sys, "path", [str(BUILDER.parent), *sys.path]):
            from kb_build import install

        self.article("page.md", "Initial version")
        self.cli()
        before = snapshot(self.out)
        rename = Path.rename

        def fail_once(path, target):
            if path.parent.name.startswith(".kb-stage-"):
                raise OSError("simulated install error")
            return rename(path, target)

        with patch.object(Path, "rename", fail_once), self.assertRaisesRegex(OSError, "simulated"):
            install(self.out, self.src, "public", lambda site: (site / "index.html").write_text("new"))
        self.assertEqual(snapshot(self.out), before)

    def test_reject_overlapping_directories(self):
        self.article("audio.md", "Source must survive")
        before = snapshot(self.src.parent)
        for out in (self.src, self.src / "site", self.src.parent):
            with self.subTest(out=out):
                self.cli(out=out, fails=True)
                self.assertEqual(snapshot(self.src.parent), before)

    def test_check_rejects_unavailable_or_forbidden_references(self):
        self.write("diagram.html", "<h1>Local diagram</h1>")
        self.write("notes.md", "Private notes")
        self.article("inbox/note.md", "Not publishable")
        for body in (
            "[link](missing.md)", "![image](./missing.png)", "[local](diagram.html)",
            '<iframe src="https://example.org/"></iframe>', "[private](notes.md)",
            "[inbox](inbox/note.md)",
        ):
            with self.subTest(body=body):
                self.article("page.md", body)
                self.cli("check", fails=True)

    def test_code_examples_are_inert(self):
        self.article("guide.md", """Use `<iframe src="diagram.html"></iframe>` as an example.

```markdown
![example](missing.png)
[example](missing.md)
[diagram](diagram.html)
<iframe src="diagram.html"></iframe>
```""")
        self.cli("check")
        self.cli()
        page = (self.out / "guide/index.html").read_text()
        self.assertIn("missing.png", page)
        self.assertNotIn("<iframe", page)

    def test_chinese_path_svg_fragment_and_full_search(self):
        self.article("README.md", "[导读](./音频/README.md#设计目标)")
        self.article("音频/README.md", "## 设计目标\n\n![图](images/图.svg)\n\n" +
                     "音" * 1500 + " onAudioServerDown")
        svg = '<svg xmlns="http://www.w3.org/2000/svg"><text>音区</text></svg>'
        self.write("音频/images/图.svg", svg)
        self.cli()
        self.assertEqual((self.out / "音频/images/图.svg").read_text(), svg)
        self.assertIn('id="设计目标"', (self.out / "音频/index.html").read_text())
        self.assertIn("onAudioServerDown", (self.out / "assets/search-index.js").read_text())
        self.assertIn('"status": "unreviewed"', (self.out / "kb-index.json").read_text())
        self.article("README.md", "[坏链接](./音频/README.md#不存在)")
        error = self.cli("check", fails=True)
        self.assertIn("README.md:6", error.stderr)

    def test_bad_illustrations_and_attachment_boundaries(self):
        self.write("inbox/file.png", PNG)
        self.write("bad.svg", '<svg><image href="https://example.org/diagram.png"/></svg>')
        self.write("bad.png", "Not a PNG")
        self.write("private.json", '{"key": "note"}')
        for path in ("inbox/file.png", "bad.svg", "bad.png", "https://example.org/diagram.png"):
            with self.subTest(path=path):
                self.article("page.md", f"![图]({path})")
                self.cli("check", fails=True)
        self.article("page.md", "[下载](private.json)")
        self.cli("check", fails=True)
        self.article("page.md", "[下载](private.json)", "attachments: [private.json]\n")
        self.cli()
        self.assertEqual((self.out / "private.json").read_text(), '{"key": "note"}')

    def test_aliases_and_collisions(self):
        self.article("new.md", "New", "aliases: [/ethenslab/old/, /previous/]\n")
        self.cli(extra=["--canonical-origin", "https://example.org"])
        for url in ("old", "previous"):
            page = (self.out / url / "index.html").read_text()
            self.assertIn('href="https://example.org/ethenslab/new/"', page)
        self.article("old.md", "Current")
        self.cli("check", fails=True)

    def test_existing_unrelated_directory_is_preserved(self):
        self.article("page.md", "Hello")
        self.out.mkdir()
        (self.out / "important.txt").write_text("owned by someone else")
        before = snapshot(self.out)
        self.cli(fails=True)
        self.assertEqual(snapshot(self.out), before)

    def test_legacy_mode_stays_local_and_preserves_captions(self):
        self.article("page.md", '<figure><iframe src="diagram.html"></iframe>'
                     '<figcaption>颜色与图例</figcaption></figure>\n\n[图解](diagram.html)')
        self.cli(extra=["--legacy-preview"], fails=True)
        self.cli(preview=True, extra=["--legacy-preview"])
        page = (self.out / "page/index.html").read_text()
        self.assertIn("颜色与图例", page)
        self.assertNotIn("<iframe", page)
        self.assertNotIn("diagram.html", page)


if __name__ == "__main__":
    unittest.main()
