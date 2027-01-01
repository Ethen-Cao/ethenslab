# 成果复核与脱敏交付

一次构建对应一个新目录，复核和打包针对该目录中的同一组字节。只有接收人已获授权时才提供文件。命令从本工具目录运行。

## 本机环境检查

```bash
python3 -B scripts/hardware.py doctor
python3 -B scripts/hardware.py doctor --json
```

`doctor` 离线检查基础解释器、同级硬件图工具、CAD 与 Blender 环境、网页依赖和外部命令。检查只给出安装提示，不会联网、安装软件或启动桌面窗口。CAD 与 Blender 在各自子进程中导入模块。Node.js 检查本地依赖并执行一次 esbuild 转换。浏览器、draw.io、视频、解压和转图工具仅检查可执行文件是否存在。缺少浏览器权限或图形服务仍可能使实际渲染失败。

基础解释器或同级工具缺失时，`coreReady` 为假且命令失败。选装组件未满足参考版本时，`allReady` 为假。按任务查看 `checks` 各项的用途、版本和处理提示。含 STEP 的 `check` 和 `build` 均需使用 [CadQuery 环境](assembly.md#真实模型与混合建模)，通过[工作区](workspace.md)选择环境后运行 `"$cad/bin/python" -B scripts/hardware.py check 项目目录`。

## 原厂图纸转图

在执行目录上方写缓存的 Poppler 版本会把字体缓存留在项目树中。以下命令把进程工作目录、上两级目录、用户配置和缓存都放在可清理的临时目录内。参数 `--page` 从 1 开始，`--size` 为最长边的像素数。输出需使用新文件名。

```bash
python3 -B scripts/review_output.py pdf .local/projects/study/source.pdf --page 1 --size 1600 --out .local/projects/study/page-1.png
```

原 PDF 保持不变。输出 PNG 只检查元数据，图纸内容、型号与授权范围需要人工核对。

## 构建前

1. 为项目、实例、材质、接点与分组设置可披露的稳定标识。图源、接线依据、字体、日志与输出放在本地工作区。保留原件，另建脱敏版本处理项目代号、客户名称、序列号、联系方式及内部路径。保留必要的单位、方向与概念标识。
2. [输入契约](assembly.md#兼容与严格检查)默认对可扩展记录的多余字段告警，使用 `--strict` 确认字段拼写。可编辑图的所有页面均需审阅，包括折叠层、隐藏文本、注释及外部资源。
3. 可用 `HARDWARE_3D_PRIVATE_TERMS` 指向本地 UTF-8 文本文件，每行一个需要拦截的字面量。文件必须可读且至少有一项。匹配会忽略 ASCII 大小写并统一路径分隔符。构建、复核与打包使用同一份词表。清单只记录是否启用词表，检出项只记录产物类别与原因。原词、词表和构建日志均不随包交付。
4. Blender 默认压缩场景需要可执行的 `zstd` 解码器。检查 `zstd --version`。字体须具备嵌入及相应分发许可。详见[渲染环境](blender.md#环境和命令)。

## 分开判断三个结果

| 清单字段 | 通过标准 | 失败处理 |
| --- | --- | --- |
| `status` 与 `outputs` | 构建完成，文件集合与 SHA-256 一致。带 `--project` 时另外核对图源与引用文件摘要 | 来源变化、产物被替换或上次中断时，在新目录重新生成 |
| `privacy.status` | 实际产物按下表检查通过。复核和打包重新读取内容，旧版清单也执行扫描 | 缺解码器、未列入清单的文件、符号链接、扫描异常或敏感标记均阻止交付。查明原因后从干净图源重新构建，保留原检查记录 |
| `reviews` 与 `concept` | 由架构和结构负责人分别维护工程状态 | 待确认的方案只供概念评审，保留画面和模型中的提示。工具不代替审批 |

`manifest.json` 保存来源摘要、范围、未决项、三口径尺寸 `envelopes`、`boardSupport`、`panelLint`、`channelBudgets`、`evidenceBoundaries` 与本地审核记录，不属于分发文件。它与原始需求、日志、图源和词表必须留在本地。完整性检查用于防止错用版本，不提供签名或身份认证。

### 证据边界与汇报约束

交付说明与评审结论须严格以 `manifest.json` 中的 `evidenceBoundaries` 为界，禁止越界外推：

- **几何与干涉**：`assemblyFit.ok` 仅证明合拢态无体积重叠，不能表述为“结构已定型”或“满足插拔/振动要求”；若 `boardSupport.unsupported` 非空，必须显式列出缺失承载板或转接结构的板端连接器。
- **热设计与 EMC**：外壳增大散热面积或前后面板分面隔离仅属方向性改善，在缺乏功耗 TDP、环境温度、热仿真与 EMC 实测数据前，不得宣称“满足被动散热需求”或“消除串扰”。
- **电气针脚容量**：连接器针数大于等于信号数仅证明理论引脚容量充足，未完成含 GND/AGND/Vref/屏蔽与备用针的完整针位表审核前，不得宣称“已完成全部信号精确分配”。
- **整机尺寸**：汇报尺寸时须同时引用 `envelopes.bodyEnvelope`（主体）与 `envelopes.overallEnvelope`（含鳍片、护耳、连接器与脚垫的最大外包络），有插头声明时一并给出 `envelopes.matedEnvelope`。

## 产物检查

引用接口规格时，清单的 `inputs` 包含所用组件族的本地规格表和增量材质表摘要。`spatialChecks` 记录实际切口、附加孔数、穿板净距、实测占用深度及声明的插拔区。执行目录件 STEP 构建或启用 `--interference` 时另有内部分件的实体检查报告。启用 [`--assembly-fit`](solid-checks.md) 后，`assemblyFit` 单独记录合拢装配的实体对数与公共体积超限项。未运行实体检查时，不能从普通网格检查推断实体无交叠。

| 对象 | 自动核查范围 |
| --- | --- |
| Blender | 在隔离目录渲染，使用相对输出名和已打包的字体。检查原始、gzip 或 zstd 解压后的完整字节，覆盖多帧压缩及定长字段首个空字符后残留的路径片段，同时核对 UTF-16 文本中的已知标记 |
| GLB、STEP、JSON | 解码 GLB 的 JSON 块并检查二进制区，检查 STEP 数据及 JSON 字段名与解码后的值 |
| HTML、PNG | 检查页面代码、内嵌模型、后备图及 PNG 非像素块，比较内嵌模型和后备图与原文件的摘要，解压 zTXt 和压缩 iTXt |
| draw.io | 检查原始内容与展开后的页面，包含隐藏属性和压缩页。原生图另行授权和审阅 |
| MP4、视频 ZIP | 检查文件字节及包内视频。核对包内唯一文件名称和原视频摘要。仅对结构完整的 AVC 视频图像切片识别短字节误报，例如目录分隔符后紧接孤立的 UTF-8 续字节。保留元数据、补充增强信息（SEI）、完整文件名和敏感词检查 |

常见主目录、临时目录、盘符、网络共享、文件 URI 及自定义词均在检查范围内。单个文件与展开后的 Blender 流上限为 512 MiB。单个压缩 PNG 文本块限 16 MiB，draw.io 沿用拓扑解析器的 32 MiB 限制。遇到无法解析的文件应核实来源和编码。检查不会改写二进制数据。

H.264 压缩画面偶尔包含形似路径的短字节串。检查器按 MP4 顶层块和四字节长度字段定位 AVC 图像片（Slice）。容器元数据、补充增强信息（Supplemental Enhancement Information，SEI）、主目录、完整路径和自定义词不适用图像片排除规则。视频 ZIP 内使用相同检查。

- 盘符候选串不超过八字节，前接非空白控制字节且后接高位字节时，检查尖括号终止、空格文件名或目录分隔符后紧接孤立 UTF-8 续字节这三种情况。
- 对其余不超过六字节、不含点号且以引号、尖括号或空字符终止的盘符候选串，仅在片内两侧均含二进制数据且距离片边界至少 64 字节时尝试解码复核。取最近的独立解码帧（IDR）至当前图像片，先验证原始数据能正常解码，再翻转内存副本中冒号的一个比特。解码画面摘要改变或出现明确的宏块、熵解码错误时，才将该命中判为压缩数据。原文件不变。
- 网络共享（UNC）候选串总长最多八字节，主机名与共享名只含字母或数字。纯 ASCII 串前接孤立 UTF-8 起始字节且后接路径非法字符时，分别对前缀、主机名和共享名取一个比特，在三个独立副本上验证。
- 两种 UNC 候选串需要逐字节解码复核，含分隔符。第一种仅有五字节，前接路径非法字符，后接等号和一个非零、非空白的控制字节。第二种包含多字节字符，前接孤立 UTF-8 起始字节，后接非零、非空白的控制字节和无效 UTF-8 字节（0xF5–0xFF）。任一字节无法确认时保留告警。
- 复核限定在 256 个图像片、32 MiB 和单次解码 15 秒内。结构不明、缺少 FFmpeg、超限或无法确认时保留路径告警。

Blender 顶点浮点数的连续字节偶尔会拼出短盘符路径。仅对已识别的 Blender 5 小端格式，检查器按块长度从文件头顺序走到 `DNA1` 与 `ENDB`，核对网格 `ME` 下 `position` 属性紧邻的三分量坐标数组。只有完全落在该数组内部、涉及坐标全部有限、前方为非空白的二进制控制字节、仅含单字符文件名并以空字符结束的五字节盘符片段，才按数值巧合处理。其他命中逐项判定。未知格式、块链截断或长度异常时，保留原盘符告警。主目录、网络共享、UTF-16 已知标记、空字符后残留及本地词表检查不受此规则影响。该判断仅用于减少数值误报，不能验证完整 Blender 文件结构。

自动检查不能判断机密外形、未知项目别名、授权范围或图片像素中的字样。交付前须人工查看接口面、丝印、铭牌、屏幕、视频抽帧与交互展开状态，并复核模型树、打包字体和可编辑场景。敏感信息应从源头替换后重新生成。历史文件仍需隔离，禁止仅改文件名后重用。

GLB 的 JSON 字段、完整二进制块及网页内嵌模型均参与检查。紧密排列的浮点坐标偶尔在相邻顶点的 Z、X 分量间形成六字节盘符片段。检查器核对 `BIN` 长度、单缓冲区的连续分段及图元对 `POSITION` 的引用，要求数据为未交错的三分量浮点向量。仅当片段起于 Z 的高两字节、以 X 的最高字节 `<` 或 `>` 结束、两个顶点各分量均落在声明范围内且前一顶点的 Z 位于该范围边界时，才可能按数值巧合处理。未知布局和其他路径命中保留告警。自定义词表仍检查完整内容。

## 独立审阅图

连接器、整机的指定机位与拼版使用各自的输出清单。每批在临时目录生成，只接受预定的 PNG 和 JSON。缺件、额外文件、软链接、格式异常、敏感文本或本机路径都会阻止本批结果写入目标。连接器正视图和斜视图可以分批追加到同一目录，已有的同名文件不会被覆盖。每批只检查本次结果，不会追溯检查该目录中的旧批次。

拼版需能调用 `python3`。脚本先核对选中型号的模型缓存、图像摘要、姿态和采样方向，再检查可见的页面文字与截图元数据。拼版检查无法识别源图片像素中的文字。独立审阅图不随整机打包，未确认派生图像的许可前仅限本地评审。

## 复核与打包

以下示例沿用[完整构建](design.md#可运行示例)的输出。使用专用词表时先在当前环境中指定上述变量。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
"$cad/bin/python" -B scripts/hardware.py audit .local/projects/studio/final --project assets/examples/studio --strict
"$cad/bin/python" -B scripts/hardware.py package .local/projects/studio/final --project assets/examples/studio --strict \
  --offline --out .local/projects/studio/offline.zip
"$cad/bin/python" -B scripts/hardware.py package .local/projects/studio/final --project assets/examples/studio --strict \
  --out .local/projects/studio/presentation.zip
"$cad/bin/python" -B scripts/hardware.py package .local/projects/studio/final --project assets/examples/studio --strict \
  --editable --out .local/projects/studio/editable.zip
```

- `--offline` 用于转发独立网页。构建目录必须有 `viewer.html`。若有 `demo.mp4` 或指定了同版 `--video-from`，一并收入视频。压缩包只含这一个或两个文件，不额外携带独立模型、源图、审查记录或嵌套 ZIP。解压后可分别打开网页和视频。网页自身含可提取的三维几何，确认分发授权后也可单独发送 HTML。仅获准提供视频时使用 `build --video --zip` 生成的 `demo.zip`。
- 离线包按固定顺序写入，使用 ZIP 基准时间、统一文件权限及级别 9 的 Deflate 压缩。同一组输入字节在相同 Python 和 zlib 环境中重复打包可得到相同的文件摘要。此保证只适用于打包，不涵盖重新渲染。
- 默认展示包只取实际生成的整机、爆炸和特写 PNG、离线 HTML、MP4 与 GLB。最小构建只含 GLB。`--offline` 与 `--editable` 互斥。
- `--editable` 在展示包之外加入 `product.blend` 和 `product.step`，两者必须齐备。额外核准源模型及字体的分发许可。STEP 保留实体交换数据，原始 CAD 特征树须另行维护。
- ZIP 目标必须在构建目录之外且不存在。打包时逐项校验原始摘要，再打开临时压缩包核对清单和每项摘要。请勿把整个工作目录直接压缩发送。

### 原厂模型与派生成果

引入 STEP 的项目在构建清单记录 `distribution: local-only`。旧构建保留的 `inputs` 中若有 `STEP/` 摘要，也按本地模型处理。只用参数件生成交换 STEP 的项目不因此新增限制。

当主构建或 `--video-from` 所选的构建含上述限制时，`package` 默认停止。核对许可覆盖本次接收人、使用方式和所有拟导出的文件后，才可显式追加 `--allow-redistribution`。该参数只表示调用者已核准本次打包，不会取得厂商授权、改变原始清单或跳过脱敏检查。网页内嵌的网格可提取，`--offline` 同样适用。原始模型、独立视图和构建目录中的视频 ZIP 均不得因生成成功而自动公开。

## 分阶段构建与媒体检查

静帧和视频分别构建时，使用 `package --video-from 视频目录` 组成一份展示包，见[网关示例](gateway.md#复现与审查)。同时指定 `--offline` 可只分发网页和视频。两次构建可选择不同画幅。打包时重新扫描两个目录，校验项目输入、工具版本、变体、概念标识、审核状态和静态生成脚本摘要，再逐项比较模型、场景和原生图。主目录已有 MP4 时不允许覆盖。只从第二个目录读取 `demo.mp4`，保留主目录的离线网页和内嵌回退图。输出文件须在两个目录之外。

主目录含网页时，从 v1.5 起还会对比两份清单的 `viewerRecipe`。该字段记录网页模板、打包、交互、渲染、镜头与视频脚本的摘要。同一台设备的网页和视频必须使用相同的查看器代码。v1.4 及更早版本的同版历史成果可以沿用原核验范围。构建脚本摘要不代表浏览器版本、设备或光照结果相同。

完整命令见[可运行示例](design.md#可运行示例)。渲染与视频耗时较长时可分两步运行。两次保持输入、词表和画质参数一致。初次生成时可选择字体，再次构建保留工程中已嵌入的字体。

第一步的最后一行 JSON 给出本次试渲染的 `out`。正式构建复用该目录中的静帧，完成核验后按[工作区清理规则](workspace.md)清理该工程先前登记的试渲染。需要保留试渲染时，省略 `--clean`。

```bash
set -eo pipefail
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
trial=$("$cad/bin/python" -B scripts/hardware.py build assets/examples/studio \
  --trial --step --images blender --width 1600 --height 1200 --samples 40 --strict | \
  tail -n 1 | python3 -c 'import json, sys; print(json.load(sys.stdin)["out"])')
"$cad/bin/python" -B scripts/hardware.py build assets/examples/studio \
  --reuse-stills "$trial" --step --images blender --preview --clean \
  --width 1600 --height 1200 --samples 40 --viewer --compare --fallback --video \
  --seconds 9 --fps 24 --zip --strict
python3 -B scripts/quality.py .local/projects/studio/final
```

旧目录必须校验通过，并含同版 `staticRecipe`。该字段记录生成基础几何、STEP 与静帧的脚本摘要。检查版本、输入、重建的 GLB、场景 JSON、原生图、分辨率、采样数和复制后的文件摘要。需要 STEP 时源目录必须含该文件。缺失或不同即停止复用。构建环境、字体与原有引擎版本按旧静帧记录解释。审计早期成果无需该字段，重用早期成果须先重建。保留已核验的完整交付目录、源工程和必要报告。未登记的手动输出不在自动清理范围内。

可选 `--baseline 上版构建目录` 对比同画幅静帧。FFmpeg 将图像和视频解码为 480 × 360 灰度分析帧，计算亮度、对比度、梯度、首尾差、分解停留段逐帧平均绝对差和最大亮度步进。指标触发复核时核查构图和反光变化，不能以指标大小直接评判质感。完播计数、清晰度、动态边缘闪烁和材质匹配仍需分别检查。
