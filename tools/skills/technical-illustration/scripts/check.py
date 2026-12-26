"""Re-render bundled examples, check their semantics, optionally export review copies."""

import argparse
import copy
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

from drawing import check
from render import ASSETS, at_width, load_model, render
from validate import audit

EXAMPLES = ASSETS / "examples"
LEGACY = {
    "independent": {"book": {"outA"}, "player": {"outB"}, "nav": {"outA"}, "message": {"outB"}},
    "cast": {"song": {"mainOut"}, "notice": {"rearOut"}, "nav": {"mainOut"}},
    "mirror": {"book": {"outA", "outB"}, "nav": {"outA"}, "message": {"outB"}},
    "switch": {"old": {"ea"}, "new": {"ed"}},
    "camera": {"sensor": {"cluster", "console"}},
}
NEW = {
    "fanout": LEGACY["camera"],
    "fanout-four": {"speed": {"cluster", "nav", "alert", "log"}},
    "aggregation": {key: {"phones"} for key in ("player", "nav", "notice")},
    "pipeline": {"stream": {"display"}},
    "layered": LEGACY["mirror"],
    "comparison": {"before-source": {"before-headphones"}, "after-source": {"after-headrest"}},
    "mixed-fanout": {"sensor": {"recorder", "display"}},
    "preprocess": {"local": {"queue"}, "remote": {"queue"}},
    "input-switch": {"before-main": {"before-output"}, "after-backup": {"after-output"}},
    "layered-merge": {key: {"requests"} for key in ("wheel", "touch", "voice")},
    "layered-bypass": {"sensor": {"raw", "overlay", "preview"}},
    "tensor-references": {"request": {"input", "output"}},
    "metrics": {}, "budget": {}, "intervals": {}, "paired": {},
}


def endpoints(root):
    graph, targets = {}, set()
    for node in root.iter():
        if "data-from" in node.attrib:
            graph.setdefault(node.get("data-from"), set()).add(node.get("data-to"))
            targets.add(node.get("data-to"))

    def walk(name):
        if name not in graph:
            return {name}
        return set().union(*(walk(child) for child in graph[name]))

    return {k: walk(k) for k in graph.keys() - targets}


def check_details(model, root):
    mode = model.get("layout")
    if "rows" in model:
        links = {(n.get("data-from"), n.get("data-to")) for n in root.iter() if "data-from" in n.attrib}
        check(links == {tuple(e[:2]) for e in model["edges"]}, "layered edges changed")
    if mode == "comparison":
        for output in model.get("outputs", model.get("sources")):
            left, right = [root.find(f".//*[@id='{s}-{output['id']}']") for s in ("before", "after")]
            for group, state in zip((left, right), model["states"]):
                check((group.get("data-idle") == "true") == (state["selected"] != output["id"]),
                      "selector state and active route disagree")
            a, b = left.find("{*}rect"), right.find("{*}rect")
            check(all(a.get(k) == b.get(k) for k in ("y", "width", "height"))
                  and float(b.get("x")) - float(a.get("x")) == 480, "output moved between states")
    if mode == "metrics":
        bars = [float(r.get("width")) for r in root.findall("{*}rect") if r.get("height") == "24"]
        check(len(bars) == 3 and [v / bars[0] for v in bars] == [1, 5/8, 3/8], "wrong bar ratios")
        times = [float(n.get("cx")) for n in root.findall("{*}circle")]
        check(len(times) == 4 and all(math.isclose((x-times[0])/(times[-1]-times[0]), ratio, abs_tol=1e-5)
              for x, ratio in zip(times, [0, 8/16, 13/16, 1])), "incorrect timeline scale")
    if mode == "intervals":
        check([(n.get("data-elapsed"), n.get("data-overlap")) for n in root.findall(".//*[@data-elapsed]")]
              == [("32", "0"), ("24", "8")], "elapsed time or overlap drifted")
    if mode == "paired":
        check([(n.get("data-before"), n.get("data-after")) for n in root.findall(".//*[@data-before]")]
              == [("12", "8"), ("28", "21")], "paired scale data drifted")
    if mode == "fanout" and "view" in model["input"]:
        for n in [model["input"], *(b["output"] for b in model["branches"])]:
            group = root.find(f".//*[@id='node-{n['id']}']")
            refs = {u.get("{http://www.w3.org/1999/xlink}href"): u for u in group.iterfind(".//{*}use")}
            check("#scene" in refs and ("#guides" in refs) == (n["view"] == "guides")
                  and ("transform" in refs["#scene"].attrib) == (n["view"] == "crop"), "wrong frame")


