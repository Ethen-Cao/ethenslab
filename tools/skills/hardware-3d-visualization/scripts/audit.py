"""Read back emitted artifacts without loading a graphics application."""

import json
from math import dist, cos, sin, tan, radians, hypot, isfinite
import struct
import subprocess
from zipfile import ZipFile
from hashlib import sha256
from fractions import Fraction

import camera_check
import privacy
from project import digest, read, require


def _entry(rows, index, name):
    require(type(index) is int and 0 <= index < len(rows), f"invalid GLB {name} index")
    return rows[index]


def _array(gl, data, index, role):
    """Read the packed, non-interleaved arrays emitted by geometry.glb."""
    acc = _entry(gl["accessors"], index, "accessor")
    view = _entry(gl["bufferViews"], acc.get("bufferView"), "buffer view")
    indices = role == "indices"
    formats = {5123: "<H", 5125: "<I"} if indices else {5126: "<fff"}
    fmt = formats.get(acc.get("componentType"))
    count = acc.get("count")
    require(
        fmt
        and acc.get("type") == ("SCALAR" if indices else "VEC3")
        and type(count) is int
        and count > 0
        and not acc.get("sparse"),
        f"invalid GLB {role} accessor",
    )
    offset, length = view.get("byteOffset", 0), view.get("byteLength")
    stride = struct.calcsize(fmt)
    require(
        view.get("buffer") == 0
        and acc.get("byteOffset", 0) == 0
        and type(offset) is int
        and offset >= 0
        and not offset % (stride if indices else 4)
        and view.get("byteStride", stride) == stride
        and length == count * stride
        and offset + length <= len(data),
        f"invalid GLB {role} buffer range",
    )
    return acc, struct.iter_unpack(fmt, data[offset : offset + length])


def _mesh_bounds(gl, data, mesh):
    primitives = mesh.get("primitives")
    require(isinstance(primitives, list) and primitives, "empty GLB mesh")
    corners = []
    for prim in primitives:
        require(prim.get("mode", 4) == 4, "expected GLB triangles")
        _entry(gl["materials"], prim.get("material"), "material")
        attrs = prim.get("attributes", {})
        pos, points = _array(gl, data, attrs.get("POSITION"), "POSITION")
        norm, normals = _array(gl, data, attrs.get("NORMAL"), "NORMAL")
        idx, indices = _array(gl, data, prim.get("indices"), "indices")
        require(norm["count"] == pos["count"], "GLB normal count differs from vertex count")
        require(all(abs(hypot(*n) - 1) < 1e-4 for n in normals), "invalid GLB normal")
        require(
            idx["count"] % 3 == 0 and all(i < pos["count"] for (i,) in indices),
            "invalid GLB triangle indices",
        )
        axes = list(zip(*points))
        require(all(all(map(isfinite, axis)) for axis in axes), "nonfinite GLB positions")
        lo, hi = [[f(axis) for axis in axes] for f in (min, max)]
        require(lo == pos.get("min") and hi == pos.get("max"), "GLB position limits differ")
        corners.extend((a * 1000, -c * 1000, b * 1000) for a, b, c in (lo, hi))
    return [[f(axis) for axis in zip(*corners)] for f in (min, max)]


def glb(path, scene, parts):
    data = path.read_bytes()
    magic, version, size, length, kind = struct.unpack_from("<4sIII4s", data)
    require((magic, version, size, kind) == (b"glTF", 2, len(data), b"JSON"), "corrupt GLB header")
    gl = json.loads(data[20 : 20 + length])
    start = length + 28
    require(
        struct.unpack_from("<I4s", data, start - 8) == (len(data) - start, b"BIN\0"),
        "corrupt GLB buffer",
    )
    require(gl["buffers"] == [{"byteLength": len(data) - start}], "external GLB resources")
    raw = memoryview(data)[start:]
    for mat in gl["materials"]:
        pbr = mat.get("pbrMetallicRoughness", {})
        color = pbr.get("baseColorFactor")
        require(isinstance(color, list) and len(color) == 4, "invalid GLB base color")
        factors = color + [pbr.get("metallicFactor"), pbr.get("roughnessFactor")]
        require(
            all(type(v) in (int, float) and isfinite(v) and 0 <= v <= 1 for v in factors),
            "invalid GLB PBR factors",
        )
    nodes = gl["nodes"]
    ids = [n["extras"]["instance_id"] for n in nodes]
    groups = {g["id"] for g in scene["groups"]}
    require(
        len(ids) == len(set(ids)) and {ids[i] for i in gl["scenes"][0]["nodes"]} == groups,
        "invalid GLB group IDs",
    )
    children = {i: g["name"] for g in nodes for i in g.get("children", [])}
    by_id = {p["id"]: p for p in scene["parts"]}
    require(set(ids) == groups | by_id.keys() and len(children) == len(parts), "lost GLB instances")
    indices = {key: i for i, key in enumerate(ids)}
    meshes = {}
    for part in parts:
        key = part["id"]
        i = indices[key]
        node = nodes[i]
        require(children[i] == part["group"] and node["name"] == key, f"{key}: reparented or renamed")
        x, z, ny = node["translation"]
        require(
            dist([1000 * x, -1000 * ny, 1000 * z], part["at"]) < 1e-5, f"{key}: scale or axis mismatch"
        )
        mesh = node["mesh"]
        definition = _entry(gl["meshes"], mesh, "mesh")
        if mesh not in meshes:
            meshes[mesh] = _mesh_bounds(gl, raw, definition)
        for local, target in zip(meshes[mesh], by_id[key]["bounds"]):
            world = [a + b for a, b in zip(local, part["at"])]
            require(dist(world, target) < 0.002, f"{key}: GLB bounds exceed 0.002 model mm tolerance")
    require(len(meshes) == len(gl["meshes"]), "unreferenced GLB mesh")
    return dict(instances=len(parts), groups=len(groups), meshes=len(meshes))


