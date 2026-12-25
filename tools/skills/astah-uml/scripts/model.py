"""Select and validate one view. Never rewrite the source data in place."""

import copy
import json
from pathlib import Path

from common import BASES, COLORS, ORIGINS
from naming import validate_names
from semantics import (
    ABSENT_SEND,
    EXTENSIONS,
    UNSENT_EVENT,
    check_findings,
    check_conformance,
    check_relation,
    finding_index,
    prepare_structure,
    require,
    string,
    validate_domains,
)

STRUCTURE = {"architecture", "deployment", "composite"}
OTHER = {"state", "activity", "class"}
TAGS = {
    "architecture": "cmp",
    "deployment": "dep",
    "composite": "",
    "sequence": "sd",
    "state": "stm",
    "activity": "act",
    "class": "class",
}
RELATIONS = {
    "dependency",
    "usage",
    "realization",
    "association",
    "flow",
    "dataFlow",
    *EXTENSIONS,
    "assembly",
    "delegation",
    "deployment",
    "manifestation",
}
FIELDS = "type title description frame width layout links mode conformance instances"
GEOMETRY = "height boxes domains notes details parents symbols ports"
EVIDENCE = "kind basis blocked"
POSITION = {"points", "labelAt", "offset"}


def fields(obj, allowed, where):
    require(isinstance(obj, dict), f"{where} 必须为对象")
    unknown = obj.keys() - set(allowed.split())
    require(not unknown, f"{where} 含未支持或非公开字段 {sorted(unknown)}")


def text_fields(obj, names, where):
    for key in names.split():
        if key in obj:
            require(isinstance(obj[key], str), f"{where}.{key} 必须为文字")


def read_json(raw):
    def unique(pairs):
        result = {}
        for k, v in pairs:
            require(k not in result, f"重复的 JSON 键 {k}")
            result[k] = v
        return result

    return json.loads(raw, object_pairs_hook=unique)


def load(path):
    return read_json(Path(path).read_text(encoding="utf-8-sig"))


def select(data, index, view, embed):
    require(isinstance(data, dict), "图源必须为对象")
    require(
        sum(key in data for key in ("views", "diagrams", "diagram")) == 1,
        "需要且仅能使用 views、diagrams 或 diagram 中的一个",
    )
    if "diagrams" in data:
        require(not embed, "不能把报告嵌入图片，请先另存脱敏单图")
        require(
            view is None and type(index) is int and 1 <= index <= len(data["diagrams"]),
            "报告需用 --index 指定从 1 开始的图序号",
        )
        return copy.deepcopy(data["diagrams"][index - 1]), False
    require(index is None, "仅报告接受 --index")
    project = "views" in data
    if not project:
        require(view is None, "单图无需 --view")
        fields(data, "diagram components version" + ("" if embed else " findings"), "单图")
        return copy.deepcopy(data["diagram"]), False
    fields(data, "version components relations views findings", "工程")
    require(data["version"] == 2 and view in data["views"], "v2 工程请用 --view 选择视图")
    d = copy.deepcopy(data["views"][view])
    registry = data.get("relations", {})
    kind = d["type"]
    positions = POSITION if kind in STRUCTURE else set() if kind == "sequence" else {"points", "labelAt"}
    for i, item in enumerate(d["links"]):
        if "ref" in item:
            require(
                set(item) - {"ref"} <= positions,
                f"{kind} 共享关系只允许覆盖 " + "、".join(sorted(positions))
                if positions
                else "sequence 共享关系只接受 ref",
            )
            name = item.pop("ref")
            require(name in registry, f"关系 {name} 未定义")
            d["links"][i] = {**copy.deepcopy(registry[name]), **item}
    return d, True


def evidence(e, seq, mode, loc):
    legacy = e["kind"] if e.get("kind") in ("推测", "设计") else None
    if legacy:
        require(e.get("basis", legacy) == legacy, loc + " kind 与 basis 冲突")
        e.update(kind="控制", basis=legacy)
    if e.get("findingRefs") and mode == "investigation":
        require("basis" in e, loc + " 引用结论时需明示依据 basis")
    if mode == "standard" or not seq:
        e.setdefault("basis", "设计")
        e.setdefault("kind", "控制")
    require(e.get("kind") in COLORS and e.get("basis") in BASES, loc + " 请明确用途 kind 和证据 basis")
    require(
        "status" not in e
        and "lane" not in e
        and not ABSENT_SEND.search(e["label"].replace("\n", ""))
        and not UNSENT_EVENT.search(e["label"]),
        loc + " 未观察到发送时请改用注记，不能绘制消息箭头",
    )
    require(type(e.get("blocked", False)) is bool, loc + " blocked 必须为布尔值")
    require(not e.get("blocked") or e["basis"] != "设计", loc + " 设计消息不能标为阻断")
    if mode == "standard":
        require(
            e["basis"] == "设计" and e["kind"] in ("控制", "反馈"),
            loc + " 现场证据和故障请使用 investigation 模式",
        )


