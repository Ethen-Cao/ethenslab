"""Cross-file constraints and publication boundary for version 1 assemblies."""

import hashlib
import json
import math
from pathlib import Path
import re

import board_parts
import interfaces
import kit
import mini_coax
import mounting
import panel_lint
import step_mount
from studio import DEFAULT_PHOTOGRAPHY
import topology
from contracts import Contract, check_references, number, require_fields, vec

PALETTE = Path(__file__).resolve().parent.parent / "assets/materials.json"
FILES = ("requirements", "system", "mapping", "assembly", "presentation")
ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,59}\Z")
STATES = ("pending", "accepted", "rejected")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def read(path):
    def unique(pairs):
        result = {}
        for k, v in pairs:
            require(k not in result, f"{path.name}: duplicate key {k}")
            result[k] = v
        return result

    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    require(isinstance(data, dict), f"{path.name}: expected object")
    json.dumps(data, allow_nan=False)
    return data


def text(s):
    return isinstance(s, str) and bool(s.strip()) and s.isprintable()


def ident(v):
    return isinstance(v, str) and bool(ID.fullmatch(v))


def keyed(items, what):
    require(isinstance(items, list) and items, f"missing {what}")
    result = {}
    for index, item in enumerate(items):
        require(isinstance(item, dict) and ident(item.get("id")), f"{what}[{index}].id invalid")
        k = item["id"]
        require(k not in result, f"duplicate {what} id {k}")
        result[k] = item
    return result


def shape_check(s, root, part):
    kind = s["type"]

    def check(ok):
        require(ok, f"{part}: invalid {kind} dimensions or fields")

    if kind == "box":
        size = s["size"]
        check(vec(size) and min(size) > 0)
        r, b = s.get("radius", 0), s.get("bevel", 0)
        check(
            number(r)
            and number(b)
            and 0 <= 2 * r < min(size[:2])
            and 0 <= 2 * b < min(size)
            and (not r or b < r)
        )
        check(s.keys() <= {"type", "size", "radius", "bevel"})
    elif kind == "frame":
        size, opening = s["size"], s["opening"]
        check(vec(size) and min(size) > 0 and vec(opening, 2) and min(opening) > 0)
        check(opening[0] < size[0] and opening[1] < size[2] and s.keys() <= {"type", "size", "opening"})
    elif kind == "cylinder":
        d, h, inner = s["diameter"], s["height"], s.get("bore", 0)
        check(
            all(map(number, [d, h, inner]))
            and 0 <= inner < d
            and h > 0
            and s.get("axis", "z") in ("x", "y", "z")
        )
        check(s.keys() <= {"type", "diameter", "height", "bore", "axis"})
    elif kind == "component":
        check(ident(s.get("kind")) and "_section" not in s)
        # Validate the component once per declaration, before array expansion and exports.
        try:
            kit.component(s, 0)
        except ValueError as e:
            raise ValueError(f"{part}.shape: {e}") from e
    elif kind == "step":
        check(text(s["file"]))
        f = Path(s["file"])
        check(
            s.keys() <= {"type", "file", "rotate", "stepColors", "sha256"}
            and vec(s.get("rotate", [0, 0, 0]))
        )
        check(type(s.get("stepColors", False)) is bool)
        require(
            not f.is_absolute()
            and (root / f).resolve().is_relative_to(root)
            and f.suffix.lower() in (".step", ".stp")
            and (root / f).is_file(),
            f"{part}: STEP must be a local file under the project",
        )
        if "sha256" in s:
            require(s["sha256"] == digest(root / f), f"{part}: STEP checksum mismatch")
    else:
        raise ValueError(f"{part}: unsupported shape {kind}")


