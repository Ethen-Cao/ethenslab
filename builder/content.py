"""Read Markdown documents and resolve their references in source coordinates."""

from __future__ import annotations

import datetime as dt
import html
import posixpath
import re
import tomllib
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlsplit

import yaml
from markdown_it import MarkdownIt
from markdown_it.token import Token

from diagrams import Diagram, read_svg

STATUS = {"reviewed": "已审阅", "draft": "草稿", "deprecated": "已废弃", "unreviewed": "未审阅"}
TYPES = {"topic-guide": "专题导读", "platform-mechanism": "平台机制",
         "platform-realization": "平台实现", "reference-design": "参考设计",
         "template": "工程模板", "glossary": "术语表", "article": "工程文档"}
TYPES.update({"architecture": "系统架构", "case-study": "实践案例", "diagnostics": "诊断方法",
              "engineering-method": "工程方法", "project-management": "项目管理", "requirements": "需求说明",
              "research": "技术调研", "standard": "规范解读", "tool-guide": "工具指南"})
CALLOUTS = {"NOTE": ("note", "说明"), "TIP": ("note", "提示"),
            "IMPORTANT": ("decision", "关键约束"), "DECISION": ("decision", "设计决策"),
            "WARNING": ("warning", "警告"), "CAUTION": ("warning", "注意"),
            "PENDING": ("pending", "待确认")}
IMAGES = {".png", ".svg"}


def page_url(rel: str) -> str:
    if rel == "GLOSSARY.md":
        return "/glossary/"
    slug = posixpath.dirname(rel) if posixpath.basename(rel) == "README.md" else rel[:-3]
    return "/" + quote(slug) + "/" if slug else "/"


def excluded(path: str) -> bool:
    return any(part.startswith(".") or part.casefold() in {"inbox", "agents.md"}
               for part in path.split("/"))


def read_source(path: Path):
    return parse_source(path.read_text(encoding="utf-8-sig"))


def is_public(meta):
    return meta.get("publish") is True and not meta.get("draft") and meta.get("status") != "draft"


def parse_source(text):
    first, _, rest = text.partition("\n")
    if first not in {"---", "+++"}:
        return {}, text, 0
    end = re.search(r"(?m)^" + re.escape(first) + r"[ \t]*(?:\n|$)", rest)
    if not end:
        raise ValueError("文档头缺少结束标记")
    load = yaml.safe_load if first == "---" else tomllib.loads
    meta = load(rest[:end.start()])
    if meta is not None and not isinstance(meta, dict):
        raise ValueError("文档头应为键值对")
    return meta or {}, rest[end.end():], rest[:end.end()].count("\n") + 1


def string_list(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(x, str) for x in value):
        return value
    raise ValueError("应使用字符串或字符串列表")


@dataclass(eq=False)
class Doc:
    rel_path: str
    url: str
    title: str
    is_hub: bool
    meta: dict = field(default_factory=dict)
    title_anchor: str = ""
    html_body: str = ""
    plain: str = ""
    guide_anchor: str = ""
    has_intro: bool = False
    toc: list = field(default_factory=list)
    anchors: set = field(default_factory=set)
    outgoing: set = field(default_factory=set)
    backlinks: list = field(default_factory=list)
    prev_doc: Doc | None = None
    next_doc: Doc | None = None

    def __post_init__(self):
        m = self.meta
        self.description = str(m.get("description") or "")
        self.short_title = str(m.get("short_title") or self.title)
        self.doc_type = str(m.get("type") or ("topic-guide" if self.is_hub else "article"))
        self.type_label = TYPES.get(self.doc_type, self.doc_type)
        self.status = "draft" if m.get("draft") else str(m.get("status", "unreviewed"))
        self.status_label = STATUS[self.status]
        self.weight = int(m.get("weight", 999))
        self.tags = string_list(m.get("tags", []))
        date = m.get("updated") or m.get("source_verified") or m.get("date") or ""
        self.updated = date.strftime("%Y-%m-%d") if isinstance(date, dt.date) else str(date)[:10]
        scope = m.get("scope") or {}
        if not isinstance(scope, dict):
            raise ValueError("scope 应为键值对")
        self.software_scope = str(scope.get("software") or m.get("source_baseline") or "")
        self.hardware_scope = str(scope.get("hardware") or m.get("hardware_scope") or "")

    @property
    def sort_key(self):
        return self.weight, self.rel_path