def validate_link(e, i, d, keys, findings, embed, project):
    seq = d["type"] == "sequence"
    loc = f"links[{i}]"
    mode = d["mode"]
    common = "src dst label "
    text_fields(
        e,
        common + "kind basis relation messageType srcPort dstPort when phase lane status guard effect",
        loc,
    )
    if d["type"] in OTHER:
        ends = " srcEnd dstEnd" if d["type"] == "class" else ""
        fields(e, common + "guard effect relation points labelAt" + ends, loc)
        require(e["src"] in keys and e["dst"] in keys, loc + " 未知端点")
        return
    allow = common + EVIDENCE
    allow += (
        " when phase lane status messageType"
        if seq
        else " offset points labelAt relation srcPort dstPort"
    )
    if project or not embed:
        allow += " findingRefs"
    fields(e, allow + ("" if embed else " refs"), loc)
    if seq and mode == "standard" and e.get("messageType") == "reply" and e.get("kind") != "注记":
        e.setdefault("label", "")
    else:
        require(string(e.get("label")), loc + " 缺少标签")
    if e.get("kind") == "注记":
        require(
            seq
            and not (set(e) & {"src", "dst", "blocked", "messageType"})
            and ("lane" not in e or e["lane"] in keys),
            loc + " 注记不应包含箭头",
        )
        require(
            e.get("basis", "设计") in BASES
            and (mode != "standard" or e.get("basis", "设计") == "设计"),
            loc + " 无效的注记依据",
        )
        check_findings(e, findings, loc)
        return
    evidence(e, seq, mode, loc)
    check_findings(e, findings, loc)
    msg = e.get("messageType")
    if msg is not None:
        require(
            seq
            and msg in ("sync", "async", "reply", "self", "lost", "found", "create", "destroy"),
            loc + " 无效的 UML 消息类型",
        )
    if e.get("blocked"):
        require(not msg and "relation" not in e, loc + " 阻断标记仅用于未指定 UML 类型的调查边")
    if e.get("relation") == "delegation":
        require(d["type"] == "composite" and e.get("dst") in keys, loc + " 委托端点不符")
    else:
        for side, missing in (("src", "found"), ("dst", "lost")):
            require((side not in e) if msg == missing else (e.get(side) in keys), loc + " 端点不符")
    if e.get("src") == e.get("dst"):
        require(seq and msg in ("self", "sync", "async"), loc + " 自消息须明确 sync、async 或 self")
    else:
        require(msg != "self", loc + " self 两端须为同一生命线")
    if seq:
        return
    require(type(e.get("offset", 0)) is int, loc + " offset 应为整数")
    require(not ("points" in e and "offset" in e), loc + " 已指定 points，不能再指定 offset")
    if mode == "investigation" and "relation" not in e:
        require(not (set(e) & {"srcPort", "dstPort"}), loc + " 使用端口需要明确连接器类型")
        return
    relation = e.setdefault("relation", "dependency")
    require(relation in RELATIONS, loc + " 未知组件关系")
    check_relation(d, e, loc)
    if relation in ("assembly", "delegation"):
        for side, role in (("src", "required"), ("dst", "provided")):
            port = d.get("ports", {}).get(e.get(side + "Port"))
            require(port and port["owner"] == e[side], loc + " 连接器端口与端点不符")
            if relation == "assembly":
                require(port["role"] == role, loc + " 装配连接器应从需求端口连接到提供端口")
        ports = d["ports"]
        if relation == "delegation":
            require(ports[e["srcPort"]]["role"] == ports[e["dstPort"]]["role"], loc + " 委托的接口角色须相同")
        require(
            ports[e["srcPort"]]["interface"] == ports[e["dstPort"]]["interface"], loc + " 供需接口不匹配"
        )
    else:
        require("srcPort" not in e and "dstPort" not in e, loc + " 端口需要 assembly 或 delegation")


def validate_nested(d, keys):
    groups = (
        ("domains", "name box type align id parent"),
        ("notes", "title text box"),
        ("activations", "lane start end"),
        ("fragments", "type start end guard operands covered min max"),
    )
    for name, allowed in groups:
        require(isinstance(d.get(name, []), list), name + " 必须为数组")
        for row in d.get(name, []):
            fields(row, allowed, name)
            text_fields(row, "name type align id parent title text lane guard", name)
            for op in row.get("operands", []):
                fields(op, "start guard", "operand")
                text_fields(op, "guard", "operand")
    for name in ("parents", "details", "symbols", "members", "operations"):
        values = d.get(name, {})
        require(isinstance(values, dict) and set(values) <= set(keys), name + " 含视图外组件")
        if name in ("parents", "details", "symbols"):
            require(all(map(string, values.values())), name + " 需要非空文本")
    require(isinstance(d.get("ports", {}), dict), "ports 需要端口映射")
    boundaries = {g["id"] for g in d.get("domains", []) if g.get("type") == "component" and "id" in g}
    for name, port in d.get("ports", {}).items():
        fields(port, "owner role interface", "port")
        require(
            string(name)
            and (port["owner"] in keys or (d["type"] == "composite" and port["owner"] in boundaries))
            and string(port["interface"])
            and port["role"] in ("provided", "required"),
            "无效的接口端口",
        )
    if d.get("ports"):
        used = [e[s] for e in d["links"] for s in ("srcPort", "dstPort") if s in e]
        require(
            len(used) == len(set(used)) and set(used) == set(d["ports"]), "每个端口需要一条装配或委托连接器"
        )


