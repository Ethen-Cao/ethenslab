"""Vendor input isolation, assembly hand-off and round trip without supplier data or a network."""

from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from io import StringIO
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import connector_library as library  # noqa: E402
import project  # noqa: E402
import connector_mesh  # noqa: E402


class SupplierParts(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cache = self.tmp / "cache"
        self.source = self.tmp / "source.step"
        self.source.write_bytes(b"ISO-10303-21;\nEND-ISO-10303-21;\n")
        self.row = dict(next(iter(library.entries().values())), sha256=project.digest(self.source))

    def test_pinned_index(self):
        parts = library.entries()
        self.assertTrue(
            {"HFM", "H-MTD", "HSD", "FAKRA", "MATE-AX"} <= {r["family"] for r in parts.values()}
        )
        self.assertEqual(parts["AMS24D-40MZ5-Z"]["ports"], 4)
        self.assertEqual(parts["D4S20G-400A5-B"]["viewRotation"], [90, 0, 0])
        self.assertEqual(library.select(parts, ["2405707-4"], "MATE-AX"), [parts["2405707-4"]])
        for keys, family in [(["x"], None), (["2405707-4"], "HFM"), ([], "other")]:
            with self.assertRaises(ValueError):
                library.select(parts, keys, family)

    def test_supplier_change_is_not_board_approval(self):
        rows = library.entries()
        self.assertEqual(rows["2305987-1"]["ports"], 2)
        self.assertEqual(rows["1939203-4"]["ports"], 1)
        self.assertEqual(rows["2398001-2"]["code"], "B")
        self.assertEqual(rows["2398001-1"]["code"], "A")
        self.assertEqual(len(library.select(rows, [], "MATEnet")), 3)
        hrs = rows["CL0767-0276-7-57"]
        self.assertEqual(hrs["manufacturerChange"]["from"] + ".stp", hrs["member"])
        self.assertEqual(hrs["manufacturerChange"]["to"], hrs["productName"])
        self.assertEqual(hrs["usage"], library.LOCAL_ONLY)
        with patch.object(library, "build_opener") as opener:
            with self.assertRaisesRegex(ValueError, "local review"):
                library.install(hrs, cache=self.cache)
            opener.assert_not_called()
        self.assertFalse(self.cache.exists())
        idx = self.tmp / "index.json"
        project.save(idx, dict(version=1, models=[dict(hrs, usage="any")]))
        with self.assertRaisesRegex(ValueError, "local review"):
            library.entries(idx)

    def test_catalog_paths_and_origins(self):
        idx = self.tmp / "index.json"
        for change in [
            dict(mpn="../bad"),
            dict(stepUrl="https://products.rosenberger.com.example/file"),
            dict(productUrl="http://products.rosenberger.com/"),
            dict(sha256=""),
            dict(viewRotation=[0, True, 90]),
        ]:
            project.save(idx, dict(version=1, models=[dict(self.row, **change)]))
            with self.assertRaises(ValueError):
                library.entries(idx)
        project.save(idx, dict(version=1, models=[self.row] * 2))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            library.entries(idx)

    def test_html_changed_step_and_link(self):
        for data in [b"<html>access denied</html>", b"ISO-10303-21;\nother;\nEND-ISO-10303-21;"]:
            self.source.write_bytes(data)
            with self.assertRaises(ValueError):
                library.install(self.row, self.source, self.cache)
            self.assertFalse(library.folder(self.row, self.cache).exists())
        link = self.tmp / "invalid.step"
        link.symlink_to(self.source)
        with self.assertRaisesRegex(ValueError, "unsafe"):
            library.verify_step(link, self.row)

    def test_zip_selects_only_pinned_member(self):
        z = self.tmp / "supplier.zip"
        row = dict(self.row, member="sample.stp")
        with ZipFile(z, "w") as f:
            f.writestr("../escape", b"bad")
            f.write(self.source, row["member"])
        path = library.install(row, z, self.cache)
        self.assertFalse((self.tmp / "escape").exists())
        self.assertEqual((path / library.STEP).read_bytes(), self.source.read_bytes())
        with self.assertRaisesRegex(ValueError, "member"):
            library.install(dict(row, member="missing"), z, self.cache)
        with self.assertRaisesRegex(ValueError, "hash"):
            library.install(dict(row, sha256="0" * 64), z, self.cache)

        with self.assertRaisesRegex(ValueError, "archive hash"):
            library.install(dict(row, archiveSha256="0" * 64), z, self.cache)

    def cached_fixture(self):
        folder = library.install(self.row, self.source, self.cache)
        (folder / library.MODEL).write_bytes(b"mesh fixture")
        stats = dict(
            mpn=self.row["mpn"],
            display=library.material(self.row),
            stepSha256=project.digest(self.source),
            meshSha256=project.digest(folder / library.MODEL),
            meshQuality={"reviewSuggested": False},
            meshRecipe=library.recipe(
                library.cad_tools() or {"cadquery": "fixture", "cadquery-ocp": "fixture"}
            ),
        )
        stats["reportSha256"] = library.report_digest(stats)
        project.save(folder / "model.json", stats)
        return folder, stats

    def use_workspace(self):
        home, bundled = self.tmp / "private", self.tmp / "bundled"
        self.enterContext(patch.object(library.workspace, "HOME", home))
        self.enterContext(patch.object(library.workspace, "roots", return_value=(home, bundled)))
        self.cache = bundled / "connectors"
        return home

    def cli(self, command):
        key = self.row["mpn"]
        with (
            patch.object(sys, "argv", ["connector_library.py", command, key]),
            patch.object(library, "entries", return_value={key: self.row}),
            redirect_stdout(StringIO()) as output,
            redirect_stderr(StringIO()) as errors,
        ):
            status = library.main()
        return status, output.getvalue(), errors.getvalue()

    def test_list_distinguishes_legacy_install_from_partial_new_cache(self):
        self.use_workspace()
        legacy = library.install(self.row, self.source, self.cache)
        self.assertTrue((legacy / "metadata.json").is_file())
        status, output, errors = self.cli("list")
        self.assertEqual((status, output.split()[3], errors), (0, "cached", ""))
        self.cached_fixture()
        self.assertEqual(self.cli("list")[1].split()[3], "ready")
        mesh = library._mesh_destination(self.row)
        mesh.mkdir(parents=True)
        project.save(mesh / "metadata.json", {})
        result = self.cli("list")
        self.assertEqual(result, self.cli("check"))
        self.assertEqual(result[:2], (1, ""))
        self.assertIn("stale index entry", result[2])

    def test_list_rejects_dangling_links_in_new_cache_even_with_valid_fallback(self):
        self.use_workspace()
        self.cached_fixture()
        mesh = library._mesh_destination(self.row)
        mesh.mkdir(parents=True)
        for name in ("metadata.json", "model.json", library.MODEL):
            with self.subTest(name=name):
                (mesh / name).symlink_to("missing")
                result = self.cli("list")
                self.assertEqual(result, self.cli("check"))
                self.assertEqual(result[:2], (1, ""))
                self.assertIn("symlinked", result[2])
                (mesh / name).unlink()

    def test_workspace_install_and_stage_protect_both_stores(self):
        home = self.use_workspace()
        source = library.install(self.row, self.source)
        self.assertTrue(source.is_relative_to(home / "connectors"))
        self.assertEqual([file.name for file in source.iterdir()], [library.STEP])
        self.assertFalse(self.cache.exists())
        with patch.object(library, "check"):
            for path in (self.cache, home / "connectors", home / "cache/connectors"):
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, "cannot stage"):
                    library.stage(self.row, path / "study")
            study = home / "projects/study/src"
            part = library.stage(self.row, study)["part"]
            self.assertEqual((study / part["shape"]["file"]).read_bytes(), self.source.read_bytes())

    def test_existing_cache_is_read_only_and_corruption_does_not_fall_back(self):
        home = self.use_workspace()
        original, stats = self.cached_fixture()
        self.assertEqual(library.folder(self.row), original)
        self.assertEqual(library.mesh_folder(self.row), original)
        self.assertEqual(library.check(self.row), stats)
        self.assertFalse(home.exists())
        mesh = home / "cache" / original.relative_to(self.cache.parent)
        mesh.mkdir(parents=True)
        shutil.copyfile(original / library.MODEL, mesh / library.MODEL)
        self.assertEqual(library.mesh_folder(self.row), mesh)
        with self.assertRaises(FileNotFoundError):
            library.check(self.row)
        for name in ("metadata.json", "model.json"):
            shutil.copyfile(original / name, mesh / name)
        self.assertEqual(library.check(self.row), stats)
        (mesh / library.MODEL).write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "modified GLB"):
            library.check(self.row)
        self.assertEqual(library.check(self.row, self.cache), stats)
        source = home / original.relative_to(self.cache.parent)
        source.mkdir(parents=True)
        (source / library.STEP).write_text("wrong")
        with self.assertRaisesRegex(ValueError, "STEP"):
            library.check(self.row)

    def test_workspace_writes_cannot_follow_links_into_another_store(self):
        home = self.use_workspace()
        home.mkdir()
        self.cache.mkdir(parents=True)
        for name in ("cache", "connectors"):
            (home / name).symlink_to(self.cache, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlinked"):
            library.install(self.row, self.source)
        with self.assertRaisesRegex(ValueError, "symlinked"):
            library._mesh_destination(self.row)
        self.assertFalse(list(self.cache.iterdir()))

    def test_old_recipe_requires_both_exact_algorithms_and_matching_parameters(self):
        current = library.recipe({"cadquery": "fixture", "cadquery-ocp": "fixture"})
        for key in (
            "66c7ee34b3ba8ed61b331d10d58010b9c4b9cecd36d477588ac5bb4faaa234e5",
            "1edbef59f1c7059bfaf58ed6bf435affd757438d60152e8236982181e7b75524",
        ):
            old = dict(current, algorithmSha256=key)
            self.assertTrue(library._same_recipe(old, current))
            for change in (dict(algorithmSha256="0" * 64), dict(tools={}), dict(relativeDeflection=1)):
                self.assertFalse(library._same_recipe(old, dict(current, **change)))
                self.assertFalse(library._same_recipe(dict(old, **change), current))

    def test_recipe_ignores_layout_but_detects_producer_changes(self):
        original = library.getsource
        current = library.recipe({})

        def edited_recipe(replacement):
            def edited(obj):
                source = original(obj)
                return source.replace("return stats", replacement) if obj is library.prepare else source

            with patch.object(library, "getsource", side_effect=edited):
                return library.recipe({})

        self.assertEqual(edited_recipe("# Added comment\n\n    return  (stats)"), current)
        changed = edited_recipe("return None")
        self.assertNotEqual(changed, current)
        for key in library._LEGACY_SOURCE_HASHES:
            self.assertFalse(library._same_recipe(dict(current, algorithmSha256=key), changed))

    def test_recipe_and_diagnostics_invalidate_cache(self):
        folder, stats = self.cached_fixture()
        with patch.object(library, "cad_tools", return_value=None):
            self.assertEqual(library.check(self.row, self.cache), stats)
        with patch.object(
            library, "cad_tools", return_value={"cadquery": "changed", "cadquery-ocp": "changed"}
        ):
            with self.assertRaisesRegex(ValueError, "stale mesh"):
                library.check(self.row, self.cache)
        with patch("connector_step.RELATIVE_DEFLECTION", 0.5):
            with self.assertRaisesRegex(ValueError, "stale mesh"):
                library.check(self.row, self.cache)
        stats["meshQuality"]["reviewSuggested"] = True
        project.save(folder / "model.json", stats)
        with self.assertRaisesRegex(ValueError, "diagnostics"):
            library.check(self.row, self.cache)
        stats.pop("meshRecipe")
        project.save(folder / "model.json", stats)
        with self.assertRaisesRegex(ValueError, "run prepare"):
            library.check(self.row, self.cache)
        self.assertEqual(project.digest(folder / library.STEP), self.row["sha256"])

    def test_stage_does_not_overwrite(self):
        folder, _ = self.cached_fixture()
        root = self.tmp / "study"
        item = library.stage(self.row, root, self.cache)
        self.assertEqual(item["source"]["review"], "pending")
        part = item["part"]
        self.assertEqual(part["precision"], "proxy")
        shape = part["shape"]
        project.shape_check(shape, root, "J1")
        path = root / shape["file"]
        path.write_bytes(b"private")
        with self.assertRaisesRegex(ValueError, "checksum"):
            project.shape_check(shape, root, "J1")
        with self.assertRaises(ValueError):
            library.stage(self.row, root, self.cache)
        self.assertEqual(path.read_bytes(), b"private")
        (folder / library.MODEL).write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "GLB"):
            library.check(self.row, self.cache)

    @unittest.skipUnless(find_spec("cadquery"), "OCCT is optional")
    def test_prepare_writes_only_to_private_mesh_cache(self):
        import cadquery as cq

        home = self.use_workspace()
        cq.exporters.export(cq.Workplane().box(2, 3, 4), str(self.source))
        row = dict(self.row, sha256=project.digest(self.source))
        source = library.install(row, self.source, self.cache)
        original = {p.name: p.read_bytes() for p in source.iterdir()}
        stats = library.prepare(row)
        self.assertEqual(library.check(row), stats)
        self.assertEqual({p.name: p.read_bytes() for p in source.iterdir()}, original)
        mesh = library.mesh_folder(row)
        self.assertTrue(mesh.is_relative_to(home / "cache/connectors"))
        self.assertEqual({p.name for p in mesh.iterdir()}, {"model.json", "model.glb", "metadata.json"})
        self.assertFalse((home / "connectors").exists())

    @unittest.skipUnless(find_spec("cadquery"), "OCCT is optional")
    def test_real_mesh_colour_scale_and_rotation(self):
        import cadquery as cq
        import connector_step
        import geometry

        asm = cq.Assembly()
        for i, rgb in enumerate(((1, 0, 0), (0, 1, 0))):
            asm.add(
                cq.Workplane().box(2, 3, 4).val(),
                name=f"block{i}",
                color=cq.Color(*rgb),
                loc=cq.Location(cq.Vector(i * 6, 0, 0)),
            )
        asm.export(str(self.source))
        row = dict(self.row, sha256=project.digest(self.source), viewRotation=[90, 0, 0])
        library.install(row, self.source, self.cache)
        stat = library.prepare(row, self.cache)
        self.assertEqual(stat["solids"], 2)
        self.assertEqual(stat["meshQuality"]["singleSidedEdges"], 0)
        self.assertFalse(stat["meshQuality"]["reviewSuggested"])
        self.assertEqual(stat["meshQuality"]["triangles"], 24)
        with patch("connector_mesh.measure", side_effect=ValueError("bad stream")):
            with self.assertRaisesRegex(ValueError, "bad stream"):
                library.prepare(row, self.cache)
        self.assertEqual(library.check(row, self.cache), stat)
        self.assertEqual(stat["dimensionsMM"], [8, 3, 4])
        self.assertEqual(library.check(row, self.cache), stat)
        streams, rotated = connector_step.load(self.source, row["viewRotation"])
        self.assertEqual(rotated["dimensionsMM"], [8, 4, 3])
        self.assertEqual({key for key, *_ in streams}, {"cadFF0000", "cad00FF00"})
        self.assertEqual(sum(rotated["faceColours"].values()), 12)
        shape = library.step_shape(row, self.source.name, True)
        self.assertEqual(len(geometry.cad_shape(shape, self.tmp).Solids()), 2)