def inline_text(token):
    return "".join(c.content for c in token.children or ()
                   if c.type in {"text", "code_inline", "image"}).strip()


def public_body(body, meta):
    """Strip the generated, private README listing. Never guess its boundaries."""
    tokens = MarkdownIt("commonmark").parse(body)
    starts = [i for i, tok in enumerate(tokens) if tok.type == "heading_open" and
              tok.level == 0 and tok.tag == "h2" and inline_text(tokens[i+1]) == "目录索引"]
    if not meta.get("local_index"):
        if starts:
            raise ValueError("导读的「目录索引」为保留标题，请声明 local_index: true 或更改标题")
        return body
    if len(starts) != 1:
        raise ValueError("local_index 要求唯一且位于文末的二级标题「目录索引」")
    start = starts[0]
    tail = tokens[start + 3:]
    # Only discard one flat, generated list. Do not silently drop later prose.
    if (not tail or tail[0].type not in {"bullet_list_open", "ordered_list_open"} or
            tail[-1].tag != tail[0].tag or (len(tail)-2) % 5 or len(tail) < 7):
        raise ValueError("local_index 的目录索引后只允许一份文档链接列表")
    for i in range(1, len(tail)-1, 5):
        group = tail[i:i+5]
        if [x.type for x in group] != ["list_item_open", "paragraph_open", "inline",
                                      "paragraph_close", "list_item_close"]:
            raise ValueError("local_index 目录索引中含额外正文或小节，请移至索引之前")
        parts = group[2].children or []
        if parts and parts[-1].type == "text" and parts[-1].content.strip() == "（草稿）":
            parts = parts[:-1]
        if (not parts or parts[0].type != "link_open" or parts[-1].type != "link_close" or
                sum(x.type == "link_open" for x in parts) != 1 or
                any(x.type in {"softbreak", "hardbreak", "html_inline", "image"} for x in parts)):
            raise ValueError("local_index 每行只允许一个文档链接及可选的草稿标记")
    return "".join(body.splitlines(keepends=True)[:tokens[start].map[0]])


def static_html(token, legacy):
    """Keep harmless typography. Never pass scripts or embedded documents through."""
    raw = token.content.strip()
    if re.fullmatch(r"</?(?:br|sub|sup|kbd|mark|strong|em|small)\s*/?>", raw, re.I):
        return raw
    if raw.startswith("<!--") and raw.endswith("-->") and "-->" not in raw[:-3]:
        return ""
    if legacy:
        caption = re.search(r"<figcaption\b[^>]*>(.*?)</figcaption>", raw, re.S | re.I)
        if caption:
            text = html.escape(html.unescape(re.sub(r"<[^>]+>", "", caption[1])))
            return f'<p class="callout">待转换为静态图片 · {text}</p>'
        if re.search(r"<(?:iframe|svg|img|figure)\b", raw, re.I):
            return '<p class="callout">此图待转换为 PNG 或 SVG</p>'
        if re.match(r"</?(?:script|style|div)\b", raw, re.I):
            return ""
        return html.escape(raw)
    raise ValueError("请使用 Markdown 正文和本地 PNG/SVG，不能嵌入原始 HTML")


