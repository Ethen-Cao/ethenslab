"""Public Markdown export must never merge with a draft or a previous tree."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

COMMAND = Path(__file__).resolve().parents[1] / "export_reader.py"
sys.path.insert(0, str(COMMAND.parent))
from diagrams import PLANTUML, Diagram
from export_reader import load_public

JAR = Path(os.environ.get("KB_PLANTUML_JAR", PLANTUML))
SEQUENCE = "@startuml\n!theme plain\nAlice -> Bob: Request\n@enduml\n"


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file()}


class ReaderExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "kb-source"
        self.dest = self.src.parent / "build" / "reader"
        self.add("README.md", "# Guide\n\n## 其他内容\nPUBLIC-TEXT\n\n"
                 "## 目录索引  \n- [PRIVATE](draft.md) （草稿）\n",
                 "local_index: true\n")

    def add(self, rel, body, meta=""):
        path = self.src / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\npublish: true\n{meta}---\n\n{body}\n", encoding="utf-8")

    def run_cli(self, fail=False):
        result = subprocess.run([sys.executable, "-B", str(COMMAND), "--src", str(self.src)],
                                text=True, capture_output=True, timeout=30)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode, int(fail), result.stderr)

    def test_public_only_and_rebuild(self):
        self.add("draft.md", "PRIVATE", "status: draft\n")
        self.add("pending.md", "PRIVATE", "draft: true\n")
        self.add("inbox/note.md", "PRIVATE")
        self.add("AGENTS.md", "PRIVATE")
        self.add("section/README.md", "# Topic\n\n## 目录索引\n- [PRIVATE](a%20file.md)\n",
                 "local_index: true\n")
        self.add("section/a file.md", "# A [1]\n\n[File](data.txt)",
                 "attachments: [data.txt, PRIVATE.txt]\n")
        (self.src / "section/data.txt").write_text("payload")
        (self.src / "section/PRIVATE.txt").write_text("PRIVATE")
        (self.src / "unpublished.md").write_text("---\npublish: false\n---\nPRIVATE")
        original = files(self.src)
        self.run_cli()
        self.assertEqual(files(self.src), original)
        result = files(self.dest)
        self.assertEqual(set(result), {".kb-output", "README.md", "section/README.md",
                                        "section/a file.md", "section/data.txt"})
        self.assertIn(b"PUBLIC-TEXT", result["README.md"])
        self.assertIn(b"(section/README.md)", result["README.md"])
        self.assertIn(b"(a%20file.md)", result["section/README.md"])
        self.assertNotIn(b"PRIVATE", b"".join(result.values()))
        for guide in ("README.md", "section/README.md"):
            self.assertIn(b"local_index: true", result[guide])
            self.assertEqual(result[guide].decode().count("## 目录索引"), 1)
        web, _ = load_public(self.dest)
        self.assertFalse(web.docs["section/a file.md"].backlinks)
        self.assertNotIn("目录索引", web.docs["section/README.md"].html_body)
        offline, _ = load_public(self.dest, keep_indexes=True)
        self.assertEqual(offline.docs["section/README.md"].outgoing, {"section/a file.md"})
        self.run_cli()
        self.assertEqual(result, files(self.dest))
        self.add("section/a file.md", "PRIVATE", "draft: true\n")
        self.run_cli()
        self.assertNotIn("section/data.txt", files(self.dest))
        self.assertNotIn("section/a file.md", files(self.dest))
        empty = (self.dest / "section/README.md").read_text()
        self.assertNotIn("目录索引", empty)
        self.assertNotIn("local_index", empty)

    @unittest.skipUnless(JAR.is_file() and shutil.which("java"), "Requires Java and local PlantUML")
    def test_plantuml_export_preserves_code_and_source(self):
        fence = f"~~~plantuml\n{SEQUENCE}~~~"
        code = "~~~text\nexample only\n~~~"
        self.add("section/page.md", f"# Page\n\n## Request\n{fence}\n{code}\n\n"
                 f"## Reply\n{fence.replace('Request', 'Reply')}\n\n"
                 "> " + fence.replace("\n", "\n> ") + "\n\nAfter")
        self.add("draft.md", "~~~plantuml\nPRIVATE\n~~~", "draft: true\n")
        before = files(self.src)
        self.run_cli()
        self.assertEqual(files(self.src), before)
        result = files(self.dest)
        body = result["section/page.md"].decode()
        self.assertEqual(body.count("(../assets/diagrams/plantuml-"), 3)
        self.assertIn("> ![", body)
        self.assertIn(code, body)
        self.assertIn("After", body)
        self.assertNotIn("~~~plantuml", body)
        self.assertNotIn("PRIVATE", body)
        images = [key for key in result if key.endswith(".svg")]
        self.assertEqual(len(images), 2)
        self.assertTrue(all(b"<svg" in result[key] for key in images))
        web, _ = load_public(self.dest)
        self.assertEqual(web.attachments, set(images))
        self.assertFalse(web.diagrams)

    def test_diagram_cannot_replace_attachment(self):
        path = Diagram.from_fence("plantuml", SEQUENCE, "page.md").path
        target = self.src / path
        target.parent.mkdir(parents=True)
        target.write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>')
        self.add("page.md", f"![original]({path})")
        self.run_cli()
        previous = files(self.dest)
        self.add("page.md", f"![original]({path})\n\n~~~plantuml\n{SEQUENCE}~~~")
        self.run_cli(fail=True)
        self.assertEqual(files(self.dest), previous)

    def test_unmanaged_output_is_protected(self):
        self.dest.mkdir(parents=True)
        (self.dest / "keep.txt").write_text("mine")
        self.run_cli(fail=True)
        self.assertEqual(files(self.dest), {"keep.txt": b"mine"})
        (self.dest / ".kb-output").write_text("preview")
        self.run_cli(fail=True)
        self.assertEqual((self.dest / "keep.txt").read_text(), "mine")

    def test_output_parent_symlink_is_rejected(self):
        elsewhere = self.src.parent / "elsewhere"
        elsewhere.mkdir()
        self.dest.parent.symlink_to(elsewhere, target_is_directory=True)
        self.run_cli(fail=True)
        self.assertFalse((elsewhere / "reader").exists())

    def test_hidden_guide_promotes_only_its_public_children(self):
        self.add("section/README.md", "# PRIVATE", "draft: true\n")
        self.add("section/item.md", "# Public")
        self.run_cli()
        result = files(self.dest)
        self.assertIn(b"(section/item.md)", result["README.md"])
        self.assertNotIn("section/README.md", result)
        self.assertNotIn(b"PRIVATE", b"".join(result.values()))

    def test_ambiguous_index_rejected_before_replacement(self):
        self.run_cli()
        first = files(self.dest)
        listing = "## 目录索引\n- [PRIVATE](draft.md)\n\n"
        for body in [listing + "## 其他内容\n正文", listing + "### 本地笔记\n正文",
                     listing + "额外段落", listing * 2, "# 无索引", listing]:
            self.add("README.md", body, "" if body == listing else "local_index: true\n")
            self.run_cli(fail=True)
            self.assertEqual(first, files(self.dest))

    def test_failed_export_keeps_previous_output(self):
        self.add("item.md", "# Published")
        self.run_cli()
        first = files(self.dest)
        (self.src / "notes.txt").write_text("PRIVATE")
        for text in ["[Note](notes.txt)", "[Missing](missing.md)"]:
            self.add("item.md", text)
            self.run_cli(fail=True)
            self.assertEqual(first, files(self.dest))


if __name__ == "__main__":
    unittest.main()
