# 从硬件连接到装配件

系统图定义电气连接，装配模型定义实物位置。两者通过稳定 ID 关联。图上输入在左、处理居中、输出在右，实际面板朝向和开孔由装配资料决定。只有截图时先另建连接表，逐条核实，禁止从图元距离推断接线。

## 建立可复核的记录

需要把诊断、网络、维护和电源口一并展示时，另在 `mapping.json` 填写[接口目录](interfaces.md)，保留原有 `channels` 的计数范围。对照基准时比较目录位号与实物、规格、用途、丝印和路径。基准缺失时无法识别两份记录中同时发生的对调。

[四路采集示例](../assets/examples/recorder/)把目标 4 路、能力 12 路和本次配置 4 路分开。采集、转发和显示链路都是示例建议。它们不能作为硬件规格或实测结果。各文件使用同一 `variant` 和版本号 `version: 1`。

| 文件 | 主要内容 |
| --- | --- |
| [system.json](../assets/examples/recorder/system.json) | `page` 对应 draw.io 页 ID。每个节点有 `id`、`label` 和从左到右的非负整数 `column`。每条边有唯一的 `id`、`source`、`target`、`channel`、`label` 和 `basis`。节点与边共享 ID 空间。 |
| [mapping.json](../assets/examples/recorder/mapping.json) | `channels` 逐一列出当前配置的物理通道、输入边、接插件、接点与可单独定位的装配件。可选的 `components` 把节点 ID 映射到至少一个装配件 ID。 |
| [baseline.json](../assets/examples/recorder/baseline.json) | `system`、`mapping` 两个字段保存独立核准的连接表及装配对应关系。示例只用于回归演练。实际基准应从已审版本单独保留，不能在每次生成图时用当前值重写。 |

信号族 `signal` 取 `video`、`audio`、`communication`、`control`、`power` 或 `rf`。方向 `direction` 取 `forward`、`reverse`、`both` 或 `none`，分别表示从源到目标、从目标到源、双向、无箭头。默认值为 `video` 和 `forward`，其他类型应明确填写。物理双向连接只计一条边。主辅线 `lineRole` 可指定 `primary` 或 `secondary`，视频、音频和通信默认主线。

`basis` 区分需求 `requirement`、建议 `proposal` 和已核实项 `verified`。完整项目对已核实项要求 `sourceRef` 指向同类来源。内部证据留在项目内，预览只显示依据类别。速率和复用约束需经资料核准后填入 `label`。链路身份使用页 ID 和边 ID，标签与坐标仅供阅读。

### 直接连接与视频汇聚

直接连接可按下例记录，适用于各信号族。

```json
{"channel":"LAN1","edge":"net1","connector":"J2","contact":"A","part":"jack5"}
```

一个物理接点可在 `services` 中列出附带的供电或控制边 ID。例如 `{"channel":"C1","edge":"in1","connector":"J1","contact":"A","part":"cam1","services":["bias1"]}` 只计一个物理接点。辅助边须已在系统图中声明，与主边至少共享一个端点，且不得占用其他记录的主边或辅助边。基准复核会比较这组 ID。端点相连只说明图的连通性。是否共缆、怎样耦合、极性与电气限制仍需接线资料确认。未提供辅助边时保持原行为。

视频经前端汇聚时补充 `output` 和 `vc`，两项必须同时出现。下例将同轴通道 `C1` 接至 `J1` 的 `A` 接点，对应模型件 `jack1`。视频从 `in1` 进入前端，再占用 `out1` 上的虚拟通道 0。

```json
{"channel":"C1","edge":"in1","connector":"J1","contact":"A","part":"jack1","output":"out1","vc":0}
```

- 每个物理通道、每组接插件与接点、每个可选中接点实例只能占用一次。同一输出上的虚拟通道号不得重复。四联件可以共用外壳，保留四个可定位的接点 ID。外壳开孔数另查机械资料。
- 汇聚要求输入终点等于输出起点，且两段均允许视频顺向传输。对声明汇聚的前端，全部视频输入必须有对应记录。虚拟通道号只检查非负整数与冲突，器件实际支持范围另行核对。
- `channels: []` 表示仅做外形评审，产生未映射警告。系统仍需提供节点和链路。未提供独立基准时，即使当前文件内部一致，也不能排除两路整体互换。

## 原生图的读取和复核

在本 Skill 根目录执行。例子把新图写到临时目录，不改变手调图。

