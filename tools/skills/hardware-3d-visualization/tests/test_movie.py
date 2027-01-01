"""Motion settings, verified-scene handoff and post-encode checks without browser dependencies."""

from base64 import b64encode
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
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
            (["build", ".", "--video", "--video-preset", "assembly"], (1920, 1080, 30, 24)),
            (["video", ".", "--video-preset", "cinematic"], (1920, 1080, 30, 30)),
            (["build", ".", "--video", "--video-preset", "arc"], (1920, 1080, 30, 12)),
            (["video", ".", "--video-preset", "exploded-orbit"], (1920, 1080, 30, 24)),
            (["video", ".", "--video-preset", "arc", "--seconds", 18], (1920, 1080, 30, 18)),
            (["video", ".", "--video-preset", "cinematic", "--seconds", 10], (1920, 1080, 30, 10)),
            (
                ["video", ".", "--width", 640, "--height", 360, "--fps", 12, "--seconds", 2],
                (640, 360, 12, 2),
            ),
        ):
            with self.subTest(args=args), patch.object(hardware, "execute", return_value={}) as call:
                self.cli(*args, "--out", self.out)
                actual = call.call_args.args[0]
                self.assertEqual((actual.width, actual.height, actual.fps, actual.seconds), expected)
                if "--video-preset" not in args:
                    self.assertEqual(actual.video_preset, "orbit360")

    def test_probe_and_movie_use_identical_camera_settings(self):
        for preset in movie.PRESET_SECONDS:
            with self.subTest(preset=preset), patch.object(hardware, "execute", return_value={}) as call:
                self.cli("video", ".", "--probe", self.out, "--video-preset", preset)
                args = call.call_args.args[0]
                report = {}
                with patch.object(movie.subprocess, "run") as run:
                    movie.render(args, self.work, report, probe=self.out)
                command = run.call_args.args[0]
                self.assertEqual(command[command.index("--preset") + 1], preset)
                self.assertEqual(command[command.index("--seconds") + 1], str(args.seconds))
                self.assertEqual(report["motion"]["preset"], preset)
                self.assertEqual(report["motion"]["seconds"], args.seconds)

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_cli_and_browser_presets_have_the_same_durations(self):
        program = """
            import {duration} from './viewer/motion.mjs';
            import {stories} from './viewer/story.mjs';
            const presets = {orbit360:duration};
            for (const [name,story] of Object.entries(stories)) presets[name]=story.seconds;
            console.log(JSON.stringify(presets));
        """
        presets = subprocess.check_output(
            ["node", "--input-type=module", "-"], input=program, text=True, cwd=ROOT
        )
        self.assertEqual(json.loads(presets), movie.PRESET_SECONDS)

    def test_invalid_options_and_path_overlap_do_not_start_encoder(self):
        with patch.object(movie, "render") as render, redirect_stderr(StringIO()):
            for args in (
                ["build", ".", "--out", self.out, "--gpu"],
                ["build", ".", "--out", self.out, "--video-preset", "cinematic"],
                ["video", ".", "--out", self.out, "--video-preset", "unknown"],
                ["video", ".", "--out", self.out, "--video-preset", "assembly", "--seconds", "0"],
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
                self.assertEqual(command[command.index("--preset") + 1], "cinematic")
                self.assertEqual(command[command.index("--seconds") + 1], "30")
                self.assertEqual(command[command.index("--quality") + 1], "premium")
                target.write_bytes(b"video fixture")

        with (
            patch.object(movie.subprocess, "run", side_effect=capture),
            patch.object(movie.subprocess, "check_output", return_value="ffmpeg version 1"),
            patch.object(audit, "video", return_value={"nb_read_frames": "1800"}),
        ):
            self.cli(
                "video",
                self.source,
                "--out",
                self.out,
                "--cache",
                cache,
                "--resume",
                "--video-preset",
                "cinematic",
                "--video-quality",
                "premium",
                "--gpu",
            )
        new = audit.verify(self.out, old["inputs"])
        self.assertEqual(new["toolVersion"], hardware.VERSION)
        self.assertEqual(new["sourceToolVersion"], "2.3")
        self.assertEqual(new["motion"]["preset"], "cinematic")
        self.assertEqual(new["motion"]["seconds"], 30)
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

    def test_planned_cut_does_not_hide_a_flash_inside_a_shot(self):
        frames = [bytes([i]) for i in (50, 51, 99, 75, 74)]
        stats = quality.motion(frames, len(frames), continuous=True, cuts={2: ["ports", "rear"]})
        self.assertEqual(stats["maxBrightnessStep"], 48)
        self.assertEqual(stats["maxWithinShotStep"], 24)
        self.assertEqual(stats["cuts"][0]["frame"], 2)
        self.assertEqual(stats["cuts"][0]["brightnessStep"], 48)
        self.assertEqual(quality.editorial_cuts(self.out, {"motion": {"preset": "cinematic"}}), {})

    def test_shot_boundaries_are_checked_even_when_mean_brightness_matches(self):
        size = quality.W * quality.H // 2
        front = bytes([50]) * size + bytes([80]) * size
        rear = bytes([80]) * size + bytes([50]) * size
        manifest = {"motion": {"preset": "cinematic"}, "video": {"nb_read_frames": "9"}, "outputs": {}}
        for change, reason in [(rear, "abrupt frame"), (bytes([95]) * (2 * size), "exposure")]:
            frames = [front] * 3 + [change] * 3 + [front] * 3
            with (
                self.subTest(reason=reason),
                patch.object(audit, "verify", return_value=manifest),
                patch.object(quality, "decode", return_value=iter(frames)),
                patch.object(
                    quality, "editorial_cuts", return_value={3: ["ports", "rear"], 6: ["rear", "hero"]}
                ),
            ):
                report = quality.evaluate(self.out)
                self.assertEqual(report["review"], [f"inspect {reason} changes"])
                stats = report["video"]
                self.assertEqual(stats["maxWithinShotStep"], 0)
                self.assertEqual(stats["maxBrightnessStep"], 0 if change is rear else 30)
                self.assertEqual(stats["maxSampledMAEFrame"], 3)
                self.assertAlmostEqual(stats["cuts"][0]["sampledMAE"], 30, delta=0.01)
                self.assertEqual([j["frame"] for j in stats["jumps"]], [3, 6])

    def test_steady_motion_and_sparse_preview_do_not_trigger_jump(self):
        frames = [bytes([x, 255 - x]) for x in range(0, 200, 20)]
        stats = quality.motion(frames, len(frames), continuous=True)
        self.assertEqual(stats["maxSampledMAE"], 20)
        self.assertEqual(stats["jumps"], [])
        # Only three steps of each short dissolve survive in a 4 fps preview.
        ramp = [50] * 40 + [56, 76] + [82] * 18
        frames = [bytes([x]) for x in ramp + ramp[::-1]]
        manifest = {
            "motion": {"preset": "cinematic", "fps": 4, "seconds": 30},
            "video": {"nb_read_frames": str(len(frames))},
            "outputs": {},
        }
        with (
            patch.object(audit, "verify", return_value=manifest),
            patch.object(quality, "decode", return_value=iter(frames)),
        ):
            self.assertEqual(quality.evaluate(self.out)["review"], [])

    def test_moving_shots_skip_pause_but_keep_loop_and_exposure_review(self):
        def inspect(preset, frames):
            manifest = {
                "motion": {"preset": preset},
                "video": {"nb_read_frames": len(frames)},
                "outputs": {},
            }
            with (
                patch.object(audit, "verify", return_value=manifest),
                patch.object(quality, "decode", return_value=iter(frames)),
            ):
                return quality.evaluate(self.out)

        frames = [bytes([i if i <= 50 else 100 - i]) for i in range(101)]
        for preset in movie.STORY_SECONDS:
            with self.subTest(preset=preset):
                result = inspect(preset, frames)
                self.assertEqual(result["video"]["holdPairs"], 0)
                self.assertEqual(result["review"], [])
                self.assertEqual(
                    inspect(preset, [*frames, bytes([40])])["review"],
                    ["inspect first/last frame", "inspect exposure changes"],
                )
        self.assertEqual(inspect("orbit360", frames[:2])["review"], ["inspect reading pause"])


class ScreenMotionTests(unittest.TestCase):
    part = dict(group="tray", bounds=[[-1, -1, -1], [1, 1, 1]])

    @staticmethod
    def story(pan, travel=None):
        # Orthographic field of 200 x 100 mm at 10 fps.
        frames = [
            dict(
                eye=[x, -100, 0],
                target=[x, 0, 0],
                fov=45,
                orthoHeight=100,
                shot="drawer",
                detail=True,
                shifts={"tray": [travel[i] if travel else 0, 0, 0]},
            )
            for i, x in enumerate(pan)
        ]
        return dict(width=2000, height=1000, preset="cinematic", seconds=30, fps=10, frames=frames)

    def test_projection_blends_depth_and_discards_points_outside_view(self):
        view = dict(eye=[0, -10, 0], target=[0, 0, 0], fov=90)
        for options, span in (({}, 10), ({"perspectiveWeight": 0.5}, 15), ({"orthoHeight": 20}, 20)):
            project_point = quality._projector(dict(view, **options), 2)
            x, y = project_point((2, -5, 1))
            self.assertAlmostEqual(x, 1 / span)
            self.assertAlmostEqual(y, 0.5 / span)
            for point in ((0, -11, 0), (22, 0, 0), (0, 0, -11)):
                self.assertIsNone(project_point(point))

    def test_subject_motion_and_tracking_are_separate(self):
        move, still = [0, 20, 40], [0, 0, 0]
        for camera, subject, expected in ((still, move, (0, 1)), (move, move, (1, 0))):
            result = quality.screen_motion(self.story(camera, subject), [self.part])
            peaks = result["peaks"]
            self.assertEqual((peaks["cameraSpeed"]["value"], peaks["screenSpeed"]["value"]), expected)
            self.assertEqual(result["alerts"], [])
        fast = self.story(move)
        result = quality.screen_motion(fast, [self.part])
        self.assertEqual(result["alerts"][0]["cameraSpeed"], 1)
        self.assertEqual(result["peaks"]["cameraAcceleration"]["value"], 0)
        self.assertEqual(quality.screen_motion(dict(fast, seconds=15), [self.part])["alerts"], [])
        portrait = dict(self.story([0, 4, 8]), width=1000, height=2000)
        result = quality.screen_motion(portrait, [self.part])
        self.assertEqual(result["peaks"]["cameraSpeed"]["value"], 0.8)
        self.assertEqual(result["alerts"], [])

    def test_one_peripheral_outlier_does_not_define_the_motion_of_the_scene(self):
        story = self.story([0, 0, 0])
        story["frames"][1]["orthoHeight"] = 50
        edge = dict(group="tray", bounds=[[39, -1, -1], [41, 1, 1]])
        self.assertTrue(quality.screen_motion(story, [edge])["alerts"])
        result = quality.screen_motion(story, [self.part] * 9 + [edge])
        self.assertEqual(result["peaks"]["cameraAcceleration"]["value"], 0)
        self.assertEqual(result["alerts"], [])

    def test_ignored_dissolves_and_incomplete_tracks(self):
        story = self.story([0, 0, 0, 40, 70, 70, 70])
        story["frames"][3]["dissolve"] = dict(weight=0.4)
        result = quality.screen_motion(story, [self.part])
        self.assertEqual(result["sampledFrames"], 2)
        self.assertEqual(result["alerts"], [])
        # The sampling interval can exceed the whole dissolve.
        sparse = dict(self.story([0, 0, 40]), fps=1)
        sparse["frames"][-1]["shot"] = "rear"
        self.assertEqual(quality.screen_motion(sparse, [self.part])["sampledFrames"], 0)
        for story in (self.story([0, 150, 0]), self.story([0, 20, 40], [0, 0, -100])):
            result = quality.screen_motion(story, [self.part])
            self.assertEqual(result["sampledFrames"], 0)
            self.assertEqual(result["peaks"], {})

    def test_direction_reversal_across_labels_triggers_review_even_on_flat_video(self):
        story = self.story([0, 5, 0])
        story["frames"][1]["shot"] = "core"
        manifest = dict(motion=story, video={"nb_read_frames": 3}, outputs={})
        with (
            TemporaryDirectory() as tmp,
            patch.object(audit, "verify", return_value=manifest),
            patch.object(quality, "_verified_story", return_value=story),
            patch.object(quality, "decode", return_value=[b"x"] * 3),
        ):
            project.save(Path(tmp) / "scene.json", {"parts": [self.part]})
            report = quality.evaluate(Path(tmp))
        self.assertEqual(report["review"], ["inspect camera motion"])
        stats = report["video"]["screenMotion"]
        self.assertEqual(stats["peaks"]["cameraAcceleration"], dict(value=5, frame=1, shot="core"))
        self.assertEqual(stats["alerts"][0]["screenSpeed"], 0.25)

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_replay_only_a_matching_plan_for_all_story_presets(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        group = dict(id="tray", bounds=[[-20, -15, -5], [20, 15, 5]], offset=[0, 0, 0], interval=[0, 1])
        cover = dict(group, id="lid", bounds=[[-20, -15, 5], [20, 15, 7]], offset=[0, 0, 22])
        # An off-axis part remains trackable when the camera orbits the closed product.
        part = dict(group="lid", bounds=[[12, 7, 5], [14, 9, 7]])
        project.save(
            root / "scene.json",
            dict(camera={"openYaw": 0.5}, parts=[self.part, part], groups=[group, cover]),
        )
        recipe = {k: project.digest(ROOT / "viewer" / k) for k in ("story.mjs", "motion.mjs")}
        for preset, seconds in movie.STORY_SECONDS.items():
            spec = dict(preset=preset, fps=12, seconds=seconds, width=640, height=360)
            count = spec["fps"] * spec["seconds"]
            manifest = dict(
                motion=spec, video={"nb_read_frames": count}, outputs={}, viewerRecipe=recipe
            )
            with (
                self.subTest(preset=preset),
                patch.object(audit, "verify", return_value=manifest),
                patch.object(quality, "decode", return_value=[b"x"] * count),
            ):
                report = quality.evaluate(root)
                stats = report["video"]["screenMotion"]
                self.assertGreater(stats["sampledFrames"], count / 2)
                self.assertGreater(stats["peaks"]["cameraSpeed"]["value"], 0)
                if preset in ("arc", "exploded-orbit"):
                    self.assertNotIn("cuts", report["video"])
                    self.assertEqual(stats["sampledFrames"], count - 2)
                    self.assertEqual(stats["peaks"]["cameraSpeed"]["shot"], preset)
                self.assertEqual(report["review"], [])
                manifest["viewerRecipe"] = {**recipe, "story.mjs": "stale"}
                self.assertNotIn("screenMotion", quality.evaluate(root)["video"])
                manifest["planSha256"] = "stale"
                self.assertNotIn("screenMotion", quality.evaluate(root)["video"])
