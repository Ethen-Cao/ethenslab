"""Pinned Linux tools. Keep host compilers and Darwin link interfaces outside the app."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
import tempfile
import zipfile

TARGET = "aarch64-apple-darwin"
MINIMUM = "13.4"
ARCHIVES = {
    "zig.whl": (
        "https://files.pythonhosted.org/packages/9d/ef/494f128ea7ec3345850bbd75d2cb7b987006fb5601c37543e8fa83e5e3d4/"
        "ziglang-0.14.1-py3-none-manylinux_2_12_x86_64.manylinux2010_x86_64.musllinux_1_1_x86_64.whl",
        "6eb9d4d759b292c83810dbee2e9e8e3fbfbf01d864e6e9811bae711fd74e1c2f"),
    "sign.tgz": (
        "https://github.com/indygreg/apple-platform-rs/releases/download/apple-codesign/0.29.0/"
        "apple-codesign-0.29.0-x86_64-unknown-linux-musl.tar.gz",
        "dbe85cedd8ee4217b64e9a0e4c2aef92ab8bcaaa41f20bde99781ff02e600002"),
    "interfaces.tgz": (
        "https://codeload.github.com/zig-gamedev/system_sdk/tar.gz/777e76828f05d5d223df47a4c0de95ae4efde884",
        "fd0233215fe9ba2b10610b59b31c315734ad4b0e9a9b229d97bf68d66c095f4c"),
}


def require(condition, message):
    if not condition:
        raise ValueError(str(message))


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(work, name, offline):
    url, sha = ARCHIVES[name]
    dest = work / "downloads" / name
    dest.parent.mkdir(exist_ok=True, parents=True)
    if not dest.exists():
        require(not offline, f"Offline archive missing: {dest}")
        with tempfile.NamedTemporaryFile(dir=dest.parent) as tmp:
            subprocess.run(["curl", "--proto", "=https", "--retry", "2", "--max-time",
                            "300", "-fsSL", url, "-o", tmp.name], check=True)
            require(digest(Path(tmp.name)) == sha, f"Download checksum failed: {name}")
            os.link(tmp.name, dest)
    require(digest(dest) == sha, f"Cached archive checksum failed: {dest}")
    return dest


def interfaces(archive, root, zig):
    """Narrow link-only fallback. No SDK binaries, guessed exports or dynamic_lookup."""
    with tarfile.open(archive) as tf:
        for member in tf:
            _, sep, rel = member.name.partition("/macos12/")
            if sep and member.isfile() and rel.endswith(".tbd"):
                require(not Path(rel).is_absolute() and ".." not in Path(rel).parts, rel)
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(tf.extractfile(member).read())
    lib = root / "usr/lib"
    darwin = zig / "lib/libc/darwin"
    shutil.copyfile(darwin / "libSystem.tbd", lib / "libSystem.tbd")
    for alias in ("libc.tbd", "libm.tbd"):
        (lib / alias).symlink_to("libSystem.tbd")
    frameworks = root / "System/Library/Frameworks"
    # These embedded TBD documents lost the umbrella's reexport list.
    # Link to public umbrellas, never to their restricted subframeworks.
    for parent, child in (("Carbon", "HIToolbox"), ("CoreServices", "CarbonCore"),
                          ("ApplicationServices", "HIServices")):
        p = frameworks / f"{parent}.framework/{parent}.tbd"
        text = p.read_text()
        path, = [line.split("'")[1] for line in text.splitlines()
                 if line.startswith("install-name:") and line.endswith(f"/{child}'")]
        reexport = f"reexported-libraries:\n  - targets: [ arm64-macos ]\n    libraries: [ '{path}' ]\n"
        p.write_text(text.replace("exports:", reexport + "exports:", 1))
    # Wry looks up WebKit classes at runtime. Declare only the system install
    # names. Any static symbol requiring these two libraries still fails to link.
    for p, path in [(frameworks / "WebKit.framework/WebKit.tbd",
                     "/System/Library/Frameworks/WebKit.framework/Versions/A/WebKit"),
                    (lib / "libiconv.tbd", "/usr/lib/libiconv.2.dylib")]:
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_text("--- !tapi-tbd\ntbd-version: 4\ntargets: [ arm64-macos ]\n"
                     f"install-name: '{path}'\n...\n")


def prepare(work, offline=False, minimal=True):
    require((platform.system(), platform.machine()) == ("Linux", "x86_64"), "Requires Ubuntu x86_64")
    work.mkdir(parents=True, exist_ok=True)
    base = work / "tools-v1"
    if not base.exists():
        with tempfile.TemporaryDirectory(dir=work) as temp:
            stage = Path(temp)
            with zipfile.ZipFile(download(work, "zig.whl", offline)) as z:
                z.extractall(stage, [n for n in z.namelist() if n.startswith("ziglang/")])
            (stage / "ziglang/zig").chmod(0o755)
            with tarfile.open(download(work, "sign.tgz", offline)) as tf:
                item, = [m for m in tf if m.isfile() and m.name.endswith("/rcodesign")]
                exe = stage / "rcodesign"
                exe.write_bytes(tf.extractfile(item).read())
                exe.chmod(0o755)
            for tool in ("cc", "ar"):
                wrapper = stage / f"arm-{tool}"
                wrapper.write_text("""#!/bin/bash
