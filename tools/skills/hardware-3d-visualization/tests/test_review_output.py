"""Standalone image review, optional tooling and packaging boundaries."""

from base64 import b64encode
import contextlib
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import connector_views  # noqa: E402
import doctor  # noqa: E402
import movie  # noqa: E402
import privacy  # noqa: E402
import review_output  # noqa: E402


def chunk(tag, body):
    return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))


def png(label=b"clear"):
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">2I5B", 1, 1, 8, 0, 0, 0, 0))
        + chunk(b"zTXt", b"Title\0\0" + zlib.compress(label))
        + chunk(b"IDAT", zlib.compress(b"\0\0"))
        + chunk(b"IEND", b"")
    )


def packed_glb(raw, model):
    text = json.dumps(model).encode()
    text += b" " * (-len(text) % 4)
    chunk = struct.pack("<I4s", len(raw), b"BIN\0") + raw
    return (
        struct.pack("<4sIII4s", b"glTF", 2, 20 + len(text) + len(chunk), len(text), b"JSON")
        + text
        + chunk
    )


class MeshDisclosure(unittest.TestCase):
    def setUp(self):
        # Adjacent Z and X are 0.000775 and 0.01546578. Their bytes include "K:/d}<".
        self.raw = (
            struct.pack("<fff", 0.01, 0.02, 0.000775)
            + bytes.fromhex("2f647d3c")
            + struct.pack("<ff", 0.02, -0.000775)
        )
        z = struct.unpack_from("<f", self.raw, 8)[0]
        self.attr = dict(
            bufferView=0, componentType=5126, count=2, type="VEC3", min=[0, 0, -z], max=[0.04, 0.04, z]
        )
        self.view = dict(buffer=0, byteOffset=0, byteLength=len(self.raw), target=34962)
        self.model = dict(
            asset={"version": "2.0"},
            meshes=[dict(primitives=[dict(attributes={"POSITION": 0})])],
            buffers=[dict(byteLength=len(self.raw))],
            bufferViews=[self.view],
            accessors=[self.attr],
        )

    def inspect(self, raw=None, private=()):
        data = packed_glb(self.raw if raw is None else raw, self.model)
        return privacy.inspect_bytes("product.glb", data, private)

    def test_glb_and_embedded_viewer_identify_numeric_coincidence(self):
        self.assertIn("drive-path", privacy.markers(self.raw))
        self.assertEqual(self.inspect(), set())
        glb = packed_glb(self.raw, self.model)
        page = privacy.MODEL + json.dumps({"glb": b64encode(glb).decode()}).encode() + b"</script>"
        self.assertEqual(privacy.inspect_bytes("viewer.html", page, ()), set())
        self.assertIn("private-term", self.inspect(private=(b"k:/d}",)))

    def test_glb_declaration_must_match_geometry(self):
        for obj, fields in [
            (self.model, {"meshes": []}),
            (self.model, {"images": [{"bufferView": 0}]}),
            (self.view, {"byteOffset": 4}),
            (self.view, {"byteStride": 16}),
            (self.view, {"target": 34963}),
            (self.attr, {"count": 3}),
            (self.attr, {"componentType": 5125}),
            (self.attr, {"sparse": {}}),
            (self.attr, {"type": "SCALAR"}),
            (self.attr, {"max": [1, 1, 1]}),
            (self.attr, {"bufferView": 1}),
        ]:
            with self.subTest(fields=fields), patch.dict(obj, fields):
                self.assertIn("drive-path", self.inspect())
        self.assertIn("drive-path", self.inspect(struct.pack("<f", float("nan")) + self.raw[4:]))
        self.assertIn("drive-path", self.inspect(self.raw + b"\0" * 4))

    def test_declared_geometry_keeps_paths_in_labels_and_binary(self):
        for path in (b"C:/A\0", b"C:\\work\\file\0", b"K:/d}<", b"\\\\host\\dir\0"):
            self.assertIn("drive-path", self.inspect(path.ljust(24, b"\0")))
        self.assertIn("host-path", self.inspect(b"/home/owner\0".ljust(24, b"\0")))
        self.assertIn("drive-path", self.inspect(self.raw[:16] + b"C:/file\0"))
        self.model["extras"] = {"path": "C:\\work\\file"}
        self.assertIn("drive-path", self.inspect())


