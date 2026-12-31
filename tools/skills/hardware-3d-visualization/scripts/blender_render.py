#!/usr/bin/env python3
"""Build an editable Cycles studio from scene.json and product.glb."""

import argparse
from contextlib import chdir
from itertools import product
import json
from math import cos, radians, sin, tan
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

# A Blender --python invocation may not put the script directory on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import camera_check
import studio


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", type=Path, required=True, help="Directory with scene.json and product.glb"
    )
    parser.add_argument(
        "--out", type=Path, required=True, help="Directory for the renders and product.blend"
    )
    parser.add_argument("--width", type=int, default=1600)
    parser.add_argument("--height", type=int, default=1200)
    parser.add_argument("--samples", type=int, default=16)
    parser.add_argument(
        "--font",
        type=Path,
        default=os.getenv("HARDWARE_3D_FONT") or None,
        help="Authorized label font to embed in product.blend (TTF, OTF or TTC)",
    )
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else None)
    if min(args.width, args.height) < 240 or args.samples < 1:
        parser.error("Use at least 240 pixels on each axis and at least one sample")
    return args


def link(scene, name, data):
    obj = bpy.data.objects.new(name, data)
    scene.collection.objects.link(obj)
    return obj


def configure(args, photography=studio.DEFAULT_PHOTOGRAPHY):
    if not bpy.app.background:
        raise RuntimeError("Use a fresh background process for this command")
    # File browser defaults are serialized even in background renders. Set a
    # neutral home before factory initialization, never after a user path has
    # already populated a fixed-size Blender data block.
    home = os.environ.get("HOME")
    try:
        with TemporaryDirectory() as work, chdir(work):
            os.environ["HOME"] = "."
            bpy.ops.wm.read_factory_settings(use_empty=True)
    finally:
        if home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = home
    scene = bpy.context.scene
    scene.render.filepath = "//"
    scene.frame_start, scene.frame_end = 1, 2
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = args.samples
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 7
    scene.cycles.diffuse_bounces = 3
    scene.cycles.glossy_bounces = 4
    scene.cycles.adaptive_threshold = 0.008
    scene.cycles.seed = 1
    scene.cycles.pixel_filter_type = "BOX"
    scene.render.resolution_x, scene.render.resolution_y = args.width, args.height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    if photography != "engineering":
        scene.cycles.pixel_filter_type = "BLACKMAN_HARRIS"
        scene.cycles.filter_width = 1.44
        scene.cycles.sample_clamp_indirect = 6.0
        scene.cycles.adaptive_threshold = 0.006
        scene.cycles.adaptive_min_samples = min(args.samples, 12)
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.node_tree.nodes["Background"].inputs[0].default_value = (0.48, 0.53, 0.61, 1)
    return scene


def load_product(scene, src, model):
    result = bpy.ops.import_scene.gltf(filepath=str(src / "product.glb"), merge_vertices=True)
    if "FINISHED" not in result:
        raise ValueError("Blender could not load product.glb")
    nodes = {obj.get("instance_id"): obj for obj in scene.objects}
    expected = {item["id"] for item in model["groups"] + model["parts"]}
    if nodes.keys() != expected or len(nodes) != len(scene.objects):
        raise ValueError("Duplicate or mismatched instance IDs in scene.json and product.glb")
    groups = {g["id"]: nodes[g["id"]] for g in model["groups"]}
    parts = {p["id"]: nodes[p["id"]] for p in model["parts"]}
    for part in model["parts"]:
        obj = parts[part["id"]]
        if obj.parent != groups[part["group"]]:
            raise ValueError(f"{obj.name} is not attached to {part['group']}")
        if "bounds" in part:
            extents = bounds([obj.matrix_world @ Vector(p) for p in obj.bound_box])
            if any((a * 1000 - Vector(b)).length > 0.01 for a, b in zip(extents, part["bounds"])):
                raise ValueError(f"{obj.name} does not match its declared bounds. Rebuild both inputs.")
    return groups, parts


def aim(obj, target):
    obj.rotation_euler = (target - obj.location).to_track_quat("-Z", "Y").to_euler()


def paper_white(scene):
    # Keep the camera-facing paper consistent across differently exposed views.
    return tuple(v * 2 ** (-scene.view_settings.exposure) for v in studio.PAPER_WHITE)


