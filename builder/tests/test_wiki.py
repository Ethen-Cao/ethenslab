"""Exercise CLI and single-repository publishing with a file-only remote."""

from base64 import b64decode
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "builder"))
import pages


class WikiTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp) / "project"
        self.src = self.root / "kb-source"
        self.src.mkdir(parents=True)
        self.enterContext(patch.object(pages, "ROOT", self.root))
        self.enterContext(patch.dict(os.environ, GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_NOSYSTEM="1",
                                     GIT_CONFIG_GLOBAL=os.devnull))
        shutil.copytree(ROOT / "builder", self.root / "builder", ignore=shutil.ignore_patterns("tests"))
        shutil.copy2(ROOT / "wiki", self.root)
        shutil.copy2(ROOT / ".gitignore", self.root)
        design = self.root / "design"
        design.mkdir()
        (design / "diagrams.json").write_text("[]")
        (design / "diagrams.lock.json").write_text('{"policy":1,"images":{}}')
        self.home = self.src / "README.md"
        self.home.write_text("---\ntitle: Home\npublish: true\n---\n# Home\n\nHello")
        self.out = self.root / "build/pages/ethenslab"
        self.docs = self.root / "docs"

    def cli(self, *args, fails=False):
        result = subprocess.run([self.root / "wiki", *args], cwd=self.root.parent, text=True,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode == 0, not fails, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    def repo(self):
        git = pages.git
        git(self.root, "init", "-q", "-b", "master")
        git(self.root, "config", "user.email", "local@example.invalid")
        git(self.root, "config", "user.name", "Local Tester")
        git(self.root, "add", ".gitignore", "kb-source/README.md")
        git(self.root, "commit", "-qm", "base")
        self.remote = self.root.parent / "remote.git"
        git(self.root, "clone", "--bare", "-q", ".", str(self.remote))
        git(self.root, "remote", "add", "origin", self.remote.as_uri())
        self.enterContext(patch.object(pages, "destination", return_value=self.remote.as_uri()))
        self.base = git(self.root, "rev-parse", "HEAD")

    def publish(self, yes=True):
        version = (self.docs / pages.VERSION).read_text().strip()
        return pages.push_site(version, assume_yes=yes)

    def state(self):
        return (pages.git(self.root, "rev-parse", "HEAD"), pages.git(self.root, "write-tree"),
                pages.git(self.remote, "rev-parse", "HEAD"))

    def private_inputs(self):
        (self.src / "note.md").write_text("---\ntitle: Draft\nstatus: draft\npublish: true\n---\n"
                                          "# Draft\n\n![private](draft.png)")
        (self.src / "draft.png").write_bytes(b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
            "+A8AAQUBAScY42YAAAAASUVORK5CYII="))
        (self.src / "pending.md").write_text("---\ntitle: Pending\npublish: false\n---\n# Pending")
        (self.src / "old.md").write_text("---\ntitle: Old\ndraft: true\npublish: true\n---\n# Old")
        for name in ("kb-source/inbox/input.md", "migration/notes.txt", "tests/ui/report.json"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("local")

    def test_preview_public_and_offline_rehearsal(self):
        self.private_inputs()
        self.cli("check")
        self.cli("build", "--preview")
        self.assertTrue((self.root / "build/preview/note/index.html").is_file())
        self.cli("publish", "--dry-run")
        self.assertFalse(self.docs.exists())
        self.cli("build")
        self.assertFalse((self.root / "build/site/note").exists())
        self.assertFalse((self.docs / "note").exists())
        first = (self.docs / pages.VERSION).read_bytes()
        self.assertEqual(first, (self.out / pages.VERSION).read_bytes())
        self.assertTrue((self.docs / ".nojekyll").is_file())
        self.assertIn(pages.URL, (self.docs / "index.html").read_text())
        docs = json.loads((self.docs / "kb-index.json").read_text())["documents"]
        self.assertEqual([doc["source_path"] for doc in docs], ["README.md"])
        self.home.write_text(self.home.read_text() + " rehearsed")
        self.cli("publish", "--dry-run")
        self.assertNotEqual(first, (self.out / pages.VERSION).read_bytes())
        self.assertEqual(first, (self.docs / pages.VERSION).read_bytes())
        self.assertNotIn("rehearsed", (self.docs / "index.html").read_text())

    def test_build_protects_unmanaged_site_and_last_successful_release(self):
        self.docs.mkdir()
        old = self.docs / "index.html"
        old.write_text("unmanaged")
        self.cli("build", fails=True)
        self.assertEqual(old.read_text(), "unmanaged")
        old.unlink()
        self.cli("build")
        site = old.read_bytes()
        version = (self.docs / pages.VERSION).read_bytes()
        self.home.write_text(self.home.read_text() + "\n\n[broken](absent.md)")
        self.assertIn("absent.md", self.cli("build", fails=True))
        self.assertEqual(old.read_bytes(), site)
        self.assertEqual((self.docs / pages.VERSION).read_bytes(), version)

    def test_invalid_local_index_and_title_stop_publication(self):
        self.home.write_text("---\ntitle: Home\npublish: true\nlocal_index: true\n---\n"
                             "# Home\n\n## 目录索引\n\n- [missing](missing.md)\n")
        self.assertIn("missing.md", self.cli("publish", "--dry-run", fails=True))
        self.assertFalse(self.out.exists())
        self.home.write_text("---\ntitle: Home\npublish: true\n---\n# Other")
        self.assertIn("一级标题", self.cli("check", fails=True))

    def test_publish_checks_branch_and_destination_before_building(self):
        self.repo()
        initial = self.state()
        # The CLI subprocess uses the actual allowlist, not the local test override.
        self.assertIn("origin", self.cli("publish", "--yes", fails=True))
        pages.git(self.root, "branch", "-m", "feature")
        self.assertIn("master", self.cli("publish", "--yes", fails=True))
        self.assertFalse(self.docs.exists())
        self.assertEqual(self.state(), initial)

    def test_push_includes_local_commits_public_inputs_and_site(self):
        self.repo()
        git = pages.git
        git(self.root, "add", "wiki")
        git(self.root, "commit", "-qm", "local tools")
        self.private_inputs()
        (self.src / "public.md").write_text("---\ntitle: Public\npublish: true\n---\n# Public\n\n![x](image.png)")
        (self.src / "image.png").write_bytes((self.src / "draft.png").read_bytes())
        self.cli("build")
        initial = self.state()
        with patch("builtins.input", return_value="n"):
            self.assertIsNone(self.publish(False))
        self.assertEqual(self.state(), initial)
        commit = self.publish()
        self.assertEqual(commit, self.publish())
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), commit)
        self.assertEqual(git(self.remote, "rev-parse", "HEAD"), commit)
        self.assertEqual(git(self.remote, "rev-list", "--count", "HEAD"), "3")
        self.assertEqual(git(self.root, "status", "--porcelain"), "")
        files = set(git(self.remote, "ls-tree", "-r", "--name-only", "HEAD").splitlines())
        self.assertTrue({"wiki", "builder/pages.py", "docs/.nojekyll", "docs/public/index.html",
                         "docs/image.png", "design/.gitignore", "design/diagrams.json"} <= files)
        self.assertEqual({p for p in files if p.startswith("kb-source/")},
                         {"kb-source/.gitignore", "kb-source/README.md", "kb-source/public.md", "kb-source/image.png"})
        self.assertFalse(any(p.startswith(("build/", "tests/ui/", "migration/")) for p in files))
        self.assertEqual(git(self.remote, "show", "HEAD:docs/" + pages.VERSION),
                         (self.docs / pages.VERSION).read_text().strip())

    def test_manual_commit_is_pushed_without_duplicate_release(self):
        self.repo()
        self.private_inputs()
        self.cli("build")
        pages.git(self.root, "add", ".")
        pages.git(self.root, "commit", "-qm", "manual release")
        head = pages.git(self.root, "rev-parse", "HEAD")
        self.assertNotIn("kb-source/note.md", pages.git(self.root, "ls-files").splitlines())
        self.assertEqual(self.publish(), head)
        self.assertEqual(pages.git(self.remote, "rev-parse", "HEAD"), head)

    def test_remote_race_preserves_competing_commit(self):
        self.repo()
        self.cli("build")
        git = pages.git

        def advance(_):
            tree = git(self.remote, "rev-parse", "HEAD^{tree}")
            git(self.remote, "config", "user.email", "other@example.invalid")
            git(self.remote, "config", "user.name", "Other")
            newer = git(self.remote, "commit-tree", tree, "-p", self.base, "-m", "other release")
            git(self.remote, "update-ref", "refs/heads/master", newer)
            return "y"

        with patch("builtins.input", side_effect=advance), self.assertRaises((RuntimeError, ValueError)):
            self.publish(False)
        self.assertEqual(git(self.remote, "log", "-1", "--format=%s"), "other release")

    def test_partial_staging_is_not_overwritten(self):
        self.repo()
        self.home.write_text(self.home.read_text() + " staged")
        pages.git(self.root, "add", "kb-source/README.md")
        self.home.write_text(self.home.read_text() + " unstaged")
        self.cli("build")
        initial = self.state()
        with self.assertRaisesRegex(ValueError, "暂存"):
            self.publish()
        self.assertEqual(self.state(), initial)

    def test_same_path_edited_again_during_confirmation(self):
        self.repo()
        self.home.write_text(self.home.read_text() + " changed")
        self.cli("build")
        initial = self.state()

        def edit(_):
            self.home.write_text(self.home.read_text() + " another change")
            return "y"

        with patch("builtins.input", side_effect=edit), self.assertRaises((ValueError, RuntimeError)):
            self.publish(False)
        self.assertTrue(self.home.read_text().endswith("another change"))
        self.assertEqual(self.state(), initial)

    def test_tracked_article_demoted_to_draft_requires_untracking(self):
        self.repo()
        page = self.src / "public.md"
        page.write_text("---\ntitle: Test\npublish: true\n---\n# Test")
        self.cli("build")
        pages.git(self.root, "add", ".")
        pages.git(self.root, "commit", "-qm", "public")
        page.write_text(page.read_text().replace("publish: true", "publish: false"))
        self.assertIn("public.md", self.cli("build", fails=True))
        self.assertTrue((self.docs / "public/index.html").is_file())
        pages.git(self.root, "rm", "--cached", "--", "kb-source/public.md")
        self.cli("build")
        self.assertTrue(page.is_file())
        self.assertFalse((self.docs / "public").exists())

    def test_discarded_draft_in_unpushed_history_stops_publication(self):
        self.repo()
        self.private_inputs()
        pages.git(self.root, "add", "-f", "kb-source/note.md")
        pages.git(self.root, "commit", "-qm", "accidental draft")
        pages.git(self.root, "rm", "--cached", "--", "kb-source/note.md")
        pages.git(self.root, "commit", "-qm", "remove draft")
        self.cli("build")
        initial = self.state()
        with self.assertRaisesRegex(ValueError, "note.md"):
            self.publish()
        self.assertEqual(self.state(), initial)

    def test_visibility_change_cannot_hide_draft_in_local_history(self):
        self.repo()
        self.home.write_text(self.home.read_text().replace("publish: true", "publish: false"))
        pages.git(self.root, "commit", "-qam", "accidental private change")
        self.home.write_text(self.home.read_text().replace("publish: false", "publish: true"))
        self.cli("build")
        initial = self.state()
        with self.assertRaisesRegex(ValueError, "README.md"):
            self.publish()
        self.assertEqual(self.state(), initial)

    def test_missing_ignore_or_excluded_pages_file_fails_build(self):
        self.repo()
        self.private_inputs()
        ignore = self.root / ".gitignore"
        original = ignore.read_text()
        ignore.write_text(original.replace("/migration/", ""))
        self.assertIn("migration/notes.txt", self.cli("build", fails=True))
        ignore.write_text(original + "\n/docs/.nojekyll\n")
        self.assertIn("docs/.nojekyll", self.cli("build", fails=True))
        self.assertFalse(self.docs.exists())

    def test_deployment_confirmation_and_timeout(self):
        with patch.object(pages, "urlopen", return_value=BytesIO(b"release\n")):
            pages.wait_for_site("release", "commit", timeout=0)
        for result in [BytesIO(b"previous"), OSError("offline")]:
            with patch.object(pages, "urlopen", side_effect=[result]):
                with self.assertRaisesRegex(RuntimeError, "暂未确认上线"):
                    pages.wait_for_site("release", "commit", timeout=0)


if __name__ == "__main__":
    unittest.main()