def instances(assembly, groups, sources, root):
    require(assembly["unit"] == "mm", "assembly.unit must be mm")
    materials = assembly["materials"]
    for name, m in materials.items():
        require(
            ident(name)
            and text(m["color"])
            and re.fullmatch(r"#[0-9a-fA-F]{6}", m["color"])
            and all(number(m[k]) and 0 <= m[k] <= 1 for k in ["metallic", "roughness"]),
            f"bad material {name}",
        )
    ids = set(groups)
    used = set()
    parts = []
    for key, p in keyed(assembly["parts"], "part").items():
        p = {**assembly.get("defaults", {}), **p}
        require_fields(p, key, "at shape group material source precision revision")
        require(
            ident(p["group"])
            and p["group"] in groups
            and ident(p["material"])
            and p["material"] in materials,
            f"{key}: unknown group or material",
        )
        require(vec(p["at"]) and text(p.get("label", key)), f"{key}: invalid position or label")
        require(
            ident(p["source"]) and p["source"] in sources and text(p["revision"]),
            f"{key}: missing source or revision",
        )
        require(p["precision"] in ("proxy", "dimensioned", "cad"), f"{key}: invalid precision")
        if p["precision"] != "proxy":
            source = sources[p["source"]]
            require(
                source["review"] == "accepted" and source["basis"] == "verified",
                f"{key}: unsupported precision claim",
            )
        require(p["precision"] != "cad" or p["shape"]["type"] == "step", f"{key}: CAD requires STEP")
        if "mountSpec" in p:
            source_id = p["mountSpec"].get("sourceRef", p["source"])
            require(ident(source_id) and source_id in sources, f"{key}: unknown mountSpec sourceRef")
            evidence = sources[source_id]
            require(
                evidence["review"] != "rejected"
                and sources[p["source"]]["review"] != "rejected"
                and (evidence["basis"] != "verified" or evidence["review"] == "accepted"),
                f"{key}: rejected or unapproved STEP mount evidence",
            )
        shape_check(p["shape"], root, key)
        repeat = p.get("repeat", dict(count=1, delta=[0] * 3))
        n, delta = repeat["count"], repeat["delta"]
        require(
            type(n) is int and 1 <= n <= 1000 and vec(delta) and (n == 1 or any(delta)),
            f"{key}: invalid pattern",
        )
        require(len(parts) + n <= 10000, "too many instances")
        for i in range(n):
            uid = key + ("_%02d" % (i + 1) if "repeat" in p else "")
            require(uid not in ids and ident(uid), f"invalid or duplicate instance {uid}")
            ids.add(uid)
            used.add(p["group"])
            parts.append(dict(p, id=uid, at=[v + i * d for v, d in zip(p["at"], delta)]))
    if any(p["shape"].get("stepColors") for p in parts):
        # Coloured STEP streams use the exact sRGB code as their material id.
        for key, material in materials.items():
            if re.fullmatch("cad[0-9A-F]{6}", key):
                require(
                    material["color"].upper() == "#" + key[3:],
                    f"{key}: conflicts with a STEP face colour",
                )
    require(set(groups) == used, f"empty groups {set(groups) - used}")
    return mounting.expand_ports(parts, groups)


def expand(root, assembly, contract=None):
    palette = assembly.get("palette")
    if "palette" in assembly:
        require(palette == "industrial", "unknown material palette")
        assembly["materials"] = {**read(PALETTE), **assembly.get("materials", {})}
    require(type(assembly.get("verticalTravel", False)) is bool, "verticalTravel expects a boolean")
    includes = assembly.get("include", [])
    require(isinstance(includes, list) and len(includes) <= 64, "invalid includes")
    for file in includes:
        require(
            isinstance(file, str)
            and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*[.]json", file)
            and (root / file).resolve().is_relative_to(root),
            "invalid include path",
        )
        doc = read(root / file)
        (contract or Contract()).fragment(doc, file)
        assembly["parts"].extend(doc["parts"])
        assembly.setdefault("checks", []).extend(doc.get("checks", []))


