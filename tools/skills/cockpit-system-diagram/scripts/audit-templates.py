#!/usr/bin/env python3
"""Rebuild and check the installed templates. Optionally export fresh previews for visual review."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


SCRIPTS = Path(__file__).resolve().parent
ASSETS = SCRIPTS.parent / "assets"
TEMPLATES = {"icons": "cockpit-hardware-symbols.drawio", "plain": "cockpit-hardware-blocks.drawio"}
PAGES = {
    "symbols": "01-symbols.png",
    "visual-grammar": "02-connections.png",
    "audio-example": "03-audio-example.png",
    "connector-symbols": "04-connector-symbols.png",
    "camera-example": "05-camera-example.png",
}


def run(work, *args):
    result = subprocess.run(args, cwd=work, timeout=75, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"{args[0]} exited {result.returncode}\n{result.stderr}\n{result.stdout}")
    return result.stdout


def check(work, path):
    report = json.loads(run(work, sys.executable, SCRIPTS / "check-drawio.py", path))
    if not report["ok"] or report["warnings"]:
        raise ValueError(f"{path.name}: {report['errors']} {report['warnings']}")
    return report["pages"]


def check_preview(path):
    with path.open("rb") as stream:
        header = stream.read(24)
        if (len(header) < 24 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
                or min(struct.unpack(">II", header[16:])) == 0):
            raise ValueError(f"{path}: missing or invalid PNG header")
        stream.seek(-12, 2)
        if stream.read() != b"\x00\x00\x00\x00IEND\xaeB\x60\x82":
            raise ValueError(f"{path}: incomplete PNG")


def topology(path):
    """Compare native bindings and roles even when two pages have the same counts."""
    result = {}
    for page in ET.parse(path).findall("diagram"):
        for item in page.findall("mxGraphModel/root/*"):
            cell = item if item.tag == "mxCell" else item.find("mxCell")
            if cell is None or "id" not in item.attrib:
                raise ValueError(f"Expected an uncompressed native page in {path}")
            properties = ("layoutClass", "columnKey", "expanded", "panelSide", "portOwner",
                          "kind", "signalClass", "lineRole", "linkType", "channelKey")
            key = page.get("id"), item.get("id")
            result[key] = (cell.get("parent"), cell.get("source"), cell.get("target"),
                           *(item.get(field) for field in properties))
    return result


def check_previews(directory):
    signatures = set()
    for name in PAGES.values():
        path = directory / name
        check_preview(path)
        digest = sha256(path.read_bytes()).digest()
        if digest in signatures:
            raise ValueError(f"{path}: repeated page, check the draw.io page index")
        signatures.add(digest)


def render(work, template, destination, pages):
    destination.mkdir()
    command = ("drawio", "--export", f"--user-data-dir={work / 'profile'}",
               "--disable-update", "--timeout", "45")
    # draw.io Desktop numbers CLI pages from 1, including multi-page exports.
    for index, filename in enumerate(PAGES.values(), start=1):
        image = destination / filename
        run(work, *command, "--format", "png", "--page-index", str(index), "--scale", "1",
            "--border", "24", "--theme", "light", "--output", image, template)
        check_preview(image)
        print(f"Exported {image}", flush=True)
    check_previews(destination)
    xml = destination / "roundtrip.xml"
    run(work, *command, "--format", "xml", "--uncompressed", "--output", xml, template)
    saved = check(work, xml)
    fields = ("name", "nodeStyle", "classifiedCards", "boundEdges", "connectorChannels", "singleSidedChannels")
    if len(saved) != len(pages) or any(
            a[key] != b[key] for a, b in zip(pages, saved) for key in fields):
        raise ValueError(f"{xml}: page, style or topology counts changed on export")
    if topology(template) != topology(xml):
        raise ValueError(f"{xml}: native parents, endpoint identities or role metadata changed")
    print(f"Checked {xml}", flush=True)


def audit(work, output):
    reference = ASSETS.parent / ".local" / "system-reference.drawio"
    if reference.exists():
        check(work, reference)
        print(f"Checked {reference.name}", flush=True)
    else:
        print("No optional local reference. Checking the distributed templates.", flush=True)
    builds = {}
    for mode, filename in TEMPLATES.items():
        fresh = work / filename
        run(work, "node", SCRIPTS / "build-template.mjs", "--style", mode, "--output", fresh)
        if fresh.read_bytes() != (ASSETS / filename).read_bytes():
            raise ValueError(f"{filename}: installed template differs from the build")
        pages = check(work, fresh)
        ids = [page.get("id") for page in ET.parse(fresh).findall("diagram")]
        if ids != list(PAGES) or len(pages) != len(PAGES) or any(p["nodeStyle"] != mode for p in pages):
            raise ValueError(f"{filename}: unexpected page order or style: {ids}")
        if output is None:
            previews = ASSETS / "previews"
            check_previews(previews if mode == "icons" else previews / mode)
        builds[mode] = fresh, pages
        print(f"{filename}: byte-identical, {len(pages)} pages checked", flush=True)
    if output is not None:
        output.mkdir(exist_ok=False)
        for mode, (fresh, pages) in builds.items():
            render(work, fresh, output / mode, pages)
        print("Review the exported PNGs at full size and at the intended reading width.")
    else:
        print("Installed previews present. No rendering or visual review performed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", type=Path, metavar="NEW_DIR",
                        help="use local drawio to export PNGs and check XML in a new directory")
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="cockpit-audit-") as folder:
            audit(Path(folder).resolve(), args.render.absolute() if args.render else None)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, ET.ParseError) as error:
        parser.exit(1, f"Template audit failed: {error}\n")


if __name__ == "__main__":
    main()