def seamless_horizon(scene, photography=studio.DEFAULT_PHOTOGRAPHY):
    # Low, face-on views may include the edge of the floor. Continue the
    # distant paper for camera rays only. Preserve the keyed studio lighting.
    tree = scene.world.node_tree
    sky = tree.nodes.new("ShaderNodeBackground")
    color = (2.3, 2.43, 2.63) if photography == "engineering" else paper_white(scene)
    sky.inputs[0].default_value = (*color, 1)
    mix = tree.nodes.new("ShaderNodeMixShader")
    tree.links.new(tree.nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"], mix.inputs[0])
    tree.links.new(tree.nodes["Background"].outputs[0], mix.inputs[1])
    tree.links.new(sky.outputs[0], mix.inputs[2])
    tree.links.new(mix.outputs[0], tree.nodes["World Output"].inputs["Surface"])


def backdrop(scene, bounds, photography=studio.DEFAULT_PHOTOGRAPHY):
    lo, hi = bounds
    span = max(hi - lo)
    center = (lo + hi) * 0.5
    bpy.ops.mesh.primitive_plane_add(
        size=span * 150, location=(center.x, center.y, lo.z - span * 0.0001)
    )
    floor = bpy.context.object
    floor.name = "Seamless backdrop"
    paper = bpy.data.materials.new("Cool white")
    tree = paper.node_tree
    surface = tree.nodes["Principled BSDF"]
    surface.inputs["Base Color"].default_value = (0.72, 0.76, 0.82, 1)
    surface.inputs["Roughness"].default_value = 0.88
    # Fade into seamless white at the horizon without lighting the product from below.
    distance = tree.nodes.new("ShaderNodeVectorMath")
    distance.operation = "LENGTH"
    tree.links.new(tree.nodes.new("ShaderNodeTexCoord").outputs["Object"], distance.inputs[0])
    fade = tree.nodes.new("ShaderNodeMapRange")
    fade.interpolation_type = "SMOOTHSTEP"
    fade.inputs["From Min"].default_value = 0.55 * span
    fade.inputs["From Max"].default_value = 2.3 * span
    tree.links.new(distance.outputs["Value"], fade.inputs[0])
    camera_ray = tree.nodes.new("ShaderNodeMath")
    camera_ray.operation = "MULTIPLY"
    if photography == "engineering":
        tree.links.new(fade.outputs[0], camera_ray.inputs[0])
    else:
        # White cyclorama only for primary rays. Preserve actual diffuse shadows
        # and fade the brightening out under the base and mounting feet.
        occlusion = tree.nodes.new("ShaderNodeAmbientOcclusion")
        occlusion.samples = 8
        occlusion.inputs["Distance"].default_value = 0.13 * span
        falloff = tree.nodes.new("ShaderNodeMath")
        falloff.operation = "POWER"
        falloff.inputs[1].default_value = 3
        tree.links.new(occlusion.outputs["AO"], falloff.inputs[0])
        fade.inputs["To Min"].default_value = 0.58
        lift = tree.nodes.new("ShaderNodeMath")
        lift.operation = "MULTIPLY"
        tree.links.new(falloff.outputs[0], lift.inputs[0])
        tree.links.new(fade.outputs[0], lift.inputs[1])
        tree.links.new(lift.outputs[0], camera_ray.inputs[0])
    tree.links.new(tree.nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"], camera_ray.inputs[1])
    surface.inputs["Emission Color"].default_value = (2.2, 2.32, 2.50, 1)
    tree.links.new(camera_ray.outputs[0], surface.inputs["Emission Strength"])
    paper.cycles.emission_sampling = "NONE"
    floor.data.materials.append(paper)
    return floor


def only_in(scene, obj, frame):
    """Store per-shot visibility for both the viewport and final renders."""
    for i in range(1, scene.frame_end + 1):
        obj.hide_render = obj.hide_viewport = i != frame
        obj.keyframe_insert(data_path="hide_render", frame=i)
        obj.keyframe_insert(data_path="hide_viewport", frame=i)
    obj.hide_render = obj.hide_viewport = scene.frame_current != frame


def light_frame(scene, floor, extents, preset, legacy, target=None, photography=None):
    lo, hi = extents
    span = max(hi - lo)
    center = (lo + hi) * 0.5 if target is None else target
    if not legacy:
        rig = studio.rig_for(preset, photography)
        paper = floor.active_material.node_tree.nodes["Principled BSDF"]
        paper.inputs["Base Color"].default_value = (0.624, 0.64, 0.657, 1)
        for socket, color in (
            (
                paper.inputs["Emission Color"],
                rig["paper"] if photography == "engineering" else paper_white(scene),
            ),
            (scene.world.node_tree.nodes["Background"].inputs[0], rig["world"]),
        ):
            socket.default_value = (*color, 1)
            socket.keyframe_insert(data_path="default_value")
    for name, offset, size, energy, color in studio.lights(preset, span, photography):
        if not legacy:
            name = f"{scene.frame_current} / {name}"
        light = link(scene, name, bpy.data.lights.new(name, "AREA"))
        direction = Vector(offset)
        if target is not None:
            # In a close-up the front strip should face the chosen port.
            direction = scene.camera.matrix_world.to_quaternion() @ Vector(
                (offset[0], offset[2], -offset[1])
            )
        light.location = center + direction * span
        aim(light, center)
        light.data.shape = "RECTANGLE"
        light.data.size, light.data.size_y = size
        light.data.energy = energy
        light.data.color = color
        if not legacy:
            only_in(scene, light, scene.frame_current)


def bounds(points):
    return tuple(Vector([f(axis) for axis in zip(*points)]) for f in (min, max))


def pose(scene, model, groups, opened):
    corners = {}
    for group in model["groups"]:
        node = groups[group["id"]]
        offset = Vector(group["offset"]) * (0.001 if opened else 0)
        node.location = offset
        node.keyframe_insert(data_path="location")
        corners[group["id"]] = [Vector(p) * 0.001 + offset for p in product(*zip(*group["bounds"]))]
    points = [p for box in corners.values() for p in box]
    lo, hi = bounds(points)
    center = (lo + hi) * 0.5

    cfg = model["camera"]
    yaw, pitch = (cfg["openYaw"], cfg["openPitch"]) if opened else (cfg["yaw"], cfg["pitch"])
    outward = Vector((sin(yaw) * cos(pitch), -cos(yaw) * cos(pitch), sin(pitch)))
    right = Vector((cos(yaw), sin(yaw), 0))
    up = outward.cross(right)
    half = tan(radians(cfg["fov"]) / 2)
    aspect = scene.render.resolution_x / scene.render.resolution_y
    distance = max(
        v.dot(outward) + max(abs(v.dot(right)) / aspect, abs(v.dot(up))) / (0.80 * half)
        for v in (p - center for p in points)
    )
    camera = scene.camera
    camera.data.sensor_fit = "VERTICAL"
    camera.data.lens = camera.data.sensor_height / (2 * half)
    camera.data.clip_start = 0.0001
    camera.location = center + distance * outward
    aim(camera, center)
    bpy.context.view_layer.update()
    return corners


def group_closeup(scene, targets, rear):
    """Fit the projected union, then require visible surface samples on every instance."""
    camera = scene.camera
    boxes = {k: [obj.matrix_world @ Vector(v) for v in obj.bound_box] for k, obj in targets.items()}
    vertices = [v for corners in boxes.values() for v in corners]
    lo, hi = bounds(vertices)
    center = (lo + hi) / 2
    aspect = scene.render.resolution_x / scene.render.resolution_y
    tangent = camera.data.sensor_height / (2 * camera.data.lens)
    deps = bpy.context.evaluated_depsgraph_get()
    for x, z in ((0.16, 0.12), (0, 0), (-0.16, 0.12)):
        outward = Vector((-x, 1, z) if rear else (x, -1, z)).normalized()
        axes = outward.to_track_quat("Z", "Y")
        right, up = (axes @ Vector(v) for v in ((1, 0, 0), (0, 1, 0)))
        distance = max(
            v.dot(outward) + max(abs(v.dot(right)) / aspect, abs(v.dot(up))) / (0.74 * tangent)
            for v in (p - center for p in vertices)
        )
        camera.location = center + distance * outward
        aim(camera, center)
        bpy.context.view_layer.update()
        hits = {}
        depths = []
        for name, corners in boxes.items():
            origin = sum(corners, Vector()) / len(corners)
            rx, ry = [max((p - origin).dot(axis) for p in corners) for axis in (right, up)]
            hits[name] = 0
            for u, v in product(range(-4, 5), repeat=2):
                ray = origin + (u * rx * right + v * ry * up) / 5 - camera.location
                hit = scene.ray_cast(deps, camera.location, ray.normalized())
                if hit[4] == targets[name]:
                    hits[name] += 1
                    depths.append((camera.location - hit[1]).dot(outward))
        if min(hits.values()) >= 4:
            return center, distance, hits, sorted(depths)[len(depths) // 2]
    return None


def closeup(scene, obj, extents, opened, surround=None, rear=False, precision=False):
    """Try the panel, sides, rear and top. Keep the first well-exposed angle."""
    camera = scene.camera
    lo, hi = extents
    center = (lo + hi) * 0.5
    target = obj.matrix_world @ (sum((Vector(v) for v in obj.bound_box), Vector()) / 8)
    size = max(obj.dimensions)
    aspect = scene.render.resolution_x / scene.render.resolution_y
    height = max((2.9 if opened else 4.1) * size, 0.2 * max(hi - lo)) / min(1, aspect)
    if surround is not None:
        # Verify ray hits on the selected terminal, then compose around all four cells.
        frame_center = surround.matrix_world @ (
            sum((Vector(v) for v in surround.bound_box), Vector()) / 8
        )
        frame_center.y += (1 if rear else -1) * surround.dimensions.y * 0.4
        frame_center.z -= surround.dimensions.z * 0.035
        padding = (1.36, 1.25) if precision else (1.62, 1.40)
        height = max(surround.dimensions.z * padding[0], surround.dimensions.x * padding[1] / aspect)
    distance = height * camera.data.lens / camera.data.sensor_height
    deps = bpy.context.evaluated_depsgraph_get()
    for angle in (
        (((-0.30, 1, 0.216) if rear else (0.30, -1, 0.216)),)
        if surround is not None
        else ((-0.12, 1, 0.23), (-0.3, 1, 0.28), (0.3, 1, 0.28))
        if rear
        else (
            (0.29 if opened else 0.12, -1, 0.52 if opened else 0.27),
            (1, -0.25, 0.27),
            (-1, -0.25, 0.27),
            (0.3, 1, 0.27),
            (0.18, -0.36, 1),
        )
    ):
        direction = Vector(angle).normalized()
        camera.location = (frame_center if surround is not None else target) + direction * distance
        if all(a < x < b for a, x, b in zip(lo, camera.location, hi)):
            continue
        # Sample the projected footprint, since a connector may have a hollow centre.
        axes = direction.to_track_quat("Z", "Y")
        right, up = (axes @ Vector(axis) for axis in ((1, 0, 0), (0, 1, 0)))
        corners = [obj.matrix_world @ Vector(v) - target for v in obj.bound_box]
        dx, dy = [max(p.dot(axis) for p in corners) for axis in (right, up)]
        hits = []
        for x, y in product(range(-4, 5), repeat=2):
            ray = target + (x * dx * right + y * dy * up) / 5 - camera.location
            hit = scene.ray_cast(deps, camera.location, ray.normalized())
            if hit[4] == obj:
                hits.append((x * x + y * y, hit[1]))
        if len(hits) >= 4:
            # Leave context on the inboard side of a peripheral connector.
            inset = (center - target).dot(right)
            shift = 0 if opened else 0.24 * size
            aim(
                camera,
                frame_center
                if surround is not None
                else target + right * max(-0.53 * size, min(0.53 * size, inset)) - up * shift,
            )
            bpy.context.view_layer.update()
            # A hollow connector's bounding-box centre can be in air. Select
            # the median visible surface depth near the optical target. The
            # final framing includes an intentional offset, so use axial depth.
            central = sorted(hits, key=lambda h: h[0])[:9]
            to_camera = camera.matrix_world.inverted()
            depths = sorted(-(to_camera @ point).z for _, point in central)
            return target, distance, len(hits), depths[len(depths) // 2]
    return None


def project(scene, point):
    p = world_to_camera_view(scene, scene.camera, point)
    return (p.x * scene.render.resolution_x, (1 - p.y) * scene.render.resolution_y)


def check_camera(scene, model, groups, framing):
    bpy.context.view_layer.update()
    for group in model["groups"]:
        uid = group["id"]
        matrix = groups[uid].matrix_world
        offset = Vector(group["offset"]) if framing == "exploded" else Vector()
        if (matrix.translation * 1000 - offset).length > 0.01 or any(
            abs(matrix[i][j] - (i == j)) > 1e-5 for i in range(3) for j in range(3)
        ):
            raise ValueError(f"{framing}: {uid} must use only its declared translation")
    camera = scene.camera
    forward = camera.matrix_world.to_quaternion() @ Vector((0, 0, -1))

    def pixel(point):
        p = world_to_camera_view(scene, camera, Vector(point) * 0.001)
        if not camera.data.clip_start < p.z < camera.data.clip_end:
            raise ValueError(f"{framing}: reference outside camera depth range")
        return (p.x * scene.render.resolution_x, (1 - p.y) * scene.render.resolution_y)

    return camera_check.measure(model, framing, camera.data.type, forward, pixel)


def record(scene, corners, parts):
    return {
        "camera_mm": list(scene.camera.location * 1000),
        "groups_px": {
            gid: project(scene, sum(box, Vector()) / len(box)) for gid, box in corners.items()
        },
        "parts_px": {pid: project(scene, obj.matrix_world.translation) for pid, obj in parts.items()},
    }


def anchors(scene, model, groups, corners):
    """Pick visible geometry near each projected silhouette, before adding type."""
    w, h = scene.render.resolution_x, scene.render.resolution_y
    camera = scene.camera
    rotation = camera.matrix_world.to_quaternion()
    focus = h * camera.data.lens / camera.data.sensor_height
    deps = bpy.context.evaluated_depsgraph_get()

    def cast(x, y):
        direction = rotation @ Vector((x - w / 2, h / 2 - y, -focus))
        hit, point, _, index, obj, _ = scene.ray_cast(deps, camera.location, direction.normalized())
        if not hit or not obj.parent or obj.type != "MESH" or index < 0:
            return None, None, None
        return obj, obj.data.polygons[index].material_index, point

    centers = {gid: project(scene, sum(box, Vector()) / 8) for gid, box in corners.items()}
    rows = sorted(model["groups"], key=lambda g: centers[g["id"]][1])
    last = {-1: 0, 1: 0}
    for i, row in enumerate(rows):
        gid = row["id"]
        side = -1 if i % 2 == 0 else 1
        center = Vector(centers[gid])
        box = [Vector(project(scene, p)) for p in corners[gid]]
        height = max(p.y for p in box) - min(p.y for p in box)
        edge = max(box, key=lambda p: side * p.x)
        enhanced = "studio" in model
        ratios = (0.78, 0.6, 0.4, 0.2, 0)
        deltas = (0, 0.1, -0.1, 0.25, -0.25, 0.4, -0.4)
        if enhanced:
            ratios = (0.94, 0.89, 0.84, 0.79, 0.74, 0.69, 0.64, 0.56, 0.46, 0.36, 0.25, 0, -0.32)
            deltas = tuple(k * 0.05 for k in range(-9, 10))
        u = min(w, h) / 1200
        lo, hi = bounds(corners[gid])
        best = None
        for ratio, delta in product(ratios, deltas):
            x, y = center.lerp(edge, ratio)
            y += delta * height
            obj, material, point = cast(x, y)
            if not obj or obj.parent != groups[gid]:
                continue
            if not enhanced:
                best = (0, obj, point)
                break
            # Prefer exposed, uninterrupted surfaces near the silhouette. Test
            # material slots too: printing and small parts may share one mesh.
            footprint = sum(
                cast(x + 6 * u * cos(radians(t)), y + 6 * u * sin(radians(t)))[:2] == (obj, material)
                for t in range(0, 360, 45)
            )
            clear = sum(cast(x + side * d * u, y - d * u)[0] is None for d in (10, 20, 30, 40))
            # A board is a better representative of a group than its soldered ICs.
            length = max(obj.dimensions) / max(hi - lo)
            score = footprint + clear * 0.7 + length * 5 + ratio * 3 - abs(delta)
            if best is None or score > best[0]:
                best = (score, obj, point)
        if best is None:
            raise ValueError(f"No visible anchor for {gid}. Adjust the exploded offsets or camera.")
        obj, point = best[1:]
        x, y = project(scene, point)
        margin = w * (0.045 if side < 0 else 0.955)
        top = max(70 * u, last[side] + 78 * u)
        y_line = max(top, y - 36 * u)
        end = x + side * abs(y_line - y)
        available = (margin - end) * side - 16 * u
        if enhanced and available < 210 * u:
            # For a portrait sheet, use the gap above this layer. Probe the
            # label area before adding any camera-local overlay geometry.
            width = min(w * 0.38, max(210, 20 * len(row["label"])) * u)
            for scale, step in product((1, 0.82, 0.66), range(18)):
                available = width * scale
                end = margin - side * (available + 16 * u)
                candidate = y_line - step * 12 * u
                if candidate >= top and all(
                    cast(margin + (end - margin) * t / 14, candidate - dy * u)[0] is None
                    for t, dy in product(range(15), (0, 14, 30, 46))
                ):
                    y_line = candidate
                    break
            else:
                raise ValueError(f"No clear label area for {gid}. Use a wider frame or stack.")
        if available < 80 * u or y_line > h - 90 * u:
            raise ValueError(f"No room for label {gid}. Use a wider frame or a steeper stack.")
        last[side] = y_line
        yield row, side, obj, point, margin, end, y_line, available


def ink(name, color):
    material = bpy.data.materials.new(name)
    material.diffuse_color = (*color, 1)
    tree = material.node_tree
    node = tree.nodes.new("ShaderNodeEmission")
    node.inputs["Color"].default_value = (*color, 1)
    tree.links.new(node.outputs[0], tree.nodes.get("Material Output").inputs[0])
    material.cycles.emission_sampling = "NONE"
    return material


class Overlay:
    """Camera-local vector artwork with editable, self-contained labels."""

    def __init__(self, scene, font_path, enhanced):
        self.enhanced = enhanced
        self.scene = scene
        self.font = None
        if font_path:
            # Rewrite before loading. Replacing a long VFont path with a short
            # one after loading leaves its previous bytes after the NUL.
            ext = font_path.suffix.lower()
            if ext not in {".ttf", ".otf", ".ttc"}:
                raise ValueError("Expected a TTF, OTF or TTC font")
            source = font_path.resolve(strict=True)
            alias = "labels" + ext
            with TemporaryDirectory() as work, chdir(work):
                shutil.copyfile(source, alias)
                self.font = bpy.data.fonts.load(alias)
                self.font.pack()
                if not self.font.packed_file:
                    raise ValueError("Unable to embed the selected font")
                self.font.filepath = "//" + alias
        self.w, self.h = scene.render.resolution_x, scene.render.resolution_y
        self.unit = min(self.w, self.h) / 1200
        camera = scene.camera
        self.depth = 0.003 if enhanced else camera.location.length * 0.06
        self.pixel = self.depth * camera.data.sensor_height / camera.data.lens / self.h
        self.dark = ink("Lettering", (0.015, 0.037, 0.065))
        self.accent = ink("Leaders", (0.008, 0.19, 0.26))
        self.white = ink("Anchor ring", (2.5, 2.5, 2.5))
        self.open_only = False

    def element(self, data, material, x, y, layer, scale=1):
        obj = link(self.scene, data.name, data)
        obj.parent = self.scene.camera
        # Each plane uses its own pixel scale so that depth never shifts the layout.
        z = 1 - layer * 0.005
        obj.location = (
            Vector(((x - self.w / 2) * self.pixel, (self.h / 2 - y) * self.pixel, -self.depth)) * z
        )
        obj.scale = (scale * self.pixel * z,) * 3
        data.materials.append(material)
        obj.visible_diffuse = obj.visible_glossy = obj.visible_shadow = False
        obj.visible_transmission = obj.visible_volume_scatter = False
        if self.open_only:
            only_in(self.scene, obj, 2)
        return obj

    def text(self, value, x, y, size, width, side=-1):
        data = bpy.data.curves.new(value, "FONT")
        data.body = value
        if self.open_only and self.font:
            data.font = self.font
        data.align_x = "LEFT" if side < 0 else "RIGHT"
        data.align_y = "CENTER"
        obj = self.element(data, self.dark, x, y, 3, size)
        bpy.context.view_layer.update()
        glyph_width = obj.bound_box[4][0] - obj.bound_box[0][0]
        glyph_height = obj.bound_box[2][1] - obj.bound_box[0][1]
        if min(glyph_width, glyph_height) <= 0:
            raise ValueError(f"Cannot typeset {value!r} with the selected font")
        # Custom fonts can reserve very different amounts of vertical whitespace.
        factor = 0.86 / glyph_height if self.open_only and self.font else 1
        factor = min(factor, width / (glyph_width * size))
        obj.scale *= factor
        return glyph_width * size * factor, glyph_height * size * factor

    def polygon(self, name, points, material, layer=0):
        data = bpy.data.meshes.new(name)
        data.from_pydata([(x, -y, 0) for x, y in points], [], [list(range(len(points)))])
        return self.element(data, material, 0, 0, layer)

    def line(self, name, a, b, width):
        delta = Vector(b) - Vector(a)
        normal = Vector((-delta.y, delta.x)).normalized() * (width / 2)

        def stroke(n, material, layer):
            self.polygon(
                name, [Vector(a) + n, Vector(b) + n, Vector(b) - n, Vector(a) - n], material, layer
            )

        if self.enhanced and self.open_only and a[1] != b[1]:
            stroke(normal * 1.65, self.white, -1)
        stroke(normal, self.accent, 0)

    def dot(self, name, x, y):
        for layer, radius, material in ((1, 8, self.white), (2, 5, self.accent)):
            r = radius * self.unit * (0.69 if self.enhanced else 1)
            self.polygon(
                name,
                [(x + r * cos(radians(i)), y + r * sin(radians(i))) for i in range(0, 360, 12)],
                material,
                layer,
            )

    def mark(self, backing=False):
        y, u = self.h - self.unit * 53, self.unit
        x = self.w * 0.045
        self.line("Concept", (x, y), (x + 33 * u, y), 5 * u)
        width, _ = self.text(
            "CONCEPT MODEL   /   NOT FOR FABRICATION", x + 50 * u, y, 26 * u, self.w * 0.87
        )
        if backing:
            left, right = x - 16 * u, x + 66 * u + width
            top, bottom = y - 21 * u, y + 21 * u
            panel = self.polygon(
                "Concept backing",
                [(left, top), (left, bottom), (right, bottom), (right, top)],
                ink("Concept paper", (1.01, 1.05, 1.12)),
                -1,
            )
            only_in(self.scene, panel, 3)

    def callouts(self, picked):
        self.open_only = True
        result = {}
        for row, side, obj, point, margin, end, y_line, available in picked:
            u = self.unit
            gid = row["id"]
            x, y = project(self.scene, point)
            stroke = max(1.8, 2.35 * u)
            self.line("Leader / " + gid, (margin, y_line), (end, y_line), stroke)
            self.line("Leader / " + gid, (end, y_line), (x, y), stroke)
            self.dot("Anchor / " + gid, x, y)
            _, height = self.text(row["label"], margin, y_line - 28 * u, 38 * u, available, side)
            if self.enhanced and height < 13 * u:
                raise ValueError(f"Label for {gid} is too small. Shorten it or use a wider frame.")
            result[gid] = {
                "label_height_px": height,
                "part": obj.get("instance_id", obj.name),
                "point_mm": list(point * 1000),
                "point_px": [x, y],
                "label": row["label"],
            }
        return result


def guide_axes(scene, model):
    """Short dashed ribbons in the actual assembly gaps, depth-tested by Cycles."""
    offsets = {g["id"]: g["offset"][2] for g in model["groups"]}
    parts = {p["id"]: p for p in model["parts"]}
    camera = scene.camera
    right = camera.matrix_world.to_3x3().col[0]
    inv = camera.matrix_world.inverted()
    unit = min(scene.render.resolution_x, scene.render.resolution_y) / 1200
    focal_px = scene.render.resolution_y * camera.data.lens / camera.data.sensor_height
    blue = ink("Mounting guide", (0.185, 0.279, 0.34))
    lines = []
    for guide in model["studio"]["guides"]:
        low, high = (parts[guide[k]] for k in ("lower", "upper"))
        start = low["bounds"][1][2] + offsets[low["group"]]
        end = high["bounds"][0][2] + offsets[high["group"]]
        if end <= start:
            continue
        a, b = (Vector((*guide["xy"], z)) * 0.001 for z in (start, end))
        span = (Vector(project(scene, b)) - Vector(project(scene, a))).length
        count = max(1, round(span / max(6, 11 * unit)))
        # Keep an unmarked margin at both ends. The ribbons must never
        # penetrate a PCB, occlude a label or cast a shadow on real hardware.
        vertices, faces = [], []
        for i in range(count):
            v = len(vertices)
            for t in (0.24, 0.76):
                point = a.lerp(b, (i + t) / count)
                depth = -(inv @ point).z
                radius = right * (max(0.9, 1.4 * unit) * depth / (2 * focal_px))
                vertices.extend((point - radius, point + radius))
            faces.append((v, v + 1, v + 3, v + 2))
        mesh = bpy.data.meshes.new("Guide / " + low["id"])
        mesh.from_pydata(vertices, [], faces)
        mesh.materials.append(blue)
        obj = link(scene, mesh.name, mesh)
        obj.visible_diffuse = obj.visible_glossy = obj.visible_shadow = False
        obj.visible_transmission = obj.visible_volume_scatter = False
        only_in(scene, obj, 2)
        lines.append({**guide, "gap_mm": [start, end], "dashes": count})
    return lines


def composite_mark(scene):
    """Put the editable concept line and type in a second, pinhole render."""
    overlay = bpy.data.scenes.new("Concept artwork")
    overlay.render.engine = "CYCLES"
    overlay.render.film_transparent = True
    overlay.render.resolution_x = scene.render.resolution_x
    overlay.render.resolution_y = scene.render.resolution_y
    overlay.render.resolution_percentage = 100
    overlay.cycles.samples = 16
    overlay.cycles.pixel_filter_type = "BOX"
    overlay.cycles.use_denoising = False
    overlay.camera = link(overlay, "Artwork camera", scene.camera.data.copy())
    overlay.camera.data.animation_data_clear()
    overlay.camera.data.dof.use_dof = False
    # Called before the exploded-view leaders are generated.
    for obj in tuple(scene.camera.children):
        obj.parent = overlay.camera
        overlay.collection.objects.link(obj)
        scene.collection.objects.unlink(obj)

    tree = bpy.data.node_groups.new("In-focus concept label", "CompositorNodeTree")
    tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    scene.compositing_node_group = tree
    over = tree.nodes.new("CompositorNodeAlphaOver")
    for i, (source, socket) in enumerate(((scene, "Background"), (overlay, "Foreground"))):
        layer = tree.nodes.new("CompositorNodeRLayers")
        layer.scene = source
        layer.location = (-460, 195 - i * 430)
        tree.links.new(layer.outputs["Image"], over.inputs[socket])
    output = tree.nodes.new("NodeGroupOutput")
    output.location = (300, 0)
    tree.links.new(over.outputs["Image"], output.inputs["Image"])


def inspect_png(path, width, height):
    """Measure the final, tone-mapped PNG in linear sRGB."""
    import numpy as np  # Part of the Blender distribution.

    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        if tuple(image.size) != (width, height):
            raise ValueError(f"{path.name} has unexpected dimensions")
        rgba = np.empty(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(rgba)
        # Blender exposes byte-image pixels as normalized sRGB, even after import.
        v = np.arange(256, dtype=np.float32) / 255
        linear = np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
        y = np.zeros(width * height, dtype=np.float32)
        for i, weight in enumerate((0.2126, 0.7152, 0.0722)):
            y += weight * linear[np.rint(rgba[i::4] * 255).astype(np.uint8)]
        return {
            "width": width,
            "height": height,
            "meanLuminance": round(float(y.mean()), 6),
            "nearBlackFraction": round(float((y <= 0.003).mean()), 6),
            "nearWhiteFraction": round(float((y >= 0.95).mean()), 6),
        }
    finally:
        bpy.data.images.remove(image)


def render(args):
    src, out = args.input.resolve(), args.out.resolve()
    model = json.loads((src / "scene.json").read_text(encoding="utf-8"))
    if model["version"] != 1 or type(model["concept"]) is not bool:
        raise ValueError("Expected a v1 scene with an explicit concept flag")
    if not args.font and any(not g["label"].isascii() for g in model["groups"]):
        raise ValueError("For non-ASCII group labels supply an authorized --font or use English names")
    out.mkdir(parents=True, exist_ok=True)
    config = model.get("studio", {})
    photography = config.get("photography", studio.DEFAULT_PHOTOGRAPHY)
    scene = configure(args, photography)
    if photography != "engineering" or any("spec" in p for p in model["parts"]):
        seamless_horizon(scene, photography)
    groups, parts = load_product(scene, src, model)
    scene.camera = link(scene, "Studio camera", bpy.data.cameras.new("Studio camera"))
    report = {
        "version": 1,
        "blender": bpy.app.version_string,
        "variant": model["variant"],
        "concept": model["concept"],
        "width": args.width,
        "height": args.height,
        "samples": args.samples,
        "photography": photography,
    }
    shots = {"hero": config.get("closed", "studio"), "exploded": config.get("open", "exploded")}
    depth_of_field = photography == "macro" and bool(config.get("macro"))
    if config.get("macro"):
        shots["macro"] = "macro"
    scene.frame_end = len(shots)
    recipe = studio.finishes(config)
    for material in bpy.data.materials:
        if material.name in recipe:
            studio.finish(material, recipe[material.name])
    for frame, (key, preset) in enumerate(shots.items(), start=1):
        scene.frame_set(frame)
        scene.timeline_markers.new(key, frame=frame)
        target = None
        for opened in (False, True) if key == "macro" else (key == "exploded",):
            corners = pose(scene, model, groups, opened)
            extents = bounds([p for box in corners.values() for p in box])
            if key != "macro":
                report[key] = record(scene, corners, parts)
                mode = "exploded" if opened else model["camera"].get("framing", "assembly")
                report[key]["projectionCheck"] = check_camera(scene, model, groups, mode)
                break
            pid = config["macro"]
            info = next(row for row in model["parts"] if row["id"] == pid)
            detail = model.get("detailParts")
            focus = (
                group_closeup(scene, {k: parts[k] for k in detail}, info.get("face") == "rear")
                if detail
                else closeup(
                    scene,
                    parts[pid],
                    extents,
                    opened,
                    parts.get(info.get("housing")),
                    info.get("face") == "rear",
                    photography == "precision",
                )
            )
            if focus:
                target, distance, hits, focus_depth = focus
                report[key] = {
                    "part": pid,
                    "pose": "exploded" if opened else "hero",
                    "camera_mm": list(scene.camera.location * 1000),
                    "target_mm": list(target * 1000),
                    "distance_mm": distance * 1000,
                    "target_px": project(scene, target),
                    "visibleSamples": hits[pid] if detail else hits,
                    **({"visibleByPart": hits} if detail else {}),
                }
                break
        else:
            raise ValueError(f"Macro target {detail or pid} is occluded. Choose an exposed part.")
        if depth_of_field:
            dof = scene.camera.data.dof
            dof.use_dof = key == "macro"
            dof.keyframe_insert(data_path="use_dof")
            if dof.use_dof:
                if focus_depth <= scene.camera.data.clip_start:
                    raise ValueError("Macro surface is behind the near plane")
                dof.focus_distance = focus_depth
                dof.aperture_fstop = 11
                report[key]["focus_mm"] = focus_depth * 1000
                report[key]["fStop"] = dof.aperture_fstop
        scene.camera.keyframe_insert(data_path="location")
        scene.camera.keyframe_insert(data_path="rotation_euler")
        if frame == 1:
            floor = backdrop(scene, extents, photography)
        else:
            floor.location.z = extents[0].z - 0.00001
        floor.keyframe_insert(data_path="location")
        light_frame(scene, floor, extents, preset, False, target, photography)
        if frame == 1:
            overlay = Overlay(scene, args.font, "studio" in model)
            if model["concept"]:
                overlay.mark(
                    not depth_of_field
                    and any(
                        p.get("housing") and p["id"] == model.get("studio", {}).get("macro")
                        for p in model["parts"]
                    )
                )
                if depth_of_field:
                    composite_mark(scene)
        elif frame == 2:
            bpy.context.view_layer.update()
            chosen = list(anchors(scene, model, groups, corners))
            report[key]["leaders"] = overlay.callouts(chosen)
            if config and config.get("guides"):
                report[key]["guides"] = guide_axes(scene, model)
        png = out / f"{key}.png"
        # Keep output directories out of the saved render settings.
        bpy.ops.render.render(write_still=False)
        bpy.data.images["Render Result"].save_render(str(png), scene=scene)
        report[key]["lighting"] = preset
        report[key]["image"] = inspect_png(png, args.width, args.height)
    scene.frame_set(1)
    bpy.ops.object.select_all(action="DESELECT")
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.region_3d.view_perspective = "CAMERA"
                area.spaces.active.overlay.show_overlays = False
                area.spaces.active.shading.color_type = "MATERIAL"
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "product.blend"), compress=True)
    (out / "rendered.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def load_engine():
    global bpy, world_to_camera_view, Vector
    try:
        import bpy
        from bpy_extras.object_utils import world_to_camera_view
        from mathutils import Vector
    except ModuleNotFoundError as error:
        raise SystemExit(
            f"{error}. Use Blender in background mode or install bpy, see references/blender.md"
        )


if __name__ == "__main__":
    args = arguments()
    load_engine()
    render(args)