def studio(pres, materials, ids):
    config = pres.get("studio", {})
    require(
        isinstance(config, dict)
        and config.keys() <= {"closed", "open", "macro", "lod", "photography", "guides"},
        "unknown studio setting",
    )
    require(type(config.get("guides", False)) is bool, "studio.guides expects boolean")
    mode = config.get("photography", DEFAULT_PHOTOGRAPHY)
    require(mode in ("engineering", "product", "macro", "precision"), "invalid photography mode")
    lod = config.get("lod", 2)
    require(type(lod) is int and lod in (0, 1, 2), "invalid studio detail")
    for key in ("closed", "open"):
        require(
            config.get(key, "engineering") in ("studio", "engineering", "exploded"), "unknown light rig"
        )
    if "macro" in config:
        require(ident(config["macro"]) and config["macro"] in ids, "unknown macro part")
    for p in ids.values():
        if p["shape"]["type"] == "component":
            require(p["precision"] == "proxy", f"{p['id']}: library geometry must be a proxy")
            p["lod"] = lod
    if "studio" not in pres:
        return
    finishes = {}
    for key, m in materials.items():
        if "finish" in m:
            f = m["finish"]
            require(
                isinstance(f, dict)
                and f.keys() == {"grain", "spread", "depth", "stretch"}
                and all(number(f[k]) for k in ("grain", "spread", "depth"))
                and 0.001 <= f["grain"] <= 100
                and 0 <= f["spread"] <= 1
                and 0 <= f["depth"] <= 1
                and vec(f["stretch"])
                and min(f["stretch"]) > 0,
                "invalid microfinish " + key,
            )
            finishes[key] = f
    pres["studio"] = dict(
        {
            "photography": mode,
            "closed": "engineering" if mode == "engineering" else "studio",
            "open": "engineering" if mode == "engineering" else "exploded",
            "lod": lod,
        },
        **config,
        finishes=finishes,
    )