```bash
case_dir=assets/examples/recorder
review_dir=$(mktemp -d)
python3 -B scripts/topology.py export "$case_dir/system.json" "$review_dir/new.drawio"
python3 -B ../cockpit-system-diagram/scripts/check-drawio.py "$review_dir/new.drawio"
python3 -B scripts/topology.py extract "$review_dir/new.drawio" --page capture
python3 -B scripts/topology.py diff "$case_dir/system.json" "$review_dir/new.drawio" \
  --baseline "$case_dir/baseline.json"
python3 -B -m unittest discover -s tests -p test_topology.py -v
```

- `export` 仅新建文件。它复用相邻 [cockpit-system-diagram](../../cockpit-system-diagram/SKILL.md) 的纯方框模板、离线字体和图例。概览支持相邻列从左到右连线，单节点每侧最多 4 条边。适用于一页内的简明主链。展开端口、分支总线、跨列路由、板级边界、无源件贯通与预留链路沿用[原生工作流](../../cockpit-system-diagram/references/native-workflow.md)，逐图检查。平面概览的每条边使用独立通道键。同一侧的多条折线向同一方向汇入或引出时，按对端顺序错开拐点。对照导出的实图检查独立的网络通道是否出现共线段或标签压线。
- `extract` 只读打印各页已识别的节点、端口、父级、边与疑点。可指定页 ID。读取 UTF-8 原生、压缩或转义 XML，支持 `object`、`UserObject` 与裸 `mxCell`。单文件及每个解压页上限 32 MiB。无页 ID 的旧页使用临时序号并报告，裸 `mxGraphModel` 以 `graph` 标识。旧图缺失的通道键、方向或角色留待人工匹配。导出的核对数据可能含原图标识，应留在本机。
- `diff` 以系统指定的页 ID 定位图页。对比节点、各边两端、`channelKey`、箭头、信号族、主辅线及依据类别。坐标、字号、折点和对象排列不参与拓扑比对。退出码 0 表示核对字段一致，1 表示存在差异或疑点，2 表示输入无效。
- 本工具生成的概览还核对标题、含配置和依据的副标题、名称、可见边标签与节点父级。标题对象以 `hardwareView=compact-v1` 标识，旧版按纯方框器件、列号及链路依据识别。概览节点均属于默认图层 `1`，把外设拖入处理器将触发 `parent` 差异。已有分层原生图保留自身标题和容器层次，需要核对归属的节点在 `system.json` 显式记录 `parent`。
- 指定基准时，差异逐项给出基准值、系统值、图面值，以及从基准可追踪的接点与部件。状态 `drawing` 或 `system` 表示单侧变化，`both` 表示两侧一致修改，`conflict` 表示双方改成不同的值。缺少基准时只做双向比较。物理接点和部件的当前分配由完整项目校验另与基准比对。
- 发现变更时保留原始手调图和差异记录。由负责人确认受影响的端口、装配件及派生视图，再分别更新结构化记录、图中对应元素和已审基准。脚本不自动合并或写回。

### 通道键连续性

`compact-v1` 与旧版平面概览按页检查 `channelKey` 唯一性。两条边即使没有共同端点，也不得在同一页重用通道键。不同页可复用同一键。

原生图允许一条物理链路经一个或多个无源接插件分段。复用同一键的各段须构成一条连续、无分支、无环的路径。

- 相邻段须在同一 `connector` 或 `port-strip` 贯通。接插件属于板卡或机壳时，两段对端须分处该边界内外。标有 `panelSide` 的接插件须能追溯到物理边界。
- 展开端子时，两段须对应同一子端子。可直接连接端子，也可用外壳锚点匹配端子中心。左右面板按 Y 轴、上下面板按 X 轴匹配，容差为 0.01 px，且只能匹配一个端子。
- 各段 `signalClass` 一致。`startArrow` 与 `endArrow` 决定方向，单向链路在接点一进一出，双向或无箭头链路两侧标法一致。允许反向绘制并同步反转箭头。

无法确认连续性时，`extract` 在 `issues` 中记录通道键、相关边 ID 与原因，`diff` 将其计为疑点。分段通过检查后仍需人工核实与 `system.json` 简化边的对应关系，系统记录仍要求每条边使用独立通道键。

校验通过只说明参与核对的字段一致。多页其余内容、隐藏字段、接线顺序、带宽、供电、协议支持、装配净空和实际画面仍需分项检查。对外交付前另行检查所有可见文字及原生图元元数据。
