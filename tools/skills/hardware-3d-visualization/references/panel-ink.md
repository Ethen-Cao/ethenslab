# 面板丝印与针位表

[`panel` 端板](enclosure.md)可在开孔基准上排布接口名、极性符号、分组括号和针位表。丝印使用 `ink` 浅灰白材质及内置轮廓字形。所有坐标、偏移和尺寸的单位均为 mm。

## 开孔与标注

以下为一块独立面板的 `shape` 片段。图中针位仅作排版示例。项目中的实际针序由对应版本的接线表确定。

```json
{
  "type": "component",
  "kind": "panel",
  "size": [120, 2, 50],
  "finish": "face",
  "printStyle": "outline",
  "openings": [
    {"mate": "control", "cut": [-27, 8, 28, 14]},
    {"mate": "net1", "cut": [9, 8, 16, 13]},
    {"mate": "net2", "cut": [30, 8, 16, 13]},
    {"mate": "dc", "cut": [20, -11, 18, 7.4]}
  ],
  "portLabels": [
    {"mate": "control", "offset": [0, -10], "text": "UART2", "height": 2},
    {"mate": "dc", "offset": [0, -7], "text": "DC_IN", "height": 2},
    {"mate": "dc", "offset": [-11, 0], "text": "+", "height": 2},
    {"mate": "dc", "offset": [11, 0], "text": "-", "height": 2}
  ],
  "labelGroups": [
    {"mates": ["net1", "net2"], "offset": [0, -10], "text": "LAN", "height": 2}
  ],
  "pinTables": [
    {
      "mate": "control", "offset": [0, -17], "height": 1.2,
      "cell": [5.6, 3.6], "stroke": 0.14,
      "rows": [
        ["GND", "RX", "TX", "GPIO6", "GPIO5"],
        ["GND", "GPIO1", "GPIO2", "GPIO3", "GPIO4"]
      ]
    }
  ]
}
```

- `portLabels` 的 `mate` 指向本面板唯一的主开孔。采用[目录件](component-library.md)或[原厂安装](step-mount.md)时，开孔由装配文件推导。`offset` 是从孔心到文字中心的 [X, Z] 偏移。多个符号可共用同一孔心。带极性的插座应按插接面视图核对正负端。
- `labelGroups` 通过 `mates` 引用至少两个不同的安装位置。括号两端对准最左、最右的孔心。文字中心为这两个孔心的中点加 `offset`，横向偏移仅移动文字。负 Z 偏移用于下括号，正 Z 偏移用于上括号。
- `pinTables` 的 `offset` 指向整张表的中心。`rows` 按面向插座观察时从上到下、从左到右填写，最多 16 行、32 列，同一张表各行等长。`cell` 为单格宽高。`stroke` 设置格线或括号线宽，范围 0.05 至 0.4，默认 0.14。
- `portLabels` 与 `pinTables` 也可用 `"at": [x, z]` 替代 `mate` 和 `offset`，例如只有开孔的天线预留位。位置相对面板中心。后板沿用装配 X、Z 坐标，字形和表内列序按外侧观察方向处理。后板上从外侧看到的左方为 +X。
- 文字支持大写英文字母、数字、空格、`-./_+` 和 `Type-C` 所需的 `ype`。字高 `h` 为 0.4 至 6。文字净空按宽度 `0.82 × 字符数 × h`、高度 `1.05 × h` 检查。格宽和格高在对应净空之外还需预留线宽与 0.2 的余量。
- 原有 `legends` 和 `ticks` 可继续使用。新丝印检查实体孔、端板边缘、[分型缝](split-panel.md)及其他文字占位。接口表的 `mark` 可关联 `portLabels` 和 `labelGroups` 中的文字。表格内容不创建接口或电气通道。

所有细节档均执行尺寸与避让检查。细节档 0 省略丝印，档 1 和 2 输出平面轮廓。丝印不计入 STEP 实体和装配干涉检查。参考[实现](../scripts/panel_ink.py)与[回归用例](../tests/test_panel_ink.py)。
