"""Build a fresh PolarisGUI Tauri v2 snapshot, preserving the original worktree."""
import argparse
import fcntl
import json
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import tempfile
import tomllib

from bundle import package
from toolchain import MINIMUM, TARGET, digest, prepare, require, rust_environment


def read(path):
    return json.loads(path.read_bytes())


def collect(root):
    tauri = root / "src-tauri"
    conf = read(tauri / "tauri.conf.json")
    cargo = tomllib.loads((tauri / "Cargo.toml").read_text())
    crates = tomllib.loads((tauri / "Cargo.lock").read_text())["package"]
    npm = read(root / "package.json")
    lock = read(root / "package-lock.json")
    require(cargo["package"]["name"] == npm["name"] == "polarisgui", "Use the PolarisGUI project root")
    ver = conf["version"]
    require(ver == npm["version"] == lock["packages"][""]["version"] == cargo["package"]["version"]
            and re.fullmatch(r"\d+\.\d+\.\d+", ver), "Review package/Cargo/Tauri versions")
    require(any(c["name"] == "polarisgui" and c["version"] == ver and "source" not in c
                for c in crates), "Review Cargo.lock version")
    require((tauri / "icons/icon.icns").read_bytes()[:4] == b"icns", "Invalid Mac icon")
    require(conf["productName"] == "PolarisGUI" and conf["identifier"] == "com.polaris.gui", "Unexpected app")
    require(conf["build"]["frontendDist"] == "../dist"
            and conf["build"]["beforeBuildCommand"] == "npm run build", "Review frontend build steps")
    require(not conf["bundle"].get("externalBin") and not conf["bundle"].get("macOS")
            and not any((tauri / p).exists() for p in ["tauri.macos.conf.json", "Info.plist"]),
            "Review new macOS bundle settings before using this profile")
    inputs, resources = {}, {}

    def add(src, dst=None):
        require(src.exists() and src.resolve().is_relative_to(root), f"Missing or external: {src}")
        for f in (src.rglob("*") if src.is_dir() else [src]):
            require(not f.is_symlink() and f.resolve().is_relative_to(root), f"Review link: {f}")
            if f.is_dir() or f.name == ".DS_Store" or "__pycache__" in f.parts:
                continue
            require(f.is_file() and not f.name.startswith(".env"), f"Review input: {f}")
            inputs[f.relative_to(root)] = digest(f)
            if dst is not None:
                target = dst / f.relative_to(src) if src.is_dir() else dst
                require(target not in resources, f"Duplicate resource {target}")
                resources[target] = f.relative_to(root)

    for item in ("package.json", "package-lock.json", "tsconfig.json", "vite.config.ts", "index.html",
                 "src", "scripts/gvm_debugreport.sh", "scripts/gvm_log_pull.sh", "scripts/pvm_debugreport.sh",
                 "src-tauri/src", "src-tauri/Cargo.toml", "src-tauri/Cargo.lock", "src-tauri/build.rs",
                 "src-tauri/tauri.conf.json", "src-tauri/icons", "src-tauri/resources/monkey"):
        add(root / item)
    for item in ("public", "src-tauri/capabilities"):
        if (root / item).exists():
            add(root / item)
    for src, to in conf["bundle"]["resources"].items():
        if src == "resources/flamegraph/" and to == "flamegraph/":
            continue
        if src in ("resources/winscope/", "resources/ufs-bench/", "resources/touch-replay/"):
            require(src == "resources/" + to, to)
        else:
            require(re.fullmatch(r"vhr/[a-zA-Z0-9_]+\.py", to) and src == "../tools/" + to,
                    f"Review new resource mapping: {src} -> {to}")
        add((tauri / src).resolve(), Path(to))
    expected = {"winscope", "vhr", "touch-replay", "ufs-bench"}
    require({p.parts[0] for p in resources} == expected, "Check required resources")
    return conf, inputs, resources


def check_manifests(resources):
    files = {}
    for subdir in ("touch-replay/android-arm64", "ufs-bench/linux-arm64"):
        directory = resources / subdir
        manifest = read(directory / "manifest.json")
        for entry in manifest.get("files", [manifest]):
            p = directory / entry["name"]
            require(p.resolve().parent == directory.resolve() and p.stat().st_size == entry["size"]
                    and digest(p) == entry["sha256"], f"Bad device binary: {p}")
            files["Resources/" + p.relative_to(resources).as_posix()] = entry["sha256"]
    indexes = list((resources / "winscope").glob("*/manifest.json"))
    require(indexes, "Missing Winscope manifest")
    for index in indexes:
        for rel, value in read(index)["files"].items():
            require(not Path(rel).is_absolute() and ".." not in Path(rel).parts, rel)
            require("sha256:" + digest(index.parent / rel) == value, rel)
    return files


