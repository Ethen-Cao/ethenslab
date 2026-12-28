#!/usr/bin/env python3
"""Pinned manufacturer STEP catalogue. Source files and derived meshes stay in the local store."""

import argparse
import hashlib
from importlib import metadata
from inspect import getsource
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler
from zipfile import BadZipFile, ZipFile
from io import BytesIO

import project
from project import digest, require

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "assets/connector-index/p0.json"
CACHE = ROOT / ".local/connectors"
LIMIT = 64 * 1024 * 1024
HOSTS = {
    "Rosenberger": {"products.rosenberger.com"},
    "TE": {"www.te.com", "www.te.com.cn"},
    "Hirose": {"www.hirose.com"},
}
LOCAL_ONLY = "local-review-only"
MODEL = "model.glb"
STEP = "original.step"


def official(url, vendor):
    parts = urlsplit(url)
    require(parts.scheme == "https" and parts.netloc in HOSTS[vendor], "unexpected supplier URL")
    return url


def entries(path=INDEX):
    items = {}
    doc = project.read(path)
    require(doc.get("version") == 1, "unsupported connector index")
    for row in doc["models"]:
        key = row["mpn"]
        vendor = row["manufacturer"]
        require(
            vendor in HOSTS
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,70}", key)
            and key not in items
            and re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", row["family"]),
            "invalid or duplicate part number",
        )
        require(project.ident("vendor_" + re.sub("[^A-Za-z0-9_]", "_", key)), "part number too long")
        require(
            row["mount"] in ("pcb", "cable")
            and type(row["ports"]) is int
            and row["ports"] > 0
            and row["detail"] in ("closed-envelope", "simplified")
            and row["revision"],
            "invalid connector attributes",
        )
        require(
            row["sourceFilename"] == Path(row["sourceFilename"]).name
            and row["sourceFilename"].lower().endswith((".step", ".stp")),
            "invalid original filename",
        )
        if "member" in row:
            require(
                row["member"] == row["sourceFilename"]
                and row.get("sourceArchive", "").lower().endswith(".zip"),
                "invalid archive member",
            )
        for name in ("productUrl", "stepUrl", "datasheetUrl"):
            official(row[name], vendor)
        if vendor == "Hirose":
            require(row.get("usage") == LOCAL_ONLY, "Hirose requires local review scope")
        if "archiveSha256" in row:
            require(
                "member" in row and re.fullmatch("[0-9a-f]{64}", row["archiveSha256"]),
                "invalid archive hash",
            )
        require(re.fullmatch("[0-9a-f]{64}", row["sha256"]), "invalid STEP hash")
        angles = row["viewRotation"]
        require(
            len(angles) == 3 and all(type(v) is int and v in (-180, -90, 0, 90, 180) for v in angles),
            "invalid review rotation",
        )
        require(re.fullmatch("#[0-9A-Fa-f]{6}", row["fallback"]), "invalid display colour")
        items[key] = row
    return items


def folder(row, cache=CACHE):
    path = cache / row["manufacturer"] / row["family"] / row["mpn"]
    require(path.resolve().is_relative_to(cache.resolve()), "outside connector cache")
    return path


def verify_step(path, row):
    require(
        path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= LIMIT,
        "missing or unsafe STEP",
    )
    raw = path.read_bytes()
    require(
        raw.lstrip().startswith(b"ISO-10303-21;") and b"END-ISO-10303-21;" in raw[-1024:],
        "expected STEP Part 21 document",
    )
    require(
        hashlib.sha256(raw).hexdigest() == row["sha256"], "STEP hash mismatch; review supplier revision"
    )


def require_downloadable(row):
    require(row.get("usage") != LOCAL_ONLY, "local review only; install a permitted local STEP or ZIP")


def fetch(row, destination):
    require_downloadable(row)

    class SupplierRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            official(newurl, row["manufacturer"])
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    url = official(row["stepUrl"], row["manufacturer"])
    with build_opener(SupplierRedirect()).open(url, timeout=45) as response:
        data = response.read(LIMIT + 1)
    require(len(data) <= LIMIT, "oversize download")
    destination.write_bytes(unpack(data, row))


def unpack(data, row):
    """Read only the exact pinned member, never a path chosen by the archive."""
    if "member" in row:
        if "archiveSha256" in row:
            require(hashlib.sha256(data).hexdigest() == row["archiveSha256"], "archive hash mismatch")
        with ZipFile(BytesIO(data)) as z:
            matches = [item for item in z.infolist() if item.filename == row["member"]]
            require(len(matches) == 1, "missing or ambiguous STEP member")
            info = matches[0]
            require(info.file_size <= LIMIT, "oversize STEP member")
            data = z.read(info)
    return data


