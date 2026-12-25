"""Validate UML identifiers and labels on one resolved view, never on free-form notes."""

import re

# Preserve source identifiers, paths, UML notation, arrows and mathematical operators.
# A character check cannot determine whether a phrase is idiomatic English.
UNSUPPORTED = re.compile(r"[^\x20-\x7e\n·«»…–—°µμΔΩ±×÷\u2190-\u22ff]")


def validate_names(d, catalog, *, view=None, index=None, references=None):
    """Use the original link order so diagnostics point back to the editable JSON."""
    scope = "diagram"
    if view is not None:
        scope = f"views[{view!r}]"
    elif index is not None:
        scope = f"diagrams[{index - 1}]"

    errors = []

    def check(path, text):
        match = UNSUPPORTED.search(text)
        if match:
            # A field path suffices even for private investigation reports.
            errors.append(f"{path}（第 {match.start() + 1} 个字符）")

    if "frame" in d:
        check(f"{scope}.frame", d["frame"])
        if not re.search("[a-zA-Z]", d["frame"]):
            errors.append(f"{scope}.frame 需要英文模型名")
    for key, role in d.get("roles", {}).items():
        check(f"{scope}.roles[{key!r}]", role)
    for key, (name, _, _) in catalog.items():
        check(f"components[{key!r}][0]", name)
    for i, domain in enumerate(d.get("domains", [])):
        check(f"{scope}.domains[{i}].name", domain["name"])
    for key, port in d.get("ports", {}).items():
        check(f"{scope}.ports[{key!r}].interface", port["interface"])
    for section in ("members", "operations"):
        for key, entries in d.get(section, {}).items():
            for i, entry in enumerate(entries):
                check(f"{scope}.{section}[{key!r}][{i}]", entry)

    # A ref interaction uses a note as a placeholder for a semantic name.
    interactions = set()
    for i, fragment in enumerate(d.get("fragments", [])):
        path = f"{scope}.fragments[{i}]"
        if fragment["type"] == "ref":
            interactions.add(fragment["start"] - 1)
        if "guard" in fragment:
            check(path + ".guard", fragment["guard"])
        for j, operand in enumerate(fragment.get("operands", [])):
            if "guard" in operand:
                check(f"{path}.operands[{j}].guard", operand["guard"])

    for i, link in enumerate(d["links"]):
        if link.get("kind") == "注记" and i not in interactions:
            continue
        path = f"{scope}.links[{i}]"
        if references is not None and "ref" in references[i]:
            path += f" → relations[{references[i]['ref']!r}]"
        for field in ("label", "guard", "effect"):
            if field in link:
                check(f"{path}.{field}", link[field])
        for side in ("srcEnd", "dstEnd"):
            for field in ("role", "multiplicity"):
                if field in link.get(side, {}):
                    check(f"{path}.{side}.{field}", link[side][field])

    if errors:
        raise ValueError(
            "UML 名称、消息、连线和条件须用英文，中文说明请移至职责或注记。\n"
            + "\n".join(errors)
        )