class StandaloneReviews(unittest.TestCase):
    def setUp(self):
        work = self.enterContext(TemporaryDirectory())
        self.root = Path(work)
        self.dest = self.root / "review"
        self.enterContext(patch.dict(os.environ, HARDWARE_3D_PRIVATE_TERMS=""))

    def test_orbit_keyframes_check_count_dimensions_and_private_metadata(self):
        self.dest.mkdir()
        report = dict(motion=dict(width=1, height=1))
        (self.dest / "motion.json").write_text("{}")
        for i in range(7):
            (self.dest / f"{i}.png").write_bytes(png())
        with self.assertRaisesRegex(ValueError, "eight"):
            movie._probe_report(self.dest, report)
        (self.dest / "7.png").write_bytes(png(b"/home/owner"))
        with self.assertRaisesRegex(ValueError, "dimensions"):
            movie._probe_report(self.dest, dict(motion=dict(width=2, height=1)))
        with self.assertRaisesRegex(ValueError, "host-path"):
            movie._probe_report(self.dest, report)
        (self.dest / "probe.json").unlink()
        (self.dest / "7.png").write_bytes(png())
        movie._probe_report(self.dest, report)
        self.assertEqual(len(report["outputs"]), 9)

    def test_sandbox_scopes_relative_font_cache_and_restores_after_failure(self):
        origin = Path.cwd()
        home = os.getenv("HOME")
        with self.assertRaisesRegex(ValueError, "interrupted"):
            with review_output.review_set(self.dest, ["front.png"]) as work:
                self.assertNotEqual(Path.cwd(), origin)
                self.assertTrue(Path(os.environ["XDG_CACHE_HOME"]).is_relative_to(Path.cwd()))
                cache = Path("../../var/cache/fontconfig").resolve()
                cache.mkdir(parents=True)
                (work / "front.png").write_bytes(png())
                raise ValueError("interrupted")
        self.assertEqual(Path.cwd(), origin)
        self.assertEqual(os.getenv("HOME"), home)
        self.assertFalse(cache.exists())
        self.assertFalse(self.dest.exists())

    def test_pdf_export_only_writes_new_image(self):
        source = self.root / "sheet.pdf"
        source.touch()
        out = self.root / "proof.png"

        def poppler(command, *, cwd, env, check):
            self.assertTrue(check)
            self.assertEqual(command[:6], ["pdftoppm", "-f", "2", "-singlefile", "-scale-to", "720"])
            self.assertTrue(Path(env["HOME"]).is_relative_to(cwd))
            self.tmp = cwd.parents[1]
            (self.tmp / "var/cache/fontconfig").mkdir(parents=True)
            Path(command[-1]).with_suffix(".png").write_bytes(png())

        with patch.object(review_output.subprocess, "run", side_effect=poppler):
            review_output.pdf_page(source, out, 2, 720)
            self.assertFalse(self.tmp.exists())
            self.assertEqual(out.read_bytes(), png())
            with self.assertRaises(ValueError):
                review_output.pdf_page(source, out, 2, 720)

    def test_allowlist_does_not_relax_assembly_validation(self):
        with review_output.review_set(self.dest, ["front.png", "views.json"]) as work:
            (work / "front.png").write_bytes(png())
            (work / "views.json").write_text("{}")
        self.assertEqual(privacy.scan(self.dest)["status"], "blocked")
        names = ["front.png", "views.json"]
        self.assertEqual(privacy.scan_review(self.dest, names)["status"], "passed")
        self.assertEqual(privacy.scan_review(self.dest, names + ["missing.png"])["status"], "blocked")
        link = self.dest / "linked.png"
        link.symlink_to("front.png")
        self.assertEqual(privacy.scan_review(self.dest, names + ["linked.png"])["status"], "blocked")
        with self.assertRaises(ValueError):
            privacy.scan_review(self.dest, ["../front.png"])

    def test_compressed_png_and_escaped_labels_block_delivery(self):
        (self.root / "words").write_text("NoShare\n")
        with contextlib.chdir(self.root), patch.dict(os.environ, HARDWARE_3D_PRIVATE_TERMS="words"):
            for label, record in [(b"NoShare", "{}"), (b"clear", r'{"label":"No\u0053hare"}')]:
                with self.assertRaisesRegex(ValueError, "private-term") as caught:
                    with review_output.review_set(self.dest, ["sheet.png", "labels.json"]) as work:
                        (work / "sheet.png").write_bytes(png(label))
                        (work / "labels.json").write_text(record)
                self.assertNotIn("NoShare", str(caught.exception))
                self.assertFalse(self.dest.exists())

    def test_review_png_checks_structure_and_pixels_without_relaxing_metadata(self):
        self.dest.mkdir()
        name = "front.png"
        target = self.dest / name
        signature = b"\x89PNG\r\n\x1a\n"

        def header(w=1, h=1, color=0):
            return chunk(b"IHDR", struct.pack(">2I5B", w, h, 8, color, 0, 0, 0))

        head = header()
        end = chunk(b"IEND", b"")
        compressed = zlib.compress(b"\0\0")
        data = chunk(b"IDAT", compressed)
        a, b = chunk(b"IDAT", compressed[:2]), chunk(b"IDAT", compressed[2:])
        note = chunk(b"tEXt", b"Title\0clear")
        palette = chunk(b"PLTE", b"\x80\x80\x80")

        def bad_crc(part):
            return part[:-1] + bytes([part[-1] ^ 1])

        for image in (
            head + data + end,
            head + note + a + b + end,
            header(color=3) + palette + data + end,
        ):
            target.write_bytes(signature + image)
            privacy.require_clean(privacy.scan_review(self.dest, [name]))
        for index, image in enumerate(
            (
                end,
                head + end,
                head + head + data + end,
                note + head + data + end,
                header(w=0) + data + end,
                header(h=0) + data + end,
                header(w=2**31) + data + end,
                header(h=2) + data + end,
                header(color=3) + data + end,
                header(color=3) + data + palette + end,
                head + a + note + b + end,
                head + chunk(b"IDAT", b"") + end,
                head + chunk(b"IDAT", b"bad") + end,
                head + chunk(b"IDAT", zlib.compress(b"\x05\0")) + end,
                head + data,
                head + data + end + end,
                head + data + chunk(b"IEND", b"invalid"),
                bad_crc(head) + data + end,
                head + bad_crc(data) + end,
                head + data + bad_crc(end),
                head + bad_crc(note) + data + end,
            )
        ):
            with self.subTest(index=index):
                target.write_bytes(signature + image)
                self.assertEqual(privacy.scan_review(self.dest, [name])["status"], "blocked")
        # Historical build fixtures may be metadata-only. Only review images require pixels.
        self.assertEqual(privacy.inspect_bytes(name, signature + end, ()), set())

    def test_connector_cli_runs_both_poses_in_separate_batches(self):
        def photo(row, args, path):
            path.write_bytes(png())
            return {"mpn": row["mpn"], "pngSha256": sha256(png()).hexdigest()}

        with (
            patch.object(connector_views.library, "entries", return_value={"TEST": {"mpn": "TEST"}}),
            patch.object(connector_views.render, "load_engine"),
            patch.object(connector_views, "photograph", side_effect=photo),
            contextlib.redirect_stdout(StringIO()),
        ):
            for extra in ([], ["--front"]):
                with patch.object(
                    sys, "argv", ["connector_views", "TEST", "--out", str(self.dest), *extra]
                ):
                    connector_views.main()
            self.assertEqual(len(list(self.dest.iterdir())), 4)
            with (
                patch.object(sys, "argv", ["connector_views", "TEST", "--out", str(self.dest)]),
                contextlib.redirect_stderr(StringIO()),
                self.assertRaises(SystemExit),
            ):
                connector_views.main()

    @unittest.skipUnless(shutil.which("node"), "optional Node runtime")
    def test_sheet_cli_rejects_duplicate_models_before_browser_launch(self):
        key = "AMS29D-40MZ5-E"
        result = subprocess.run(
            [
                "node",
                ROOT / "viewer/connector-sheet.mjs",
                "--input",
                self.root,
                "--out",
                self.root / "bad.png",
                key,
                key,
            ],
            capture_output=True,
            timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"different indexed connectors", result.stderr)
        self.assertFalse((self.root / "bad.png").exists())

    def test_delivery_requires_permission_for_new_and_legacy_step_builds(self):
        model = self.root / "product.glb"
        model.write_bytes(b"model")
        outputs = {model.name: sha256(model.read_bytes()).hexdigest()}
        for number, data in enumerate(({"distribution": "local-only"}, {"inputs": {"STEP/J1": "hash"}})):
            (self.root / "manifest.json").write_text(json.dumps(data))
            output = self.root.parent / (self.root.name + str(number) + ".zip")
            self.addCleanup(output.unlink, missing_ok=True)
            with self.assertRaisesRegex(ValueError, "allow-redistribution"):
                privacy.bundle(self.root, outputs, output)
            self.assertFalse(output.exists())
            privacy.bundle(self.root, outputs, output, allow_redistribution=True)
            self.assertTrue(output.exists())

        # An unrestricted main build must not imply permission for a separate video.
        main = self.root / "main"
        video = self.root / "video"
        main.mkdir()
        video.mkdir()
        (main / "manifest.json").write_text("{}")
        source = video / "manifest.json"
        source.write_text('{"distribution":"local-only"}')
        merged = self.root / "merged.zip"
        with self.assertRaisesRegex(ValueError, "allow-redistribution"):
            privacy.bundle(main, outputs, merged, video=(video, "hash"), offline=True)
        source.write_text('{"distribution":"unknown"}')
        with self.assertRaisesRegex(ValueError, "unknown distribution"):
            privacy.bundle(main, outputs, merged, video=(video, "hash"), allow_redistribution=True)
        self.assertFalse(merged.exists())

    def test_diagnostics_distinguish_missing_core_and_optional_tools(self):
        with (
            patch.object(doctor.shutil, "which", return_value=None),
            patch.object(doctor, "probe") as probe,
            patch.dict(os.environ, BPY_PYTHON="/tmp/no-such-bpy"),
        ):
            report = doctor.diagnose()
            self.assertFalse(report["allReady"])
            self.assertFalse(report["checks"]["cadquery"]["ready"])
            self.assertNotIn("/tmp/no-such-bpy", json.dumps(report))
            self.assertIn("BPY_PYTHON", report["checks"]["bpy"]["hint"])
            with patch.object(doctor, "ROOT", self.root):
                self.assertFalse(doctor.diagnose()["coreReady"])
            probe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
