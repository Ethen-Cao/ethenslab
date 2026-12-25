"""The public renderers enforce English UML names while keeping Chinese annotations."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from astah_bridge import bridge
from compare import compare
from model import load, prepare
from render import extract, render


def example(name):
    return load(ROOT / "assets" / "examples" / (name + ".json"))


class NamingTests(unittest.TestCase):
    def rejects(self, data, *paths, **kwargs):
        with self.assertRaisesRegex(ValueError, "英文") as error:
            render(data, **kwargs)
        for path in paths:
            self.assertIn(path, str(error.exception))

    def test_all_families_validate_component_names(self):
        kinds = set()
        for path in (ROOT / "assets" / "examples").glob("*.json"):
            data = load(path)
            for name in data.get("views", [None]):
                single = prepare(data, view=name, embed=True)[2]
                kind = single["diagram"]["type"]
                kinds.add(kind)
                with self.subTest(source=path.name, view=name, kind=kind):
                    key = next(iter(single["components"]))
                    single["components"][key][0] += "模块"
                    self.rejects(single, f"components[{key!r}][0]")
        self.assertEqual(kinds, {
            "class", "activity", "state", "sequence", "composite", "deployment", "architecture"
        })

    def test_shared_instances_ports_and_domains(self):
        data = example("dual-proxy")
        data["components"]["proxy"][0] = "代理库"
        d = data["diagram"]
        d["domains"][1]["name"] = "服务进程"
        for port in d["ports"].values():
            port["interface"] = "I路由"
        self.rejects(data, "components['proxy'][0]", "domains[1].name",
                     "ports['routeIn'].interface", "ports['routeOut'].interface")

    def test_only_selected_view_and_its_expanded_relations(self):
        data = example("route-service")
        data["relations"]["notify"]["label"] = "Notify\n路由变化"
        render(data, view="installation")
        self.rejects(data, "views['callbacks'].links[1]", "relations['notify'].label",
                     view="callbacks", embed=True)

    def test_class_operations_and_behavior(self):
        data = example("behavior")
        model = data["views"]["media-types"]
        model["members"]["media"][0] = "- 状态: bool"
        model["operations"]["media"][1] = "+ 恢复(): void"
        self.rejects(data, "members['media'][0]", "operations['media'][1]", view="media-types")
        state = data["views"]["power-state"]
        state["links"][1].update(label="收到请求", guard="valid 且 ready", effect="保存()")
        state["members"]["preparing"][0] = "entry / 暂停()"
        self.rejects(data, "links[1].label", "links[1].guard", "links[1].effect",
                     "members['preparing'][0]", view="power-state")
        data["views"]["service-lanes"]["domains"][0]["name"] = "媒体服务"
        self.rejects(data, "domains[0].name", view="service-lanes")

    def test_fragment_and_operand_guards(self):
        data = example("sequence")
        f = data["diagram"]["fragments"][0]
        f["guard"] = "已批准"
        f["operands"][0]["guard"] = "已拒绝"
        self.rejects(data, "fragments[0].guard", "operands[0].guard")

    def test_normal_note_vs_interaction_reference(self):
        data = example("callback")
        d = data["diagram"]
        d["links"] = [{"kind": "注记", "label": "此处等待异步回调"}]
        self.assertIn("此处等待异步回调", render(data))
        d["fragments"] = [{"type": "ref", "start": 1, "end": 1}]
        self.rejects(data, "links[0].label")

    def test_report_notes_allow_chinese_but_arrows_do_not(self):
        data = example("investigation")
        d = data.pop("views")["evidence"]
        data["diagrams"] = [d]
        d["links"][0].update(phase="切换路由", when="起点")
        svg = render(data, index=1)
        for s in ("切换路由", "起点", "未观察到发送", "设备配置请求", "分发请求"):
            self.assertIn(s, svg)
        d["links"][0]["label"] = "发送请求"
        self.rejects(data, "diagrams[0].links[0].label", index=1)

    def test_code_names_technical_notation_and_chinese_descriptions(self):
        data = example("callback")
        data["components"]["panel"] = ["ui::Panel_2", "读取信号", "OEM"]
        d = data["diagram"]
        d["frame"] = "CrossDomainCall"
        d["title"] = "跨域调用"
        d["links"][0]["label"] = "getValue(0x209)"
        d["links"][1]["label"] = "TX → RX · 10 ms"
        d["links"][2]["label"] = "/dev/socket/route"
        d["links"][3]["label"] = "0"
        svg = render(data)
        for phrase in ["ui::Panel_2", "读取信号", "跨域调用", "CrossDomainCall", "TX → RX · 10 ms", "/dev/socket/route"]:
            self.assertIn(phrase, svg)
        d["frame"] = "跨域调用"
        self.rejects(data, "diagram.frame")

    def test_engineering_units_and_comparison_operators(self):
        data = example("sequence")
        fragment = data["diagram"]["fragments"][0]
        fragment["guard"] = "Δt ≤ 50 μs"
        fragment["operands"][0]["guard"] = "R ≥ 1 kΩ"
        svg = render(data)
        self.assertIn("[Δt ≤ 50 μs]", svg)
        self.assertIn("[R ≥ 1 kΩ]", svg)

    def test_native_sequence_and_svg_reject_same_inputs(self):
        data = example("callback")
        bridge.sequence(data)
        for invalid in ("Get车速", "Speed\U00020000", "Получить", "Ｓｐｅｅｄ"):
            data["diagram"]["links"][2]["label"] = invalid
            for writer in (render, bridge.sequence):
                with self.subTest(invalid=invalid, writer=writer), self.assertRaisesRegex(
                    ValueError, r"links\[2\]\.label"
                ):
                    writer(data)

    def test_legacy_extraction_and_compare_still_allow_migration(self):
        data = example("callback")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.svg"
            path.write_text(render(data, embed=True).replace("RouteService", "路由服务"),
                            encoding="utf-8")
            recovered = extract(path)
        self.assertTrue(compare(recovered, data))
        self.rejects(recovered, "components['service'][0]")

    def test_cli_does_not_write_even_with_force(self):
        data = example("route-service")
        data["views"]["callbacks"]["domains"] = [{"name": "应用层", "type": "layer"}]
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "model.json"
            src.write_text(json.dumps(data), encoding="utf-8")
            for ext, option in (("svg", "--embed-model"), ("json", "--select")):
                dst = src.with_name("out." + ext)
                dst.write_bytes(b"previous")
                result = subprocess.run(
                    [sys.executable, "-B", ROOT / "scripts/render.py", src, dst, "--force",
                     "--view", "callbacks", option],
                    text=True, capture_output=True, check=False,
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn("views['callbacks'].domains[0].name", result.stderr)
                self.assertEqual(dst.read_bytes(), b"previous")
