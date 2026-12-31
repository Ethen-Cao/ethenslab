#!/usr/bin/env python3
"""Render project-defined cameras from a verified build. No geometry changes."""

import argparse
import json
from math import cos, radians, sin
from pathlib import Path

import audit
import blender_render as render
from project import digest
import studio
import review_output
import trials
from view_config import check_views, framing


def shot(src, out, key, model, args, config):
    mid, width, aspect, yaw, pitch, distance = (
        config[k] for k in ("center", "width", "aspect", "yaw", "pitch", "distance")
    )
    args.height = round(args.width / aspect)
    style = model.get("studio", {}).get("photography", studio.DEFAULT_PHOTOGRAPHY)
    scene = render.configure(args, style)
    scene.frame_end = 1
    scene.view_settings.exposure = config.get("exposure", studio.VIEW_EXPOSURE)
    render.seamless_horizon(scene, style)
    groups, _ = render.load_product(scene, src, model)
    scene.camera = render.link(scene, "Review camera", render.bpy.data.cameras.new("Review camera"))
    mode = framing(config)
    opened = mode == "exploded"
    if opened and len({tuple(g["offset"]) for g in model["groups"]}) < 2:
        raise ValueError(f"{key}: exploded view needs relative group offsets")
    corners = render.pose(scene, model, groups, opened)
    camera = scene.camera
    camera.animation_data_clear()
    target = render.Vector(mid) * 0.001
    a, b = radians(yaw), radians(pitch)
    camera.location = target + render.Vector((sin(a) * cos(b), -cos(a) * cos(b), sin(b))) * (
        distance * width * 0.001
    )
    camera.data.sensor_fit = "VERTICAL"
    camera.data.lens = camera.data.sensor_height * distance * args.width / args.height
    render.aim(camera, target)
    render.bpy.context.view_layer.update()
    extents = render.bounds([p for box in corners.values() for p in box])
    if "lightBounds" in config:
        # Keep light sizes and reflections independent of the tails outside the frame.
        extents = tuple(render.Vector(v) * 0.001 for v in config["lightBounds"])
    floor = render.backdrop(scene, extents, style)
    finishes = studio.finishes(model.get("studio", {}))
    for material in render.bpy.data.materials:
        if material.name in finishes:
            studio.finish(material, finishes[material.name])
    preset = config.get("lighting", "engineering" if style == "engineering" else "studio")
    mid_y = (extents[0].y + extents[1].y) * 0.5
    rear_camera = camera.location.y > mid_y + 1e-3
    render.light_frame(
        scene,
        floor,
        extents,
        preset,
        False,
        target=target if preset == "macro" or rear_camera else None,
        photography=style,
    )
    if "fill" in config:
        # Lower fill preserves the opaque shell, metal edge and cavity depth.
        for obj in scene.objects:
            if obj.type == "LIGHT" and obj.name.endswith(
                ("Panel fill", "Cavity fill", "Front", "Pin strip")
            ):
                obj.data.energy *= config["fill"]
    if "paper" in config:
        floor.active_material.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (
            *config["paper"],
            1,
        )
    # A small in-camera proof mark is kept on every shot including close-ups.
    overlay = render.Overlay(scene, None, True)
    mark = "CONCEPT   /   " + key.upper()
    u = min(max(overlay.unit * 1.15, args.width / 1980), args.width / 560)
    x, y = 36 * u, overlay.h - 41 * u
    if config.get("mark") == "right":
        x = overlay.w - 338 * u
    elif config.get("mark") == "compact":
        u *= 0.72
        x = 31 * u
    elif config.get("mark") == "center":
        x = overlay.w * 0.50 - 149 * u
    overlay.polygon(
        "Proof",
        [
            (x - 15 * u, y - 22 * u),
            (x + 313 * u, y - 22 * u),
            (x + 313 * u, y + 22 * u),
            (x - 15 * u, y + 22 * u),
        ],
        overlay.white,
        0,
    )
    overlay.text(mark, x, y, 24 * u, 296 * u)
    render.composite_mark(scene)
    # The proof overlay has its own pinhole camera. Change only the product
    # camera after the overlay is detached, keeping its pixel coordinates.
    if config.get("projection") == "orthographic":
        camera.data.type = "ORTHO"
        camera.data.sensor_fit = "HORIZONTAL"
        camera.data.ortho_scale = width * 0.001
    check = render.check_camera(scene, model, groups, mode) if mode else None
    path = out / (key + ".png")
    render.bpy.ops.render.render(write_still=False)
    render.bpy.data.images["Render Result"].save_render(str(path), scene=scene)
    stats = render.inspect_png(path, args.width, args.height)
    if check:
        stats["projectionCheck"] = check
    return stats


def project_cameras(model, args):
    if model.get("version") != 1 or not model.get("concept"):
        raise ValueError("expected a v1 concept build")
    return check_views(model.get("views"))


def render_set(src, out, selector, args):
    src = src.resolve(strict=True)
    if out.resolve().is_relative_to(src):
        raise ValueError("keep the view directory outside the input build")
    manifest = audit.verify(src)
    inputs = {k: manifest["outputs"][k] for k in ("product.glb", "scene.json")}
    model = json.loads((src / "scene.json").read_text(encoding="utf-8"))
    cameras = selector(model, args)
    names = args.views or list(cameras)
    if not 1 <= args.samples <= 4096 or not 760 <= args.width <= 8192:
        raise ValueError("choose a width of 760..8192 pixels and 1..4096 samples")
    if len(set(names)) != len(names) or not set(names) <= cameras.keys():
        raise ValueError("expected distinct camera ids from the selected project")
    if any(not 240 <= round(args.width / cameras[name]["aspect"]) <= 8192 for name in names):
        raise ValueError("view height outside 240..8192 pixels")
    with review_output.review_set(out, ["views.json", *(k + ".png" for k in names)]) as work:
        render.load_engine()
        results = {}
        for key in names:
            stats = shot(src, work, key, model, args, cameras[key])
            results[key] = dict(**stats, camera=cameras[key], sha256=digest(work / (key + ".png")))
        if any(digest(src / k) != sha for k, sha in inputs.items()):
            raise ValueError("the assembly changed during rendering")
        report = dict(
            concept=True,
            distribution=manifest.get("distribution", "local-only"),
            inputs=inputs,
            samples=args.samples,
            views=results,
        )
        (work / "views.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def main(selector=project_cameras):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--views",
        nargs="+",
    )
    parser.add_argument("--width", type=int, default=2160)
    parser.add_argument("--samples", type=int, default=24)
    args = parser.parse_args()
    try:
        with trials.reading(args.input):
            render_set(args.input, args.out, selector, args)
    except (OSError, KeyError, ValueError, ImportError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
