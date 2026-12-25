# 从本案数据生成离线 HTML

新建时用模板和本案数据。只审稿时直接检查现有报告，按需查阅字段、图示或打印部分。局部修订先定位原始数据，只改相关字段。在临时路径生成后对比变化，再按用户请求保存。仅有旧 HTML 时保留其现有布局、样式和交互，勿整页替换。

## 数据和命令

参考 [虚构音频案例](example.json) 组织本案 JSON。示例中的事实、状态、团队和版本不能代入新案。SKILL 指向技能目录，工作数据和原始材料归档在本案目录，离线交付只需要 HTML。

```bash
SKILL="${CODEX_HOME:-$HOME/.codex}/skills/cockpit-incident-report"
python3 "$SKILL/scripts/render.py" case.json
python3 "$SKILL/scripts/render.py" --strict case.json
python3 "$SKILL/scripts/render.py" case.json 审核版.html
```

生成器使用 Python 3.10+ 标准库。省略输出路径时只校验。指定 HTML 路径只新建、不覆盖。字段错误定位到从 0 开始的数组下标。无效编号、缺必需证据或明确的等级冲突会阻止生成。缺少稳定编号、未关联、孤立证据或可能过强的措辞默认给出提示，`--strict` 把提示视为错误。新稿用严格模式预检，逐项核对提示。勿为了通过校验编造事实或硬挂无关证据。文字提示可能误判，遇到误报需对照原文判断。

## 输入字段

最小输入包含头部、现象、至少一条判断和证据。若只有客户反馈，可确认“用户报告了某现象”，对原因保留待确认，其余章节无资料时省略相应数组。编号从 1 开始，重排保留原 ID。旧稿缺失编号可继续生成，临时显示的 S 编号不能作为真实引用目标。

正文自动转义 HTML。总述、结论、事件详情、图注和复核说明等可用成对反引号标记行内代码，如“调用 `onChanged()` 后返回”。只在同一行内配对。原始证据 text 保留换行和原字符，图内标签、来源和元信息直接填纯文本。

| 字段 | 记录方式 |
| --- | --- |
| title、doc、meta、lead | 标题、短文档编号、头部键值表（值均为文字）、总体判断。严格模式要求 lead 不超过 120 字，细节移至结论表。可用 shortTitle 缩短页脚，boundary 写证据边界。 |
| symptoms | 每项 id（S1 等）、text、source，可填 refs 指向反馈原文。没有任何结论可解释时用 gap 写明具体缺口。 |
| evidence | 每项有唯一 id（E1 等）、title、kind、source 和 text 或 image。source 具体到文件与行号、版本与函数、采样范围或反馈条目。highlight 填节选内的行号数组，如 [2,5]，从 1 起算，含空行且不重复。reviewNote 单列复核说明，勿在原文追加推断。image 使用本案 JSON 目录内经授权且已脱敏的 PNG/JPEG 相对路径。 |
| findings | 每项 id（F1 等）、symptomRefs（如 ["S1","S2"]）、domain、level、claim、basis、refs。level 取已证实、强推断、待确认、已排除。强推断与待确认必填 gap。主结论补 summary，严格模式下须同时填 summaryTitle。用 28 字以内的短标题写明具体问题，如“播报结束后增益仍偏低”，避免只写所属域、等级或栏目名。摘要沿用 level，若传 summaryLevel 必须一致。 |
| events | 按阅读顺序填写 at、domain、简短 label、text、refs。kind 取记录、故障、恢复或推测。横轴从左向右，tick 默认取 at。相邻且不同域的事件可用相同 tick 共用一列。详情和打印表仍用各自的 at，须保留原始精度，注明时区和已知偏差。列距不表示时长。 |
| analysis、diagrams、intervals、series | 第 04 节按需填写分析、配图、间隔对照和重复样本表。各项并列，字段见下文。 |
| actions | 每项写 category、title、desc、findingRefs（如 ["F2"]）。按实际填 priority、owner、status、refs。affectedVersion 表示故障版本，targetVersion 表示计划合入版本。仅有通用版本时可写 version。缺责任方和状态默认待确认，进展与合入依据分开。 |
| checks | 每项写 question、method、level。execution 决定 result、gap 和 refs 的要求，见下节。 |

