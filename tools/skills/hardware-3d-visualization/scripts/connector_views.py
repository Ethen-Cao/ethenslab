#!/usr/bin/env python3
"""Render verified supplier meshes in repeatable connector-facing views in Blender."""

import argparse
import json
from math import cos, degrees, radians, sin
from pathlib import Path

import blender_render as render
import connector_library as library
import review_output


def photograph(row, args, out):
    import numpy as np

    stats = library.check(row)
    model = library.mesh_folder(row) / library.MODEL
    scene = render.configure(args)
    bpy = render.bpy
    scene.frame_end = 1
    scene.view_settings.exposure = -0.45
    render.seamless_horizon(scene)
    bpy.ops.import_scene.gltf(filepath=str(model), merge_vertices=True)
    root = scene.objects["model"]
    root.rotation_mode = "XYZ"
    root.rotation_euler = tuple(map(radians, row["viewRotation"]))
    bpy.context.view_layer.update()
    # Use the actual surface, not the corners of a rotated axis-aligned box.
    points = []
    for obj in scene.objects:
        if obj.type != "MESH":
            continue
        verts = np.empty(len(obj.data.vertices) * 3, dtype=np.float32)
        obj.data.vertices.foreach_get("co", verts)
        matrix = np.asarray(obj.matrix_world)
        points.append(verts.reshape((-1, 3)) @ matrix[:3, :3].T + matrix[:3, 3])
    pts = np.concatenate(points)
    lo, hi = (render.Vector(v) for v in (pts.min(0), pts.max(0)))
    span = max(hi - lo)
    if abs(span * 1000 - max(stats["dimensionsMM"])) > 0.1:
        raise ValueError("wrong mesh scale")
    # Shader-only highlight roll-off. No geometric modifications to the STEP or GLB.
    for material in bpy.data.materials:
        tree = material.node_tree
        if tree and (shader := tree.nodes.get("Principled BSDF")):
            edge = tree.nodes.new("ShaderNodeBevel")
            edge.samples = 3
            edge.inputs["Radius"].default_value = 0.000040
            tree.links.new(edge.outputs[0], shader.inputs["Normal"])
    floor = render.backdrop(scene, (lo, hi))
    render.light_frame(scene, floor, (lo, hi), "studio", False, photography="precision")
    camera = render.link(scene, "Lens", bpy.data.cameras.new("Lens"))
    scene.camera = camera
    camera.data.type = "ORTHO"
    camera.data.clip_start = 0.0001
    camera.data.clip_end = span * 200
    yaw, el = map(radians, (0, 0) if args.front else (31, 19))
    view = render.Vector((sin(yaw) * cos(el), -cos(yaw) * cos(el), sin(el)))
    target = (lo + hi) * 0.5
    camera.location = target + view * (span * 5)
    render.aim(camera, target)
    bpy.context.view_layer.update()
    axes = np.asarray(camera.matrix_world)[:3, :2]
    xy = (pts - np.asarray(target)) @ axes
    center = (xy.max(0) + xy.min(0)) * 0.5
    camera.location += render.Vector(axes @ center)
    width, height = np.ptp(xy, axis=0)
    camera.data.ortho_scale = max(width, height * args.width / args.height) * 1.185
    if args.front:
        floor.hide_render = True
    bpy.context.view_layer.update()
    bpy.ops.render.render(write_still=False)
    bpy.data.images["Render Result"].save_render(str(out), scene=scene)
    metrics = render.inspect_png(out, args.width, args.height)
    if not 0.01 < metrics["meanLuminance"] < 0.98:
        raise ValueError("check output exposure")
    return dict(
        mpn=row["mpn"],
        distribution="local-only",
        stepSha256=row["sha256"],
        meshSha256=stats["meshSha256"],
        pngSha256=library.digest(out),
        rotation=row["viewRotation"],
        yawPitch=[round(degrees(v)) for v in (yaw, el)],
        **metrics,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("ids", nargs="*")
    p.add_argument("--family")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--width", type=int, default=1440)
    p.add_argument("--height", type=int, default=1080)
    p.add_argument("--samples", type=int, default=16)
    p.add_argument("--front", action="store_true")
    args = p.parse_args()
    if min(args.width, args.height) < 240 or args.samples < 1:
        p.error("use at least 240 pixels per side and one sample")
    rows = library.select(library.entries(), args.ids, args.family)
    stems = [row["mpn"] + ("-front" if args.front else "") for row in rows]
    names = [stem + ext for stem in stems for ext in (".png", ".json")]
    try:
        with review_output.review_set(args.out, names, append=True) as work:
            render.load_engine()
            for row, name in zip(rows, stems, strict=True):
                metrics = photograph(row, args, work / (name + ".png"))
                (work / (name + ".json")).write_text(
                    json.dumps(metrics, indent=2, allow_nan=False) + "\n", encoding="utf-8"
                )
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    print(f"Rendered and checked {len(stems)} local review image(s).")


if __name__ == "__main__":
    main()
