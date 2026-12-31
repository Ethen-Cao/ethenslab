"""Local storage and trial lifecycle. Never initialize the checkout's own workspace."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hardware  # noqa: E402
import project  # noqa: E402
import trials  # noqa: E402
import workspace  # noqa: E402


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home = temp / "local"
        self.default = temp / "checkout"
        self.enterContext(patch.multiple(workspace, HOME=self.home, DEFAULT=self.default))
        self.enterContext(patch.dict(os.environ, HARDWARE_3D_HOME=str(self.home)))
        self.root = self.home / "projects/box/src"

    def cli(self, *args):
        with (
            patch.object(sys, "argv", ["hardware.py", *map(str, args)]),
            redirect_stdout(StringIO()) as result,
        ):
            hardware.main()
        return json.loads(result.getvalue())

    def test_describe_and_dry_run_do_not_create_or_migrate(self):
        self.assertEqual(self.cli("workspace")["cad"], str(self.home / "env/cad"))
        self.assertTrue(self.cli("clean")["dryRun"])
        self.assertFalse(self.home.exists())
        old = self.home / "legacy"
        old.mkdir(parents=True)
        (old / "scene.json").write_text("example")
        for _ in range(2):
            self.cli("workspace", "--init")
        self.assertEqual({p.name for p in self.home.iterdir()}, {*workspace.AREAS, "legacy"})
        self.assertEqual((old / "scene.json").read_text(), "example")

    def test_prefer_installed_env_preserving_venv_symlinks(self):
        for path in (
            self.default / "cad",
            self.default / "env/cad",
            self.home / "cad",
            self.home / "env/cad",
        ):
            (path / "bin").mkdir(parents=True, exist_ok=True)
            (path / "bin/python").symlink_to(sys.executable)
            self.assertEqual(workspace.environment("cad"), path)
        (self.home / "blender/bin").mkdir(parents=True)
        (self.home / "blender/bin/python").symlink_to(sys.executable)
        (self.home / "env/blender").mkdir()
        self.assertEqual(workspace.environment("blender"), self.home / "blender")

    @unittest.skipUnless(shutil.which("node"), "optional Node runtime")
    def test_web_lookup_agrees_with_node_for_relative_home(self):
        for name in ("web", "env/web"):
            path = self.home / name
            (path / "node_modules").mkdir(parents=True)
            self.assertEqual(workspace.environment("web"), path)
            script = (ROOT / "viewer/workspace.mjs").as_uri()
            result = subprocess.check_output(
                [
                    "node",
                    "--input-type=module",
                    "-e",
                    f"import {{webModules}} from '{script}';console.log(webModules)",
                ],
                cwd=self.home.parent,
                env={**os.environ, "HARDWARE_3D_HOME": self.home.name},
                text=True,
            )
            self.assertEqual(Path(result.strip()), path / "node_modules")

    def test_legacy_source_and_nested_output(self):
        legacy = self.home / "original"
        legacy.mkdir(parents=True)
        self.assertEqual(workspace.source(legacy), legacy)
        src = self.home / "projects/box/bare/src"
        src.mkdir(parents=True)
        self.assertEqual(workspace.destination(src, False), src.parent / "final")

    def test_symlinked_ancestor_preserves_nested_project_output(self):
        self.default.mkdir()
        alias = self.home.parent / "alias"
        alias.symlink_to(self.default, target_is_directory=True)
        projects = alias / "ws/projects"
        src = projects / "box/rev2/src"
        shutil.copytree(ROOT / "assets/examples/recorder", src)
        with patch.object(workspace, "HOME", projects.parent):
            result = self.cli("build", src)
            self.assertEqual(Path(result["out"]).resolve(), (src.parent / "final").resolve())
            self.assertTrue((src.parent / "final/manifest.json").is_file())
            self.assertFalse((projects / "rev2/final").exists())
            direct = projects / "src"
            direct.mkdir()
            out = workspace.destination(workspace.source(direct), False)
            self.assertEqual(out.resolve(), (projects / "projects/final").resolve())

    def test_final_rejects_symlinked_home_and_projects(self):
        self.home.mkdir()
        alias = self.home.parent / "alias"
        alias.symlink_to(self.home, target_is_directory=True)
        with patch.object(workspace, "HOME", alias), self.assertRaisesRegex(ValueError, "symlink"):
            workspace.destination(self.root, False)
        self.default.mkdir()
        (self.home / "projects").symlink_to(self.default, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            workspace.destination(self.root, False)

    def trial(self, root=None):
        out = workspace.destination(root or self.root, True)
        out.mkdir()
        for name in ("product.glb", "system.drawio", "scene.json"):
            (out / name).write_text("fixture")
        project.save(
            out / "manifest.json",
            {
                "status": "complete",
                "privacy": {"status": "passed"},
                "outputs": hardware.audit.inventory(out),
            },
        )
        workspace.seal(out, root or self.root)
        return out

    def test_build_preview_final_and_cleanup_are_project_scoped(self):
        shutil.copytree(ROOT / "assets/examples/recorder", self.root)
        self.cli("workspace", "--init")
        other = self.trial(self.home / "projects/other/src")
        protected = [
            self.home / name for name in ("env", "connectors", "projects", "archive", "cache", "scratch")
        ]
        for path in protected:
            (path / "untouched.step").write_bytes(b"original")
        result = self.cli("build", "box", "--trial")
        build = Path(result["out"])
        before = self.cli("clean", "--project", self.root)
        self.assertTrue(before["dryRun"])
        self.assertEqual(len(before["trials"]), 1)
        self.assertGreater(before["bytes"], 0)
        self.assertTrue(build.is_dir())
        final = self.cli("build", self.root, "--clean")
        self.assertEqual(final["cleanup"]["trials"], before["trials"])
        self.assertFalse(build.parent.exists())
        self.assertTrue(other.exists())
        self.assertEqual(Path(final["out"]), self.root.parent / "final")
        hardware.audit.verify(Path(final["out"]))
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.cli("build", self.root)
        self.assertEqual(len(self.cli("clean", "--apply")["trials"]), 1)
        self.assertEqual(self.cli("clean", "--apply")["trials"], [])
        for path in protected:
            self.assertEqual((path / "untouched.step").read_bytes(), b"original")

    def test_failed_build_does_not_authorize_cleanup(self):
        shutil.copytree(ROOT / "assets/examples/recorder", self.root)
        previous = self.trial()
        with patch.object(hardware.audit, "verify", side_effect=ValueError("bad audit")):
            for mode in ("--trial", "--clean"):
                with self.assertRaisesRegex(ValueError, "bad audit"):
                    self.cli("build", self.root, mode)
        self.assertTrue(previous.exists())
        report = self.cli("clean", "--dry-run")
        self.assertEqual(len(report["trials"]), 1)
        self.assertEqual(len(report["skipped"]), 1)

    def test_modified_missing_extra_linked_or_renamed_artifacts_are_protected(self):
        self.cli("workspace", "--init")
        scratch = self.home / "scratch"
        (self.trial() / "product.glb").write_text("edited")
        (self.trial() / "manifest.json").write_text("{}")
        (self.trial() / "notes.md").touch()
        (self.trial() / "scene.json").unlink()
        unsafe = self.trial() / "scene.json"
        unsafe.unlink()
        unsafe.symlink_to(self.home / "projects")
        os.link(self.trial() / "product.glb", self.home / "copy.glb")
        (self.trial().parent / "receipt.json").write_text("oops")
        self.trial().parent.rename(scratch / ("trial-" + "a" * 32))
        (scratch / ("trial-" + "b" * 32)).symlink_to(self.home / "archive")
        names = set(scratch.rglob("*"))
        report = self.cli("clean", "--apply")
        self.assertEqual(len(report["skipped"]), 9)
        self.assertEqual(report["trials"], [])
        self.assertEqual(names, set(scratch.rglob("*")))

    def test_clean_refuses_symlink_root_and_preserves_later_trials(self):
        other = self.trial()
        self.assertFalse(trials.clean(apply=True, before=1)["trials"])
        self.assertTrue(other.exists())
        scratch = self.home / "scratch"
        scratch.rename(self.home / "outside")
        scratch.symlink_to(self.home / "outside")
        for call in (["clean", "--apply"], ["workspace", "--init"]):
            with self.assertRaisesRegex(ValueError, "symlink"):
                self.cli(*call)
        self.assertTrue((self.home / "outside" / other.parent.name / "build").exists())

    def test_cleanup_requires_full_flag_and_skips_busy_trials(self):
        out = self.trial()
        for args in (["clean", "--a"], ["build", "box", "--cl"], ["build", "box", "--clean", "--trial"]):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as err:
                self.cli(*args)
            self.assertEqual(err.exception.code, 2)
        with trials.reading(out):
            self.assertIn("in use", self.cli("clean", "--apply")["skipped"][0]["reason"])
        self.assertTrue(out.exists())
        self.assertEqual(len(self.cli("clean", "--apply")["trials"]), 1)

    def test_cleanup_failure_does_not_hide_successful_build(self):
        shutil.copytree(ROOT / "assets/examples/recorder", self.root)
        (self.home / "scratch").symlink_to(self.home / "projects")
        final = self.cli("build", self.root, "--clean")
        self.assertTrue(final["cleanup"]["errors"])
        hardware.audit.verify(Path(final["out"]))

    def test_unlink_failure_distinguished_from_skipped(self):
        out = self.trial()
        with patch.object(trials.os, "unlink", side_effect=PermissionError("denied")):
            report = trials.clean(apply=True)
        self.assertTrue(out.exists())
        self.assertEqual(report["skipped"], [])
        self.assertEqual(report["trials"], [])
        self.assertIn("interrupted", report["errors"][0]["reason"])
