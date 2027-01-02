# 离线图表

## 正式插图

Mermaid 图源位于 `design/mermaid/`，PlantUML 图源位于 `design/plantuml/`，技术说明图的 JSON 模型位于 `design/illustrations/`，Astah UML 模型位于 `design/astah-uml/`。一张图对应一份可编辑图源，同一图片允许多篇文章引用。正文使用相对链接，例如 `![电源恢复时序](images/recovery.svg)`，在 VS Code 中无需绘图扩展即可显示。

| 使用范围 | 映射清单 | 同步器维护的摘要 |
| --- | --- | --- |
| 至少一篇公开文档引用 | `design/diagrams.json` | `design/diagrams.lock.json` |
| 仅草稿引用，保存在本机 | `design/diagrams.local.json` | `design/diagrams.local.lock.json` |

1. 在对应目录新建或编辑 `.mmd`、`.puml` 或 `.json` 文件。在对应清单里登记相对仓库根目录的 `source` 和 `image`，后者必须是 `kb-source/` 内的 `.svg`。首次使用本机清单时可创建一个 JSON 数组。两份清单不能重复登记同一图源或图片。
2. 文章改为公开时，将对应条目从本机清单移至公开清单。若最后一篇引用该图的公开文章转回草稿，则反向移动。清单没有条目时可保留空数组 `[]`。
3. 执行 `./wiki build` 按需离线重绘、更新摘要及 Git 忽略规则。检查实际图中的中文和线条，核对图注，再提交。同步器和构建器均不改写 Markdown。两份本机文件可同时缺省，草稿专属图源和 SVG 需另行备份。

## 技术说明图

从 [technical-illustration 示例](../tools/skills/technical-illustration/SKILL.md)复制图源到 `design/illustrations/`，也可按专题建立子目录。以下为一条清单记录。

```json
{"source": "design/illustrations/video/preview.json", "image": "kb-source/platform/media/images/preview.svg"}
```

同步器将模型快照写入临时目录，用仓库内的 `render.py` 离线生成静态 SVG，再由 `validate.py --svg` 对比重绘结果、检查可读性和图内引用。通过仓库的静态 SVG 检查后才写入成图。模型包含讲解步骤时，同步默认全貌，并检查每步。SVG 不内嵌模型。公开图源会随仓库提交，发布前同时核对模型、说明与成图的脱敏情况。

技术说明图的摘要额外包含 `renderer_sha256`，覆盖绘制与校验脚本、视觉参数和内置场景素材。更改这些依赖后应重新同步并审阅成图。此类 SVG 的绘制和校验仅需 Python 标准库，字体实测和 PNG 导出另见[图源与命令](../tools/skills/technical-illustration/references/rendering.md)。

## Astah UML

使用 [astah-uml](../tools/skills/astah-uml/SKILL.md) 的单图 JSON 或多视图工程。单图省略 `view`，工程每个输出登记一个视图键。默认不嵌入模型。确认单图可公开且需要从 SVG 提取时，显式设置 `embed_model: true`。

```json
[
  {"source":"design/astah-uml/platform/framework/input/input-channel-fd-ownership.json","image":"kb-source/platform/framework/input/images/input-channel-fd-ownership.svg","embed_model":true},
  {"source":"kb-source/platform/audio/images/radio/android16-radio.json","view":"tune","image":"kb-source/platform/audio/images/radio/tune.svg"}
]
```

正文已提供 JSON 下载时，可直接使用 SVG 同目录下的附件作为图源。按[构建说明](README.md)声明并引用该附件，图源与成图须有相同的公开范围。一个工程可在同一清单中登记多张图，不能跨公开和本机清单。**公开仓库包含整份 JSON。** 选图和关闭嵌入均不能隐藏工程内的其他视图、组件、关系或调查证据。私有内容需拆至独立工程。

同步器在临时目录运行离线渲染与校验脚本，核对 SVG 字节、静态资源策略及正文宽度下的最小字号。按 760px 估算，低于 10px 时警告，10px 至不足 12px 时提示。字号提示不阻止构建。可用以下命令按实际栏宽复核，安装本机 Pango 与 PyGObject 后可加 `--fonts`。

```bash
python3 -B tools/skills/astah-uml/scripts/validate.py kb-source/platform/audio/images/radio/android16-radio.json --view tune --svg kb-source/platform/audio/images/radio/tune.svg --width 760
```

摘要锁分别记录每张图的图源、视图键、嵌入选项、SVG 及渲染器摘要。渲染器摘要覆盖 UML 解析、布局、绘制和校验脚本。同步无需 Astah、Java 桥接或本机字体实测。

## 围栏代码块

也支持在正文使用 mermaid 与 plantuml 围栏。此时 `check` 和 `build` 自动在临时目录批量绘制，同种语言的相同代码只渲染一次，站点输出放在 assets/diagrams。直接在编辑器打开这类代码块时能否预览取决于编辑器。欲保留可复制的示例代码可使用 text 围栏。

```mermaid
flowchart LR
    App[媒体应用] --> Service[音频服务]
```

```plantuml
@startuml
!theme plain
participant "媒体应用" as App
participant "音频服务" as Audio
App -> Audio: 申请焦点
Audio --> App: 返回结果
@enduml
```

PlantUML 使用内置 plain 主题，避免附加配色、阴影、背景和样式指令。禁止联网或文件路径引入。旧文章依赖的第三方图解已转换为本地图片和图注，原始交互文件保存在备份中。

## 依赖

Mermaid 使用仓库中 `tools/mermaid/mermaid-11.12.0.min.js` 及随附 MIT 许可证，需本地 Chrome 或 Chromium。可用 KB_CHROME 指定可执行文件。PlantUML 使用 `tools/plantuml/plantuml.jar` 和 Java，部分布局依赖 Graphviz 的 dot。可用 KB_PLANTUML_JAR 指定本地 JAR。构建机应具备能显示中文的字体。渲染器不随网站分发。

## 在不同机器上复核

- `python3 -B builder/sync_diagrams.py verify` 校验清单、图源和 SVG 的摘要与静态约束，无需 Chrome 或 Java，不执行重绘。
- `python3 -B builder/sync_diagrams.py check` 使用本机渲染器全量重绘并逐字节比较。绘图依赖的实际版本和字体见 `design/diagrams.lock.json`。
- `check --record` 仅在全量重绘吻合后记录基准。`sync` 更新变动图片及基准文件。更换渲染环境时应先看图形变化，再接受新基准。
- 独立 PlantUML 源文件在 `@startuml` 后显式写 `!theme plain`。围栏缺省时由渲染器在临时输入中补充。自定义彩色主题会使构建失败。

普通 `check` 在重新绘制并比对 SVG 后，也校验摘要锁。缺锁或基准变化会报错。手工绘制的普通 SVG 接受相同的静态资源安全检查，plain 配色要求只适用于 PlantUML。需要在编辑器中直接看到图时，优先使用独立图源和相对 SVG 插图。
