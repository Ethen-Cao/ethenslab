"""Build a portable local review page. Production artifacts remain standalone SVG."""
import base64
import json
from pathlib import Path


def write_gallery(directory, names, original):
    def uri(file):
        media = "image/svg+xml" if file.suffix == ".svg" else "application/json"
        return "data:" + media + ";base64," + base64.b64encode(file.read_bytes()).decode()

    def item(name, variant, caption):
        path = directory / variant / name
        data = path.with_suffix(".json")
        model = json.loads(data.read_text(encoding="utf-8"))
        views = [(caption, name, uri(path.with_suffix(".svg")))]
        for i, step in enumerate(model.get("steps", []), 1):
            key = name + "-" + step["id"]
            views.append((f"步骤 {i}", key, uri(directory / "steps" / (key + ".svg"))))
        return {"name": name, "title": model["title"], "description": model["description"],
                "source": uri(data), "layout": model.get("layout", "classic"), "views": views}

    entries = [item(name, "examples", "全貌") for name in names]
    for name in original:
        classic = item(name, "classic", "经典分层")
        light = item(name, "layered", "浅色分层")
        classic["alt"] = light
        entries.append(classic)
    template = Path(__file__).resolve().parents[1] / "assets" / "preview.html"
    content = json.dumps(entries, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    (directory / "index.html").write_text(template.read_text(encoding="utf-8").replace("__GALLERY__", content),
                                         encoding="utf-8")
