"""One directory tree for landing pages, breadcrumbs and bounded sidebars."""

from __future__ import annotations

from collections import defaultdict
import posixpath

from content import Doc, page_url

# Labels only apply when the folder does not have its own README.
LABELS = {
    "architecture": "总体架构", "domains": "功能域设计", "platform": "软硬件平台",
    "performance-stability": "性能与稳定性", "engineering": "研发工程",
    "project-management": "项目管理", "tools": "工具与自动化", "templates": "文档模板",
    "cases": "案例与经验", "standards": "标准与规范", "references": "参考资料",
    "platform/audio/aaos": "AAOS",
}
HOME_PREVIEW = 3
BRANCH_PREVIEW = 3
ACTIVE_WINDOW = 32


def generated_anchor(doc, base):
    """Do not steal an existing fragment when adding the generated listing."""
    anchor = base
    suffix = 0
    while anchor in doc.anchors:
        suffix += 1
        anchor = f"{base}-{suffix}"
    return anchor


class Navigation:
    def __init__(self, docs: dict[str, Doc]):
        self.children = defaultdict(list)
        self.hubs = {}
        self.count = defaultdict(int)
        self.positions = {}
        self.home = docs.get("README.md")
        self.title = self.home.title if self.home else "智能座舱工程知识库"
        for doc in docs.values():
            if doc.is_hub:
                self.hubs[posixpath.dirname(doc.rel_path)] = doc
        self.pages = list(docs.values())
        for doc in docs.values():
            directory = posixpath.dirname(doc.rel_path)
            if not doc.is_hub:
                self.children[directory].append(doc)
            while directory:
                if not doc.is_hub:
                    self.count[directory] += 1
                if directory not in self.hubs:
                    rel = directory + "/README.md"
                    title = LABELS.get(directory, posixpath.basename(directory))
                    # Navigation only. Keep the source and search indexes limited to real documents.
                    hub = Doc(rel, page_url(rel), title, True, {"weight": 999, "type": "自动目录"})
                    self.hubs[directory] = hub
                    self.pages.append(hub)
                directory = posixpath.dirname(directory)
        for path, hub in self.hubs.items():
            if path:
                self.children[posixpath.dirname(path)].append(hub)
        for siblings in self.children.values():
            siblings.sort(key=lambda item: item.sort_key)
            for i, doc in enumerate(siblings):
                self.positions[doc] = i
        # Only named series imply reading order. A series may span multiple folders.
        previous = {}
        for doc in sorted(self.pages, key=lambda item: item.sort_key):
            doc.prev_doc = doc.next_doc = None
            series = doc.meta.get("series")
            if doc.is_hub or doc.rel_path == "GLOSSARY.md" or not isinstance(series, str) or not series.strip():
                continue
            series = series.strip()
            if series in previous:
                doc.prev_doc = previous[series]
                doc.prev_doc.next_doc = doc
            previous[series] = doc
        # Keep long articles that double as a folder README accessible by fragment.
        for folder, topic in self.hubs.items():
            if folder and self.children[folder] and topic.toc:
                topic.guide_anchor = generated_anchor(topic, "kb-guide")
        self.roots = self.children[""]
        for doc in self.pages:
            section = self.hubs.get(doc.rel_path.split("/")[0])
            doc.section_label = section.title if section else self.title

    def top_items(self, doc):
        section = self.hubs.get(doc.rel_path.split("/")[0]) if doc else None
        return [dict(title=d.short_title, url=d.url, active=d is section)
                for d in self.roots if d.is_hub]

    def groups(self):
        def row(item):
            n = self.count[posixpath.dirname(item.rel_path)] if item.is_hub else 0
            return dict(title=item.short_title, url=item.url, summary=item.description,
                        meta=f"{n} 篇" if n else item.type_label)

        groups = []
        standalone = []
        for doc in self.roots:
            if not doc.is_hub:
                standalone.append(row(doc))
                continue
            directory = posixpath.dirname(doc.rel_path)
            children = self.children[directory]
            groups.append(dict(label=doc.title, url=doc.url, summary=doc.description,
                               total=self.count[directory], entry_count=len(children),
                               items=[row(d) for d in children[:HOME_PREVIEW]]))
        if standalone:
            groups.append(dict(label="独立文档", url="", summary="", total=len(standalone),
                               entry_count=len(standalone), items=standalone))
        return groups

    def context(self, doc):
        """Expand the current path, with a short preview of each sibling folder."""
        parts = doc.rel_path.split("/")[:-1]
        trail = [self.hubs["/".join(parts[:i])] for i in range(1, len(parts) + 1)]
        if not doc.is_hub:
            trail.append(doc)
        active = set(trail)

        def node(item, depth=0, preview=False):
            entry = dict(title=item.title, short_title=item.short_title, url=item.url,
                         is_current=item is doc, is_open=item in active, children=[], more=None)
            if preview or not item.is_hub:
                return entry
            rows = self.children[posixpath.dirname(item.rel_path)]
            opened = item in active
            limit = ACTIVE_WINDOW if opened else BRANCH_PREVIEW
            start = 0
            if len(rows) > limit:
                if opened and depth + 1 < len(trail):
                    center = self.positions[trail[depth + 1]]
                    start = min(max(0, center - limit // 2), len(rows) - limit)
                entry["more"] = dict(total=len(rows), anchor=generated_anchor(item, "kb-hub-children"),
                                     before=start > 0, after=start + limit < len(rows))
            entry["children"] = [node(child, depth + 1, preview=not opened)
                                 for child in rows[start:start + limit]]
            return entry

        return dict(
            nav_items=self.top_items(doc),
            sidebar_groups=[dict(label="", nodes=[node(item) for item in self.roots])],
            breadcrumbs=trail,
            main_anchor=generated_anchor(doc, "kb-main"),
            hub_anchor=generated_anchor(doc, "kb-hub-children"),
            hub_children=self.children[posixpath.dirname(doc.rel_path)] if doc.is_hub else [],
        )
