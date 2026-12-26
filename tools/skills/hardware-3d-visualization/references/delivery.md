# 成果复核与脱敏交付

v1.5 沿用版本 1 图源。一次构建对应一个新目录，复核和打包针对该目录中的同一组字节。只有接收人已获授权时才提供文件。命令从本工具目录运行。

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

`manifest.json` 保存来源摘要、范围、未决项与本地审核记录，不属于分发文件。它与原始需求、日志、图源和词表必须留在本地。完整性检查用于防止错用版本，不提供签名或身份认证。

## 产物检查

引用接口规格时，清单的 `inputs` 包含所用组件族的本地规格表和增量材质表摘要。`spatialChecks` 记录实际切口、附加孔数、穿板净距、实测占用深度及声明的插拔区。执行目录件 STEP 构建或启用 `--interference` 时另有内部分件的实体检查报告。启用 [`--assembly-fit`](solid-checks.md) 后，`assemblyFit` 单独记录合拢装配的实体对数与公共体积超限项。未运行实体检查时，不能从普通网格检查推断实体无交叠。

| 对象 | 自动核查范围 |
| --- | --- |
| Blender | 在隔离目录渲染，使用相对输出名和已打包的字体。检查原始、gzip 或 zstd 解压后的完整字节，覆盖多帧压缩及定长字段首个空字符后残留的路径片段，同时核对 UTF-16 文本中的已知标记 |
| GLB、STEP、JSON | 解码 GLB 的 JSON 块并检查二进制区，检查 STEP 数据及 JSON 字段名与解码后的值 |
| HTML、PNG | 检查页面代码、内嵌模型、后备图及 PNG 非像素块，比较内嵌模型和后备图与原文件的摘要，解压 zTXt 和压缩 iTXt |
| draw.io | 检查原始内容与展开后的页面，包含隐藏属性和压缩页。原生图另行授权和审阅 |
| MP4、视频 ZIP | 检查文件字节及包内视频。核对包内唯一文件名称和原视频摘要 |

常见主目录、临时目录、盘符、网络共享、文件 URI 及自定义词均在检查范围内。单个文件与展开后的 Blender 流上限为 512 MiB。单个压缩 PNG 文本块限 16 MiB，draw.io 沿用拓扑解析器的 32 MiB 限制。遇到无法解析的文件应核实来源和编码。检查不会改写二进制数据。

Blender 顶点浮点数的连续字节偶尔会拼出短盘符路径。仅对已识别的 Blender 5 小端格式，检查器按块长度从文件头顺序走到 `DNA1` 与 `ENDB`，核对网格 `ME` 下 `position` 属性紧邻的三分量坐标数组。只有完全落在该数组内部、涉及坐标全部有限、前方为非空白的二进制控制字节、仅含单字符文件名并以空字符结束的五字节盘符片段，才按数值巧合处理。其他命中逐项判定。未知格式、块链截断或长度异常时，保留原盘符告警。主目录、网络共享、UTF-16 已知标记、空字符后残留及本地词表检查不受此规则影响。该判断仅用于减少数值误报，不能验证完整 Blender 文件结构。

自动检查不能判断机密外形、未知项目别名、授权范围或图片像素中的字样。交付前须人工查看接口面、丝印、铭牌、屏幕、视频抽帧与交互展开状态，并复核模型树、打包字体和可编辑场景。敏感信息应从源头替换后重新生成。历史文件仍需隔离，禁止仅改文件名后重用。

## 复核与打包