def assemble(src, binary, folder, conf, resources):
    app = folder / "PolarisGUI.app"
    content = app / "Contents"
    data = content / "Resources"
    exe = content / "MacOS/polarisgui"
    exe.parent.mkdir(parents=True)
    data.mkdir()
    shutil.copyfile(binary, exe)
    exe.chmod(0o755)
    icon = src / "src-tauri/icons/icon.icns"
    require(icon.read_bytes()[:4] == b"icns", icon)
    shutil.copyfile(icon, data / icon.name)
    for target, rel in resources.items():
        dest = data / target
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, dest)
    info = dict(CFBundleName=conf["productName"], CFBundleDisplayName=conf["productName"],
                CFBundleIdentifier=conf["identifier"], CFBundleExecutable=exe.name,
                CFBundleShortVersionString=conf["version"], CFBundleVersion=conf["version"],
                CFBundlePackageType="APPL", CFBundleIconFile=icon.name, CFBundleInfoDictionaryVersion="6.0",
                LSMinimumSystemVersion=MINIMUM, NSHighResolutionCapable=True,
                NSPrincipalClass="NSApplication", CFBundleDevelopmentRegion="zh_CN")
    (content / "Info.plist").write_bytes(plistlib.dumps(info))
    return app, check_manifests(data)


def run(opts):
    root, work = opts.project.resolve(), opts.work.resolve()
    require(not work.is_relative_to(root), "Use an independent --work directory")
    conf, inputs, resources = collect(root)
    print(f"PolarisGUI {conf['version']} | {len(inputs)} inputs | {len(resources)} resources", flush=True)
    if opts.check:
        check_manifests(root / "src-tauri/resources")
        print("Input check only. No application built.")
        return
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = (work / "builder.lock").open("a")
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
    run = Path(tempfile.mkdtemp(prefix="run-", dir=work))
    print(f"Build logs: {run}", flush=True)
    sdk = opts.sdk.resolve() if opts.sdk else None
    tools = prepare(work, opts.offline, not sdk)
    with tempfile.TemporaryDirectory(prefix="snapshot-", dir=run) as temp:
        src = Path(temp)
        for rel, original in inputs.items():
            (src / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / rel, src / rel)
            require(digest(src / rel) == original, f"Input changed while copying {rel}")
        (run / "inputs.json").write_text(json.dumps({str(k): v for k,v in inputs.items()}, indent=2))
        env = rust_environment(work, tools, sdk, opts.offline)
        override = {"bundle": {"macOS": {"minimumSystemVersion": MINIMUM},
                               "resources": {"resources/flamegraph/": None}}}
        env["TAURI_CONFIG"] = json.dumps(override)

        def build(args, cwd, name, environment=None):
            path = run / (name + ".log")
            with path.open("w") as log:
                print(" ".join(args), flush=True)
                result = subprocess.run(args, cwd=cwd, env=environment, stdout=log, stderr=subprocess.STDOUT)
            if result.returncode:
                raise RuntimeError(f"{path}\n" + path.read_text(errors="replace")[-2200:])

        build(["npm", "ci", "--offline" if opts.offline else "--prefer-offline",
               "--no-audit", "--no-fund"], src, "npm")
        build(["npm", "run", "build"], src, "vite")
        command = ["cargo", "build", "--locked", "--release", "--target", TARGET, "--bin", "polarisgui",
                   "--features", "tauri/custom-protocol"]
        if opts.offline:
            command.append("--offline")
        build(command, src / "src-tauri", "rust", env)
        binary = Path(env["CARGO_TARGET_DIR"]) / TARGET / "release/polarisgui"
        raw = binary.read_bytes()
        assets = [a.relative_to(src / "dist").as_posix() for a in (src / "dist/assets").glob("*.js")]
        require(assets and all(a.encode() in raw for a in assets), "Current JS bundles absent from executable")
        app, devices = assemble(src, binary, src / "stage", conf, resources)
        (run / "device-files.json").write_text(json.dumps(devices, indent=2))
        release = run / "release"
        report = package(app, release, tools / "rcodesign", devices)
        for name in ("AppKit", "WebKit", "Foundation"):
            require(any(d.endswith("/" + name) for d in report["loads"]), f"Missing {name}")
        for target, rel in resources.items():
            require(digest(release / app.name / "Contents/Resources" / target) == inputs[rel], target)
        report.update(frontend=assets, link_mode="sdk" if sdk else "zig-link-interfaces",
                      rustc=subprocess.check_output(["rustc", "--version"], text=True).strip(),
                      node=subprocess.check_output(["node", "-v"], text=True).strip())
        (run / "success.json").write_text(json.dumps(report, indent=2) + "\n")
        print(release / report["archive"], report["sha256"], sep="\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("--work", type=Path, required=True)
    cli.add_argument("--check", action="store_true", help="Read-only source checks")
    cli.add_argument("--offline", action="store_true")
    cli.add_argument("--sdk", type=Path, help="Path to available MacOSX.sdk")
    run(cli.parse_args())
