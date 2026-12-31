"""Input contracts for version 1 hardware projects."""

import math


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def vec(v, n=3):
    return isinstance(v, list) and len(v) == n and all(map(number, v))


PART_FIELDS = "at shape group material source precision revision label repeat connector contact ports mating mountSpec"
CHECK_FIELDS = {
    "aligned": ("axes parts tolerance", ""),
    "keepout": ("part bounds obstacles", ""),
    "contact": ("lower upper", "min"),
    "clearance": ("lower upper", "min"),
    "quad": ("part contacts", ""),
    "extrudedCase": ("parts", ""),
    "edgeLink": ("socket adapter receiver pcb", ""),
    "thermalStack": ("parts", ""),
    "boardSupport": ("", "allowUnmounted"),
}


def require_fields(record, path, names):
    if not isinstance(record, dict):
        raise ValueError(f"{path}: expected object")
    for key in names.split():
        if key not in record:
            raise ValueError(f"{path}.{key}: missing required field")


def strip_extensions(record, path):
    """Consume opaque author metadata before any records reach the renderer."""
    if not isinstance(record.pop("extensions", {}), dict):
        raise ValueError(f"{path}.extensions: expected object")


def rows(record, path, key):
    records = record.get(key, [])
    if not isinstance(records, list):
        raise ValueError(f"{path}.{key}: expected array")
    for i, row in enumerate(records):
        yield row, f"{path}.{key}[{i}]"


class Contract:
    """Check only in-memory copies. Never put unknown values in manifests or warnings."""

    def __init__(self, strict=False):
        self.strict = strict
        self.warnings = []

    def fields(self, record, path, required, optional="", *, closed=False):
        require_fields(record, path, required)
        strip_extensions(record, path)
        for key in sorted(record.keys() - (required + " " + optional).split()):
            # Warning messages may be packaged. Suppress keys that could themselves be paths.
            safe = key if key.isascii() and key.isidentifier() and len(key) <= 60 else "<unknown>"
            message = f"{path}.{safe}: unknown field"
            if self.strict or closed:
                raise ValueError(message)
            self.warnings.append(message)
            del record[key]

    def topology(self, files, prefix=""):
        system, mapping = files["system"], files["mapping"]
        self.fields(system, prefix + "system", "version variant page title nodes links")
        for node, path in rows(system, prefix + "system", "nodes"):
            self.fields(node, path, "id label column", "parent")
        for link, path in rows(system, prefix + "system", "links"):
            self.fields(
                link, path, "id source target channel label basis", "signal direction sourceRef lineRole"
            )
        self.fields(mapping, prefix + "mapping", "version variant channels", "components interfaces")
        for entry, path in rows(mapping, prefix + "mapping", "interfaces"):
            self.fields(
                entry,
                path,
                "ref part spec role sourceRef",
                "protocol peer mark markPanel route routes aggregate allocations reserved",
                closed=True,
            )
            for alloc, apath in rows(entry, path, "allocations"):
                self.fields(alloc, apath, "source bus count", "pins reserved", closed=True)
        if not isinstance(mapping.get("components", {}), dict):
            raise ValueError(f"{prefix}mapping.components: expected object")
        for row, path in rows(mapping, prefix + "mapping", "channels"):
            self.fields(row, path, "channel edge connector contact part", "output vc services")

    def part(self, part, path, *, defaults=False):
        self.fields(part, path, "" if defaults else "id", PART_FIELDS)
        if "repeat" in part:
            self.fields(part["repeat"], path + ".repeat", "count delta")
        mounted = "mountSpec" in part
        if mounted:
            if (
                defaults
                or not isinstance(part.get("shape"), dict)
                or part["shape"].get("type") != "step"
            ):
                raise ValueError(f"{path}: mountSpec requires an explicit STEP part")
            self.fields(
                part["mountSpec"],
                path + ".mountSpec",
                "spec datum cutout",
                "rear termination label sourceRef holes contour",
                closed=True,
            )
        if "ports" in part or "mating" in part:
            if (
                defaults
                or not isinstance(part.get("shape"), dict)
                or not (mounted or part["shape"].get("kind") == "catalog")
            ):
                raise ValueError(f"{path}: ports and mating require a catalog part or STEP mountSpec")
            for port, key in rows(part, path, "ports"):
                self.fields(
                    port, key, "id pick" if mounted else "id", "connector contact label", closed=True
                )
        if "shape" not in part:
            return
        shape = part["shape"]
        require_fields(shape, path + ".shape", "type")
        strip_extensions(shape, path + ".shape")
        required = {
            "box": "size",
            "frame": "size opening",
            "cylinder": "diameter height",
            "step": "file",
            "component": "kind",
        }
        if not isinstance(shape["type"], str) or shape["type"] not in required:
            raise ValueError(f"{path}.shape.type: unsupported shape")
        require_fields(shape, path + ".shape", required[shape["type"]])
        # Shape-specific validators keep their closed field sets in compatibility mode.
        for row, key in rows(shape, path + ".shape", "openings"):
            if isinstance(row, dict) and "feature" in row:
                self.fields(row, key, "cut feature", closed=True)
                if row["feature"] not in ("vent", "reserved", "fastener"):
                    raise ValueError(f"{key}: invalid free opening")
            else:
                self.fields(row, key, "mate", "cut", closed=True)

    def parts_and_checks(self, assembly, path):
        for part, key in rows(assembly, path, "parts"):
            self.part(part, key)
        for rule, key in rows(assembly, path, "checks"):
            require_fields(rule, key, "type")
            kind = rule["type"]
            if not isinstance(kind, str) or kind not in CHECK_FIELDS:
                raise ValueError(f"{key}.type: unsupported check")
            required, optional = CHECK_FIELDS[kind]
            self.fields(rule, key, "type " + required, optional)

    def fragment(self, fragment, path):
        self.fields(fragment, path, "parts", "checks", closed=True)
        self.parts_and_checks(fragment, path)

    def project(self, files):
        req, assembly, pres = files["requirements"], files["assembly"], files["presentation"]
        self.fields(
            req,
            "requirements",
            "version variant scope target capacity enabled sources reviews openItems",
            "interfaceCounts",
        )
        self.fields(req["reviews"], "requirements.reviews", "architecture assembly")
        for source, path in rows(req, "requirements", "sources"):
            self.fields(source, path, "id basis reference review", "value unit page")
        self.topology(files)
        self.fields(
            pres, "presentation", "version variant camera groups", "studio language detailParts views"
        )
        if "views" in pres:
            from view_config import check_views

            check_views(pres["views"])
        self.fields(pres["camera"], "presentation.camera", "yaw pitch openYaw openPitch fov", "framing")
        for group, path in rows(pres, "presentation", "groups"):
            self.fields(group, path, "id label interval offset")
        if "studio" in pres:
            self.fields(
                pres["studio"],
                "presentation.studio",
                "",
                "closed open macro lod photography guides",
                closed=True,
            )
        self.fields(
            assembly,
            "assembly",
            "version variant unit parts",
            "verticalTravel palette materials defaults checks include installation",
        )
        if "installation" in assembly:
            self.fields(
                assembly["installation"],
                "assembly.installation",
                "base cover",
                "boardLinks",
                closed=True,
            )
        if "palette" not in assembly:
            require_fields(assembly, "assembly", "materials")
        if not isinstance(assembly.get("materials", {}), dict):
            raise ValueError("assembly.materials: expected object")
        for key, mat in assembly.get("materials", {}).items():
            path = "assembly.materials." + key
            self.fields(mat, path, "color metallic roughness", "finish")
            if "finish" in mat:
                self.fields(mat["finish"], path + ".finish", "grain spread depth stretch", closed=True)
        if "defaults" in assembly:
            self.part(assembly["defaults"], "assembly.defaults", defaults=True)
        self.parts_and_checks(assembly, "assembly")


