"""Semantic, layering and industrial-design silkscreen checks for hardware panels."""

from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path
import re

import mounting
from kit import need

RULES_PATH = Path(__file__).resolve().parent.parent / "assets/interface-rules.json"


@lru_cache(maxsize=1)
def rules():
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


def _tokens(text):
    upper = text.upper()
    words = set(re.findall(r"[A-Z0-9]+", upper))
    # Preserve common hyphenated technical tokens such as TYPE-C, CSI-2, FPD-LINK.
    for match in re.findall(r"[A-Z]+-[A-Z0-9]+", upper):
        words.add(match.replace("-", ""))
    return words


def _panel_labels(shape):
    if shape.keys() & {"portLabels", "labelGroups"}:
        import panel_ink

        return list(panel_ink.labels(shape))
    return list(shape.get("legends", []))


def _label_width(text, height):
    return 0.82 * len(text) * height


def check_mark_layers(spec, mark, where, *, verified=False):
    """Enforce physical connector / external protocol / internal bus separation."""
    cfg = rules()
    tokens = _tokens(mark)
    merged = re.sub("[^A-Z0-9]", "", mark.upper())
    if spec.startswith("rj45"):
        need(
            not ("J1962" in merged or "OBD" in merged) or "RJ45" in merged or "ETH" in merged,
            f"{where}.mark: distinguish RJ45 from the vehicle diagnostic socket",
        )
    if spec == "obd16_socket":
        need("RJ45" not in merged, f"{where}.mark: RJ45 conflicts with the 16-position socket")
    if not verified:
        if any(spec.startswith(prefix) for prefix in cfg["coaxSpecPrefixes"]):
            bad = sorted(tokens & set(cfg["coaxForbiddenInternalBus"]))
            need(
                not bad,
                f"{where}.mark: external coax {spec} must not print internal bus {', '.join(bad)}",
            )
        if spec in cfg["displayExternalSpecs"]:
            bad = sorted(tokens & set(cfg["displayForbiddenInternalBus"]))
            need(
                not bad,
                f"{where}.mark: external display {spec} must not print internal bus {', '.join(bad)}",
            )


def _check_external_panel(panel, mounts_by_id, cfg):
    """Reject internal architecture jargon on external faces and flag redundant wording."""
    uid = panel["id"]
    shape = panel["shape"]
    labels = _panel_labels(shape)
    arch_terms = set(cfg["internalArchTerms"])
    coax_bus = set(cfg["coaxForbiddenInternalBus"])
    disp_bus = set(cfg["displayForbiddenInternalBus"])
    redundant_vocab = set(cfg["redundantTokens"])
    findings = []

    # Map openings on this panel to check group headers covering coax / display mounts.
    coax_spans = []
    disp_spans = []
    for opening in shape.get("openings", []):
        mate = opening.get("mate")
        if not mate or mate not in mounts_by_id:
            continue
        spec = mounting.settings(mounts_by_id[mate])["spec"]
        cut = opening["cut"]
        cx = cut[0]
        half_w = (cut[2] if len(cut) >= 3 else 10.0) / 2.0
        if any(spec.startswith(prefix) for prefix in cfg["coaxSpecPrefixes"]):
            coax_spans.append((cx - half_w, cx + half_w, spec))
        if spec in cfg["displayExternalSpecs"]:
            disp_spans.append((cx - half_w, cx + half_w, spec))

    parsed = []
    for x, z, text, height in labels:
        toks = _tokens(text)
        bad_arch = sorted(toks & arch_terms)
        need(
            not bad_arch,
            f"{uid}: external panel must not print internal architecture term(s): {', '.join(bad_arch)}",
        )
        half = _label_width(text, height) / 2.0
        lo_x, hi_x = x - half, x + half
        # Check group headers sitting above coax or external display openings for internal bus leaks.
        bad_coax = sorted(toks & coax_bus)
        if bad_coax and any(a <= hi_x + 12 and b >= lo_x - 12 for a, b, _ in coax_spans):
            need(
                False,
                f"{uid}: header {text!r} over external coax must not print internal bus {', '.join(bad_coax)}",
            )
        bad_disp = sorted(toks & disp_bus)
        if bad_disp and any(a <= hi_x + 6 and b >= lo_x - 6 for a, b, _ in disp_spans):
            need(
                False,
                f"{uid}: header {text!r} over external display must not print internal bus {', '.join(bad_disp)}",
            )
        parsed.append((x, z, text, height, toks, lo_x, hi_x))

    # Detect redundant repeated tokens between a group header and child labels below it.
    seen_redundant = set()
    grouped_pairs = set()
    for i, (hx, hz, htext, hh, htoks, hlo, hhi) in enumerate(parsed):
        shared_vocab = htoks & redundant_vocab
        if not shared_vocab:
            continue
        children = []
        for j, (cx, cz, ctext, ch, ctoks, clo, chi) in enumerate(parsed):
            if i == j or cz >= hz - 4.0 or hz - cz > 45.0:
                continue
            # Child sits below the header's horizontal neighborhood (wider bank span allowed).
            if clo <= hhi + 28.0 and chi >= hlo - 28.0 and abs(cx - hx) <= max(hhi - hlo, 40.0):
                children.append((j, cx, cz, ctext, ctoks))
        if len(children) >= 2:
            for tok in sorted(shared_vocab):
                matching = [c for c in children if tok in c[4]]
                if len(matching) >= 2:
                    key = (uid, "group", tok, htext)
                    if key not in seen_redundant:
                        seen_redundant.add(key)
                        for c in matching:
                            grouped_pairs.add((min(i, c[0]), max(i, c[0]), tok))
                        findings.append(
                            dict(
                                kind="redundantLegend",
                                panel=uid,
                                token=tok,
                                header=htext,
                                repeatedIn=[c[3] for c in matching],
                                message=f"{uid}: header {htext!r} repeats {tok!r} already printed in child labels",
                            )
                        )
        # Also detect vertical top/bottom pair on the same port repeating the same token.
        for j, (cx, cz, ctext, ch, ctoks, _, _) in enumerate(parsed):
            if j <= i or abs(cx - hx) > 3.0 or not (4.0 <= abs(hz - cz) <= 45.0):
                continue
            overlap = sorted((htoks & ctoks) & redundant_vocab)
            for tok in overlap:
                if (i, j, tok) in grouped_pairs:
                    continue
                key = (uid, "pair", tok, tuple(sorted((htext, ctext))))
                if key not in seen_redundant:
                    seen_redundant.add(key)
                    findings.append(
                        dict(
                            kind="redundantLegend",
                            panel=uid,
                            token=tok,
                            labels=[htext, ctext],
                            message=f"{uid}: paired labels {htext!r} and {ctext!r} repeat {tok!r}",
                        )
                    )
    return findings


