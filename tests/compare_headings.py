"""Compare a VS Code Markdown rendering capture with the website heading IDs."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'builder'))
from content import Content, Doc, read_source, headings


def compare(root, capture):
    ids = json.loads(capture.read_text(encoding="utf-8"))
    content = Content(root, "", True, False)
    content.load()
    if ids.keys() != content.docs.keys():
        raise ValueError("VS Code 与站点的文档集合不一致")
    issues = []
    for name, editor in ids.items():
        meta, body, _ = read_source(root / name)
        tokens = content.md.parse(body)
        # Include local indexes for this comparison. The website generates its own list.
        doc = Doc(name, "", meta["title"], name.endswith("README.md"), meta)
        headings(doc, tokens)
        web = [t.attrGet("id") for t in tokens if t.type == "heading_open"]
        if web != editor:
            issues.append(dict(source=name, editor=editor, website=web))
    print(json.dumps(dict(documents=len(ids), headings=sum(map(len, ids.values())), issues=issues),
                     ensure_ascii=False, indent=2))
    if issues:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    compare(args.root.resolve(), args.capture)
