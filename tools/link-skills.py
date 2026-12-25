#!/usr/bin/env python3
"""Link repository-owned skills into Codex without replacing existing installations."""

import argparse
import os
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report missing or conflicting links without writing")
    args = parser.parse_args()
    home = Path(os.environ.get("CODEX_HOME") or "~/.codex").expanduser()
    target = home / "skills"
    root = Path(__file__).resolve().parent / "skills"
    sources = sorted(p for p in root.iterdir() if not p.name.startswith(".")
                     and not p.is_symlink() and (p / "SKILL.md").is_file())
    if not sources or target.resolve() == root:
        parser.error("missing skill sources or target is the repository skill directory")

    missing = []
    conflicts = []
    for source in sources:
        link = target / source.name
        if link.is_symlink():
            try:
                if link.resolve(strict=True) == source:
                    continue
            except (OSError, RuntimeError):
                pass
        elif not link.exists():
            missing.append((link, source))
            continue
        conflicts.append(link)

    for link in conflicts:
        print(f"Conflict, left unchanged: {link}", file=sys.stderr)
    if conflicts or args.check:
        for link, source in missing:
            print(f"Missing: {link} -> {source}", file=sys.stderr)
        if conflicts or missing:
            return 1
    elif missing:
        target.mkdir(parents=True, exist_ok=True)
        for link, source in missing:
            link.symlink_to(source, target_is_directory=True)
            print(f"Linked {link} -> {source}")
    print(f"{len(sources)} repository skills linked in {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
