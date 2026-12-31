#!/usr/bin/env python3
"""Build a review set from a hardware project. Always write to a fresh directory."""

import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import audit
import geometry
import catalog
import interference
import mounting
import panel_lint
import project
import privacy
import review_output
import studio
import topology
import travel
import trials
import wire_clearance
import workspace

ROOT = Path(__file__).resolve().parent.parent
SIBLING = ROOT.parent / "cockpit-system-diagram"


def inputs(root, files, parts):
    summary = {name + ".json": project.digest(root / (name + ".json")) for name in files}
    summary["rules/interface"] = project.digest(panel_lint.RULES_PATH)
    for name in files["assembly"].get("include", []):
        summary[name] = project.digest(root / name)
    if "palette" in files["assembly"]:
        summary["palette/industrial"] = project.digest(project.PALETTE)
    config = files["presentation"].get("studio", {})
    mode = config.get("photography", studio.DEFAULT_PHOTOGRAPHY)
    if mode != "engineering":
        summary["palette/photography"] = project.digest(studio.PHOTOGRAPHY)
        if mode == "precision":
            summary["palette/precision"] = project.digest(studio.PRECISION)
        if studio.vehicle_presets(config):
            summary["palette/vehicle"] = project.digest(studio.VEHICLE)
    if (root / "system.drawio").is_file():
        summary["system.drawio"] = project.digest(root / "system.drawio")
    for p in parts:
        if mounting.is_catalog(p):
            family, _ = catalog.lookup(p["shape"]["spec"])
            summary.setdefault("catalog/materials", project.digest(catalog.COLORS))
            summary.setdefault("catalog/" + family, project.digest(catalog.TABLES / (family + ".json")))
        if p["shape"]["type"] == "step":
            summary["STEP/" + p["id"]] = project.digest(root / p["shape"]["file"])
    return summary


def diagram(root, system, out, report):
    checker = SIBLING / "scripts/check-drawio.py"
    project.require(
        checker.is_file(),
        "Missing cockpit-system-diagram/scripts/check-drawio.py. Install the sibling skill.",
    )
    result = out / "system.drawio"
    if (root / "system.drawio").is_file():
        shutil.copyfile(root / "system.drawio", result)
    else:
        topology.export_drawio(system, result)
    topology.check_drawio(system, result)
    check = subprocess.run([sys.executable, "-B", checker, result], capture_output=True)
    try:
        status = json.loads(check.stdout)
        if not isinstance(status, dict) or type(status.get("ok")) is not bool:
            raise ValueError("invalid status")
    except ValueError as exc:
        detail = check.stderr.decode("utf-8", errors="replace").strip()[-500:]
        raise ValueError(
            f"check-drawio.py exit {check.returncode}: invalid diagnostic JSON. {detail}"
        ) from exc
    report["diagram"] = {k: status[k] for k in ["errors", "warnings"] if k in status}
    project.require(
        check.returncode == 0 and status.get("ok"),
        f"draw.io diagnostics (check-drawio.py exit {check.returncode}): "
        + json.dumps(status.get("errors", []), ensure_ascii=False),
    )


def preview(out, system):
    src = out / "system.drawio"
    ids = [page["page"] for page in topology.extract(src)]
    page = 1 + ids.index(system["page"])
    with TemporaryDirectory() as tmp:
        subprocess.run(
            [
                "drawio",
                "--export",
                f"--user-data-dir={tmp}",
                "--disable-update",
                "--timeout",
                "45",
                "--format",
                "png",
                "--page-index",
                str(page),
                "--scale",
                "1.5",
                "--border",
                "16",
                "--theme",
                "light",
                "--output",
                out / "system.png",
                src,
            ],
            check=True,
        )
    project.require((out / "system.png").is_file(), "draw.io did not produce system.png")