def install(row, src=None, cache=CACHE):
    """Accept one explicitly selected local file or a pinned, official URL. Never replace a revision."""
    if src is None:
        require_downloadable(row)
    dest = folder(row, cache)
    archive = src is not None and src.suffix.lower() == ".zip"
    if archive:
        require(
            "member" in row and not src.is_symlink() and src.is_file() and src.stat().st_size <= LIMIT,
            "unexpected or oversize archive",
        )
        data = unpack(src.read_bytes(), row)
        require(hashlib.sha256(data).hexdigest() == row["sha256"], "archive STEP hash mismatch")
    if dest.exists():
        verify_step(dest / STEP, row)
        if src is not None and not archive:
            verify_step(src, row)
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        path = Path(tmp) / STEP
        if src is None:
            fetch(row, path)
        elif archive:
            path.write_bytes(data)
        else:
            verify_step(src, row)
            shutil.copyfile(src, path)
        verify_step(path, row)
        project.save(Path(tmp) / "metadata.json", row)
        Path(tmp).rename(dest)
    return dest


def step_shape(row, name, orient=False):
    shape = dict(type="step", file=name, sha256=row["sha256"], stepColors=True)
    if orient:
        shape["rotate"] = row["viewRotation"]
    return shape


def material(row):
    return dict(
        color=row["fallback"], metallic=0.52 if row["fallback"] == "#A2AFBF" else 0.04, roughness=0.33
    )


def cad_tools(*, active=False):
    """Read package metadata only. The renderer must never import CadQuery or OCCT."""
    packages = ("cadquery", "cadquery-ocp")
    try:
        return {name: metadata.version(name) for name in packages}
    except metadata.PackageNotFoundError:
        if active:
            raise ValueError(
                "prepare requires the CadQuery environment (.local/cad/bin/python)"
            ) from None
        paths = list((ROOT / ".local/cad/lib").glob("python*/site-packages"))
        found = {
            d.name.lower().replace("_", "-"): d.version
            for d in metadata.distributions(path=paths)
            if d.name and d.name.lower().replace("_", "-") in packages
        }
        return found or None


def recipe(tools):
    """Bind the relevant producer code, parameters and CAD engine versions to the GLB."""
    import audit
    import connector_mesh
    import connector_step
    import geometry

    functions = (
        connector_step,
        connector_mesh,
        geometry.gltf,
        geometry.linear,
        geometry.shade,
        geometry.extents,
        geometry.glb,
        audit._array,
        audit._mesh_bounds,
        audit.glb,
        step_shape,
        material,
        prepare,
    )
    source = "\n".join(getsource(f) for f in functions)
    return dict(
        algorithmSha256=hashlib.sha256(source.encode()).hexdigest(),
        tools=tools,
        relativeDeflection=connector_step.RELATIVE_DEFLECTION,
        angularDeflectionRad=connector_step.ANGULAR_DEFLECTION_RAD,
        weldToleranceMM=connector_mesh.TOLERANCE_MM,
    )


def report_digest(stats):
    data = {k: v for k, v in stats.items() if k != "reportSha256"}
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def prepare(row, cache=CACHE):
    """Run OCCT validity, meshing, mm-to-metre and glTF checks before promoting a derived file."""
    import audit
    import connector_mesh
    import geometry

    tools = cad_tools(active=True)
    base = folder(row, cache)
    verify_step(base / STEP, row)
    parts = [
        dict(
            id="connector", shape=step_shape(row, STEP), at=[0, 0, 0], group="model", material="default"
        )
    ]
    groups = [dict(id="model")]
    info = {}
    with TemporaryDirectory(dir=base) as tmp:
        path = Path(tmp) / MODEL
        boxes = geometry.glb(parts, {"default": material(row)}, groups, base, path, step_info=info)
        stats = info["connector"]
        parts[0]["bounds"] = boxes["connector"]
        require(
            max(abs(a - b) for u, v in zip(boxes["connector"], stats["boundsMM"]) for a, b in zip(u, v))
            < 0.1,
            "STEP and mesh bounds diverge",
        )
        audit.glb(path, dict(parts=parts, groups=groups), parts)
        stats.update(
            mpn=row["mpn"],
            stepSha256=row["sha256"],
            meshSha256=digest(path),
            unit="mm",
            display=material(row),
            meshBoundsMM=boxes["connector"],
            meshQuality=connector_mesh.measure(path),
            meshRecipe=recipe(tools),
        )
        verify_step(base / STEP, row)
        stats["reportSha256"] = report_digest(stats)
        project.save(Path(tmp) / "model.json", stats)
        project.save(Path(tmp) / "metadata.json", row)
        os.replace(Path(tmp) / "metadata.json", base / "metadata.json")
        os.replace(path, base / MODEL)
        os.replace(Path(tmp) / "model.json", base / "model.json")
    return stats


