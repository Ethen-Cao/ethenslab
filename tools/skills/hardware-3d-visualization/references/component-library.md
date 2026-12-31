# 接口规格与面板安装

本页维护参数化目录件。需按具体厂商料号导入 STEP 时，参见[车载连接器原厂模型库](connector-library.md)。两套目录独立计数。

[双面板样例](../assets/examples/io_fixture/)把同轴、网络、显示、线束、电源与机械附件装在两块可抽出的面板上。四个相机接点映射到架构图，其余件只用于安装空间评审。示例没有电路板、线束或已核准的接线表。保留 `proxy` 与概念标记。

![前面板上的十三个安装件](../assets/previews/io-fixture.png)

## 选件

先核对机械系列、插合口数与固定方式，再从[规格表](../assets/catalog/)选择 ID。下表按规格计数，共 11 族 87 款。一个带四个插合口的壳体仍占一个安装位置。要使用已确认的厂商模型，按[真实模型与混合建模](assembly.md#真实模型与混合建模)导入 STEP。

接口用途和面板形态应分别核对。例如设备侧以 RJ45 承载诊断通信时选 `rj45`。只有模型本体带有 16 位梯形诊断母座时才选 `obd16_socket`。协议、对端和配套线束由项目资料确定，不能从“诊断”字样推定插座、引脚或接线关系。

| 组件族 | 数量 | 主要范围 |
| --- | ---: | --- |
| [shrouded_io](coax.md) | 10 | 单口、双联、横排四联、四腔小型同轴，单口编码同轴，双芯差分，四芯屏蔽 |
| [circular_io](coax.md) | 9 | M8、M12 多种针排，SMA、BNC、直流圆孔与四针电源 |
| [shielded_io](slots.md) | 11 | 双面 USB-C、叠层 USB-A、HDMI、DisplayPort、单口及多口 RJ45 |
| [multipin_io](panel-library.md) | 11 | DE-9、HD-15、DB-25、16 位诊断母座、32 与 64 位混合线束（含 A/B/C/D 防误插键位版） |
| [terminal_power](panel-library.md) | 9 | 插拔端子排、两排五列与单排两位锁紧端子、C14 外形、XT30 和 XT60 外形 |
| [cage_storage](slots.md) | 5 | SIM 卡槽、SFP 空笼、防尘盖、带双工模块、microSD |
| [panel_controls](panel-library.md) | 5 | 灯圈按钮、复位、拨码和音频口 |
| [mechanical_features](panel-library.md) | 5 | 天线孔堵头、透气件、接地柱、风扇护网 |
| [vehicle_io](vehicle-interfaces.md) | 7 | 共腔四联同轴座六种外观、共壳双联屏蔽座 |
| [vehicle_headers](vehicle-interfaces.md) | 11 | 三款 8 位带键护套座、两款 12 位混合座、40 位双排座、三款屏蔽方口、两款内退式扁口 |
| [amp_headers](amplifier.md) | 4 | 功放宽间距座、双腔混合座、密排座和紧凑座 |

从工具根目录查询，前三条命令只需标准库。最后一条需要 CadQuery。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
python3 -B scripts/catalog.py list
python3 -B scripts/catalog.py show mini_quad_z vehicle_quad_berry vehicle_pair_dual m12_x de9_male
python3 -B scripts/catalog.py check
"$cad/bin/python" -B scripts/catalog.py check --cad
```

## 一块面板与一个四联件

下列片段放入 `assembly.parts`。上层采用 `palette: "industrial"` 并指定默认材质、来源、精度和版本。分组名与 `presentation.groups` 一致。完整用法见[装配图源](../assets/examples/io_fixture/assembly.json)。

```json
[
  {
    "id": "frontPlate", "group": "front", "at": [0, -23.5, 43],
    "shape": {
      "type": "component", "kind": "panel", "finish": "face",
      "size": [202, 3, 78], "faceRadius": 3, "openings": [{"mate": "coaxBank"}]
    }
  },
  {
    "id": "coaxBank", "group": "front", "at": [-78, -25, 58],
    "shape": {"type": "component", "kind": "catalog", "spec": "mini_quad_z"},
    "mating": [21, 18, 21],
    "ports": [
      {"id": "cam1", "connector": "J1", "contact": "A"},
      {"id": "cam2", "connector": "J1", "contact": "B"},
      {"id": "cam3", "connector": "J1", "contact": "C"},
      {"id": "cam4", "connector": "J1", "contact": "D"}
    ]
  }
]
```

1. **安装面**。尺寸均以 mm 计。板基准在中心，接口基准在板外表面。前面板 Y 为 −23.5、厚度 3，对应安装面 Y 为 −25。背板与背装件都设置 `rear: true`，安装面 Y 为板中心加半厚。板与件属于同一运动组。每件只允许一处 `mate`，多件分别指定 ID。
2. **旋转与切口**。`roll` 允许 0、90、180、270 度。每旋转 90 度，局部 (X, Z) 变为 (Z, −X)。背装再绕 Z 轴转 180 度。孔位、锁紧孔、口位与结构同步变换。面板的 `cut` 坐标仍相对板中心。上例自动生成 `[-78, 15, 16.4, 16.4]`。若明确给出 `cut`，须与规格一致。`vehicle_io` 的 `cut` 描述外接矩形，实际孔沿护套截面加工。轮廓随安装面和转角变换，由目录生成。其他通风孔独立写成 `{"feature":"vent","cut":[40,7,1.9,22]}`，无通道或连接器身份。
3. **多口选取**。不填 `ports` 时整件选取。填写时按规格顺序完整列出所有插合口。壳体和各口共享安装基准，物理几何只生成一份，分配给各自的 GLB 节点与 STEP 实例。`mate` 引用外壳，`mapping.channels[].part` 指向子口，`connector` 和 `contact` 成对出现。未接线的可选口只填 ID 和标签。多信号复用同一接点时使用[辅助边](topology.md#直接连接与视频汇聚)。
4. **空间**。`depth` 依次是自安装面向外、向内的占用上限。可选的 `mating` 以整机 X、Y、Z 尺寸给出，从实际最外端沿插合方向向外延伸，中心对准安装基准 X、Z。旋转后由作者按整机坐标填写。检查对象包括其他实例以及其他声明的插拔区。未声明的线束转弯与工具空间需另行核实。
5. **内部连接**。`termination` 区分板端、线束和机械安装。板端需要单独建模转接件才可用 `edgeLink` 检查接触关系，工具不推测电路、插头或器件引脚功能。

## 检查范围

| 操作 | 验证内容 | 限制 |
| --- | --- | --- |
| `catalog.py check` | 三档细节、前后安装与四档转角合计 24 种姿态，核对 3 mm 示例板切口净距、内外深度和分口完整性 | `checkedPoses` 计穿板校验次数。报告的净距和深度取最高细节。现场板厚由装配图源另行指定 |
| `hardware.py check` | 实际板厚、内外面、安装孔、穿板截面、安装件外廓和已声明插拔区 | 圆孔按 48 边形内切半径保守检查。零件间外廓采用轴对齐包围盒，可能拒绝错位交织的结构 |
| `catalog.py check --cad` | 最高细节的 CAD 与网格有符号外廓，以及同件内部实体的交叠 | 先按包围盒筛选，后计算实体公共体积。大于 10⁻⁷ mm³ 时失败。零体积贴合允许，印字不参与 |
| [`hardware.py check --assembly-fit`](solid-checks.md) | 同组及跨组的不同装配实例 | 只检查闭合位置，不含插拔操作与运动过程 |
| `hardware.py build --step` | 对用到的目录件按项目细节档执行内部求交，并回读 STEP | 不替代全装配实体求交、材料公差或机械签核 |
| `hardware.py check --interference` | 可单独开启实体检查，另含旧式接口件 | 旧式简化零件可能存在叠体。保留旧图源，逐件替换后再核对 |

新规格应在所属族的本地 JSON 表登记，给出专用 ID、来源说明、开口、安装孔、端口顺序、深度及参数限制。图源只引用已注册的 ID。新增细节应沿用同一份几何配方，验证分材质网格、实体、前后朝向和独立拾取，并把已采用的尺寸与概念假设分开记录。
