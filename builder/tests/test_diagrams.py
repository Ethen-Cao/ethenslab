"""Exercise fenced diagrams through the CLI, using only local renderers."""

import os
import re
import shutil
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import test_builder
else:
    import test_builder


CHROME = shutil.which(os.environ["KB_CHROME"]) if "KB_CHROME" in os.environ else any(
    shutil.which(name) for name in ("google-chrome", "chromium", "chromium-browser", "google-chrome-stable")
)
JAR = Path(os.environ.get("KB_PLANTUML_JAR", test_builder.BUILDER.parents[1] / "tools/plantuml/plantuml.jar"))
PLANTUML = JAR.is_file() and shutil.which("java")

FLOW = "```MeRmAiD\nflowchart LR\n    A[Input] --> B[Output]\n```"
SEQUENCE = "@startuml\nAlice -> Bob: Request\n@enduml"


class DiagramTests(unittest.TestCase):
    # Reuse the fixture without inheriting or rediscovering the other tests.
    setUp = test_builder.BuilderTests.setUp
    article = test_builder.BuilderTests.article
    write = test_builder.BuilderTests.write
    cli = test_builder.BuilderTests.cli

    def render(self, body, kind, labels):
        self.article("topic/page.md", body)
        before = test_builder.snapshot(self.root)
        self.cli("check")
        self.assertEqual(test_builder.snapshot(self.root), before)
        source = test_builder.snapshot(self.src)
        self.cli()
        self.assertEqual(test_builder.snapshot(self.src), source)
        page = (self.out / "topic/page/index.html").read_text()
        self.assertNotIn("language-", page)
        self.assertNotIn("mermaid.min.js", page)
        self.assertFalse(list(self.out.rglob("*.puml")))
        paths = re.findall(r'<img\b[^>]*\bsrc=["\']/ethenslab/(assets/diagrams/[^"\']+\.svg)', page)
        self.assertEqual(len(paths), len(labels))
        self.assertEqual(set((self.out / "assets/diagrams").iterdir()), {self.out / path for path in paths})
        for path, label in zip(paths, labels):
            self.assertRegex(path, rf"^assets/diagrams/{kind}-[a-f0-9]+\.svg$")
            root = ET.parse(self.out / path).getroot()
            self.assertEqual(root.tag.split("}")[-1], "svg")
            self.assertIn(label, "".join(root.itertext()))
        return paths

    @unittest.skipUnless(CHROME, "Requires local Chrome or Chromium")
    def test_mermaid_renders_once_for_repeated_blocks(self):
        paths = self.render(FLOW + "\n\n" + FLOW, "mermaid", ["Input", "Output"])
        self.assertEqual(paths[0], paths[1])

    @unittest.skipUnless(CHROME, "Requires local Chrome or Chromium")
    def test_sequence_render_is_independent_of_draft_actors(self):
        self.article("a.md", "```mermaid\nsequenceDiagram\n  C->>D: Draft\n```", "draft: true\n")
        self.article("b.md", "```mermaid\nsequenceDiagram\n  actor A\n  A->>B: Hello\n```")
        self.cli()
        public, = (self.out / "assets/diagrams").glob("*.svg")
        expected = public.read_bytes()
        preview = self.root / "preview"
        self.cli(preview=True, out=preview)
        self.assertEqual((preview / public.relative_to(self.out)).read_bytes(), expected)

    @unittest.skipUnless(PLANTUML, "Requires Java and local PlantUML")
    def test_plantuml_aliases_and_snippets(self):
        blocks = [f"```{name}\n{SEQUENCE}\n```" for name in ("PlantUML", "puml")]
        blocks.append("```plantuml\nAlice -> Bob: Reply\n```")
        paths = self.render("\n\n".join(blocks), "plantuml", ["Request"] * 2 + ["Reply"])
        self.assertEqual(len(set(paths)), 2)

    @unittest.skipUnless(CHROME and PLANTUML, "Requires both local renderers")
    def test_legacy_preview_handles_old_exports_without_rewriting(self):
        self.article("page.md", r"""
```mermaid
flowchart LR
    classDef call fill:#eff6ff
    A["1. 开始<br/>解析"]:::call --> B[完成]
```

```plantuml
@startuml named
!theme plain
Alice \-\> Bob: 问好
@enduml
@enduml
```""")
        before = test_builder.snapshot(self.src)
        self.cli(preview=True, extra=["--legacy-preview"])
        self.assertEqual(test_builder.snapshot(self.src), before)
        files = list((self.out / "assets/diagrams").glob("*.svg"))
        self.assertEqual(len(files), 2)
        labels = "".join("".join(ET.parse(f).getroot().itertext()) for f in files)
        for label in ("1.", "开始", "解析", "完成", "问好"):
            self.assertIn(label, labels)

    def test_unused_renderers_are_not_required(self):
        self.article("live.md", "~~~~markdown\n" + FLOW + "\n~~~~")
        self.article("draft.md", FLOW + "\n\n```puml\nAlice -> Bob\n```", "draft: true\n")
        missing = str(self.root / "missing")
        with patch.dict(os.environ, KB_CHROME=missing, KB_PLANTUML_JAR=missing):
            self.cli()
            self.assertFalse(list(self.out.rglob("*.svg")))
            for body in (FLOW, "```plantuml\n" + SEQUENCE + "\n```"):
                self.article("live.md", body)
                self.assertIn("live.md:6", self.cli("check", fails=True).stderr)

    def assert_rejected(self, kind, source):
        self.article("topic/page.md", "Last good version")
        self.cli()
        before = test_builder.snapshot(self.out)
        self.article("topic/page.md", f"Introduction\n\n```{kind}\n{source}\n```")
        for command in ("check", "build"):
            result = self.cli(command, fails=True)
            self.assertIn("topic/page.md:8", result.stderr)
            self.assertEqual(test_builder.snapshot(self.out), before)

    @unittest.skipUnless(CHROME, "Requires local Chrome or Chromium")
    def test_mermaid_parse_error(self):
        self.assert_rejected("mermaid", "flowchart LR\nA --> B[")

    @unittest.skipUnless(PLANTUML, "Requires Java and local PlantUML")
    def test_plantuml_parse_error(self):
        self.assert_rejected("plantuml", "@startuml\nAlice -> Bob: Hello\ninvalid syntax ???\n@enduml")

    def test_misspelled_plantuml_rejected(self):
        self.assert_rejected("planuml", SEQUENCE)

    def test_remote_include_rejected(self):
        self.assert_rejected("plantuml", "@startuml\n!include https://example.invalid/file.puml\n@enduml")

    @unittest.skipUnless(PLANTUML, "Requires Java and local PlantUML")
    def test_engineering_text_is_not_a_color(self):
        label = r"Core #1 IRQ #12 #0x400 C# #define #include @Endpoint \end_tx"
        body = "```plantuml\nAlice -> Bob: " + label + "\n```"
        self.render(body, "plantuml", [label])

    @unittest.skipUnless(PLANTUML, "Requires Java and local PlantUML")
    def test_numeric_reference_and_numeric_color(self):
        item = "```plantuml\ntitle IRQ #128\nAlice -> Bob: #error\n```"
        self.render(item, "plantuml", ["IRQ #128"])
        self.assert_rejected("plantuml", "participant Alice #128\nAlice -> Bob")

    def test_plain_theme_only(self):
        for style in ("!theme materia", "skinparam BackgroundColor red", "Alice -[#red]> Bob"):
            with self.subTest(style=style):
                self.assert_rejected("plantuml", style + "\nAlice -> Bob")

    def test_empty_fence_fails(self):
        self.assert_rejected("mermaid", " ")


if __name__ == "__main__":
    unittest.main()
