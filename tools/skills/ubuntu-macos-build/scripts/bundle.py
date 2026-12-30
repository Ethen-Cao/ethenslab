"""Local ad-hoc signing and independent checks for thin arm64 app bundles."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import stat
import struct
import subprocess
import unicodedata
import zipfile

from toolchain import digest, require


def sha(data):
    return hashlib.sha256(data).digest()


def version(text):
    return tuple((list(map(int, text.split("."))) + [0, 0])[:3])


def macho(path, minimum, main):
    data = path.read_bytes()
    magic, cpu, _, kind, count, size, flags, _ = struct.unpack_from("<8I", data)
    require((magic, cpu) == (0xfeedfacf, 0x0100000c), f"Need thin arm64 Mach-O: {path}")
    if main:
        require(kind == 2 and flags & 0x80, f"Expected two-level executable: {path}")
    pos, signature, system, loads, rpaths = 32, None, None, [], []
    for _ in range(count):
        cmd, length = struct.unpack_from("<II", data, pos)
        require(8 <= length <= 32 + size - pos, path)
        if cmd == 0x32:  # LC_BUILD_VERSION
            platform, system = struct.unpack_from("<II", data, pos + 8)
            require(platform == 1, f"Not macOS: {path}")
        if cmd == 0x24:  # LC_VERSION_MIN_MACOSX
            system, = struct.unpack_from("<I", data, pos + 8)
        if cmd == 0x1d:
            signature, = struct.unpack_from("<I", data, pos + 8)
        if (cmd & 0x7fffffff) in (0xc, 0x18, 0x1f, 0x23, 0x1c):
            start, = struct.unpack_from("<I", data, pos + 8)
            dep = data[pos+start:pos+length].split(b"\0", 1)[0].decode()
            (rpaths if cmd & 0x7fffffff == 0x1c else loads).append(dep)
        pos += length
    require(system and (system >> 16, system >> 8 & 255, system & 255) <= minimum,
            f"Minimum macOS version mismatch: {path}")
    require(signature, f"No signature: {path}")
    sig = data[signature:]
    tag, size, count = struct.unpack_from(">III", sig)
    require(tag == 0xfade0cc0 and size <= len(sig), path)
    blobs = {}
    for i in range(count):
        slot, start = struct.unpack_from(">II", sig, 12 + 8*i)
        length, = struct.unpack_from(">I", sig, start + 4)
        blobs[slot] = sig[start:start+length]
    cd = blobs[0]
    tag, length, _, flags, offset, _, special, pages, limit, width, alg, _, bits = struct.unpack_from(">9I4B", cd)
    require((tag, length, width, alg) == (0xfade0c02, len(cd), 32, 2) and flags & 2,
            f"Expected SHA256 ad-hoc signature: {path}")
    step = 1 << bits
    require(limit == signature and pages == (limit + step - 1) // step, path)
    for i in range(pages):
        start = i * step
        require(sha(data[start:min(limit, start+step)]) == cd[offset+32*i:offset+32*i+32],
                f"Signature page {i} mismatch: {path}")
    slots = {i: cd[offset-32*i:offset-32*i+32] for i in range(1, special+1)}
    for i in slots.keys() & blobs.keys():
        require(slots[i] == sha(blobs[i]), f"Signature slot {i} mismatch: {path}")
    return sha(cd)[:20], slots, loads, rpaths


def check_imports(native, exe):
    # Inspect loader-relative and executable-relative search paths. Never
    # satisfy an import using a path outside the bundle on the build machine.
    bundle = exe.parents[1].resolve()
    def expand(name, loader):
        prefix, _, rest = name.partition("/")
        root = {"@loader_path": loader.parent, "@executable_path": exe.parent}.get(prefix)
        return (root / rest).resolve() if root else None

    ignored = set()
    for path, (_, _, loads, rpaths) in native.items():
        dirs = []
        for base in {path, exe}:
            for entry in native[base][3]:
                directory = expand(entry, base)
                if directory and directory.is_relative_to(bundle):
                    dirs.append(directory)
                else:
                    ignored.add(entry)
        for dep in loads:
            if dep.startswith(("/System/Library/", "/usr/lib/")):
                continue
            if dep.startswith("@rpath/"):
                candidates = [(p / dep[7:]).resolve() for p in dirs]
            else:
                candidates = [expand(dep, path)]
            require(any(p and p.is_relative_to(bundle) and p.is_file() for p in candidates),
                    f"Unresolved import {dep} in {path}")
    return sorted(ignored)


def entries(app):
    names = set()
    for p in sorted(app.rglob("*")):
        key = unicodedata.normalize("NFD", p.relative_to(app).as_posix()).casefold()
        require(key not in names, f"macOS name collision: {p}")
        names.add(key)
        if p.is_symlink():
            require(not os.path.isabs(os.readlink(p)) and p.resolve(strict=True).is_relative_to(app.resolve()),
                    f"External link: {p}")
        elif p.is_dir():
            continue
        else:
            require(p.is_file(), p)
        yield p


def verify(app, device_files=None):
    content = app / "Contents"
    plist = content / "Info.plist"
    meta = plistlib.loads(plist.read_bytes())
    binary = meta["CFBundleExecutable"]
    require(Path(binary).name == binary and meta["CFBundlePackageType"] == "APPL", plist)
    exe = content / "MacOS" / binary
    require(exe.is_file() and not exe.is_symlink() and exe.stat().st_mode & 0o111, exe)
    minimum = version(meta["LSMinimumSystemVersion"])
    native, resources, devices = {}, set(), {}
    for p in entries(app):
        require(p.is_relative_to(content), p)
        key = p.relative_to(content).as_posix()
        if p.is_relative_to(content / "Resources"):
            resources.add(key)
        if p.is_symlink():
            continue
        with p.open("rb") as f:
            prefix = f.read(4)
        if p == exe or prefix == b"\xcf\xfa\xed\xfe" or p.suffix in (".so", ".dylib"):
            if key not in (device_files or {}):
                native[p] = macho(p, minimum, p == exe)
                continue
        if prefix == b"\x7fELF":
            require(key in (device_files or {}) and digest(p) == device_files[key],
                    f"Unexpected or modified device ELF: {p}")
            devices[key] = digest(p)
        require(not prefix.startswith((b"MZ", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf",
                                       b"\xce\xfa\xed\xfe")), f"Unexpected host binary: {p}")
    require(devices == (device_files or {}), "Missing device files")
    seal = content / "_CodeSignature/CodeResources"
    _, slots, loads, _ = native[exe]
    ignored = check_imports(native, exe)
    require(slots[1].hex() == digest(plist) and slots[3].hex() == digest(seal), "Bundle seal mismatch")
    files = plistlib.loads(seal.read_bytes())["files2"]
    for key, record in files.items():
        p = content / key
        require(p.resolve().is_relative_to(content.resolve()), key)
        if "hash2" in record:
            require(not p.is_symlink() and digest(p) == record["hash2"].hex(), key)
        elif "cdhash" in record:
            require(native[p][0] == record["cdhash"], key)
        else:
            require(p.is_symlink() and os.readlink(p) == record["symlink"], key)
    require(resources <= files.keys(), f"Unsealed resources: {resources - files.keys()}")
    return dict(identifier=meta["CFBundleIdentifier"], version=meta["CFBundleShortVersionString"],
                arch="arm64", minimum=meta["LSMinimumSystemVersion"], signing="ad-hoc",
                native_files=len(native), resource_entries=len(files), device_elf=len(devices),
                loads=loads, ignored_rpaths=ignored, macOS_run_test=False, notarized=False)


def package(source, output, signer, device_files=None):
    """Sign only a new copy. Compare all archived bytes, modes and links with that copy."""
    require(source.suffix == ".app" and source.is_dir() and not source.is_symlink(), source)
    require(not output.resolve().is_relative_to(source.resolve()), "Output must be outside the input")
    list(entries(source))
    output.mkdir(parents=True, exist_ok=False)
    app = output / source.name
    shutil.copytree(source, app, symlinks=True)
    with (output / "sign.log").open("wb") as log:
        subprocess.run([signer, "sign", "-C", "/dev/null", app], check=True,
                       stdout=log, stderr=subprocess.STDOUT)
    report = verify(app, device_files)
    archive = output / f"{app.stem}-{report['version']}-macOS-arm64.zip"
    require(archive.parent == output, "Invalid version")
    paths = {p.relative_to(output).as_posix(): p for p in entries(app)}
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for name, path in paths.items():
            if path.is_symlink():
                info = zipfile.ZipInfo(name)
                info.create_system = 3
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                z.writestr(info, os.fsencode(os.readlink(path)))
            else:
                z.write(path, name)
    with zipfile.ZipFile(archive) as z:
        require(len(paths) == len(z.namelist()) and set(z.namelist()) == paths.keys(), archive)
        for info in z.infolist():
            p = paths[info.filename]
            require(info.external_attr >> 16 == p.lstat().st_mode, f"ZIP mode mismatch: {p}")
            expected = os.fsencode(os.readlink(p)) if p.is_symlink() else p.read_bytes()
            require(z.read(info) == expected, f"ZIP mismatch: {p}")
    report.update(archive=archive.name, bytes=archive.stat().st_size, sha256=digest(archive))
    Path(str(archive) + ".sha256").write_text(f"{report['sha256']}  {archive.name}\n")
    (output / "verify.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("app", type=Path)
    cli.add_argument("--out", type=Path, help="Sign a copy and produce a ZIP in this new folder")
    cli.add_argument("--signer", type=Path, help="rcodesign executable")
    cli.add_argument("--device-manifest", type=Path, help="Trusted JSON of Contents-relative device ELF hashes")
    opts = cli.parse_args()
    files = json.loads(opts.device_manifest.read_text()) if opts.device_manifest else None
    if opts.out:
        require(opts.signer, "--out requires --signer")
        result = package(opts.app, opts.out, opts.signer, files)
    else:
        result = verify(opts.app, files)
    print(json.dumps(result, indent=2))
