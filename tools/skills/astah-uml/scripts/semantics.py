"""Model invariants shared by selection, export and comparison. No canvas layout here."""

import re

from layout import NODE_DOMAINS, coords, inside

EXTENSIONS = {"link", "load", "register", "call", "callback", "create", "read"}
HOSTS = NODE_DOMAINS | {"process", "thread"}
DOMAIN_TYPES = HOSTS | {"component", "layer"}
SYMBOLS = {"node", "component", "artifact", "interface", "part"}
LEVELS = {"实测": {"已证实"}, "推测": {"强推断", "待确认"}}

# A diagnostic for common contradictory arrow captions. A missing timestamp or log
# line is not conclusive evidence. Explicit statuses always belong on notes.
ABSENT_SEND = re.compile(
    r"未(?:见|观察到|发现|记录到).{0,16}?(?:发出|发送|补发)|"
    r"(?:未(?:再|补|能)?|没有)(?:发送|补发|发出)(?!消息数|队列|列表|记录数)|未补发"
)
UNSENT_EVENT = re.compile(
    r"\b(?:not\s+(?:sent|transmitted)|no\s+(?:message|request|reply)\s+(?:was\s+)?sent|"
    r"send\s+not\s+observed)\b[.!]?\s*$",
    re.IGNORECASE,
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def string(value):
    return isinstance(value, str) and bool(value.strip())


def check_conformance(d, components):
    """Enforce a small, explicit UML subset. No inference from natural-language labels."""
    level = d.setdefault("conformance", "engineering")
    require(level in ("strict", "engineering"), "conformance 应为 strict 或 engineering")
    if "frame" in d:
        require(string(d["frame"]) and len(d["frame"].splitlines()) == 1 and d["frame"] == d["frame"].strip(),
                "frame 需为单行模型元素名")
    if "frameKind" in d:
        require(d["frameKind"] in ("class", "cmp"), "组合结构图 frameKind 应为 class 或 cmp")
    if level == "engineering":
        return
    require(d["mode"] == "standard", "strict 只允许 standard 模式")
    require("frame" in d, "strict 需要显式英文 frame")
    for i, domain in enumerate(d.get("domains", [])):
        require(domain.get("type") not in ("vm", "process", "thread", "layer"),
                f"domains[{i}] 使用了 strict 不支持的工程边界")
    for i, link in enumerate(d["links"]):
        if d["type"] == "sequence" and link.get("kind") != "注记":
            require("messageType" in link, f"links[{i}] 需要明确 messageType")
        if link.get("relation") in ("assembly", "delegation"):
            interface = d["ports"][link["srcPort"]]["interface"]
            require(link["label"] == interface, f"links[{i}].label 须与连接器的接口名称一致")
        require(link.get("relation") not in EXTENSIONS | {"dataFlow"},
                f"links[{i}].relation 是工程扩展，strict 不支持")
    if d["type"] == "sequence":
        names = [v[0] for v in components.values()]
        require(len(set(names)) == len(names), "strict 生命线名称重复，请填写可区分的 roles")


def finding_index(rows):
    require(isinstance(rows, list), "findings 必须为数组")
    result = {}
    for row in rows:
        require(
            isinstance(row, dict) and string(row.get("id")) and string(row.get("level")),
            "每条结论需要非空 id 和 level",
        )
        key = row["id"]
        require(key not in result, "重复的结论编号")
        result[key] = row["level"]
    return result


def check_findings(item, findings, where, *, view=False):
    refs = item.get("findingRefs", [])
    require(isinstance(refs, list) and all(map(string, refs)), where + " 无效的结论引用")
    if not refs:
        return
    require(len(set(refs)) == len(refs), where + " 重复的结论引用")
    require(all(key in findings for key in refs), where + " 引用了未知结论")
    if view:
        return
    basis = item.get("basis")
    require(basis, where + " 引用结论时需明示依据 basis")
    if basis in LEVELS:
        require(
            all(findings[key] in LEVELS[basis] for key in refs),
            where + " 消息或注记的依据与结论等级冲突",
        )


def validate_domains(d, keys):
    """Validate explicit parentage also when there are no boxes to render yet."""
    groups = d.get("domains", [])
    parents = d.get("parents", {})
    allowed = {"state": {"state"}, "activity": {"lane"}}.get(d["type"], DOMAIN_TYPES)
    legacy = "parents" not in d and not any("id" in g or "parent" in g for g in groups)
    by_id = {}
    for g in groups:
        require(
            string(g.get("name")) and g.get("type", "node") in allowed,
            "域缺少名称或类型不适用于当前视图",
        )
        alignments = ("start", "end") if d["type"] in ("activity", "state") else ("start", "middle", "end")
        require(g.get("align", "start") in alignments, "域标题对齐方式应为 " + "、".join(alignments))
        if legacy:
            continue
        key = g.get("id")
        require(string(key) and key not in keys and key not in by_id, "域 id 需非空且全图唯一")
        by_id[key] = g
    for key in parents.values():
        require(key in by_id, "节点的父域缺失")
    for ident, group in by_id.items():
        seen = {ident}
        key = group.get("parent")
        while key is not None:
            require(key in by_id and key not in seen, "父域缺失或循环嵌套")
            seen.add(key)
            key = by_id[key].get("parent")
    return by_id


def has_hosted_instance(d, components, domains):
    """Follow validated ownership chains. Only old flat views encode ownership in coordinates."""
    if domains:
        for owner in d.get("parents", {}).values():
            while owner is not None:
                group = domains[owner]
                if group.get("type", "node") in HOSTS:
                    return True
                owner = group.get("parent")
        return False
    boxes = d.get("boxes", {})
    require(isinstance(boxes, dict), "boxes 应为组件坐标映射")
    for group in d.get("domains", []):
        if group.get("type", "node") in HOSTS:
            bounds = coords(group.get("box"), 4, "domain")
            if any(inside(coords(boxes[k], 4, k), bounds) for k in components if k in boxes):
                return True
    return False


def prepare_structure(d, components, domains):
    """Resolve shapes independently of the palette, preserving old hardware defaults."""
    explicit = d.get("symbols", {})
    require(all(s in SYMBOLS for s in explicit.values()), "未知结构图图元")
    d["symbols"] = symbols = {
        k: explicit.get(k, "node" if v[2] == "硬件" else "component") for k, v in components.items()
    }
    kind = d["type"]
    if "part" in symbols.values():
        require(kind == "composite", "part 仅用于组合结构图")
        for key, symbol in symbols.items():
            if symbol == "part":
                parent = d.get("parents", {}).get(key)
                require(domains.get(parent, {}).get("type") == "component",
                        f"{key} 的 part 必须直属 component 边界")
    groups = d.get("domains", [])
    if kind == "deployment":
        require(
            "node" in symbols.values() or has_hosted_instance(d, components, domains),
            "deployment 需要部署节点或承载实例的宿主域",
        )
    if kind == "composite":
        require(
            d.get("ports") or d.get("instances") or any(g.get("type") == "component" for g in groups),
            "composite 需要内部部件实例、端口或 component 边界",
        )


def check_relation(d, e, loc):
    rel = e["relation"]
    symbols = d["symbols"]
    if rel == "delegation":
        require(
            d["type"] == "composite" and any(
                g.get("type") == "component" and g.get("id") == e.get("src") and "id" in g
                for g in d.get("domains", [])
            ) and symbols[e["dst"]] == "part" and d.get("parents", {}).get(e["dst"]) == e["src"],
            loc + " 委托须从外部 component 边界连接到直属 part",
        )
        require("points" in e and "offset" not in e, loc + " 委托需手工指定 points")
        return
    a, b = symbols[e["src"]], symbols[e["dst"]]
    if rel == "deployment":
        require(
            d["type"] == "deployment" and (a, b) == ("artifact", "node"),
            loc + " deployment 只用于部署图，方向为 artifact → node",
        )
    elif rel == "manifestation":
        require(
            a == "artifact" and b in ("component", "interface"),
            loc + " manifestation 需由 artifact 指向 component 或 interface",
        )
    elif rel == "realization":
        require((a, b) == ("component", "interface"), loc + " 接口实现方向为 component → interface")
