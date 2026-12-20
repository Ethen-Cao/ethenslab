"""Portability checks for headings and synthesized captions."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from content import Content, public_body


class MarkdownTests(unittest.TestCase):
    def test_index_boundary(self):
        public = "# 标题\n\n```text\n## 目录索引\n```\n\n"
        body = public + "##   目录索引  ##\n- [草稿](d.md)"
        self.assertEqual(public_body(public, {}), public)
        with self.assertRaisesRegex(ValueError, "local_index"):
            public_body(body, {})
        meta = {"local_index": True}
        self.assertEqual(public_body(body, meta), public)
        for bad in (public, body + "\n\n## 目录索引", body + "\n\n## 继续写作",
                    body + "\n\n#### 附加小节", body + "\n额外文字", body + "\n\n额外段落"):
            with self.assertRaises(ValueError):
                public_body(bad, meta)

    def test_metadata_callouts_and_attachment_aliases(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            page = root / "README.md"
            page.write_text("---\nlocal_index: 'false'\n---\n# Guide")
            with self.assertRaisesRegex(ValueError, "local_index"):
                Content(root, "", True, False).load()
            (root / "abc.txt").write_text("Abc")
            page.write_text("# Guide\n\n[File](./abc.txt)")
            with self.assertRaisesRegex(ValueError, "attachments"):
                Content(root, "", True, False).load()
            page.write_text("---\npublish: true\nattachments: [./abc.txt]\n---\n# Guide\n\n"
                            "> [!NOTE] hello\n\n> [!NOTE\n\n[File](abc.txt)")
            source = Content(root, "", False, False)
            source.load()
            html = source.docs["README.md"].html_body
            self.assertEqual(html.count("callout-note"), 1)
            self.assertIn("说明 hello", html)
            self.assertIn("[!NOTE", html)

    def test_editor_fragments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "README.md").write_text("# A / B\n\n## A  B\n\n## ① 接口\n\n## 1️⃣ 设计")
            c = Content(root, "", True, False)
            c.load()
            self.assertEqual(c.docs["README.md"].anchors, {"a--b", "a--b-1", "-接口", "1️⃣-设计"})

    def test_builder_subdirectory_blocked(self):
        from kb_build import HERE, validate_destination
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "重叠"):
                validate_destination(Path(directory), HERE / "tmp" / "sub", "preview")

    def test_caption_escaping_and_title(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/"a.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0L1 1"/></svg>')
            (root/"README.md").write_text("# Topic\n\n## Topic\n\n![x & y](a.svg)\n\n"
                                          "![one](a.svg)\n\n[![linked](a.svg)](a.svg)\n")
            source = Content(root, "", True, False)
            source.load()
            self.assertFalse(source.errors, source.errors)
            doc = source.docs["README.md"]
            self.assertEqual(doc.title_anchor, "topic")
            self.assertIn("topic-1", doc.anchors)
            self.assertIn("x &amp; y</figcaption>", doc.html_body)
            self.assertEqual(doc.html_body.count("<figcaption>"), 2)
            self.assertIn("图 2", doc.html_body)


if __name__ == "__main__":
    unittest.main()
