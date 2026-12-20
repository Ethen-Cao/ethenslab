#!/usr/bin/env python3
"""Check or build Markdown, rendering Mermaid and PlantUML fences to local SVGs."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateError

from content import Content, excluded, string_list
from diagrams import render_diagrams
from navigation import Navigation

HERE = Path(__file__).resolve().parent
MARKER = ".kb-output"
UI_FILES = ("kb.css", "kb.js")


def local_route(value):
    parts = urlsplit(value)
    path = unquote(parts.path).strip("/")
    if (parts.scheme or parts.netloc or parts.query or parts.fragment or "\\" in path
            or "\x00" in path or (path and (excluded(path) or "//" in path))):
        raise ValueError(f"不支持的站内地址 {value!r}")
    return "/" + quote(path) if path else ""


def output_path(url):
    return (unquote(url).strip("/") + "/index.html").lstrip("/")


def plan_outputs(nav, content):
    """Validate the complete URL namespace before writing any files."""
    used = {}
    aliases = {}

    def reserve(path, source):
        key = path.casefold()
        if key in used:
            raise ValueError(f"输出地址冲突 {path}：{used[key]} 和 {source}")
        used[key] = source

    for name in (*UI_FILES, "search-index.js"):
        reserve("assets/" + name, "界面资源")
    for path in ("kb-index.json", MARKER):
        reserve(path, "构建器")
    if nav.home is None:
        reserve("index.html", "首页")
    for path in sorted(content.attachments):
        reserve(path, path)
    for path, diagram in content.diagrams.items():
        reserve(path, diagram.where)
    for doc in nav.pages:
        reserve(output_path(doc.url), doc.rel_path)
        old = string_list(doc.meta.get("aliases", []))
        if doc.meta.get("url"):
            old = [doc.meta["url"], *old]
        for val in dict.fromkeys(old):
            route = local_route(val) + "/"
            if content.prefix and route.startswith(content.prefix + "/"):
                route = route[len(content.prefix):]
            if route != doc.url:
                target = output_path(route)
                reserve(target, doc.rel_path)
                aliases[target] = doc.url
    for key, src in used.items():
        for parent in Path(key).parents:
            if parent.as_posix() in used:
                raise ValueError(f"输出文件与目录重名 {parent}：{src}")
    return aliases


def redirect(target, canonical):
    link = html.escape(target, quote=True)
    canonical_tag = f'<link rel="canonical" href="{html.escape(canonical, quote=True)}">' if canonical else ""
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>文档已移动</title>
{canonical_tag}
<meta http-equiv="refresh" content="0; url={link}">
<script>location.replace({json.dumps(target)} + location.search + location.hash)</script>
</head><body><a href="{link}">查看新地址</a></body></html>
"""


def generate(content, nav, redirects, origin, dest):
    """Check and build share all rendering steps. Only build installs the results."""
    def emit(name, value):
        if dest:
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(value, encoding="utf-8")

    def canonical(url):
        return origin + content.prefix + url if origin else ""

    if dest:
        (dest / "assets").mkdir()
    render_diagrams(content.diagrams.values(), dest)
    versions = {}
    for name in UI_FILES:
        asset = (HERE / "assets" / name).read_text(encoding="utf-8")
        versions[Path(name).suffix[1:]] = hashlib.sha256(asset.encode()).hexdigest()[:16]
        emit("assets/" + name, asset)
    if dest:
        for name in sorted(content.attachments):
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(content.root / name, target)

    env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True,
                      undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    search, manifest = [], []
    for doc in content.docs.values():
        search.append(dict(title=doc.title, url=doc.url, section=doc.section_label,
                           status=doc.status, weight=doc.weight, guide=doc.guide_anchor,
                           type_label=doc.type_label, status_label=doc.status_label, tags=" ".join(doc.tags),
                           scope=f"{doc.software_scope} {doc.hardware_scope}".strip(),
                           description=doc.description, snippet=doc.plain[:120], text=doc.plain))
        manifest.append(dict(source_path=doc.rel_path, url=content.prefix + doc.url,
                             title=doc.title, type=doc.doc_type, status=doc.status, updated=doc.updated or None,
                             legacy_url=doc.meta.get("url") or None, tags=doc.tags,
                             software_scope=doc.software_scope or None, hardware_scope=doc.hardware_scope or None,
                             references=sorted(doc.outgoing), referenced_by=[ref.rel_path for ref in doc.backlinks]))
    payload = "window.KB_SEARCH_INDEX = " + json.dumps(search, ensure_ascii=False, separators=(",", ":")) + ";\n"
    versions["search"] = hashlib.sha256(payload.encode()).hexdigest()[:16]
    emit("assets/search-index.js", payload)
    common = dict(versions=versions, base_prefix=content.prefix, site_title=nav.title, preview=content.preview)
    home = env.get_template("home.html")
    template = env.get_template("doc.html")
    emit("index.html", home.render(**common, page_title=nav.title, doc=nav.home,
         home_groups=nav.groups(), nav_items=nav.top_items(nav.home), canonical_url=canonical("/"),
         description=nav.home.description if nav.home else ""))
    for doc in nav.pages:
        if doc is nav.home:
            continue
        page = template.render(**common, **nav.context(doc), doc=doc, page_title=doc.title,
                               description=doc.description, canonical_url=canonical(doc.url))
        emit(output_path(doc.url), page)
    for key, url in redirects.items():
        emit(key, redirect(content.prefix + url, canonical(url)))

    emit("kb-index.json", json.dumps({"documents": manifest}, ensure_ascii=False, indent=2) + "\n")