def load(root, *, strict=False):
    root = root.resolve()
    files = {name: read(root / (name + ".json")) for name in FILES}
    contract = Contract(strict)
    contract.project(files)
    req, system, mapping, assembly, pres = files.values()
    variant = system["variant"]
    for name, doc in files.items():
        require(
            type(doc["version"]) is int and doc["version"] == 1 and doc["variant"] == variant,
            f"{name}: version or variant mismatch",
        )
    require(
        text(req["scope"])
        and type(req["enabled"]) is int
        and req["enabled"] >= 0
        and all(req[k] is None or (type(req[k]) is int and req[k] >= 0) for k in ("target", "capacity")),
        "requirements: specify scope and separate channel counts",
    )
    warnings = contract.warnings
    if req["capacity"] is None:
        warnings.append("Unknown platform capacity")
    else:
        require(req["enabled"] <= req["capacity"], "enabled exceeds capacity")
    require(req["enabled"] == len(mapping["channels"]), "enabled must match mapped physical contacts")
    if req["target"] is None:
        warnings.append("Unknown target channel count")
    elif req["enabled"] != req["target"]:
        warnings.append("Enabled count differs from target")
    sources = keyed(req["sources"], "source")
    for k, item in sources.items():
        require(
            item["basis"] in ("requirement", "proposal", "verified")
            and text(item["reference"])
            and item["review"] in STATES,
            f"{k}: invalid evidence",
        )
    require(
        isinstance(req["openItems"], list) and all(map(text, req["openItems"])),
        "requirements.openItems must be a list of strings",
    )
    for stage in ("architecture", "assembly"):
        status = req["reviews"][stage]
        require(status in STATES, f"unknown review status for {stage}")
        if status != "accepted":
            warnings.append(f"{stage} review: {status}")
    groups = keyed(pres["groups"], "group")
    for name, g in groups.items():
        it = g["interval"]
        require(
            vec(g["offset"]) and vec(it, 2) and 0 <= it[0] < it[1] <= 1 and text(g["label"]),
            f"{name}: invalid motion or label",
        )
    cam = pres["camera"]
    require(cam.get("framing", "assembly") in ("assembly", "oblique"), "invalid camera framing")
    require(
        all(number(cam[k]) for k in ("yaw", "pitch", "openYaw", "openPitch", "fov"))
        and 1 < cam["fov"] < 150
        and max(abs(cam["pitch"]), abs(cam["openPitch"])) < math.pi / 2,
        "camera angles are radians, vertical fov in degrees",
    )
    expand(root, assembly, contract)
    mounting.prepare(assembly)
    parts = instances(assembly, groups, sources, root)
    ids = {p["id"]: p for p in parts}
    check_references(assembly, parts, ids)
    ports = step_mount.targets(parts, groups)
    # A logical port has no matching Blender object. A camera always targets physical geometry.
    details = pres.get("detailParts", [])
    for name in [pres.get("studio", {}).get("macro"), *(details if isinstance(details, list) else [])]:
        if isinstance(name, str) and name in ports:
            raise ValueError(
                f"{name}: studio.macro and detailParts require STEP housing {ports[name]['mount']}"
            )
    studio(pres, assembly["materials"], ids)
    interfaces.presentation(pres, ids)
    physical = set(ids)
    ids.update(ports)
    base = root / "baseline.json"
    if base.exists():
        files["baseline"] = read(base)
        contract.fields(files["baseline"], "baseline", "system mapping")
        contract.topology(files["baseline"], "baseline.")
    warnings.extend(topology.validate(system, mapping, ids, files.get("baseline")))
    links = keyed(system["links"], "link")
    nodes = keyed(system["nodes"], "node")
    for edge in links.values():
        if "sourceRef" in edge:
            require(
                ident(edge["sourceRef"])
                and edge["sourceRef"] in sources
                and sources[edge["sourceRef"]]["basis"] == edge["basis"],
                f"{edge['id']}: source basis mismatch",
            )
            if edge["basis"] == "verified":
                require(
                    sources[edge["sourceRef"]]["review"] == "accepted",
                    f"{edge['id']}: verified link needs accepted evidence",
                )
        elif edge["basis"] == "verified":
            raise ValueError(f"{edge['id']}: missing sourceRef for verified link")
    seen = set()
    for row in mapping["channels"]:
        uid = row["part"]
        require(uid not in seen, f"{uid}: selectable contact used twice")
        seen.add(uid)
        p = ids[uid]
        require(
            (p.get("connector"), p.get("contact")) == (row["connector"], row["contact"]),
            f"{row['channel']}: {uid} does not match its physical connector/contact",
        )
    contacts = {}
    for p in ids.values():
        if "contact" in p or "connector" in p:
            pair = (p.get("connector"), p.get("contact"))
            require(all(map(text, pair)), f"{p['id']}: connector and contact must be specified together")
            require(
                pair not in contacts,
                f"{p['id']}: duplicate physical contact {pair}, also on {contacts.get(pair)}",
            )
            contacts[pair] = p["id"]
            if p["id"] not in seen:
                warnings.append(f"{p['id']}: physical contact outside mapped scope")
    for node, targets in mapping.get("components", {}).items():
        require(
            node in nodes and isinstance(targets, list) and targets and set(targets) <= physical,
            f"{node}: invalid component mapping",
        )
    directory = interfaces.resolve(files, ids, sources)
    if directory is not None:
        pres["_interfaces"] = directory
    budgets = interfaces.channel_budgets(files)
    if budgets:
        pres["_channelBudgets"] = budgets
    lint_findings = panel_lint.audit_panels(files, parts)
    if lint_findings:
        pres["_panelLint"] = lint_findings
        warnings.extend(item["message"] for item in lint_findings)
    diagram = root / "system.drawio"
    if diagram.exists():
        topology.check_drawio(system, diagram)
    if any(p["precision"] == "proxy" for p in parts):
        warnings.append("Proxy geometry. Mechanical fit is unverified.")
    if any(
        "mountSpec" in p and sources[p["mountSpec"].get("sourceRef", p["source"])]["basis"] != "verified"
        for p in parts
    ):
        warnings.append("STEP mounting dimensions are unverified.")
    if any(e["basis"] == "proposal" for e in links.values()):
        warnings.append("Proposed signal paths")
    if req["openItems"]:
        warnings.append(f"{len(req['openItems'])} open questions")
    if any(s["review"] != "accepted" for s in sources.values()):
        warnings.append("Unapproved source records")
    return files, parts, warnings


