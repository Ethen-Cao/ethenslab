# 状态机图、活动图与类图

[媒体休眠示例](../assets/examples/behavior.json) 用六个视图解释虚构的媒体服务。名称与来源只供演示。这三种图使用 `standard` 模式，由本地 SVG 渲染器生成。

```bash
python3 -B scripts/render.py assets/examples/behavior.json state.svg --view power-state
python3 -B scripts/render.py assets/examples/behavior.json nested.svg --view composite-state
python3 -B scripts/render.py assets/examples/behavior.json activity.svg --view prepare-actions
python3 -B scripts/render.py assets/examples/behavior.json independent.svg --view independent-flows
python3 -B scripts/render.py assets/examples/behavior.json lanes.svg --view service-lanes
python3 -B scripts/render.py assets/examples/behavior.json class.svg --view media-types
python3 -B scripts/render.py assets/examples/class-ends.json ends.svg
```

在 `layout` 中逐行排列节点键。所有节点都从 `components` 取英文名称和可用中文书写的说明，包括初始、终止、分支等控制节点。用 `symbols` 按键声明特殊图元。控制节点的名称和说明保留在 SVG 的 title，图面只显示符号。只给类和接口使用来源色。边使用 `src`、`dst` 和可选的单行英文 `label`。

## 状态机图（state）

- 默认图元 `state` 显示状态名称与说明。`members` 中的行为和内部转移替代图面上的说明，按类别分栏。每项写一行，例如 `["entry / pause()", "do / save()", "exit / notify()", "Progress [valid] / refresh()"]`。前三项分别表示进入行为、持续行为和退出行为。同一状态的每类行为最多一项。最后一项为内部转移，触发后状态保持活动，不重复退出和进入。
- 外部自转移用 `src`、`dst` 相同的边和显式折返路径表示，重新执行退出和进入行为。避免用自回路表示保持当前状态的事件处理。状态变量写入相应类的属性栏。脚本按 `entry /`、`do /`、`exit /` 识别内部行为，其余成员按内部转移排版，不解析事件或动作语言。
- `initial` 为初始伪状态（Initial Pseudostate）。最外层和每个复合状态内的区域分别允许至多一个初始伪状态。初始伪状态没有入边，只有一条出边。初始转移可以用 `effect` 指定动作，不能带触发事件 `label` 或守卫条件 `guard`。例如 `{"src":"start","dst":"idle","effect":"reset()"}`。
- `final` 为终态，只接收入边。`choice` 用菱形表示一次选择。本子集要求一条入边、至少两条出边，出边须有不同的非空守卫条件。
- 转移用 `label` 表示触发事件、`guard` 表示守卫、`effect` 表示动作。渲染器自动加上分隔符，例如 `Suspend Request [Ready] / pause()`。守卫填布尔条件，如 `valid`。选择伪状态与活动图决策节点存在兜底分支时，该分支的 `guard` 填 `else`，不加方括号。守卫的互斥性和完备性需根据代码核对。
- 复合状态（Composite State）用 `domains` 声明圆角边界，类型为 `state`。示例 `composite-state` 中，`Media Session` 包含 `Playing` 和嵌套的 `Suspend Sequence`。收到休眠请求后，箭头跨过内层边界，进入 `Preparing for Suspend`。唤醒时从 `Ready` 返回 `Playing`。
- 每个复合状态只有一个区域。转移两端都填写实际节点的键。边界不能直接作为转移端点。历史伪状态、正交区域和复合状态自身的进入退出动作暂未建模。

## 活动图（activity）

默认图元 `action` 用圆角矩形表示动作。同一活动可以有多个初始节点（Initial Node），每个 `initial` 在本子集内为零入一出。

| 图元 | 含义 | 入边与出边 |
| --- | --- | --- |
| `decision` | 判断，沿满足条件的路径执行 | 一入多出，每条出边填不同的 `guard` |
| `merge` | 合并互斥路径 | 多入一出 |
| `fork` | 并行分叉 | 一入多出 |
| `join` | 等待并行分支完成 | 多入一出 |
| `flowFinal`（⊗） | 流终止节点（Flow Final Node），只结束到达该节点的流，其他并行分支继续执行 | 至少一条入边，无出边 |
| `final`（◉） | 活动终止节点（Activity Final Node），任一分支到达时终止整个活动 | 至少一条入边，无出边 |

`independent-flows` 中，保存播放进度和释放音频输出的分支分别以 `flowFinal` 结束。`prepare-actions` 需要等待两项操作都完成，再报告准备结果，因此使用 `join` 汇合，最后用 `final` 结束活动。

判断和合并使用菱形，分叉和汇合使用水平粗线。同步条从上边或下边垂直接线，距左右端至少 12。普通节点和同步条同排时，自动连线从上方绕入或从下方引出。同排两个同步条彼此相连时，应分行或用 `points` 指定折点。

活动边表示控制流（ControlFlow），`label` 可填边名，`guard` 单独填写守卫条件。需要表达处理动作时使用动作节点。脚本不支持对象流（ObjectFlow），不能靠把控制边命名为数据载荷来表达对象传递。

