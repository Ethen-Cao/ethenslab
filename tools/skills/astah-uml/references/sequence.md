# 时序图（sd）

使用 `type: "sequence"`，按从左到右的顺序给出 `layout`，SVG 视图支持 2–9 个参与者。按交互发生的顺序列出 `links`。参与者键与模型一致，同一图内不可重复。参与者需要可区分的英文名称。消息的 `label` 使用英文，中文说明另写注记。

生命线（Lifeline）可只写角色名。多条生命线复用同一类型时用 `instances` 指定实例，`roles` 标明角色，如 `"roles":{"front":"driver","rear":"passenger"}`。两者对应同一 `MediaPanel` 时分别显示 `driver : MediaPanel`、`passenger : MediaPanel`。空串表示匿名角色 `:MediaPanel`。较长的角色与类型在冒号前换行。

## 技术设计

[AAOS 双音区示例](../assets/examples/sequence.json) 展示申请、同步返回申请号和异步审批回调。例中两个屏幕的名称和来源仅用于示意，假设审批回调已注册，省略管理器和 Binder 转发。

```bash
python3 -B scripts/render.py assets/examples/sequence.json sequence.svg --embed-model
```

选择 `mode: "standard"`。用 `messageType` 表达 UML 消息，避免根据箭头的左右方向猜测调用或回复。兼容旧图时 `kind: "反馈"` 默认表示 reply，其他调用默认 sync。异步状态回调需明确写 async。

| messageType | 端点 | 符号及语义 |
|---|---|---|
| sync | src、dst | 实线实心箭头，同步调用 |
| async | src、dst | 实线开放箭头，异步消息 |
| reply | src、dst | 虚线开放箭头，调用返回 |
| self | src 与 dst 相同 | 旧式同步自调用，实心折返箭头 |
| create | src、dst | 虚线指向新参与者头部，其生命线从此开始 |
| destroy | src、dst | 目标生命线在叉号 X 处结束，本工具画实心箭头 |
| lost | 仅 src | 已知发送事件，接收事件未知或在本次交互范围外。终点为实心圆 |
| found | 仅 dst | 已知接收事件，发送事件未知或在本次交互范围外。起点为实心圆 |

自消息的 `src` 和 `dst` 指向同一条生命线，显式指定 `sync` 或 `async`。同步调用自身方法用 `sync`，向自身事件队列投递任务用 `async`。两者均折返，箭头形状不同。

请求消息具有签名时沿用操作名或信号名。回复沿用被调操作的名称，可附上赋值目标、输出参数或结果，如 `speed = getSpeed() : 80`。在 `standard` 模式中，显式 `reply` 的对应关系清楚时可省略 `label`。UML 允许回复虚线使用开放或实心箭头，本工具统一使用开放箭头。`destroy` 以销毁标记 X 表示生命终止。

`lost` 和 `found` 表达模型能描述的一端，缺少现场日志本身不能证明通信丢失。调查模式使用注记记录观察范围。

同一生命线最多有一次创建和一次销毁。创建前、销毁后不能参与交互。若不同分支具有不同生命周期，拆图表示，脚本按消息顺序校验生命周期。

### 激活条与组合片段

`activations` 和 `fragments` 的 start 与 end 均指 **links 中从 1 开始的序号，含首尾及注记**。修改消息顺序后复核范围。激活条用 `lane` 指定执行者，首尾消息都须涉及该参与者，仅标明有依据的执行区间。

- 组合片段之间以及同一条生命线上的激活条之间，均可嵌套，禁止区间重复或部分交叠。不同生命线的激活区间可自由交叠。
- 自消息启动嵌套调用时，内层激活条的 `start` 填该消息的序号。箭头从外层激活条发出，内层激活条从折返后的接收时刻开始。
- 在本绘图子集中，激活条可以完全位于某一分支内，也可在片段前开始并在片段后结束。禁止从一个分支延伸到另一个分支，或只有一个端点在片段内。嵌套片段逐层校验。
- 下例中 `alt` 的分支分别占第 4–6、7–8 条。申请阶段的激活条跨第 1–2 条。若审批的两个分支均涉及同一个服务，可分别设置 4–6 和 7–8 两条激活条。

```json
{
  "activations": [{"lane":"service","start":1,"end":2}],
  "fragments": [
    {"type":"alt","start":4,"end":8,"guard":"Approved and sharing enabled",
     "operands":[{"start":7,"guard":"Rejected"}]}
  ]
}
```

- alt 分条件执行，par 并行执行。首分支起点为片段的 start，后续分支写在 operands 中，起点严格递增。alt 的每个分支都要写 guard，par 的 guard 可省略。各分支持续到下一分支之前或片段末尾。
- opt、loop、break 分别表示可选、循环和中断。`guard` 填写单行英文条件，绘图时自动添加外层方括号。`strict` 会拒绝重复填写外层方括号的片段与分支条件。alt 确有兜底分支时填写 `"guard":"else"`。
- 循环次数单独编码。`"min":3` 表示恰好三次，`"min":1,"max":3` 表示一至三次，`"min":0,"max":"*"` 表示零次或更多。次数须为非负整数，上限还支持星号。省略上下限时绘制 `loop`，条件可另写 `guard`。
- ref 是交互引用（InteractionUse）。占位注记的 `label` 是被引用的交互名，须用英文。例如以 `{"kind":"注记","label":"RestoreRoute"}` 作为占位，再用 `{"type":"ref","start":3,"end":3}` 引用它。引用不携带 guard、lane、status 或伪造的消息箭头。

### 局部覆盖

`covered` 按 `layout` 顺序列出片段涉及的连续生命线键。最外层默认覆盖全图，内层默认继承父片段的范围。片段应包含区间内消息的收发双方、带 `lane` 的注记与全部子片段。该绘图子集要求 `break` 覆盖所在片段全部生命线。`ref` 至少应包含引用交互与当前交互共用的生命线，需人工核实。

[路由重试示例](../assets/examples/sequence-scopes.json) 中，面板发起请求，服务与驱动处理重试。面板位于循环框外。交互引用只覆盖服务。

```json
{"type":"loop","start":3,"end":4,"covered":["service","driver"],
 "min":1,"max":3,"guard":"retryPending"}
```

若片段需要跳过中间的参与者，调整 `layout` 或拆分视图。即使两个片段覆盖的生命线互不重叠，消息区间仍须遵循嵌套规则。

## 现场调查

选择 `mode: "investigation"`。消息用途用 `kind` 表示，证据等级用 `basis` 表示，两者的组合对应图例中的编号，如 `E1`。有依据判断消息类型时显式写 `messageType`，例如推测的同步请求仍画实线实心箭头，实测的回复仍画虚线。省略消息类型的旧调查记录沿用工程事件箭头，不推断同步或返回语义。阻断标记仅用于未指定 UML 类型的调查边。调查图不支持激活条或组合片段。时间列标题 `timeLabel`、时间记录 `when` 和阶段标题 `phase` 可包含中文。将 `phase` 放在各阶段第一条消息上。

没有观察到发送时用注记，不能推定消息已发出、丢失或被阻断。填写 `lane` 时将注记锚定至对应生命线，省略时在图面居中显示。注记不含 `src`、`dst`、`messageType`、`blocked`。普通注记的 `label` 和 `status` 可使用中文。调查注记若填写 `basis`，图面按“依据 · 状态 · 内容”排列，省略的字段不会显示。若引用调查结论，遵循[证据等级校验](model.md#故障调查)。

```json
{"kind":"注记","lane":"service","status":"未观察到发送","label":"恢复路由请求","when":"14:08:27"}
```
