"""Camera contracts and generator selection, no dependency on a mutable Blender session."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hardware  # noqa: E402
import vehicle_views  # noqa: E402
import views  # noqa: E402
from view_config import check_views  # noqa: E402


class Cameras(unittest.TestCase):
    def setUp(self):
        self.front = dict(
            id="front", center=[1, 2, 3], width=214, aspect=2.6, yaw=0, pitch=3, distance=4
        )
        self.model = dict(version=1, variant="Desk", concept=True, views=[self.front])
        self.args = SimpleNamespace(width=1280, samples=3, views=None)

    def test_project_cameras(self):
        self.assertEqual(views.project_cameras(self.model, self.args), {"front": self.front})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            check_views([self.front] * 2)
        for change in (
            dict(id="../oops"),
            dict(center=[0, 0, True]),
            dict(visibility=True),
            dict(projection="flat"),
            dict(aspect=0),
            dict(yaw=float("nan")),
            dict(distance=0),
            dict(lead=1),
            dict(pitch=90),
            dict(paper=[1, 0, 1.1]),
            dict(lightBounds=[[0, 0, 1], [3, 4, 1]]),
            dict(mark="none"),
            dict(lighting="file"),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_views([{**self.front, **change}])

    def test_projected_views(self):
        for mode in ("perspective", "orthographic"):
            front = dict(self.front, projection=mode)
            self.assertEqual(check_views([front]), {"front": front})

    def test_legacy_views_check_visibility(self):
        amp = dict(
            version=1,
            variant="Amplifier",
            concept=True,
            groups=[{"id": "harness"}],
            parts=[{"id": "plug_A2"}, {"id": "clip_A2_07"}],
        )
        for name in ("socket", "terminal", "bundle", "front"):
            self.args.views = [name]
            with self.subTest(name=name), self.assertRaises(ValueError):
                vehicle_views.select(amp, self.args)
        self.args.views = ["probes"]
        self.assertIn("probes", vehicle_views.select(amp, self.args))
        self.args.views = ["mating"]
        with self.assertRaisesRegex(ValueError, "harness"):
            vehicle_views.select(dict(amp, variant="VehicleIO", groups=[]), self.args)

    def test_failures_never_publish_partial_output(self):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "source"
            src.mkdir()
            (src / "scene.json").write_text(json.dumps(self.model))
            (src / "product.glb").write_bytes(b"test")
            dist = src.parent / "results"

            def fail(_, out, *args):
                (out / "front.png").write_bytes(b"unfinished")
                raise ValueError("interrupted")

            manifest = {"outputs": {n: views.digest(src / n) for n in ("scene.json", "product.glb")}}
            with (
                patch.object(views.audit, "verify", return_value=manifest),
                patch.object(views.render, "load_engine") as engine,
                patch.object(views, "shot", side_effect=fail),
            ):
                for names in (["front", "front"], ["unknown"]):
                    self.args.views = names
                    with self.assertRaisesRegex(ValueError, "distinct"):
                        views.render_set(src, dist, views.project_cameras, self.args)
                    engine.assert_not_called()
                self.args.views = None
                with self.assertRaisesRegex(ValueError, "interrupted"):
                    views.render_set(src, dist, views.project_cameras, self.args)
                self.assertFalse(dist.exists())
                engine.assert_called_once()

    def test_filter_keeps_transitive_geometry(self):
        def recipe(kind, **kw):
            return hardware.static_recipe([dict(shape=dict(type="component", kind=kind, **kw))])

        view = recipe("catalog", spec="vehicle_quad_black")
        self.assertIn("camera_check", view)
        self.assertTrue({"components/vehicle_io", "components/shrouded_io", "step_mount"} <= view.keys())
        self.assertFalse(
            {"amp_case", "amp_harness", "wire_sweep", "components/amp_headers"} & view.keys()
        )
        wire = recipe("wireRun")
        self.assertIn("wire_sweep", wire)
        self.assertNotIn("amp_harness", wire)
        self.assertIn("amp_harness", recipe("ampClip"))
        self.assertIn("components/amp_headers", recipe("ampPlug"))
        self.assertEqual(view, recipe("catalog", spec="vehicle_quad_black"))
        src = ROOT / "assets/examples/gateway"
        files, parts, _ = hardware.project.load(src, strict=True)
        self.assertNotIn("palette/vehicle", hardware.inputs(src, files, parts))
