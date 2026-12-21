#!/usr/bin/env python3
"""只读核对 Markdown、两个站点（默认根路径）和可选的本机迁移清单。"""

import json
import posixpath
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "kb-source"
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "builder"))

from content import Content, public_body, read_source, string_list
from navigation import Navigation
from sync_diagrams import LOCAL_MANIFEST, MANIFEST, check_palette, has_shape, load_map, load_source


def read_json(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def equal_items(actual, expected, where):
    a, b = Counter(actual), Counter(expected)
    require(a == b, f"{where} 缺少 {list(b - a)[:5]}，多出 {list(a - b)[:5]}")


class Page(HTMLParser):
    def __init__(self, text, name):
        super().__init__()
        self.name, self.refresh = name, None
        self.links, self.images, self.ids = [], [], set()
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        require(tag not in {"iframe", "object", "embed", "canvas"}, f"{self.name} 含 {tag}")
        if "id" in a:
            self.ids.add(a["id"])
        if tag == "meta" and a.get("http-equiv", "").lower() == "refresh":
            self.refresh = a["content"]
        url = a.get("href") or a.get("src")
        if not url:
            return
        if tag == "img":
            require(url.startswith("/") and not url.startswith("//")
                    and urlsplit(url).path.lower().endswith((".png", ".svg")),
                    f"{self.name} 存在非本地静态插图 {url}")
            self.images.append(url)
        self.links.append(url)

    def paths(self, images=False):
        return {unquote(urlsplit(u).path).lstrip("/") for u in (self.images if images else self.links)
                if u.startswith("/")}


def local_indexes(content, public):
    # 公开副本只通过 README 和文章互链导航，私有稿件另有本机入口。
    edges = {name: set(doc.outgoing) for name, doc in content.docs.items()}
    count = 0
    for name, doc in content.docs.items():
        if not (doc.is_hub and doc.meta.get("local_index")):
            continue
        count += 1
        _, body, offset = read_source(SRC / name)
        before = public_body(body, doc.meta)
        index = body[len(before):]
        require(index.strip(), f"{name} 缺少目录索引")
        start = len(content.targets)
        for token in content.md.parse(index):
            for child in token.children or []:
                if child.type == "link_open":
                    where = f"{name}:{offset + before.count(chr(10)) + 1 + token.map[0]}"
                    content.link(doc, child.attrGet("href"), False, where)
        for _, target, anchor, where in content.targets[start:]:
            other = content.docs.get(target)
            require(other and (not anchor or anchor in other.anchors), f"{where} 无效目录链接 {target}#{anchor}")
            edges[name].add(target)
    seen, queue = set(), ["README.md"]
    while queue:
        name = queue.pop()
        if name not in seen:
            seen.add(name)
            queue.extend(edges[name] - seen)
    equal_items(seen, public.keys(), "从公开 README 可达的文档")

    private = edges.keys() - public.keys()
    drafts = SRC / "inbox/drafts.md"
    if private or drafts.exists():
        require(drafts.is_file() and not drafts.is_symlink(), "缺少有效的本地草稿目录 inbox/drafts.md")
        links = []
        for token in content.md.parse(drafts.read_text(encoding="utf-8")):
            for child in token.children or []:
                if child.type == "link_open":
                    href = child.attrGet("href")
                    links.append(posixpath.normpath(posixpath.join("inbox", unquote(href))))
        equal_items(links, private, "本地草稿目录 inbox/drafts.md")
    return count


def migration(docs, bodies):
    rows = read_json("migration/MAPPING.json")
    equal_items(((r["kind"], r["draft"]) for r in rows),
                {("article", False): 148, ("article", True): 30, ("index", False): 5}, "迁移清单")
    names = {r["original"].removeprefix("content/"): r["target"].removeprefix("kb-source/") for r in rows}
    require(len(names) == len(set(names.values())) == len(rows), "迁移清单中的文档重复")
    # Keep the original migration inventory intact. Every retirement must be
    # explicit, correspond to a migrated file and be absent from the site.
    ledger = ROOT / "migration/RETIRED.json"
    retired = read_json(ledger) if ledger.is_file() else []
    require(isinstance(retired, list) and len(set(retired)) == len(retired)
            and set(retired) <= names.keys(), "已移除文档清单重复或不属于迁移基线")
    for old in retired:
        require(names[old] not in docs and not (SRC / names[old]).exists(),
                f"已移除文档仍在源目录中 {names[old]}")
    rows = [r for r in rows if r["original"].removeprefix("content/") not in retired]
    for row in rows:
        name = row["target"].removeprefix("kb-source/")
        doc = docs[name]
        require((doc.status == "draft") == row["draft"] and (row["draft"] or doc.meta.get("publish")),
                f"{name} 迁移可见性不符")
        require(doc.url == row["new_url"] and doc.meta.get("url") == row["url"], f"{name} 迁移路径不符")
        equal_items(string_list(doc.meta.get("aliases", [])), row["aliases"], f"{name} 旧址别名")

    figures = defaultdict(Counter)
    html, media = read_json("migration/HTML.json"), read_json("migration/MEDIA.json")
    html = [r for r in html if r.get("doc") not in retired]
    media = [r for r in media if r.get("doc") not in retired]
    mapped = read_json(MANIFEST)
    if (ROOT / LOCAL_MANIFEST).is_file():
        mapped.extend(read_json(LOCAL_MANIFEST))
    for row in html + media + mapped:
        if "doc" not in row:
            continue  # 新增图源只需 source 和 image。
        name = names[row["doc"]]
        image = (row.get("image") or row["target"]).removeprefix("kb-source/")
        inline = row.get("original") == "embedded svg"
        require(image in bodies[name].paths("source" in row or inline), f"{name} 缺少 {image}")
        if "line" in row:
            figures[row["doc"]][Path(row["source"]).parts[1]] += 1
        if inline:
            figures[row["doc"]]["inline"] += 1
    for row in rows:
        old = row["original"].removeprefix("content/")
        equal_items(figures[old], row.get("figures", {}), f"{old} 图块数")
    print(f"迁移通过 · 保留 {len(rows)} 份 · 已移除 {len(retired)} 份 · HTML 转图 {len(html)} 条 · 媒体 {len(media)} 条")


def diagrams(attachments, public_assets):
    targets = load_map()
    public = load_map(public_only=True)
    for image, source in targets.items():
        name = image.relative_to(SRC).as_posix()
        require(name in attachments, f"图源无对应文档引用 {source}")
        require((image in public) == (name in public_assets), f"图源清单与文档公开范围不符 {source}")
        item = load_source(source)
        svg = ET.parse(image).getroot()  # Content.load 已检查 SVG 的脚本和外部依赖。
        require(has_shape(svg), f"{image} 无有效图形")
        if item.kind == "PlantUML":
            check_palette(svg, item)
    print(f"图源通过 · {len(set(targets.values()))} 个图源 · {len(targets)} 张关联 SVG")


def output(url):
    path = unquote(urlsplit(url).path).lstrip("/")
    return path + "index.html" if not path or path.endswith("/") else path


def site(mode, docs, bodies):
    root = ROOT / "build" / mode
    require((root / ".kb-output").read_text().strip() == ("public" if mode == "site" else mode),
            f"{root} 构建模式错误")
    index = read_json(root / "kb-index.json")["documents"]
    equal_items((r["source_path"] for r in index), docs.keys(), f"{mode} 文档索引")
    for row in index:
        doc = docs[row["source_path"]]
        require(row["url"] == doc.url and row["status"] == doc.status, f"{mode} 索引异常 {doc.rel_path}")
        equal_items(row["references"], doc.outgoing, f"{mode} 引用 {doc.rel_path}")
    js = (root / "assets/search-index.js").read_text(encoding="utf-8")
    search = json.loads(js.partition("=")[2].strip().removesuffix(";"))
    equal_items((r["url"] for r in search), (doc.url for doc in docs.values()), f"{mode} 搜索索引")

    pages, redirects, assets = {}, {}, set()
    for doc in Navigation(docs).pages:
        name = doc.rel_path
        path = output(doc.url)
        page = pages[path] = Page((root / path).read_text(encoding="utf-8"), path)
        if name not in docs:
            # A generated directory has links to check, but no Markdown body.
            require(doc.is_hub and not page.images, f"{mode} 自动目录异常 {name}")
            continue
        equal_items(page.images, bodies[name].images, f"{mode} 插图 {name}")
        missing = Counter(bodies[name].links) - Counter(page.links)
        require(not missing, f"{mode} {name} 缺少正文链接 {list(missing)[:5]}")
        assets.update(p for p in bodies[name].paths() if p and not p.endswith("/"))
        for old in [doc.meta.get("url"), *string_list(doc.meta.get("aliases", []))]:
            if old and (key := output(old.rstrip("/") + "/")) != path:
                redirects[key] = doc.url
    for key, url in redirects.items():
        page = Page((root / key).read_text(encoding="utf-8"), key)
        require(page.refresh == f"0; url={url}" and url in page.links, f"{mode} 旧址 {key} 未指向 {url}")
    expected = {".kb-output", "kb-index.json", "assets/search-index.js", "assets/kb.js", "assets/kb.css"}
    expected.update(pages, redirects, assets)
    equal_items((p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()), expected, f"{mode} 站点文件")
    for asset in assets:
        require((root / asset).read_bytes() == (SRC / asset).read_bytes(), f"{mode} 附件内容不符 {asset}")
    for path, page in pages.items():
        for link in page.links:
            url = urlsplit(urljoin("/" + path, link))
            if url.scheme or url.netloc:
                continue
            key = output(url.path)
            require(key in expected, f"{mode} {path} 断链 {link}")
            if url.fragment and key in pages:
                require(unquote(url.fragment) in pages[key].ids, f"{mode} {path} 无效锚点 {link}")
    print(f"{mode} 通过 · {len(pages)} 页 · {len(redirects)} 个旧址及别名 · {len(assets)} 个附件")


def main():
    content = Content(SRC, "", preview=True, legacy=False)
    content.load()
    require(not content.diagrams, "请将正文图块移至 design 并引用静态插图")
    docs = content.docs
    require(all(not {"inbox", "agents.md"}.intersection(name.casefold().split("/")) for name in docs),
            "收件箱或协作指令混入文档")
    bodies = {name: Page(doc.html_body, name) for name, doc in docs.items()}
    if (ROOT / "migration").exists():
        migration(docs, bodies)
    else:
        print("未发现本机迁移台账，跳过历史迁移核对。")
    public = {name: d for name, d in docs.items() if d.meta.get("publish") is True and d.status != "draft"}
    diagrams(content.attachments, {path for name in public for path in bodies[name].paths()})
    print(f"本地导航通过 · {local_indexes(content, public)} 个目录索引 · {len(public)} 份公开文档 · "
          f"{len(docs) - len(public)} 份本机文档")
    site("site", public, bodies)
    site("preview", docs, bodies)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError, ET.ParseError) as error:
        sys.exit(f"审计失败：{error}")