class MeshIncidence(unittest.TestCase):
    def test_merge_materials_by_distance_and_report_boundary(self):
        # Two independently indexed material primitives share a seam across adjacent grid cells.
        def triangles(delta):
            yield [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [0, 1, 2]
            yield [(0, 1 + delta, 0), (1 - delta, 0, 0), (1, 1, 0)], [0, 1, 2]

        near = connector_mesh.incidence(triangles(4e-6))
        self.assertEqual(near["singleSidedEdges"], 4)
        self.assertTrue(near["reviewSuggested"])
        far = connector_mesh.incidence(triangles(1.2e-5))
        self.assertEqual(far["singleSidedEdges"], 6)

    def test_transitive_weld_and_edge_multiplicity(self):
        stream = (
            [(0, 0, 0), (1, 0, 0), (0, 1, 0), (2, 0, 0), (1.5e-5, 0, 0), (0.8e-5, 0, 0)],
            [0, 1, 2, 1, 0, 3, 3, 4, 1, 0, 4, 2],
        )
        result = connector_mesh.incidence([stream])
        self.assertEqual(result["collapsedTriangles"], 1)
        self.assertEqual(result["overSubscribedEdges"], 1)
        self.assertEqual(result["singleSidedEdges"], 2)
        self.assertTrue(result["reviewSuggested"])
        with self.assertRaisesRegex(ValueError, "weld tolerance"):
            connector_mesh.incidence([stream], 0)
