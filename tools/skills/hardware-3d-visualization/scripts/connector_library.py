#!/usr/bin/env python3
"""Pinned manufacturer STEP catalogue. Source files and derived meshes stay in the local store."""

import argparse
import ast
from functools import lru_cache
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
import workspace
from project import digest, require

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "assets/connector-index/p0.json"
CACHE = workspace.HOME / "connectors"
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


def _part_dir(row, cache):
    path = cache / row["manufacturer"] / row["family"] / row["mpn"]
    require(path.resolve().is_relative_to(cache.resolve()), "outside connector cache")
    return path


def folder(row, cache=None):
    """Locate the original, including a checkout's bundled STEP when using a private workspace."""
    if cache is not None:
        return _part_dir(row, cache)
    for root in workspace.roots():
        path = _part_dir(row, root / "connectors")
        if (path / STEP).exists() or (path / STEP).is_symlink():
            return path
    return _part_dir(row, workspace.HOME / "connectors")


def _mesh_destination(row):
    root = workspace.HOME
    require(not root.is_symlink() and not (root / "cache").is_symlink(), "symlinked cache root")
    base = root / "cache/connectors"
    path = _part_dir(row, base)
    require(path.resolve() == root.resolve() / path.relative_to(root), "symlinked connector cache")
    return path


def _cached_mesh(row):
    """Never mix a partial or invalid cache with files from a lower priority location."""
    for root in workspace.roots():
        for directory in ("cache/connectors", "connectors"):
            path = _part_dir(row, root / directory)
            # Old install wrote metadata beside the STEP before preparing a mesh.
            names = (
                (MODEL, "model.json")
                if directory == "connectors"
                else (MODEL, "model.json", "metadata.json")
            )
            if any(os.path.lexists(path / name) for name in names):
                return path
    return None


def mesh_folder(row, cache=None):
    if cache is not None:
        return _part_dir(row, cache)
    return _cached_mesh(row) or _mesh_destination(row)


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


def install(row, src=None, cache=None):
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
    if cache is None:
        home = workspace.HOME
        require(dest.is_relative_to(home / "connectors"), "cannot install in fallback store")
        require(
            not home.is_symlink() and dest.resolve() == home.resolve() / dest.relative_to(home),
            "symlinked connector store",
        )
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
        if cache is not None:  # Explicit, single-directory library supplied by an API caller.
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
                f"prepare requires the CadQuery environment ({workspace.environment('cad') / 'bin/python'})"
            ) from None
        paths = list((workspace.environment("cad") / "lib").glob("python*/site-packages"))
        found = {
            d.name.lower().replace("_", "-"): d.version
            for d in metadata.distributions(path=paths)
            if d.name and d.name.lower().replace("_", "-") in packages
        }
        return found or None


def _syntax(node):
    """Ignore comments, locations and empty optional fields added by newer Python versions."""
    if isinstance(node, ast.AST):
        fields = {k: _syntax(v) for k, v in ast.iter_fields(node) if v is not None and v != []}
        return [type(node).__name__, fields]
    if isinstance(node, list):
        return [_syntax(item) for item in node]
    return repr(node)


@lru_cache(maxsize=1)
def _algorithm_digest(sources):
    trees = [_syntax(ast.parse(source)) for source in sources]
    return hashlib.sha256(json.dumps(trees, sort_keys=True).encode()).hexdigest()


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
    return dict(
        algorithmSha256=_algorithm_digest(tuple(getsource(f) for f in functions)),
        tools=tools,
        relativeDeflection=connector_step.RELATIVE_DEFLECTION,
        angularDeflectionRad=connector_step.ANGULAR_DEFLECTION_RAD,
        weldToleranceMM=connector_mesh.TOLERANCE_MM,
    )


def report_digest(stats):
    data = {k: v for k, v in stats.items() if k != "reportSha256"}
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def prepare(row, cache=None):
    """Run OCCT validity, meshing, mm-to-metre and glTF checks before promoting a derived file."""
    import audit
    import connector_mesh
    import geometry

    tools = cad_tools(active=True)
    base = folder(row, cache)
    verify_step(base / STEP, row)
    destination = base if cache is not None else _mesh_destination(row)
    destination.mkdir(parents=True, exist_ok=True)
    parts = [
        dict(
            id="connector", shape=step_shape(row, STEP), at=[0, 0, 0], group="model", material="default"
        )
    ]
    groups = [dict(id="model")]
    info = {}
    with TemporaryDirectory(dir=destination) as tmp:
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
        os.replace(Path(tmp) / "metadata.json", destination / "metadata.json")
        os.replace(path, destination / MODEL)
        os.replace(Path(tmp) / "model.json", destination / "model.json")
    return stats


# v2.3 and early v2.4 hashed raw source. Only the mesh output location changed.
# Bind those two hashes to this specific producer, never to an arbitrary future recipe.
_LEGACY_SOURCE_HASHES = (
    "66c7ee34b3ba8ed61b331d10d58010b9c4b9cecd36d477588ac5bb4faaa234e5",
    "1edbef59f1c7059bfaf58ed6bf435affd757438d60152e8236982181e7b75524",
)
_LEGACY_SYNTAX_HASH = "8e34e239864af196868aa860069590b9c34f491e624535c137bd9440eadf27a5"


def _same_recipe(saved, current):
    if saved == current:
        return True
    return current["algorithmSha256"] == _LEGACY_SYNTAX_HASH and any(
        saved == dict(current, algorithmSha256=key) for key in _LEGACY_SOURCE_HASHES
    )


def check(row, cache=None):
    verify_step(folder(row, cache) / STEP, row)
    base = mesh_folder(row, cache)
    require(
        not any((base / name).is_symlink() for name in (MODEL, "model.json", "metadata.json")),
        "symlinked connector mesh or metadata",
    )
    require(project.read(base / "metadata.json") == row, "stale index entry; run prepare")
    stats = project.read(base / "model.json")
    saved = stats.get("meshRecipe")
    recorded = saved.get("tools") if isinstance(saved, dict) else None
    require(
        isinstance(recorded, dict)
        and set(recorded) == {"cadquery", "cadquery-ocp"}
        and _same_recipe(saved, recipe(cad_tools() or recorded))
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


def stage(row, root, cache=None):
    """Copy the original into an assembly's own cad/ directory without approving a design."""
    check(row, cache)
    src = folder(row, cache) / STEP
    root = root.resolve()
    stores = (
        [cache]
        if cache is not None
        else [home / name for home in workspace.roots() for name in ("connectors", "cache/connectors")]
    )
    require(
        not any(root.is_relative_to(store.resolve()) for store in stores),
        "cannot stage inside connector cache",
    )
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
                if _cached_mesh(row) is not None:
                    stats = check(row)
                    state = "ready*" if stats["meshQuality"]["reviewSuggested"] else "ready"
                elif os.path.lexists(target / STEP):
                    verify_step(target / STEP, row)
                    state = "cached"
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
