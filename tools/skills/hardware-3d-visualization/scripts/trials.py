"""Only complete, unchanged trials issued by hardware.py are eligible for removal."""

from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
import re
import stat

import privacy
from project import require
import workspace

if os.name == "posix":
    import fcntl

RUN = re.compile(r"trial-[0-9a-f]{32}")


@contextmanager
def _directory(name, parent=None):
    # Pin each directory while inspecting and removing entries. Never follow a link.
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def reading(*paths):
    """Keep a trial available while another command audits or consumes its output."""
    with ExitStack() as stack:
        for path in paths:
            if path is None or os.name != "posix":
                continue
            build = path.resolve()
            if build.name == "build" and RUN.fullmatch(build.parent.name):
                run = stack.enter_context(_directory(build.parent))
                fcntl.flock(run, fcntl.LOCK_SH | fcntl.LOCK_NB)
        yield


def _identity(folder, name):
    info = os.stat(name, dir_fd=folder, follow_symlinks=False)
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "unexpected file or link")
    return info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns


def _snapshot(folder):
    return {name: _identity(folder, name) for name in os.listdir(folder)}


def _read(folder, name, *, digest=False):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "unexpected file or link")
        if digest:
            return hashlib.file_digest(file, "sha256").hexdigest()
        require(info.st_size <= 32 * 1024**2, "oversized trial record")
        return file.read()


def _inspect(scratch, name, source, apply, before):
    with _directory(name, scratch) as run:
        try:
            fcntl.flock(run, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("trial in use") from None
        require(set(os.listdir(run)) == {"build", "receipt.json"}, "unregistered or extra files")
        info = os.stat("receipt.json", dir_fd=run, follow_symlinks=False)
        if before is not None and info.st_mtime_ns >= before:
            return None
        receipt = json.loads(_read(run, "receipt.json"))
        require(
            receipt.get("format") == "hardware-3d-trial-v1"
            and receipt.get("run") == name
            and re.fullmatch("[0-9a-f]{64}", receipt["source"]),
            "invalid trial record",
        )
        if source is not None and source != receipt["source"]:
            return None
        with _directory("build", run) as build:
            files = _snapshot(build)
            raw = _read(build, "manifest.json")
            require(hashlib.sha256(raw).hexdigest() == receipt["manifest"], "changed manifest")
            manifest = json.loads(raw)
            outputs = manifest["outputs"]
            require(
                manifest["status"] == "complete"
                and manifest["privacy"]["status"] == "passed"
                and isinstance(outputs, dict)
                and {"product.glb", "system.drawio", "scene.json"} <= outputs.keys() <= privacy.KNOWN
                and files.keys() == outputs.keys() | {"manifest.json"},
                "incomplete, unrecognized or changed file set",
            )
            for file, expected in outputs.items():
                require(_read(build, file, digest=True) == expected, "changed output")
            size = sum(item[2] for item in files.values()) + info.st_size
            if apply:
                require(
                    _snapshot(build) == files
                    and set(os.listdir(run)) == {"build", "receipt.json"}
                    and os.stat("receipt.json", dir_fd=run, follow_symlinks=False) == info
                    and os.path.samestat(
                        os.fstat(build), os.stat("build", dir_fd=run, follow_symlinks=False)
                    )
                    and os.path.samestat(
                        os.fstat(run), os.stat(name, dir_fd=scratch, follow_symlinks=False)
                    ),
                    "trial changed during inspection",
                )
                try:
                    # Only unlink verified files. A concurrent new file also blocks rmdir.
                    for file, signature in files.items():
                        require(_identity(build, file) == signature, "file changed before cleanup")
                        os.unlink(file, dir_fd=build)
                    os.rmdir("build", dir_fd=run)
                    os.unlink("receipt.json", dir_fd=run)
                    os.rmdir(name, dir_fd=scratch)
                except (OSError, ValueError) as exc:
                    raise RuntimeError(f"cleanup interrupted, inspect remaining files: {exc}") from exc
            return size


def clean(*, root=None, apply=False, before=None):
    scratch = workspace.HOME / "scratch"
    report = {"dryRun": not apply, "trials": [], "bytes": 0, "skipped": [], "errors": []}
    if not scratch.exists() and not scratch.is_symlink():
        return report
    require(
        not workspace.HOME.is_symlink() and not scratch.is_symlink(), "symlinked workspace or scratch"
    )
    require(os.name == "posix", "trial cleanup requires POSIX directory handles")
    source = workspace.project_id(root) if root is not None else None
    with _directory(scratch) as parent:
        for name in sorted(os.listdir(parent)):
            if not RUN.fullmatch(name):
                continue
            try:
                size = _inspect(parent, name, source, apply, before)
            except RuntimeError as exc:
                report["errors"].append({"run": name, "reason": str(exc)})
                break
            except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError) as exc:
                report["skipped"].append({"run": name, "reason": str(exc)})
                continue
            if size is not None:
                report["trials"].append({"run": name, "bytes": size})
                report["bytes"] += size
    return report
