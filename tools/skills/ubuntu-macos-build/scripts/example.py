"""Offline-capable integration check using a tiny non-GUI C executable."""
import argparse
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile

from bundle import package, verify
from toolchain import MINIMUM, prepare, require


def run(work, offline):
    tools = prepare(work, offline, minimal=False)
    with tempfile.TemporaryDirectory(prefix="smoke-", dir=work) as temp:
        root = Path(temp)
        source = root / "Probe.app"
        exe = source / "Contents/MacOS/Probe"
        resource = source / "Contents/Resources/probe.txt"
        exe.parent.mkdir(parents=True)
        resource.parent.mkdir(parents=True)
        resource.write_text("macOS arm64\n")
        resource.with_name("sample-link").symlink_to(resource.name)
        (source / "Contents/Info.plist").write_bytes(plistlib.dumps(dict(
            CFBundleIdentifier="org.example.probe", CFBundleExecutable="Probe",
            CFBundleName="Probe", CFBundlePackageType="APPL", CFBundleVersion="1",
            CFBundleShortVersionString="1.0", LSMinimumSystemVersion=MINIMUM)))
        subprocess.run([tools / "ziglang/zig", "cc", "-target", "aarch64-macos." + MINIMUM,
                        "-x", "c", "-", "-o", exe], input=b"int main(void){return 0;}\n",
                       cwd=root, env=dict(os.environ, ZIG_GLOBAL_CACHE_DIR=str(work / "zig-cache")),
                       check=True)
        output = root / "release"
        report = package(source, output, tools / "rcodesign")
        unpack = root / "unpacked"
        subprocess.run(["unzip", "-q", output / report["archive"], "-d", unpack], check=True)
        tested = unpack / source.name
        require(verify(tested)["arch"] == "arm64", "Wrong target")
        for item in (exe, resource):
            p = tested / item.relative_to(source)
            original = p.read_bytes()
            altered = bytearray(original)
            altered[4096 if item == exe else 0] ^= 1
            p.write_bytes(altered)
            try:
                verify(tested)
            except ValueError:
                pass
            else:
                raise RuntimeError(f"Tampering undetected: {p}")
            p.write_bytes(original)
        require(verify(tested)["arch"] == "arm64", "Failed to restore test bundle")
        print("PASS arm64, ad-hoc, ZIP, symlink, executable + resource corruption detection")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work", type=Path)
    cli.add_argument("--offline", action="store_true")
    opts = cli.parse_args()
    run(opts.work.resolve(), opts.offline)