def step(path, scene):
    """Independent readback of the written assembly in mm, including signed axis limits."""
    import cadquery as cq

    objects = cq.importers.importStep(str(path)).vals()
    require(objects, "empty STEP")
    model = cq.Compound.makeCompound(objects)
    count = len(model.Solids())
    require(count > 0 and model.isValid(), "invalid STEP assembly")
    bb = model.BoundingBox()
    actual = [[bb.xmin, bb.ymin, bb.zmin], [bb.xmax, bb.ymax, bb.zmax]]
    expected = [
        [func(g["bounds"][side][axis] for g in scene["groups"]) for axis in range(3)]
        for side, func in enumerate((min, max))
    ]
    delta = max(abs(u - v) for a, b in zip(actual, expected) for u, v in zip(a, b))
    # Allow tessellation of circular profiles and the visual-only raised lettering.
    require(delta <= 0.1, f"STEP/GLB envelope drift of {delta:.4f} mm")
    return dict(solids=count, boundsMM=actual, maxDeltaMM=round(delta, 6))


def projections(a, b, width, height):
    require(dist(a["camera_mm"], b["camera_mm"]) < 0.02, "camera pose drift")
    report = {}
    for field in ("groups_px", "parts_px"):
        require(a[field].keys() == b[field].keys(), f"{field}: projected IDs differ")
        error, key = max((dist(point, b[field][k]), k) for k, point in a[field].items())
        require(
            error <= 0.005 * min(width, height), f"{key}: cross-renderer projection delta {error:.3f} px"
        )
        report[field] = dict(count=len(a[field]), maxPx=round(error, 6))
    return report


def perspective(scene, parts, captured, opened, width, height, *, checks=None):
    """Check against the optical formula, not another engine using the same transforms."""
    camera = scene["camera"]
    yaw = camera["openYaw" if opened else "yaw"]
    pitch = camera["openPitch" if opened else "pitch"]
    pos = captured["camera_mm"]
    right = (cos(yaw), sin(yaw), 0)
    up = (-sin(yaw) * sin(pitch), cos(yaw) * sin(pitch), cos(pitch))
    forward = (-sin(yaw) * cos(pitch), cos(yaw) * cos(pitch), -sin(pitch))
    focal = height / (2 * tan(radians(camera["fov"]) / 2))
    delta = {g["id"]: g["offset"] if opened else [0, 0, 0] for g in scene["groups"]}
    require(set(captured["parts_px"]) == {p["id"] for p in parts}, "missing projection anchors")

    def pixel(point):
        relative = [x - c for x, c in zip(point, pos)]

        def along(v):
            return sum(a * b for a, b in zip(relative, v))

        depth = along(forward)
        require(depth > 0, "projection point behind camera")
        return (width / 2 + focal * along(right) / depth, height / 2 - focal * along(up) / depth)

    errors = []
    for p in parts:
        expected = pixel([x + d for x, d in zip(p["at"], delta[p["group"]])])
        error = dist(expected, captured["parts_px"][p["id"]])
        require(
            error <= 0.005 * min(width, height),
            f"{p['id']}: perspective projection drift {error:.4f} px",
        )
        errors.append(error)
    if checks is not None:
        mode = "exploded" if opened else camera.get("framing", "assembly")
        checks.update(camera_check.measure(scene, mode, "PERSP", forward, pixel))
    return round(max(errors), 6)


