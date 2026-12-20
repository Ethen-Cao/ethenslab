"""Batch-render only the diagram fences selected for this build, entirely offline."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent / "tools"
MERMAID = TOOLS / "mermaid/mermaid-11.12.0.min.js"
PLANTUML = TOOLS / "plantuml/plantuml.jar"
LANGUAGES = {"mermaid": "Mermaid", "plantuml": "PlantUML", "puml": "PlantUML"}


def legacy_source(kind, source):
    """Recognize old Markdown exports in --legacy-preview only."""
    if kind == "PlantUML":
        if r"\-\>" in source or r"\--\>" in source:
            source = re.sub(r"\\([-<>#_*\[\]])", r"\1", source)
        return re.sub(r"@enduml\s+@enduml\s*\Z", "@enduml\n", source)
    # 'call' is reserved in Mermaid 11. Avoid treating numbered, multiline
    # flowchart labels as Markdown ordered lists when using SVG text.
    if "classDef call " in source and "kb_call" not in source:
        source = re.sub(r"(?<=classDef )call\b|(?<=:::)call\b", "kb_call", source)
    return re.sub(r'"(?=\d+\. [^"\n]*<br\s*/?>)', '"\u200b', source)


@dataclass(frozen=True)
class Diagram:
    kind: str
    source: str
    where: str
    path: str

    @classmethod
    def from_fence(cls, info, source, where, legacy=False):
        words = info.split(maxsplit=1)
        name = words[0].lower() if words else ""
        if name == "planuml":
            if not legacy:
                raise ValueError(f"{where}: 图块语言 planuml 拼写错误，请改用 plantuml")
            name = "plantuml"
        kind = LANGUAGES.get(name)
        if not kind:
            return None
        if legacy:
            source = legacy_source(kind, source)
        digest = hashlib.sha256(source.encode()).hexdigest()[:24]
        return cls(kind, source, where, f"assets/diagrams/{kind.lower()}-{digest}.svg")

    def image(self, prefix, heading):
        url = html.escape(f"{prefix}/{self.path}")
        alt = html.escape(f"{heading} · {self.kind} 图")
        return f'<figure class="diagram"><img src="{url}" alt="{alt}" loading="lazy"></figure>\n'

    def error(self, message):
        return ValueError(f"{self.where}: {self.kind} 图渲染失败，{message}")


def read_svg(path: Path):
    """Apply the same static SVG policy to generated diagrams and local illustrations."""
    data = path.read_text(encoding="utf-8-sig")
    if re.search(r"<!ENTITY|<\?xml-stylesheet|@import", data, re.I):
        raise ValueError("SVG 包含外部依赖")
    root = ET.fromstring(data)
    if root.tag.split("}")[-1] != "svg":
        raise ValueError("SVG 根节点不正确")
    for element in root.iter():
        tag = element.tag.split("}")[-1].lower()
        if tag in {"script", "foreignobject", "iframe", "object", "embed", "animate", "set"}:
            raise ValueError(f"SVG 不能包含 {tag}")
        for key, val in element.attrib.items():
            key = key.split("}")[-1].lower()
            if key.startswith("on") or (key in {"src", "href", "base"} and not val.strip().startswith("#")):
                raise ValueError(f"SVG 含脚本或外部引用 {key}")
    for resource in re.findall(r"url\(([^)]*)\)", data, flags=re.I):
        if not resource.strip(" \t\r\n\"'").startswith("#"):
            raise ValueError("SVG 只能引用图内资源")
    return root


def check_palette(svg, item):
    """Check the actual rendered PlantUML output, including gradients and inline CSS."""
    keys = {"fill", "stroke", "color", "background", "background-color",
            "stop-color", "flood-color", "lighting-color"}
    allowed = {"#000", "#000000", "#fff", "#ffffff", "none", "black", "white", "transparent"}
    for element in svg.iter():
        if element.tag.split("}")[-1].lower() == "style":
            raise item.error("plain 图不允许额外的样式表")
        attrs = list(element.items())
        for rule in element.get("style", "").split(";"):
            name, _, value = rule.partition(":")
            attrs.append((name.strip(), value))
        for key, color in attrs:
            if key.lower() in keys and color.strip().lower() not in allowed:
                raise item.error(f"不符合 plain 黑白主题的颜色 {key}={color}")


def run_batch(command, directory, batch, **kwargs):
    try:
        return subprocess.run(command, cwd=directory, stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=30 + len(batch) * 2, **kwargs)
    except subprocess.TimeoutExpired as exc:
        raise batch[0].error(f"本批 {len(batch)} 张图超时") from exc
    except OSError as exc:
        raise batch[0].error(str(exc)) from exc


def chrome_binary():
    candidates = ("google-chrome", "chromium", "chromium-browser", "google-chrome-stable")
    if "KB_CHROME" in os.environ:
        candidates = (os.environ["KB_CHROME"],)
    return next((path for name in candidates if (path := shutil.which(name))), None)


def mermaid(batch, directory):
    chrome = chrome_binary()
    if not chrome:
        raise batch[0].error("找不到 Chrome 或 Chromium，请设置 KB_CHROME")
    if not MERMAID.is_file():
        raise batch[0].error(f"缺少本地脚本 {MERMAID}")
    shutil.copyfile(MERMAID, directory / "mermaid.min.js")
    shutil.copyfile(HERE / "render_mermaid.js", directory / "render.js")
    # Fences are text, never interpolated into executable JavaScript or markup.
    data = json.dumps([[Path(d.path).stem, d.source] for d in batch], ensure_ascii=False)
    page = directory / "render.html"
    page.write_text(f"""<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'unsafe-inline'">