def check_references(assembly, parts, known):
    """Resolve IDs after defaults, includes and patterns have been expanded."""

    def reference(value, path):
        if not isinstance(value, str) or value not in known:
            raise ValueError(f"{path}: unknown assembly instance {value!r}")

    for part in parts:
        shape = part["shape"]
        if shape.get("kind") == "panel":
            for opening, path in rows(shape, part["id"] + ".shape", "openings"):
                if "feature" in opening:
                    continue
                require_fields(opening, path, "mate")
                reference(opening["mate"], path + ".mate")
    for rule, path in rows(assembly, "assembly", "checks"):
        require_fields(rule, path, "type")
        kind = rule["type"]
        if not isinstance(kind, str) or kind not in CHECK_FIELDS:
            raise ValueError(f"{path}.type: unsupported check")
        require_fields(rule, path, CHECK_FIELDS[kind][0])
        for key in CHECK_FIELDS[kind][0].split():
            if key in ("part", "lower", "upper", "socket", "adapter", "receiver", "pcb"):
                reference(rule[key], f"{path}.{key}")
            elif key in ("obstacles", "parts", "contacts"):
                if not isinstance(rule[key], list) or not rule[key]:
                    raise ValueError(f"{path}.{key}: expected nonempty instance list")
                for instance, location in rows(rule, path, key):
                    reference(instance, location)
        if kind == "boardSupport" and "allowUnmounted" in rule:
            if not isinstance(rule["allowUnmounted"], list):
                raise ValueError(f"{path}.allowUnmounted: expected instance list")
            for instance, location in rows(rule, path, "allowUnmounted"):
                reference(instance, location)