def check(row, cache=CACHE):
    base = folder(row, cache)
    verify_step(base / STEP, row)
    require(project.read(base / "metadata.json") == row, "stale index entry; run prepare")
    stats = project.read(base / "model.json")
    saved = stats.get("meshRecipe")
    recorded = saved.get("tools") if isinstance(saved, dict) else None
    require(
        isinstance(recorded, dict)
        and set(recorded) == {"cadquery", "cadquery-ocp"}
        and stats["meshRecipe"] == recipe(cad_tools() or recorded)
        and stats.get("reportSha256") == report_digest(stats)
        and "meshQuality" in stats,
        "missing or stale mesh recipe or diagnostics; run prepare",
    )
    require(
        stats["mpn"] == row["mpn"]
        and stats["stepSha256"] == row["sha256"]
        and stats["display"] == material(row)
        and stats["meshSha256"] == digest(base / MODEL),
        "stale or modified GLB; run prepare",
    )
    return stats


def stage(row, root, cache=CACHE):
    """Copy the original into an assembly's own cad/ directory without approving a design."""
    check(row, cache)
    src = folder(row, cache) / STEP
    root = root.resolve()
    require(not root.is_relative_to(cache.resolve()), "cannot stage inside connector cache")
    target = root / "cad" / (row["mpn"] + ".step")
    require(target.resolve().is_relative_to(root), "cad directory outside project")
    target.parent.mkdir(exist_ok=True, parents=True)
    if not target.exists():
        with target.open("xb") as dst, src.open("rb") as fp:
            shutil.copyfileobj(fp, dst)
    verify_step(target, row)
    key = "vendor_" + re.sub("[^A-Za-z0-9_]", "_", row["mpn"])
    return dict(
        source=dict(id=key, basis="proposal", review="pending", reference=row["productUrl"]),
        materials={key: material(row)},
        part=dict(
            id="J1",
            group="main",
            at=[0, 0, 0],
            label=row.get("productName", row["mpn"]),
            source=key,
            revision=row["revision"],
            precision="proxy",
            material=key,
            shape=step_shape(row, target.relative_to(root).as_posix(), True),
        ),
    )


def select(items, ids, family):
    keys = ids or [k for k, v in items.items() if not family or v["family"] == family]
    require(keys and len(set(keys)) == len(keys), "empty or duplicate selection")
    for k in keys:
        require(k in items and (not family or items[k]["family"] == family), f"unknown selection {k}")
    return [items[k] for k in keys]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("list", "show", "fetch", "install", "prepare", "check", "stage"):
        q = sub.add_parser(name)
        q.add_argument("ids", nargs=1 if name in ("install", "stage") else "*")
        if name == "install":
            q.add_argument("--file", required=True, type=Path)
        elif name == "stage":
            q.add_argument("--project", required=True, type=Path)
        else:
            q.add_argument("--family")
        if name == "list":
            q.add_argument("--mount", choices=["pcb", "cable"])
            q.add_argument("--ports", type=int)
            q.add_argument("--code", type=str.upper)
    args = p.parse_args()
    try:
        rows = select(entries(), args.ids, getattr(args, "family", None))
        if args.cmd == "fetch" and not (args.ids or args.family):
            p.error("select explicit part numbers or --family for downloads")
    except ValueError as exc:
        p.error(str(exc))
    failures = 0
    for row in rows:
        key = row["mpn"]
        try:
            target = folder(row)
            if args.cmd == "list":
                if any(
                    getattr(args, name) not in (None, row[name]) for name in ("mount", "ports", "code")
                ):
                    continue
                state = "indexed"
                if (target / STEP).exists():
                    verify_step(target / STEP, row)
                    state = "cached"
                    if (target / "model.json").exists():
                        stats = check(row)
                        state = "ready*" if stats["meshQuality"]["reviewSuggested"] else "ready"
                usage = f" {LOCAL_ONLY}" if row.get("usage") == LOCAL_ONLY else ""
                print(
                    f"{row['manufacturer']:14} {row['family']:9} {key:23} {state:8} {row['mount']:6} {row['ports']}P {row['code']:3} {row['configuration']}{usage}"
                )
                continue
            if args.cmd in ("install", "fetch"):
                install(row, getattr(args, "file", None))
                result = {"mpn": key, "cached": True}
            elif args.cmd == "stage":
                if row.get("usage") == LOCAL_ONLY:
                    print(f"{key}: local review only, do not distribute", file=sys.stderr)
                result = stage(row, args.project)
            elif args.cmd == "show":
                result = row
            else:
                result = prepare(row) if args.cmd == "prepare" else check(row)
            print(json.dumps(result, ensure_ascii=False), flush=True)
        except (ValueError, RuntimeError, OSError, KeyError, BadZipFile, ImportError) as exc:
            print(f"{key}: {exc}", file=sys.stderr)
            failures += 1
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