`refs` 是证据编号数组，如 `["E1","E3"]`。结论、事件、时长和普通图文都必须引用真实证据，所有填写的编号都要能解析。行动项以 findingRefs 关联风险。核验记录、事件、图及其箭头也可用 findingRefs 标出**同一命题**，核验判定须与结论一致，实测事件和实测箭头只能对应已证实，推测事件和箭头只能对应强推断或待确认。反向命题、旁证和不同层次的事实另列。可用 leadFindingRefs、analysisFindingRefs 指出总述与分析对应的结论。脚本仅能发现部分冲突，仍需按 [调查证据与审稿方法](investigation.md) 逐句对照。

## 核验状态与纯缺口

- `已执行` 是默认状态。填 result 和非空 refs。即使结果为“未发现”或判定仍待确认，也要写清查过的范围和证据。
- `未执行` 只写计划，`证据缺失` 需补 gap。两者 level 均为待确认，可省略 refs，不写实测结果。若已有相关线索，仍引用真实出处。
- 第 04 节只有缺口时，用 `type: "text"` 配 gap，省略 note、layout、links。普通文字分析仍需 note 和 refs。

```json
{
  "checks": [
    {"question":"服务是否收到回调？","method":"核查入口记录和应答","execution":"未执行","level":"待确认"},
    {"question":"传输是否中断？","method":"对齐两端收发记录","execution":"证据缺失","level":"待确认","gap":"缺少发送端日志"}
  ],
  "diagrams": [
    {"type":"text","title":"缺少的现场记录","gap":"尚需接收端跟踪记录。"}
  ]
}
```

## 间隔与样本表

- intervals 每项填 label、kind（配置或观测）、seconds（有限非负数）和 refs。label 写清起止事件。有同日同域时间戳时，成对填 start、end，格式为 `HH:MM:SS`，秒后可带 1–6 位小数。可成对标注 startClock、endClock，两者须相同。校验器按原精度相减，结果须等于 seconds。时钟可比性和跨日问题由作者先核实。
- 有原始时长时，成对填 rawValue、rawUnit（s、ms、us 或 μs）。换算后必须与 seconds 一致。勿将绝对计数或已四舍五入的展示值作为原始时长。
- 顶层 series 是数组。每组填 title、startLabel、endLabel、rows、refs，可用 note 说明样本筛选依据。rows 每笔必填 start、end、seconds，沿用上述时钟与单位校验。compareFrom 默认 1，填 2 表示从第 2 笔开始统计，第 1 笔仍保留在表中。参与比较的样本至少有两笔时，按原始间隔计算范围和均值，均值显示三位小数。total 仅在已知母样本数时填写，须为不小于列出笔数的整数。命中样本的间隔统计不能给出发生率。

## 画图约定

- components 用短键映射到三项数组，依次为真实名称、中文功能、来源。来源限 OEM（蓝）、原生（绿）、芯片厂商（黄）、硬件（灰）、待核实（中性）。通过仓库、配方、版权和实际分支判断归属。协议号及目标信号在相关箭头上解释。
- diagrams 的每张图填写 title、type、layout、links、note、refs。可用 toolbar 写图上方短标题，principles 填由 title 和 text 组成的数组，在图下分条解释原理。text 类型仅需 type、title、note、refs，纯缺口按前文填写。
- links 每条填 src、dst、label、kind、basis。kind 写用途（控制、反馈、记录、故障、恢复），兼容旧值设计和推测。basis 写依据，设计为点线、实测为实线、推测为虚线。记录用空心箭头，与同色反馈区分。仅在确有阻断判断时设 blocked 为 true，并明确 basis 是实测还是推测。需要逐边引证时填 refs，图注 refs 要包含这些证据。
- 架构图未注明依据时默认设计，旧版推测边保留推测。旧版时序实线未注明依据时只保留原样并提示复核。连线标签限两行，过长请精简或拆图。

### 组件图 architecture

