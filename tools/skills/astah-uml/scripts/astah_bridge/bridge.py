#!/usr/bin/env python3
"""Optional local Astah Professional adapter. The SVG renderer does not depend on Java."""

import argparse
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent))

from common import ORIGINS
from model import fields, load, prepare, require


def sequence(data, view=None):
    d, components, clean = prepare(data, view=view, embed=True)
    require(d["type"] == "sequence" and d["mode"] == "standard", "仅能生成标准 UML 基础时序图")
    fields(d, "type title description mode layout links width frame conformance roles instances", "原生时序图")
    roles = d.get("roles", {})
    names = {key: roles.get(key, val[0]) for key, val in components.items()}
    require(all(names.values()) and len(set(names.values())) == len(names), "原生生命线需使用不同的非空角色名")
    heading = d.get("frame", d["title"])
    definition = [d["title"]] if heading != d["title"] else []
    if d.get("description"):
        definition.append(d["description"])
    rows = [[heading], [" · ".join(definition)]]
    lanes = []
    for key in d["layout"]:
        _, desc, origin = components[key]
        source = d.get("instances", {}).get(key, key)
        base = clean["components"][source][0] if key in roles else ""
        rows.append(["lane", key, names[key], desc, origin, ORIGINS[origin][0], base])
        lanes.append((names[key], base))
    stack, messages = [], []
    for i, link in enumerate(d["links"]):
        fields(link, "src dst kind basis messageType label", f"links[{i}]")
        typ = link.get("messageType")
        require(typ in ("sync", "async", "reply"), f"links[{i}] 须明确指定 sync、async 或 reply")
        src, dst, label = link["src"], link["dst"], link["label"]
        require(src != dst and label.strip(), f"links[{i}] 原生桥接不支持自消息或空标签，请用 SVG")
        if typ == "sync":
            stack.append((src, dst))
        elif typ == "reply":
            require(stack and stack.pop() == (dst, src), f"links[{i}] 返回必须对应最近的未返回同步调用")
        rows.append([typ, src, dst, label])
        messages.append({"messageType": typ, "src": names[src], "dst": names[dst], "label": label})
    require(
        all(isinstance(s, str) and not re.search(r"[\x00-\x1f]", s) for row in rows for s in row),
        "原生时序字段须为单行纯文本",
    )
    return "\n".join("\t".join(row) for row in rows) + "\n", (heading, lanes, messages)