def headings(doc, tokens):
    """Allocate unique headings, retaining explicit IDs in imported Markdown."""
    for i, token in enumerate(tokens):
        if token.type != "heading_open":
            continue
        inline = tokens[i + 1]
        name = inline_text(inline)
        explicit = re.search(r"\s*\{#([\w.-]+)\}$", name)
        if explicit:
            anchor = explicit[1]
            name = name[:explicit.start()].strip()
            tail = inline.children[-1]
            tail.content = re.sub(r"\s*\{#[\w.-]+\}$", "", tail.content)
        else:
            # VS Code keeps each space, including both spaces around a slash.
            anchor = "".join("-" if ch.isspace() else ch for ch in name.lower()
                             if ch.isspace() or ch in "-_" or ch.isdecimal()
                             or unicodedata.category(ch)[0] in {"L", "M"}) or "section"
        if anchor in {"kb-search-dialog", "kb-search-title", "kb-search-input", "kb-search-results",
                      "kb-theme-toggle", "kb-figure-dialog", "kb-figure-title", "kb-figure-body"}:
            if explicit:
                raise ValueError(f"标题锚点与页面控件重名 #{anchor}")
            anchor = "section-" + anchor
        base = anchor
        n = 1
        while anchor in doc.anchors:
            if explicit:
                raise ValueError(f"重复标题锚点 #{anchor}")
            anchor = f"{base}-{n}"
            n += 1
        doc.anchors.add(anchor)
        token.attrSet("id", anchor)
        if (i == 0 and token.tag == "h1" and name == doc.title and
                all(child.type == "text" for child in inline.children or [])):
            # The page template renders this heading. Keep the fragment target.
            doc.title_anchor = anchor
            token.hidden = tokens[i + 2].hidden = True
            inline.children = []
        if token.tag in ("h2", "h3"):
            items = doc.toc[-1]["children"] if token.tag == "h3" and doc.toc else doc.toc
            items.append({"name": name, "id": anchor, "children": []})