def prepare(data, index=None, view=None, embed=False, *, read_only=False):
    """Normalize one view. Only read-only inspection may retain legacy UML names."""
    d, project = select(data, index, view, embed)
    kind = d["type"]
    require(kind in TAGS, "未知图类型")
    extra = (
        GEOMETRY
        if kind in STRUCTURE
        else (
            "fragments activations timeLabel"
            if kind == "sequence"
            else "symbols members operations boxes height"
        )
    )
    if kind in ("state", "activity"):
        extra += " domains parents"
    if kind in STRUCTURE or kind == "sequence":
        extra += " roles"
    if kind == "composite":
        extra += " frameKind"
    if project or not embed:
        extra += " findingRefs"
    fields(
        d,
        FIELDS + " " + extra + ("" if embed else " refs note principles toolbar"),
        "diagram",
    )
    require(string(d["title"]), "需要 title")
    text_fields(d, "mode conformance description frame timeLabel", "diagram")
    require(
        type(d.get("width", 1080)) is int and 760 <= d.get("width", 1080) <= 1800, "width 应在 760–1800"
    )
    rows = [d["layout"]] if kind == "sequence" else d["layout"]
    require(
        isinstance(rows, list) and rows and all(isinstance(r, list) and r for r in rows),
        "layout 需要非空数组",
    )
    keys = [k for row in rows for k in row]
    require(all(map(string, keys)) and len(set(keys)) == len(keys), "重复或无效的组件实例")
    aliases = d.get("instances", {})
    require(
        isinstance(aliases, dict)
        and all(map(string, aliases.values()))
        and set(aliases) <= set(keys)
        and not (set(aliases) & set(data["components"])),
        "实例别名重复或不在图中",
    )
    ids = list(dict.fromkeys(aliases.get(k, k) for k in keys))
    catalog = {k: copy.deepcopy(data["components"].get(k)) for k in ids}
    for k, v in catalog.items():
        if isinstance(v, list) and len(v) == 3 and v[2] == "平台原生":
            v[2] = "原生"
        require(
            string(k)
            and isinstance(v, list)
            and len(v) == 3
            and all(map(string, v))
            and v[2] in ORIGINS,
            f"{k} 需要 [名称, 功能, 来源]，来源可选 " + "、".join(ORIGINS),
        )
    if embed and not project:
        require(set(ids) == set(data["components"]), "图内存在未使用的组件")
    version = data.get("version", 1)
    require(type(version) is int and version in (1, 2), "支持模型版本 1、2")
    clean = {"diagram": copy.deepcopy(d), "components": catalog}
    if "version" in data:
        clean["version"] = version
    mode = d.setdefault(
        "mode",
        "standard"
        if version == 2 or kind in OTHER or kind in ("deployment", "composite")
        else "investigation",
    )
    require(
        mode in ("standard", "investigation") and (kind not in OTHER or mode == "standard"),
        "图类型与模式不符",
    )
    require(isinstance(d["links"], list), "links 必须是数组")
    validate_nested(d, keys)
    components = {k: catalog[aliases.get(k, k)].copy() for k in keys}
    roles = d.get("roles", {})
    require(isinstance(roles, dict) and roles.keys() <= set(keys), "roles 只能引用当前视图内的实例")
    for key, role in roles.items():
        require(isinstance(role, str) and role == role.strip() and not any(c in role for c in ":\r\n"),
                f"roles[{key!r}] 只填写单行角色名，匿名角色填空串")
        components[key][0] = (role + " : " if role else ":") + components[key][0]
    findings = finding_index(data.get("findings", []))
    check_findings(d, findings, "diagram", view=True)
    domains = validate_domains(d, keys)
    if kind == "sequence":
        require(2 <= len(keys) <= 9, "时序图需要 2–9 个参与者")
    if kind in STRUCTURE:
        prepare_structure(d, components, domains)
    for i, e in enumerate(d["links"]):
        validate_link(e, i, d, keys, findings, embed, project)
    check_conformance(d, components)
    if project:
        # Only portable, validated views are eligible for metadata. Do not copy an evidence registry.
        clean["diagram"].pop("findingRefs", None)
        for e in clean["diagram"]["links"]:
            e.pop("findingRefs", None)
    if kind in STRUCTURE:
        d["links"].sort(
            key=lambda e: json.dumps(
                {k: v for k, v in e.items() if k not in ("refs", "findingRefs")},
                ensure_ascii=False,
                sort_keys=True,
            )
        )
    elif kind == "sequence":
        from sequence import validate_semantics

        validate_semantics(d, keys)
    else:
        from behavior import validate_semantics

        d["symbols"] = validate_semantics(d, keys)
    if not read_only:
        validate_names(
            clean["diagram"],
            catalog,
            view=view,
            index=index,
            references=data["views"][view]["links"] if project else None,
        )
    return d, components, clean
