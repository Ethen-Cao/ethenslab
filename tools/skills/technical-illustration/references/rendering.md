# 图源、渲染与核验

以下命令从技能根目录执行。先复制最接近的示例，替换标签、说明和数据。命令会覆盖同名输出，保留作品 JSON 作为可编辑图源。

```bash
python3 -B scripts/render.py assets/examples/fanout.json /tmp/frame.svg --png /tmp/frame.png --png-width 760
python3 -B scripts/validate.py assets/examples/fanout.json --svg /tmp/frame.svg --width 760
python3 -B scripts/render.py assets/mirror.json /tmp/mirror.svg
```

SVG 使用 Python 3.9 及以上标准库和随附矢量资源，不联网。PNG 选择 `--scale 2` 或 `--png-width 760`，优先使用 PyGObject、librsvg 2.46+ 和 Pycairo。缺少绑定时尝试本机 `rsvg-convert`。缺少中文字体时先安装合适字体或换至具备字体的环境审图，不要在图中嵌入在线字体请求。

## 通用字段与编辑器

所有输入都提供 `title` 和 `description`，用于 SVG 标题和辅助说明。需要在画面上出现的条件要写入标签、说明或统计范围。未知字段、重复键、无效标识符均应修正。节点 ID 以英文字母开头，只用英文字母、数字、连字符和下划线。

[本地 JSON Schema](../assets/schema.json)可由编辑器关联。与示例同目录的副本可在顶层加 `"$schema": "../schema.json"`。移动文件时调整相对路径。渲染器不访问该字段指向的文件。编辑器负责字段提示，拓扑、地址路径、区间冲突及数值关系由 Python 检查。

## 分步演示

`fanout`、`aggregation`、`pipeline`、`layered` 和 `references` 支持可选 `steps`。每步包括唯一的 `id`、短句 `label` 和按边排列的 `path` 节点 ID 数组。全貌与步骤图使用同一组坐标和画布。步骤只强调已有连接，保留其他活动路径。需要切换实际端点时使用状态对照。

```bash
python3 -B scripts/render.py assets/examples/mixed-fanout.json /tmp/frame.svg --steps-dir /tmp/views
python3 -B scripts/render.py assets/examples/mixed-fanout.json /tmp/crop.svg --step crop
python3 -B scripts/validate.py assets/examples/mixed-fanout.json --step crop --svg /tmp/crop.svg
```

第一条命令同时生成 `/tmp/frame.svg`、`/tmp/views/frame-record.svg`、`/tmp/views/frame-crop.svg`。步骤可单独打开。图源若未提供步骤，全貌仍沿用原版式。

## 水平流程

普通节点含 `id`、`kind`、`label`，可选 `note` 和 `mono: true`。等宽字体仅作用于该节点主标签，适合代码或编号。图标见[符号定义](../scripts/symbols.py)。相同图标表示相同角色，连接由结构自动生成。

- [分发](../assets/examples/mixed-fanout.json)使用 `input`、`kind: split` 的 `hub` 和 2–6 个 `branches`。每支均有 `output`，可各自增加一个 `step`。直通和处理允许混排。
- [同帧分送](../assets/examples/fanout.json)使用随附场景。输入 `camera` 的 `view` 为 `original`。屏幕输出的 `view` 与处理步骤 `kind` 同为 `crop` 或 `guides`。无处理时用 `original`，录像输入 `record` 只允许原帧。旧图省略场景名时仍取 `parking`。无需插图则删除 `scene` 与所有 `view`。扩充场景时将受审的 SVG 放在 `assets/icons/`，在 `symbols.SCENES` 登记端点、内部 ID 和变换。图源不能指定任意素材路径。
- [汇聚](../assets/examples/preprocess.json)使用 2–6 个 `inputs`、`hub` 和 `output`。每个输入是一个普通节点，允许附加一个子节点 `step` 表示预处理。混音取 `mix`，普通汇聚取 `merge`。
- [顺序处理](../assets/examples/pipeline.json)按顺序排列 2–5 个 `stages`。可选 `focus` 填一个阶段 ID，省略后各步等权。

## 稳定状态与地址引用

[输出切换](../assets/examples/comparison.json)使用 `source` 和 `outputs`。[输入切换](../assets/examples/input-switch.json)使用 `sources` 和 `output`。单端含 `kind`、`label`，2–3 个候选端另有唯一 `id`。两个 `states` 各有 `label`、`selected` 和可选 `note`，所选 ID 必须不同。用 `selector` 标选择器，用不同的 `activeLabel` 和 `idleLabel` 标状态。顶层 `note` 可交代共同条件。

[地址引用](../assets/examples/tensor-references.json)使用 `source` 的 `field` 和 `note` 描述地址字段，`table` 表示描述表，二者均有 `id` 和 `label`。`targetLabel` 是目标列标题。1–5 个 `targets` 分别指定 `id`、`kind`、`label`、读写说明 `note`、表项名 `via` 和表项内容 `detail`。顶层 `note` 指明映射前提。仅适合真实存在两级地址引用的机制。

## 分层兼容性

