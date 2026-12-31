# 从设备端口核对系统链路

[网关图源](../assets/examples/gateway/)将设备侧的安装件、可单独选取的插合口和逻辑通道分开。前面板安装五件，后面板安装一件。其中相机座提供 4 个插合口，双网口和叠层维护口各提供 2 个，其余三件各提供 1 个。六处主开孔共对应 11 个可选取接口。采集需求的 `enabled` 只统计 `mapping.channels` 中的 4 路相机。

## 确认需求和安装

`requirements.interfaceCounts` 按目录或 STEP 安装规格列出本配置全部需要单独选取的端口。每个值为正整数。输入应来自独立的需求或接口表，直接复制装配结果不能证明装配满足需求。该字段和 `mapping.interfaces` 均可单独启用。两项均省略时保持旧版行为。

```json
{
  "mini_quad_z": 4,
  "rj45_dual": 2,
  "usb_c_24": 1,
  "hdmi_a": 1,
  "terminal_2": 1,
  "usb_a_stack": 2
}
```

启用任一项时，多口件必须在实物声明中用 [ports](component-library.md#一块面板与一个四联件) 列全子口。目录覆盖 `kind: catalog` 的插座和面板控件，以及带 [mountSpec](step-mount.md) 的 STEP 连接器。机械特征族、拆分后的共用外壳、旧式简化零件和未声明安装信息的 STEP 不计。一个 16 位插座有一个插合口，不能把 16 个针位计为 16 个端口。图纸只有“车辆诊断”字样时先记录功能，设备端外形和远端插座仍待核。不要把车端接口直接复制到采集设备上。

## 连接表与依据

[网关连接表](../assets/examples/gateway/mapping.json)中的 `interfaces` 是非空数组。以下为上联口的一条记录。

```json
{
  "ref": "J2.1",
  "part": "lan1",
  "spec": "rj45_dual",
  "role": "Uplink",
  "sourceRef": "mockup",
  "markPanel": "frontCover",
  "mark": "LAN 1     LAN 2",
  "protocol": "Ethernet",
  "peer": "Upstream network",
  "route": ["link", "net1"]
}
```

| 字段 | 来源和检查 |
| --- | --- |
| `ref`、`part` | 必填。展示位号忽略大小写后唯一。每个可选取端口匹配一个实例或一个 STEP 逻辑子口，不能填共壳父件，也不能重复或遗漏。装配的 `connector` 和 `contact` 仍用于核对原通道映射 |
| `spec` | 必填。与实例目录 ID 或 `mountSpec.spec` 比对，不能直接把功能或协议当作插座。页面用目录名称或 STEP 的安装规格名称显示外形，根据装配推导前后面 |
| `role`、`protocol`、`peer` | 用途必填。协议和对端可省略，按有依据的文字展示。工具不会由外形推测线速、线序、激活方式或配套线束，也不会验证自由文本中声明的电气能力 |
| `sourceRef` | 必填。指向本地 `requirements.sources`。目录项、安装件及路径任一项为建议时显示建议，其次为需求。全部依据均已核实且获接受才显示确认。拒绝已否决的依据。实体精度、整机评审和实际插合仍独立判定 |
| `mark`、`markPanel` | 可选。填写丝印时默认查找开孔所在面板，可指定同侧的其他面板。按完整字符串匹配，保留空格。单口核对中心横坐标是否落在开孔宽度内，共用标题核对两端开孔中心和宽度。侧排说明、同列上下口是否对应、文字是否被遮挡仍需人工核查 |
| `route`、`routes` | 可选（二者互斥）。`route` 按连接顺序填写 1 到 32 个不重复的边 ID；跨多芯片来源的高密度连接器可用 `routes` 填写 1 到 16 条路径。逐段检查方向、连续性与回路。可逆边可从任一端遍历。已有通道直接沿用 `edge` 和可选的 `output`，显式指定时必须一致 |
| `allocations`、`reserved` | 可选。`allocations` 声明单座内部的多源通道预算（`source`、`bus`、`count`，可选 `pins`、`reserved`），自动核对 `source` 属于实际路径节点且总 `pins` 不超过插座针数上限，并在 `manifest.channelBudgets` 按总线与来源汇总；`reserved: true` 标记物理已装但当前未启用的预留口 |
| `aggregate` | 同一条完整路径代表多个端口时，所有共用项显式指定 `true`。双向路径正反排列视为相同。两条路径只共享上游链路并不算共用整条路径。汇总表达不核准交换机内部端口分配 |

位号、用途、协议、对端及丝印使用可打印单行文本，最多 120 个字符。自定义注解放在 `extensions`，不会覆盖正式字段。只有明确声明的目录展示字段、依据类别、机壳朝向和路径节点名称进入网页。仍需逐项审核零件标签、几何、丝印和节点名称能否交付。缺少独立线表时保留待审标记。

## 诊断口、三层语义与防误插

设备侧若选用 `rj45`，可将功能写为“以太网诊断”。确认采用或建议采用 DoIP 时，可将协议写为 `DoIP`，丝印用 `DOIP / DIAG`，并在 `peer` 交代车端诊断座和配套线束。未核实的提议使用 `proposal` 来源。若实际图纸要求梯形 16 位母座，另选 [obd16_socket](panel-library.md#诊断母座)，重新检查开孔、插拔空间和装配。RJ45 的丝印若出现 OBD 或 J1962 字样，须同时标明 RJ45 或以太网以消除歧义。

[丝印与分层检查器](../scripts/panel_lint.py)同步执行以下规则（见[规则表](../assets/interface-rules.json)与[工业设计规范](panel-design.md)）：
- 外部面板禁止印制 `SOC / SWITCH / MCU / PCB / SERDES` 等内部架构词；
- 外部同轴/HFM 座未获已核实依据前不得印制 `CSI / MIPI`，外部 `dp / hdmi_a` 座不得印制 `EDP / LVDS / DSI`；
- 组标题与子端口重复同一关键词、同面多个未防呆同型多针座（建议改用 `ecu_64_a..d`）、以及内部板卡丝印残留 `openItems` 待定协议字样，均写入 `manifest.panelLint` 与告警。

## 交互和回查

`presentation.language` 可选 `zh-CN` 或 `en`。独立插座需要联合特写时，把 `presentation.detailParts` 设为 2 到 32 个同组、同侧、互不重复的实例 ID，第一个与 `studio.macro` 一致。目录件共壳子口沿用旧版自动取景。STEP 的逻辑子口共用一个实体，特写目标填写该实体的 ID。Blender 计算联合包围盒，对每个实例分别做 9 × 9 射线采样，每件至少命中 4 次。结果见 `rendered.json` 的 `macro.visibleByPart`。网页交互特写沿用同一组目标，检查模式可单选。360° 演示保持整机取景。双端采用不同构图，不能拿特写做像素一致性判断。

`hardware.py check` 输出 `interfaces`。独立基准如已启用，应包含经核准的接口映射。修改接口后用 [topology.py diff](topology.md) 对照基准路径和图纸。边的 `affectedParts` 包含基准中显式经过该边的目录实例。来自原通道的隐式路径沿用通道的接点报告。