<body><div hidden id="input">{html.escape(data, quote=False)}</div>
<script src="mermaid.min.js"></script><script src="render.js"></script>""", encoding="utf-8")
    proc = run_batch([
        str(Path(chrome).resolve()), "--headless", "--disable-background-networking",
        "--disable-component-update", "--disable-sync", "--disable-extensions", "--no-first-run",
        "--no-default-browser-check", "--disable-dev-shm-usage", "--host-resolver-rules=MAP * ~NOTFOUND",
        f"--user-data-dir={directory / 'profile'}", "--dump-dom", "--virtual-time-budget=60000", page.as_uri()
    ], directory, batch)
    output = re.search(r'<pre id="result">(.*?)</pre>', proc.stdout, re.S)
    if proc.returncode or not output:
        raise batch[0].error("Chrome 未返回绘图结果。" + proc.stderr.strip()[-600:])
    try:
        results = json.loads(html.unescape(output[1]))
    except json.JSONDecodeError as exc:
        raise batch[0].error("Chrome 返回了无效的绘图结果") from exc
    if len(results) != len(batch):
        raise batch[0].error("Chrome 返回的图数与输入不一致")
    for diagram, result in zip(batch, results, strict=True):
        if "error" in result:
            raise diagram.error(result["error"][:600])
        (directory / Path(diagram.path).name).write_text(result["svg"], encoding="utf-8")


def plantuml_source(diagram, *, require_theme=False):
    """Apply one plain policy. Short Markdown snippets may inherit the theme."""
    # Strip inline and multiline comments before looking for directives.
    # Preserve quoted strings, line numbers, and ordinary annotations such as @Endpoint.
    def strip_comment(match):
        if not match[0].startswith("/'"):
            return match[0]
        if not match[0].endswith("'/"):
            raise diagram.error("多行注释未闭合")
        return " " + "\n" * match[0].count("\n")

    source = re.sub(r"""(?m)^[ \t]*'.*$|"(?:[^"\\\n]|\\.)*"|/'[\s\S]*?(?:'/|\Z)""",
                    strip_comment, diagram.source.strip())
    markers = re.findall(r"(?im)^[ \t]*([@\\](?:start\w+|enduml))\b", source)
    if markers:
        block = re.search(r"(?im)^[ \t]*@startuml\b.*\n([\s\S]*?)^[ \t]*@enduml\b", source)
        if not block or [m.lower() for m in markers] != ["@startuml", "@enduml"]:
            raise diagram.error("每个图块应包含一对 @startuml 和 @enduml，或省略两者")
        outside = source[:block.start()] + source[block.end():]
        if re.sub(r"(?m)^[ \t]*'.*$", "", outside).strip():
            raise diagram.error("图块外只允许注释和空行")
        # Never accept output filenames from Markdown.
        source = block[1]
    theme, content = False, False
    body = []
    for number, raw in enumerate(source.splitlines(), 1 + bool(markers)):
        rule = raw.strip()
        if not rule or rule.startswith("'"):
            body.append(raw)
            continue
        if re.search(r"(?:https?|ftp|file)://|@import\b|<\s*(?:img|image)\b|\[\[|"
                     r"%\s*(?:load_\w+|file_exists|getenv|dirpath|filename|call_user_func|invoke_procedure)\s*\(",
                     rule, re.I):
            raise diagram.error(f"第 {number} 行，离线图源禁止外部链接、图片和本地输入")
        if rule == "!theme plain" and not theme and not content:
            theme = True
            continue
        if require_theme and not theme:
            raise diagram.error(f"第 {number} 行，请在图源开头设置 !theme plain")
        # Quoted labels and text after ':' may contain C#, IRQ #1, #define, etc.
        syntax = re.sub(r'"(?:[^"\\]|\\.)*"', '""', rule).partition(":")[0]
        # Pure numbers may be issue/IRQ identifiers. Actual SVG colors are
        # independently checked after rendering, including numeric hex colors.
        color = re.search(r"(?<!\w)#(?!(?:\d+|define|include|pragma|if|ifdef|ifndef|elif|else|endif|"
                          r"undef|error|warning|line|embed|elifdef|elifndef)\b)"
                          r"(?:[a-f0-9]{3,4}|[a-f0-9]{6}|[a-f0-9]{8}|[a-z][a-z0-9]*)"
                          r"(?=\s*(?:$|[{}\],;/|\\-]))", syntax, re.I)
        if (rule.startswith("!") or re.match(r"(?:skinparam|skin|shadowing)\b", rule, re.I)
                or re.search(r"<(?:style|color|back|font)\b", rule, re.I) or color):
            raise diagram.error(f"第 {number} 行，仅允许 !theme plain，禁止颜色、样式和外部指令")
        body.append(raw)
        content = True
    if not content:
        raise diagram.error("代码块缺少图的内容")
    text = "\n".join(body).strip()
    return f"@startuml\n!theme plain\n{text}\n@enduml\n"