def generate(root, files, parts, warnings, out, report):
    groups = [
        {key: g[key] for key in ["id", "label", "interval", "offset"]}
        for g in files["presentation"]["groups"]
    ]
    if any(p["shape"].get("kind") == "wireRun" for p in parts):
        wire = report["wireClearance"] = wire_clearance.check(parts)
        project.require(not wire["overlaps"], f"wire clearance conflict: {wire['overlaps'][:4]}")
    step_meshes = {}
    bounds = geometry.glb(
        parts, files["assembly"]["materials"], groups, root, out / "product.glb", step_meshes=step_meshes
    )
    report["spatialChecks"] = project.checks(
        files["assembly"], parts, bounds, root=root, step_meshes=step_meshes
    )
    if files["assembly"].get("verticalTravel"):
        report["spatialChecks"].append(travel.vertical(groups, parts, bounds))
    env = project.envelopes(parts, bounds, report["spatialChecks"])
    if env:
        report["envelopes"] = env
    board_support = next((r for r in report["spatialChecks"] if r.get("type") == "boardSupport"), None)
    if board_support is not None:
        report["boardSupport"] = {k: board_support[k] for k in ("supported", "unsupported")}
        if board_support["unsupported"]:
            msg = (
                f"{len(board_support['unsupported'])} board-termination connector(s) lack a supporting PCB/carrier: "
                + ", ".join(board_support["unsupported"])
            )
            if msg not in warnings:
                warnings.append(msg)
    bleeds = [r for r in report["spatialChecks"] if r.get("type") == "cutoutBleed"]
    if bleeds:
        report["cutoutBleed"] = bleeds
        for item in bleeds:
            msg = f"{item['panel']}: {item['part']} intrudes into {item['cutoutMate']} cutout projection"
            if msg not in warnings:
                warnings.append(msg)
    if "_panelLint" in files["presentation"]:
        report["panelLint"] = files["presentation"]["_panelLint"]
    if "_channelBudgets" in files["presentation"]:
        report["channelBudgets"] = files["presentation"]["_channelBudgets"]
    report["concept"] = bool(warnings)
    report["evidenceBoundaries"] = dict(
        staticGeometryVerified=bool(report.get("assemblyFit", {}).get("ok")),
        thermalSimulated=False,
        emcVerified=False,
        pinoutAudited=files["requirements"]["reviews"]["architecture"] == "accepted",
        unmountedBoardConnectors=len(board_support["unsupported"]) if board_support else 0,
    )
    scene = project.scene(files, parts, warnings, bounds, groups, report["spatialChecks"])
    if "interfaces" in scene:
        report["interfaces"] = scene["interfaces"]
    project.save(out / "scene.json", scene)
    report["glb"] = audit.glb(out / "product.glb", scene, parts)
    return scene


def blender_command():
    script = ROOT / "scripts/blender_render.py"
    if "BPY_PYTHON" in os.environ:
        exe = shutil.which(os.environ["BPY_PYTHON"])
        project.require(exe, "BPY_PYTHON must name an executable Python with bpy installed")
    else:
        exe = shutil.which(str(workspace.environment("blender") / "bin/python"))
    if exe:
        # Preserve venv symlinks. Resolving the target would drop site-packages.
        return [os.path.abspath(exe), "-B", script]
    blender = shutil.which("blender")
    project.require(blender, "Install Blender or set BPY_PYTHON to an interpreter with bpy")
    return [
        blender,
        "--background",
        "--factory-startup",
        "--python-exit-code",
        "1",
        "--python",
        script,
        "--",
    ]


def render_stills(args, out, dims):
    cmd = blender_command()
    font = args.font or os.environ.get("HARDWARE_3D_FONT")
    if font:
        cmd.extend(["--font", Path(font).expanduser().resolve(strict=True)])
    with review_output.sandbox() as (scratch, env):
        subprocess.run(
            [*cmd, "--input", out, "--out", out, *dims, "--samples", str(args.samples)],
            check=True,
            env=env,
            cwd=scratch,
        )


