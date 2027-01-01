"""Regression checks for generated media, local-only records and shareable archives."""

from base64 import b64encode
import gzip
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
from urllib.parse import quote
from zipfile import ZipFile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import audit  # noqa: E402
import privacy  # noqa: E402
import project  # noqa: E402


def glb(name="generic"):
    chunk = json.dumps({"asset": {"version": "2.0", "generator": name}}).encode()
    chunk += b" " * (-len(chunk) % 4)
    return struct.pack("<4sIII4s", b"glTF", 2, 20 + len(chunk), len(chunk), b"JSON") + chunk


def png(kind, text):
    def chunk(key, data):
        return struct.pack(">I", len(data)) + key + data + struct.pack(">I", zlib.crc32(key + data))

    return b"\x89PNG\r\n\x1a\n" + chunk(kind, text) + chunk(b"IEND", b"")


def block(code, payload, sdna=0, count=1):
    return struct.pack("<4sIQQQ", code, sdna, 0, len(payload), count) + payload


def blender5(payload, *, owner=b"ME", label=b"position\0", sdna=0, count=1, extra=b""):
    """Minimal framing fixture for the Blender 5 block walker, not a scene."""
    return (
        b"BLENDER17-01v0500"
        + block(owner, b"id", 7)
        + block(b"DATA", label)
        + block(b"DATA", payload, sdna, count)
        + extra
        + block(b"DNA1", b"SDNANAME")
        + block(b"ENDB", b"", count=0)
    )


def position_block(index):
    data = bytearray(struct.pack("<12f", *(i * 0.001 for i in range(1, 13))))
    data[index - 1 : index + 5] = b"\x11q:/z\0"
    return bytes(data)


class DisclosureTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "build"
        self.out.mkdir()
        self.blend = self.out / "product.blend"
        env = patch.dict(os.environ, {"HARDWARE_3D_PRIVATE_TERMS": ""})
        env.start()
        self.addCleanup(env.stop)

    def save_manifest(self, **extra):
        project.save(
            self.out / "manifest.json",
            dict(status="complete", outputs=audit.inventory(self.out), **extra),
        )

    def fail_scan(self, reason):
        report = privacy.scan(self.out)
        self.assertEqual(report["status"], "blocked")
        self.assertIn(reason, {r["reason"] for r in report["findings"]})
        self.assertNotIn("example-person", json.dumps(report))
        with self.assertRaises(ValueError):
            privacy.require_clean(report)

    def test_mp4_fragments_require_complete_avc_picture_framing(self):
        def box(kind, data):
            return struct.pack(">I4s", len(data) + 8, kind) + data

        def clip(payload, header=0x65, title=b""):
            return (
                box(b"ftyp", b"isom")
                + box(b"moov", box(b"avcC", b"") + title)
                + box(b"mdat", struct.pack(">IB", len(payload) + 1, header) + payload)
            )

        token = b"\x05D:\\ABC<\xf1"
        movie = clip(token)
        self.assertIn("drive-path", privacy.markers(movie))
        self.assertFalse(privacy.inspect_bytes("demo.mp4", movie, ()))
        spaces = b"\x04E:/ \0\xf8"
        self.assertFalse(privacy.inspect_bytes("demo.mp4", clip(spaces), ()))
        fragment = b"\x10F:/ab\\\x98"
        self.assertFalse(privacy.inspect_bytes("demo.mp4", clip(fragment, header=0x41), ()))
        self.assertIn("drive-path", privacy.markers(clip(fragment)))
        self.assertIn("private-term", privacy.inspect_bytes("demo.mp4", clip(fragment), (b"ab",)))
        for data in (
            clip(fragment, header=6),
            clip(token, title=fragment),
            clip(fragment)[:-1],
            clip(b"\x10F:/ab\\doc.txt\0"),
            clip(b"\x10F:/ab\\" + "标记.png".encode()),
            clip(b"\x10F:/ab\\\0"),
            clip(b" F:/ab\\\x98"),
            movie[:-1],
            movie + b"bad",
            clip(spaces, header=6),
            clip(b"\x04E:/a\0\xf8"),
            clip(token, header=6),  # supplemental data
            clip(token, title=token),
            clip(b"\x05D:\\ABC\0\xf1"),
            clip(b"\x05D:\\ABC\\notes.txt\0"),
            clip(b" C:/path<\xf1"),
        ):
            self.assertIn("drive-path", privacy.inspect_bytes("demo.mp4", data, ()))
        self.assertIn("private-term", privacy.inspect_bytes("demo.mp4", movie, (b"abc",)))
        self.assertIn("host-path", privacy.inspect_bytes("demo.mp4", clip(b"/home/studio/"), ()))

    def test_short_avc_token_requires_a_decoded_picture_change(self):
        def box(kind, payload):
            return struct.pack(">I4s", 8 + len(payload), kind) + payload

        def clip(token=b"R:/TZ'", header=0x65):
            avcc = b"\x01\x64\0\x33\xff\xe1\0\2\x67\x80\1\0\2\x68\x80"
            unit = bytes([header]) + b"\0" * 80 + token + b"\x01" * 80
            return (
                box(b"ftyp", b"isom")
                + box(b"moov", box(b"avcC", avcc))
                + box(b"mdat", struct.pack(">I", len(unit)) + unit)
            )

        payload = clip()
        digest = subprocess.CompletedProcess([], 0, b"SHA256=a", b"")
        changed = subprocess.CompletedProcess([], 0, b"SHA256=b", b"")
        failure = subprocess.CompletedProcess([], 1, b"", b"invalid input")
        calls = []

        def decode(cmd, **opts):
            calls.append(bytes(opts["input"]))
            self.assertIn("pipe:0", cmd)
            return digest if len(calls) == 1 else changed

        with patch.object(privacy.subprocess, "run", side_effect=decode):
            self.assertFalse(privacy.inspect_bytes("demo.mp4", payload, ()))
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1], calls[0].replace(b"R:/TZ'", b"R;/TZ'"))
        self.assertEqual(payload, clip())
        token = b"\xd4" + rb"\\AB\1" + b"*"
        with patch.object(privacy.subprocess, "run", side_effect=[digest, changed] * 3) as run:
            self.assertFalse(privacy.inspect_bytes("demo.mp4", clip(token), ()))
            self.assertEqual(run.call_count, 6)
        for index in range(3):
            with patch.object(
                privacy.subprocess, "run", side_effect=[digest, changed] * index + [digest, digest]
            ):
                self.assertIn("drive-path", privacy.inspect_bytes("demo.mp4", clip(token), ()))
        shortest = rb"|\\A\B=" + b"\x03"
        multibyte = b"\xd7" + r"\\2\mü".encode() + b"\x19\xfe"
        for suspect, count in ((shortest, 5), (multibyte, 7)):
            results = [digest, changed] * count
            with patch.object(privacy.subprocess, "run", side_effect=results) as run:
                self.assertFalse(privacy.inspect_bytes("demo.mp4", clip(suspect), ()))
                self.assertEqual(run.call_count, 2 * count)
                streams = [bytes(c.kwargs["input"]) for c in run.call_args_list[1::2]]
                for i, stream in enumerate(streams, 1):
                    expected = bytearray(suspect)
                    expected[i] ^= 1
                    self.assertIn(bytes(expected), stream)
            for i in range(count):
                with patch.object(
                    privacy.subprocess, "run", side_effect=[digest, changed] * i + [digest, digest]
                ):
                    self.assertIn("drive-path", privacy.inspect_bytes("demo.mp4", clip(suspect), ()))
        with patch.object(privacy.subprocess, "run") as decoder:
            for bad in (
                clip(shortest, header=6),
                clip(shortest[1:]),
                clip(shortest.replace(b"=", b";")),
                clip(shortest.replace(b"=", b",")),
                clip(shortest[:-1] + b"\0"),
                clip(shortest[:-1] + b"\n"),
                clip(shortest[:-2] + rb"\file"),
                clip(shortest.replace(b"B", b"BC")),
                clip(shortest[:-1] + b"plain"),
                clip(multibyte, header=6),
                clip(multibyte[1:]),
                clip(multibyte[:-1] + b"a"),
                clip(multibyte[:-2] + b"\x00\xfe"),
                clip(multibyte[:-2] + rb"\file"),
                clip(multibyte.replace(b"m", b".")),
                clip(token, header=6),
                clip(token, header=1),
                clip(token)[:-1],
                clip(token[1:]),
                clip(token[:-1] + b"\0"),
                clip(token[:-1] + rb"\file"),
                clip(token[:-1] + b".mp4*"),
                clip(token[:-1] + b"longer*"),
            ):
                self.assertIn("drive-path", privacy.inspect_bytes("demo.mp4", bad, ()))
            self.assertIn("drive-path", privacy.inspect_bytes("file.bin", clip(token), ()))
            decoder.assert_not_called()
        for results in (
            [digest, digest],
            [failure],
            [digest, failure],
            [OSError()],
            [subprocess.TimeoutExpired("ffmpeg", 15)],
        ):
            with patch.object(privacy.subprocess, "run", side_effect=results):
                self.assertIn("drive-path", privacy.inspect_bytes("demo.mp4", payload, ()))
        with patch.object(privacy.subprocess, "run") as decoder:
            for data in (
                clip(header=6),
                clip(header=1),
                clip(b"R:/z.a\0"),
                clip(b"R:/dir/file\0"),
                clip(b"R:/notes\0"),
                payload[:-1],
            ):
                self.assertIn("drive-path", privacy.inspect_bytes("demo.mp4", data, ()))
            decoder.assert_not_called()

    def test_drive_fragment_requires_a_complete_blender5_mesh(self):
        # Cover both an in-vertex and a cross-vertex coincidence. Neither
        # requires repeated coordinates or a fixed offset in the vertex.
        for index in (2, 10, 15):
            data = position_block(index)
            self.assertIn("drive-path", privacy.markers(data))
            self.blend.write_bytes(blender5(data))
            privacy.require_clean(privacy.scan(self.out))

        hit = position_block(10)
        valid = blender5(hit)
        for stream in (
            valid.replace(b"v0500", b"v0600"),
            valid.replace(b"17-01", b"17-02"),
            valid.replace(b"SDNANAME", b"broken!!"),
            valid.replace(b"DNA1", b"DATA"),
            valid[:-1],
            valid + b"x",
            valid.replace(struct.pack("<Q", len(hit)), struct.pack("<Q", 2**48), 1),
            blender5(hit, owner=b"VF"),
            blender5(hit, label=b"filepath\0"),
            blender5(hit, sdna=3),
            blender5(hit, count=2**32 + 1),
            blender5(hit + b"\0"),
            blender5(struct.pack("<f", float("nan")) + hit[4:]),
            # A complete look-alike ME/DATA chain inside a packed font is not a mesh.
            blender5(valid, owner=b"VF"),
        ):
            self.assertIn("drive-path", privacy.markers(stream, blend=True))

    def test_mesh_does_not_waive_real_paths_or_other_disclosures(self):
        raw = position_block(10)
        for path in (b"C:/x\0", b"\0C:/x\0", b" C:/x\0", b"\nC:/x\0", b"\x11C:/docs/work\0"):
            payload = path.ljust(48, b"\0")
            self.assertIn("drive-path", privacy.markers(blender5(payload), blend=True))
        # Even a valid coordinate hit does not mask a second, real match.
        self.blend.write_bytes(blender5(raw, extra=block(b"DATA", b"C:\\work\\example-person\0")))
        self.fail_scan("drive-path")
        additional = b"/home/example-person\0//\0me/example-person/render.png\0"
        flags = privacy.markers(blender5(raw + additional.ljust(72, b"\0")), (b"q:/z",), blend=True)
        self.assertTrue({"private-term", "host-path", "path-after-nul"} <= flags)

    def test_fixed_buffer_and_home(self):
        for data, reason in [
            (b"//\0me/example-person/render.png", "path-after-nul"),
            (b"//labels.otf\0der/example-person/font.otf", "path-after-nul"),
            (b"/home/example-person\0", "host-path"),
            (b"C:\\Work\\example-person\\folder", "drive-path"),
        ]:
            with self.subTest(reason=reason):
                self.blend.write_bytes(b"BLENDER\0" + data + b"\0ENDB")
                self.fail_scan(reason)
        self.blend.write_bytes(b"BLENDER//labels.otf\0\0ENDB")
        privacy.require_clean(privacy.scan(self.out))

    def test_windows_paths_in_decoded_fields(self):
        for path in (r"D:\客户\合同.xlsx", r"D:\brief.xlsx", r"\\fileserver\group\doc", "D:/日程"):
            (self.out / "scene.json").write_text(json.dumps({"label": path}))
            self.fail_scan("drive-path")

    def test_old_gzip_and_unreadable_stream(self):
        self.blend.write_bytes(gzip.compress(b"BLENDER/Users/example-person\0ENDB"))
        self.fail_scan("host-path")
        for invalid in (b"BLENDER", b"broken", b"\x1f\x8b"):
            self.blend.write_bytes(invalid)
            self.fail_scan("could-not-inspect")

    def test_no_decoder_blocks_archive(self):
        self.blend.write_bytes(b"\x28\xb5\x2f\xfd")
        with patch("privacy.shutil.which", return_value=None):
            self.fail_scan("zstd-required")

    @unittest.skipUnless(shutil.which("zstd"), "needs zstd")
    def test_concatenated_frames(self):
        self.blend.write_bytes(
            b"".join(
                subprocess.check_output(["zstd", "-qc"], input=item)
                for item in (b"BLENDER//\0me/", b"example-person/old.png\0ENDB")
            )
        )
        self.fail_scan("path-after-nul")

    def test_png_text_and_viewer(self):
        packed = zlib.compress(b"/home/example-person/notes")
        for kind, body in [(b"zTXt", b"note\0\0" + packed), (b"iTXt", b"key\0\1\0en\0title\0" + packed)]:
            self.assertIn("host-path", privacy.inspect_bytes("hero.png", png(kind, body), ()))
        for model, poster in [
            (glb("C:\\Users\\example-person\\images"), png(b"tEXt", b"OK")),
            (glb(), png(b"zTXt", b"note\0\0" + packed)),
        ]:
            payload = dict(glb=b64encode(model).decode(), posters=[b64encode(poster).decode()])
            (self.out / "viewer.html").write_bytes(
                privacy.MODEL + json.dumps(payload).encode() + b"</script>"
            )
            self.fail_scan("host-path")

    def test_viewer_keeps_verified_model_and_posters(self):
        model = glb()
        img = png(b"tEXt", b"note\0demo")
        (self.out / "hero.png").write_bytes(img)
        (self.out / "exploded.png").write_bytes(img)
        (self.out / "product.glb").write_bytes(model)
        payload = dict(glb=b64encode(model).decode(), posters=[b64encode(img).decode()] * 2)
        (self.out / "viewer.html").write_bytes(
            privacy.MODEL + json.dumps(payload).encode() + b"</script>"
        )
        self.save_manifest()
        audit.verify(self.out)
        for name, stale in [("product.glb", glb("other")), ("hero.png", png(b"tEXt", b"old"))]:
            with self.subTest(name=name):
                target = self.out / name
                original = target.read_bytes()
                target.write_bytes(stale)
                self.save_manifest()
                with self.assertRaisesRegex(ValueError, "viewer.html"):
                    audit.verify(self.out)
                target.write_bytes(original)

    def test_wide_text_in_packed_scene(self):
        for codec in ("utf-16be", "utf-16le"):
            self.blend.write_bytes(b"BLENDER" + "/home/example-person".encode(codec) + b"ENDB")
            self.fail_scan("host-path")

    def test_hidden_drawio_metadata(self):
        xml = '<mxGraphModel vars="&#47;home&#47;example-person"><root/></mxGraphModel>'
        packed = b64encode(zlib.compress(quote(xml, safe="").encode(), wbits=-15))
        for payload in (xml.encode(), packed):
            (self.out / "system.drawio").write_bytes(
                b"<mxfile><diagram>" + payload + b"</diagram></mxfile>"
            )
            self.fail_scan("host-path")

    def test_unescaped_deflate_page(self):
        xml = b'<mxGraphModel note="%3Cfoo%3E"><root/></mxGraphModel>'
        payload = b64encode(zlib.compress(xml, wbits=-15))
        (self.out / "system.drawio").write_bytes(b"<mxfile><diagram>" + payload + b"</diagram></mxfile>")
        privacy.require_clean(privacy.scan(self.out))

    def test_unexpected_file_and_symlink(self):
        extra = self.out / "example-person"
        extra.write_text("unlisted")
        self.fail_scan("unexpected-entry")
        extra.rename(self.root / "target")
        (self.out / "product.glb").symlink_to(self.root / "target")
        self.fail_scan("unexpected-entry")
        with self.assertRaisesRegex(ValueError, "symlinked"):
            self.save_manifest()
            audit.verify(self.out)

    def test_legacy_audit_rechecks_bytes(self):
        self.blend.write_bytes(gzip.compress(b"BLENDER/root/example-person\0ENDB"))
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "host-path"):
            audit.verify(self.out)
        self.save_manifest(privacy={"status": "passed"})
        with self.assertRaisesRegex(ValueError, "host-path"):
            audit.verify(self.out)
        self.blend.write_bytes(b"BLENDER\0ENDB")
        self.save_manifest(privacy={"status": "blocked"})
        with self.assertRaisesRegex(ValueError, "blocked"):
            audit.verify(self.out)

    def test_unreadable_and_configured_terms(self):
        (self.out / "product.glb").write_bytes(glb("example-person"))
        self.save_manifest()
        audit.verify(self.out)
        source = self.root / "local-terms"
        os.environ["HARDWARE_3D_PRIVATE_TERMS"] = str(source)
        with self.assertRaisesRegex(ValueError, "Cannot read"):
            privacy.scan(self.out)
        source.write_text(" EXAMPLE-person\n")
        self.fail_scan("private-term")
        with self.assertRaisesRegex(ValueError, "private-term"):
            audit.verify(self.out)

    def test_web_projection_inventory(self):
        for name in ["hero.json", "exploded.json", "web-hero.json", "web-exploded.json"]:
            (self.out / name).write_text("{}")
        privacy.require_clean(privacy.scan(self.out))

    def test_separate_video_must_match_the_primary_build(self):
        (self.out / "product.glb").write_bytes(glb())
        (self.out / "scene.json").write_text("{}")
        (self.out / "system.drawio").write_text(
            "<mxfile><diagram><mxGraphModel><root/></mxGraphModel></diagram></mxfile>"
        )
        primary = dict(
            toolVersion="1.4",
            variant="unit",
            concept=True,
            inputs={"system": "a"},
            reviews={"assembly": "pending"},
            staticRecipe={"geometry": "a"},
            outputs=audit.inventory(self.out),
        )
        other = self.root / "motion"
        shutil.copytree(self.out, other)
        clip = other / "demo.mp4"
        clip.write_bytes(b"clip")

        def save(**fields):
            record = {**primary, "status": "complete", "outputs": audit.inventory(other), **fields}
            (other / "manifest.json").write_text(json.dumps(record))

        save()
        video = audit.companion_video(primary, other)
        dest = self.root / "paired.zip"
        with self.assertRaisesRegex(ValueError, "outside"):
            privacy.bundle(self.out, primary["outputs"], other / "bad.zip", video=video)
        privacy.bundle(self.out, primary["outputs"], dest, video=video)
        with ZipFile(dest) as archive:
            self.assertEqual(set(archive.namelist()), {"product.glb", "demo.mp4"})
            self.assertEqual(archive.read("demo.mp4"), b"clip")
        save(variant="another")
        with self.assertRaisesRegex(ValueError, "variant"):
            audit.companion_video(primary, other)
        (other / "scene.json").write_text('{"other":1}')
        save()
        with self.assertRaisesRegex(ValueError, "scene.json"):
            audit.companion_video(primary, other)
        clip.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            privacy.bundle(self.out, primary["outputs"], self.root / "different.zip", video=video)
        clip.write_bytes(b"/home/owner")
        save()
        with self.assertRaisesRegex(ValueError, "Disclosure"):
            audit.companion_video(primary, other)

    def test_offline_bundle_is_minimal_and_checks_motion(self):
        model = glb()
        (self.out / "product.glb").write_bytes(model)
        (self.out / "scene.json").write_text("{}")
        (self.out / "system.drawio").write_bytes(
            b"<mxfile><diagram><mxGraphModel><root/></mxGraphModel></diagram></mxfile>"
        )
        with self.assertRaisesRegex(ValueError, "viewer.html"):
            privacy.bundle(self.out, audit.inventory(self.out), self.root / "bad.zip", offline=True)
        (self.out / "viewer.html").write_bytes(
            privacy.MODEL + json.dumps({"glb": b64encode(model).decode()}).encode() + b"</script>"
        )
        recipe = audit.viewer_recipe(ROOT)
        self.save_manifest(
            toolVersion="1.5",
            variant="fixture",
            inputs={"system": "a"},
            concept=True,
            reviews={},
            staticRecipe={},
            viewerRecipe=recipe,
        )
        primary = audit.verify(self.out)
        other = self.root / "motion"
        shutil.copytree(self.out, other)
        (other / "demo.mp4").write_bytes(b"movie")
        manifest = {**primary, "outputs": audit.inventory(other)}
        project.save(other / "manifest.json", manifest)
        video = audit.companion_video(primary, other)
        archives = [self.root / "one.zip", self.root / "two.zip"]
        for path in archives:
            privacy.bundle(self.out, primary["outputs"], path, video=video, offline=True)
            with ZipFile(path) as z:
                self.assertEqual(z.namelist(), ["viewer.html", "demo.mp4"])
                self.assertEqual(z.read("demo.mp4"), b"movie")
        self.assertEqual(archives[0].read_bytes(), archives[1].read_bytes())
        manifest["viewerRecipe"] = {**recipe, "motion.mjs": "changed"}
        project.save(other / "manifest.json", manifest)
        with self.assertRaisesRegex(ValueError, "viewerRecipe"):
            audit.companion_video(primary, other)
        legacy = {key: recipe[key] for key in audit.VIEWER_FILES}
        v24 = {**legacy, "workspace.mjs": recipe["workspace.mjs"]}
        v25 = {**v24, **{key: recipe[key] for key in audit.ORBIT_FILES}}
        v251 = {**v25, "depth.mjs": recipe["depth.mjs"]}
        for version, previous, allowed in (
            ("2.3", legacy, True),
            ("2.4", legacy, False),
            ("2.4", v24, True),
            ("2.5", v24, False),
            ("2.5", v25, True),
            ("2.5.1", v25, False),
            ("2.5.1", v251, True),
            ("2.6", v251, False),
            ("2.6", {**v251, "story.mjs": recipe["story.mjs"]}, False),
            ("2.6", {**v251, "noir.js": recipe["noir.js"]}, False),
            ("2.6", recipe, True),
            ("2.7", v251, False),
            ("2.7", recipe, True),
        ):
            old = dict(primary, toolVersion=version, viewerRecipe=previous)
            project.save(
                other / "manifest.json", dict(manifest, toolVersion=version, viewerRecipe=previous)
            )
            if allowed:
                self.assertEqual(audit.companion_video(old, other), video)
            else:
                with self.assertRaisesRegex(ValueError, "viewerRecipe"):
                    audit.companion_video(old, other)

    def test_bundle_only_requested_models_and_media(self):
        (self.out / "product.glb").write_bytes(glb())
        (self.out / "scene.json").write_text("{}")
        (self.out / "system.drawio").write_bytes(
            b"<mxfile><diagram><mxGraphModel><root/></mxGraphModel></diagram></mxfile>"
        )
        self.save_manifest()
        outputs = audit.verify(self.out)["outputs"]
        dest = self.root / "example.zip"
        with self.assertRaisesRegex(ValueError, "Blender and STEP"):
            privacy.bundle(self.out, outputs, dest, True)
        with self.assertRaisesRegex(ValueError, "outside"):
            privacy.bundle(self.out, outputs, self.out / "example.zip")
        privacy.bundle(self.out, outputs, dest)
        with ZipFile(dest) as archive:
            self.assertEqual(archive.namelist(), ["product.glb"])
        with self.assertRaises(FileExistsError):
            privacy.bundle(self.out, outputs, dest)
        self.blend.write_bytes(b"BLENDER\0ENDB")
        (self.out / "product.step").write_bytes(b"ISO-10303-21;")
        self.save_manifest()
        outputs = audit.verify(self.out)["outputs"]
        editable = self.root / "edit.zip"
        privacy.bundle(self.out, outputs, editable, True)
        with ZipFile(editable) as archive:
            self.assertEqual(archive.namelist(), ["product.glb", *privacy.EDITABLE])
        (self.out / "product.glb").write_bytes(glb("replaced"))
        with self.assertRaisesRegex(ValueError, "changed"):
            privacy.bundle(self.out, outputs, self.root / "mixed.zip")
        self.assertFalse((self.root / "mixed.zip").exists())
