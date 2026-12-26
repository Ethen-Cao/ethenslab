"""The second material of a GLB instance must undergo the same checks as the first."""

import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import audit  # noqa: E402
import geometry  # noqa: E402


class GLBTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.glb"
        materials = {m: dict(color="#567890", roughness=0.4, metallic=0.32) for m in ["outer", "inner"]}
        # Merge two independent boxes into a single, multi-material mesh. The
        # second primitive controls both Y limits, the first controls X and Z.
        groups = [dict(id="test")]
        parts = [
            dict(id=m, group="test", material=m, at=[0, 0, 0], shape=dict(type="box", size=size))
            for m, size in zip(materials, ([12, 3, 6], [5, 8, 2]))
        ]
        geometry.glb(parts, materials, groups, ROOT, self.path)
        data = self.path.read_bytes()
        length = struct.unpack_from("<I", data, 12)[0]
        self.gl = json.loads(data[20 : 20 + length])
        self.tail = bytearray(data[20 + length :])
        self.gl["nodes"].pop()
        self.gl["nodes"][0]["children"].pop()
        self.gl["meshes"][0]["primitives"].extend(self.gl["meshes"].pop()["primitives"])
        self.second = self.gl["meshes"][0]["primitives"][1]
        self.parts = parts[:1]
        self.scene = dict(groups=groups, parts=[dict(id="outer", bounds=[[-6, -4, -3], [6, 4, 3]])])

    def verify(self):
        meta = json.dumps(self.gl).encode("utf-8")
        meta += b" " * (-len(meta) % 4)
        header = struct.pack("<4sIII4s", b"glTF", 2, 20 + len(meta) + len(self.tail), len(meta), b"JSON")
        self.path.write_bytes(header + meta + self.tail)
        return audit.glb(self.path, self.scene, self.parts)

    def test_extents_include_every_material(self):
        self.assertEqual(self.verify()["meshes"], 1)
        self.gl["meshes"][0]["primitives"].pop()
        with self.assertRaisesRegex(ValueError, "bounds"):
            self.verify()

    def test_index_outside_vertices(self):
        acc = self.gl["accessors"][self.second["indices"]]
        off = self.gl["bufferViews"][acc["bufferView"]]["byteOffset"]
        struct.pack_into("<I" if acc["componentType"] == 5125 else "<H", self.tail, 8 + off, 9999)
        with self.assertRaisesRegex(ValueError, "triangle indices"):
            self.verify()

    def test_invalid_vectors(self):
        for role, message in [("NORMAL", "normal"), ("POSITION", "positions")]:
            with self.subTest(role=role):
                acc = self.gl["accessors"][self.second["attributes"][role]]
                off = self.gl["bufferViews"][acc["bufferView"]]["byteOffset"]
                original = bytes(self.tail)
                struct.pack_into("<f", self.tail, 8 + off, float("nan"))
                with self.assertRaisesRegex(ValueError, message):
                    self.verify()
                self.tail[:] = original

    def test_invalid_appearance(self):
        pbr = self.gl["materials"][self.second["material"]]["pbrMetallicRoughness"]
        for k, bad in [
            ("metallicFactor", -0.1),
            ("roughnessFactor", float("inf")),
            ("baseColorFactor", [0, 0, 1.2, 1]),
        ]:
            with self.subTest(factor=k):
                original, pbr[k] = pbr[k], bad
                with self.assertRaisesRegex(ValueError, "PBR"):
                    self.verify()
                pbr[k] = original