def static_recipe(parts=None):
    # A project contains only a subset of optional component generators. Keep
    # shared dependencies conservative, even when the GLB bytes happen to match.
    optional = {
        "vehicle_case": {"vehicleLug", "coolantStub", "vehicleCover"},
        "vehicle_harness": {"vehiclePlug"},
        "amp_case": {"ampCover"},
        "amp_harness": {"ampClip", "loomWrap"},
        "case_fittings": {"caseLug", "coolantPort"},
        "profile_plate": {"profilePlate"},
        "ipc_mounting": {"keyholePlate", "crossScrew", "crossSeat"},
        "extrusion": {"extrudedEnclosure", "endProfile"},
        "panel_ink": {"panelInk"},
        "split_panel": {"splitPanel"},
        "air_cooling": {"axialFan", "airDuct"},
        "wire_sweep": {"wireRun"},
        "wire_clearance": {"wireRun"},
    }
    if parts is not None:
        kinds = {p["shape"].get("kind") for p in parts}
        for part in parts:
            shape = part["shape"]
            if shape.get("kind") == "panel":
                if "split" in shape:
                    kinds.add("splitPanel")
                if "endProfile" in shape:
                    kinds.add("endProfile")
                if shape.keys() & {"portLabels", "labelGroups", "pinTables"}:
                    kinds.add("panelInk")
        families = {catalog.lookup(p["shape"]["spec"])[0] for p in parts if mounting.is_catalog(p)}
        if kinds & {"ampPlug", "ampClip", "loomWrap"}:
            families.add("amp_headers")
        if "vehiclePlug" in kinds:
            families.update(("vehicle_io", "vehicle_headers"))
        if "vehicle_io" in families:
            families.add("shrouded_io")  # shared pin generator
    else:
        kinds = set().union(*optional.values())
        families = set(catalog.FAMILIES)
    # Keep front-end changes independent from the offline mesh and stills recipe.
    return {
        name: project.digest(ROOT / "scripts" / (name + ".py"))
        for name in (
            "blender_render",
            "camera_check",
            "studio",
            "geometry",
            "connector_step",
            "kit",
            "markings",
            "board_parts",
            "industrial",
            "mini_coax",
            "review_output",
            "contracts",
            "integration",
            "step_mount",
            "view_config",
            *(name for name, used in optional.items() if kinds & used),
            "enclosure",
            "project",
            "interfaces",
            "panel_lint",
            "catalog",
            "mounting",
            "interference",
            "machining",
            "installation",
            *("components/" + name for name in sorted(families)),
        )
    }


def reuse_stills(args, out, report, scene):
    """Carry reviewed images forward only for an identical regenerated scene."""
    previous = args.reuse_stills.resolve()
    cached = audit.verify(previous, report["inputs"])
    project.require(cached.get("toolVersion") == report["toolVersion"], "incompatible stills version")
    project.require(
        cached.get("staticRecipe")
        == (report["staticRecipe"] if "staticRecipe" in report else static_recipe()),
        "stills mismatch: generator changed",
    )
    expected = cached["outputs"]
    for name in ["product.glb", "scene.json", "system.drawio"]:
        project.require(project.digest(out / name) == expected.get(name), f"stills mismatch: {name}")
    files = ["hero.png", "exploded.png", "rendered.json", "product.blend"]
    if scene.get("studio", {}).get("macro"):
        files.append("macro.png")
    if args.step:
        files.append("product.step")
    for name in files:
        project.require(name in expected, f"missing reusable file: {name}")
        shutil.copyfile(previous / name, out / name)
        project.require(project.digest(out / name) == expected[name], f"stale reused file: {name}")
    rendered = project.read(out / "rendered.json")
    project.require(
        (rendered["width"], rendered["height"], rendered["samples"])
        == (args.width, args.height, args.samples),
        "stills mismatch: resolution or sampling",
    )
    if args.step:
        report["tools"]["cadquery"] = cached["tools"]["cadquery"]
        if "step" in cached:
            report["step"] = cached["step"]
    report["reused"] = {name: expected[name] for name in files}


