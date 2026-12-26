"""CLI boundaries and renderer dispatch, without launching Blender or a browser."""

from contextlib import redirect_stderr
from io import StringIO
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hardware  # noqa: E402


class CommandTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.out = self.work / "review"

    def test_explicit_interpreter_resolves_command_and_preserves_venv_path(self):
        exe = self.work / "bpy-python"
        exe.symlink_to(sys.executable)
        for setting in (exe.name, str(exe)):
            with (
                self.subTest(setting=setting),
                patch.dict(os.environ, PATH=str(self.work), BPY_PYTHON=setting),
            ):
                cmd = hardware.blender_command()
                self.assertEqual(cmd[:2], [str(exe), "-B"])
                self.assertEqual(Path(cmd[2]), ROOT / "scripts/blender_render.py")

    def test_invalid_explicit_interpreter_never_falls_back_to_blender(self):
        (self.work / "blender").symlink_to(sys.executable)
        disabled = self.work / "not-executable"
        disabled.touch(mode=0o600)
        for setting in ("", "missing-python", str(disabled)):
            with (
                self.subTest(setting=setting),
                patch.dict(os.environ, PATH=str(self.work), BPY_PYTHON=setting),
                self.assertRaisesRegex(ValueError, "BPY_PYTHON"),
            ):
                hardware.blender_command()

    def test_render_font_precedence_and_child_only_isolation(self):
        cli, default = self.work / "cli label.ttf", self.work / "default.ttf"
        cli.touch()
        default.touch()
        names = (
            "HOME",
            "USERPROFILE",
            "XDG_CONFIG_HOME",
            "XDG_CACHE_HOME",
            "XDG_DATA_HOME",
            "BLENDER_USER_CONFIG",
            "BLENDER_USER_SCRIPTS",
            "BLENDER_USER_DATAFILES",
        )
        original = dict.fromkeys(names, str(self.work / "original"))
        original.update(HARDWARE_3D_FONT=str(default), BPY_PYTHON=sys.executable)

        def inspect_launch(command, *, check, env, cwd):
            self.assertTrue(check)
            self.assertEqual(command.count("--font"), 1)
            self.assertEqual(Path(command[command.index("--font") + 1]), expected.resolve())
            self.assertNotIn("HARDWARE_3D_FONT", env)
            self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")
            for name in names:
                self.assertTrue(Path(env[name]).is_dir())
                self.assertTrue(Path(env[name]).resolve().is_relative_to(Path(cwd).resolve()))
                self.assertEqual(os.environ[name], original[name])

        for font, expected in ((cli, cli), (None, default)):
            with (
                self.subTest(font=font),
                patch.dict(os.environ, original),
                patch.object(hardware.subprocess, "run", side_effect=inspect_launch) as run,
            ):
                args = SimpleNamespace(font=font, samples=1)
                hardware.render_stills(args, self.out, ["--width", "640", "--height", "360"])
                run.assert_called_once()
                self.assertFalse(Path(run.call_args.kwargs["cwd"]).exists())

    def test_missing_diagram_checker(self):
        with (
            patch.object(hardware, "SIBLING", self.work),
            self.assertRaisesRegex(ValueError, r"cockpit-system-diagram/scripts/check-drawio\.py"),
        ):
            hardware.diagram(self.work, {}, self.out, {})

    def test_diagram_checker_requires_both_valid_status_and_clean_exit(self):
        checker = self.work / "scripts/check-drawio.py"
        checker.parent.mkdir()
        self.out.mkdir()
        (self.work / "system.drawio").touch()
        for body, diagnostic in (
            ("raise SystemExit('fixture error')", "exit 1.*fixture error"),
            ("print('not JSON')", "invalid diagnostic JSON"),
            ("""print('{"ok":1}')""", "invalid diagnostic JSON"),
            ("""print('{"ok":false,"errors":["broken link"]}')""", "broken link"),
            ("""print('{"ok":true}'); raise SystemExit(7)""", "diagnostics"),
        ):
            with (
                self.subTest(body=body),
                patch.object(hardware, "SIBLING", self.work),
                patch.object(hardware.topology, "check_drawio"),
                self.assertRaisesRegex(ValueError, diagnostic),
            ):
                checker.write_text(body, encoding="utf-8")
                hardware.diagram(self.work, {}, self.out, {})

    def assert_usage_error(self, argv, expected):
        err = StringIO()
        with (
            patch.object(sys, "argv", ["hardware.py", *argv]),
            redirect_stderr(err),
            patch.object(hardware, "visual") as render,
            self.assertRaises(SystemExit) as exit_info,
        ):
            hardware.main()
        self.assertEqual(exit_info.exception.code, 2)
        self.assertIn(expected, err.getvalue())
        self.assertFalse(self.out.exists())
        render.assert_not_called()

    def test_build_rejects_single_frame_video_and_misplaced_font(self):
        build = ["build", str(ROOT / "assets/examples/recorder"), "--out", str(self.out)]
        self.assert_usage_error(
            [*build, "--video", "--fps", "1", "--seconds", "1"], "at least two frames"
        )
        for flags in ([], ["--images", "web"]):
            with self.subTest(flags=flags):
                self.assert_usage_error(
                    [*build, *flags, "--font", "label.ttf"], "--font requires --images blender"
                )

    def test_strict_audit_and_package_require_source_project(self):
        for args in (["audit", "."], ["package", ".", "--out", str(self.out)]):
            with self.subTest(command=args[0]):
                self.assert_usage_error([*args, "--strict"], "--strict requires --project")


if __name__ == "__main__":
    unittest.main()
