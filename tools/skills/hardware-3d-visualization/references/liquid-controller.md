# 液冷型车载域控制器

[示例生成器](../scripts/liquid_demo.py)按插接面、安装基准、冷板外形和管嘴位置建立外观模型。尺寸为概念设计值，单位 mm。参考图用于判断比例、层次和接口分组。模型不含商标、实物丝印或项目编号。

## 装配与接口

坐标原点位于底板前缘中点。面向插接面，X 向右，Y 向机内，Z 向上。壳体平面为 300 × 174。含四个安装耳、两个管嘴及后沿翻边的整机包络为 342 × 195 × 52.2。

| 对象 | 几何基准与约束 |
| --- | --- |
| 下壳与面板 | 前板占 Y = 0 至 3、Z = 3 至 29。壳体和插座同组。前板的两片共用开孔，在爆炸图中同步移动 |
| 接口排 | [按组排布](split-panel.md#单排接口布置)，先确定安装耳两侧的可用宽度，再按连接器本体、开孔和固定孔的总包络计算各座 X 位置。[阶梯分型缝](split-panel.md)的竖段位于相邻组之间 |
| 冷板 | 底面 Z = 29，板厚 4。异形凸台从 Z = 33 起，第一层高 15，第二层高 1.35。上盖、管嘴、翻边及紧固件一起沿 +Z 移动 |
| [管嘴](case-fittings.md) | 两个管座与 X = 150 的直壁贴合。轴线分别经过 Y = 36 和 100、Z = 40.25。管座直径 14，投影完全落在下层直壁上，避开上缘倒角和两管之间的缺口 |
| [安装耳](case-fittings.md) | 安装孔贯穿带加强筋的耳板。根部贴合壳壁，底面与底板齐平。调整前耳位置后重查相邻插座和紧固工具的空间 |

前面板有 **13 个安装位置、31 个物理插合口**。J 组为三个带不同防错键的八针护套插座。X、C 两组各有三个四联同轴座，每个壳体对应四个可独立选择的子口。U 组含一个车载 USB 座和一个 USB Type-C 座。R 组采用两个单口 FAKRA。四联座按相机接口的外观要求布置，FAKRA 按射频接口的外观要求布置。所有连接器均为[参数化概念件](component-library.md)，没有指定厂商料号、针序、相机协议或实际启用通道数。

## 异形阶梯板

[profilePlate](../scripts/profile_plate.py) 可用于压铸凸台、异形上盖与多级台阶。局部原点在底面，板沿 +Z 拉伸。以下示例在右上角留出一个内凹转角。

```json
{
  "type": "component",
  "kind": "profilePlate",
  "finish": "alloy",
  "outline": [[0,0,4], [50,0,0], [50,20,3], [24,20,3], [24,38,4], [0,38,4]],
  "tiers": [[0,5,0.6], [1,2,0.3]]
}
```

- `outline` 包含 3 至 64 个依次相连的顶点。每项为 `[x, y, 圆角半径]`。顺时针和逆时针均可，首尾自动闭合。半径 0 保留尖角。相邻圆角须留出直线段。重复顶点、共线冗余点和自交轮廓会被拒绝。
- `tiers` 从下向上列出 1 至 8 层。每项为 `[相对原始轮廓的内缩量, 本层高度, 顶缘倒角]`。首层内缩量为 0。倒角包含在层高内，横向和竖向尺寸相同。后一层内缩量至少等于前一层内缩量与倒角之和。示例总高 7，第二层底缘相对首层顶缘后退 0.4。
- 各层沿用圆角中心。保守约束要求所有非零半径大于最大累计内缩量（含倒角）。圆弧按细节等级离散，网格与 STEP 使用同一组折线。需要连续曲面或公差数据时导入经过确认的原厂模型。
- `finish` 为材料表中的键。示例整机使用 `castAlloy` 与 `jacketAlloy`，配合 `product` 灯光和低强度金属微表面。普通板件可直接使用 `alloy`。

## 复现与检查

从 Skill 根目录运行。目录已存在时另选空路径。基础建模仅需标准 Python 和同级系统图 Skill，CAD 与渲染依赖见[环境检查](delivery.md#本机环境检查)。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
blender="$(python3 -B scripts/hardware.py workspace --path blender)"
python3 -B scripts/liquid_demo.py .local/projects/liquid/src
python3 -B scripts/hardware.py check .local/projects/liquid/src --strict
"$cad/bin/python" -B scripts/hardware.py build .local/projects/liquid/src \
  --out .local/projects/liquid/final --strict --step --interference --assembly-fit
python3 -B scripts/hardware.py audit .local/projects/liquid/final --project .local/projects/liquid/src
"$blender/bin/python" -B scripts/views.py --input .local/projects/liquid/final \
  --out .local/projects/liquid/images --views assembly panel coolant --width 4320 --samples 40
```

[命名机位](views.md)共用一个装配模型。`assembly` 从右前上方观察整机，`panel` 沿面板法线正视接口，`coolant` 展示管嘴和右侧安装耳。正视机位采用远距透视，尺寸从 CAD 模型读取。

[实体检查](solid-checks.md)覆盖插座穿板、组件内部和合拢状态下的实体交叠。管嘴中孔贯通至安装面。冷板只建外形，未定义进出口方向、内部流道、密封、液阻或热性能。风冷机型可另选[轴流风扇与风道](air-cooling.md)。[回归用例](../tests/test_liquid_controller.py)覆盖轮廓、台阶、端口归属、管座落点及网格与 CAD 体积对照。