def visual(args, out, report, scene, parts):
    dims = ["--width", str(args.width), "--height", str(args.height)]

    def inspect_pose(engine, pose, points):
        target = report.setdefault("perspectiveMaxPx", {}).setdefault(engine, {})
        checks = report.setdefault("projectionChecks", {}).setdefault(engine, {})
        checks[pose] = {}
        target[pose] = audit.perspective(
            scene, parts, points, pose == "exploded", args.width, args.height, checks=checks[pose]
        )

    if args.images == "blender":
        if not args.reuse_stills:
            render_stills(args, out, dims)
        rendered = project.read(out / "rendered.json")
        report["tools"]["blender"] = rendered["blender"]
        if "studio" in scene:
            shots = ["hero", "exploded"]
            if scene["studio"].get("macro"):
                shots.append("macro")
                project.require(
                    rendered["macro"]["part"] == scene["studio"]["macro"], "macro target differs"
                )
                if "detailParts" in scene:
                    hits = rendered["macro"].get("visibleByPart", {})
                    project.require(
                        hits.keys() == set(scene["detailParts"]) and min(hits.values()) >= 4,
                        "not all detail targets are visible",
                    )
            report["studio"] = dict(
                lod=scene["studio"]["lod"],
                shots={k: {field: rendered[k][field] for field in ("lighting", "image")} for k in shots},
            )
        for key in ("hero", "exploded"):
            inspect_pose("blender", key, rendered[key])
    if args.viewer or args.video or args.images == "web" or args.compare:
        report["viewerRecipe"] = audit.viewer_recipe(ROOT)
        html = out / "viewer.html"
        for name in ("three", "esbuild", "playwright-core"):
            package = workspace.environment("web") / "node_modules" / name / "package.json"
            if package.exists():
                report["tools"][name] = project.read(package)["version"]
        report["tools"]["node"] = subprocess.check_output(["node", "--version"], text=True).strip()
        build = ["node", ROOT / "viewer/build.mjs", "--input", out, "--out", html]
        subprocess.run(build, check=True)
        capture = ["node", ROOT / "viewer/video.mjs", "--input", html, *dims]
        if args.images == "web" or args.compare:
            for i, pose in enumerate(["hero", "exploded"]):
                name = ("web-" if args.compare else "") + pose
                points = out / (name + ".json")
                subprocess.run(
                    [
                        *capture,
                        "--out",
                        out / (name + ".png"),
                        "--progress",
                        str(i),
                        "--projection",
                        points,
                    ],
                    check=True,
                )
                inspect_pose("web", pose, project.read(points))
                if args.compare:
                    report.setdefault("projections", {})[pose] = audit.projections(
                        rendered[pose], project.read(points), args.width, args.height
                    )
        if args.video:
            report["tools"]["ffmpeg"] = (
                subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0].split()[2]
            )
            path = out / "demo.mp4"
            subprocess.run(
                [*capture, "--out", path, "--fps", str(args.fps), "--seconds", str(args.seconds)],
                check=True,
            )
            report["video"] = audit.video(path, args.width, args.height, args.fps, args.seconds)
            if args.zip:
                audit.package(out, write=True)
        if args.fallback:
            subprocess.run([*build, "--fallback"], check=True)
        project.require(
            report["viewerRecipe"] == audit.viewer_recipe(ROOT), "viewer or motion changed during build"
        )


