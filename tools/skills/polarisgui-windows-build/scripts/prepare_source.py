#!/usr/bin/env python3
"""Check the PolarisGUI working tree and optionally create a Windows source ZIP."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tomllib
import zipfile


def source_files(root):
    tauri = root / "src-tauri"
    files = {}

    def add(path):
        # Tauri references ../tools and Rust includes shell scripts outside src-tauri.
        path = Path(path)
        resolved = path.resolve(strict=True)
        name = resolved.relative_to(root).as_posix()
        if resolved != Path(os.path.abspath(path)):
            raise ValueError(f"Unexpected symbolic link: {path}")
        if not resolved.is_file() or any(
            part.startswith(".") or part in {"target", "node_modules", "__pycache__", "outputs"}
            for part in Path(name).parts
        ):
            raise ValueError(f"Unexpected build input: {name}")
        key = name.casefold()
        if key in files and files[key] != name:
            raise ValueError(f"Windows filename collision: {files[key]} / {name}")
        files[key] = name

    def tree(folder, suffixes=None):
        if not folder.is_dir() or folder.is_symlink():
            raise ValueError(f"Missing or linked directory: {folder}")
        count = 0
        for file in folder.rglob("*"):
            if "__pycache__" in file.parts or file.name.startswith("."):
                continue
            if file.is_symlink():
                raise ValueError(f"Unexpected symbolic link: {file}")
            if file.is_file() and (suffixes is None or file.suffix in suffixes):
                add(file)
                count += 1
        if not count:
            raise ValueError(f"No files in {folder}")

    for name in ("index.html", "package.json", "package-lock.json", "tsconfig.json",
                 "vite.config.ts", "scripts/windows/build-offline.ps1"):
        add(root / name)
    for name in ("Cargo.toml", "Cargo.lock", "build.rs", "tauri.conf.json", "windows-offline.json"):
        add(tauri / name)
    tree(root / "src", {".ts", ".tsx", ".js", ".jsx", ".mjs", ".css", ".txt", ".json",
                        ".svg", ".png", ".jpg", ".webp", ".woff", ".woff2", ".html"})
    tree(tauri / "src", {".rs", ".css", ".js", ".html", ".sql"})
    # Include literal compile-time dependencies even if disabled for Windows at runtime.
    for rs in [tauri / "build.rs", *(tauri / "src").rglob("*.rs")]:
        for entry in re.findall(r'include_(?:bytes|str)!\(\s*"([^"]+)"', rs.read_text("utf-8")):
            add(rs.parent / entry)

    def read(path):
        return json.loads(path.read_text("utf-8-sig"))

    cfg = read(tauri / "tauri.conf.json")
    overlay = read(tauri / "windows-offline.json")["bundle"]
    add(tauri / overlay["windows"]["nsis"]["installerHooks"])
    for name in cfg["bundle"]["icon"]:
        add(tauri / name)
    for name in cfg["bundle"]["resources"]:
        path = tauri / name
        if path.is_dir():
            tree(path)
        else:
            add(path)
    cargo = tomllib.loads((tauri / "Cargo.toml").read_text("utf-8"))["package"]
    lock = tomllib.loads((tauri / "Cargo.lock").read_text("utf-8"))["package"]
    npm = read(root / "package-lock.json")
    versions = {
        "package.json": read(root / "package.json")["version"],
        "package-lock.json": npm["version"],
        "npm root": npm["packages"][""]["version"],
        "Cargo.toml": cargo["version"],
        "Cargo.lock": next((item["version"] for item in lock if item["name"] == cargo["name"]), None),
        "tauri.conf.json": cfg["version"],
    }
    if cargo["name"] != "polarisgui" or len(set(versions.values())) != 1:
        raise ValueError(f"Check project identity and versions: {versions}")
    return cfg["version"], sorted(files.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--zip", type=Path, help="new ZIP outside the source tree")
    args = parser.parse_args()
    root = args.project.resolve(strict=True)
    version, files = source_files(root)
    result = {"version": version, "source_files": len(files)}
    if args.zip:
        target = args.zip.resolve()
        if target.is_relative_to(root):
            parser.error("Choose an output outside the source tree")
        with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
            for name in files:
                archive.write(root / name, "PolarisGUI/" + name)
        with target.open("rb") as stream:
            result.update(zip=str(target), sha256=hashlib.file_digest(stream, "sha256").hexdigest())
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"Source check failed: {error}")