set -eu
zig="$(dirname "$0")/ziglang/zig"
""" + ("""exec "$zig" ar "$@"
""" if tool == "ar" else """args=()
for x; do
    case "$x" in
        --target=arm64-apple-*|-mmacosx-version-min=*) ;;
        *) args+=("$x") ;;
    esac
done
exec "$zig" cc -target "aarch64-macos.$MACOSX_DEPLOYMENT_TARGET" "${args[@]}"
"""))
                wrapper.chmod(0o755)
            stage.rename(base)
    if minimal and not (base / "interfaces").exists():
        with tempfile.TemporaryDirectory(dir=work) as temp:
            root = Path(temp) / "root"
            interfaces(download(work, "interfaces.tgz", offline), root, base / "ziglang")
            root.rename(base / "interfaces")
    require(digest(base / "ziglang/zig") == "9df4f1d2eaa7c6ee7649d0e13853ad40deed5d94e643e9ff2a2bab52ffd9feee",
            "Zig compiler mismatch")
    require(digest(base / "rcodesign") == "dab9a7465f96aba3c81e793775510f745b91a46b6418e89f7317b5d8fc7bcea2",
            "rcodesign mismatch")
    return base


def rust_environment(work, tools, sdk, offline):
    target_lib = Path(subprocess.check_output(
        ["rustc", "--target", TARGET, "--print", "target-libdir"], text=True).strip())
    if not list(target_lib.glob("libstd-*.rlib")):
        require(not offline, f"First run rustup target add {TARGET}")
        subprocess.run(["rustup", "target", "add", TARGET], check=True)
    sysroot = Path(subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip())
    linker = sysroot / "lib/rustlib/x86_64-unknown-linux-gnu/bin/rust-lld"
    require(linker.is_file(), linker)
    flags = ["-C", "linker-flavor=ld64.lld"]
    if sdk:
        require((sdk / "System/Library/Frameworks/WebKit.framework/WebKit.tbd").is_file()
                and (sdk / "usr/include/stdio.h").is_file(), f"Incomplete macOS SDK: {sdk}")
    else:
        sdk = tools / "interfaces"
        for arg in ("-framework", "ColorSync", "-framework", "CoreServices", "-needed_framework", "WebKit"):
            flags += ["-C", f"link-arg={arg}"]
    env = os.environ.copy()
    for name in ("RUSTFLAGS", "CARGO_ENCODED_RUSTFLAGS", "TAURI_CONFIG", "CARGO_BUILD_TARGET"):
        env.pop(name, None)
    env.update(SDKROOT=str(sdk), MACOSX_DEPLOYMENT_TARGET=MINIMUM,
               CC_aarch64_apple_darwin=str(tools / "arm-cc"),
               AR_aarch64_apple_darwin=str(tools / "arm-ar"),
               CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER=str(linker),
               CARGO_TARGET_AARCH64_APPLE_DARWIN_RUSTFLAGS=" ".join(flags),
               CARGO_TARGET_DIR=str(work / "target" / hashlib.sha256(str(sdk).encode()).hexdigest()[:12]),
               ZIG_GLOBAL_CACHE_DIR=str(work / "zig-cache"))
    return env


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Prepare Zig and rcodesign for a non-Tauri application")
    cli.add_argument("work", type=Path)
    cli.add_argument("--offline", action="store_true")
    opts = cli.parse_args()
    print(prepare(opts.work.resolve(), opts.offline, minimal=False))