def main():
    started = time.time_ns()
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    layout = sub.add_parser(
        "workspace", allow_abbrev=False, help="show local paths without moving existing files"
    )
    layout.add_argument("--init", action="store_true", help="create missing workspace directories")
    layout.add_argument("--path", choices=("home", *workspace.AREAS, *workspace.TOOLS))
    cleanup = sub.add_parser(
        "clean", allow_abbrev=False, help="list verified scratch trials, preserving all other files"
    )
    cleanup.add_argument("--project", type=Path, help="restrict to the given source directory")
    action = cleanup.add_mutually_exclusive_group()
    action.add_argument("--apply", action="store_true", help="delete only the verified trials")
    action.add_argument("--dry-run", action="store_true", help="list candidates only (default)")
    doctor_cmd = sub.add_parser("doctor", help="report available local tools and setup commands")
    doctor_cmd.add_argument("--json", action="store_true")
    audit_cmd = sub.add_parser("audit", help="verify files and optionally compare project inputs")
    audit_cmd.add_argument("out", type=Path)
    audit_cmd.add_argument("--project", type=Path)
    check = sub.add_parser("check", help="validate data, spatial rules and GLB roundtrip")
    check.add_argument("project", type=Path)
    check.add_argument(
        "--interference",
        action="store_true",
        help="check internal volumes in catalog and legacy sockets with CadQuery",
    )
    bundle = sub.add_parser("package", help="verify, then export only presentation files to a new ZIP")
    bundle.add_argument("directory", type=Path)
    bundle.add_argument(
        "--allow-redistribution",
        action="store_true",
        help="confirm rights to share all included STEP derivatives",
    )
    bundle.add_argument("--out", type=Path, required=True)
    mode = bundle.add_mutually_exclusive_group()
    mode.add_argument(
        "--offline",
        action="store_true",
        help="include only the standalone viewer and the MP4 if available",
    )
    mode.add_argument(
        "--editable", action="store_true", help="include the editable Blender and STEP models"
    )
    bundle.add_argument("--project", type=Path)
    bundle.add_argument(
        "--video-from", type=Path, help="add MP4 from a verified build of the same model and diagram"
    )
    build = sub.add_parser("build", allow_abbrev=False, help="generate a new review set")
    build.add_argument("project", type=Path)
    build.add_argument(
        "--reuse-stills",
        type=Path,
        help="copy verified Blender outputs from an identical build; with --step also copy the verified STEP",
    )
    output = build.add_mutually_exclusive_group()
    output.add_argument("--out", type=Path, help="fresh directory (default: projects/NAME/final)")
    output.add_argument("--trial", action="store_true", help="disposable preview in managed scratch")
    build.add_argument(
        "--clean",
        action="store_true",
        help="after final audit, remove earlier trials for this source only",
    )
    for flag, helptext in [
        ("step", "CadQuery STEP assembly"),
        ("interference", "also check legacy port internals with CadQuery"),
        ("preview", "local draw.io PNG"),
        ("viewer", "offline interactive HTML"),
        ("video", "H.264 MP4 and viewer"),
        ("zip", "bundle only the MP4"),
        ("compare", "compare Blender and web projections"),
        ("fallback", "embed renders for devices without WebGL"),
    ]:
        build.add_argument("--" + flag, action="store_true", help=helptext)
    build.add_argument("--images", choices=["blender", "web"])
    build.add_argument(
        "--font", type=Path, help="authorized font for Blender labels (overrides HARDWARE_3D_FONT)"
    )
    for cmd in (build, check):
        cmd.add_argument(
            "--assembly-fit",
            action="store_true",
            help="test cross-instance solid intersections at the closed pose with CadQuery",
        )
    for cmd in (build, check, audit_cmd, bundle):
        cmd.add_argument("--strict", action="store_true", help="reject unrecognized project fields")

    for name, value in [("width", 1280), ("height", 720), ("samples", 16), ("fps", 24), ("seconds", 8)]:
        build.add_argument("--" + name, default=value, type=int)
    args = parser.parse_args()
    if args.command == "workspace":
        print(workspace.describe(initialize=args.init, key=args.path))
        return
    if args.command == "clean":
        root = workspace.source(args.project) if args.project else None
        report = trials.clean(root=root, apply=args.apply)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if report["errors"]:
            raise SystemExit(1)
        return
    if args.command == "build" and args.trial and args.clean:
        parser.error("--clean requires a final build, not --trial")
    if args.command == "doctor":
        import doctor

        sys.exit(doctor.run(as_json=args.json))
    if args.command in ("audit", "package") and args.strict and not args.project:
        parser.error("--strict requires --project to check source fields")
    if args.project:
        args.project = workspace.source(args.project)
    inputs_in_use = {
        "audit": ("out",),
        "package": ("directory", "video_from"),
        "build": ("reuse_stills",),
    }
    with trials.reading(*(getattr(args, key) for key in inputs_in_use.get(args.command, ()))):
        result = execute(args, parser)
    if args.command == "build":
        if args.clean:
            try:
                result["cleanup"] = trials.clean(root=args.project, apply=True, before=started)
            except (OSError, ValueError) as exc:
                result["cleanup"] = {"errors": [{"reason": str(exc)}]}
        print(json.dumps(result, ensure_ascii=False))


