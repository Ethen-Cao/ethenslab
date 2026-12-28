"""Mounted STEP contracts and fit checks use only local synthetic geometry."""

from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import geometry  # noqa: E402
import hardware  # noqa: E402
import installation  # noqa: E402
import integration  # noqa: E402
import interference  # noqa: E402
import kit  # noqa: E402
import mounting  # noqa: E402
import project  # noqa: E402
import step_mount  # noqa: E402


def box(size, centre):
    points, faces = geometry.shape_mesh(dict(type="box", size=size), None)
    return (None, [[u + v for u, v in zip(p, centre)] for p in points], faces)


class StepInstallation(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cad = self.root / "example.step"
        self.cad.write_bytes(b"local input fixture")
        files = {
            key: project.read(ROOT / "assets/examples/io_fixture" / (key + ".json"))
            for key in project.FILES
        }
        self.files = files
        pres = files["presentation"]
        pres["groups"] = [pres["groups"][1]]
        pres["studio"]["macro"] = "coaxBank"
        pres["detailParts"] = ["coaxBank", "right"]
        plate = dict(
            id="plate",
            group="front",
            at=[0, 1.5, 0],
            shape=dict(
                type="component",
                kind="panel",
                size=[60, 3, 24],
                finish="face",
                openings=[dict(mate="coaxBank"), dict(mate="right")],
            ),
        )
        self.bank = dict(
            id="coaxBank",
            group="front",
            at=[-11, -1, -2],
            shape=dict(type="step", file=self.cad.name, stepColors=True),
            mountSpec=dict(
                spec="mini_quad_z",
                label="Quad",
                datum=[3, 1, 2],
                cutout=[10.4, 10.4],
                holes=[[-7, 0, 1]],
                sourceRef="study",
            ),
            mating=[13, 15, 13],
        )
        channels = files["mapping"]["channels"]
        picks = [(-2, 2), (2, 2), (-2, -2), (2, -2)]
        self.bank["ports"] = [
            dict(id=c["part"], contact=c["contact"], connector=c["connector"], pick=[x, z, 3, 3])
            for c, (x, z) in zip(channels, picks)
        ]
        self.right = dict(
            id="right",
            group="front",
            at=[9, -1, -2],
            shape=deepcopy(self.bank["shape"]),
            mountSpec=dict(spec="S-2", datum=[3, 1, 2], cutout=[10.4, 10.4]),
        )
        files["assembly"].update(parts=[plate, self.bank, self.right], verticalTravel=False)
        files["requirements"]["interfaceCounts"] = {"mini_quad_z": 4, "S-2": 1}
        self.entries = files["mapping"]["interfaces"] = [
            dict(
                part=k,
                ref=k,
                sourceRef="study",
                spec="S-2" if k == "right" else "mini_quad_z",
                role="Input",
            )
            for k in ["cam1", "cam2", "cam3", "cam4", "right"]
        ]

    def load(self):
        for key, data in self.files.items():
            project.save(self.root / (key + ".json"), data)
        return project.load(self.root, strict=True)

    def test_single_physical_housing_and_four_logical_ports(self):
        files, parts, _ = self.load()
        self.assertEqual([p["id"] for p in parts], ["plate", "coaxBank", "right"])
        self.assertEqual(
            parts[0]["shape"]["openings"],
            [
                dict(mate="coaxBank", cut=[-8, 0, 10.4, 10.4]),
                dict(mate="right", cut=[12, 0, 10.4, 10.4]),
                dict(feature="mount", cut=[-15, 0, 1]),
            ],
        )
        rows = files["presentation"]["_interfaces"]
        self.assertEqual([x["part"] for x in rows], ["cam1", "cam2", "cam3", "cam4", "right"])
        self.assertEqual(rows[0]["form"], "Quad")
        self.assertEqual(rows[-1]["form"], "S-2")
        self.assertTrue(all(x["status"] == "proposal" and "sourceRef" not in x for x in rows))
        ports = step_mount.scene_ports(parts, {"coaxBank": [[-14, -2, -6], [-2, 5, 6]]})
        self.assertEqual(ports[0]["bounds"], [[-11.5, -2, 0.5], [-8.5, 5, 3.5]])
        self.assertEqual(ports[0]["housing"], "coaxBank")

    def test_shared_shell_cannot_inherit_a_contact(self):
        self.files["assembly"]["defaults"].update(connector="C1", contact="A")
        with self.assertRaisesRegex(ValueError, "not the housing"):
            self.load()

    def test_logical_ports_are_not_component_instances(self):
        node = self.files["system"]["nodes"][0]["id"]
        self.files["mapping"]["components"] = {node: ["cam1"]}
        with self.assertRaisesRegex(ValueError, "invalid component mapping"):
            self.load()

    def test_cad_color_names_cannot_silently_override_vendor_rgb(self):
        self.files["assembly"].setdefault("materials", {})["cadFF0000"] = dict(
            color="#000000", metallic=0, roughness=0.5
        )
        with self.assertRaisesRegex(ValueError, "STEP face colour"):
            self.load()

    def test_vendor_spec_and_independent_port_labels(self):
        spec = "123-EXAMPLE-2H(D)(57)"
        self.bank["mountSpec"]["spec"] = spec
        self.bank["mountSpec"].pop("label")
        self.bank["ports"][0]["label"] = "Left camera"
        for row in self.entries[:4]:
            row["spec"] = spec
        self.files["requirements"]["interfaceCounts"] = {spec: 4, "S-2": 1}
        files, parts, _ = self.load()
        self.assertEqual(files["presentation"]["_interfaces"][0]["form"], spec)
        picks = step_mount.scene_ports(parts, {"coaxBank": [[-14, -2, -6], [-2, 5, 6]]})
        self.assertEqual(picks[0]["label"], "Left camera")
        self.assertEqual(picks[0]["spec"], spec)

    def test_bad_port_records_and_unsupported_bindings(self):
        for changes, pattern in [
            (dict(id="right"), "duplicate STEP port"),
            (dict(pick=[2, 2, 3, 3]), "overlapping"),
            (dict(pick=[0, 6, 1, 1]), "outside aperture"),
            (dict(pick=[0, 1, 0, 2]), "invalid STEP port"),
            (dict(pick=[1, 1, 1]), "invalid STEP port"),
            (dict(contact="B"), "physical connector"),
            (dict(extra="private"), "unknown field"),
        ]:
            original = self.bank["ports"][0]
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, pattern):
                self.bank["ports"][0] = dict(original, **changes)
                self.load()
            self.bank["ports"][0] = original
        self.files["presentation"]["detailParts"] = ["coaxBank", "cam2"]
        with self.assertRaisesRegex(ValueError, "STEP housing"):
            self.load()
        self.files["presentation"].pop("detailParts")
        self.entries[0]["part"] = "coaxBank"
        with self.assertRaisesRegex(ValueError, "housing"):
            self.load()

    def test_mount_evidence_and_input_contract(self):
        for changes, pattern in [
            (dict(datum=[0, 1]), "mountSpec"),
            (dict(cutout=[0]), "mountSpec"),
            (dict(rear=1), "mountSpec"),
            (dict(holes=[[0, 0, -1]]), "mounting holes"),
            (dict(sourceRef="unknown"), "sourceRef"),
            (dict(hidden="path"), "unknown field"),
        ]:
            old = self.bank["mountSpec"]
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, pattern):
                self.bank["mountSpec"] = dict(old, **changes)
                self.load()
            self.bank["mountSpec"] = old
        self.bank.pop("mountSpec")
        with self.assertRaisesRegex(ValueError, "require a catalog part or STEP"):
            self.load()

    def test_rectangular_section_includes_slab_edges_and_excludes_flush_flange(self):
        _, parts, _ = self.load()
        panel, part = parts[:2]
        cut = panel["shape"]["openings"][0]
        shank = box([10, 7, 10], [3, 2, 2])
        flange = box([18, 2, 12], [3, 5, 2])
        self.assertEqual(mounting.aperture(panel, part, cut, [shank, flange])["minEdge"], 0.2)
        with self.assertRaisesRegex(ValueError, "exceeds cutout"):
            mounting.aperture(panel, part, cut, [shank, box([18, 2, 12], [3, 4.9, 2])])
        with self.assertRaisesRegex(ValueError, "span panel"):
            mounting.aperture(panel, part, cut, [box([1, 1, 1], [3, 1, 2]), box([1, 1, 1], [3, 4, 2])])
        with self.assertRaisesRegex(ValueError, "plane"):
            mounting.aperture(panel, dict(part, at=[-11, 0, -2]), cut, [shank])
        with self.assertRaisesRegex(ValueError, "cutout"):
            mounting.aperture(panel, part, dict(cut, cut=[-8, 0, 15, 15]), [shank])

    def test_convex_cut_measures_actual_bevel_in_both_windings(self):
        # Only the clipped intersections touch this panel. None of the box vertices do.
        shank = box([10, 7, 10], [3, 2, 2])
        contour = [[-5.2, -5.2], [5.2, -5.2], [5.2, 4.9], [4.9, 5.2], [-5.2, 5.2]]
        for loop in (contour, contour[::-1]):
            self.bank["mountSpec"]["contour"] = loop
            _, parts, _ = self.load()
            panel, unit = parts[:2]
            cut = panel["shape"]["openings"][0]
            self.assertEqual(cut["_contour"], loop)
            report = mounting.aperture(panel, unit, cut, [shank])
            self.assertEqual(report["minEdge"], 0.07071)
            self.assertEqual(report["contour"], loop)
            vertices = [v for _, vs, _ in kit.component(panel["shape"], 0).meshes() for v in vs]
            self.assertTrue(any(abs(x + 2.8) < 1e-6 and z == 4.9 for x, _, z in vertices))
            with self.assertRaisesRegex(ValueError, "wrong keyed profile"):
                mounting.aperture(panel, unit, dict(cut, _contour=None), [shank])
            with self.assertRaisesRegex(ValueError, "exceeds cutout"):
                mounting.aperture(panel, unit, cut, [box([10.2, 7, 10.2], [3, 2, 2])])

    def test_invalid_step_contour_and_pick(self):
        triangle = [[-5, -5], [5, -5], [0, 5]]
        for loop in (
            None,
            [],
            [[0, 0], [0, 1]],
            triangle * 43,
            [*triangle, triangle[0]],
            [[-5, -5], [5, -5], [0, True]],
            [[-5, -5], [5, -5], [0, 1, 2]],
            [[-6, -5], [5, -5], [0, 5]],  # outside envelope
            [[-1, 1], [1, 1], [0, 2]],  # missing the datum
            [[-5, -5], [0, -5], [5, -5], [0, 5]],  # collinear edges
            [[-5, -5], [5, -5], [0, 2], [0, 5]],  # concave
            [[0, 5], [3, -4], [-5, 2], [5, 2], [-3, -4]],  # star
        ):
            with self.subTest(loop=loop), self.assertRaisesRegex(ValueError, "contour"):
                self.bank["mountSpec"]["contour"] = loop
                self.load()
        self.bank["mountSpec"]["contour"] = triangle
        with self.assertRaisesRegex(ValueError, "pick centre outside"):
            self.load()
        self.bank["mountSpec"]["cutout"] = [10.4]
        with self.assertRaisesRegex(ValueError, "rectangular envelope"):
            self.load()

    def test_rear_step_contour_keeps_the_assembly_x_direction(self):
        panel = self.files["assembly"]["parts"][0]
        panel["shape"]["rear"] = True
        panel["at"][1] = -1.5
        self.bank["mountSpec"]["rear"] = self.right["mountSpec"]["rear"] = True
        self.bank["mountSpec"]["contour"] = [[-5, -5], [5, -5], [3, 5], [-5, 5]]
        _, parts, _ = self.load()
        panel, part = parts[:2]
        opening = panel["shape"]["openings"][0]
        self.assertEqual(opening["_contour"][2], [3, 5])
        left = box([1, 7, 1], [-1, 0, 6])
        right = box([1, 7, 1], [7, 0, 6])
        self.assertEqual(mounting.aperture(panel, part, opening, [left])["minEdge"], 0.5)
        with self.assertRaisesRegex(ValueError, "exceeds cutout"):
            mounting.aperture(panel, part, opening, [right])

    @unittest.skipUnless(find_spec("cadquery"), "OCCT is optional")
    def test_solid_cut_follows_step_contour(self):
        _, plain, _ = self.load()
        self.bank["mountSpec"]["contour"] = [[-5.2, -5.2], [5.2, -5.2], [4.3, 5.2], [-4.3, 5.2]]
        _, profiled, _ = self.load()
        before, after = [kit.component(items[0]["shape"], 0).cad() for items in (plain, profiled)]
        self.assertAlmostEqual(after.Volume() - before.Volume(), 0.9 * 10.4 * 3, places=5)

    def test_round_rear_aperture_and_mating(self):
        spec = dict(spec="round", datum=[0, 0, 0], cutout=[5], rear=True)
        unit = dict(
            id="jack",
            shape=dict(type="step"),
            at=[3, 5, 0],
            mountSpec=spec,
            mating=[8, 9, 8],
            group="panel",
        )
        panel = dict(
            id="plate",
            shape=dict(kind="panel", size=[26, 2, 20], rear=True),
            at=[1, 4, 0],
            group="panel",
        )
        opening = dict(mate="jack", cut=[2, 0, 5])
        streams = [box([3, 5, 3], [0, -1, 0])]
        row = mounting.aperture(panel, unit, opening, streams)
        self.assertEqual(row["face"], "rear")
        self.assertGreater(row["minEdge"], 0.35)
        rows = [row]
        bounds = {"jack": [[1.5, 1.5, -1.5], [4.5, 6.5, 1.5]]}
        mounting.check_mounts([unit], bounds, rows)
        self.assertEqual(rows[-1]["bounds"], [[-1, 6.5, -4], [7, 15.5, 4]])
        with self.assertRaisesRegex(ValueError, "blocked mating"):
            mounting.check_mounts([unit], dict(bounds, block=[[2, 8, 0], [4, 9, 1]]), rows)
        with self.assertRaisesRegex(ValueError, "exceeds cutout"):
            mounting.aperture(panel, unit, opening, [box([4, 5, 4], [0, -1, 0])])
        unit["group"] = "mainPCB"
        with self.assertRaisesRegex(ValueError, "group"):
            mounting.aperture(panel, unit, opening, streams)
        spec["termination"] = "board"
        row = mounting.aperture(panel, unit, opening, streams)
        self.assertEqual((row["partGroup"], row["panelGroup"]), ("mainPCB", "panel"))
        spec["rear"] = False
        with self.assertRaisesRegex(ValueError, "orientation"):
            mounting.aperture(panel, unit, opening, streams)

    @unittest.skipUnless(find_spec("cadquery"), "OCCT is optional")
    def test_twin_step_import_without_splitting_cad(self):
        import cadquery as cq

        shape = (
            cq.Workplane()
            .box(10, 6, 10)
            .translate((3, 1, 2))
            .union(cq.Workplane().box(12, 2, 12).translate((3, 5, 2)))
        )
        cq.exporters.export(shape, str(self.cad))
        files, parts, warnings = self.load()
        report = {}
        scene = hardware.generate(self.root, files, parts, warnings, self.root, report)
        self.assertEqual(report["glb"]["instances"], 3)
        self.assertEqual(
            [port["id"] for port in scene["pickPorts"]], [c["part"] for c in scene["channels"]]
        )
        self.assertTrue(interference.inspect_fit(parts, self.root)["ok"])
        self.assertEqual(len(scene["interfaces"]), 5)
        self.assertEqual(
            [r["minEdge"] for r in report["spatialChecks"] if r["type"] == "aperture"], [0.2, 0.2]
        )

    def test_board_links_use_real_mesh_and_count_one_socket_for_the_housing(self):
        files, parts, _ = project.load(ROOT / "assets/examples/gateway", strict=True)
        assembly = files["assembly"]
        ids = {p["id"]: p for p in parts}
        rule = next(c for c in assembly["checks"] if c.get("socket") == "service")
        items = [ids[rule[k]] for k in ("socket", "adapter", "receiver", "pcb")]
        bounds = {}
        for p in items:
            pts = (q for _, vs, _ in kit.component(p["shape"], p["lod"]).meshes() for q in vs)
            bounds[p["id"]] = [
                [u + v for u, v in zip(corner, p["at"])] for corner in geometry.extents(pts)
            ]
        socket = ids["service"]
        socket.update(shape=dict(type="step"), mountSpec=dict(spec="service", termination="board"))
        depth = bounds["service"][1][1] - socket["at"][1]
        mesh = {"service": [box([10, 4, 6], [0, depth - 2, 0])]}
        rules = dict(checks=[rule])
        # Legacy parts mated to rectangular holes have no board termination.
        items.extend(
            [
                dict(id="aux", shape=dict(type="step"), group="auxiliary"),
                dict(
                    id="face", shape=dict(kind="panel", openings=[dict(mate="aux")]), group="auxiliary"
                ),
            ]
        )
        rows = integration.checks(rules, items, bounds, step_meshes=mesh)
        self.assertEqual(rows[0]["socket"], "service")
        with self.assertRaisesRegex(ValueError, "missing bearing face"):
            integration.edge(
                rule, ids, bounds, step_meshes={"service": [box([10, 4, 6], [0, depth - 1, 0])]}
            )
        assembly["checks"].remove(rule)
        with self.assertRaisesRegex(ValueError, "missing panel-to-board.*service"):
            installation.verify(assembly, parts, {})