def checks(assembly, parts, bounds, *, root=None, step_meshes=None):
    """Conservative checks for selected interfaces, not a full interference solver."""
    precision = {p["id"]: p["precision"] for p in parts}
    rows = []
    by_id = {p["id"]: p for p in parts}
    check_references(assembly, parts, by_id.keys() & bounds.keys())
    meshes = step_mount.meshes(parts, root, step_meshes)
    for panel in parts:
        if panel["shape"].get("kind") != "panel":
            continue
        a, b = bounds[panel["id"]]
        for opening in panel["shape"]["openings"]:
            if "feature" in opening:
                continue
            uid = opening["mate"]
            if mounting.is_mount(by_id[uid]):
                rows.append(mounting.aperture(panel, by_id[uid], opening, meshes.get(uid)))
                continue
            x, z, w, *rest = opening["cut"]
            x += panel["at"][0]
            z += panel["at"][2]
            lo, hi = bounds[uid]
            require(lo[1] < a[1] + 1e-6 and hi[1] > b[1] - 1e-6, f"{uid}: does not span panel")
            if rest:
                h = rest[0]
                gap = min(lo[0] - x + w / 2, x + w / 2 - hi[0], lo[2] - z + h / 2, z + h / 2 - hi[2])
            else:
                mate = by_id[uid]
                shape = mate["shape"]
                if shape.get("kind") == "power":
                    require(
                        (
                            mate["at"][1] >= b[1] - 1e-6
                            if shape.get("rear")
                            else mate["at"][1] <= a[1] + 1e-6
                        ),
                        f"{uid}: flange inside panel",
                    )
                    diameter = 13
                else:
                    require(
                        shape["type"] == "cylinder" and shape.get("axis") == "y",
                        "round aperture requires a Y barrel",
                    )
                    diameter = shape["diameter"]
                gap = (w - diameter) / 2 - math.hypot(mate["at"][0] - x, mate["at"][2] - z)
            require(gap >= -1e-6, f"{uid}: outside aperture in {panel['id']}")
            rows.append(
                dict(
                    type="aperture",
                    part=uid,
                    panel=panel["id"],
                    minEdge=round(gap, 5),
                    result="body envelope only",
                )
            )
    mounting.check_mounts(parts, bounds, rows)
    board_support = mounting.check_board_support(assembly, parts, bounds, rows)
    mounting.check_cutout_bleed(parts, bounds, rows)
    if "installation" in assembly:
        import installation

        rows.extend(installation.verify(assembly, parts, bounds))
    uncovered = {p["id"] for p in parts if p["shape"].get("profile") == "mini"}
    for rule in assembly.get("checks", []):
        kind = rule["type"]
        if kind in ("edgeLink", "thermalStack"):
            continue
        if kind == "boardSupport":
            allowed = set(rule.get("allowUnmounted", []))
            missing = sorted(set(board_support["unsupported"]) - allowed) if board_support else []
            require(not missing, f"boardSupport: unmounted board-termination connectors: {missing}")
            continue
        if kind == "quad":
            housing = by_id[rule["part"]]
            items = rule["contacts"]
            require(
                housing["shape"].get("kind") == "quad"
                and isinstance(items, list)
                and len(set(items)) == len(items) == 4,
                "invalid quad mount",
            )
            mini = housing["shape"].get("profile") == "mini"
            direction = -1 if housing["shape"].get("rear") else 1
            for i, uid in enumerate(items):
                pin = by_id[uid]
                wanted = (
                    housing["at"][0] + direction * (-6 if i % 2 == 0 else 6),
                    housing["at"][1] - direction * (mini_coax.SEAT if mini else 6),
                    housing["at"][2] + (4.5 if i < 2 else -4.5),
                )
                require(
                    pin["shape"].get("kind") == "coax"
                    and pin["shape"].get("profile") == housing["shape"].get("profile")
                    and pin["shape"].get("rear", False) == housing["shape"].get("rear", False)
                    and pin["group"] == housing["group"]
                    and math.dist(pin["at"], wanted) < 0.001,
                    f"{uid}: quad contact position",
                )
            details = dict(result="contact origins only")
            if mini:
                matched = {rule["part"], *items}
                require(matched <= uncovered, "duplicate mini quad assignment")
                uncovered -= matched
                details = mini_coax.inspect_mount(housing, [by_id[i] for i in items], bounds)
            rows.append(dict(type=kind, part=rule["part"], contacts=items, **details))
            continue
        if kind == "extrudedCase":
            import extrusion

            rows.append(extrusion.check(by_id, rule["parts"]))
            continue
        if kind == "aligned":
            axes = rule["axes"]
            keys = rule["parts"]
            tol = rule["tolerance"]
            require(
                isinstance(axes, str)
                and re.fullmatch("[xyz]{1,3}", axes)
                and len(set(axes)) == len(axes)
                and isinstance(keys, list)
                and len(set(keys)) == len(keys) >= 2
                and number(tol)
                and tol >= 0,
                "invalid alignment rule",
            )
            errors = []
            for axis in axes:
                points = [by_id[key]["at"]["xyz".index(axis)] for key in keys]
                errors.append(max(points) - min(points))
            require(max(errors) <= tol + 1e-8, f"{keys}: misaligned on {axes}")
            rows.append(dict(type=kind, parts=keys, maxError=max(errors), result="datum only"))
            continue
        if kind == "keepout":
            who = rule["part"]
            require(
                isinstance(rule["bounds"], list) and len(rule["bounds"]) == 2,
                f"{who}: invalid keepout bounds",
            )
            lo, hi = rule["bounds"]
            require(
                who in bounds and vec(lo) and vec(hi) and all(x < y for x, y in zip(lo, hi)),
                f"{who}: invalid keepout",
            )
            for obstacle in rule["obstacles"]:
                a, b = bounds[obstacle]
                overlaps = [min(y, w) - max(x, z) for x, y, z, w in zip(lo, hi, a, b)]
                require(
                    min(overlaps) <= 1e-6,
                    f"{who} keepout vs {obstacle}: box overlaps {overlaps} mm in model",
                )
                rows.append(dict(type=kind, part=who, other=obstacle, result="model only"))
            continue
        require(kind in ("clearance", "contact"), f"unsupported check {kind}")
        x, y = rule["lower"], rule["upper"]
        if kind == "contact":
            board_parts.check_contact(by_id[x], by_id[y])
        (a, b), (c, d) = bounds[x], bounds[y]
        require(all(min(b[i], d[i]) > max(a[i], c[i]) for i in (0, 1)), f"{x} and {y}: no XY overlap")
        gap = c[2] - b[2]
        limit = rule.get("min", 0)
        require(
            number(limit) and limit >= 0 and (kind != "contact" or limit == 0), "invalid clearance limit"
        )
        ok = abs(gap) < 1e-5 if kind == "contact" else gap + 1e-5 >= limit
        require(ok, f"{kind} {x} to {y}: Z gap {gap:g} mm, expected {limit:g} mm in model")
        result = "proxy only" if "proxy" in (precision[x], precision[y]) else "bounding boxes only"
        rows.append(dict(type=kind, lower=x, upper=y, modelGap=round(gap, 6), result=result))
    require(not uncovered, f"mini quad assignment missing: {sorted(uncovered)}")
    import integration

    rows.extend(integration.checks(assembly, parts, bounds, step_meshes=meshes))
    if any(p["shape"].get("kind") in ("caseScrew", "casePlate", "caseWall", "caseRail") for p in parts):
        import enclosure

        rows.extend(enclosure.checks(parts, bounds))
    return rows