class Content:
    def __init__(self, root: Path, prefix: str, preview: bool, legacy: bool, *, keep_indexes=False):
        self.keep_indexes = keep_indexes
        self.root, self.prefix = root, prefix
        self.preview, self.legacy = preview, legacy
        self.docs = {}
        self.attachments = set()
        self.diagrams = {}
        self.targets = []
        self.errors = []
        self.skipped = 0
        self.md = MarkdownIt("commonmark").enable(["table", "strikethrough"])
        self.md.renderer.rules["table_open"] = lambda *_: '<div class="table-wrapper" tabindex="0"><table>\n'
        self.md.renderer.rules["table_close"] = lambda *_: '</table></div>\n'

    def load(self, *, check_format=False):
        for path in sorted(self.root.rglob("*.md")):
            rel = path.relative_to(self.root).as_posix()
            if excluded(rel):
                continue
            try:
                if path.is_symlink():
                    raise ValueError("文档不能是符号链接")
                meta, body, offset = read_source(path)
                for key in ("draft", "publish", "local_index"):
                    if key in meta and not isinstance(meta[key], bool):
                        raise ValueError(f"{key} 必须为 true 或 false")
                status = meta.get("status", "unreviewed")
                if not isinstance(status, str) or status not in STATUS:
                    raise ValueError(f"未知评审状态 {status}")
                if not self.preview and not is_public(meta):
                    self.skipped += 1
                    continue
                if "url" in meta and (not isinstance(meta["url"], str) or not meta["url"].strip()):
                    raise ValueError("url 应为非空站内地址")
                hub = path.name == "README.md"
                # Generate site navigation from the documents selected for this mode.
                if not hub and "local_index" in meta:
                    raise ValueError("local_index 只用于 README.md")
                if hub:
                    intro = public_body(body, meta)
                    if not self.keep_indexes:
                        body = intro
                tokens = self.md.parse(body)
                title = inline_text(tokens[1]) if tokens and tokens[0].tag == "h1" else ""
                if check_format:
                    levels = [int(t.tag[1:]) for t in tokens if t.type == "heading_open"]
                    if not title or title != meta.get("title") or levels.count(1) != 1:
                        raise ValueError("正文须以与文档头 title 一致的唯一一级标题开头")
                    if any(b > a + 1 for a, b in zip(levels, levels[1:])):
                        raise ValueError("标题层级不能跳级")
                fallback = "智能座舱工程知识库" if rel == "README.md" else path.parent.name if hub else path.stem
                title = str(meta.get("title") or title or fallback)
                doc = Doc(rel, page_url(rel), title, hub, meta)
                self.docs[rel] = doc
                headings(doc, tokens)
                self.render(doc, tokens, offset)
            except (ValueError, TypeError, OverflowError, OSError, yaml.YAMLError) as exc:
                self.errors.append(f"{rel}: {exc}")
        for source, target, anchor, where in self.targets:
            other = self.docs.get(target)
            if not other:
                self.errors.append(f"{where}: 目标缺失或未收录 {target}")
            elif anchor and anchor not in other.anchors:
                self.errors.append(f"{where}: 无效锚点 {target}#{anchor}")
            elif other != source:
                source.outgoing.add(target)
        for doc in self.docs.values():
            for rel in doc.outgoing:
                self.docs[rel].backlinks.append(doc)
        for doc in self.docs.values():
            doc.backlinks.sort(key=lambda item: item.sort_key)
        if self.errors:
            raise ValueError("\n".join(self.errors))
        if not self.docs:
            raise ValueError("没有可构建的文档。公开构建需 publish: true，查看草稿请用 --preview")

    def link(self, doc, url, image, where):
        parts = urlsplit(url)
        if parts.scheme or parts.netloc:
            if image or parts.scheme not in {"http", "https", "mailto", "tel"}:
                raise ValueError(f"禁止外部图片或不支持的协议 {url}")
            return url
        path = unquote(parts.path)
        if "\\" in path or path.startswith("/") or "\x00" in path:
            raise ValueError(f"请使用相对路径 {url}")
        rel = posixpath.normpath(posixpath.join(posixpath.dirname(doc.rel_path), path)) if path else doc.rel_path
        if excluded(rel):
            raise ValueError(f"不能引用知识库以外或排除的文件 {url}")
        suffix = PurePosixPath(rel).suffix.lower()
        if suffix in {".html", ".htm"}:
            if self.legacy and not image:
                return None
            raise ValueError(f"请将 HTML 图解替换为 PNG/SVG {url}")
        if image and suffix not in IMAGES:
            raise ValueError(f"图片必须为本地 PNG/SVG {url}")
        if suffix == ".md":
            self.targets.append((doc, rel, unquote(parts.fragment), where))
            if not path:
                return url
            return parts._replace(path=self.prefix + page_url(rel)).geturl()
        if suffix not in IMAGES:
            if suffix not in {".txt", ".json", ".pdf", ".csv", ".zip", ".drawio", ".c", ".patch"}:
                raise ValueError(f"不支持的附件类型 {rel}")
            declared = {posixpath.normpath(name) for name in string_list(doc.meta.get("attachments", []))}
            if not self.legacy and posixpath.normpath(path) not in declared:
                raise ValueError(f"下载文件需在 attachments 声明 {path}")
        if rel not in self.attachments:
            asset = self.root / rel
            if not asset.is_file() or asset.resolve() != asset:
                raise ValueError(f"附件或图片不存在，或使用了符号链接 {rel}")
            if suffix == ".svg":
                read_svg(asset)
            if suffix == ".png":
                with asset.open("rb") as handle:
                    if handle.read(8) != b"\x89PNG\r\n\x1a\n":
                        raise ValueError(f"无效的 PNG 文件 {rel}")
            self.attachments.add(rel)
        return parts._replace(path=f"{self.prefix}/{quote(rel)}").geturl()

    def render(self, doc, tokens, offset):
        text = []
        heading = doc.title
        figures = 0
        for i, token in enumerate(tokens):
            line = offset + (token.map[0] if token.map else 0) + 1
            if token.type == "heading_open":
                heading = inline_text(tokens[i + 1]) or doc.title
            if token.type == "fence":
                diagram = Diagram.from_fence(token.info, token.content, f"{doc.rel_path}:{line}", self.legacy)
                if diagram:
                    self.diagrams.setdefault(diagram.path, diagram)
                    # Only this generated HTML bypasses the raw Markdown HTML filter.
                    token.type = "html_block"
                    figures += 1
                    caption = f"图 {figures}　{heading}"
                    token.content = diagram.image(self.prefix, caption).replace(
                        "</figure>", f"<figcaption>{html.escape(caption)}</figcaption></figure>")
                    continue
            if token.type == "blockquote_open" and i + 2 < len(tokens):
                inline = tokens[i + 2]
                if inline.type == "inline" and inline.children:
                    first = inline.children[0]
                    match = re.match(r"^\[!([A-Z]+)\](?:\s+|$)", first.content) if first.type == "text" else None
                    if match and (kind := CALLOUTS.get(match[1])):
                        token.attrSet("class", "callout callout-" + kind[0])
                        tail = first.content[match.end():]
                        first.content = kind[1] + (" " + tail if tail else "")
            if token.type in {"fence", "code_block"}:
                text.append(token.content)
            legacy_link = False
            for child in token.children if token.type == "inline" else [token]:
                where = f"{doc.rel_path}:{line}"
                try:
                    if child.type in {"softbreak", "hardbreak"}:
                        line += 1
                    elif child.type in {"html_inline", "html_block"}:
                        child.content = static_html(child, self.legacy)
                    elif child.type in {"image", "link_open"}:
                        image = child.type == "image"
                        key = "src" if image else "href"
                        url = child.attrGet(key)
                        result = self.link(doc, url, image, where)
                        if result is None:
                            legacy_link = True
                            child.tag, child.attrs = "span", {"class": "legacy-link"}
                        else:
                            child.attrSet(key, result)
                    elif child.type == "link_close" and legacy_link:
                        child.tag = "span"
                        legacy_link = False
                    if child.type in {"text", "code_inline", "image"}:
                        text.append(child.content)
                except (ValueError, OSError, ET.ParseError) as exc:
                    self.errors.append(f"{where}: {exc}")
            # Only a standalone, unlinked diagram gets a block-level caption.
            if (token.type == "inline" and len(token.children or []) == 1 and
                    token.children[0].type == "image" and i and
                    tokens[i-1].type == "paragraph_open" and not tokens[i-1].hidden and
                    urlsplit(token.children[0].attrGet("src") or "").path.lower().endswith(".svg")):
                figures += 1
                tokens[i-1].tag = tokens[i+1].tag = "figure"
                label = inline_text(token) or heading
                caption = f"图 {figures}　{html.escape(label)}"
                token.children.append(Token("html_inline", "", 0, content=f"<figcaption>{caption}</figcaption>"))
        # Resolve all Markdown links before omitting the local introduction.
        # The source graph and article backlinks must survive presentation changes.
        if doc.is_hub and doc.rel_path != "README.md" and doc.meta.get("local_index") and not self.keep_indexes:
            first = 3 if doc.title_anchor else 0
            if (doc.description and len(tokens) > first + 1 and tokens[first].type == "paragraph_open"
                    and inline_text(tokens[first + 1]) == doc.description):
                doc.has_intro = True
                del tokens[first:first+3]
                if not doc.toc and all(t.type in {"paragraph_open", "paragraph_close", "inline"}
                                       for t in tokens[first:]):
                    # Summary-only directory pages are represented by the listing.
                    del tokens[first:]
                    text = []
        doc.plain = " ".join(" ".join(text).split())
        doc.html_body = self.md.renderer.render(tokens, self.md.options, {})