def video(path, width, height, fps, seconds):
    args = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-count_frames",
        "-show_entries",
        "stream=width,height,codec_name,pix_fmt,nb_read_frames,avg_frame_rate,"
        "color_space,color_primaries,color_transfer,time_base:frame=pts",
        "-of",
        "json",
        path,
    ]
    probe = json.loads(subprocess.check_output(args))
    info = probe["streams"][0]
    require(
        info["codec_name"] == "h264"
        and info["pix_fmt"] == "yuv420p"
        and (info["width"], info["height"]) == (width, height)
        and Fraction(info["avg_frame_rate"]) == fps
        and int(info["nb_read_frames"]) == int(fps * seconds + 0.5),
        "MP4 format, rate or frame count differs",
    )
    require(
        all(info.get(key) == "bt709" for key in ("color_space", "color_primaries", "color_transfer")),
        "expected explicit BT.709 matrix, primaries and transfer",
    )
    # The average alone misses a duplicated timestamp followed by a gap.
    # ffprobe returns decoded frames in presentation order, including B-frames.
    ticks = Fraction(info["time_base"]) * fps
    frames = probe.get("frames", [])
    require(
        ticks > 0
        and len(frames) == int(info["nb_read_frames"])
        and all(
            frame.get("pts") is not None and frame["pts"] * ticks.numerator == i * ticks.denominator
            for i, frame in enumerate(frames)
        ),
        "uneven or missing MP4 presentation timestamps",
    )
    return info


def package(out, write=False):
    name = "demo.mp4"
    path = out / "demo.zip"
    if write:
        with ZipFile(path, "x") as archive:
            archive.write(out / name, name)
    with ZipFile(path) as archive:
        require(
            archive.namelist() == [name]
            and archive.getinfo(name).file_size == (out / name).stat().st_size,
            "unexpected ZIP inventory",
        )
        with archive.open(name) as stream:
            h = sha256()
            while block := stream.read(1024 * 1024):
                h.update(block)
        require(h.hexdigest() == digest(out / name), "ZIP and video differ")


def inventory(out):
    return {
        p.name: digest(p) for p in sorted(out.iterdir()) if p.name != "manifest.json" and p.is_file()
    }


def verify(out, inputs=None):
    require(not (out / "manifest.json").is_symlink(), "symlinked manifest")
    manifest = read(out / "manifest.json")
    require(manifest["status"] == "complete", "incomplete build")
    require(not any(x.is_symlink() for x in out.iterdir()), "symlinked output")
    actual = inventory(out)
    expected = manifest["outputs"]
    mismatch = [k for k in actual.keys() | expected.keys() if actual.get(k) != expected.get(k)]
    require(not mismatch, "stale or mixed output: " + ", ".join(sorted(mismatch)))
    if inputs is not None:
        require(
            inputs == manifest["inputs"], "source revision changed. Rebuild in a new output directory."
        )
    if "demo.zip" in actual:
        package(out)
    # Always inspect the actual files. A previous status is not a substitute for scanning.
    if "privacy" in manifest:
        privacy.require_clean(manifest["privacy"])
    privacy.require_clean(privacy.scan(out, expected=expected))
    return manifest


VIEWER_FILES = (
    "index.html",
    "build.mjs",
    "viewer.js",
    "model.js",
    "studio.js",
    "motion.mjs",
    "video.mjs",
)
ORBIT_FILES = ("orbit.mjs", "encode.mjs")
STORY_FILES = ("story.mjs", "noir.js")


def viewer_recipe(root):
    """Tie an offline page to the same viewer, camera motion and capture implementation."""
    return {
        name: digest(root / "viewer" / name)
        for name in (*VIEWER_FILES, "workspace.mjs", *ORBIT_FILES, "depth.mjs", *STORY_FILES)
    }


def companion_video(primary, directory):
    """Validate a second render with the same mechanical and editorial baseline."""
    require("demo.mp4" not in primary["outputs"], "primary build already has a video")
    require(primary.get("inputs"), "missing project record")
    other = verify(directory, primary["inputs"])
    for key in ("toolVersion", "variant", "concept", "reviews", "staticRecipe"):
        require(key in primary and primary[key] == other.get(key), f"video build differs: {key}")
    if "viewer.html" in primary["outputs"]:
        # Stills and movies can have different poster bytes and frame sizes.
        # Up to v1.4 there was no viewer recipe in the build manifest.
        recipe = primary.get("viewerRecipe")
        version = tuple(map(int, primary["toolVersion"].split(".")))
        if version >= (1, 5):
            required = set(VIEWER_FILES)
            if version >= (2, 4):
                required.add("workspace.mjs")
            if version >= (2, 5):
                required.update(ORBIT_FILES)
            if version >= (2, 5, 1):
                required.add("depth.mjs")
            if version >= (2, 6):
                required.update(STORY_FILES)
            require(
                isinstance(recipe, dict) and recipe.keys() >= required,
                "missing or incomplete viewerRecipe",
            )
        require(recipe == other.get("viewerRecipe"), "video build differs: viewerRecipe")
    for name in ("product.glb", "scene.json", "system.drawio"):
        require(
            name in primary["outputs"] and primary["outputs"][name] == other["outputs"].get(name),
            f"video build differs: {name}",
        )
    require("demo.mp4" in other["outputs"], "missing companion video")
    return directory, other["outputs"]["demo.mp4"]