def plantuml(batch, directory):
    jar = Path(os.environ.get("KB_PLANTUML_JAR", PLANTUML)).resolve()
    if not jar.is_file():
        raise batch[0].error(f"找不到 {jar}，请设置 KB_PLANTUML_JAR")
    if not shutil.which("java"):
        raise batch[0].error("找不到 Java，请安装 Java 并加入 PATH")
    for i, diagram in enumerate(batch):
        (directory / f"d{i}.puml").write_text(plantuml_source(diagram), encoding="utf-8")
    proc = run_batch([
        "java", "-Djava.awt.headless=true", "-DPLANTUML_SECURITY_PROFILE=SANDBOX", "-jar", str(jar),
        "-charset", "UTF-8", "-tsvg", "-nometadata", "--no-error-image", "-nbthread", "3", "."
    ], directory, batch, env={**os.environ, "PLANTUML_SECURITY_PROFILE": "SANDBOX"})
    for i, diagram in enumerate(batch):
        svg = directory / f"d{i}.svg"
        if (directory / f"d{i}_001.svg").exists():
            raise diagram.error("每个图块只支持一张图，请分开书写")
        if not svg.is_file() or svg.is_symlink():
            detail = next((line for line in proc.stderr.splitlines() if f"d{i}.puml" in line), "")
            line = re.search(r"Error line (\d+)", detail)
            if line:
                offset = int(line[1]) - int("@startuml" not in diagram.source.lower()) - int("!theme plain" not in diagram.source)
                raise diagram.error(f"请检查图块内容的第 {max(1, offset)} 行")
            raise diagram.error(proc.stderr.strip()[:400] or "未生成 SVG，请检查图块语法")
        svg.rename(directory / Path(diagram.path).name)
    if proc.returncode or list(directory.glob("d*.svg")):
        raise batch[0].error(proc.stderr.strip()[:400] or "每个图块只支持一张图")


def render_diagrams(diagrams, dest):
    """Use one process per language. Check mode discards the temporary SVGs."""
    for kind, render in (("PlantUML", plantuml), ("Mermaid", mermaid)):
        batch = [d for d in diagrams if d.kind == kind]
        if not batch:
            continue
        for diagram in batch:
            if not diagram.source.strip():
                raise diagram.error("代码块为空")
        with tempfile.TemporaryDirectory(prefix="kb-diagrams-") as tmp:
            directory = Path(tmp).resolve()
            render(batch, directory)
            for diagram in batch:
                svg = directory / Path(diagram.path).name
                try:
                    root = read_svg(svg)
                except (ValueError, OSError, ET.ParseError) as exc:
                    raise diagram.error(str(exc)) from exc
                if kind == "PlantUML":
                    check_palette(root, diagram)
                if dest:
                    target = dest / diagram.path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(svg, target)
