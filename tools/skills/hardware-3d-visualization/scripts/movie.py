"""Build product footage from the same GLB, with or without regenerating the assembly."""

from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

import audit
import privacy
from project import digest, read, require, save
import workspace

ROOT = Path(__file__).resolve().parents[1]
BASE_FILES = ("product.glb", "scene.json", "system.drawio")
# The dark studio timelines share story.mjs, Cycles and continuous motion checks.
STORY_SECONDS = {"assembly": 24, "cinematic": 30, "arc": 12, "exploded-orbit": 24}
PRESET_SECONDS = {"orbit360": 18, **STORY_SECONDS}


def options(cmd):
    cmd.add_argument(
        "--video-preset",
        choices=tuple(PRESET_SECONDS),
        help="orbit360 (default), staged assembly, cinematic teardown, closed arc or exploded orbit",
    )
    cmd.add_argument(
        "--video-quality",
        choices=("standard", "premium"),
        help="Standard 1080p30, premium 2160p60. Explicit dimensions and fps win.",
    )
    cmd.add_argument("--width", type=int)
    cmd.add_argument("--height", type=int)
    cmd.add_argument("--fps", type=int)
    cmd.add_argument(
        "--seconds",
        type=int,
        help="override duration (" + ", ".join(f"{k} {v}s" for k, v in PRESET_SECONDS.items()) + ")",
    )
    cmd.add_argument("--gpu", action="store_true", help="request hardware WebGL instead of SwiftShader")
    cmd.add_argument("--cache", type=Path, help="separate directory for resumable video segments")
    cmd.add_argument("--resume", action="store_true", help="reuse verified segments from --cache")


def settings(args, parser):
    enabled = args.command == "video" or args.video
    if not enabled and (
        args.video_preset or args.video_quality or args.gpu or args.cache or args.resume
    ):
        parser.error("--video-preset, --video-quality, --gpu, --cache and --resume require --video")
    if getattr(args, "probe", None) and (args.resume or args.cache):
        parser.error("--probe does not use --resume or --cache")
    if args.resume and not args.cache:
        parser.error("--resume requires --cache")
    args.video_preset = args.video_preset or "orbit360"
    if args.seconds is None:
        args.seconds = PRESET_SECONDS[args.video_preset]
    args.video_quality = args.video_quality or "standard"
    width, height, fps = (3840, 2160, 60) if args.video_quality == "premium" else (1920, 1080, 30)
    if not enabled:
        width, height = 1280, 720
    if args.width is None:
        args.width = width
    if args.height is None:
        args.height = height
    if args.fps is None:
        args.fps = fps
    if (
        not 240 <= min(args.width, args.height) <= max(args.width, args.height) <= 8192
        or min(getattr(args, "samples", 1), args.seconds, args.fps) < 1
    ):
        parser.error("invalid resolution or render settings")
    if enabled and args.fps * args.seconds < 2:
        parser.error("MP4 requires at least two frames")
    if enabled and (args.width % 2 or args.height % 2 or args.fps > 120 or args.seconds > 3600):
        parser.error("MP4 requires even width and height, 1..120 fps, 1..3600 seconds")


def check_cache(args, source, out):
    if not args.cache:
        return
    require(not args.cache.is_symlink(), "symlinked video cache")
    cache = args.cache.resolve()
    for path in (source, out, args.project, getattr(args, "reuse_stills", None)):
        if path:
            require(
                not cache.is_relative_to(path.resolve()) and not path.resolve().is_relative_to(cache),
                "keep the video cache separate from source and result directories",
            )
    if args.resume:
        require(cache.is_dir(), "missing video cache for --resume")
    elif cache.exists():
        require(cache.is_dir() and not any(cache.iterdir()), "use a fresh --cache or --resume")


def viewer(out, report):
    report["viewerRecipe"] = audit.viewer_recipe(ROOT)
    for name in ("three", "esbuild", "playwright-core"):
        package = workspace.environment("web") / "node_modules" / name / "package.json"
        if package.exists():
            report["tools"][name] = read(package)["version"]
    report["tools"]["node"] = subprocess.check_output(["node", "--version"], text=True).strip()
    command = ["node", ROOT / "viewer/build.mjs", "--input", out, "--out", out / "viewer.html"]
    subprocess.run(command, check=True, stdout=sys.stderr)
    return command