def execute(args, parser):
    hashes = None
    if args.command != "check":
        privacy.terms()  # Fail early on a missing/empty local policy file.
    root = args.project
    if root:
        files, parts, warnings = project.load(root, strict=args.strict)
        hashes = inputs(root, files, parts)
    if args.command in ("audit", "package"):
        directory = args.out if args.command == "audit" else args.directory
        verified = audit.verify(directory, hashes)
        if args.command == "package":
            video = audit.companion_video(verified, args.video_from) if args.video_from else None
            privacy.bundle(
                directory,
                verified["outputs"],
                args.out,
                args.editable,
                video=video,
                offline=args.offline,
                allow_redistribution=args.allow_redistribution,
            )
            print(json.dumps(dict(archive=args.out.name, privacy="passed", reviews=verified["reviews"])))
        else:
            print(verified["status"])
        return
    report = dict(
        version=1,
        toolVersion="2.4",
        staticRecipe=static_recipe(parts),
        status="incomplete",
        privacy=dict(status="not_checked"),
        validation="strict" if args.strict else "compatible",
        variant=files["system"]["variant"],
        concept=bool(warnings),
        reviews=files["requirements"]["reviews"],
        warnings=warnings,
        inputs=hashes,
        tools=dict(python=platform.python_version()),
        scope=files["requirements"]["scope"],
        counts={
            **{k: files["requirements"][k] for k in ("target", "capacity", "enabled")},
            "mappedConnectors": len({row["connector"] for row in files["mapping"]["channels"]}),
        },
        pending=files["requirements"]["openItems"],
    )
    if any(p["shape"]["type"] == "step" for p in parts):
        report["distribution"] = "local-only"
    if args.interference or (
        getattr(args, "step", False) and any(map(interference.check_internals, parts))
    ):
        import cadquery

        report["tools"]["cadquery"] = cadquery.__version__
        report["interference"] = interference.inspect_assembly(parts, include_legacy=args.interference)
    if args.assembly_fit:
        import cadquery

        report["tools"]["cadquery"] = cadquery.__version__
        fit = report["assemblyFit"] = interference.inspect_fit(parts, root)
        project.require(
            fit["ok"], f"assembly-fit: {len(fit['overlaps'])} solid conflicts: {fit['overlaps'][:5]}"
        )
    if args.command == "check":
        with TemporaryDirectory() as tmp:
            generate(root, files, parts, warnings, Path(tmp), report)
        print(
            json.dumps(
                {
                    k: report[k]
                    for k in [
                        "glb",
                        "envelopes",
                        "interfaces",
                        "channelBudgets",
                        "boardSupport",
                        "cutoutBleed",
                        "panelLint",
                        "spatialChecks",
                        "interference",
                        "assemblyFit",
                        "wireClearance",
                        "evidenceBoundaries",
                        "warnings",
                    ]
                    if k in report
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    if (
        args.zip
        and not args.video
        or args.compare
        and args.images != "blender"
        or args.fallback
        and not args.images
    ):
        parser.error("--zip needs --video, --compare needs --images blender, --fallback needs --images")
    if (
        not 240 <= min(args.width, args.height) <= max(args.width, args.height) <= 8192
        or min(args.samples, args.seconds, args.fps) < 1
    ):
        parser.error("invalid resolution or render settings")
    if args.font and args.images != "blender":
        parser.error("--font requires --images blender")
    if args.reuse_stills:
        if args.images != "blender" or args.font or os.environ.get("HARDWARE_3D_FONT"):
            parser.error("--reuse-stills needs --images blender and retains the original embedded font")
    elif args.images == "blender":
        blender_command()
    if args.video and args.fps * args.seconds < 2:
        parser.error("MP4 requires at least two frames")
    if args.video and (args.width % 2 or args.height % 2 or args.fps > 120 or args.seconds > 3600):
        parser.error("MP4 requires even width and height, 1..120 fps, 1..3600 seconds")
    args.viewer |= args.fallback
    out = args.out.resolve() if args.out else workspace.destination(root, args.trial)
    if args.reuse_stills and out.resolve().is_relative_to(args.reuse_stills.resolve()):
        parser.error("keep the new build outside the previous build")
    out.mkdir(parents=True, exist_ok=False)
    try:
        diagram(root, files["system"], out, report)
        scene = generate(root, files, parts, warnings, out, report)
        if args.reuse_stills:
            reuse_stills(args, out, report, scene)
        elif args.step or any(p["shape"]["type"] == "step" for p in parts):
            import cadquery

            report["tools"]["cadquery"] = cadquery.__version__
        if args.step and not args.reuse_stills:
            geometry.step(parts, files["assembly"]["materials"], root, out / "product.step")
            if any(p["shape"]["type"] == "component" or p["shape"].get("stepColors") for p in parts):
                report["step"] = audit.step(out / "product.step", scene)
        if args.preview:
            preview(out, files["system"])
        visual(args, out, report, scene, parts)
        project.require(report["staticRecipe"] == static_recipe(parts), "generator changed during build")
        project.require(inputs(root, files, parts) == hashes, "inputs changed during build")
        report["status"] = "complete"
    finally:
        report["outputs"] = audit.inventory(out)
        try:
            if report["status"] == "complete":
                report["privacy"] = privacy.scan(out, expected=report["outputs"])
        finally:
            project.save(out / "manifest.json", report)
    audit.verify(out, hashes)
    result = dict(
        status=report["status"],
        privacy=report["privacy"]["status"],
        reviews=report["reviews"],
        out=str(out),
        warnings=warnings,
    )
    if args.trial:
        workspace.seal(out, root)
        result["trial"] = True
    return result


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OSError,
        ImportError,
        subprocess.CalledProcessError,
    ) as exc:
        if isinstance(exc, ModuleNotFoundError) and exc.name in ("cadquery", "OCP"):
            sys.exit(
                "STEP / solid checks require CadQuery and OCP. Run python3 -B scripts/hardware.py doctor, "
                f"then retry with {workspace.environment('cad') / 'bin/python'} -B scripts/hardware.py "
                + sys.argv[1]
            )
        sys.exit(f"Hardware review failed: {exc}")
