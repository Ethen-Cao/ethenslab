# Native draw.io workflow

## Dependencies and preservation

复制模板及手工编辑不依赖 Node 或 Python。维护模板的生成器只需 Node.js 18+；结构检查需要 Python 3 标准库；PNG / XML 导出验收需要可用的本地 draw.io。所有字体和生成资源位于本 skill，不依赖原审阅目录或同级软件架构 skill。不要上传项目图到在线编辑器。

先检查已有 `.drawio`：压缩格式不等于损坏。保留原始 ID、parent、端口及用户手动位置；只修改本次范围。生成脚本与 draw.io 不是双向同步，手动编辑后的文件不能由旧脚本无条件覆盖。

## Native contract

- 节点 / 容器使用原生 vertex / group；实际 parent 对应包含关系，子坐标相对父容器。不要靠背景大框伪装嵌套。
- 器件 / 内存节点的 object metadata 至少记录 `canonicalName`、`symbolType`、`layoutClass`；目标图还记录来源 / 未知项。普通器件为 `device`，紧凑接插件为 `connector`，SoC / MCU 为 `processor`；真实端子展开可为 `port-strip`。
- ECU / Board / 功能容器用 `kind=physical-enclosure` / `board` / `functional-group` 标识；它们不使用硬件卡片的 `layoutClass`，不要添加未定义的 `layoutClass=container`。标题、图例和装饰元素同样不伪装为器件节点。
- 表现模式在 `mxGraphModel.nodeStyle` 与卡片 object 的 `nodeStyle` 上记录 `icons` / `plain`；旧图省略时按 `icons` 兼容。同页不混用；无图标新页和卡片都显式写 `plain`，不以缺少图标反推模式。
- 无图标页同时在现有页面标题 object 保存唯一的 `kind=page-contract`、`nodeStyle=plain`，不新增可见提示。draw.io 保存时可能移除 `mxGraphModel` 的自定义属性，检查器在该属性缺失时读取此原生标记；多个标记或相互冲突的声明都报错。复制整页或导出新页时须一并保留标记。
- 图标版卡片内部使用 `<id>-icon`、`<id>-name` 和可选 `<id>-description`。图标组里的图形仍是可编辑原生元素；装饰线标记 `kind=decoration` 或 `legend-` ID，不能混作技术连线。无图标版仅创建名称和可选说明，不创建隐藏图标或空图标 group；其 `symbolType` 仍保留实体类别，不代表必须绘制图形。
- 两种模式的展开处理器顶部保留对应的普通器件标题区，文字在标题区内垂直居中。旧版纯方框未声明展开时仍可全框居中。对端 ECU 采用 `physical-enclosure` 及其 `interface-port` 子项。
- 接插件的 `canonicalName` 和可见名称使用位号、形态或用途。将协议放在边标签上。每根物理通道独立绑定，双向连接只用一条双向边。已确认布线的预留边写 `status=reserved`，使用 `dashed=1` 和可见的 `Reserved` 标签。只有端口预留信息时在器件上注明。
- 复制元素时为整个子树重映射 ID / parent / source / target，保持引用一致。连接实际实体或端口，不连接装饰引脚、文本框或图标内部矩形。
- 由示例改图时，逐个复核隐藏的 `canonicalName`、`symbolType`、`channelKey` 和来源字段。仅知道 J2 是网络入口时使用通用 `connector`，没有屏蔽结构的依据就不要沿用示例的 `shielded-connector`。纯方框版也要检查。未知上游归属时，不因模板共用一个对端框就把网络端口归给视频源。
- 每条架构关系必须有 source / target，entry / exit 在 0…1 范围；不能只放自由 sourcePoint / targetPoint。边放在两端最近共同祖先，折点使用该祖先的相对坐标。
- 新的直连优先使用原生 `orthogonalEdgeStyle` 并留出至少 16 的端点避让；已有明确审阅折点的路线使用 `segmentEdgeStyle`。两者都须渲染检查，不保证任意移动后自动避障。不要用 `noEdgeStyle=1` 模拟布局。不可避免交叉使用 `jumpStyle=arc;jumpSize=10`；不要独立画假弧。
- 标签是 edge 的相对 vertex 子项，`edgeLabel=1`、`relative=1`；不能是飘在边旁边的独立文本。真实 junction 是独立原生点，由相关边绑定。
- 不锁住整图、不把整图做成 image cell、不使用自动容器布局抹掉手动端口设计。
- 模板离线字体同时通过 extFonts 和带 fontSource 的注册 cell 保留。复制到新页时保留字体注册及许可证信息；仅写 fontFamily 不证明导出使用了该字体。

