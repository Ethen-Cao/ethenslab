"""Compatibility, field isolation, spatial references, and industrial component inputs."""

import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import kit  # noqa: E402
import project  # noqa: E402

EXAMPLES = ROOT / "assets/examples"


class Contracts(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "project"
        shutil.copytree(EXAMPLES / "studio", self.root)

    def edit(self, name, change):
        path = self.root / (name + ".json")
        data = project.read(path)
        change(data)
        project.save(path, data)

    def test_version_one_sources(self):
        for name in ("recorder", "studio"):
            with self.subTest(project=name):
                source = EXAMPLES / name
                self.assertEqual(project.load(source), project.load(source, strict=True))

    def test_unknown_fields_have_paths_but_never_values(self):
        for name, key in (
            ("requirements", "sources"),
            ("system", "nodes"),
            ("mapping", "channels"),
            ("assembly", "checks"),
            ("presentation", "groups"),
            ("boards", "parts"),
        ):

            def typo(doc):
                doc[key][0]["typo"] = "privateValue"
                doc["extra"] = "privateValue"

            if name == "boards":
                # An include may only define parts and checks at its root.
                self.edit(name, lambda doc: doc["parts"][0].update(typo="privateValue"))
            else:
                self.edit(name, typo)
        self.edit("baseline", lambda doc: doc["mapping"]["channels"][0].update(vcc=0))
        files, parts, warnings = project.load(self.root)
        self.assertNotIn("privateValue", json.dumps([files, parts, warnings]))
        for name in project.FILES:
            self.assertIn(f"{name}.extra: unknown field", warnings)
        for location in (
            "requirements.sources",
            "system.nodes",
            "mapping.channels",
            "assembly.checks",
            "presentation.groups",
            "boards.json.parts",
        ):
            self.assertIn(f"{location}[0].typo: unknown field", warnings)
        self.assertIn("baseline.mapping.channels[0].vcc: unknown field", warnings)

    def test_strict_rejects_misspelled_evidence(self):
        self.edit("system", lambda doc: doc["links"][0].update(source_ref="brief"))
        with self.assertRaisesRegex(ValueError, r"system.links\[0\].source_ref: unknown field"):
            project.load(self.root, strict=True)

    def test_extensions_do_not_reach_render_inputs_or_modify_source(self):
        initial = project.load(self.root, strict=True)

        def extend(doc):
            for record in (doc, doc["parts"][0], doc["parts"][0]["shape"], doc["checks"][0]):
                record["extensions"] = {"privateNote": "author-only"}

        self.edit("assembly", extend)
        self.assertEqual(project.load(self.root, strict=True), initial)
        self.assertIn("author-only", (self.root / "assembly.json").read_text())
        self.edit("assembly", lambda doc: doc.update(extensions=[]))
        with self.assertRaisesRegex(ValueError, "assembly.extensions"):
            project.load(self.root)

    def test_original_closed_fields_remain_closed(self):
        self.edit("presentation", lambda doc: doc["studio"].update(detail=2))
        with self.assertRaisesRegex(ValueError, "studio.detail"):
            project.load(self.root)

    def test_opening_mate_fails_before_export(self):
        def corrupt(doc):
            panel = next(part["shape"] for part in doc["parts"] if part["id"] == "fascia")
            panel["openings"][0]["mate"] = "absent"

        self.edit("assembly", corrupt)
        with self.assertRaisesRegex(ValueError, r"fascia.shape.openings\[0\].mate.*absent"):
            project.load(self.root)

    def test_keepout_scope_and_injected_obstacle(self):
        files, parts, _ = project.load(self.root, strict=True)
        rules = [rule for rule in files["assembly"]["checks"] if rule["type"] == "keepout"]
        board, *external = rules
        self.assertEqual(board["part"], "board0")
        self.assertEqual(set(board["obstacles"]), {r["part"] for r in external})
        self.assertEqual(sum(len(r["obstacles"]) for r in rules), 35)
        for rule in rules:
            self.assertNotIn(rule["part"], rule["obstacles"])
            obstacle = rule["obstacles"][0]
            involved = {rule["part"], *rule["obstacles"]}
            subset = [dict(p, shape={"type": "box"}) for p in parts if p["id"] in involved]
            bounds = dict.fromkeys(involved, [[100] * 3, [110] * 3])
            bounds[obstacle] = rule["bounds"]
            with (
                self.subTest(part=rule["part"]),
                self.assertRaisesRegex(ValueError, f"keepout vs {obstacle}"),
            ):
                project.checks({"checks": [rule]}, subset, bounds)

    def test_unknown_part_references_are_indexed(self):
        part = dict(id="unit", precision="proxy", shape={"type": "box"})
        bounds = {"unit": [[0] * 3, [1] * 3]}
        keepout = dict(type="keepout", part="unit", bounds=bounds["unit"])
        cases = [
            (dict(keepout, obstacles=[]), "obstacles"),
            (dict(keepout, obstacles=["absent"]), r"obstacles\[0\]"),
            (dict(type="clearance", lower="absent", upper="unit"), "lower"),
            (dict(type="contact", lower="unit", upper="absent"), "upper"),
            (dict(type="aligned", axes="x", tolerance=0, parts=["unit", "absent"]), r"parts\[1\]"),
            (dict(type="quad", part="unit", contacts=["absent"]), r"contacts\[0\]"),
        ]
        for rule, field in cases:
            with (
                self.subTest(field=field),
                self.assertRaisesRegex(ValueError, r"assembly.checks\[0\]." + field),
            ):
                project.checks({"checks": [rule]}, [part], bounds)


class IndustrialInputs(unittest.TestCase):
    panel = dict(type="component", kind="panel", size=[60, 4, 20], finish="face", openings=[])

    def test_boolean_dimensions_and_invalid_glyphs_fail_at_all_levels(self):
        for shape in (
            dict(type="component", kind="fin", length=True),
            dict(type="component", kind="quad", marks="12@4"),
            dict(self.panel, size=[60, True, 20]),
            dict(self.panel, openings=[dict(cut=[False, 1, 5], mate="plug")]),
            dict(self.panel, legends=[[0, 0, "A", True]]),
            dict(self.panel, legends=[[0, 0, "CAM@", 2]]),
            dict(self.panel, ticks=1),
        ):
            for lod in range(3):
                with self.subTest(lod=lod, shape=shape), self.assertRaises(ValueError):
                    kit.component(shape, lod)

    def test_ticks_are_optional_print_only(self):
        base = dict(self.panel, legends=[[0, 0, "CAM 1-4", 2]])
        plain = kit.component(base, 2)
        ticks = kit.component(dict(base, ticks=True), 2)
        self.assertEqual(len(ticks.ops), len(plain.ops) + 1)
        self.assertEqual(list(ticks.meshes(include_ink=False)), list(plain.meshes(include_ink=False)))
        self.assertEqual(kit.component(base, 0).ops, kit.component(dict(base, ticks=True), 0).ops)

    def test_strokes_and_ticks_stay_on_solid_face(self):
        near_edge = dict(self.panel, legends=[[0, -8.6, "A", 2]])
        near_hole = dict(
            self.panel, openings=[dict(cut=[0, -2, 1], mate="pin")], legends=[[0, 0, "A", 2]]
        )
        for lod in range(3):
            for base in (near_edge, near_hole):
                kit.component(base, lod)
                with self.subTest(lod=lod), self.assertRaisesRegex(ValueError, "mark"):
                    kit.component(dict(base, ticks=True), lod)
            with self.assertRaisesRegex(ValueError, "mark over aperture"):
                kit.component(dict(near_hole, legends=[[0, -2, "A", 2]]), lod)


if __name__ == "__main__":
    unittest.main()
