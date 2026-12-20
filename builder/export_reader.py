#!/usr/bin/env python3
"""Export the public Markdown and referenced files for offline reading."""

from __future__ import annotations

import argparse
import posixpath
import re
import shutil
from pathlib import Path
from urllib.parse import quote

import yaml

from content import Content, inline_text, public_body, read_source, string_list
from diagrams import Diagram, render_diagrams
from kb_build import install, validate_destination
from navigation import Navigation

SOURCE = Path(__file__).resolve().parents[1] / "kb-source"
MODE = "reader"


def load_public(root, *, keep_indexes=False):
    content = Content(root, "", preview=False, legacy=False, keep_indexes=keep_indexes)
    content.load()
    return content, Navigation(content.docs)


def index_entries(nav, docs, directory):
    """Skip synthetic web pages. Promote their public descendants to this list."""
    for page in nav.children[directory]:
        if page.rel_path in docs:
            yield page
        elif page.is_hub:
            yield from index_entries(nav, docs, posixpath.dirname(page.rel_path))


def label(text):
    return re.sub(r"([\\\[\]*_<>~&\x60])", r"\\\1", " ".join(text.split()))


def replace_fences(content, doc, body, offset):
    """Edit only diagram token ranges. Keep list and blockquote prefixes intact."""
    lines = body.split("\n")
    tokens = content.md.parse(body)
    heading = doc.title
    edits = []
    for i, token in enumerate(tokens):
        if token.type == "heading_open":
            heading = inline_text(tokens[i + 1]) or doc.title
        if token.type != "fence":
            continue
        start, end = token.map
        where = f"{doc.rel_path}:{offset + start + 1}"
        diagram = Diagram.from_fence(token.info, token.content, where)
        if not diagram:
            continue
        if diagram.path not in content.diagrams:
            raise ValueError(f"导出时图源已变化，请重新导出 {where}")
        url = posixpath.relpath(diagram.path, posixpath.dirname(doc.rel_path) or ".")
        prefix = lines[start].partition(token.markup)[0]
        image = f"{prefix}![{label(heading)} · {diagram.kind} 图]({url})"
        if not token.level:
            if start and lines[start - 1].strip():
                image = "\n" + image
            if end < len(lines) and lines[end].strip():
                image += "\n"
        edits.append((start, end, image))
    for start, end, image in reversed(edits):
        lines[start:end] = [image]
    return "\n".join(lines)


def markdown(doc, content, nav):
    directory = posixpath.dirname(doc.rel_path)
    meta, body, offset = read_source(content.root / doc.rel_path)
    if meta != doc.meta:
        raise ValueError(f"导出时文档头已变化，请重新导出 {doc.rel_path}")
    if doc.is_hub:
        body = public_body(body, meta)
    if content.diagrams:
        body = replace_fences(content, doc, body, offset)
    if meta.get("local_index") and doc.is_hub:
        rows = []
        for child in index_entries(nav, content.docs, directory):
            target = quote(posixpath.relpath(child.rel_path, directory or "."))
            rows.append(f"- [{label(child.title)}]({target})")
        if rows:
            body = body.rstrip("\n") + "\n\n## 目录索引\n\n" + "\n".join(rows) + "\n"
        else:
            meta.pop("local_index")
    if "attachments" in meta:
        allowed = string_list(meta.pop("attachments"))
        used = [name for name in allowed if posixpath.normpath(
            posixpath.join(directory, name)) in content.attachments]
        if used:
            meta["attachments"] = used
    header = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False, width=256)
    return "---\n" + header + "---\n" + body


def export_reader(source: Path):
    src = source.resolve()
    if not src.is_dir():
        raise ValueError(f"找不到知识目录 {src}")
    dest = src.parent / "build" / "reader"
    if dest.resolve() != dest:
        raise ValueError(f"导出目录不能经过符号链接 {dest}")
    validate_destination(src, dest, MODE)
    content, nav = load_public(src)
    attachments = set(content.attachments)
    reserved = {rel.casefold() for rel in attachments}
    for rel in content.diagrams:
        if rel.casefold() in reserved:
            raise ValueError(f"生成的图表与已有附件重名 {rel}")
        attachments.add(rel)
        reserved.add(rel.casefold())

    def stage(candidate):
        for rel, doc in content.docs.items():
            target = candidate / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(markdown(doc, content, nav), encoding="utf-8")
        for rel in sorted(content.attachments):
            target = candidate / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / rel, target)
        render_diagrams(content.diagrams.values(), candidate)

        # Re-parse the actual result, including the new links in each README.
        checked, tree = load_public(candidate, keep_indexes=True)
        if (checked.skipped or checked.diagrams or checked.docs.keys() != content.docs.keys()
                or checked.attachments != attachments
                or tree.hubs.keys() != nav.hubs.keys()):
            raise ValueError("阅读版的文档、附件或目录与公开清单不一致")
        for directory, guide in nav.hubs.items():
            if not guide.meta.get("local_index"):
                continue
            expected = {item.rel_path for item in index_entries(nav, content.docs, directory)}
            if not expected.issubset(checked.docs[guide.rel_path].outgoing):
                raise ValueError(f"公开目录无法访问全部子项 {guide.rel_path}")

    install(dest, src, MODE, stage)
    print(f"已导出 {dest} · {len(content.docs)} 份文档 · {len(attachments)} 个附件")
    return dest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, default=SOURCE, help="知识目录，输出至同级的 build/reader/")
    try:
        export_reader(parser.parse_args(argv).src)
    except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
        parser.exit(1, f"导出失败：{exc}\n")


if __name__ == "__main__":
    main()