[经典图源](../assets/mirror.json)省略 `layout`，默认宽 1120。需要浅色分层时，在副本顶层加 `"layout": "layered"`，默认宽 960。显式 `width` 优先。迁移时同步更新 `description` 和正文图例。原渲染器保留原配色与字宽算法。

- 顶层使用 `rows`、`edges`。`columns` 默认 4，列中心为 0.5、1.5、2.5、3.5。共享资源可放在中轴 2。
- 首行 `role` 为 `source`，末行为 `output`，中间为 `process` 或 `device`。末行无层名，其他行用一个 `label` 或等宽分栏的 `groups`。每组均有节点。
- 每行 `nodes` 按 `x` 递增，必填 `id`、全图列坐标 `x`、`label`，可选 `note`、`kind`、布尔值 `idle`。来源默认 `tile`，中间默认 `step`，可选 `mix`、`split`、`switch`。末行用 `headphones`、`speaker`、`screen` 或默认 `output`。浅色版另支持 `merge` 及全部通用终点图标。
- 边用 `["起点","终点"]`，可加第三项 `"focus"`。经典强调线为红色，浅色强调线为蓝色。点线也是活动路径。允许相邻行或同组同排相邻算子相连。浅色版另允许同列穿过空通道。跨层路径必须避开中间文字、卡片和其他连线。上下同侧最多三个端口。

## 数量图

共用 `label`、`unit`、`scope`、`basis`。分别表示指标、单位、适用范围和依据。依据用 `example`、`estimate` 或 `measured`。自动标签默认中文，可设 `language: en`。单位单列，数值用 JSON 数字。

- [分项与预算](../assets/examples/budget.json)使用 `total` 和 2–6 个 `parts`。每项有 `label`、正数 `value` 及可选 `note`。总量须等于各项之和。连续串行时间可加 `timeline`，按顺序用 `label`、`at` 给出零点与每个累计时刻。`budget` 为同单位正数，按总量与预算的较大值定标，单独标余量或超出量。
- [并行区间](../assets/examples/intervals.json)使用 1–4 组 `groups`，每组有 `label` 和 1–6 条 `lanes`。每条有 `label` 及按时间排列的 1–12 个 `spans`。每段有 `label`、`start`、`end`，可用 `resource` 标独占资源。同组同资源的区间只可首尾相接或错开。可指定 2–9 个递增且覆盖全部区间的 `ticks`。
- [独立对照](../assets/examples/paired.json)使用 `beforeLabel`、`afterLabel`、`direction` 与 1–6 个 `pairs`。每组的 `label`、非负 `before` 和 `after` 使用同单位、同一零起点标尺。方向用 `lower` 或 `higher`。每组独立计算变化率，基准为零时只计算绝对差。

## 交付边界

默认 JSON 与 SVG 分离。确认所有字段可分发后才可选用 `--embed-model`，用 `python3 -B scripts/render.py input.svg recovered.json --extract` 回提，按原步骤重绘核对。普通 SVG、旧图或手写 SVG 无法还原不存在的模型。禁止在可下载图源内保留内部索引、私有路径、临时备注。自动检查只能识别部分模式，仍需人工核实。

在 ethenslab 仓库内，受管理图源放在 `design/illustrations/` 下。公开图登记到 `design/diagrams.json`，草稿专属图登记到 `design/diagrams.local.json`。不要手改锁文件或忽略规则。执行 `./wiki build` 同步完整图。单独步骤不自动进入 Wiki。其他仓库可以直接维护同名 JSON 与 SVG，无需站点工具。

## 复核与维护

```bash
python3 -B scripts/validate.py assets/examples/*.json --svg assets/examples --strict --fonts
python3 -B scripts/check.py --preview /tmp/illustration-review
python3 -B scripts/schema.py --check
python3 -B -m unittest discover -s scripts/tests
```

- 校验脚本批量汇总失败项。单个 JSON 可用 `--svg 文件`，多图用同名目录。内嵌版额外加 `--embed-model`。默认按 760 px 检查。指定 `--width` 可模拟正文列宽。私有本机路径报错，易混淆的占位词默认提示，`--strict` 将其视为失败。
- 可选 `--fonts` 依赖 Pango、PangoCairo 与 PyGObject，检查实际字宽、缺字、背景穿越和线段碰撞。静态输出仍由确定性估算生成。色彩检查针对内置图形的文字底色与关键路径，不能代替对任意外部 SVG 或照片的审核。
- 更新示例时运行 `python3 -B scripts/render.py assets/examples/mixed-fanout.json assets/examples/mixed-fanout.svg --steps-dir assets/examples/steps`。无步骤时省略最后的目录选项。修改结构后用 `python3 -B scripts/schema.py` 重建编辑器提示。安装本地 jsonschema 后可选做外部结构校验。
- `check.py` 重绘并核对原版、新版、经典图的浅色重绘和单步图。预览目录额外保存 760 px PNG 与可离线切换的 `index.html`，可直接保存各图的 SVG 和 JSON。目视检查正文尺寸、端点、图标、数字和图注是否一致，尤其是多路汇入、跨层与切换。
