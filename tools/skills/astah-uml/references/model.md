# 组件、部署与组合结构模型

## 入口

```bash
python3 -B scripts/render.py assets/examples/sa8397.json deployment.svg
python3 -B scripts/render.py assets/examples/pm-notify.json pm.json --view components --select
python3 -B scripts/render.py pm.json pm.svg --embed-model
python3 -B scripts/render.py pm.svg restored.json --extract
python3 -B scripts/render.py assets/examples/pm-notify.json ready.svg --view ready
python3 -B scripts/render.py report.json evidence.svg --index 1
```

输出已存在时默认停止。确认备份后可加 `--force`。生成 SVG 和 `--select` 均校验英文命名。旧图可先用 `--extract` 提取内嵌模型，保留组件键与关系引用，将中文名称和标签改为英文后再绘制。单图使用 `diagram`，工程使用 `views` 与 `--view`，故障报告使用 `diagrams` 与从 1 开始的 `--index`。报告不能嵌入或直接导出为单图模型。确需公开时另建经审核的单图。

## 最小模型

```json
{
  "version": 2,
  "components": {
    "app": ["Player", "提交播放请求", "OEM"],
    "svc": ["AudioService", "管理音频焦点", "原生"]
  },
  "diagram": {
    "type": "architecture", "title": "播放器与音频服务",
    "mode": "standard", "conformance": "strict", "frame": "AudioPlayback",
    "layout": [["app"], ["svc"]],
    "links": [{"src":"app","dst":"svc","relation":"usage","label":"Audio Focus API"}]
  }
}
```

示例中的名称和来源仅为演示。组件键对应 `[英文名称, 功能说明, 来源]`。中文职责说明放在第二项，额外注释可放在 `details` 或 `notes`。来源为原生、OEM、芯片厂商、Tier1、第三方、硬件或待核实，色值见 [common.py](../scripts/common.py)。`title` 和 `description` 用于 SVG 的标题与说明。宽度 `width` 默认 1080，允许 760–1800。

## 合规级别

`mode` 选择设计图或取证图。`conformance` 约束能使用的建模元素。两者都写在单个视图中。

