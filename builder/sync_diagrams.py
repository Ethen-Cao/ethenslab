#!/usr/bin/env python3
"""按公开清单和可选的本机清单离线重绘，分别校验各自的摘要。"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

sys.dont_write_bytecode = True
from diagrams import (Diagram, MERMAID, PLANTUML, check_palette, chrome_binary,
                      plantuml_source, read_svg, render_diagrams)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "design/diagrams.json"
BASELINE = "design/diagrams.lock.json"
LOCAL_MANIFEST = "design/diagrams.local.json"
LOCAL_BASELINE = "design/diagrams.local.lock.json"
KINDS = {".puml": "plantuml", ".mmd": "mermaid", ".json": "illustrations"}
ILLUSTRATOR = ROOT / "tools/skills/technical-illustration"
ASTAH = ROOT / "tools/skills/astah-uml"


def source_kind(path):
    if path.suffix == ".json" and (path.is_relative_to(ROOT / "design/astah-uml")
                                   or path.is_relative_to(ROOT / "kb-source")):
        return "astah-uml"
    return KINDS[path.suffix]


@dataclass(frozen=True, order=True)
class Source:
    """Different views of the same JSON need distinct render jobs and lock entries."""
    path: Path
    view: str = ""
    embed_model: bool = False

    def options(self):
        options = {}
        if self.view:
            options["view"] = self.view
        if self.embed_model:
            options["embed_model"] = True
        return options


def safe_path(name, directory, suffix, where):
    if not isinstance(name, str) or "\\" in name or "\x00" in name:
        raise ValueError(f"{where}: 无效路径 {name!r}")
    path = Path(name)
    if not path.is_relative_to(directory) or ".." in path.parts or path.suffix != suffix:
        raise ValueError(f"{where}: 需要 {directory}/ 下的 {suffix} 文件，收到 {name!r}")
    current = ROOT
    for part in path.parts:
        current /= part
        if current.is_symlink():
            raise ValueError(f"{where}: 禁止符号链接 {current}")
    if current.exists() and not current.is_file():
        raise ValueError(f"{where}: 目标不是普通文件 {current}")
    return current


def _read_map(file):
    name = file.relative_to(ROOT)
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{name} 须为数组")
    targets = {}
    for i, row in enumerate(data, 1):
        where = f"{name} 第 {i} 条"
        if not isinstance(row, dict) or not isinstance(row.get("source"), str):
            raise ValueError(f"{where}: 缺少 source")
        suffix = Path(row["source"]).suffix
        if suffix not in KINDS:
            raise ValueError(f"{where}: 不支持的图源 {row['source']}")
        image = safe_path(row.get("image"), "kb-source", ".svg", where)
        directory = "design/" + KINDS[suffix]
        if suffix == ".json" and Path(row["source"]).is_relative_to("design/astah-uml"):
            directory = "design/astah-uml"
        elif suffix == ".json" and Path(row["source"]).is_relative_to("kb-source"):
            # Editable downloads remain at the Markdown attachment URL.
            directory = "kb-source"
        path = safe_path(row["source"], directory, suffix, where)
        if directory == "kb-source" and path.parent != image.parent:
            raise ValueError(f"{where}: UML 下载图源须与 SVG 同目录")
        if source_kind(path) == "astah-uml":
            if row.keys() - {"source", "image", "view", "embed_model"}:
                raise ValueError(f"{where}: 未知的 UML 图源字段")
            if "view" in row and (not isinstance(row["view"], str) or not row["view"].strip()):
                raise ValueError(f"{where}: view 应为非空的工程视图键")
            if not isinstance(row.get("embed_model", False), bool):
                raise ValueError(f"{where}: embed_model 应为布尔值")
        elif "view" in row or "embed_model" in row:
            raise ValueError(f"{where}: view 和 embed_model 仅适用于 UML 图源")
        source = Source(path, row.get("view", ""), row.get("embed_model", False))
        if targets.setdefault(image, source) != source:
            raise ValueError(f"{where}: 多个图源写入 {image}")
    return targets


def _groups():
    """Keep the local mapping and its fingerprints out of the public lock."""
    groups = {}
    images, sources = set(), set()
    for name, baseline in ((MANIFEST, BASELINE), (LOCAL_MANIFEST, LOCAL_BASELINE)):
        manifest = safe_path(name, "design", ".json", name)
        lock = safe_path(baseline, "design", ".json", baseline)
        if name == LOCAL_MANIFEST and not manifest.exists():
            if lock.exists():
                raise ValueError(f"存在 {baseline}，但缺少 {name}")
            continue
        targets = _read_map(manifest)
        paths = {s.path for s in targets.values()}
        overlap = images.intersection(targets) | sources.intersection(paths)
        if overlap:
            raise ValueError(f"公开和本机清单重复登记图源或插图 {min(overlap).relative_to(ROOT)}")
        groups[lock] = targets
        images.update(targets)
        sources.update(paths)
    for file in (ROOT / "design").rglob("*"):
        if file.is_symlink():
            raise ValueError(f"禁止符号链接 {file}")
        # The manifests, locks and other tools' JSON models are not illustration sources.
        if (file.suffix.lower() == ".json" and not file.is_relative_to(ROOT / "design/illustrations")
                and not file.is_relative_to(ROOT / "design/astah-uml")):
            continue
        if file.suffix.lower() in KINDS and file not in sources:
            raise ValueError(f"未登记图源 {file.relative_to(ROOT)}")
    return groups


def load_map(*, public_only=False):
    groups = _groups()
    selected = [groups[ROOT / BASELINE]] if public_only else groups.values()
    return {image: source.path for group in selected for image, source in group.items()}


def load_source(source, *, view="", embed_model=False):
    name = source.relative_to(ROOT).as_posix()
    text = source.read_text(encoding="utf-8-sig")
    kind = source_kind(source)
    if not text.strip():
        raise ValueError(f"{name}: 图源为空")
    if kind == "astah-uml":
        key = hashlib.sha256(json.dumps([text, view, embed_model]).encode()).hexdigest()
        where = f"{name} [{view}]" if view else name
        return Diagram(kind, text, where, f"astah-uml/{key}.svg")
    if kind == "illustrations":
        key = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return Diagram("technical-illustration", text, name, f"illustrations/{key}.svg")
    item = Diagram.from_fence(kind, text, name)
    if kind == "plantuml":
        plantuml_source(item, require_theme=True)
    else:
        for line, raw in enumerate(text.splitlines(), 1):
            if re.search(r"(?:https?|ftp|file)://|@import\b", raw, re.I):
                raise ValueError(f"{name}:{line}: 图源不允许外部引用")
    return item


def has_shape(node):
    tag = node.tag.rsplit("}", 1)[-1]
    if tag in {"defs", "marker", "symbol", "clipPath", "mask", "pattern"}:
        return False
    if tag in {"rect", "path", "line", "circle", "ellipse", "polyline", "polygon", "use"}:
        return True
    return any(has_shape(child) for child in node)


def environment():
    """For diagnosing rendering differences only. Never used by verify."""
    def version(*command):
        try:
            process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, errors="replace", timeout=5)
            return process.stdout.splitlines()[0] if process.stdout else "unknown"
        except (OSError, subprocess.TimeoutExpired):
            return "unknown"

    jar = Path(os.environ.get("KB_PLANTUML_JAR", PLANTUML)).resolve()
    return {"mermaid": MERMAID.name, "plantuml": jar.name,
            "chrome": version(chrome_binary() or "chromium", "--version"),
            "java": version("java", "-version"), "graphviz": version("dot", "-V"),
            "font": version("fc-match", "-f", "%{family} %{style} %{fontversion}", "sans:lang=zh-cn")}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def illustration_digest():
    # Include the renderer, the validator and the locally bundled scenes. Regenerated
    # example SVGs and their review scripts must not invalidate published diagrams.
    files = [ILLUSTRATOR / "assets/tokens.json"]
    scripts = ILLUSTRATOR / "scripts"
    files.extend(p for p in scripts.rglob("*.py")
                 if "tests" not in p.relative_to(scripts).parts
                 and p.name not in {"check.py", "schema.py", "gallery.py"})
    files.extend((ILLUSTRATOR / "assets/icons").rglob("*.svg"))
    entries = [(p.relative_to(ILLUSTRATOR).as_posix(), digest(p)) for p in sorted(files)]
    return hashlib.sha256(json.dumps(entries).encode("utf-8")).hexdigest()


def renderer_digests(sources):
    result = {}
    kinds = {source_kind(s.path) for s in sources}
    if "illustrations" in kinds:
        result["illustrations"] = illustration_digest()
    if "astah-uml" in kinds:
        # The optional Java bridge and the model diff tool never affect SVG output.
        entries = [(p.name, digest(p)) for p in sorted((ASTAH / "scripts").glob("*.py"))
                   if p.name != "compare.py"]
        result["astah-uml"] = hashlib.sha256(json.dumps(entries).encode()).hexdigest()
    return result


def fingerprints(targets, renderers=None):
    # Include the mapping itself. Exchanging two otherwise valid SVGs must fail.
    renderers = renderers or renderer_digests(targets.values())
    result = {}
    for image, source in sorted(targets.items()):
        entry = {"source": source.path.relative_to(ROOT).as_posix(), **source.options(),
                 "source_sha256": digest(source.path), "svg_sha256": digest(image)}
        if source.path.suffix == ".json":
            entry["renderer_sha256"] = renderers[source_kind(source.path)]
        result[image.relative_to(ROOT).as_posix()] = entry
    return result


def render_illustration(item, staged, source):
    """Run the same offline commands as the standalone skill on a captured source."""
    svg = staged / item.path
    svg.parent.mkdir(parents=True, exist_ok=True)
    model = svg.with_suffix(".json")
    model.write_text(item.source, encoding="utf-8")
    skill = ASTAH if item.kind == "astah-uml" else ILLUSTRATOR
    options = [f"--view={source.view}"] if source.view else []
    if source.embed_model:
        options.append("--embed-model")
    for script, args in (("render.py", [model, svg]), ("validate.py", [model, "--svg", svg])):
        command = [sys.executable, "-B", "-E", "-S", skill / "scripts" / script, *args, *options]
        try:
            process = subprocess.run(command, cwd=staged, capture_output=True, encoding="utf-8",
                                     errors="replace", timeout=45)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise item.error(f"{script}: {exc}") from exc
        details = process.stderr.strip().replace(str(model), item.where)
        if process.returncode:
            raise item.error(details or f"{script} 退出状态 {process.returncode}")
        if details and script == "validate.py":
            print(f"{item.where}: {details}", file=sys.stderr)
    try:
        read_svg(svg)
    except (OSError, ValueError, ET.ParseError) as exc:
        raise item.error(str(exc)) from exc


def check_baseline(lock, targets):
    if not lock.is_file():
        raise ValueError(f"缺少 {lock.relative_to(ROOT)}，请在基准环境执行 check --record")
    data = json.loads(lock.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("policy") != 1 or not isinstance(data.get("images"), dict):
        raise ValueError(f"无效或过期的 {lock.relative_to(ROOT)}")
    old, actual = data["images"], fingerprints(targets)
    changed = sorted(k for k in old.keys() | actual.keys() if k not in actual or old.get(k) != actual[k])
    if changed:
        raise ValueError("图源、映射或插图与基准不符，请核查后执行 sync：\n" + "\n".join(changed))
    return data.get("environment", {})


def verify(lock, targets, diagrams, *, checked=False):
    for image, source in targets.items():
        item = diagrams[source]
        try:
            svg = read_svg(image)
        except (ValueError, ET.ParseError) as exc:
            raise item.error(f"{image.relative_to(ROOT)}: {exc}") from exc
        if not has_shape(svg):
            raise item.error("SVG 中没有可显示的图形")
        if item.kind == "PlantUML":
            check_palette(svg, item)
    baseline = None if checked else check_baseline(lock, targets)
    print(f"{lock.name} 摘要校验通过 · {len({s.path for s in targets.values()})} 个图源 · {len(targets)} 张 SVG · 未重绘")
    if baseline:
        print("基准环境", baseline)


def install(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp_dir:
        candidate = Path(temp_dir) / path.name
        candidate.write_bytes(data)
        candidate.replace(path)


def sync(check=False, *, record=False, verify_only=False, if_needed=False):
    groups = _groups()
    sources = {src for group in groups.values() for src in group.values()}
    diagrams = {s: load_source(s.path, **s.options()) for s in sorted(sources)}
    pending = {}
    for lock, group in groups.items():
        if verify_only:
            verify(lock, group, diagrams)
            continue
        if if_needed and lock.exists():
            # Editing a local draft should not rewrite the public SVGs or lock.
            try:
                check_baseline(lock, group)
            except (ValueError, FileNotFoundError):
                print(f"{lock.name} 图源或插图有变化，正在离线重绘…", flush=True)
            else:
                verify(lock, group, diagrams, checked=True)
                continue
        pending[lock] = group
    if not pending:
        return
    targets = {image: src for group in pending.values() for image, src in group.items()}
    unique = {diagrams[src].path: src for src in sorted(set(targets.values()))}
    renderers = renderer_digests(targets.values())
    with tempfile.TemporaryDirectory(prefix="kb-sync-") as temp:
        staged = Path(temp)
        fences = []
        for src in unique.values():
            item = diagrams[src]
            if item.kind in ("technical-illustration", "astah-uml"):
                render_illustration(item, staged, src)
            else:
                fences.append(item)
        if fences:
            render_diagrams(fences, staged)
        # Rendering may take seconds. Don't bless edits made during that time.
        if renderers != renderer_digests(targets.values()):
            raise ValueError("重绘期间插图渲染器或素材发生变化，请重试")
        if groups != _groups() or any(src.path.read_text(encoding="utf-8-sig") != item.source
                                      for src, item in diagrams.items()):
            raise ValueError("重绘期间图源或映射发生变化，请重试")
        for src in unique.values():
            item = diagrams[src]
            svg = ET.parse(staged / item.path).getroot()
            if not has_shape(svg):
                raise item.error("SVG 中没有可显示的图形")
        changes = {}
        for image, source in targets.items():
            result = (staged / diagrams[source].path).read_bytes()
            if not image.exists() or image.read_bytes() != result:
                changes[image] = result
        if check and changes:
            detail = "\n".join(f"{targets[p].path.relative_to(ROOT)} → {p.relative_to(ROOT)} 缺失或过期"
                               for p in changes)
            raise ValueError(f"{detail}\n本机环境 {environment()}。可用 verify 独立检查已提交的图源和图片。")
        for image, result in changes.items():
            install(image, result)
    if check and not record:
        for lock, group in pending.items():
            check_baseline(lock, group)
    else:
        env = environment()
        for lock, group in pending.items():
            data = {"policy": 1, "environment": env, "images": fingerprints(group, renderers)}
            payload = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()
            if not lock.exists() or lock.read_bytes() != payload:
                install(lock, payload)
    print(f"离线校验通过 · {len({s.path for s in targets.values()})} 个图源 · {len(targets)} 张 SVG · 更新 {len(changes)} 张")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("sync", "check", "verify"), nargs="?", default="sync",
                        help="sync 重绘并更新插图及摘要（默认），check 重绘逐字节对比并校验摘要，verify 只校验静态图与摘要")
    parser.add_argument("--record", action="store_true", help="仅限 check 全部通过后写入基准摘要与渲染环境")
    args = parser.parse_args()
    if args.record and args.command != "check":
        parser.error("--record 仅用于 check")
    try:
        sync(args.command == "check", record=args.record, verify_only=args.command == "verify")
    except (ValueError, OSError, ET.ParseError) as exc:
        parser.exit(1, f"图源校验失败：{exc}\n")
