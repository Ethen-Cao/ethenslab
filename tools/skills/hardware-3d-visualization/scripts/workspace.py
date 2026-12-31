"""Local storage layout. Looking up paths never initializes or migrates a workspace."""

from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

DEFAULT = Path(__file__).resolve().parents[1] / ".local"
# Freeze a relative override before Blender changes the working directory.
HOME = Path(os.path.abspath(os.getenv("HARDWARE_3D_HOME") or DEFAULT))
AREAS = ("env", "connectors", "projects", "cache", "scratch", "archive")
TOOLS = ("cad", "blender", "web", "lint")


def roots():
    return (HOME,) if HOME == DEFAULT else (HOME, DEFAULT)


def environment(name):
    """Prefer an installed environment, retaining interpreter symlinks inside venvs."""
    if name not in TOOLS:
        raise ValueError("unknown local environment")
    for root in roots():
        for base in (root / "env", root):
            path = base / name
            if name == "web":
                if (path / "node_modules").is_dir():
                    return path
            else:
                program = path / "bin" / ("ruff" if name == "lint" else "python")
                if program.is_file() and os.access(program, os.X_OK):
                    return path
    return HOME / "env" / name


def _directory(path):
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise ValueError(f"expected a directory without symlinks: {path}")
    return path


def describe(*, initialize=False, key=None):
    areas = {name: HOME / name for name in AREAS}
    if initialize:
        for path in (HOME, *areas.values()):
            _directory(path)
        for path in areas.values():
            path.mkdir(parents=True, exist_ok=True)
    paths = {"home": HOME, **areas, **{k: environment(k) for k in TOOLS}}
    return str(paths[key]) if key else json.dumps(paths, default=str, ensure_ascii=False, indent=2)


def source(path):
    """An existing explicit path always wins. Allow a short name for projects/NAME/src."""
    if not path.exists() and len(path.parts) == 1 and path.name not in ("", ".."):
        candidate = HOME / "projects" / path.name / "src"
        if candidate.is_dir():
            return candidate.resolve()
    return path.resolve(strict=True)


def destination(root, trial):
    """Reserve a private trial or select a fresh final destination. Never rotate a project."""
    _directory(HOME)
    if trial:
        scratch = _directory(HOME / "scratch")
        run = scratch / ("trial-" + uuid4().hex)
        run.mkdir(mode=0o700, parents=True, exist_ok=False)
        return run / "build"
    name = root.parent.name if root.name == "src" else root.name
    if not name:
        raise ValueError("use --out to specify an output directory")
    base = _directory(HOME / "projects")
    # source() resolves ancestors. Check HOME and projects themselves before following any links.
    resolved_base = base.resolve()
    if root.name == "src" and root.parent != resolved_base and root.is_relative_to(resolved_base):
        target = root.parent / "final"
    else:
        target = _directory(base / name) / "final"
    if target.exists() or target.is_symlink():
        raise ValueError(f"{target} already exists. Choose a fresh --out directory.")
    return target


def project_id(root):
    return sha256(os.fsencode(root.resolve())).hexdigest()


def seal(out, root):
    """Register a trial only after the complete build has passed its normal audit."""
    run = out.parent
    if run.parent != HOME / "scratch" or out.name != "build":
        raise ValueError("unexpected trial path")
    receipt = {
        "format": "hardware-3d-trial-v1",
        "run": run.name,
        "source": project_id(root),
        "manifest": sha256((out / "manifest.json").read_bytes()).hexdigest(),
    }
    with (run / "receipt.json").open("x", encoding="utf-8") as file:
        json.dump(receipt, file)