def validate_destination(src, out, mode):
    if out.is_symlink():
        raise ValueError(f"输出不能是符号链接 {out}")
    out = out.resolve()
    if (src.is_relative_to(out) or out.is_relative_to(src) or HERE.is_relative_to(out)
            or out.is_relative_to(HERE)):
        raise ValueError(f"输出目录与源目录或构建器重叠 {out}")
    if out.exists():
        if not out.is_dir():
            raise ValueError(f"输出目录被文件占用 {out}")
        marker = out / MARKER
        if any(out.iterdir()) and (not marker.is_file() or marker.is_symlink() or
                                  marker.read_text(encoding="utf-8") != mode):
            raise ValueError(f"拒绝覆盖非本工具生成的目录或混用预览与正式输出 {out}")
    return out


def install(out, src, mode, render, *, finalize=None):
    """Only replace a managed output. On rename failure restore the old tree."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".kb-stage-") as tmp:
        candidate = Path(tmp) / "site"
        candidate.mkdir()
        render(candidate)
        (candidate / MARKER).write_text(mode, encoding="utf-8")
        if finalize:
            finalize(candidate)
        validate_destination(src, out, mode)
        if not out.exists():
            candidate.rename(out)
            return
        # Keep the previous output outside the automatic stage cleanup during rollback.
        backup = Path(tempfile.mkdtemp(dir=out.parent, prefix=".kb-previous-"))
        try:
            out.rename(backup / "site")
            try:
                candidate.rename(out)
            except BaseException:
                (backup / "site").rename(out)
                raise
            shutil.rmtree(backup / "site")
        finally:
            if not (backup / "site").exists():
                backup.rmdir()


def run(args):
    src = args.src.resolve()
    if not src.is_dir():
        raise ValueError(f"找不到知识目录 {src}，请用 --src 指定")
    if args.legacy_preview and not args.preview:
        raise ValueError("--legacy-preview 只能配合 --preview 使用")
    mode = "preview" if args.preview else "public"
    out = args.out or src.parent / "build" / ("preview" if args.preview else "site")
    out = validate_destination(src, out, mode)
    prefix = local_route(args.base_prefix)
    origin = args.canonical_origin.rstrip("/")
    if origin:
        parts = urlsplit(origin)
        if parts.scheme not in {"https", "http"} or not parts.netloc or parts.path or parts.query or parts.fragment:
            raise ValueError("--canonical-origin 只接受站点来源，如 https://example.org")
    if args.legacy_preview:
        print("旧稿预览：已停用 HTML 图解和脚本。", file=sys.stderr)
    content = Content(src, prefix, args.preview, args.legacy_preview)
    content.load()
    nav = Navigation(content.docs)
    redirects = plan_outputs(nav, content)

    def render(dest):
        generate(content, nav, redirects, origin, dest)

    if args.command == "check":
        render(None)
        result = "检查通过"
    else:
        install(out, src, mode, render)
        result = f"已构建 {out}"
    print(f"{result} [{mode}] · {len(content.docs)} 份文档 · {len(content.attachments)} 个附件"
          f" · {sum(x.lower().endswith('.svg') for x in content.attachments)} 张本地 SVG"
          f" · {len(content.diagrams)} 张围栏 SVG"
          f" · {len(redirects)} 个旧址 · 跳过 {content.skipped} 份未发布文档")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Offline diagrams use local Chrome/Chromium (KB_CHROME) for Mermaid and "
        "Java with tools/plantuml/plantuml.jar (KB_PLANTUML_JAR) for PlantUML. "
        "See builder/DIAGRAMS.md for examples."))
    parser.add_argument("command", nargs="?", choices=["check", "build"], default="build")
    parser.add_argument("--src", type=Path, default=HERE.parent / "kb-source")
    parser.add_argument("--out", type=Path, help="Empty directory or output of a previous build of the same mode")
    parser.add_argument("--base-prefix", default="", help="e.g. /ethenslab")
    parser.add_argument("--canonical-origin", default="", help="e.g. https://example.org")
    parser.add_argument("--preview", action="store_true", help="Include drafts and unpublished notes for local use")
    parser.add_argument("--legacy-preview", action="store_true", help="Show legacy embeds as notices in preview")
    try:
        run(parser.parse_args(argv))
    except (ValueError, OSError, TemplateError) as exc:
        parser.exit(1, f"构建失败：{exc}\n")


if __name__ == "__main__":
    main()
