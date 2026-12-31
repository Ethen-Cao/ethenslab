# 四面安装耳与冷却管嘴

面向设备插接面，X 向右、Y 向机内、Z 向上。两种零件的 `shape.face` 均指定所在壳面和向外伸出的方向。`front` 对应 −Y，`rear` 对应 +Y，`left` 对应 −X，`right` 对应 +X。位置由装配实例的 `at` 指定，尺寸单位为 mm。使用 `industrial` 调色板中的 `satin`，另在 `assembly.materials` 中定义 `castAlloy`，可沿用[车载机壳示例](vehicle-case.md)的材质表。

## 安装耳

`at` 为耳板底面与壳面交线的中点。以下示例的根部位于 X = 125，耳板底面 Z = 0，孔心位于 X = 138、Y = 58。双侧加强筋沿耳板上表面伸出。耳板与被固定的壳体应同组。

```json
{
  "id": "rightEar", "at": [125, 58, 0], "group": "base", "material": "castAlloy",
  "shape": {
    "type": "component", "kind": "caseLug", "face": "right",
    "width": 28, "reach": 22, "thickness": 3.5, "hole": 8, "offset": 13,
    "corner": 2, "ribHeight": 8, "ribThickness": 2
  }
}
```

| 参数 | 几何含义 |
| --- | --- |
| `width`、`reach`、`thickness` | 沿壳面的总宽、从壳面外伸的总长、耳板厚度 |
| `hole`、`offset` | 通孔直径、孔心至壳面的距离。孔边须位于耳板内，孔径与两根筋厚之和须小于总宽 |
| `corner` | 外端两角半径。设为 0 保留直角。圆弧起点距壳面不得小于孔心距 |
| `ribHeight`、`ribThickness` | 加强筋在板面以上的高度、单侧筋厚。总高度为 `thickness + ribHeight` |

## 冷却管嘴

`at` 为管轴与壳体外表面的交点。以下示例管口位于 X = 147，管座和管身沿同一轴线贯通。

```json
{
  "id": "rightPort", "at": [125, 38, 35], "group": "lid", "material": "satin",
  "shape": {
    "type": "component", "kind": "coolantPort", "face": "right",
    "length": 22, "diameter": 12, "bore": 8, "seat": 17,
    "seatLength": 5, "bead": 14, "beadWidth": 3
  }
}
```

| 参数 | 几何含义 |
| --- | --- |
| `length` | 从壳面至口沿的总长，须大于管座轴长与挡肩轴宽之和 |
| `diameter`、`bore` | 管身外径与内径。管端内外各有一圈倒角 |
| `seat`、`seatLength` | 管座外径与轴长 |
| `bead`、`beadWidth` | 挡肩最大直径与轴宽。管座和挡肩外径均须大于管身外径 |

上述两例的尺寸均为默认值。管嘴只描述壳体外部构件，未在冷板上自动开孔。进出口方向、流道和密封需单独定义。[实体检查](solid-checks.md)核对零件交叠，未评估承载力、管路耐压或流阻。