def _check_poka_yoke(files, parts_by_id, cfg):
    """Warn when identical unkeyed multi-pin headers on the same face carry different signals."""
    entries = files["mapping"].get("interfaces", [])
    if not entries:
        return []
    watch = set(cfg["multiPinPokaYokeSpecs"])
    buckets = defaultdict(list)
    for row in entries:
        spec = row["spec"]
        if spec not in watch or row["part"] not in parts_by_id:
            continue
        item = parts_by_id[row["part"]]
        face = "rear" if mounting.settings(item).get("rear") else "front"
        buckets[(face, spec)].append(row)
    findings = []
    for (face, spec), rows in sorted(buckets.items()):
        if len(rows) < 2:
            continue
        roles = {(r.get("protocol", ""), r.get("role", "")) for r in rows}
        if len(roles) >= 2:
            refs = [r["ref"] for r in rows]
            findings.append(
                dict(
                    kind="pokaYoke",
                    face=face,
                    spec=spec,
                    parts=[r["part"] for r in rows],
                    refs=refs,
                    message=(
                        f"{face} panel has {len(rows)} identical {spec} headers ({', '.join(refs)}) "
                        f"with distinct signals; use keyed variants (e.g. ecu_64_a..d) and print refs"
                    ),
                )
            )
    return findings


def _check_internal_silkscreen(files, parts, cfg):
    """Warn if internal PCB silkscreens hard-code a protocol still marked TBD in openItems."""
    req = files["requirements"]
    open_blob = " ".join(req.get("openItems", [])).upper()
    open_tokens = _tokens(open_blob)
    watch = [t for t in cfg["protocolConflictTerms"] if t in open_tokens]
    if not watch:
        return []
    findings = []
    for p in parts:
        shape = p["shape"]
        text = None
        if shape.get("kind") == "silkscreen":
            text = shape.get("text", "")
        elif shape.get("kind") == "package" and "mark" in shape:
            text = shape["mark"]
        if not text:
            continue
        hits = sorted(_tokens(text) & set(watch))
        if hits:
            findings.append(
                dict(
                    kind="internalSilkscreenConflict",
                    part=p["id"],
                    text=text,
                    tokens=hits,
                    message=(
                        f"{p['id']}: internal silkscreen {text!r} names pending protocol "
                        f"{', '.join(hits)} listed in requirements.openItems"
                    ),
                )
            )
    return findings


def audit_panels(files, parts):
    """Run all external-panel silkscreen, layering, poka-yoke and internal-silkscreen checks."""
    cfg = rules()
    by_id = {p["id"]: p for p in parts}
    mounts_by_id = {p["id"]: p for p in parts if mounting.is_mount(p) and not p.get("mount")}
    warnings = []
    for p in parts:
        if p["shape"].get("kind") == "panel":
            warnings.extend(_check_external_panel(p, mounts_by_id, cfg))
    warnings.extend(_check_poka_yoke(files, by_id, cfg))
    warnings.extend(_check_internal_silkscreen(files, parts, cfg))
    return warnings