- **engineering** 是默认值。允许使用工程标签、实线数据流、虚拟机、进程、线程和分层边界。已有 v2 图源可以沿用。英文 `frame` 可选，未填写时省去 SVG 图框。旧图中的中文 `frame` 可通过 `--extract` 读出，重新渲染前改成英文或删去该字段，中文图题放在 `title`。
- **strict** 仅接受 `standard`。本工具要求显式填写英文 `frame`，时序消息明确指定 `messageType`，同图生命线能按显示名称唯一识别。拒绝 `vm`、`process`、`thread`、`layer`、`dataFlow` 以及[工程关系](architecture.md#判断箭头方向)。`os` 映射为标准执行环境。连接器标签须与两端接口名称一致。还会检查部分守卫和成员表示法。具体模型的所有权、术语和实际调用方向由作者核实。

依照 [UML 2.5.1 附录 A](https://www.omg.org/spec/UML/2.5.1/PDF#page=725)，图框名取自包含所示元素的命名空间或所属模型。英文是本 Skill 的命名约定。脚本采用 `cmp`、`dep`、`sd`、`stm`、`act`、`class`。组合结构图根据宿主选填 `frameKind: "class"` 或 `"cmp"`，省略时只显示模型名。取证图独立标明 Evidence。

## 多视图工程

[pm-notify](../assets/examples/pm-notify.json) 的 components、ready 和 rejected 视图共用组件。ready 和 rejected 复用两条调用，分别描述两种应答。修改布局不会更改其他视图。

- 工程顶层提供 `version: 2`、`components`、可选的 `relations` 和 `views`。用 `views` 下的键选择一张图。把共用边放在 `relations`，在视图的 links 中用 `{"ref":"enter"}` 引用。引用时允许的覆盖字段取决于图种。结构图支持 points、labelAt、offset，手工 points 与自动 offset 互斥。类图、状态机图和活动图支持 points、labelAt。时序图只接受 ref。改变语义时请定义新关系。
- 参考 [音频代理库双实例](../assets/examples/dual-proxy.json)。同一库出现于多个宿主时，在 diagram 或对应的单个视图中设置 `"instances":{"libA":"library","libB":"library"}`，在 layout、parents 和端点中按实例键引用。保留稳定的键用于 [版本比较](compare.md)。
- 结构图与时序图可同时设置 `"roles":{"libA":"publisher","libB":"subscriber"}`。脚本显示 `角色名 : 类型名`，匿名角色填空串，未设置的实例显示原名。角色名无需在组件定义中重复，类型名与来源仍由组件定义给出。
- `--select` 展开当前视图并校验可渲染性。单图无须依赖工程即可重画。默认 SVG 不含源模型，`--embed-model` 只嵌入当前视图引用的组件与展开后的关系。提取结果无法恢复其他视图或共享关系注册表。独立保存完整工程。工程的 findingRefs 在导出前先校验，再连同结论注册表一起从单图模型中排除。普通单图含内部引证时须先另存公开副本。

## 标准 UML 结构

新模型默认 `mode: "standard"`。architecture、deployment、composite 共用结构绘制功能。在 symbols 中用实例键指定 component、interface、artifact 或 node。显式 symbols 优先，兼容旧模型时硬件默认 node。文件制品用 artifact，运行时组件用 component。进程和线程通过 domains 表达，类型与图形见[结构图边界](architecture.md#结构图边界)。

| relation | 用法 |
|---|---|
| dependency、usage | 客户依赖供应者，usage 添加 «use» |
| realization | component 指向 interface，虚线空心三角 |
| association | 无向实线关联 |
| flow | UML 信息流，虚线箭头并标注 «flow» |
| dataFlow | 本地数据流约定，实线开口箭头 |
| link、load、register、call、callback、create、read | 工程扩展，见 [方向与依据](architecture.md#判断箭头方向) |
| deployment | 仅用于部署图。artifact → node，标注 «deploy» |
| manifestation | artifact → component 或 interface，标注 «manifest» |
| assembly | 两端方形端口，需求接口为半圆，提供接口为圆球 |
| delegation | 组合结构图外部组件边界与直属部件之间的委托连接器，见[端口与部件](parts.md) |

每条连接写明 src、dst 和英文 label。默认关系为 dependency。静态边声明顺序不表示执行先后。每个端口连接一条 assembly 或 delegation，接口名须匹配。assembly 用 `srcPort` 和 `dstPort` 指定端口，src 使用 required，dst 使用 provided。装配必须直连，普通框边缘净距至少 70，立体节点右侧或上方另留 6。delegation 的两端须同为 required 或同为 provided，路径用 points 指定。

```json
{
  "ports": {
    "out":{"owner":"app","role":"required","interface":"IFocus"},
    "in":{"owner":"svc","role":"provided","interface":"IFocus"}
  },
  "links":[{"src":"app","dst":"svc","srcPort":"out","dstPort":"in","relation":"assembly","label":"IFocus"}]
}
```

## 布局与边界

### 连接点与中轴线

以下为组件图、部署图和组合结构图的默认布局约定。UML 关系的方向和含义由模型决定。

同一组件的上、下、左、右四条边各自计数。每条边合并计算连入和连出的端点，包括装配接口。水平边从左向右、竖直边从上向下编号。边长为 L，N 条连接中的第 i 个端点距起点为 `L × i / (N + 1)`，其中 i 从 1 开始。

| 同边连接数 | 端点位置 |
|---|---|
| 1 | 1/2，几何中点 |
| 2 | 1/3、2/3 |
| 3 | 1/4、1/2、3/4 |

- **对齐**。将上下层连续调用的组件排在同一垂直中轴线上。左右组件对齐水平中轴线。不同宽度的组件按中心对齐。自动布局会在文字放得下时收窄上下同轴的组件，使居中的多条平行线两端间距相等。必要时先移动或调整组件框，保留两端的中心连接点。
- **布线**。端点垂直进出边界。无障碍且端点对齐时直连，其他情况使用正交折线。多个对端按所在位置排序，减少交叉。独占同一对边的注册与回调使用对称的两条线，注册在上方或左侧。
- **文字**。平行双线的标签优先放在两线外侧。常规位置无法容纳全图标签时，渲染器按连线穿过的域边界划分线段，按子段长度从长到短尝试中点两侧的位置。立体节点的顶面和右侧面计入避让范围。显式填写的 `labelAt` 保持固定，若与边框或其他图元冲突则报错。自动放置失败时，可将标签分为两行、增加留白或用 `labelAt` 微调。
- **手工例外**。给出 boxes 仍可自动分配端点。points 锁定整条路径，offset 锁定两端相对边中点的位移，两者互斥。显式端点占用本边最近的等分位置，其余位置分配给自动端点。旧图保留手工约束。改用自动布局时移除相应的 points、offset，再复核 labelAt。端点过密或固定路径冲突时应加宽、加高或拆图。

[pm-notify 组件图](../assets/examples/pm-notify.json) 的 components 视图让两条服务分支分别沿中轴线垂直连接。videoCore 内注册与回调共用一对边。[路由服务](../assets/examples/route-service.json) 的 callbacks 视图演示竖直双线。

### 几何与避让

- layout 逐行列出实例键。自动布局支持同行、相邻层和跨层，使用正交折线，有限次回溯。遇到密集连线时增加间距或手工设点。自动端口可用整数 offset 调整。
- 手工布局同时填写 height 和 boxes。每个实例都有整数框 `[左, 上, 宽, 高]`，距图面左右边及底部至少 20，上边至少 66。height 为图例追加前高度。名称、说明及连线标签最多两行，用 JSON 换行转义。可用 details 按键追加最多三行说明。
- 参考 [SA8397 双虚拟机](../assets/examples/sa8397.json) 和[双进程共享库](../assets/examples/dual-proxy.json)。domains 中每个域给出 id、英文 name、box、type。子域用 parent 指定父域，实例用 parents 指定直接宿主。无 id 的旧版平面域沿用位置判断。
- 只有立体节点在上侧、右侧各多占 6 个单位。进程、线程等二维边界按 box 原尺寸检查归属与避让。结构图域标题 `align` 默认左对齐（`start`），可选居中（`middle`）或右对齐（`end`）。两侧均有垂直连线时，居中可为两条通路留出空间。旧图重绘时按实际显示的 `«OSProcess»`、`«executionEnvironment»` 等标识复核标题宽度与连线间距。
- 有域、批注或自定义高度时需要手工布局。notes 由 title、text、box 组成。连线可单独指定 points 和 labelAt。首末点垂直落在正确组件的边缘，距角至少 10。折点正交。labelAt 是标签中心坐标。连线与标签须避开节点、无关域、其他连线和标题，并留在两端共同的宿主边界内。
- 公开前用正文宽度复核字形和折行。绘图器按 Liberation Sans 常规与粗体的字宽估算 ASCII 文本，客户端字体替换会影响字距。

## 故障调查

旧版未声明 version 的组件图和时序图默认使用 investigation。新取证图显式设置 `mode: "investigation"` 和 `conformance: "engineering"`。用 kind 表达控制、反馈、记录、恢复或故障，用 basis 表达设计、实测或推测。每组用途与依据对应一个图内编号，例如 E1。图例列出其含义。编号在渲染时生成，不写回消息名或原模型。

写明 `messageType` 或 `relation` 时使用对应符号。缺少类型的旧调查边用实线工程箭头，不能推断同步、异步或回复。旧 kind 为设计或推测时兼容同名依据。依据矛盾会拒绝绘制。只在确有阻断依据且未指定 UML 关系或消息类型时设置 blocked。未观察到发送时见[时序图注记](sequence.md)。

- `findings` 里的结论使用唯一 id 和 level。视图上的 findingRefs 指定整张图涉及的结论，校验引用存在性。具体消息和时序注记上的 findingRefs 还会按 basis 核对等级。实测只能引用已证实结论，推测只能引用强推断或待确认结论。设计关系只核对引用是否存在。调查消息和注记引用结论时需标明依据。
- 图面上的调查注记会直接标出已填写的依据。用 `kind: "注记"` 和 status 表达“未观察到发送”。程序会拦截部分常见矛盾文字，无法依据自然语言自动确定事实。作者仍需核查是否存在真实发送记录。
- 现场时间与标识可能出现在文字或元素属性中。公开前审核实际选中视图。调查报告不支持直接嵌入和提取为可发布模型。

## 模型约定与兼容

不同结构视图的适用条件见[建模规则](architecture.md)。[UML 2.5.1 §20.1](https://www.omg.org/spec/UML/2.5.1/PDF#page=712) 的信息流可独立表示或标在实现通道上。本工具支持前者，`flow` 标签写传递的信息名称。需要保留实线工程数据流时使用 `dataFlow`。旧图以 deployment 表示普通两个组件依赖时，应改为 architecture 与 dependency，或者按实际部署补齐宿主和制品。
