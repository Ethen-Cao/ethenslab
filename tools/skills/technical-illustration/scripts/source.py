"""Local JSON input, diagnostic locations and explicit SVG source round trips."""
import json
import re
import xml.etree.ElementTree as ET
from urllib.parse import unquote

from drawing import check, label

PRIVATE = re.compile(r"(?i)(?:file:/+|(?<![a-z0-9])(?:[A-Z]:[/\\]|~/)|/(?:home|Users|root)/|"
                     r"\\\\[^\\/\s]+\\|(?:^|[/\\])\.(?:local|codex|gemini)[/\\])")
REVIEW = re.compile(r"(?a:\b(?:TODO|FIXME|TBD)\b|\bslide\s+#?\d+)|待办|待核|内部图纸|/(?:tmp|srv)/", re.I)
TEXT = set("id label note title description kind selector selected activeLabel idleLabel "
           "beforeLabel afterLabel resource unit scope basis role".split())


class Located(dict):
    """Carry a path without adding properties to the serializable model."""


def prepare(value, path="$"):
    if isinstance(value, dict):
        out = Located()
        out.location = path
        for key, obj in value.items():
            at = f"{path}.{key}"
            if key in TEXT:
                try:
                    label(obj)
                except ValueError as exc:
                    raise ValueError(f"{at}: {exc}") from exc
            out[key] = prepare(obj, at)
        return out
    if isinstance(value, list):
        return [prepare(obj, f"{path}[{i}]") for i, obj in enumerate(value)]
    return value


def parse_model(text):
    def unique(pairs):
        obj = dict(pairs)
        check(len(obj) == len(pairs), "duplicate JSON key")
        return obj

    def invalid(token):
        raise ValueError(f"invalid JSON number {token}")

    obj = json.loads(text, object_pairs_hook=unique, parse_constant=invalid)
    check(isinstance(obj, dict), "expected a JSON object")
    return obj


def load_model(source):
    return parse_model(source.read_text(encoding="utf-8-sig"))


def scan(value, path="$"):
    """Refuse local provenance. Report ambiguous words without rewriting public labels."""
    warnings = []
    if isinstance(value, dict):
        for key, item in value.items():
            warnings.extend(scan(key, path))
            warnings.extend(scan(item, f"{path}.{key}"))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            warnings.extend(scan(item, f"{path}[{i}]"))
    elif isinstance(value, str):
        decoded = unquote(value)
        check(not PRIVATE.search(decoded), f"{path}: remove local file paths before export")
        match = REVIEW.search(decoded)
        if match:
            warnings.append(f"{path}: review {match[0]!r} before publication")
    return warnings


def inspect_svg(data):
    check(not re.search(br'<!DOCTYPE|<!ENTITY|<\?xml-stylesheet', data, re.I), "unexpected SVG declaration")
    root = ET.fromstring(data, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    warnings = []
    for node in root.iter():
        tag = node.tag.split("}")[-1] if isinstance(node.tag, str) else "comment"
        warnings.extend(scan(node.attrib, tag))
        warnings.extend(scan(node.text, tag))
        warnings.extend(scan(node.tail, tag))
    return warnings


def embed(svg, model):
    warnings = scan(model)
    check(not warnings, "review metadata before embedding: " + ", ".join(warnings))
    payload = json.dumps(model, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    metadata = ET.Element("metadata", {"id": "ti-source", "data-version": "1"})
    metadata.text = payload
    head, end = svg.rsplit(b"</svg>", 1)
    return head + b"  " + ET.tostring(metadata, encoding="utf-8") + b"\n</svg>" + end


def extract(data):
    inspect_svg(data)
    root = ET.fromstring(data)
    entries = root.findall("{http://www.w3.org/2000/svg}metadata[@id='ti-source']")
    check(len(entries) == 1 and entries[0].get("data-version") == "1" and not len(entries[0]),
          "expected one embedded technical-illustration source, version 1")
    return parse_model(entries[0].text or "")
