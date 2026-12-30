#!/usr/bin/env python3
"""只读检查 PolarisGUI NSIS 安装包和 Windows 端记录。需要 Python 3.11+ 和 7z。"""

import argparse
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import subprocess


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def member(exe, name):
    # 仅取 PE 文件头和摘要，不向磁盘展开安装器中的路径。
    with subprocess.Popen(["7z", "x", "-so", "-bd", exe, name], stdout=subprocess.PIPE) as p:
        head = p.stdout.read(65536)
        sha = hashlib.sha256(head)
        for chunk in iter(lambda: p.stdout.read(1024 * 1024), b""):
            sha.update(chunk)
        require(p.wait() == 0 and head.startswith(b"MZ"), f"无法读取 {name}")
    return head, sha.hexdigest()


def check_package(exe, webview):
    text = subprocess.check_output(["7z", "l", "-slt", "-sccUTF-8", exe], encoding="utf-8")
    header, _, entries = text.partition("----------\n")
    require("Type = Nsis" in header.splitlines(), "安装程序不是可识别的 NSIS 包")
    files = {m.replace("\\", "/") for m in re.findall(r"^Path = (.+)\nSize = [1-9]\d*$", entries, re.M)}
    required = {
        "polarisgui.exe", "$PLUGINSDIR/WebView2.exe", "runtime/adb/adb.exe",
        "runtime/adb/AdbWinApi.dll", "runtime/adb/AdbWinUsbApi.dll",
        "runtime/python/python.exe", "vhr/worker.py", "vhr/remote_worker.py",
    }
    require(required <= files, f"缺失或为空的文件 {sorted(required - files)}")
    require(any(re.fullmatch(r"winscope/[^/]+/proxy/winscope_proxy\.py", f) for f in files),
            "缺少 Winscope 代理")
    python = [f[:-4] for f in files if re.fullmatch(r"runtime/python/python3\d+\.zip", f)]
    require(any({stem + ".dll", stem + "._pth"} <= files for stem in python),
            "缺少配套的 Python 标准库、DLL 或路径配置")
    subprocess.run(["7z", "t", "-bd", exe], check=True, stdout=subprocess.DEVNULL)
    for name in ("polarisgui.exe", "runtime/python/python.exe"):
        head, _ = member(exe, name)
        pe = int.from_bytes(head[60:64], "little")
        require(head[pe:pe + 6] == b"PE\0\0\x64\x86" and head[pe + 24:pe + 26] == b"\x0b\x02",
                f"{name} 不是 x64 PE32+ 程序")
    if webview:
        _, embedded = member(exe, "$PLUGINSDIR/WebView2.exe")
        require(embedded == digest(webview), "内嵌 WebView2 与所给离线安装器摘要不同")
    print("静态检查通过。WebView2 " + ("与参考文件一致。" if webview else "仅核对包内条目。"))


def check_log(path, sha):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    require(str(data["SetupHash"]).lower() == sha, "验收记录与当前安装包摘要不符")
    require(type(data["InstallExit"]) is int and data["InstallExit"] == 0, "Windows 安装未成功")
    require(data["NetworkStart"] is False and data["NetworkEnd"] is False, "未通过首尾断网检查")
    require(data["Responding"] is True and data["Title"].lower().startswith("polarisgui")
            and all(type(data[k]) is int and data[k] > 0 for k in ("Window", "WebViewProcesses")),
            "窗口响应或 WebView2 进程检查未通过")
    exe = PureWindowsPath(data["Executable"])
    require(exe.is_absolute() and exe.name.lower() == "polarisgui.exe", "缺少安装后的主程序路径")
    require(any(line.strip().lower() == f"installed as {exe.parent / 'runtime/adb/adb.exe'}".lower()
                for line in data["Adb"]),
            "未确认使用随包 ADB")
    modules = [PureWindowsPath(line) for line in data["Python"]]
    require(exe.parent / "vhr/worker.py" in modules and any(
        p.is_relative_to(exe.parent) and p.match("winscope/*/proxy/winscope_proxy.py") for p in modules),
        "未确认安装目录内的 VHR 和 Winscope 模块")
    require(re.fullmatch(r"\d+(\.\d+){3}", data["WebViewAfter"])
            and data["WebViewAfter"] != "0.0.0.0", "未检测到 WebView2 运行时")
    before = data["WebViewBefore"]
    require(isinstance(before, str) and (not before or re.fullmatch(r"\d+(\.\d+){3}", before)),
            "无法判断安装前的 WebView2 状态")
    state = "安装前已存在" if before and before != "0.0.0.0" else "安装前未检测到"
    print(f"Windows 记录通过。首尾均断网，安装和窗口响应正常。WebView2 {state}，安装后为 {data['WebViewAfter']}。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("setup", type=Path)
    for option in ("sha256", "validation", "webview"):
        parser.add_argument("--" + option, type=Path, required=option == "sha256")
    args = parser.parse_args()
    try:
        exe = args.setup.resolve(strict=True)
        sha = digest(exe)
        lines = args.sha256.read_text(encoding="utf-8-sig").splitlines()
        require(any(re.fullmatch(sha + r"(?:\s+\*?" + re.escape(exe.name) + r")?", s.strip(), re.I)
                    for s in lines), "安装程序 SHA-256 或文件名不匹配")
        print(f"{sha}  {exe.name}")
        check_package(exe, args.webview)
        if args.validation:
            check_log(args.validation, sha)
        else:
            print("未提供 Windows 实测记录，未核实安装及启动结果。")
    except (OSError, subprocess.CalledProcessError, ValueError, AttributeError, TypeError, KeyError) as exc:
        parser.exit(1, f"校验失败，{exc}\n")


if __name__ == "__main__":
    main()
