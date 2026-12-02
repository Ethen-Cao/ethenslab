---
name: drawio-diagram
description: 生成或修改原生可编辑的 .drawio 架构图，将已确认的组件、分层和控制/数据路径转换为真实容器、节点与绑定连接线。适用于新建图、架构 JSON/HTML 转换、既有图重排，以及检查独立图和网页内嵌图的字号、留白与可读性。
---

# Draw.io Diagram

交付的是可逐项编辑的 `.drawio`，不是一张放进 draw.io 的图片。优先复用已确认的模型和布局，不因更换格式重新解释技术架构。

## Scope and dependencies

- **架构规则**：复用同级 [architecture-diagram](../architecture-diagram/SKILL.md) 的命名、部署、分层、英文文字、用途配色和走线规则；该 skill 的 HTML 输出要求在本任务中由原生 `.drawio` 替代，不要求额外生成 HTML。建模或改变架构时完整读取其指定的 modeling / layout / schema 参考。
- **生成依赖**：现有 Node.js 18+、同级 `architecture-diagram` 的 v2 模型校验器、theme 和离线字体。转换器只用 Node 内置模块，不需要 npm、draw.io 桌面端或网络。依赖不在同级时使用 `--architecture-skill <directory>`，模型对比检查同时传 `--theme <directory>/assets/theme.json`；不要复制出第二套样式。
- **检查依赖**：结构检查只需 Python 3.9+ 标准库；渲染及 roundtrip 需要可用的本地 draw.io。先发现可执行文件并查 `--help`，不硬编码安装路径或假定版本。缺少渲染环境时仍可生成，但必须明确“未渲染验收”，不自行安装软件、字体或修改系统缓存。
- **保存边界**：只写用户指定的产物；除明确要求外，不替换原 HTML / Markdown。不要上传项目图到在线服务。

## Choose the working source

1. **已有 `.diagram.json`**：以它为技术与几何来源，先通过模型校验；不要从 HTML 截图重新猜节点、父级或调用关系。
2. **只有 HTML / 文档**：先提取已有结构模型；没有模型时依据材料建立 v2 模型，遵守架构部署与组件角色关口。截图只能参考布局，不能建立未知组件或协议事实。
3. **修改既有 `.drawio`**：先检查原文件并保留其原生 ID、父级、端口和用户调整。直接修改指定实体，不从旧 JSON 全量覆盖用户手工布局。仅用户明确要求重新生成时才重新转换。

JSON → `.drawio` 是单向导出，没有自动双向同步。用户开始手工编辑后，`.drawio` 是其编辑成果；旧 JSON 不自动获得这些修改。

## Native editability contract

构建或修复 XML 前完整读取 [native-format.md](references/native-format.md)。以下不是可省略的视觉建议：

- 每个组件和容器使用原生 vertex / group；容器真实嵌套，子坐标相对父容器。视觉上被框住不等于具有父子关系。
- 每条架构关系是原生 edge，`source` / `target` 指向真实节点；端点为归一化 entry / exit 端口。不能用自由线、独立箭头三角形或 SVG path 冒充连接。
- 跨容器边属于两端最近共同祖先，折点相对该祖先；优先保留已审阅的正交路径，使用原生 arc 跨线桥，不增加非必要交叉。
- 连线标签是该 edge 的相对 vertex 子项；共享内存用可编辑的堆叠矩形组；真实分支使用原生实心点。不得把标签、装饰内存面或图例算作技术组件。
- 容器标题左上、内容在 header 下；节点主名居中、副标题在下。Block 主名称基准为 24px，其他字号取共享 `theme.json`；大小、配色、字体、圆角和线宽复用公共 tokens，并同步扩大文字空间，不缩字、不改名来适配。
- 字体离线内嵌并保留许可证；仅设置 `fontFamily` 或 `extFonts` 不证明 CLI 已加载字体。遵循参考中的注册方式，并检查实际渲染。

## Size the diagram for its use

- 先确定独立原图或网页正文的交付场景。独立图按 100% 审阅。正文图在确定画布前量出页面实际分配的宽度，用共享 `theme.presentation` 的实显字号下限倒推画布宽度。详见[尺寸和留白验收](references/local-verification.md#text-size-and-spacing)。
- 用实际字体测量名称、说明的换行和内边距，再为端口与标签留出空间。父框和画布按子框、标题与走线从内往外收紧。相邻直连节点可缩短空白。横穿标签、折点或多条平行线需要净空。同组对齐按需要保留。
- 模型可用 `meta.textScale` 等比放大全图字体，默认 `1`。放大后复查换行、标题区和走线。需要时调整源模型的节点位置、框与折点，再重新导出。既有 `.drawio` 调整原生几何和端口，保留用户编辑及已确认的架构关系。

## Build

以下命令在本 skill 目录执行，输入 / 输出使用实际的绝对路径：

```bash
node scripts/build-drawio.mjs /path/input.diagram.json /path/output.drawio
python scripts/check-drawio.py /path/output.drawio --model /path/input.diagram.json
```

构建器默认拒绝覆盖已有输出。`--overwrite` 只用于已明确授权的替换，或本次任务自己生成的临时文件；否则选择新文件名。来源图例默认使用泛称，不把所有 Vendor 当 Qualcomm；目标平台已确认时可传 `--origin-labels '{"vendor":"Qualcomm"}'`。技术模式不按来源染色，责任模式不拿来源代替责任。

首轮转换的 `--model` 检查比较身份、包含、几何与关系；手工移动后的原生文件使用不带 `--model` 的检查，再复核实际变更，不把旧坐标当新布局的验收目标。结构工具检查原生 router 与显式折点，不把移动后的“当前端点 + 旧折点”当实际渲染路线；结构通过不证明技术事实、字体加载、无遮挡或走线美观。

## Verify and deliver

渲染前读取 [local-verification.md](references/local-verification.md)，使用独立临时 profile，不干扰用户已有编辑会话。

1. **结构**：检查 XML / ID、父子关系、原生节点和绑定边、NCA、端口、正交折点和相对标签；首次导出与源模型比对。
2. **渲染**：用本地 draw.io 导出 PNG 或 SVG，检查全局部署布局和各软件区域。运行字号和留白检查，再目视确认标题、长名称、内存堆叠、箭头端点、标签与跨线弧。正文图在目标页面宽度下复验。
3. **Roundtrip**：由 draw.io 导出未压缩 XML 后再次检查；成功导出图片不等于原生结构被完整保留。
4. **编辑性抽查**：在临时副本移动主链节点或容器，不重建模型，确认边仍绑定、标签仍跟随；同时看最后进入方向、折点和交叉。绑定不丢失不等于所有复杂线路自动整齐，必要时用原生折点微调。
5. **交付**：链接 `.drawio` 和已检查的预览，说明结构 / 渲染 / roundtrip / 移动测试实际完成哪些。不得把结构通过说成全部架构正确；没有查看截图不能称视觉验收通过。

预览不是编辑源。draw.io CLI 可能把 SVG 中的 HTML 文字变成局部位图，不影响原生 `.drawio`；据实际结果描述“渲染预览”，不要宣称必然是全矢量。跨线弧方向、文本度量可能与 HTML renderer 不同，应验证可读性与关系，不承诺逐像素一致。

## OTA reference

已验证的实例随本 skill 保存在 `assets/`：[OTA model](assets/h56ez-ota-architecture-redrawn.diagram.json)、[editable diagram](assets/h56ez-ota-architecture.drawio)。用于检查转换结果，不是其他系统的固定组件清单或唯一布局。示例保留原始内容，不依赖 `work/` 下的外部副本。