def execute(work, *cmd):
    env = dict(os.environ, HOME=str(work))
    result = subprocess.run(
        cmd,
        check=False,
        cwd=work,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        timeout=50,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        raise ValueError(f"Astah 或 JDK 执行失败 ({result.returncode})\n{result.stdout[:1200]}")
    return result.stdout


def read_result(xml):
    root = ElementTree.parse(xml).getroot()
    result = dict(root.attrib, diagrams=[])
    for item in root:
        diagram = item.attrib.copy()
        for entry in item:
            diagram.setdefault(entry.tag + "s", []).append(entry.attrib)
        result["diagrams"].append(diagram)
    return result


def run(args, work):
    home = Path(os.environ.get("ASTAH_HOME", "/usr/lib/astah_professional")).resolve()
    app, api = home / "astah-pro.jar", home / "astah-api.jar"
    require(app.is_file() and api.is_file(), "请用 ASTAH_HOME 指定 Astah Professional 安装目录")
    java_home = os.environ.get("JAVA_HOME")
    java, javac = [
        (Path(java_home) / "bin" / name).resolve() if java_home else name for name in ("java", "javac")
    ]
    jvm = [
        java,
        "-Djava.awt.headless=true",
        "-Dfile.encoding=UTF-8",
        "-Duser.home=" + str(work),
        "-Djava.io.tmpdir=" + str(work),
        "-cp",
    ]
    project = work / "project.asta"
    if args.action in ("inspect", "png"):
        require(args.input.suffix.lower() == ".asta" and args.input.is_file(), "需要本地 .asta 文件")
        shutil.copyfile(args.input, project)
    if args.action == "png":
        require(re.fullmatch(r"[A-Za-z0-9_-]+", args.id), "请使用 inspect 返回的图 ID")
        output = work / "png"
        output.mkdir()
        # Same entry point as astah-command.sh. IDiagram.exportImage is plug-in-only on 7.2.
        log = execute(
            work,
            *jvm,
            app,
            "com.change_vision.jude.cmdline.JudeCommandRunner",
            "-image",
            "all",
            "-f",
            project,
            "-id",
            args.id,
            "-t",
            "png",
            "-o",
            output,
        )
        image = output / (args.id + ".png")
        require(
            image.is_file() and image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"),
            "没有生成有效 PNG，请核对图 ID 和本机授权。" + log[:500],
        )
        return {"id": args.id, "bytes": image.stat().st_size}, image
    if args.action == "sequence":
        data, expected = sequence(load(args.input), args.view)
        (work / "sequence.tsv").write_text(data, encoding="utf-8")
    execute(
        work,
        javac,
        "-encoding",
        "UTF-8",
        "-proc:none",
        "-cp",
        api,
        "-d",
        work,
        HERE / "AstahBridge.java",
    )
    cp = os.pathsep.join(map(str, [work, app, api]))
    execute(work, *jvm, cp, "AstahBridge", args.action, getattr(args, "id", ""))
    result = read_result(work / "result.xml")
    if args.action == "sequence":
        (d,) = result["diagrams"]
        verify_sequence(d, expected)
        return {"verified": True, "id": d["id"], "messages": len(expected[2])}, project
    return result, None


def verify_sequence(diagram, expected):
    """Check actual message positions in model order, independent of presentation enumeration."""
    messages = diagram.get("messages", [])
    actual = (
        diagram["title"],
        [(lane["name"], lane.get("base", "")) for lane in diagram["lanes"]],
        [{k: v for k, v in message.items() if k != "modelId"} for message in messages],
    )
    require(actual == expected, "重开后生命线或消息的名称、方向、类型、顺序不一致，未交付工程")
    elements = [p for p in diagram["elements"] if "messageY" in p]
    y_by_id = {p["modelId"]: float(p["messageY"]) for p in elements}
    ids = [m["modelId"] for m in messages]
    require(
        len(y_by_id) == len(elements) == len(ids) and set(y_by_id) == set(ids),
        "重开后消息与图元无法逐一对应，请检查原生工程",
    )
    ys = [y_by_id[mid] for mid in ids]
    require(
        all(y2 > y1 for y1, y2 in itertools.pairwise(ys)),
        "重开后消息在原生画布中的上下顺序不一致，请拆图或改用 SVG",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("probe", help="探测本机 Astah Professional 和 API 版本")
    for action in ("inspect", "png", "sequence"):
        command = actions.add_parser(action)
        command.add_argument("input", type=Path)
        if action != "inspect":
            command.add_argument("output", type=Path)
        if action == "sequence":
            command.add_argument("--view")
        else:
            command.add_argument("--id", default="", required=action == "png")
    args = parser.parse_args()
    try:
        if hasattr(args, "output"):
            ext = ".png" if args.action == "png" else ".asta"
            require(
                args.output.suffix.lower() == ext
                and not args.output.exists()
                and not args.output.is_symlink(),
                "请选择新的 " + ext + " 输出文件",
            )
        with TemporaryDirectory(prefix="astah-") as directory:
            result, product = run(args, Path(directory).resolve())
            if product:
                with args.output.open("xb") as out, product.open("rb") as inp:
                    shutil.copyfileobj(inp, out)
                result["file"] = str(args.output)
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        OSError,
        subprocess.TimeoutExpired,
        ElementTree.ParseError,
    ) as error:
        parser.exit(1, f"Astah 桥接失败，{error}\n")


if __name__ == "__main__":
    main()
