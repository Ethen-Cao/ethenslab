#!/usr/bin/env python3
"""Render a shared product timeline with Blender Cycles from a verified build."""

import argparse
from contextlib import contextmanager
from math import dist, hypot
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

import audit
import articulation
import blender_render as render
from contracts import number, vec
from cycles_stage import Stage
import hardware
from movie import BASE_FILES, STORY_SECONDS
import privacy
from project import digest, read, require, save
import review_output
import trials

STORY = Path(__file__).resolve().parents[1] / "viewer/story.mjs"


def settings(args):
    if args.seconds is None:
        args.seconds = STORY_SECONDS[args.preset]
    require(
        all(240 <= n <= 8192 and n % 2 == 0 for n in (args.width, args.height))
        and 1 <= args.samples <= 4096
        and 1 <= args.fps <= 120
        and 1 <= args.seconds <= 3600
        and args.fps * args.seconds >= 2,
        "invalid resolution, samples, frame rate or duration",
    )
    if args.frames is not None:
        require(
            args.frames
            and len(set(args.frames)) == len(args.frames)
            and min(args.frames) >= 0
            and max(args.frames) < args.fps * args.seconds,
            "use distinct zero-based frame indices within the movie",
        )
    return {key: getattr(args, key) for key in ("width", "height", "fps", "seconds")}


def _camera(view):
    require(
        isinstance(view, dict)
        and vec(view.get("eye"))
        and vec(view.get("target"))
        and dist(view["eye"], view["target"]) > 0
        and number(view.get("fov"))
        and 0 < view["fov"] < 180
        and isinstance(view.get("shot"), str)
        and view["shot"]
        and isinstance(view.get("detail", False), bool),
        "invalid camera",
    )
    shot = view["shot"]
    if shot in ("core", "board", "ports", "rear"):
        dx, dy, dz = (a - b for a, b in zip(view["eye"], view["target"]))
        panel = shot in ("ports", "rear")
        require(
            view.get("detail")
            and number(view.get("orthoHeight"))
            and view["orthoHeight"] > 0
            and "perspectiveWeight" not in view
            and abs(dx) < 1e-6
            and (dy > 0 if shot == "rear" else dy < 0)
            and (abs(dz) < 1e-6 if panel else dz > 0),
            "expected axis-aligned orthographic detail",
        )
    else:
        require("orthoHeight" not in view, "unexpected orthographic camera")
        if "perspectiveWeight" in view:
            k = view["perspectiveWeight"]
            require(
                view.get("detail") and shot in ("surface", "drawer") and number(k) and 0 <= k <= 1,
                "invalid perspective transition",
            )


def validate_plan(plan, motion, groups):
    for k, v in motion.items():
        require(plan[k] == v, f"inconsistent storyboard {k}")
    frames = plan["frames"]
    require(len(frames) == plan["fps"] * plan["seconds"], "incomplete storyboard")
    for row in frames:
        _camera(row)
        if "dissolve" in row:
            other = row["dissolve"]
            _camera(other)
            require(
                other.keys()
                <= {
                    "eye",
                    "target",
                    "fov",
                    "shot",
                    "detail",
                    "orthoHeight",
                    "perspectiveWeight",
                    "weight",
                }
                and number(other.get("weight"))
                and 0 < other["weight"] <= 0.5,
                "invalid secondary camera or dissolve weight",
            )
        require(
            number(row["light"])
            and row["light"] >= 0
            and set(row["shifts"]) == groups
            and all(map(vec, row["shifts"].values())),
            "invalid light or group positions",
        )
        for key, r in row.get("rotations", {}).items():
            require(
                key in groups
                and vec(r["pivot"])
                and vec(r["axis"])
                and hypot(*r["axis"]) > 0
                and number(r["angle"]),
                "invalid group rotation",
            )
    return frames


