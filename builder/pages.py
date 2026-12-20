"""Keep public sources and the GitHub Pages site in a single Git revision."""

import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.request import urlopen

import yaml
from jinja2 import TemplateError

import kb_build
import release_sources
from content import Content, excluded, is_public, parse_source
from navigation import Navigation

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "Ethen-Cao/ethenslab"
BRANCH = "master"
ORIGIN = "https://ethen-cao.github.io"
PREFIX = "/ethenslab"
URL = ORIGIN + PREFIX + "/"
VERSION = "wiki-version.txt"
LOCAL_ONLY = ("migration/", "build/", "work/", "tests/ui/", "kb-source/inbox/", "design/diagrams.local")


def prepare(site):
    """Check the release boundary and produce a stable, publicly verifiable version."""
    if (site / ".kb-output").read_text() != "public":
        raise ValueError("拒绝发布预览站")
    if f'data-site-root="{PREFIX}/"' not in (site / "index.html").read_text(encoding="utf-8"):
        raise ValueError("站点项目路径不符")
    docs = json.loads((site / "kb-index.json").read_text(encoding="utf-8"))["documents"]
    if not docs or any(d["status"] == "draft" or excluded(d["source_path"])
                       or not d["url"].startswith(PREFIX + "/") for d in docs):
        raise ValueError("公开索引为空，含草稿、收件箱或错误的项目路径")
    sha = hashlib.sha256()
    for path in sorted(site.rglob("*")):
        name = path.relative_to(site).as_posix()
        if path.is_symlink():
            raise ValueError(f"发布包中含符号链接 {name}")
        if path.is_dir() or name == ".kb-output":
            continue
        if excluded(name) or name == VERSION or path.suffix.lower() == ".md":
            raise ValueError(f"不应出现在发布包中的文件 {name}")
        sha.update(name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    version = sha.hexdigest()
    (site / VERSION).write_text(version + "\n", encoding="ascii")
    (site / ".nojekyll").touch()
    print(f"发布范围 · {len(docs)} 份文档 · 版本 {version[:12]} · {URL}", flush=True)
    return version


def build(*, dry_run=False):
    """Validate the complete Pages tree before replacing the last good copy."""
    src = ROOT / "kb-source"
    out = ROOT / ("build/pages/ethenslab" if dry_run else "docs")
    kb_build.validate_destination(src, out, "public")
    if (out / "CNAME").exists():
        raise ValueError("已有自定义域名，请先核对 CNAME 和项目路径")
    groups = release_sources.public_files(ROOT)
    content = Content(src, PREFIX, False, False)
    content.load()
    nav = Navigation(content.docs)
    redirects = kb_build.plan_outputs(nav, content)

    def finalize(candidate):
        prepare(candidate)
        if not dry_run:
            release_sources.write_rules(groups)
            if (ROOT / ".git").exists():
                check_sources(groups)
                verify_included("docs/" + path.relative_to(candidate).as_posix()
                                for path in candidate.rglob("*") if path.is_file())

    def render(candidate):
        try:
            kb_build.generate(content, nav, redirects, ORIGIN, candidate)
        except TemplateError as exc:
            raise ValueError(f"渲染模板失败 {exc}") from exc

    kb_build.install(out, src, "public", render, finalize=finalize)
    print(f"已构建 {out}", flush=True)
    return (out / VERSION).read_text(encoding="ascii").strip()


def git(repo, *args, stdin=None, ok=(0,)):
    # A caller may be inside another repository's hook or using a private index.
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE"):
        env.pop(key, None)
    proc = subprocess.run(["git", *args], cwd=repo, env=env, input=stdin, stdout=subprocess.PIPE, text=True)
    if proc.returncode not in ok:
        raise RuntimeError(f"Git 操作失败（退出码 {proc.returncode}），请查看上方信息")
    return proc.stdout.rstrip("\n")


def destination():
    remote = git(ROOT, "remote", "get-url", "--push", "--all", "origin")
    allowed = ("git@github.com:", "https://github.com/", "ssh://git@github.com/")
    if remote.lower().removesuffix(".git") not in {base + PROJECT.lower() for base in allowed}:
        raise ValueError(f"发布目标应为 GitHub 上的 {PROJECT}，请检查 origin 的推送地址")
    return remote


def paths(*args):
    return set(git(ROOT, "--no-optional-locks", *args).split("\0")) - {""}


def verify_included(names):
    # check-ignore returns 1 if no files match, which is the desired outcome.
    ignored = git(ROOT, "check-ignore", "--no-index", "-z", "--stdin",
                  stdin="".join(name + "\0" for name in names), ok=(0, 1))
    if ignored:
        example = ignored.split("\0", 1)[0]
        raise ValueError(f"Git 忽略了 {example}，请核对提交范围和忽略规则")


def check_sources(groups):
    """A .gitignore cannot protect a file already present in Git's index."""
    expected = {(directory.relative_to(ROOT) / name).as_posix()
                for directory, names in groups.items() for name in names | {".gitignore"}}
    visible = paths("ls-files", "-co", "--exclude-standard", "-z", "--", "kb-source", "design",
                    "build", "migration", "work", "tests/ui")
    extra = {p for p in visible - expected if os.path.lexists(ROOT / p)}
    if extra:
        example = sorted(extra)[0]
        raise ValueError(f"Git 仍会收录非公开文件 {example}。请检查忽略规则，"
                         "已跟踪的文件可用 git rm --cached -- <路径> 仅从索引移除，再重新构建")
    if expected - visible:
        raise ValueError(f"Git 遗漏公开文件 {min(expected - visible)}，请检查忽略规则")


def check_branch():
    if not (ROOT / ".git").exists() or git(ROOT, "branch", "--show-current") != BRANCH:
        raise ValueError(f"请在本仓库的 {BRANCH} 分支发布")
    gitdir = Path(git(ROOT, "rev-parse", "--absolute-git-dir"))
    if any((gitdir / item).exists() for item in ("MERGE_HEAD", "REVERT_HEAD", "CHERRY_PICK_HEAD",
                                                "rebase-merge", "rebase-apply", "sequencer")):
        raise ValueError("请先完成当前的 Git 合并、变基或拣选操作")
    if paths("ls-files", "-u", "-z"):
        raise ValueError("请先解决 Git 合并冲突")
    staged = paths("diff", "--cached", "--no-renames", "--name-only", "-z")
    unstaged = paths("diff", "--no-renames", "--name-only", "-z") | paths("ls-files", "-o", "--exclude-standard", "-z")
    if staged & unstaged:
        raise ValueError("存在部分暂存的文件，先处理暂存区再发布，以免改写已选内容")


def check_pending(base, head):
    # A local-only file may have been committed and then removed before HEAD.
    records = git(ROOT, "log", "--format=", "--raw", "--no-abbrev", "--no-renames", "-z",
                  "--diff-merges=first-parent", "--diff-filter=ACMT", f"{base}..{head}").split("\0")
    names = set(records[1::2])
    verify_included(names)
    for raw, name in zip(records[::2], records[1::2]):
        if name.startswith(LOCAL_ONLY):
            raise ValueError(f"未推送的本地提交包含本机文件 {name}")
        if name.startswith("kb-source/") and name.endswith(".md") and name != "kb-source/AGENTS.md":
            oid = raw.split()[3]
            try:
                meta, _, _ = parse_source(git(ROOT, "cat-file", "blob", oid).lstrip("\ufeff"))
            except (yaml.YAMLError, ValueError) as exc:
                raise ValueError(f"未推送的本地提交中文档头无效 {name}") from exc
            if not is_public(meta):
                raise ValueError(f"未推送的本地提交包含未公开文档 {name}，请核查提交历史")


def changes():
    return git(ROOT, "--no-optional-locks", "status", "--porcelain=v1", "--no-renames",
               "--untracked-files=all", "-z").split("\0")[:-1]


def snapshot():
    # An edit to an already modified file won't change its porcelain status.
    files = paths("ls-files", "-co", "--exclude-standard", "-z")
    result = {}
    for name in files:
        try:
            info = (ROOT / name).lstat()
        except FileNotFoundError:  # tracked deletion
            continue
        if name.startswith(LOCAL_ONLY):
            raise ValueError(f"Git 仍会收录本机文件 {name}，请核对忽略规则和暂存区")
        result[name] = (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return result


def push_site(version, *, assume_yes):
    check_branch()
    before = snapshot()
    remote = destination()
    ref = f"refs/heads/{BRANCH}"
    result = git(ROOT, "ls-remote", "--exit-code", remote, ref)
    base = result.split()[0]
    head = git(ROOT, "rev-parse", "HEAD")
    if base != head:
        try:
            git(ROOT, "merge-base", "--is-ancestor", base, head)
        except RuntimeError as exc:
            raise ValueError(f"远端 {BRANCH} 有新提交，请先同步并解决分歧后再发布") from exc
        check_pending(base, head)

    rows = changes()
    if not rows and base == head:
        print("源码和网页均无变化，跳过提交和推送。")
        return head
    ahead = git(ROOT, "rev-list", "--count", f"{base}..{head}")
    print(f"当前仓库 {BRANCH} · 已有 {ahead} 个本地提交待推送 · 将提交全部未忽略的变更")
    for label, group in (("网页", [r for r in rows if r[3:].startswith("docs/")]),
                         ("源码和其他文件", [r for r in rows if not r[3:].startswith("docs/")])):
        print(f"{label} {len(group)} 个文件（含 {sum('D' in r[:2] for r in group)} 个删除）")
    prompt = f"确认提交并推送到 {PROJECT} 的 {BRANCH} 分支？[y/N] "
    if not assume_yes and input(prompt).strip().lower() not in {"y", "yes"}:
        print("已取消，未暂存、提交或推送。")
        return None
    check_branch()
    if rows != changes() or before != snapshot() or git(ROOT, "rev-parse", "HEAD") != head:
        raise ValueError("确认期间工作区发生变化，请重新发布")
    if rows:
        git(ROOT, "add", "-A", "--", ".")
        ignored = paths("ls-files", "-ci", "--exclude-standard", "-z")
        if ignored:
            raise ValueError(f"暂存区含忽略文件 {min(ignored)}，已停止提交，请检查暂存区")
        actual = paths("ls-files", "-z", "--", "docs")
        expected = {p.relative_to(ROOT).as_posix() for p in (ROOT / "docs").rglob("*") if p.is_file()}
        if not expected or actual != expected or git(ROOT, "show", f":docs/{VERSION}") != version:
            raise ValueError("暂存区网页与构建结果不一致，已停止提交")
        if before != snapshot() or git(ROOT, "diff", "--name-only"):
            raise ValueError("暂存期间工作区发生变化，请核查暂存区后重试")
        tree = git(ROOT, "write-tree")
        git(ROOT, "commit", "-q", "-m", f"Publish wiki {version[:12]}")
        if git(ROOT, "rev-parse", "HEAD^{tree}") != tree or git(ROOT, "show", "-s", "--format=%P", "HEAD") != head:
            raise ValueError("实际提交与已确认内容不一致，已停止推送，请核查本地提交")
    revision = git(ROOT, "rev-parse", "HEAD")
    if destination() != remote:
        raise ValueError("推送地址已变化，请核查 origin")
    git(ROOT, "push", "--no-follow-tags", "origin", f"{revision}:{ref}")
    print(f"已推送 {revision[:12]}，正在核对线上版本。", flush=True)
    return revision


def wait_for_site(version, revision, timeout=300):
    """A successful push alone says nothing about the deployed content."""
    deadline = time.monotonic() + timeout
    address = f"{URL}{VERSION}?v={version}"
    reason = "版本尚未更新"
    while True:
        try:
            with urlopen(address, timeout=10) as response:
                if response.read(128).strip() == version.encode("ascii"):
                    print(f"GitHub Pages 已上线 · {URL} · {version[:12]}")
                    return
                reason = "线上版本与本次发布包不同"
        except (OSError, HTTPException) as exc:
            reason = str(exc)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError(f"远端已有提交 {revision[:12]}，暂未确认上线（{reason}）。"
                               f"请查看 https://github.com/{PROJECT}/actions")
        time.sleep(min(5, remaining))