def render(args, out, report, *, probe=None):
    settings = {"width": args.width, "height": args.height, "fps": args.fps, "seconds": args.seconds}
    report["motion"] = dict(
        preset=args.video_preset, quality=args.video_quality, gpuRequested=args.gpu, **settings
    )
    command = [
        "node",
        ROOT / "viewer/video.mjs",
        "--input",
        out / "viewer.html",
        "--preset",
        args.video_preset,
        "--quality",
        args.video_quality,
    ]
    for name, value in settings.items():
        command.extend(["--" + name, str(value)])
    if args.gpu:
        command.append("--gpu")
    if probe is not None:
        subprocess.run([*command, "--probe", probe], check=True, stdout=sys.stderr)
        return
    if args.cache:
        command.extend(["--cache", args.cache.resolve()])
    if args.resume:
        command.append("--resume")
    report["tools"]["ffmpeg"] = (
        subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0].split()[2]
    )
    path = out / "demo.mp4"
    subprocess.run([*command, "--out", path], check=True, stdout=sys.stderr)
    report["video"] = audit.video(path, **settings)


def _probe_report(path, report):
    frames = sorted(path.glob("*.png"))
    require(len(frames) == 8, "expected eight motion review frames")
    names = [p.name for p in frames] + ["motion.json"]
    require(
        all(not (path / name).is_symlink() and (path / name).is_file() for name in names)
        and not (path / "probe.json").exists()
        and not (path / "probe.json").is_symlink(),
        "unexpected or incomplete motion review files",
    )
    motion = report["motion"]
    for frame in frames:
        with frame.open("rb") as f:
            header = f.read(24)
        require(
            len(header) == 24
            and struct.unpack_from(">2I", header, 16) == (motion["width"], motion["height"]),
            "motion review frame dimensions differ",
        )
    report["outputs"] = {name: digest(path / name) for name in names}
    save(path / "probe.json", report)
    privacy.require_clean(privacy.scan_review(path, [*names, "probe.json"]))


def from_build(args, hashes, version):
    """Repackage a verified scene with the current viewer. Never run an old HTML file."""
    source = args.directory.resolve(strict=True)
    target = args.probe or args.out
    require(not target.exists() and not target.is_symlink(), "choose a fresh video output directory")
    target = target.resolve()
    require(not target.is_relative_to(source), "keep video output outside the source build")
    if args.project:
        require(not target.is_relative_to(args.project), "keep video output outside the source project")
    check_cache(args, source, target)
    baseline = audit.verify(source, hashes)
    require(baseline.get("inputs") and baseline.get("toolVersion"), "missing source build provenance")
    report = dict(
        version=1,
        toolVersion=version,
        sourceToolVersion=baseline["toolVersion"],
        reused={name: baseline["outputs"][name] for name in BASE_FILES},
        tools={},
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent, prefix=".movie-") as tmp:
        out = Path(tmp) / "build"
        out.mkdir()
        for name, expected in report["reused"].items():
            shutil.copyfile(source / name, out / name)
            require(digest(out / name) == expected, f"source changed: {name}")
        viewer(out, report)
        probe = Path(tmp) / "probe" if args.probe else None
        render(args, out, report, probe=probe)
        require(report["viewerRecipe"] == audit.viewer_recipe(ROOT), "viewer changed during rendering")
        for name, expected in report["reused"].items():
            require(digest(out / name) == expected, f"render modified scene file: {name}")
        if probe:
            _probe_report(probe, report)
        else:
            # Preserve source hashes and distribution restrictions, never inherit stale media reports.
            for key in (
                "staticRecipe",
                "validation",
                "variant",
                "concept",
                "reviews",
                "inputs",
                "distribution",
                "warnings",
                "scope",
                "counts",
                "pending",
                "glb",
                "evidenceBoundaries",
            ):
                if key in baseline:
                    report[key] = baseline[key]
            report["outputs"] = audit.inventory(out)
            report["privacy"] = privacy.scan(out, expected=report["outputs"])
            privacy.require_clean(report["privacy"])
            report["status"] = "complete"
            save(out / "manifest.json", report)
            audit.verify(out, baseline["inputs"])
        require(
            not target.exists() and not target.is_symlink(), "video output appeared during rendering"
        )
        (probe or out).rename(target)
    return dict(status="complete", out=str(target), privacy="passed", motion=report["motion"])
