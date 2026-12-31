"""Offline preflight for the hardware tools. Never install or download dependencies."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from review_output import sandbox
import workspace

ROOT = Path(__file__).resolve().parents[1]
CAD_SETUP = "uv venv --python 3.12 .local/env/cad && uv pip install --python .local/env/cad/bin/python cadquery==2.6.1"
BPY_SETUP = (
    'UV_PYTHON_INSTALL_DIR="$PWD/.local/env/blender/python" uv venv --python 3.11 --allow-existing .local/env/blender'
    " && uv pip install --python .local/env/blender/bin/python bpy==5.0.1"
)
WEB = {"three": "0.180.0", "esbuild": "0.25.10", "playwright-core": "1.56.1"}
WEB_SETUP = (
    "npm install --prefix .local/env/web --ignore-scripts --no-audit --no-fund --save-exact "
    + " ".join(f"{name}@{version}" for name, version in WEB.items())
)


def probe(command, cwd, env):
    """Only expose a version number, never a local path or command's error text."""
    try:
        result = subprocess.run(
            command, capture_output=True, cwd=cwd, env=env, timeout=20, check=True, text=True
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    version = result.stdout.strip().splitlines()
    if version and re.fullmatch(r"v?\d+(?:\.\d+){1,3}", version[-1]):
        return version[-1].removeprefix("v")
    return None


def diagnose():
    checks = {}

    def add(name, ready, purpose, hint, *, version=None, required=False):
        item = dict(ready=bool(ready), purpose=purpose, required=required)
        if version:
            item["version"] = version
        if not ready:
            item["hint"] = hint
        checks[name] = item

    add(
        "python",
        sys.version_info >= (3, 11),
        "基础检查",
        "使用 Python 3.11 或更新版本",
        version=".".join(map(str, sys.version_info[:3])),
        required=True,
    )
    sibling = ROOT.parent / "cockpit-system-diagram/scripts/check-drawio.py"
    add(
        "cockpit-system-diagram",
        sibling.is_file(),
        "整机构建",
        "在同级目录安装 cockpit-system-diagram",
        required=True,
    )
    with sandbox() as (cwd, env):

        def module(exe, code):
            program = shutil.which(str(exe))
            if program:
                # Resolving the venv symlink would lose its installed packages.
                return probe([os.path.abspath(program), "-B", "-c", code], cwd, env)
            return None

        cad = workspace.environment("cad") / "bin/python"
        cad_version = module(
            cad if cad.exists() else sys.executable,
            "import cadquery as cq; import OCP; print(cq.__version__)",
        )
        add("cadquery", cad_version == "2.6.1", "STEP 与实体检查", CAD_SETUP, version=cad_version)
        override = os.environ.get("BPY_PYTHON")
        bpy = override if override is not None else workspace.environment("blender") / "bin/python"
        bpy_version = module(bpy, "import bpy; print('.'.join(map(str, bpy.app.version)))")
        hint = (
            "核对 BPY_PYTHON 指定的解释器，或取消该变量后使用默认环境"
            if override is not None
            else BPY_SETUP
        )
        add("bpy", bpy_version == "5.0.1", "独立审阅图与静帧", hint, version=bpy_version)
        node = shutil.which("node")
        version = probe([node, "--version"], cwd, env) if node else None
        add(
            "node",
            version and int(version.split(".")[0]) >= 22,
            "查看器和拼版",
            "安装 Node.js 22 及 npm",
            version=version,
        )
        for name, expected in WEB.items():
            check = (
                "const p=process.argv[1],lib=require(p);"
                "if(p.endsWith('esbuild'))lib.transformSync('let a=1');"
                "console.log(require(p+'/package.json').version)"
            )
            package = workspace.environment("web") / "node_modules" / name
            value = probe([node, "-e", check, package], cwd, env) if node else None
            add(name, value == expected, "离线网页、截图或视频", WEB_SETUP, version=value)
    for exe, purpose, hint in [
        ("drawio", "系统图预览", "安装 draw.io Desktop 并将 drawio 加入 PATH"),
        ("zstd", "Blender 交付检查", "安装 zstd 命令行工具"),
        ("ffmpeg", "视频编码及画面检查", "安装 FFmpeg"),
        ("ffprobe", "视频流检查", "安装 FFmpeg"),
        ("pdftoppm", "参考图纸转 PNG", "安装 Poppler 的 pdftoppm"),
    ]:
        add(exe, shutil.which(exe), purpose, hint)
    chrome = os.getenv("CHROME_PATH") or "google-chrome"
    add(
        "chrome",
        shutil.which(chrome),
        "离线截图、拼版与视频",
        "安装 Chrome 或设置 CHROME_PATH 为浏览器可执行文件",
    )
    return dict(
        coreReady=all(item["ready"] for item in checks.values() if item["required"]),
        allReady=all(item["ready"] for item in checks.values()),
        checks=checks,
    )


def run(as_json=False):
    report = diagnose()
    if as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        hints = []
        for name, item in report["checks"].items():
            status = "OK" if item["ready"] else ("缺少" if item["required"] else "待核")
            print(f"{status:4}  {name:25} {item.get('version', ''):8} {item['purpose']}")
            if "hint" in item and item["hint"] not in hints:
                hints.append(item["hint"])
        for hint in hints:
            print(f"  {hint}")
    return 0 if report["coreReady"] else 1