@contextmanager
def encoder(path, fps):
    """Stream lossless frames to a single encoder with bounded temporary storage."""
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "image2pipe",
        "-framerate",
        str(fps),
        "-vcodec",
        "png",
        "-i",
        "pipe:0",
        "-an",
        "-vf",
        "scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,format=yuv420p",
        "-c:v",
        "libx264",
        "-threads",
        "6",
        "-preset",
        "fast",
        "-crf",
        "13",
        "-color_range",
        "tv",
        "-colorspace",
        "bt709",
        "-color_trc",
        "bt709",
        "-color_primaries",
        "bt709",
        "-video_track_timescale",
        str(1000 * fps),
        "-movflags",
        "+faststart",
        path,
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as process:
        try:
            with process.stdin as stream:
                yield stream
            require(process.wait() == 0, "FFmpeg failed to encode the movie")
        except BaseException:
            if process.poll() is None:
                process.kill()
            raise


def _dissolve(primary, secondary, weight, out, short_side, proof_box=None):
    """Mix two fully opaque, tone-mapped RGB views before YUV conversion."""
    graph = f"[0:v]format=gbrp[a];[1:v]format=gbrp[b];[a][b]blend=all_mode=normal:all_opacity={weight}"
    # Focus is sharp at both ends and softest where the views overlap equally.
    sigma = 2.25 * short_side / 1080 * (4 * weight * (1 - weight)) ** 2
    if sigma > 0.1:
        blur = f"gblur=sigma={sigma}:steps=3"
        if proof_box:
            x, y, w, h = proof_box
            graph += (
                f",split=3[scene][proof][mask];[scene]{blur}[soft];"
                f"[mask]drawbox=color=black:t=fill,drawbox={x}:{y}:{w}:{h}:white:fill,"
                f"gblur=sigma={short_side / 216}:steps=3,format=gbrp[region];"
                "[soft][proof][region]maskedmerge"
            )
        else:
            graph += "," + blur
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-i",
            secondary,
            "-i",
            primary,
            "-filter_complex_threads",
            "2",
            "-filter_complex",
            graph + ",format=rgb24",
            "-frames:v",
            "1",
            "-threads",
            "2",
            "-compression_level",
            "1",
            out,
        ],
        check=True,
    )


def capture(stage, index, frame, path, scratch):
    points = stage.pose(index, frame)

    def shoot(view, png):
        info = stage.frame_camera(view, points)
        stage.save(png)
        return info

    if "dissolve" not in frame:
        return shoot(frame, path)
    other = frame["dissolve"]
    a, b = scratch / "primary.png", scratch / "secondary.png"
    info = shoot(frame, a)
    info["dissolve"] = dict(**shoot(other, b), weight=other["weight"])
    size = stage.scene.render
    _dissolve(a, b, other["weight"], path, min(size.resolution_x, size.resolution_y), stage.proof_box)
    return info


def film(args, src, model, frames, work, report, spans):
    render.load_engine()
    stage = Stage(args, src, model, spans)
    report["blender"] = render.bpy.app.version_string
    if args.frames:
        report["frames"] = []
        for index in args.frames:
            path = work / f"frame-{index:06d}.png"
            info = capture(stage, index, frames[index], path, work.parent)
            stats = render.inspect_png(path, args.width, args.height)
            report["frames"].append(
                dict(
                    index=index,
                    **info,
                    image=stats,
                    sha256=digest(path),
                )
            )
    else:
        png = work.parent / "still.png"
        gains = []
        orthographic = []
        transitions = []
        with encoder(work / "demo.mp4", args.fps) as stream:
            for index, frame in enumerate(frames):
                info = capture(stage, index, frame, png, work.parent)
                for view in (info, info.get("dissolve")):
                    if view and "perspectiveWeight" in view:
                        transitions.append(view["orthoApproxBoundPx"])
                    elif view:
                        group = orthographic if view["projection"] == "ORTHO" else gains
                        group.append(view["nearFarRatio"])
                stream.write(png.read_bytes())
        report["minNearFarRatio"] = min(gains)
        if transitions:
            report["transitionViews"] = len(transitions)
            report["maxOrthoApproxBoundPx"] = max(transitions)
        if orthographic:
            report["maxOrthoRatioError"] = max(abs(1 - g) for g in orthographic)
    if stage.spans:
        report["maxMeshStrain"] = max(span.worst for span in stage.spans)
    save(work / "rendered.json", report)


