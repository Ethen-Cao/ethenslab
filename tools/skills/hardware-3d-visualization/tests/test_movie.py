"""Motion settings, verified-scene handoff and post-encode checks without browser dependencies."""

from base64 import b64encode
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import audit  # noqa: E402
import hardware  # noqa: E402
import movie  # noqa: E402
import privacy  # noqa: E402
import project  # noqa: E402
import quality  # noqa: E402


class MovieTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.work / "source"
        self.out = self.work / "delivery"

    def cli(self, *args):
        with (
            patch.object(sys, "argv", ["hardware.py", *map(str, args)]),
            redirect_stdout(StringIO()) as output,
        ):
            hardware.main()
        return json.loads(output.getvalue())

    def test_shared_options_and_explicit_overrides(self):
        for args, expected in (
            (["build", "."], (1280, 720, 30, 18)),
            (["build", ".", "--video"], (1920, 1080, 30, 18)),
            (["video", ".", "--video-quality", "premium"], (3840, 2160, 60, 18)),
            (
                ["video", ".", "--width", 640, "--height", 360, "--fps", 12, "--seconds", 2],
                (640, 360, 12, 2),
            ),
        ):
            with self.subTest(args=args), patch.object(hardware, "execute", return_value={}) as call:
                self.cli(*args, "--out", self.out)
                actual = call.call_args.args[0]
                self.assertEqual((actual.width, actual.height, actual.fps, actual.seconds), expected)

    def test_invalid_options_and_path_overlap_do_not_start_encoder(self):
        with patch.object(movie, "render") as render, redirect_stderr(StringIO()):
            for args in (
                ["build", ".", "--out", self.out, "--gpu"],
                ["video", ".", "--out", self.out, "--resume"],
                ["video", ".", "--probe", self.out, "--cache", self.work / "cache"],
                ["video", ".", "--out", self.out, "--width", 641],
            ):
                with self.subTest(args=args), self.assertRaises(SystemExit):
                    self.cli(*args)
            self.source.mkdir()
            with self.assertRaisesRegex(ValueError, "outside"):
                self.cli("video", self.source, "--out", self.source / "new")
            for cache in (self.out, self.out / "parts", self.source, self.work):
                with self.subTest(cache=cache), self.assertRaisesRegex(ValueError, "separate"):
                    self.cli("video", self.source, "--out", self.out, "--cache", cache)
            render.assert_not_called()
            self.assertFalse(self.out.exists())

    def test_standalone_reuses_only_verified_scene_and_preserves_restrictions(self):
        self.cli("build", ROOT / "assets/examples/recorder", "--out", self.source)
        old = audit.verify(self.source)
        old.update(toolVersion="2.3", distribution="local-only")
        project.save(self.source / "manifest.json", old)
        cache = self.work / "segments"
        cache.mkdir()

        def capture(command, **kwargs):
            self.assertTrue(kwargs["check"])
            target = command[command.index("--out") + 1]
            if target.name == "viewer.html":
                glb = (target.parent / "product.glb").read_bytes()
                payload = json.dumps({"glb": b64encode(glb).decode()}).encode()
                target.write_bytes(privacy.MODEL + payload + b"</script>")
            else:
                self.assertEqual(target.name, "demo.mp4")
                self.assertEqual(command[command.index("--cache") + 1], cache.resolve())
                self.assertIn("--resume", command)
                self.assertIn("--gpu", command)
                self.assertEqual(command[command.index("--quality") + 1], "premium")
                target.write_bytes(b"video fixture")

        with (
            patch.object(movie.subprocess, "run", side_effect=capture),
            patch.object(movie.subprocess, "check_output", return_value="ffmpeg version 1"),
            patch.object(audit, "video", return_value={"nb_read_frames": "1080"}),
        ):
            self.cli(
                "video",
                self.source,
                "--out",
                self.out,
                "--cache",
                cache,
                "--resume",
                "--video-quality",
                "premium",
                "--gpu",
            )
        new = audit.verify(self.out, old["inputs"])
        self.assertEqual(new["toolVersion"], hardware.VERSION)
        self.assertEqual(new["sourceToolVersion"], "2.3")
        for name in movie.BASE_FILES:
            self.assertEqual(old["outputs"][name], new["outputs"][name])
        self.assertEqual(audit.verify(self.source), old)
        with self.assertRaisesRegex(ValueError, "Local-only"):
            privacy.bundle(self.out, new["outputs"], self.work / "share.zip", offline=True)
        (self.source / "scene.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "stale"):
            self.cli("video", self.source, "--probe", self.work / "proof")

    def test_rec709_and_frame_count(self):
        stream = dict(
            width=3840,
            height=2160,
            codec_name="h264",
            pix_fmt="yuv420p",
            avg_frame_rate="60/1",
            time_base="1/60000",
            nb_read_frames="1080",
            color_space="bt709",
            color_transfer="bt709",
            color_primaries="bt709",
        )
        frames = [{"pts": i * 1000} for i in range(1080)]
        for change in ({}, {"color_space": "unknown"}, {"nb_read_frames": "1079"}):
            payload = json.dumps({"streams": [{**stream, **change}], "frames": frames})
            with (
                self.subTest(change=change),
                patch.object(audit.subprocess, "check_output", return_value=payload),
            ):
                if change:
                    with self.assertRaises(ValueError):
                        audit.video(self.out, 3840, 2160, 60, 18)
                else:
                    self.assertEqual(audit.video(self.out, 3840, 2160, 60, 18), stream)
        for pts in [119000, 120001, None]:
            frames[120] = {"pts": pts}
            payload = json.dumps({"streams": [stream], "frames": frames})
            with (
                self.subTest(pts=pts),
                patch.object(audit.subprocess, "check_output", return_value=payload),
                self.assertRaisesRegex(ValueError, "presentation timestamps"),
            ):
                audit.video(self.out, 3840, 2160, 60, 18)

    def test_hold_window_preserves_older_footage(self):
        frames = [bytes([90])] * 181
        frames[120] = bytes([100])
        self.assertGreater(quality.motion(iter(frames), len(frames))["holdMaxMAE"], 0)
        self.assertEqual(quality.motion(iter(frames), len(frames), orbit=True)["holdMaxMAE"], 0)
        frames[142] = bytes([100])
        self.assertGreater(quality.motion(iter(frames), len(frames), orbit=True)["holdMaxMAE"], 0)
