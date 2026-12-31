# 车载连接器原厂模型库

## 选件依据

按制造商完整料号（Manufacturer Part Number，MPN）或 Hirose CL 编号查[原厂索引](../assets/connector-index/p0.json)。同一系列的键码、端口数、板端出线方向和安装方式可能不同。颜色、线束用途和相似的插孔只能用于筛选候选件。项目选型应以电气图、物料清单或明确的型号标识为依据。对插关系另查配对表和机械图。

| 系列 | 原厂料号示例 | 索引中的结构 |
| --- | --- | --- |
| Rosenberger HFM | [AMS29D-40MZ5-E](https://products.rosenberger.com/radio-frequency/connectors/416969/ams29d-40mz5-e-right-angle-plug-pcb-w.-housing) | 2 × 2 四联弯式板端 |
| Rosenberger H-MTD | [E6S20B-40MT5-Z](https://products.rosenberger.com/radio-frequency/connectors/376048/e6s20b-40mt5-z-right-angle-plug-pcb-w.-housing) | 并排双口弯式板端 |
| Rosenberger FAKRA | [59S2AA-400A5-A](https://products.rosenberger.com/radio-frequency/connectors/186449/59s2aa-400a5-a-right-angle-plug-pcb-w.-housing) | 并排双口弯式板端 |
| Rosenberger HSD | [D4S10A-400L5-C](https://products.rosenberger.com/radio-frequency/connectors/166087/d4s10a-400l5-c-straight-plug-pcb-w.-housing) | 单口直式板端 |
| TE Connectivity MATE-AX | [2405707-4](https://www.te.com/en/product-2405707-4.html) | D 码四联弯式板端 |
| TE AMP | [1939203-4](https://www.te.com/en/product-1939203-4.html) | 40 位、双排、单插合口 |
| TE MATEnet | [2305987-1](https://www.te.com/en/product-2305987-1.html)、[2415723-3](https://www.te.com/en/product-2415723-3.html)、[1802162-4](https://www.te.com/en/product-1802162-4.html) | 依次为双口、单口、单口 |
| TE USB | [2398001-1](https://www.te.com/en/product-2398001-1.html)、[2398001-2](https://www.te.com/en/product-2398001-2.html) | 带护套的 Type-C 板端，分别为 A 码、B 码 |
| Hirose GT17HN | [GT17HN-4DP-2H(D)(57)](https://www.hirose.com/en/product/p/CL0767-0276-7-57) | 四触点单口，D 码。命令使用 CL0767-0276-7-57 |

`ports` 统计插合位置，HSD 单口内的多个触点只计一个位置。与网站属性冲突时保留依据。例如 [AMS24D 系列图纸](https://products.rosenberger.com/_ocassets/db/AMS24D-40MZ5-Y.pdf)与模型均显示四个同轴位置，产品页的 single 不适合作端口数。

`code` 为 `-` 表示未录入已核准的键码。料号后缀无法直接推导键码。

### 料号变更与使用范围

Hirose 的 `(57)` 产品页提供的原厂简化模型名为 `GT17HN-4DP-2H(D)(14).stp`。[产品变更通知 PCN2020-09 Rev. 4](https://media.digikey.com/pdf/PCNs/Hirose%20Display/PCN2020-09_Rev4_28-Jan-2021.pdf#page=7) 第 494 项列明由 `(14)` 变更为 `(57)`，第 1 页说明变更涉及镀层规格。索引的 `manufacturerChange` 记录替代关系，`STEP-14` 仅标记模型上的旧料号后缀。安装尺寸和公差以现行图纸 EDC-168956-57-00 为准。

该件随包的 `Readme.pdf` 限制模型用途。索引标为 `usage: local-review-only`，禁用自动下载。已有获准的本地原包或 STEP 时，可使用 `install`、`prepare`、`check` 和 `stage` 在本地个人非商业范围内审阅。未经书面许可不得修改、分发或发布。其他型号也须遵守各厂商的使用条款。

## 取件与审阅

从 Skill 根目录运行。检索和摘要核验只需 Python 3.11 或更高版本。几何转换使用[CadQuery 环境](assembly.md)，渲染使用 [Blender 环境](blender.md)。浏览器拼版沿用[离线浏览器依赖](viewer.md)。已有缓存可以断网使用。[工作区](workspace.md)命令按当前机器选择新环境或旧环境。以下命令在同一个 Shell 中执行。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
blender="$(python3 -B scripts/hardware.py workspace --path blender)"
python3 -B scripts/connector_library.py list
python3 -B scripts/connector_library.py list --family HFM --mount pcb --ports 4 --code E
python3 -B scripts/connector_library.py show AMS29D-40MZ5-E
python3 -B scripts/connector_library.py fetch AMS29D-40MZ5-E
"$cad/bin/python" -B scripts/connector_library.py prepare AMS29D-40MZ5-E
python3 -B scripts/connector_library.py check AMS29D-40MZ5-E
"$blender/bin/python" -B scripts/connector_views.py AMS29D-40MZ5-E --out .local/projects/connector-review/images
"$blender/bin/python" -B scripts/connector_views.py AMS29D-40MZ5-E --front --out .local/projects/connector-review/images
```

`indexed` 表示仅有索引，`cached` 表示 STEP 摘要已匹配，`ready` 表示本地网格及清单通过核对。`ready*` 表示网格可渲染，存在需要复核的[边与三角形计数](#网格诊断)。这些状态均不表示装车选型已确认。以上命令均可按 `--family HFM` 选择全系列。`fetch` 只接受显式选择，不自动从网上批量抓取。

旧版安装时会在 STEP 旁写入 `metadata.json`，仅有这两份文件时显示 `cached`。在 `cache/connectors/` 下，`metadata.json`、`model.json` 和 `model.glb` 中只要出现一项，`list` 与 `check` 就校验整组文件。文件缺失、损坏或存在符号链接时，两条命令均会报错，保留现场，不回退到旧网格。

厂家要求使用浏览器时，从对应产品页的 CAD 下载区选择 STEP。使用原始 ZIP 或已解出的 STEP 安装，脚本按指定成员名读取压缩包，核对解压后的 SHA-256。若索引还记录了 `archiveSha256`，安装 ZIP 时先核对整个压缩包。收到 HTML、缺少原厂文件或摘要变化时停止，保留原版。禁止用同系列相似型号、改扩展名或自建代理替代。

```bash
python3 -B scripts/connector_library.py install 2405707-4 --file .local/archive/ENG_CVM_CVM_2405707-4_A.3d_stp.zip
"$cad/bin/python" -B scripts/connector_library.py prepare 2405707-4
```

同页比较时按下列方式生成审阅图。拼版前核对源文件、图像摘要与朝向。位置和大小以各自画面为基准，尺寸比较以 `check` 的 `dimensionsMM` 为准，该数组按原厂坐标排列。

```bash
"$blender/bin/python" -B scripts/connector_views.py --family FAKRA --out .local/projects/connector-review/images
node viewer/connector-sheet.mjs --input .local/projects/connector-review/images --family FAKRA --out .local/projects/connector-review/FAKRA.png
```

## 网格诊断

`prepare` 在几何转换和 GLB 结构校验后，读取实际输出的网格，把各材质的顶点坐标统一为毫米。相距不超过 `1e-5 mm` 的顶点按连通分量临时合并，合并只用于统计，原模型与 GLB 均保持原样。结果写入 `model.json`，可用 `check <料号>` 查看 `meshQuality`。

| 字段 | 含义 |
| --- | --- |
| `collapsedTriangles` | 合并后不足三个不同顶点的三角形数。统计边之前剔除这些三角形 |
| `singleSidedEdges` | 仅属于一个三角形的无向边数 |
| `overSubscribedEdges` | 被三个及以上三角形共用的无向边数 |
| `reviewSuggested` | 上述任一计数非零时为真 |

单侧边数不能换算为裂缝条数或宽度。跨色面独立剖分、极细三角形过滤、不同实体相接和导出坐标精度均可能影响统计。定位时先在原厂实体、分色网格和最终 GLB 之间比较同一段边界，再检查相邻面的采样点偏差与实际渲染。几何配合仍用机械图和公差核对。

## 带入装配项目

```bash
python3 -B scripts/connector_library.py stage AMS29D-40MZ5-E --project .local/projects/study/src
```

该命令将核验过的 STEP 复制到项目的 `cad/`，并打印项目片段。将 `source` 追加到 `requirements.sources`，将 `materials` 合入 `assembly.materials`，将 `part` 追加到 `assembly.parts`。调整实例 ID、运动分组、安装位置和转角。默认 `J1`、`main` 和原点均为占位值。项目继续按[装配规则](assembly.md)运行严格检查和构建。原有物料与接线表保持独立，脚本不会更改接点、开孔或评审状态。

- `original.step` 保留原厂坐标。OCCT 导入后统一以毫米计算，GLB 用米。装配变换先按固定 X、Y、Z 轴依次旋转，再平移。审阅姿态 `viewRotation` 使插合面朝 −Y，弯式板端的焊脚通常朝 −Z。原点并不保证落在面板或焊盘中心。
- `stepColors: true` 使用可读的 STEP 面色及实体颜色生成 GLB。无色表面使用中性材质。灯光、粗糙度和金属感用于辨识外形。重新导出的总装 STEP 使用零件级颜色。以厂家色码和图纸核实实物配色。
- 原厂几何来源与本项目的选型确认分开记录。新引入的实例默认保留 `proposal / pending / proxy`。仅在选型与尺寸依据经过审核后按项目规则更新。`stage` 不从外包络推算开孔和子口。面板安装另在零件记录中填写 [`mountSpec`](step-mount.md)，按图纸核实基准和开孔轮廓。多口件还需逐口填写 `ports` 和拾取范围，再关联[接口表](interfaces.md)。
- Rosenberger 下载声明限定模型用于安装空间估算和粗略模拟。TE 指定设计工作使用产品图纸。简化模型可能省略结构、公差与触点细节，不能用渲染图签核配合、布板、打样或生产。

## 维护与复核

每个料号使用 `<manufacturer>/<family>/<mpn>/` 作为相对路径。原件 `original.step` 保存在 `.local/connectors/` 下，`prepare` 将 `metadata.json`、`model.glb` 和 `model.json` 写入 `.local/cache/connectors/` 下的对应目录。旧版与 STEP 同目录的网格仍可读取。优先目录中已存在但不完整或损坏的网格须重新生成，禁止拼接不同目录的文件。已有的原件不因生成网格而变化。

仓库中的原厂 STEP 以 Git 跟踪清单为准，可通过 `list`、`check` 和 `stage` 取用的型号以索引为准。新取件和派生文件按许可管理，未获授权的原件、衍生模型及图片不得公开。索引的 `revision` 来自 STEP 或原厂压缩包文件名，产品图纸修订号单独记录。

`meshRecipe` 记录 CAD 转换和 GLB 处理代码摘要、CadQuery 与 OCP 版本、相对弦偏差参数、角度偏差和焊接容差。代码摘要按抽象语法树（Abstract Syntax Tree，AST）计算，改动注释、空行或不影响语法的排版不会使缓存失效。v2.3 与 v2.4 早期按源码文本计算的两种旧摘要仅匹配已核对的转换逻辑。工具版本、参数、网格及报告摘要仍须逐项匹配。

普通 Python 和 Blender 仅查询包元数据，优先核对当前解释器，再查工作区选中的 CadQuery 环境。没有可用的 CAD 环境时保留原转换版本记录，仍检查代码、参数、索引、报告和文件摘要。旧版缓存缺少这些记录、参数变化或检测到转换工具版本不一致时，用 CAD 环境重新运行 `prepare`。检查不主动联网，也不会覆盖原 STEP。

只查到产品页和下载文件名的待核料号在[候选清单](../assets/connector-index/pending.json)单独记录，不计入可用库。新增料号时查厂商产品页、图纸和原始 STEP，核对制造商和键码。检查 STEP 头尾、版本、SHA-256、有效实体及尺寸，保留原始坐标。用正视和斜视同时核对开口、针芯、锁扣与焊脚。方向不明时再看其余正交视图。修改姿态后重新运行 `prepare` 并更新渲染。保留旧版本后再更新索引和缓存，禁止静默覆盖源文件或用插图反推未标注尺寸。
