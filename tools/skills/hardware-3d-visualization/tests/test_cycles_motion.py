"""Contract checks and an optional headless Cycles round trip for teardown movies."""

from argparse import Namespace
from importlib.util import find_spec
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import audit  # noqa: E402
import cycles_motion as cycles  # noqa: E402
from project import digest, read, save  # noqa: E402


def options(**overrides):
    default = dict(
        preset="cinematic", width=1920, height=1080, fps=30, seconds=None, samples=4, frames=None
    )
    return Namespace(**{**default, **overrides})


def invoke(name, *params):
    subprocess.run(
        [sys.executable, "-B", ROOT / "scripts" / name, *params],
        check=True,
        stdout=subprocess.DEVNULL,
    )


class CyclesMotionTests(unittest.TestCase):
    def test_frame_numbers_and_render_limits(self):
        for preset, seconds in (
            ("assembly", 24),
            ("cinematic", 30),
            ("arc", 12),
            ("exploded-orbit", 24),
        ):
            args = options(preset=preset, frames=[0, seconds * 30 - 1])
            self.assertEqual(cycles.settings(args)["seconds"], seconds)
        for params in (
            dict(width=1901),
            dict(fps=121),
            dict(seconds=0),
            dict(samples=0),
            dict(frames=[]),
            dict(frames=[0, 0]),
            dict(frames=[-1]),
            dict(frames=[900]),
        ):
            with self.subTest(params=params), self.assertRaises(ValueError):
                cycles.settings(options(**params))

    def test_story_integrity(self):
        motion = dict(fps=2, seconds=1, width=480, height=270, preset="cinematic")
        frame = dict(
            eye=[4, -30, 2], target=[0, 0, 0], fov=31, light=1, shot="hero", shifts={"base": [0, 0, 0]}
        )
        rot = dict(pivot=[1, 0, 0], axis=[0, 0, 1], angle=0.25)
        plan = dict(**motion, frames=[frame, dict(frame, rotations={"base": rot})])
        self.assertEqual(cycles.validate_plan(plan, motion, {"base"}), plan["frames"])
        for change in (
            dict(fps=3),
            dict(frames=[frame]),
            dict(frames=[frame, dict(frame, shifts={})]),
            dict(frames=[frame, dict(frame, fov=0)]),
            dict(frames=[frame, dict(frame, target=frame["eye"])]),
            dict(frames=[frame, dict(frame, light=float("nan"))]),
            dict(frames=[frame, dict(frame, rotations={"base": dict(rot, axis=[0, 0, 0])})]),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                cycles.validate_plan({**plan, **change}, motion, {"base"})

    def test_protect_existing_directory_and_source(self):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "build"
            src.mkdir()
            for dest in (src, src / "nested", Path(tmp)):
                with self.subTest(dest=dest), self.assertRaises(ValueError):
                    cycles.run(options(input=src, out=dest))

    def test_panel_and_glide_directions(self):
        front = dict(
            shot="ports", detail=True, eye=[0, -150, 4], target=[0, 0, 4], fov=24, orthoHeight=52
        )
        rear = dict(front, shot="rear", eye=[1e-12, 150, 4])
        for view in (front, rear):
            cycles._camera(view)
            for edit in (
                dict(eye=[0, 50, 2]),
                dict(perspectiveWeight=0.3),
                dict(shot="ports" if view is rear else "rear"),
            ):
                with self.subTest(edit=edit), self.assertRaises(ValueError):
                    cycles._camera(dict(view, **edit))
        glide = dict(front, shot="surface", perspectiveWeight=0.25)
        del glide["orthoHeight"]
        cycles._camera(glide)
        for k in (0, 0.00001, 1):
            cycles._camera(dict(glide, shot="drawer", perspectiveWeight=k))
        for k in (False, -0.1, 1.001, float("nan"), None):
            with self.subTest(k=k), self.assertRaises(ValueError):
                cycles._camera(dict(glide, perspectiveWeight=k))

    def test_dissolve_is_a_second_camera_on_the_same_assembly(self):
        motion = dict(fps=2, seconds=1, width=480, height=270, preset="cinematic")
        frame = dict(
            eye=[4, -30, 2], target=[0, 0, 0], fov=31, light=1, shot="hero", shifts={"base": [0, 0, 0]}
        )
        view = dict(
            eye=[0, -30, 24],
            target=[0, 0, 0],
            fov=24,
            shot="core",
            detail=True,
            orthoHeight=12,
            weight=0.5,
        )

        def verify(camera):
            plan = dict(**motion, frames=[frame, dict(frame, dissolve=camera)])
            cycles.validate_plan(plan, motion, {"base"})

        verify(view)
        for bad in (
            dict(orthoHeight=0),
            dict(orthoHeight=True),
            dict(orthoHeight=float("inf")),
            dict(shot="hero"),
            dict(detail=False),
            dict(eye=[1, -30, 24]),
            dict(weight=0),
            dict(weight=0.51),
            dict(weight=float("nan")),
            dict(shifts=frame["shifts"]),
            dict(light=0.2),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify(dict(view, **bad))

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_dissolve_weights_and_label_focus(self):
        with TemporaryDirectory() as tmp:
            a, b, out = (Path(tmp) / f for f in ("a.ppm", "b.ppm", "mix.png"))
            for path, (red, blue) in ((a, (240, 16)), (b, (16, 240))):
                # A one-pixel green line spans both the product and the proof box.
                row = b"".join(bytes([red, 255 if x == 30 else 0, blue]) for x in range(480))
                path.write_bytes(b"P6\n480 270\n255\n" + row * 270)
            cycles._dissolve(a, b, 0.25, out, 270, (10, 230, 40, 25))
            pixels = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    out,
                    "-threads",
                    "1",
                    "-pix_fmt",
                    "rgb24",
                    "-f",
                    "rawvideo",
                    "-",
                ]
            )
            scene = (120 * 480 + 30) * 3
            proof = (242 * 480 + 30) * 3
            self.assertAlmostEqual(pixels[scene], 184, delta=1)
            self.assertAlmostEqual(pixels[scene + 2], 72, delta=1)
            self.assertLess(pixels[scene + 1], 245)
            self.assertGreater(pixels[proof + 1], 250)

    @unittest.skipUnless(
        find_spec("bpy") and shutil.which("node") and shutil.which("ffmpeg"),
        "requires bpy, node and FFmpeg",
    )
    def test_cycles_orbit_presets_use_continuous_perspective(self):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "model"
            invoke("hardware.py", "build", ROOT / "assets/examples/recorder", "--strict", "--out", src)
            for preset, seconds in (("arc", 12), ("exploded-orbit", 24)):
                with self.subTest(preset=preset):
                    out = Path(tmp) / preset
                    invoke(
                        "cycles_motion.py",
                        "--input",
                        src,
                        "--out",
                        out,
                        "--preset",
                        preset,
                        "--width",
                        "448",
                        "--height",
                        "252",
                        "--samples",
                        "2",
                        "--frames",
                        "0",
                        str(15 * seconds),
                        str(30 * seconds - 1),
                    )
                    report = read(out / "rendered.json")
                    self.assertEqual(report["motion"]["seconds"], seconds)
                    for frame in report["frames"]:
                        self.assertEqual(frame["shot"], preset)
                        self.assertEqual(frame["projection"], "PERSP")
                        self.assertGreaterEqual(frame["nearFarRatio"], 1.01)
                        self.assertNotIn("dissolve", frame)

    @unittest.skipUnless(
        find_spec("bpy") and shutil.which("node") and shutil.which("ffmpeg"),
        "requires bpy, node and FFmpeg",
    )
    def test_cycles_switches_projections_inside_a_dissolve(self):
        with TemporaryDirectory() as tmp:
            src, frames, fixture = (Path(tmp) / name for name in ("base", "frames", "fixture"))
            shutil.copytree(ROOT / "assets/examples/recorder", fixture)
            layout = read(fixture / "presentation.json")
            for group in layout["groups"]:
                if group["id"] in ("compute", "thermal"):
                    group["offset"][1] = -180
                    group["interval"] = [0.24, 0.92]
                if group["id"] == "cover":
                    group["offset"] = [0, 176, 0]
            save(fixture / "presentation.json", layout)
            invoke("hardware.py", "build", fixture, "--strict", "--out", src)
            invoke(
                "cycles_motion.py",
                "--input",
                src,
                "--out",
                frames,
                "--width",
                "448",
                "--height",
                "252",
                "--samples",
                "2",
                "--fps",
                "60",
                "--frames",
                "329",
                "393",
                "410",
                "500",
                "1041",
                "1158",
                "1200",
                "1437",
                "1480",
            )
            surface, late, end, faces, drawer, tip, core, blend, wide = read(frames / "rendered.json")[
                "frames"
            ]
            for transition in (surface, late, drawer):
                self.assertEqual(transition["projection"], "PERSP")
                self.assertGreater(transition["nearFarRatio"], 1)
                self.assertEqual(transition["orthoApproxBoundPx"], 0)
            self.assertLess(late["nearFarRatio"], 1.01)
            for transition in (end, tip):
                self.assertGreater(transition["perspectiveWeight"], 0)
                self.assertGreater(transition["orthoApproxBoundPx"], 0)
                self.assertLessEqual(transition["orthoApproxBoundPx"], 0.25)
            self.assertEqual((faces["shot"], faces["dissolve"]["shot"]), ("ports", "rear"))
            for shot in (end, faces, faces["dissolve"], tip, core, blend["dissolve"]):
                self.assertEqual(shot["projection"], "ORTHO")
                self.assertAlmostEqual(shot["nearFarRatio"], 1, delta=0.0004)
            for shot in (blend, wide):
                self.assertEqual(shot["projection"], "PERSP")
                self.assertGreaterEqual(shot["nearFarRatio"], 1.01)
            self.assertGreater(blend["dissolve"]["weight"], 0.4)
            self.assertNotIn("dissolve", wide)

    @unittest.skipUnless(
        find_spec("bpy") and all(shutil.which(tool) for tool in ("node", "ffmpeg", "ffprobe")),
        "requires bpy, node and FFmpeg",
    )
    def test_cycles_renders_shared_plan_and_verified_movie(self):
        with TemporaryDirectory() as tmp:
            src, frames, movie = (Path(tmp) / name for name in ("base", "frames", "movie"))
            fixture = Path(tmp) / "fixture"
            shutil.copytree(ROOT / "assets/examples/recorder", fixture)
            # A short test wire on a near-stationary layer, prepared in the source GLB.
            layout = read(fixture / "presentation.json")
            capture = next(g for g in layout["groups"] if g["id"] == "capture")
            capture["offset"][2] = 2
            save(fixture / "presentation.json", layout)
            assembly = read(fixture / "assembly.json")
            lead = dict(
                type="component",
                kind="wireRun",
                diameter=2,
                jacket="gold",
                stripe=None,
                points=[[i * 5, 0, 0] for i in range(17)],
            )
            assembly["parts"].append(
                dict(id="lead", group="base", material="gold", at=[-40, -67, 20], shape=lead)
            )
            save(fixture / "assembly.json", assembly)
            invoke("hardware.py", "build", fixture, "--strict", "--out", src)
            rig = Path(tmp) / "rig.json"
            joint = dict(group="cover", pivot=[0, 0, 45], axis=[1, 0, 0], degrees=8)
            flex = {
                "part": "lead",
                "from": "base",
                "to": "capture",
                "start": [-40, -67, 20],
                "end": [40, -67, 20],
                "bow": [0, 0, 4],
            }
            save(rig, dict(version=1, hinges=[joint], flex=[flex]))
            opts = [
                "--input",
                src,
                "--articulation",
                rig,
                "--width",
                "448",
                "--height",
                "252",
                "--samples",
                "2",
                "--fps",
                "3",
                "--seconds",
                "1",
                "--preset",
                "assembly",
            ]
            invoke("cycles_motion.py", *opts, "--out", frames, "--frames", "1")
            invoke("cycles_motion.py", *opts, "--out", movie)
            original = audit.verify(src)
            png = read(frames / "rendered.json")
            result = audit.verify(movie, original["inputs"])
            self.assertEqual(result["planSha256"], png["planSha256"])
            self.assertEqual(result["articulationSha256"], digest(rig))
            self.assertGreater(result["maxMeshStrain"], 0.01)
            self.assertLess(result["maxMeshStrain"], 0.05)
            self.assertEqual(result["outputs"]["product.glb"], original["outputs"]["product.glb"])
            self.assertEqual(result["video"]["nb_read_frames"], "3")
            self.assertEqual(result["concept"], original["concept"])
            self.assertTrue((frames / "frame-000001.png").is_file())
            self.assertGreaterEqual(result["minNearFarRatio"], 1.01)
            self.assertGreaterEqual(png["frames"][0]["nearFarRatio"], 1.01)


if __name__ == "__main__":
    unittest.main()