def run(args):
    dims = settings(args)
    src = args.input.resolve(strict=True)
    require(not args.out.exists() and not args.out.is_symlink(), "use a fresh output directory")
    out = args.out.resolve()
    require(not out.is_relative_to(src), "keep review outside the source build")
    baseline = audit.verify(src)
    require(baseline.get("inputs") and baseline.get("toolVersion"), "missing build provenance")
    reused = {k: baseline["outputs"][k] for k in BASE_FILES}
    motion = dict(preset=args.preset, **dims)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".cycles-") as tmp:
        copy, work = Path(tmp) / "model", Path(tmp) / "output"
        copy.mkdir()
        work.mkdir()
        for name, expected in reused.items():
            shutil.copyfile(src / name, copy / name)
            require(digest(copy / name) == expected, "model changed during copy")
        model = read(copy / "scene.json")
        require(
            model["version"] == 1
            and type(model["concept"]) is bool
            and model["concept"] is baseline["concept"],
            "invalid scene",
        )
        plan = Path(tmp) / "story.json"
        cmd = ["node", STORY, "--input", copy / "scene.json", "--out", plan]
        for key, value in motion.items():
            cmd.extend(["--" + key, str(value)])
        subprocess.run(cmd, check=True)
        frames = validate_plan(read(plan), motion, {g["id"] for g in model["groups"]})
        report = dict(
            engine="Cycles",
            samples=args.samples,
            motion=motion,
            planSha256=digest(plan),
            concept=model["concept"],
            distribution=baseline.get("distribution", "local-only"),
            reused=reused,
            toolVersion=hardware.VERSION,
            sourceToolVersion=baseline["toolVersion"],
        )
        spans = []
        if args.articulation:
            path = args.articulation
            require(path.is_file() and path.suffix.lower() == ".json", "expected articulation JSON")
            key = digest(path)
            spans = articulation.bind(read(path), model, frames)
            require(key == digest(path), "articulation changed during loading")
            report["articulationSha256"] = key
        with review_output._engine():
            film(args, copy, model, frames, work, report, spans)
        for name, expected in reused.items():
            require(digest(copy / name) == expected == digest(src / name), "model changed during render")
        if args.frames:
            names = ["rendered.json", *(f"frame-{i:06d}.png" for i in args.frames)]
            privacy.require_clean(privacy.scan_review(work, names))
        else:
            for name in reused:
                (copy / name).rename(work / name)
            manifest = dict(
                **report,
                version=1,
                status="complete",
                outputs=audit.inventory(work),
                video=audit.video(work / "demo.mp4", **dims),
            )
            for key in ("inputs", "reviews", "variant", "validation", "warnings", "evidenceBoundaries"):
                if key in baseline:
                    manifest[key] = baseline[key]
            manifest["privacy"] = privacy.scan(work, expected=manifest["outputs"])
            privacy.require_clean(manifest["privacy"])
            save(work / "manifest.json", manifest)
            audit.verify(work, baseline["inputs"])
        require(not out.exists() and not out.is_symlink(), "output appeared during render")
        work.rename(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--preset",
        choices=tuple(STORY_SECONDS),
        default="cinematic",
        help="shared camera timeline (default: cinematic)",
    )
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument(
        "--seconds",
        type=int,
        help="override duration (" + ", ".join(f"{k} {v}s" for k, v in STORY_SECONDS.items()) + ")",
    )
    parser.add_argument("--samples", type=int, default=32)
    parser.add_argument("--articulation", type=Path, help="optional joint and flexible mesh bindings")
    parser.add_argument("--frames", type=int, nargs="+", help="zero-based PNG indices instead of MP4")
    args = parser.parse_args()
    try:
        with trials.reading(args.input):
            run(args)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
