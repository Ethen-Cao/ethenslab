"""Validate the plain policy and the portable baseline without launching renderers."""

import json
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from release_sources import public_files
import sync_diagrams as sync


class IllustrationSyncTests(unittest.TestCase):
    """Run the bundled offline SVG renderer against a temporary repository."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Parent directory names must not affect the renderer fingerprint.
        self.root = Path(tmp.name) / "tests" / "example"
        self.enterContext(patch.object(sync, "ROOT", self.root))
        self.enterContext(patch.object(sync, "environment", return_value={}))
        self.row = dict(source="design/illustrations/video/preview.json",
                        image="kb-source/images/preview.svg")
        self.source = self.root / self.row["source"]
        self.source.parent.mkdir(parents=True)
        self.image = self.root / self.row["image"]
        self.manifest = self.root / sync.MANIFEST
        self.manifest.write_text(json.dumps([self.row]))
        self.lock = self.root / sync.BASELINE
        self.skill = self.root / "tools/skills/technical-illustration"
        shutil.copyfile(sync.ILLUSTRATOR / "assets/examples/fanout.json", self.source)
        for folder in ("scripts", "assets/icons"):
            shutil.copytree(sync.ILLUSTRATOR / folder, self.skill / folder)
        shutil.copyfile(sync.ILLUSTRATOR / "assets/tokens.json", self.skill / "assets/tokens.json")
        self.enterContext(patch.object(sync, "ILLUSTRATOR", self.skill))

    def test_only_scans_managed_json(self):
        other = self.root / "design/diagrams/other.diagram.json"
        other.parent.mkdir()
        other.write_text("{}")
        self.assertEqual(sync.load_map(), {self.image: self.source})
        self.manifest.write_text("[]")
        with self.assertRaisesRegex(ValueError, "未登记图源.*preview.json"):
            sync.load_map()
        self.manifest.write_text(json.dumps([dict(self.row, source="design/diagrams/other.diagram.json")]))
        with self.assertRaisesRegex(ValueError, "需要 design/illustrations"):
            sync.load_map()

    def test_render_compare_and_verify_dependencies(self):
        with patch.object(sync, "render_diagrams", side_effect=AssertionError("not a code fence")), \
                patch.object(sync.subprocess, "run", wraps=sync.subprocess.run) as run:
            sync.sync()
            self.assertEqual(run.call_count, 2)
            self.assertIn("--svg", run.call_args.args[0])
            self.assertNotIn(str(self.source), [str(a) for a in run.call_args.args[0]])
            sync.sync(if_needed=True)
            sync.sync(verify_only=True)
            self.assertEqual(run.call_count, 2)
            sync.sync(check=True)
            self.assertEqual(run.call_count, 4)
        self.assertEqual(sync.read_svg(self.image).get("data-layout"), "fanout")
        baseline = json.loads(self.lock.read_bytes())["images"][self.row["image"]]
        self.assertIn("renderer_sha256", baseline)
        for name in ("scripts/layouts/flow.py", "assets/tokens.json", "assets/icons/parking.svg"):
            dep = self.skill / name
            old = dep.read_bytes()
            dep.write_bytes(old + b"\n")
            with self.subTest(path=name), self.assertRaisesRegex(ValueError, "基准不符"):
                sync.sync(verify_only=True)
            dep.write_bytes(old)
        self.image.write_bytes(self.image.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "缺失或过期"):
            sync.sync(check=True)

    def test_invalid_input_keeps_previous_image_and_lock(self):
        sync.sync()
        before = self.image.read_bytes(), self.lock.read_bytes()
        model = json.loads(self.source.read_bytes())
        model["description"] = "/home/example/private"
        self.source.write_text(json.dumps(model))
        with self.assertRaisesRegex(ValueError, "preview.json.*render"):
            sync.sync(if_needed=True)
        self.assertEqual(before, (self.image.read_bytes(), self.lock.read_bytes()))

    def test_static_svg_policy_after_validator(self):
        def draw(command, **kwargs):
            command[-1].write_text("<svg><rect/><script/></svg>")
            return sync.subprocess.CompletedProcess(command, 0, "", "")

        with patch.object(sync.subprocess, "run", side_effect=draw), self.assertRaisesRegex(ValueError, "script"):
            sync.sync()
        self.assertFalse(self.image.exists())
        self.assertFalse(self.lock.exists())


class AstahSyncTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(sync, "ROOT", self.root))
        self.enterContext(patch.object(sync, "environment", return_value={}))
        self.manifest = self.root / sync.MANIFEST
        self.lock = self.root / sync.BASELINE
        self.source = self.root / "design/astah-uml/route.json"
        self.source.parent.mkdir(parents=True)
        shutil.copyfile(sync.ASTAH / "assets/examples/route-service.json", self.source)
        self.rows = [dict(source="design/astah-uml/route.json", image=f"kb-source/images/{view}.svg", view=view)
                     for view in ("callbacks", "installation", "internal")]
        self.rows[0]["embed_model"] = True
        self.manifest.write_text(json.dumps(self.rows))

    def test_view_selection_embedding_and_lock(self):
        sync.sync()
        baseline = json.loads(self.lock.read_bytes())["images"]
        for row in self.rows:
            record = baseline[row["image"]]
            self.assertEqual(record["view"], row["view"])
            self.assertEqual(record.get("embed_model", False), row.get("embed_model", False))
            self.assertIn("renderer_sha256", record)
            svg = sync.read_svg(self.root / row["image"])
            self.assertEqual(svg.find("{*}metadata") is not None, row.get("embed_model", False))
            self.assertEqual(svg.find("{*}title").text,
                             json.loads(self.source.read_text())["views"][row["view"]]["title"])
        sync.sync(check=True)
        with patch.object(sync.subprocess, "run", side_effect=AssertionError("unexpected renderer")):
            sync.sync(verify_only=True)
            for change in ({"view": "internal"}, {"embed_model": False}):
                self.manifest.write_text(json.dumps([dict(self.rows[0], **change), *self.rows[1:]]))
                with self.assertRaisesRegex(ValueError, "基准不符"):
                    sync.sync(verify_only=True)

    def test_download_and_renderer_changes(self):
        source = self.root / "kb-source/images/example.json"
        source.parent.mkdir(parents=True)
        shutil.copyfile(sync.ASTAH / "assets/examples/parts.json", source)
        self.rows.append(dict(source="kb-source/images/example.json", image="kb-source/images/example.svg"))
        self.manifest.write_text(json.dumps(self.rows))
        skill = self.root / "skill"
        shutil.copytree(sync.ASTAH / "scripts", skill / "scripts")
        with patch.object(sync, "ASTAH", skill):
            sync.sync()
            self.assertNotIn(b"astah-uml-model", source.with_suffix(".svg").read_bytes())
            (skill / "scripts/compare.py").write_text("")
            sync.sync(verify_only=True)
            (skill / "scripts/routing.py").write_text("")
            with self.assertRaisesRegex(ValueError, "基准不符"):
                sync.sync(verify_only=True)

    def test_invalid_selection_preserves_previous_outputs(self):
        sync.sync()
        images = [self.root / row["image"] for row in self.rows] + [self.lock]
        before = [p.read_bytes() for p in images]
        self.rows[-1]["view"] = "missing"
        self.manifest.write_text(json.dumps(self.rows))
        with self.assertRaisesRegex(ValueError, "route.json.*missing"):
            sync.sync(if_needed=True)
        self.assertEqual(before, [p.read_bytes() for p in images])

    def test_download_and_image_must_share_public_scope(self):
        src = self.root / "kb-source"
        (src / "images").mkdir(parents=True)
        self.source.rename(src / "images/route.json")
        row = dict(self.rows[0], source="kb-source/images/route.json", embed_model=False)
        self.manifest.write_text(json.dumps([row]))
        sync.sync()
        header = "---\ntitle: Route\npublish: true\nattachments: [images/route.json]\n---\n# Route\n\n"
        diagram, download = "![Route](images/callbacks.svg)\n", "[Model](images/route.json)\n"
        article = src / "route.md"
        article.write_text(header + diagram + download)
        self.assertEqual(public_files(self.root)[src], {"route.md", "images/route.json", "images/callbacks.svg"})
        article.write_text(header + diagram)
        with self.assertRaisesRegex(ValueError, "下载附件与 UML 图的公开范围不一致"):
            public_files(self.root)
        self.manifest.write_text("[]")
        (self.root / sync.LOCAL_MANIFEST).write_text(json.dumps([row]))
        article.write_text(header + download)
        with self.assertRaisesRegex(ValueError, "下载附件与 UML 图的公开范围不一致"):
            public_files(self.root)
        article.write_text(header + "Route")
        self.assertEqual(public_files(self.root)[src], {"route.md"})

    def test_invalid_options_and_split_visibility(self):
        for change in ({"view": ""}, {"view": 1}, {"embed_model": "false"}, {"embed": True},
                       {"source": "kb-source/other/example.json"}, {"source": "design/illustrations/other.json"}):
            self.manifest.write_text(json.dumps([dict(self.rows[0], **change)]))
            with self.subTest(change=change), self.assertRaises(ValueError):
                sync.load_map()
        self.manifest.write_text(json.dumps(self.rows[:1]))
        (self.root / sync.LOCAL_MANIFEST).write_text(json.dumps(self.rows[1:]))
        with self.assertRaisesRegex(ValueError, "重复登记"):
            sync.load_map()

    def test_unregistered_models(self):
        self.manifest.write_text("[]")
        with self.assertRaisesRegex(ValueError, "未登记图源"):
            sync.load_map()


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.object(sync, "ROOT", root))
        self.source = root / "design/plantuml/flow.puml"
        self.image = root / "kb-source/images/flow.svg"
        self.lock = root / sync.BASELINE
        self.source.parent.mkdir(parents=True)
        self.source.write_text("@startuml\n!theme plain\nA -> B: IRQ #1\n@enduml\n")
        row = dict(source="design/plantuml/flow.puml", image="kb-source/images/flow.svg")
        (root / sync.MANIFEST).write_text(json.dumps([row, row]))
        self.assertEqual(sync.load_map(), {self.image: self.source})

    def test_plain_rules(self):
        for label in ["IRQ #12", "Issue #128", "Issue #2026", "Core #0x400", "#define", "#include",
                      "#if", "#else", "#elif", "#undef", "#error", "#warning", "C#"]:
            item = sync.Diagram.from_fence("plantuml", f'title {label}\nparticipant "{label}" as A\nA -> B: {label}', "doc")
            self.assertIn("!theme plain\n", sync.plantuml_source(item))
            with self.assertRaisesRegex(ValueError, "!theme plain"):
                sync.plantuml_source(item, require_theme=True)
        for override in ["!theme plain", "!theme mars", "skinparam shadowing true",
                         "A -[#red]> B", "participant A #F90", 'component "A" #FF9900',
                         "A -> B: <color:red>label", "!include ./other.puml"]:
            item = sync.Diagram.from_fence("puml", "!theme plain\n" + override, "doc")
            with self.subTest(override=override), self.assertRaises(ValueError):
                sync.plantuml_source(item)
        item = sync.load_source(self.source)
        for attr in ["stop-color='red'", "flood-color='#eee'", "style='fill:rgb(0,0,255)'",
                     "style='stroke:hsl(90,40%,40%)'"]:
            with self.subTest(attr=attr), self.assertRaises(ValueError):
                sync.check_palette(ET.fromstring(f"<svg><rect {attr}/></svg>"), item)

    def test_block_comments(self):
        text = ("@startuml\n/' @startuml\n!theme mars\n!include https://example.invalid\n'/\n"
                "!theme plain /' #red '/\nA -> B: IRQ #128 /' <img:local.png> '/\n@enduml")
        self.source.write_text(text)
        item = sync.load_source(self.source)
        self.assertEqual(sync.plantuml_source(item), "@startuml\n!theme plain\nA -> B: IRQ #128\n@enduml\n")
        for invalid in ["/' unclosed", "/' ignored '/ !include local.puml", "/' note '/ !theme mars"]:
            self.source.write_text(text.replace("@enduml", invalid + "\n@enduml"))
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                sync.load_source(self.source)

    def test_plantuml_directives_and_external_inputs(self):
        body = ("' @startuml ignored\n@startuml\n!theme plain\n"
                "note right\n@Endpoint\n\\end_tx\nend note\n@enduml\n' @enduml")
        self.source.write_text(body)
        self.assertIn("@Endpoint\n\\end_tx", sync.plantuml_source(sync.load_source(self.source)))
        for syntax in ["<img:https://example.invalid/p.png>", "<img:./p.png>", "%load_json('data.json')",
                       '%getenv("HOME")', "%file_exists('a')", "[[./local.html]]", "@startuml\n@enduml"]:
            text = f"@startuml\n!theme plain\nA -> B: message\n{syntax}\n@enduml"
            with self.subTest(syntax=syntax):
                self.source.write_text(text)
                with self.assertRaises(ValueError):
                    sync.load_source(self.source)
                with self.assertRaises(ValueError):
                    sync.plantuml_source(sync.Diagram.from_fence("plantuml", text, "doc"))

    def test_daily_build_skips_unchanged_diagrams_but_restores_missing_ones(self):
        def draw(batch, destination):
            for item in batch:
                path = destination / item.path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("<svg><rect/></svg>")

        with patch.object(sync, "render_diagrams", side_effect=draw) as render, \
                patch.object(sync, "environment", return_value={}):
            sync.sync(if_needed=True)
            sync.sync(if_needed=True)
            self.assertEqual(render.call_count, 1)
            self.source.write_bytes(self.source.read_bytes() + b"\n")
            sync.sync(if_needed=True)
            self.image.unlink()
            sync.sync(if_needed=True)
            self.assertEqual(render.call_count, 3)
            sync.sync(verify_only=True)

    def test_local_diagrams_have_independent_fingerprints(self):
        manifest = sync.ROOT / sync.LOCAL_MANIFEST
        lock = sync.ROOT / sync.LOCAL_BASELINE
        source = self.source.with_name("private.puml")
        image = self.image.with_name("private.svg")
        source.write_text("@startuml\n!theme plain\nC -> D\n@enduml\n")
        manifest.write_text(json.dumps([{"source": "design/plantuml/private.puml",
                                         "image": "kb-source/images/private.svg"}]))
        self.assertEqual(sync.load_map(), {self.image: self.source, image: source})
        self.assertEqual(sync.load_map(public_only=True), {self.image: self.source})

        def draw(batch, destination):
            for item in batch:
                path = destination / item.path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("<svg><rect/></svg>")

        with patch.object(sync, "render_diagrams", side_effect=draw) as render, \
                patch.object(sync, "environment", return_value={}) as env:
            sync.sync()
            public = self.lock.read_bytes()
            self.assertNotIn(b"private", public)
            self.assertEqual(list(json.loads(lock.read_text())["images"]), ["kb-source/images/private.svg"])
            sync.sync(check=True)
            source.write_text(source.read_text() + "\n")
            with self.assertRaisesRegex(ValueError, "基准不符"):
                sync.sync(verify_only=True)
            with self.assertRaisesRegex(ValueError, "基准不符"):
                sync.sync(check=True)
            env.return_value = {"font": "changed locally"}
            sync.sync(if_needed=True)
            self.assertEqual(len(render.call_args.args[0]), 1)
            self.assertEqual(public, self.lock.read_bytes())
            sync.sync(verify_only=True)
            lock.unlink()
            with self.assertRaisesRegex(ValueError, "diagrams.local.lock.json"):
                sync.sync(verify_only=True)
            sync.sync(if_needed=True)
            self.assertTrue(lock.exists())

        # A checkout without any local inputs needs just the public lock.
        for path in (source, image, manifest, lock):
            path.unlink()
        with patch.object(sync, "render_diagrams", side_effect=AssertionError("unexpected render")):
            sync.sync(verify_only=True)
            sync.sync(if_needed=True)
        self.assertFalse(lock.exists())

    def test_local_manifest_rejects_collisions_and_unsafe_paths(self):
        manifest = sync.ROOT / sync.LOCAL_MANIFEST
        lock = sync.ROOT / sync.LOCAL_BASELINE
        for source, image in [("flow", "flow"), ("private", "flow"), ("flow", "private")]:
            manifest.write_text(json.dumps([{"source": f"design/plantuml/{source}.puml",
                                             "image": f"kb-source/images/{image}.svg"}]))
            with self.subTest(source=source, image=image), self.assertRaisesRegex(ValueError, "重复登记"):
                sync.load_map(public_only=True)
        manifest.unlink()
        lock.write_text("{}")
        with self.assertRaisesRegex(ValueError, "缺少.*diagrams.local.json"):
            sync.load_map()
        lock.unlink()
        for path in (manifest, lock):
            path.symlink_to(sync.ROOT / "missing")
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "符号链接"):
                sync.sync(if_needed=True)
            path.unlink()

    def test_strict_record_and_portable_verification(self):
        def render(batch, dest):
            for item in batch:
                path = dest / item.path
                path.parent.mkdir(parents=True)
                path.write_bytes(b'<svg><rect fill="white"/></svg>')

        with patch.object(sync, "render_diagrams", render), patch.object(sync, "environment", return_value={}):
            with self.assertRaises(ValueError):
                sync.sync(check=True, record=True)
            self.assertFalse(self.lock.exists())
            sync.sync()
            self.assertTrue(self.lock.exists())
            image = json.loads(self.lock.read_bytes())["images"]["kb-source/images/flow.svg"]
            self.assertEqual(set(image), {"source", "source_sha256", "svg_sha256"})
            self.lock.unlink()
            with self.assertRaisesRegex(ValueError, "缺少"):
                sync.sync(check=True)
            self.assertFalse(self.lock.exists())
            sync.sync(check=True, record=True)
            baseline = self.lock.read_bytes()
            self.source.write_bytes(self.source.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "基准不符"):
                sync.sync(check=True)
            self.assertEqual(self.lock.read_bytes(), baseline)
            sync.sync(check=True, record=True)
            sync.sync(check=True)

        with patch.object(sync.subprocess, "run", side_effect=AssertionError("verify launched a process")):
            sync.sync(verify_only=True)
            for file, edit, error in [(self.source, b"\n", "基准不符"),
                                      (self.image, b" ", "基准不符"),
                                      (self.image, b"<svg><script/></svg>", "script"),
                                      (self.image, b"<svg/>", "图形"),
                                      (self.image, b"<svg><rect fill='blue'/></svg>", "颜色")]:
                old = file.read_bytes()
                file.write_bytes(old + edit if not edit.strip() else edit)
                with self.subTest(file=file, edit=edit), self.assertRaisesRegex(ValueError, error):
                    sync.sync(verify_only=True)
                file.write_bytes(old)
            self.image.unlink()
            self.image.symlink_to(self.source)
            with self.assertRaisesRegex(ValueError, "符号链接"):
                sync.sync(verify_only=True)


if __name__ == "__main__":
    unittest.main()
