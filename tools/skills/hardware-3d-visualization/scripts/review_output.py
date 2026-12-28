"""Isolate renderer caches and verify standalone review artifacts before promotion."""

import argparse
from contextlib import chdir, contextmanager
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import privacy
from project import require

_DIRS = (
    "HOME",
    "USERPROFILE",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "XDG_DATA_HOME",
    "BLENDER_USER_CONFIG",
    "BLENDER_USER_SCRIPTS",
    "BLENDER_USER_DATAFILES",
    "TMPDIR",
)


@contextmanager
def sandbox():
    """Two work levels contain the Poppler wrapper's relative ../../var/cache/fontconfig."""
    with TemporaryDirectory(prefix="hardware-review-") as tmp:
        cwd = Path(tmp).resolve() / "run" / "work"
        cwd.mkdir(parents=True)
        env = os.environ.copy()
        for key in _DIRS:
            path = cwd / key.lower()
            path.mkdir()
            env[key] = str(path)
        env.pop("HARDWARE_3D_FONT", None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        yield cwd, env


@contextmanager
def _engine():
    # These single-process CLI tools load bpy only after entering this context.
    with sandbox() as (cwd, env), chdir(cwd):
        old = {key: os.getenv(key) for key in _DIRS}
        try:
            os.environ.update({key: env[key] for key in _DIRS})
            yield
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


@contextmanager
def review_set(out, names, *, append=False):
    """Render only to a fresh sibling of the destination. Validate before exposing results."""
    target = Path(out).absolute()
    names = tuple(names)
    require(
        names
        and len(names) == len(set(names))
        and all(Path(n).name == n and n not in (".", "..") for n in names),
        "expected different flat review filenames",
    )
    require(not target.is_symlink(), "symlinked review output")
    require(not target.exists() or (append and target.is_dir()), "use a new review directory")
    for name in names:
        require(
            not (target / name).exists() and not (target / name).is_symlink(), "review output exists"
        )
    privacy.terms()
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".review-", dir=target.parent) as tmp:
        work = Path(tmp) / "output"
        work.mkdir()
        with _engine():
            yield work
        # Scan with the caller's original HOME, cwd and private terms path.
        privacy.require_clean(privacy.scan_review(work, names))
        if append and target.is_dir():
            # The library can add a second camera to a previous set. Never replace old views.
            for name in names:
                os.link(work / name, target / name)
        else:
            work.rename(target)


def pdf_page(src, out, page, size):
    """Generate a local reference image without writing caches beside the input PDF."""
    src, out = Path(src).resolve(strict=True), Path(out).absolute()
    require(src.is_file() and src.suffix.lower() == ".pdf", "expected a PDF")
    require(out.suffix.lower() == ".png" and page > 0 and 1 <= size <= 8192, "invalid PNG, page or size")
    require(not out.exists() and not out.is_symlink(), "use a new PNG filename")
    privacy.terms()
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp, sandbox() as (cwd, env):
        work = Path(tmp)
        subprocess.run(
            [
                "pdftoppm",
                "-f",
                str(page),
                "-singlefile",
                "-scale-to",
                str(size),
                "-png",
                src,
                work / "page",
            ],
            check=True,
            cwd=cwd,
            env=env,
        )
        privacy.require_clean(privacy.scan_review(work, ["page.png"]))
        os.link(work / "page.png", out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="action", required=True)
    pdf = cmd.add_parser("pdf", help="convert one PDF page with pdftoppm in a private work tree")
    pdf.add_argument("input", type=Path)
    pdf.add_argument("--page", type=int, default=1)
    pdf.add_argument("--size", type=int, default=1800, help="longest side in pixels")
    pdf.add_argument("--out", type=Path, required=True)
    sheet = cmd.add_parser("check-sheet", help="verify staged labels and PNG for connector-sheet.mjs")
    sheet.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "pdf":
            pdf_page(args.input, args.out, args.page, args.size)
        else:
            privacy.require_clean(privacy.scan_review(args.directory, ["labels.json", "sheet.png"]))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
