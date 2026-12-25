"""Check that the bundled diagrams match their source and intended paths."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from render import render

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def endpoints(svg, start):
    graph = {}
    for node in ET.fromstring(svg).iter():
        if "data-from" in node.attrib:
            graph.setdefault(node.get("data-from"), []).append(node.get("data-to"))

    def walk(name):
        if name not in graph:
            return {name}
        return set().union(*(walk(child) for child in graph[name]))

    return walk(start)


def check_examples():
    expected = {
        "independent": {"book": {"outA"}, "player": {"outB"}},
        "cast": {"song": {"mainOut"}, "notice": {"rearOut"}},
        "mirror": {"book": {"outA", "outB"}, "nav": {"outA"}, "message": {"outB"}},
        "switch": {"old": {"ea"}, "new": {"ed"}},
        "camera": {"sensor": {"cluster", "console"}},
    }
    for name, paths in expected.items():
        source = ASSETS / (name + ".json")
        model = json.loads(source.read_text(encoding="utf-8"))
        image, _, _ = render(model)
        if source.with_suffix(".svg").read_bytes() != image:
            raise ValueError(f"Outdated SVG for {name}")
        for start, ends in paths.items():
            if endpoints(image, start) != ends:
                raise ValueError(f"{name}: unexpected destination for {start}")
        print(f"OK  {name}")


def check_errors():
    for case in ("dangling", "idle", "mix", "length", "crossing", "duplicate"):
        model = json.loads((ASSETS / "independent.json").read_text(encoding="utf-8"))
        nodes = model["rows"][0]["nodes"]
        if case == "dangling":
            model["edges"][0][1] = "missing"
        elif case == "idle":
            nodes[0]["idle"] = True
        elif case == "mix":
            model["rows"][2]["nodes"][0]["kind"] = "split"
        elif case == "length":
            nodes[0]["note"] = "超过可用列宽的技术说明" * 4
        elif case == "crossing":
            model["edges"][0][1], model["edges"][1][1] = "mediaA", "localA"
        else:
            nodes[0]["id"] = nodes[1]["id"]
        try:
            render(model)
        except ValueError:
            continue
        raise ValueError(f"Invalid model accepted: {case}")
    print("OK  invalid inputs")


if __name__ == "__main__":
    check_examples()
    check_errors()
