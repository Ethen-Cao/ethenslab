# 轴流风扇与直通风道

[轴流风扇（Axial Fan）与短风道（Air Duct）](../scripts/air_cooling.py)沿装配 Z 轴布置，原点为各自外形包围盒中心。风扇的支撑辐条在 −Z 端，扇叶与轮毂在 +Z 端。两件独立建模，均可省略。液冷样机不使用这两个零件。

## 同轴装配

下列片段放入 [assembly.json](assembly.md) 的 `parts`。项目采用 `industrial` 材质表，在 `defaults` 中声明来源、版本和 `proxy` 精度，在展示文件中定义 `lid` 组。风扇与风道在 Z = 10 mm 处贴合。四个安装孔中心的 X、Y 坐标分别为 ±16 mm。

```json
[
  {
    "id": "fan", "group": "lid", "at": [0, 0, 5], "material": "black",
    "shape": {
      "type": "component", "kind": "axialFan", "width": 40, "height": 10,
      "bore": 37, "boltPitch": 32, "boltDiameter": 3.6, "blades": 7
    }
  },
  {
    "id": "duct", "group": "lid", "at": [0, 0, 18], "material": "graphite",
    "shape": {
      "type": "component", "kind": "airDuct", "width": 40, "height": 16,
      "bore": 37, "boltPitch": 32, "boltDiameter": 3.6
    }
  }
]
```

| 参数 | 几何含义与约束 |
| --- | --- |
| `width` | 方框外边长，10 至 500 mm |
| `height` | 轴向总长，2 至 250 mm |
| `bore` | 主通孔直径，最小 4 mm，至少比外边长小 0.5 mm |
| `boltPitch` | 安装孔沿 X、Y 的中心距，须大于安装孔直径 |
| `boltDiameter` | 安装孔直径，最小 0.5 mm。孔边离方框外缘和主孔各至少 0.25 mm |
| `blades` | 仅风扇使用，4 至 12 的整数。倾斜叶片沿轮毂均布 |

## 检查范围

通孔、四个安装孔、风扇支架间的开窗均为贯通几何。配对时采用相同的主孔直径、安装孔直径、孔距及 X、Y 基准，两件中心的 Z 间距取两件高度之和的一半。壳体对应位置需另建通风开口。组件不自动加工相邻零件。

`--interference` 检查组件内部的实体交叠，`--assembly-fit` 检查整机闭合时各零件的交叠。[回归用例](../tests/test_air_cooling.py)覆盖叶尖间隙、风道通空与轴向贴合。静态模型未计算风量、风压、转动间隙公差或温升。