## 原生字段

新图按适用范围在原生 `object` 上填写下表字段，样例见两套模板第 5 页。它们描述可验证的结构。原生连接、位置和样式仍写在 `mxCell` 与 `mxGeometry` 上。旧图缺字段时只检查已知语义，不能把兼容通过理解为新版检查全部覆盖。

| 对象与字段 | 填写与核对 |
| --- | --- |
| `layoutClass=processor`，`expanded=1` | 展开核心至少一个 `kind=interface-port` 直接子项。端口避开顶栏、不得重叠。连线直接引用端口 ID。 |
| `kind=interface-port`，`portOwner` | 写直接父对象的类型，如 `processor`、`physical-enclosure`、`port-strip`。实际 `parent` 仍写父对象 ID。端口名作为子文字时只连端口本身。 |
| `panelSide=left`、`right`、`top` 或 `bottom` | 面板接插件为真实所属 `board` 或 `physical-enclosure` 的直接子项。对应外沿与边界重合。只用于已确认的面板件。 |
| 同父卡片 `columnKey` | 同一个键表示同一列，左边线、宽度一致，宽度按 `layout.columnGrid` 取整。单张卡片、独立紧凑连接器不必声明。 |
| 穿过接插件的边 `channelKey` | 每个物理通道两侧使用同一键，同一信号族内不重复占用。例：外侧 `A` 接入 J1 第 1 行，板内 `A` 从该行端子接出。三个端子行高 24 px、总高 72 px 时，外侧接外壳的 `entryY` 分别取 1/6、1/2、5/6 的小数值，或直接绑定对应端子。 |
| 架构边 `signalClass`、`lineRole` | 信号族取 `tokens.signalColors` 的键。主辅线分别为 `primary`、`secondary`。显式写出 `startArrow` 与 `endArrow`。有箭头的一端写入对应的 `Fill=1` 与 `Size=5`，如 `endFill=1`、`endSize=5`。 |
| 物理全双工以太网边 `linkType=ethernet` | 线束、板内各段均用 `communication`，用双向箭头或明确的无箭头。独立管理总线不标为以太网。 |

### Reusable legend entries

复制模板的完整 `kind=legend-entry` 原生组，不只复制名称。信号项声明 `legendType=signal`、`signalClass`；方向项声明 `legendType=direction`、`legendValue=single|bidirectional|physical`；虚线项声明 `legendType=linestyle`、`legendValue=dashed`，名称说明具体语义。

组内 `<id>-sample` 为 `kind=legend-sample` 的原生 edge，`<id>-label` 为非空原生文字。样本可以使用明确的 sourcePoint / targetPoint，无需伪造器件端点；它不是系统关系，不能连到正文器件。样本与名称均为该组的直接子项。信号族项的样本用对应色、实线、无箭头，方向或虚线由独立项解释。

## Checks

```bash
python3 scripts/check-drawio.py /absolute/path/result.drawio
```

检查覆盖显示模式、布局元数据、卡片高度与标题区、原生层级、绑定端点和相对标签。无图标版另查残留图标与占位偏移。处理器子项会筛查已知软件标记，接插件名称会筛查单独使用的协议名。对可识别的信号关系，检查器按 `tokens.signalNames` 核对图例标准名称，并检查样本、颜色、线宽、方向及虚线示例。旧图缺少可识别的信号元数据和配色时仍须手工核对。

查看 `pages[].connectorChannels`。检查器按最近的 `board` 或 `physical-enclosure` 判断内外侧，按信号族统计两侧都有连线的接插件，忽略电源注入及带可见 `Reserved` 标签的预留虚线。单向和双向边各计一条。活动通道数不等报 `connector-channel-mismatch`。声明通道键后再比对内外两侧身份，声明面板端子容器后再核对端子行。错配报 `channel-mapping`，复用报 `channel-reuse`。单侧端口、旧图缺少的语义、端子外的实际布线和复用细节须人工核对。