def studio_output(files, parts, groups):
    """Guide pairs are derived from verified PCB mounting contacts, never arbitrary anchors."""
    data = dict(files["presentation"]["studio"])
    if data.pop("guides", False):
        guides = []
        ids = {p["id"]: p for p in parts}
        motions = {g["id"]: g["offset"] for g in groups}
        for rule in files["assembly"].get("checks", []):
            if rule["type"] != "contact":
                continue
            x, y = rule["lower"], rule["upper"]
            a, b = ids[x], ids[y]
            shape = a["shape"]
            if b["shape"].get("kind") != "pcb" or a["group"] == b["group"]:
                continue
            if not (
                shape.get("kind") == "standoff"
                or (
                    shape["type"] == "cylinder"
                    and shape.get("axis", "z") == "z"
                    and shape.get("bore", 0) > 0
                )
            ):
                continue
            require(
                not any(motions[p["group"]][i] for p in (a, b) for i in (0, 1)),
                "guides require vertical travel",
            )
            board_parts.check_contact(a, b)
            guides.append(dict(xy=a["at"][:2], lower=x, upper=y))
        data["guides"] = guides
    return data


_BODY_KINDS = {
    "extrudedEnclosure",
    "panel",
    "casePlate",
    "caseWall",
    "caseRail",
    "profilePlate",
    "ampCover",
    "vehicleCover",
}