- layout 从上到下按行列出组件键，每行 1–4 个，图内不重复。图框标记为 cmp，frame 可填单行框名，默认使用图题。details 按组件键补充接口、条件等短说明。默认在相邻行之间自动绘制正交连线，同一对组件有多条连线时用不同 offset 错开（整数 -54 至 54）。
- 手工布局仍需 layout。图宽 940，height 取 100–1050 的整数。boxes 为每个组件键指定一个 `[左,上,宽,高]` 整数框。可用 domains 数组划分域，每项填 name、box。notes 数组添加折角批注，每项填 title、text、box。域、批注和自定义高度均需配合 boxes 使用。
- 手工布局的每条连线都填 points 和 labelAt。points 依次给出起点、折点和终点，至少两个 `[x,y]`，只用水平和垂直线段。首末点落在对应组件正面边缘，距角至少 8，垂直进出。labelAt 指定标签中心。避开其他线、文字与图框，硬件框的上侧和右侧留出立体边。遇到冲突先调位置，再考虑拆图。
- 背光案例可将 PVM 置左、GVM 置右、MCU 在下、屏端在最下层。分开休眠编排与背光链路，再以调用时序说明关联。其他故障按自身边界组织。

### 调用时序 sequence

- layout 从左至右列出 2–9 个组件键，links 按执行或观测顺序排列。图级 timeLabel 可填时区短名。when 写时间或“时刻待查”，在每个阶段第一条记录用 phase 加阶段标题。
- 局部状态、检索结果和未观察到发送的请求，使用 `kind: "注记"`，填写 label，可加 status、when、phase、basis、refs。指定 lane 为本图组件键时以圆点标在对应泳道，未指定时为整行注记。注记没有箭头，禁止填 src、dst、blocked、points 或 labelAt。示例为 `{"kind":"注记","when":"时刻待查","status":"未观察到发送","label":"所查窗口未见增益恢复通知"}`。

## 打印、网页与发布前检查

仅对已知可信的本地报告运行。需要 Node.js 18.3+、Chrome 或 Chromium，可设置 CHROME_PATH。网页视觉检查和完整打印检查需要 Playwright，从当前项目、NODE_PATH 或可用的 Codex 运行时解析。打印检查另需 Poppler 的 pdftotext，生成纸面预览图还需 pdftoppm。

### 网页视觉与交互

```bash
PREVIEW_DIR="$(mktemp -d)"
node "$SKILL/scripts/check_visual.cjs" 审核版.html --screens "$PREVIEW_DIR/web"
```

已有指定风格的基准网页时，改用 `node "$SKILL/scripts/check_visual.cjs" 审核版.html 基准.html --screens "$PREVIEW_DIR/web"`。未指定基准时使用内置样式实测值。省略 `--screens 新目录` 只检查，不留截图。截图文件不覆盖。

检查亮暗主题的字体、字号、行高、配色和留白，比较摘要与结论表，检测图形重叠、越界和非正交连线。验证目录、筛选、时间节点、证据抽屉与引用，并在 1440、1024、420 像素宽度检查页面。逐项处理 hard 错误和 warn 提示，对照截图复核字形、图例语义、箭头方向及触发顺序。保留基准的字体层级、栏宽、配色与交互。

### A4 打印

```bash
PRINT_DIR="$(mktemp -d)"
node "$SKILL/scripts/check_print.cjs" 审核版.html "$PRINT_DIR"
```

省略预览目录仅检查。记下目录并查看各页。默认不保留 PDF。缺少 Playwright 时可切换到已安装它的项目目录，或用下列基础检查，另需 pdfinfo。

```bash
node "$SKILL/scripts/check_print.cjs" 审核版.html --basic
```

基础检查用 Chrome 临时打印并核对 A4 尺寸、页数和各页文字，不能验证交互、记录完整性或宽度溢出。仍不可用时改用浏览器打印预览并注明未检验项。**仅当用户要求交付 PDF** 时追加 `--pdf 目标文件.pdf`，检查通过才导出，拒绝覆盖已有文件。

- 核对目录、主题、筛选、时间节点、证据引用能否打开对应抽屉，窄屏下长表可横向阅读。局部改动使用相同视口、相同状态对比。
- A4 纵向 100%。切换主题、筛选、时间节点或折叠不应影响打印章节、判断、事件、证据和分页。纸面静态时间表保留时间、域、说明与出处。确认长日志折行、图例可见、连线与标签不越界、表头重复、图题和图示同页。
- 自动核对页数、抽取文字、状态和宽度。逐页看孤立标题、末页余行、背景关闭时的可读性及移动断点。不要锁定旧案页数，仅调整打印时优先改打印样式。
- 检查标题、车辆标识、构建、引文、图片与文件名是否属于本案。日志、页眉页脚、源码注释也需脱敏。准备审核稿不代表可以外发。