单侧接插件单列在 `singleSidedChannels`。未画的一侧计 0 仅指图面，不能推断没有实物接线。单侧端子容器仍检查已画一侧的端子落点、已声明通道键的完整性及重复占用。`portOwner=port-strip` 的端子将位号直接写在可见标签和 `canonicalName`，保持一致。另行核实端子与实际器件引脚的对应关系。

空的 `connectorChannels` 只表示没有可比较的双侧通道。检查不证明技术连接正确，不测量真实字形宽度，不保证自动布线无交叉。缺失元数据需要补充真实类型，不能为通过检查乱标 `processor` 或 `port-strip`。

## 公开与脱敏

按交付范围检查内部项目名、型号、位号、引脚、网络编号、敏感分辨率及私有证据路径。保留技术判断所需且可以披露的参数。以相机输入评估为例，删除屏幕参数不等于删除用于带宽核算的传感器尺寸。

1. 检查所有页、隐藏层、标签、图例、ID、文件名、链接、`mxfile.vars` 以及 `evidence`、`unknown`、`tooltip` 等字段。对外交付物只留可披露的依据类别和限制。修改 ID 时同步所有原生引用。
2. 原图有压缩页面时用原生 XML 导出复核。检查导出 SVG 的内嵌模型、标题与说明，以及 PNG 里的附加数据。分别检查可编辑文件、实际图面和发布网页，防止图内已删而附件仍含原文。
3. 若交付为文档插图，保留原生图源。用静态 SVG 时核实字体回退、缩放及媒体策略，检查图号和链接。需要全文检索时限定本次变更的索引条目。

已知禁用词可在本机准备 UTF-8 清单，每行一个字面量。运行 `python3 -B scripts/check-drawio.py result.drawio --forbid-file /private/markers.txt`，按文件名、外层属性、解压后的页面属性和 XML 文本做大小写无关的定向检查。`forbidden-marker` 给出字段与清单行号。清单与原始报告留在本机。该选项不识别图像中的文字、二进制嵌入内容或未知标识，不能替代逐图检查。

## Local render and roundtrip

发现实际安装程序并查看 `--help`，不要硬编码平台路径或版本。创建专用临时目录，使用独立 profile，避免干扰用户编辑会话。以下是在本地已使用的 CLI 参数形式；以实际版本支持为准：

```bash
diagram_qa_dir=$(mktemp -d /tmp/cockpit-diagram-qa-XXXXXX)
drawio --export --format png --scale 1 --border 24 --theme light \
  --output "$diagram_qa_dir/preview.png" \
  --user-data-dir="$diagram_qa_dir/profile" --disable-update --timeout 45 \
  /absolute/path/result.drawio
drawio --export --format xml --uncompressed \
  --output "$diagram_qa_dir/roundtrip.xml" \
  --user-data-dir="$diagram_qa_dir/profile" --disable-update --timeout 45 \
  /absolute/path/result.drawio
python3 scripts/check-drawio.py "$diagram_qa_dir/roundtrip.xml"
```

多页模板逐页导出。自带审核脚本使用从 1 开始的 `--page-index`。先核对当前程序的页码选项。必须实际查看预览，确认长标签、图标缩放、节点高度、端口方向、布线和跨线桥。检查模板时用 `python3 -B scripts/audit-templates.py --render "$diagram_qa_dir/review"`，该子目录须尚未创建。它会比较往返前后的页面、原生父级、端点 ID 与角色字段。检查单张项目图时单独核对这些项目。

若沙箱阻止 Electron，使用正常授权流程；不加 `--no-sandbox`，不修改安装包、字体缓存或全局设置。每次失败有明确修正依据才重试，最多两次；无法导出时停止重复启动，交付源文件并报告尚未完成渲染。

## Movement test and delivery

只在临时副本移动一个多连接节点与一个物理容器，保留 ID / source / target，不先重建或重写折点。重新导出并查看绑定端点、边标签、末段来向与穿框情况。

固定折点不保证移动后自动整齐；如需微调原生路径，应如实记录，不能把“边仍绑定”称为“任意拖动都保持美观”。测试副本不能覆盖正式产物。

交付时区分结构检查、目视、保存往返和移动测试的实际完成情况；提供 `.drawio` 与预览链接。用户未要求时不附大量中间模型、不改原 Markdown、不将示例中的未知项写成平台事实。