def check_examples(preview):
    check({p.stem for p in EXAMPLES.glob("*.json")} == NEW.keys(), "missing example coverage")
    for variant, cases in (("classic", LEGACY), ("layered", LEGACY), ("examples", NEW)):
        for name, paths in cases.items():
            source = (EXAMPLES if variant == "examples" else ASSETS) / (name + ".json")
            model = load_model(source)
            if variant == "layered":
                # Update only the bundled copies' legends, never user-authored text.
                model["layout"] = "layered"
                model["description"] = model["description"].replace("红色实线", "蓝色实线").replace("红线", "蓝线")
            image, w, h = render(model)
            if variant != "layered":
                check(source.with_suffix(".svg").read_bytes() == image, f"Outdated SVG for {name}")
            root = ET.fromstring(image)
            check(endpoints(root) == paths, f"{name}: unexpected signal paths")
            check_details(model, root)
            print(f"OK  {variant}/{name} · {audit(image, model=model)}")
            for step in model.get("steps", []):
                view, vw, vh = render(model, step=step["id"])
                check(endpoints(ET.fromstring(view)) == paths, "explanation changed active paths")
                check(source.parent.joinpath("steps", name + "-" + step["id"] + ".svg").read_bytes() == view,
                      f"outdated step {name}/{step['id']}")
                print(f"OK  steps/{name}-{step['id']} · {audit(view, model=model)}")
                if preview:
                    file = preview / "steps" / (name + "-" + step["id"])
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.with_suffix(".svg").write_bytes(view)
                    file.with_suffix(".png").write_bytes(at_width(view, vw, vh, 760))
            if preview:
                base = preview / variant / name
                base.parent.mkdir(parents=True, exist_ok=True)
                base.with_suffix(".svg").write_bytes(image)
                data = ((json.dumps(model, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                        if variant == "layered" else source.read_bytes())
                base.with_suffix(".json").write_bytes(data)
                base.with_suffix(".png").write_bytes(at_width(image, w, h, 760))


def check_variants():
    model = load_model(EXAMPLES / "fanout.json")
    for b in model["branches"]:
        del b["step"]
        b["output"]["view"] = "original"
    check_details(model, ET.fromstring(render(model)[0]))
    for count in range(2, 7):
        model = load_model(EXAMPLES / "fanout-four.json")
        model["branches"] = [{"output": {"id": f"view{i}", "kind": "screen", "label": f"屏幕 {i}"}}
                             for i in range(count)]
        image = render(model)[0]
        check(len(endpoints(ET.fromstring(image))["speed"]) == count, "missing branches")
        audit(image)
    model = load_model(EXAMPLES / "metrics.json")
    del model["timeline"]
    model["language"] = "en"
    check(not ET.fromstring(render(model)[0]).findall("{*}circle"), "invented timeline")
    print("OK  unmodified frames, 2..6 branches, metrics without timeline")


def check_errors():
    cases = [
        ("independent", ("edges", 0, 1), "missing"),
        ("independent", ("rows", 0, "nodes", 0, "idle"), True),
        ("independent", ("rows", 2, "nodes", 0, "kind"), "split"),
        ("independent", ("rows", 0, "nodes", 0, "note"), "太长" * 20),
        ("independent", ("rows", 0, "nodes", 0, "id"), "book"),
        ("fanout", ("hub", "kind"), "mix"),
        ("fanout", ("branches", 0, "output", "view"), "guides"),
        ("fanout-four", ("branches", 0, "output", "id"), "speed"),
        ("aggregation", ("hub", "kind"), "switch"),
        ("comparison", ("states", 1, "selected"), "headphones"),
        ("comparison", ("states", 0, "selected"), "unknown"),
        ("pipeline", ("focus",), "missing"),
        ("pipeline", ("stages", 0, "label"), "溢出" * 12),
        ("metrics", ("total",), 15),
        ("metrics", ("parts", 0, "value"), True),
        ("metrics", ("unit",), "MB"),
        ("metrics", ("timeline", 1, "at"), 9),
        ("metrics", ("basis",), "unknown"),
    ]

    def reject(model, why):
        try:
            render(model)
        except ValueError:
            return
        raise ValueError(f"Invalid model accepted: {why}")

    for name, path, value in cases:
        model = load_model((ASSETS if name in LEGACY else EXAMPLES) / (name + ".json"))
        target = model
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        reject(model, (name, path))
    crossed = load_model(ASSETS / "independent.json")
    crossed["edges"][0][1], crossed["edges"][1][1] = "mediaA", "localA"
    reject(crossed, "crossing")
    model = load_model(EXAMPLES / "fanout.json")
    for branch in copy.deepcopy(model["branches"]):
        for node in branch.values():
            node["id"] += "2"
        model["branches"].append(branch)
    model["hub"]["label"] = "同一帧图像分为四路"
    reject(model, "branch intersects label")
    print(f"OK  {len(cases)+2} invalid models rejected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", type=Path, help="write separate SVG, JSON and 760px PNG copies")
    args = parser.parse_args()
    if args.preview:
        path = args.preview.resolve()
        check(ASSETS != path and ASSETS not in path.parents, "write review copies outside assets")
    check_examples(args.preview)
    check_variants()
    check_errors()
    if args.preview:
        from gallery import write_gallery
        write_gallery(args.preview, NEW, LEGACY)
