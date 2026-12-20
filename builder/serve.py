#!/usr/bin/env python3
"""Serve a built knowledge base on loopback, revalidating cached files on each visit."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]


class LocalHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        # A cached HTML page can still point to an obsolete version of kb.js.
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404)


class PreviewHandler(LocalHandler):
    """Add live reload only to the watch server's in-memory copy of kb.js."""

    def send_head(self):
        revision = self.server.revision
        if self.path == "/__wiki_revision":
            self.send_response_only(204)  # Keep polling out of the request log.
            self.send_header("X-Wiki-Revision", revision or "")
            self.end_headers()
            return None
        if not revision:
            self.send_error(503, "Preview unavailable. See the build log.")
            return None
        # HTTP dates have one-second resolution. Two saves can be closer than that.
        del self.headers["If-Modified-Since"]
        if self.path.partition("?")[0] != "/assets/kb.js":
            return super().send_head()
        try:
            script = (Path(self.directory) / "assets/kb.js").read_bytes()
        except OSError:
            self.send_error(404)
            return None
        script += b"""
setInterval(async () => {
  if (document.hidden) return;
  try {
    const r = await fetch("/__wiki_revision", {method: "HEAD", cache: "no-store"});
    const revision = r.headers.get("X-Wiki-Revision");
    if (revision && revision !== "%s") location.reload();
  } catch {} // The local server may be restarting.
}, 1000);
""" % revision.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/javascript; charset=utf-8")
        self.send_header("Content-Length", str(len(script)))
        self.end_headers()
        return BytesIO(script)


def input_state():
    """Track replacements, creations and deletions without reading attachment data."""
    state = {}
    for base in ("kb-source", "design", "builder"):
        for directory, dirs, files in os.walk(ROOT / base):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d.casefold() not in
                       {"inbox", "agents.md", "__pycache__"}]
            for name in files:
                if name.startswith(".") or name.casefold() == "agents.md" or name.endswith(("~", ".pyc")):
                    continue
                path = Path(directory) / name
                try:
                    info = path.lstat()
                except FileNotFoundError:  # An editor replaced a file during the scan.
                    continue
                state[path] = (info.st_mtime_ns, info.st_size, info.st_ino)
    return state


def _ready(root, mode):
    marker = root / ".kb-output"
    return (not root.is_symlink() and marker.is_file() and marker.read_text(encoding="utf-8") == mode
            and (root / "index.html").is_file())


def watch_preview(rebuild, port=8000):
    """Keep serving the last successful atomic build while the next one runs."""
    root = ROOT / "build/preview"
    handler = partial(PreviewHandler, directory=str(root))
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        server.revision = str(time.time_ns()) if _ready(root, "preview") else None

        def refresh():
            try:
                rebuild()
                if not _ready(root, "preview"):
                    raise ValueError("未生成完整的预览站点")
            except Exception as exc:
                state = "保留上次预览" if server.revision else "暂无可用预览"
                print(f"构建失败，{state}。修正并保存后自动重试。{exc}", file=sys.stderr, flush=True)
            else:
                server.revision = str(time.time_ns())
                print("预览已更新", flush=True)

        built = previous = input_state()
        refresh()
        print(f"预览 http://127.0.0.1:{server.server_port}/  正在监听文件，按 Ctrl+C 停止", flush=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            while True:
                time.sleep(0.45)
                current = input_state()
                # Require two equal scans. Take the baseline before rendering so
                # a concurrent save during a long diagram render isn't lost.
                if current == previous and current != built:
                    built = current
                    refresh()
                previous = current
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="Include local drafts (port 8000 instead of 8001)")
    parser.add_argument("--port", type=int, help="Override the local port")
    args = parser.parse_args()
    root = ROOT / "build" / ("preview" if args.preview else "site")
    mode = "preview" if args.preview else "public"
    if not _ready(root, mode):
        parser.error(f"找不到对应的构建结果 {root}，请先构建站点")
    port = args.port if args.port is not None else (8000 if args.preview else 8001)
    handler = partial(LocalHandler, directory=str(root))
    try:
        with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
            print(f"{mode} http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