def envelopes(parts, bounds, spatial_checks=()):
    """Report overall max bounding box, core housing body box, and mated plug box (mm)."""
    if not bounds:
        return {}

    def summarize(boxes):
        lo = [round(min(b[0][i] for b in boxes), 3) for i in range(3)]
        hi = [round(max(b[1][i] for b in boxes), 3) for i in range(3)]
        size = [round(hi[i] - lo[i], 3) for i in range(3)]
        return dict(sizeMM=size, boundsMM=[lo, hi])

    all_boxes = list(bounds.values())
    result = dict(overallEnvelope=summarize(all_boxes))
    body_boxes = [
        bounds[p["id"]] for p in parts if p["shape"].get("kind") in _BODY_KINDS and p["id"] in bounds
    ]
    if body_boxes:
        result["bodyEnvelope"] = summarize(body_boxes)
    mating_boxes = [r["bounds"] for r in spatial_checks if r.get("type") == "mating" and "bounds" in r]
    if mating_boxes:
        result["matedEnvelope"] = summarize(all_boxes + mating_boxes)
    return result


def scene(files, parts, warnings, bounds, groups, spatial_checks=()):
    system = files["system"]
    options = files["presentation"]
    camera = files["presentation"]["camera"]
    mount = {
        uid: r["part"]
        for r in files["assembly"].get("checks", [])
        if r["type"] == "quad"
        for uid in r["contacts"]
    }

    def mini_fields(p):
        if mounting.is_mount(p):
            settings = mounting.settings(p)
            extra = dict(face="rear" if settings.get("rear") else "front", spec=settings["spec"])
            if "mountSpec" in p:
                extra["mountedStep"] = True
            if "mount" in p:
                extra["housing"] = p["mount"]
            return extra
        if p["shape"].get("profile") != "mini":
            return {}
        extra = dict(face="rear" if p["shape"].get("rear") else "front")
        if p["id"] in mount:
            extra["housing"] = mount[p["id"]]
        return extra

    picks = step_mount.scene_ports(parts, bounds)
    cases = [r["parts"] for r in files["assembly"].get("checks", []) if r["type"] == "extrudedCase"]
    datum = {}
    if len(cases) == 1:
        import extrusion

        datum["projectionDatum"] = extrusion.projection_datum({p["id"]: p for p in parts}, cases[0])
    env = envelopes(parts, bounds, spatial_checks)
    return dict(
        version=1,
        **datum,
        **({"envelopes": env} if env else {}),
        **({"pickPorts": picks} if picks else {}),
        title=system["title"],
        **{k: options[k] for k in ("language", "detailParts", "views") if k in options},
        **({"interfaces": options["_interfaces"]} if "_interfaces" in options else {}),
        **({"studio": studio_output(files, parts, groups)} if "studio" in files["presentation"] else {}),
        variant=system["variant"],
        concept=bool(warnings),
        groups=groups,
        camera={
            k: camera[k]
            for k in ("yaw", "pitch", "openYaw", "openPitch", "fov", "framing")
            if k in camera
        },
        channels=[
            {
                k: v
                for k, v in row.items()
                if k in ("channel", "connector", "contact", "part", "edge", "output", "vc", "services")
            }
            for row in files["mapping"]["channels"]
        ],
        parts=[
            dict(
                id=p["id"],
                label=p.get("label", p["id"]),
                group=p["group"],
                precision=p["precision"],
                bounds=bounds[p["id"]],
                **mini_fields(p),
            )
            for p in parts
        ],
    )
