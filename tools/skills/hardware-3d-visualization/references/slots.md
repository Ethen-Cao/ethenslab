# 屏蔽接口、光模块笼和存储卡槽

[屏蔽接口](../assets/catalog/shielded_io.json)与[光笼及卡槽](../assets/catalog/cage_storage.json)采用同一安装基准。正面朝 −Y，Y = 0 为面板外表面。下表尺寸单位为毫米。开孔尺寸包括示意装配间隙，深度按外伸量和向内占用量分别记录。实际选型还须核对原厂外形、面板开孔、板端固定和配对件的运动空间。以下规格均为 `proxy`。

## 屏蔽接口

| 规格 | 面板开孔 | 外伸 / 向内 | 外观与点选 |
| --- | --- | --- | --- |
| `usb_c_24`、`usb_c_16` | 9.2 × 3.4 | 0.8 / 7.7 | 上下两面各 12 或 8 个齐平触片，舌片中间保留金属加强板 |
| `usb_a_4`、`usb_a_9` | 14.9 × 7.4 | 1 / 13 | 黑色或蓝色舌片，四根弹片，九触点版本另设五片触点 |
| `usb_a_stack` | 14.9 × 15.4 | 1 / 13 | 一个共用屏蔽壳，从上到下两组九触点插口 |
| `hdmi_a` | 15.1 × 6.3 | 1 / 11 | 两侧折肩，上下交错 10 和 9 个触片 |
| `dp` | 17.1 × 5.7 | 1 / 11 | 单斜角开口，两排共 20 个触片 |
| `rj45`、`rj45_down` | 16.8 × 14 | 1 / 16 | 卡扣朝上带双灯，或朝下无灯 |
| `rj45_dual`、`rj45_quad` | 32.8 × 14、64.8 × 14 | 1 / 16 | 共壳横排双口或四口，左至右间距 16，每口带两扇灯窗 |

USB-C 金属壳外廓为 8.88 × 3.10，内口为 8.34 × 2.56。金属壳内口、零件外廓和面板开孔应分别核对。内口采用 [USB-IF 母座检验尺寸](https://www.usb.org/sites/default/files/USB_Type-C_Compliance_Document_rev_1_2.pdf#page=52)的名义值。全功能及 USB 2.0 两种母座的触点配置参见 [USB-IF 合规文档](https://www.usb.org/sites/default/files/USB%20Type-C_Compliance%20Document_rev_2_0.pdf#page=31)。USB-A 的触点分区参考 [Standard A 母座结构](https://usb.org/sites/default/files/CabConn_3_0_Compliance_Document_20101020.pdf#page=31)。显示接口触点数参见 [Molex HDMI Type A](https://www.molex.com/en-us/products/part-detail/0476591100) 和 [TE DisplayPort](https://www.te.com/en/product-2040210-1.html)。示例没有复刻特定料号的焊脚、安装公差或弹片压力。

## 光模块和存储

| 规格 | 面板开孔 | 外伸 / 向内 | 结构状态 |
| --- | --- | --- | --- |
| `sfp_empty` | 15.3 × 10.7 | 1 / 39 | 金属空笼、四周弹性指和底部导轨 |
| `sfp_cap` | 15.3 × 10.7 | 3.1 / 39 | 笼体前端装橡胶防尘盖 |
| `sfp_lc` | 15.3 × 10.7 | 10.5 / 39 | 装入带拉环的双工 LC 模块 |
| `micro_sd` | 13.1 × 2.25 | 0.35 / 14 | 空卡槽与八个内部弹片 |
| `sim_slot` | 19 × 5.5 | 0.35 / 16 | SIM 空槽、取卡凹弧和腔内导片 |

`sim_slot` 的金属口沿上下各留一个取卡凹弧，中央槽口后接卡腔和止挡。精细等级 2 增加两侧导片。此模型描述面板空槽，未指定卡片尺寸标准、内部触点数量或退卡机构。

三种 SFP 状态共用同一笼体。按展示工况选择一个规格。两只光纤插孔属于一个模块，笼体和模块作为一个静态总成移动。光口形态不能证明链路速率、光纤类型或光模块兼容性。

## 选择与核验

在实例的 `shape` 中写入下列对象可将 USB-A 口转为竖向。使用 `rear: true` 时，安装基准随整个零件翻向后面板。

```json
{"type":"component","kind":"catalog","spec":"usb_a_9","roll":90}
```

多口组件的端口标识按上表顺序分配。翻转、竖置时保持原有 ID 与端口对应。分区点选时共用金属壳归总成，各口内芯和背板分别归入对应端口。触片数量用于几何核查，不计入业务通道。精细等级 2 展开小型金属触片，较低等级保留开口和安装基准。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
python3 -B scripts/catalog.py show usb_c_24 rj45_dual
"$cad/bin/python" -B scripts/catalog.py check usb_a_stack hdmi_a sfp_lc sim_slot --cad
"$cad/bin/python" -B -m unittest discover -s tests -p test_slots14.py
```

使用 [屏蔽件生成器](../scripts/components/shielded_io.py) 或 [光笼及卡槽生成器](../scripts/components/cage_storage.py) 调整设计后，分别检查开口、触片、联排口位置和内部实体之间的交叠。检查通过只覆盖已建模的部件。
