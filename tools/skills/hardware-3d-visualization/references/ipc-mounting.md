# 工业机箱的钥匙孔底板与十字槽沉头螺钉

[紧固组件](../scripts/ipc_mounting.py)采用毫米制，X 向右、Y 指向机箱后方、Z 向上。以下片段适用于采用 `industrial` 材料表的[装配图源](assembly.md)，精度为 `proxy`。机箱、面板与底板的基准分别定义。

## 钥匙孔底板

下例的安装面为 Z = 0，底板前缘为 Y = 0。宽 184 mm 的机壳居中放置，两侧各伸出 18 mm。四个钥匙孔（Keyhole Slot）沿相同方向开设。螺钉头从大孔进入，杆部沿 +Y 方向进入窄槽。

```json
{
  "id": "mountPlate", "group": "base", "at": [0, 75, -1],
  "shape": {
    "type": "component", "kind": "keyholePlate", "finish": "alloy",
    "size": [220, 150, 2], "wing": 18, "pitch": 110, "slot": [8, 4.5, 6]
  }
}
```

| 字段 | 几何含义 |
| --- | --- |
| `size` | 底板总宽、总深、总高，含两侧外伸段和可选折边。局部原点为整件包围盒中心 |
| `wing` | 单侧外伸宽度。孔中心线位于 X = ±(总宽 − 单侧外伸宽度)/2 |
| `pitch` | 同一侧前后两组钥匙孔的中心距。每组中心为大孔圆心与窄槽末端圆心的中点 |
| `slot` | 大孔直径、窄槽宽度和两圆心间距。窄槽采用半圆端部，四孔均贯穿板厚 |
| `thickness` | 料厚，最小 0.5 mm。省略时取总高，生成带顶缘倒角的平板。折边方案的总高须大于两倍料厚 |

示例四组孔中心为 X = ±101、Y = 20 和 130。平板圆角外缘留出槽孔净距。折边底板可使用 `size: [220, 150, 8]`、`thickness: 2`。此时若机壳底面仍为 Z = 0，则底板中心应移至 Z = 2，以使水平板料的上表面贴合机壳。左右两条长边向 +Z 折弯，内弯半径等于料厚。尺寸校验包含弯曲区、槽间隔和板边净距。

## 十字槽沉头螺钉

[端板](enclosure.md)开一个直径 6 mm 的圆孔，配套放入 `crossSeat` 锥孔座和 `crossScrew` 沉头螺钉。两者的 `at` 均位于板外表面孔心。下例前板外表面为 Y = 0，板厚 3 mm，螺钉沿 +Y 穿入。安装孔坐标相对于端板中心。

```json
[
  {
    "id": "front", "group": "base", "at": [0, 1.5, 25],
    "shape": {
      "type": "component", "kind": "panel", "size": [184, 3, 50], "finish": "alloy",
      "openings": [{"feature": "fastener", "cut": [86, -21, 6]}]
    }
  },
  {
    "id": "seat1", "group": "base", "at": [86, 0, 4],
    "shape": {"type": "component", "kind": "crossSeat", "depth": 3, "finish": "alloy"}
  },
  {
    "id": "screw1", "group": "base", "at": [86, 0, 4],
    "shape": {"type": "component", "kind": "crossScrew", "length": 8, "finish": "satin"}
  }
]
```

- `crossSeat.depth` 与面板厚度相同，须大于 1.3 mm。孔座外径 5.96 mm，在直径 6 mm 的 48 边形开孔内留有间隙。锥孔从外表面直径 5.8 mm 收至直径 3.2 mm，轴向深度 1.3 mm。分体座圈用于表达沉孔几何，不计作接口。
- `crossScrew.length` 从板外表面量至杆端，最小 2 mm。头部最大直径 5.6 mm，十字凹槽从四臂末端的 0.26 mm 向中心加深至 0.76 mm，杆径 2.7 mm。螺钉顶面与板外表面齐平。示例杆端伸出端板背面 5 mm，型材相应位置须预留通道。
- 后面板、孔座和螺钉同时设 `rear: true`。若板外表面位于 Y = 150，厚度 3 mm，板中心为 Y = 148.5，孔座与螺钉基准为 Y = 150，8 mm 螺钉杆端为 Y = 142。
- 示例只定义外形和锥面接触。螺纹、预紧力、槽型标准及装配公差需另有依据。[回归用例](../tests/test_ipc_mounting.py)检查贯穿孔、折弯边、十字凹槽、前后向锥面贴合及螺钉过度压入时的[实体干涉](solid-checks.md)。
