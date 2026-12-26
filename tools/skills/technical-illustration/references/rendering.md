# 图源、渲染与核验

以下路径相对技能根目录。复制最接近的 JSON 到作品目录。输出命令会更新同名文件。保留图源，避免手工更改成图后被旧模型覆盖。

```bash
python3 -B scripts/render.py assets/examples/fanout.json /tmp/frame.svg --png /tmp/frame.png --scale 2
python3 -B scripts/validate.py assets/examples/fanout.json --svg /tmp/frame.svg --width 760
python3 -B scripts/render.py assets/mirror.json /tmp/mirror.svg
```

独立 SVG 只需 Python 3.9 及以上的标准库。PNG 另需 PyGObject、librsvg 2.46+、Pycairo 和可用的中文字体，如 Noto Sans CJK SC。缺少位图依赖时去掉 `--png`。单图按正文宽度导出时，将 `--scale 2` 替换为 `--png-width 760`。静态 SVG 内含必要图形，使用本机字体，打开时无需网络。

## 通用字段

每份图源提供 `title` 与 `description`，生成 SVG 的标题与辅助说明。显示在画面上的内容需写入标签、说明或数据范围。新图用 `layout` 指定模式。字段区分大小写，不接受未知键。不要将私有来源索引、路径、待办事项写进文件。

三个横向流程模板采用 `id`、`kind`、`label` 和可选的 `note`。同图 ID 唯一，以英文字母开头，后续可用英文字母、数字、短横线或下划线。活动边由结构生成，无需另外维护边表。常用图标含 `screen`、`speaker`、`headphones`、`camera`、`signal`、`spectrum`、`level`、`device`、`buffer`、`network`、`navigation`、`bell`、`music`、`mic`、`record`、`clock`、`filter`、`scale`、`layers`、`crop`、`guides` 和 `output`，见[符号定义](../scripts/symbols.py)。

## 横向流程

- [fanout](../assets/examples/fanout-four.json) 使用一个 `input`、一个 `kind: split` 的 `hub` 和 2–6 个 `branches`。每支有一个 `output`。若要显示各自的中间操作，每支都需有 `step`。不同处理深度可选分层或单独绘制。
- [同帧分送](../assets/examples/fanout.json) 额外演示可选的停车场插图。输入为 `camera`，`view` 取 `original`。各输出为 `screen`，`view` 与对应的 `step.kind` 同为 `crop` 或 `guides`。无中间操作时输出也用 `original`。仅在讲解这个场景时使用。其他题材删除所有 `view`，由图标与标签表达。
- [aggregation](../assets/examples/aggregation.json) 使用 2–6 个 `inputs`、一个 `hub` 和一个 `output`。混合取 `kind: mix`，普通汇聚取 `kind: merge`。所有输入均参与。
- [pipeline](../assets/examples/pipeline.json) 使用按顺序排列的 2–5 个 `stages`。`focus` 填其中一个阶段的 ID。每步只表达一次变换。

## 前后对照

[comparison](../assets/examples/comparison.json) 表示一个来源在两个出口之间切换。`source` 含 `kind` 和 `label`，`selector` 是选择器名称。固定的两个 `outputs` 分别含 `id`、`kind`、`label`。两个 `states` 分别含 `label` 和 `selected`，后者引用一个出口 ID。两次选择须不同。`activeLabel` 与 `idleLabel` 提供活动和未选中状态文字。比较更复杂的拓扑时，使用分层图并复用同一套列坐标。

## 分层兼容性

[经典图源](../assets/mirror.json) 无需转换，原命令、颜色与尺寸保持不变。需要[浅色分层](../assets/examples/layered.json)时，在副本顶层加 `"layout": "layered"`。两种模式共用相同的行列、节点、边与通路检查。未指定宽度时，浅色版按 960、经典版按 1120 排版。显式 `width` 优先。更换配色后同步更新 `description` 和正文图例，渲染器保留用户原文。

- 顶层另需 `rows` 与 `edges`。`columns` 默认 4，各列中心为 0.5、1.5、2.5、3.5。共享资源可放在中轴 2。
- 首行 `role` 必须为 `source`，末行为 `output`，中间可用 `process` 或 `device`。末行无层名，其他行任选一个 `label` 或等宽分栏的 `groups` 数组。每个分组均有节点。
- 每行 `nodes` 按 `x` 从小到大排列。必填 `id`、全图列坐标 `x`、`label`，可选 `note`、`kind` 和布尔值 `idle`。来源默认 `tile`，中间默认 `step`，还可取 `mix`、`split`、`switch`。末行用 `headphones`、`speaker`、`screen` 或默认 `output`。闲置对象不接活动边。
- `edges` 每项为 `["起点","终点"]`。可加第三项 `"focus"` 表示强调。经典版强调线为红色，浅色版为蓝色。一般路径使用深色点线。边仅允许连接相邻行，或同层同组相邻操作符。分层正交布线同侧最多三个端口。更宽的独立分支用横向分发或汇聚。

## 指标与时间

[metrics](../assets/examples/metrics.json) 提供 `label`、`unit`、`total`、`parts`、`scope`、`basis`。每个分项含 `label` 和数值 `value`。2–6 个正值须在同一单位下精确加总为总量。分项条从零开始，最长条对应最大分项。不要将单位放进数值字段。

- `basis` 为 `example`、`estimate` 或 `measured`。徽标默认中文，可设 `language: en`。其余文字沿用输入。用 `scope` 交代场景、起止条件或排除项。
- 仅当时间段连续串行且无重叠时，可加 `timeline`。每个时刻含 `label` 和 `at`，依次给出零点及每项的累计时刻。单位与分项相同。不可相加的指标或时间线单独绘制。

## 复核与维护

`validate.py` 只读重绘指定 JSON。给出 `--svg` 时逐字节比较，`--width` 默认 760。检查路径引用、闲置端点、局部资源、浅色图文字对比度和缩放后的最小字号。模板在绘制过程中另查操作符、标签宽度、分发曲线净空或指标关系。文字边界按估算字体计算，仍需用实际字体查看。自动检查无法判断技术来源、业务假设或实测数据的真实性。

维护技能后运行 `python3 -B scripts/check.py`。需要按正文宽度审图时运行 `python3 -B scripts/check.py --preview /tmp/illustration-review`。检查包含旧图源、新样例和旧图切换至浅色分层后的通路。原图与预览分开保存。仅在有意更新样例时用 `render.py` 重新导出对应 SVG。