以下示例沿用[完整构建](../SKILL.md#运行)的输出。使用专用词表时先在当前环境中指定上述变量。

```bash
.local/cad/bin/python -B scripts/hardware.py audit .local/review --project assets/examples/studio --strict
.local/cad/bin/python -B scripts/hardware.py package .local/review --project assets/examples/studio --strict \
  --offline --out .local/offline.zip
.local/cad/bin/python -B scripts/hardware.py package .local/review --project assets/examples/studio --strict \
  --out .local/presentation.zip
.local/cad/bin/python -B scripts/hardware.py package .local/review --project assets/examples/studio --strict \
  --editable --out .local/editable.zip
```

- `--offline` 用于转发独立网页。构建目录必须有 `viewer.html`。若有 `demo.mp4` 或指定了同版 `--video-from`，一并收入视频。压缩包只含这一个或两个文件，不额外携带独立模型、源图、审查记录或嵌套 ZIP。解压后可分别打开网页和视频。网页自身含可提取的三维几何，确认分发授权后也可单独发送 HTML。仅获准提供视频时使用 `build --video --zip` 生成的 `demo.zip`。
- 离线包按固定顺序写入，使用 ZIP 基准时间、统一文件权限及级别 9 的 Deflate 压缩。同一组输入字节在相同 Python 和 zlib 环境中重复打包可得到相同的文件摘要。此保证只适用于打包，不涵盖重新渲染。
- 默认展示包只取实际生成的整机、爆炸和特写 PNG、离线 HTML、MP4 与 GLB。最小构建只含 GLB。`--offline` 与 `--editable` 互斥。
- `--editable` 在展示包之外加入 `product.blend` 和 `product.step`，两者必须齐备。额外核准源模型及字体的分发许可。STEP 保留实体交换数据，原始 CAD 特征树须另行维护。
- ZIP 目标必须在构建目录之外且不存在。打包时逐项校验原始摘要，再打开临时压缩包核对清单和每项摘要。请勿把整个工作目录直接压缩发送。

## 分阶段构建与媒体检查

静帧和视频分别构建时，使用 `package --video-from 视频目录` 组成一份展示包，见[网关示例](gateway.md#复现与审查)。同时指定 `--offline` 可只分发网页和视频。两次构建可选择不同画幅。打包时重新扫描两个目录，校验项目输入、工具版本、变体、概念标识、审核状态和静态生成脚本摘要，再逐项比较模型、场景和原生图。主目录已有 MP4 时不允许覆盖。只从第二个目录读取 `demo.mp4`，保留主目录的离线网页和内嵌回退图。输出文件须在两个目录之外。

主目录含网页时，v1.5 还会对比两份清单的 `viewerRecipe`。该字段记录网页模板、打包、交互、渲染、镜头与视频脚本的摘要。同一台设备的网页和视频必须使用相同的查看器代码。v1.4 及更早版本的同版历史成果可以沿用原核验范围。构建脚本摘要不代表浏览器版本、设备或光照结果相同。

完整命令见[运行](../SKILL.md#运行)。渲染与视频耗时较长时可分两步运行。两次保持输入、词表和画质参数一致。初次生成时可选择字体，再次构建保留工程中已嵌入的字体。

```bash
.local/cad/bin/python -B scripts/hardware.py build assets/examples/studio \
  --out .local/stills --step --images blender --width 1600 --height 1200 --samples 40 --strict
.local/cad/bin/python -B scripts/hardware.py build assets/examples/studio \
  --out .local/review --reuse-stills .local/stills --step --images blender --preview \
  --width 1600 --height 1200 --samples 40 --viewer --compare --fallback --video \
  --seconds 9 --fps 24 --zip --strict
python3 -B scripts/quality.py .local/review
```

旧目录必须校验通过，并含同版 `staticRecipe`。该字段记录生成基础几何、STEP 与静帧的脚本摘要。检查版本、输入、重建的 GLB、场景 JSON、原生图、分辨率、采样数和复制后的文件摘要。需要 STEP 时源目录必须含该文件。缺失或不同即停止复用。构建环境、字体与原有引擎版本按旧静帧记录解释。审计早期成果无需该字段，重用早期成果须先重建。只保留已核验的交付目录和原始图源，按目录清除已替代的试渲染和编码临时文件。

可选 `--baseline 上版构建目录` 对比同画幅静帧。FFmpeg 将图像和视频解码为 480 × 360 灰度分析帧，计算亮度、对比度、梯度、首尾差、分解停留段逐帧平均绝对差和最大亮度步进。指标触发复核时核查构图和反光变化，不能以指标大小直接评判质感。完播计数、清晰度、动态边缘闪烁和材质匹配仍需分别检查。
