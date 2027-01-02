---
name: astah-uml
description: 按 Astah 风格绘制和审查软件架构与行为 UML 图，适用于技术 Wiki、跨进程及多虚拟机设计、现场故障分析和 JSON 模型版本比较。七类视图可离线导出 SVG。可选本机 Astah Professional 桥接读取 .asta、按图导出 PNG，新建原生工程仅支持基础时序图。
---

# Astah UML

## 能力与选择

先确定读者需要核对的关系。已有文档沿用图号和视图职责。按任务读取参考资料。

| 交付物 | 输入与能力 | 适用范围 |
|---|---|---|
| 独立 SVG 和可编辑 JSON | 单图、共享工程、调查报告选图 | 下列七种图的约定子集，Python 3.10+ 标准库 |
| [版本比较](references/compare.md) | 两个单图或两个工程的 JSON | 组件、归属、部署、接口、关系、时序和显式布局 |
| [读取 .asta 与导出 PNG](references/bridge.md) | 已有 Astah Professional 工程 | 列出视图，按图 ID 核对图元或导出图片 |
| [新建 .asta](references/bridge.md) | 显式指定消息类型的基础时序图 | 已在本机 7.2 验证同步、异步、返回及保存重开。其余六种图仅生成 SVG 和 JSON |

| 读者的问题 | 视图 | 参考 |
|---|---|---|
| 谁依赖谁，谁注册、回调或提供接口 | 组件图 `architecture` | [建模与配色](references/architecture.md)、[模型与布局](references/model.md) |
| 制品安装在哪个节点，库在哪个进程中运行 | 部署图 `deployment` | [部署关系](references/architecture.md#三种结构视图) |
| 直属部件如何装配，外部端口如何委托 | 组合结构图 `composite` | [部件、装配和委托](references/parts.md) |
| 一次请求的执行顺序与分支 | 时序图 `sequence` | [消息与证据](references/sequence.md) |
| 事件如何改变状态，活动由谁完成，类型如何协作 | 状态机图 `state`、活动图 `activity`、类图 `class` | [行为和类型](references/additional.md) |

### 绘图用途与合规级别

以 [OMG UML 2.5.1](https://www.omg.org/spec/UML/2.5.1/) 为依据。每个视图分别设置 `mode` 和 `conformance`。脚本校验已实现的 UML 子集，不能用于完整模型合规认证。

| 用途 | mode | conformance | 规则 |
|---|---|---|---|
| 日常技术 Wiki、源码架构 | `standard` | `engineering`（默认） | 允许进程边界、工程关系和实线数据流 |
| 明确要求严格 UML 的设计评审 | `standard` | `strict` | 限定标准子集。遇到不支持的语义，说明缺口，禁止自动降级或替换关系 |
| 故障取证 | `investigation` | `engineering` | 自定义证据图。按用途与证据等级编号，UML 消息箭头保留原义 |

严格子集与工程扩展的具体范围见[模型规则](references/model.md#合规级别)。日常 Wiki 默认采用下列运行边界。

### 运行边界

结构图中，设备、虚拟机和执行环境用立体节点。进程用 `«OSProcess»` 二维实线框，线程用 `«thread»` 二维虚线框。图源沿用 `process` 和 `thread`。绘制 IPC 时，先确定通信两端所在的进程，再按[结构图边界](references/architecture.md#结构图边界)区分进程内调用、跨进程传输和跨虚拟机传输。

### 可选的智能座舱软件架构布局

仅当用户明确要求按智能座舱软件架构布局绘制组件图（`architecture`）时，才参考 `architecture-diagram`。仅提及座舱、AAOS、PVM 或 GVM 时，沿用默认布局。

在同级 [architecture-diagram](../architecture-diagram/SKILL.md) 目录中按需查阅以下内容。

- 跨 VM 主图参考 `SKILL.md` 的 `Deployment skeleton reference` 和 `references/layout.md` 的 `Macro layout`。例如 PVM 在左、GVM 在右，顶部对齐，公共 Hypervisor 位于两者下方。
- 单域局部图及各 OS 内部分层参考 `references/modeling.md` 的 `Deployment gate` 和对应平台小节。只画实际参与的域与层，保留已核实的部署关系。

只借鉴相对位置和技术分层。UML 图元、来源配色、连接点、布线和 SVG 输出仍遵循本 Skill 的规则。

## UML 图形语言与命名规范

所有图种均遵循**英文命名、中文注释**。移除中文注释后，图中的对象、职责边界、交互方向与分支条件仍应清晰。

### 英文命名

| 语义 | 必须使用英文的字段 | 示例 |
|---|---|---|
| 组件、进程、线程、服务、设备、类、接口、生命线、状态、活动 | `components[key][0]` | `coreservice`、`DrivingInfoModule`、`Save Position` |
| 操作系统、虚拟机、软件分层、子系统、泳道与复合状态 | `domains[].name` | `QNX Host`、`Application Layer` |
| 端口接口、类成员、方法及状态内部行为 | `ports[key].interface`、`members`、`operations` | `IRoute`、`+ publish(): void`、`entry / pause()` |
| 图框模型名、实例角色与关联端角色 | `frame`、`roles[key]`、`srcEnd.role`、`dstEnd.role` | `AudioRouting`、`publisher` |
| 消息、调用、返回、事件、关系与数据流、控制流标签 | `links[].label`、`relations[key].label` 及 `ref` 引用的交互名 | `getSpeed()`、`SERVICE_UP`、`Vehicle Speed` |
| 转移动作与守卫条件 | `links[].effect`、`links[].guard`、`fragments[].guard`、`operands[].guard` | `pause()`、`valid`、`else` |

1. 优先沿用源码、接口定义和部署配置中的原名，保留大小写、命名空间、下划线及路径。
2. 没有具体代码实体时，优先使用行业标准名称和通用缩写。抽象关系使用简短的英文短语，如 `Vehicle Speed`。
3. 方法签名及调用形式须有源码依据。概念性操作可以写 `Subscribe Vehicle Speed`，不可为它虚构方法名或接口。

### 图框、角色与连线

- `frame` 对应所画元素的所属模型或命名空间，填英文名称。中文图题写入 `title`。同一类型出现多次时，优先用 `roles` 区分 `publisher : AudioProxy` 与 `subscriber : AudioProxy`。只标角色名也可表达生命线。
- 结构图的依赖标明依赖对象或接口，信息流标明传递的数据。区分 `Vehicle Speed` 与承载它的 `SHM`。使用工程数据流时可标为 `Speed Update (SHM)`。装配与委托标明接口名。
- 时序图请求写操作或信号名，回复与请求对应，例如 `speed = getSpeed() : 80`。用 [covered](references/sequence.md) 限定片段覆盖的连续生命线。区别同步自调用与异步投递。
- 活动图控制边可命名，守卫另填 `guard`，勿用边名代替对象流。状态机区分内部转移与触发退出、进入的外部自转移。类图用 `- target : Target [0..1]` 或关联端表达持有关系，导航方向由关联端指定。见[行为图和类图](references/additional.md)。

### 中文注释

组件按 `[英文名称, 职责说明, 来源]` 编写，例如 `["DrivingInfoModule", "车速与挡位状态处理", "OEM"]`。组件框上方用粗体显示英文名称，下方用较小字号说明职责。连线只保留简短的英文标签，设计意图、约束和异常情况放在 `details`、`notes` 或独立时序注记中。名称与连线标签的每一行均使用英文，中文解释单独标注。

普通时序注记（`kind` 为 `注记`）的 `label` 和 `status` 可用中文。`ref` 片段占用的注记表示交互名，须用英文。图标题、描述、阶段与时间说明、来源图例和证据标记可用中文。

### 自动校验

生成 SVG、用 `--select` 展开单图或新建原生时序图时，[命名校验器](scripts/naming.py) 检查所选视图引用的名称与标签。违规时列出字段路径和字符位置，停止输出。校验允许英文字母、数字、代码标点、常用 UML 与数学符号，保留 `Δt ≤ 50 μs`、`1 kΩ` 等表达。用词是否准确、标识符是否与源码一致仍需核对。

旧图可用 `--extract` 提取内嵌模型，也可用 `compare.py` 比较改名前后的模型。保留内部键与关联关系，修改名称和标签后重新绘制。

## 核实模型

1. 复用现有 JSON，或从可信 SVG 提取内嵌单图。对照源码、构建配方、实际链接和运行记录确定组件来源及宿主。按 [分层与来源规则](references/architecture.md) 分清基础实现、定制方和集成方。
2. 分别追踪依赖、注册与回调。核实 connect、listen、实际发送方和接收方。用图框或图注明确代表实例。多图复用稳定的组件键，关系集中维护，各视图独立安排布局。
3. 新模型指定 `version: 2`。设计图用 `standard`。现场调查用 `investigation`，逐条标记依据和时间精度。缺少发送记录时写注记，禁止据此画出发送、阻断或丢失。详见 [调查规则](references/model.md#故障调查)。
4. 要求原生工程时先运行桥接 `probe`。核对支持的图种、消息及本机环境。若能力不足，保留完整的 JSON 与 SVG，说明实际限制，勿改扩展名或静默删减信息。

## 绘制与交付

从本 Skill 目录运行。以下示例将同一工程的组件图导出为可编辑 SVG，验证单图重绘一致性。

```bash
out=$(mktemp -d)
python3 -B scripts/render.py assets/examples/route-service.json "$out/view.svg" --view callbacks --embed-model
python3 -B scripts/validate.py assets/examples/route-service.json --view callbacks --embed-model --svg "$out/view.svg" --width 760
python3 -B scripts/render.py "$out/view.svg" "$out/view.json" --extract
python3 -B scripts/render.py "$out/view.json" "$out/check.svg" --embed-model
cmp "$out/view.svg" "$out/check.svg"
```

- 组件图、部署图和组合结构图遵循[连接点与中轴线](references/model.md#连接点与中轴线)约定。单线居中，同一条边的 N 个连接点按 i/(N+1) 等分。上下层对齐中轴线，箭头垂直入边。优先直连，注册与回调对称，标签向外避让。手工布局优先设置 boxes，保留自动布线。
- 跨域标签先交给渲染器自动避让。委托端口向外预留 43 个单位放置提供接口或需求接口。相邻泳道可共用竖边。并行分支独立结束用 `flowFinal`，任一分支到达时终止整个活动才用 `final`。
- [可读性检查](scripts/validate.py)重绘指定视图，带 `--svg` 时逐字节核对已有成图。按 `--width` 指定的 CSS 像素宽度等比缩小，默认 760，不将小图放大。最小字号低于 10px 时警告，10px 至不足 12px 时提示，两者均不阻止出图。可选 `--fonts` 使用本机 PyGObject、Pango 和 PangoCairo 检查缺字，实测宽度超过估算值 1px 以上时提示复核。字体实测不改变排版。
- 审查时先核实定义与实现，再看几何。检查端点、宿主、方向、来源色、图例及异常路径。在正文宽度和放大视图中确认字体、文字与端口间距。脚本无法判定真实职责或现场事实。
- 保留完整工程。默认单独交付 JSON 与 SVG。确认图源可以公开后才用 `--embed-model`，核对可见文字、标识符、说明与元数据。工具无法自动识别全部敏感内容。
- 修改已有插图前保留备份，在临时目录验图通过后再替换。保留 Markdown 相对路径，按项目流程同步站点。
- 维护时运行 `python3 -B -m unittest discover -s tests`。本机具备兼容 Astah 和 JDK 时加 `ASTAH_NATIVE_TEST=1`，验证原生保存、回读及 PNG 导出。