垂直泳道（Activity Partition）用 `domains` 的 `lane` 类型标明动作的执行者。所有泳道等高且上下对齐，每个节点归入一个泳道。`service-lanes` 中左泳道从 x = 20 开始，宽 500，右泳道从 x = 520 开始，两者共用一条边线。跨泳道连线垂直穿过边线，纵向线段与边线至少相距 6。分开绘制的泳道间距至少为 4。暂不支持嵌套泳道或异常处理区。

## 边界与归属

复合状态和泳道使用手工 `boxes` 布局。`domains` 中每个边界需要唯一 `id`、`type`、单行英文 `name` 和 `box`。子边界用 `parent` 指向外层边界，节点用 `parents` 指向直接所属边界。下面截取了嵌套示例的归属关系。

```json
{
  "domains": [
    {"id":"playback","type":"state","name":"Media Session","box":[138,160,804,610]},
    {"id":"standby","type":"state","name":"Suspend Sequence","box":[220,372,640,368],"parent":"playback"}
  ],
  "parents":{"playing":"playback","preparing":"standby","suspended":"standby"}
}
```

标题默认左对齐。若入口箭头从左上方穿过边界，可用 `"align":"end"` 将标题移至右侧。同一边界内的节点之间连线须留在该边界内。跨边界的箭头应垂直穿过边线，标签避开边线、标题和无关边界的内部。

## 类图（class）

默认图元为 `class`，接口用 `interface`。按键填写属性 `members` 和操作 `operations` 两组单行数组。属性按可见性、名称、类型、多重性和默认值排列，例如 `- enabled : Boolean = false`、`- listeners : Listener [0..*]`。操作示例为 `+ subscribe(listener : Listener) : Boolean`。可见性符号为 `+`、`-`、`#`、`~`，可按视图目的省略细节。避免粘贴源语言声明。职责说明放在对应组件的说明字段。

| 边的 relation | 方向与图形 |
| --- | --- |
| `association`（默认） | 实线，每个端点可单独标导航性 |
| `dependency` | 使用者指向被依赖方，虚线开口箭头 |
| `generalization` | 子类指向基类，实线空心三角 |
| `realization` | 本子集将该关系用于接口实现（Interface Realization），仅允许 `class` 指向 `interface`，虚线空心三角 |
| `composition` / `aggregation` | src 为整体，dst 为部分，整体端分别为实心或空心菱形。组合的整体端多重性上限为 1 |

### 关联端

[车速发布者示例](../assets/examples/class-ends.json) 中，发布者持有观察者集合。关联端可分别声明 `srcEnd` 和 `dstEnd`，每端至少给出一个字段。适用于关联、共享聚合与组合。省略两端时保留原有图形。

| 字段 | 含义 |
| --- | --- |
| `role` | 当前端的英文角色名。整条关系的名称仍填 `label` |
| `multiplicity` | 对端一个实例可以关联的本端实例数，如 `1`、`*`、`0..1`、`1..*`。端点旁省略方括号 |
| `navigable` | `true` 为指向本端的开放箭头，`false` 为本端的叉号。省略表示隐藏导航性 |
| `ownedByClassifier` | `true` 在本端标实心圆，表示对端分类器拥有类型为本端的属性。此时不能设置 `navigable: false`。`false` 表示关联拥有该端 |

导航性、端所有权和聚合分别建模。按 [OMG 关联端所有权示例](https://www.omg.org/certification/uml/documents/getting_it_right_on_the_dot.pdf#page=2)识别圆点方向。启用圆点约定时，本工具要求全图每条关联、共享聚合及组合的两端都明确填写 `ownedByClassifier`，避免省略圆点造成歧义。未启用时不推断所有权。已有属性和关联端表示同一引用时选择一种展示方式。不要为了画出单向箭头将关联替换成依赖。

渲染器按端点分配角色名和多重性的标注空间。长名称应扩大画布或调整节点间距。当前没有关联类和模板参数模型。严格模式检查常见输入错误，如重复方括号、重复的内部行为和末尾带分号的声明，不解析完整的 UML 与源语言语法。

## 几何布局

优先逐行排列，普通图元的同排邻居和上下相邻行可以尝试自动连线。有限空间中的回路、跨层连线或复杂分支可手工指定。

- 手工设框时同时给出 `height`（150–2800）和覆盖整图的 `boxes`。框按 `[左,上,宽,高]` 表示，顶部至少留 68，左右和底部至少留 20。圆形需边长 22–48 的正方形。菱形的宽高至少 32。同步条高 7–16、宽至少 60。
- 单条边可用 `points` 指定正交折线，必要时用 `labelAt` 指定标签中心。圆形或菱形只在上下左右顶点垂直接线。过长标签、端点冲突、连线相交会报错，优先调布局。
- 自身回路必须用 `points` 画出折返路径。例如节点框为 `[340,120,400,100]` 时，右出下入的路线可以用 `[[740,160],[850,160],[850,290],[540,290],[540,220]]`。
