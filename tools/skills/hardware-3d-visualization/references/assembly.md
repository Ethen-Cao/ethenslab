# 项目格式与装配规则

以[四路采集设备](../assets/examples/recorder/)为可运行样例。命令均在本工具目录执行。处理真实项目时在独立目录建立输入，保留之前的输出。现有 STEP 存在混合单位、未知基准或版本不一致时，先按工程图纸核实。

## 输入

五份 JSON 均带整数 `version: 1` 以及同一个 `variant` 字符串。文件使用 UTF-8。实例、部件分组、材料、来源和系统节点等 ID 用英文字母开头，后接字母、数字、下划线或短横线，总长不超过 60。名称与标签另设。图面与可下载模型中的 ID 应使用可披露的稳定别名。

| 文件 | 必需内容 |
| --- | --- |
| [requirements.json](../assets/examples/recorder/requirements.json) | `scope` 定义计数与省略范围，`sources` 记录依据，`reviews` 保存两次评审，`openItems` 列出未决事项 |
| [system.json](../assets/examples/recorder/system.json) | 有向端点、依据、信号、方向和列序。每条 `verified` 边必须由 `sourceRef` 引用已接受的 `verified` 来源 |
| [mapping.json](../assets/examples/recorder/mapping.json) | 物理通道与可选中实例的对应关系，汇聚、直连及基准文件见[拓扑说明](topology.md) |
| [assembly.json](../assets/examples/recorder/assembly.json) | `unit` 固定为 `mm`，`materials`、`parts`、可选 `defaults` 和 `checks` |
| [presentation.json](../assets/examples/recorder/presentation.json) | `camera` 和非空 `groups`，组之间独立运动 |

### 兼容与严格检查

v1.8 沿用 `version: 1`，原有项目无需批量迁移。默认模式对五份主文件、基准文件和装配片段内记录中多出的字段给出定位警告，例如 `system.links[0].source_ref`。拼写错误的字段不会代替 `sourceRef`。定稿前运行 `python3 -B scripts/hardware.py check assets/examples/studio --strict`，将示例路径替换为项目目录。严格模式遇到未知字段即停止。原有的形状、开孔、布光、微纹理和装配片段顶层仍使用封闭字段集。两种模式都拒绝缺失必填项、未知实例引用和以布尔值代替尺寸。

自定义信息写在对应记录的 `extensions` 对象中，例如 `"extensions":{"displayOrder":2}`。解析器只在内存中移除这些信息，保留磁盘中的图源。扩展字段不参与建模、标注或验收。以实体 ID 为键的 `materials` 与 `components` 映射中，每个键都表示实体。扩展应放在材料记录或 `mapping` 顶层。图源另行交付时仍须检查扩展内容。

### 数量与证据

`target` 是目标数量，`capacity` 是同一范围的平台上限。二者无资料时可写 JSON 的 `null`，保留未知警告。不要用目标值填补未知容量。`enabled` 是当前配置实际参与建模的物理通道数，必须等于 `mapping.channels` 行数，不得大于已知容量。示例的范围限于相机输入。两路传感输入及一路驱动输出若都参与直接映射，应计 3 条，并在 `scope` 写清范围。不得累计同一链路的双向流、虚拟通道和接插件外壳。

来源记录包含独立的 `id`、`reference`、`basis` 和 `review`。可补充 `value`、`unit` 与页码 `page`。依据取 `requirement`、`proposal` 或 `verified`。来源审核和 `reviews.architecture`、`reviews.assembly` 均取 `pending`、`accepted` 或 `rejected`。输入者依据实际评审填写，工具没有签核权限。结构及连接校验通过后，只要仍有模型级警告，`scene.concept` 就为真。

## 定义零件

`assembly.defaults` 为各实例提供 `source`、`revision`、`precision` 等默认值。单件可覆盖。每件通过 `source` 引用来源 ID。精度可用 `proxy` 表示比例示意、`dimensioned` 表示依据尺寸建模、`cad` 表示有依据的 STEP。后两种要求已接受的 `verified` 证据。物理最大尺寸未确认时，即使有相似器件 STEP，也应使用 `proxy`。概念模型的数值只用于可重复构图。

```json
{
  "id": "jack1", "label": "Input A", "group": "base", "material": "silver",
  "at": [-59, -57, 18.5], "source": "mockup", "revision": "A", "precision": "proxy",
  "connector": "J1", "contact": "A",
  "shape": {"type": "cylinder", "diameter": 8, "height": 6, "bore": 5.7, "axis": "y"}
}
```

- `group` 必须在展示文件中定义。每组至少含一个实体。所有实例和组共享唯一 ID 空间。每个可选择的物理接点各设一个零件，同时填写 `connector` 和 `contact`。同一对标记只能出现一次，相关实体应与 `mapping` 一致。无接点语义的金属圈、针芯等无需重复标注。
- `material` 引用材料名。每项指定 `color` 为 sRGB 十六进制色值，`metallic` 与 `roughness` 在 0 到 1 之间。渲染材质只表达外观。
- `at` 为闭合状态下 X、Y、Z 三轴的平移向量。基础形状以中心为原点。组合件可采用安装面或根部原点。STEP 采用原有基准，若件已在总装坐标中，就保留 `[0,0,0]`，避免重复平移。
- 阵列如 `"repeat":{"count":4,"delta":[0,8,0]}` 会得到 `id_01` 至 `id_04`。增量为相邻实例的三轴偏移。必须逐一映射的端子分别建件，不可重复同一触点编号。

| shape.type | 参数 | 几何语义 |
| --- | --- | --- |
| `box` | `size: [X,Y,Z]`，可选 `radius`、`bevel` | Z 方向棱线圆角，顶底倒角。倒角需小于已有圆角 |
| `frame` | `size: [X,Y,Z]`，`opening: [X,Z]` | 沿 Y 贯通的矩形孔框，用于面板插口 |
| `cylinder` | `diameter`、`height`，可选 `axis` 为 x、y、z，`bore` 为内径 | 默认轴向 Z，内径为零时实心 |
| `component` | `kind` 与各类参数 | 共享结构、材质分区与稳定 ID，仅用作示意件 |
| `step` | `file`，可选 `rotate: [rx,ry,rz]`、`sha256`、`stepColors` | 仅限项目内的相对路径。校验原始字节摘要后，`stepColors: true` 将可读的 CAD 面色带入 GLB，缺色面使用零件材质。见[原厂连接器](connector-library.md)。面板件的 [`mountSpec`](step-mount.md)、`ports` 与 `mating` 写在零件记录上，与 `shape` 同层。按固定 X、Y、Z 轴顺序绕原点旋转，单位为度，最后施加 `at` |

## 工业外观与参数零件

[精细示例](../assets/examples/studio/)沿用版本 1 和原有五份主文件。旧项目可只启用布光，或按零件逐个替换。旧版壳体、同轴插座和文字笔画继续按原参数读取。修改前保存一份项目副本，保证通道、父组和实例 ID 均可追溯。

| 文件 | 选项 | 行为 |
| --- | --- | --- |
| `assembly.json` | `"palette":"industrial"` | 载入[材料表](../assets/materials.json)，同名 `materials` 项整项覆盖。指定材料的 sRGB 色值、金属度与粗糙度。可选 `finish` 控制微纹理 |
| `assembly.json` | `"include":["boards.json"]` | 顺序追加同目录片段中的 `parts` 与可选 `checks`。片段共享默认值、来源和 ID 空间。禁止路径跳转和嵌套。清单记录片段与材料表摘要 |
| `assembly.json` | `installation` | [底板与盖板基准](gateway.md#新项目选项)指定 `base`、`cover`。启用 `boardLinks:true` 后逐件核对板端目录总成的连接 |
| `assembly.json` | `"verticalTravel":true` | 检查仅沿 Z 方向的跨组分解运动。三轴混合运动省略该项，另作人工检查 |
| `presentation.json` | `"studio":{"closed":"studio","open":"exploded","lod":2,"macro":"jack1"}` | 合拢、展开分别选择灯光。细节可选 0、1、2，默认 2。特写按实例 ID 指定，省略时不生成第三张静态图 |
| `presentation.json` | `studio.photography`、`studio.guides` | 默认为工业产品棚拍 `product`，也可选 `engineering`、`macro` 或 `precision`。开启 `guides:true` 后，在沿 Z 分解的跨组板孔与支承件间绘制对位线，见[摄影模式与分镜](blender.md#摄影模式与分镜) |

每个 `component` 必须标为 `proxy`。零件主材用于 STEP 的部件级颜色，GLB 按内部材料分区。优先使用材料表提供的名字。配色调整应覆盖对应材料，包括组件中使用的金属、树脂和绝缘体。同一实例的材质分区一起移动和拾取。

| `shape.kind` | 局部基准与形态 |
| --- | --- |
| `mountWing`、`coolingRib` | [双槽安装耳与圆肩鳍片](machining.md)，分别以包围盒中心和根部中心定位 |
| `identityPlate` | [金属底边、涂层铭牌与纵向平面印字](gateway.md#新项目选项)，原点位于底面中心 |
| `panel` | 外框中心。厚度沿 Y，`size` 按 X、Y、Z 声明，`finish` 指定板面材料，`openings` 定义贯穿孔 |
| [`vehiclePlug`](vehicle-harness.md) | 按插口 ID 从未展开的目录件生成。插头与线缆随线束组移动 |
| [`vehicleLug`、`coolantStub`、`vehicleCover`](vehicle-case.md) | 车载机箱安装耳、侧面管嘴及加强盖板 |
| [`ampCover`](amp-case.md) | 一体式散热上盖，`count`、`rise`、`setback` 分别控制鳍片数量、高度和前缘退距 |
| [`ampPlug`、`ampClip`](amplifier.md) | 前者按 `spec` 与插座共用面板基准，后者按线径 `diameter` 和端子尖端安装 |
| [`wireRun`](amplifier.md#走线与检查) | 圆形绝缘导线，填写局部点列 `points`、外径 `diameter`、护套材质 `jacket` 和纵纹材质 `stripe`。纯色用 `null` 作为纵纹材质 |
| [`loomWrap`](amplifier.md#走线与检查) | 包扎带，`size` 依次为内宽、沿 Y 方向的长度和内高 |
| [`catalog`](component-library.md) | `spec` 指定规格，`at` 对准面板外表面。可选 `rear` 和 `roll`。零件记录可另加 `ports` 和 `mating` |
| `quad`、`coax` | 四联壳体中心和单支同轴底面。壳体可选 `marks` 为四个互异字符。每个接点单独映射，按从前看左上、右上、左下、右下排列 |
| `rj45`、`usb_a`、`usb_c`、`hdmi` | 外壳中心。示意屏蔽壳、绝缘件和触点，触点阵列简化，不能据此判断针序或协议版本 |
| `power` | 锁紧螺母的支承面，直径 13 mm 筒身穿入机箱，正面有定位键和四个示意针脚 |
| `indicator` | 窗口中心。用 `lens` 指定 `glass`、`led`、`aqua` 或 `orange`，只表示外观 |
| `fin` | 根部中心。沿 Y 按 `length` 拉伸，截面高 8 mm，根部宽 3.78 mm，用 `repeat` 设置节距 |
| `screw` | 头部底座中心。轴 `y` 朝前或 `z` 朝上，仅示意内六角头部 |
| `casePlate`、`caseWall`、`caseRail`、`caseScrew` | 具有共同外轮廓、通孔、沉孔、盲孔和带杆螺钉的组合，按[机壳轮廓与紧固路径](enclosure.md)安排孔链 |
| [板件与封装](boards.md) | PCB、孔、隔柱、芯片、阻容、板间连接、均热板和标记，详见单独的板件说明 |

插座默认朝 −Y，`rear:true` 绕 Z 轴旋转 180°。四联座与接点须采用相同朝向和分组。细节 0 保留主要轮廓、孔位和支承面，1 增加分材质表面、舌片和标记，2 展示弹片、金属端头、锁紧环和引脚等近景细节。各级均保持实例与接口身份。精确外形和完整插合结构需由器件模型提供。

插座和指示灯可在 `shape` 内选用 `"detail":"industrial"`。精细示例中的电源座带垫圈和锁紧螺母，指示灯带护环与凸面透镜。细节 2 的网口和 USB-A 口沿带有折边。该选项与四联座的外形配置分开设置。

### 四联同轴接口

旧图源省略 `profile`，沿用原壳体及外伸圆筒。使用精细示例的水蓝色四腔护套时，在 `quad` 和四个 `coax` 的 `shape` 中同时添加 `"profile":"mini"`。护套与四个金属接点分开建件。只有各接点带 `connector` 与 `contact`。护套作为面板开孔的 `mate` 以及[板边连接](boards.md#面板到板边的连接)的 `socket`。

| 前置示例基准 | 尺寸与坐标（mm） |
| --- | --- |
| 护套 | X、Y、Z 外形分别为 28、14、18，中心 (−53, −49, 14)，前缘 Y = −56，后端 Y = −42 |
| 面板 | 饰片外表面 Y = −52，护套前伸 4 |
| 接点 | 同轴件基准 Y = −51.5，外导体前沿 Y = −54.2，距护套口退入 1.8，外径 4.6 |
| 排列 | 水平中心距 12，垂直中心距 9。上排 Z = 18.5，下排 Z = 9.5，左右两列的 X 分别为 −59 和 −47 |

外导体前沿比针尖靠外 0.18 mm。直径 0.64 mm 的实心针由底部绝缘子支承。色号 `#008996` 仅指定显示色。腔壁、锁扣窗和键肋保留在全部细节等级，数字属于展示层。每套 `mini` 必须在 `checks` 中被一条且仅一条 `quad` 记录完整覆盖。导出的接点带有 `face` 和 `housing` 供镜头定位使用。

从插入侧观察，`jack1` 到 `jack4` 依次对应左上、右上、左下、右下的 A 至 D 四个独立接点。切换为后置时应将五个实例一同绕壳体中心转向，更新各自的 `at` 与 `rear`。应同步核对开孔尺寸、板边尾部、插拔禁入区和特写目标。以上尺寸用于演示微型四联同轴座的护套、内缩外导体与中心针。配色、键位和间距均为概念设计，不能推定厂商料号、编码或配对插头的兼容性。

### 面板与印字

目录件允许只填写 `{"mate":"实例 ID"}`，加载时自动派生切口和锁紧孔。开孔绑定外壳，接点从外壳内拆分。通风槽使用 `feature: "vent"` 加 `cut` 单独开孔。[型材端板](industrial-gateway.md)使用 `feature: "reserved"` 表示预留孔，`feature: "fastener"` 表示紧固孔。两者均保留实体切口，不计入物理接口。背板的印字和刻度在 +Y 外侧，从背面可正读。坐标中心仍按全局 X 的方向在面板上定位。旧式零件继续显式定义切口。参见[面板样例](../assets/examples/io_fixture/assembly.json)。

面板可用 `returnRadius` 延续机壳俯视圆角，或用 `faceRadius` 修整前视外框，两者互斥。`seats` 定义螺钉头部的圆柱沉孔。`"printStyle":"outline"` 将相交笔画合成共面轮廓，适用于接口近景。

下例为单块前面板的形状字段。开孔坐标以面板中心为原点，矩形用 `[x,z,宽,高]`，圆形用 `[x,z,直径]`。插座独立放置。孔的 `mate` 对应装配实例。可选标记用 `[x,z,文字,高度]`，使用大写英文字母、数字、空格和 `-./`。文字长度为 1 至 64 个字符，至少含一个非空格字符，字高为 0.4 至 6 mm。默认只印文字。如需恢复旧版定位短线，可在面板形状中设置 `"ticks":true`，为每条标记增加一条 1.85 × 0.28 mm 的短线。文字与短线只出现在细节 1 和 2 的展示网格中，STEP 省略印字。所有细节级别均检查面板文字与四联座标记的字符集，并校验文字和短线的外包络是否超出面板或覆盖开孔。

```json
{
  "type":"component", "kind":"panel", "size":[160,6,20], "finish":"alloy",
  "openings":[{"mate":"lan0","cut":[-22,0,18.2,14.2]}, {"mate":"power","cut":[58,0,13.25]}],
  "legends":[[0,0,"SERVICE",2]], "printStyle":"outline"
}
```

面板自动检查开孔越界、孔间重叠、插座深度与边缘余量。目录件按实际穿板段检查矩形或圆形截面。旧式零件的矩形孔检查插座外包围盒，圆孔适用于 Y 轴圆柱和前后置电源筒身，检查直径、轴心偏差及支承面。孔间距使用外接矩形，判断偏保守。外壳开口需要使用所选器件厂家图纸复核。

## 真实模型与混合建模

使用 CadQuery 2.6.1 和 Python 3.12 的独立环境，可避免与 Blender 的 Python 依赖耦合。新[工作区](workspace.md)按以下命令安装，已有环境可跳过安装。

```bash
uv venv --python 3.12 .local/env/cad
uv pip install --python .local/env/cad/bin/python cadquery==2.6.1
```

`workspace --path cad` 返回当前 CadQuery 环境目录，兼容旧版路径。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
"$cad/bin/python" -B scripts/hardware.py build assets/examples/recorder --out .local/scratch/cad-preview --step
"$cad/bin/python" -B -m unittest discover -s tests -v
```

输入中含 STEP 时，`check`、`build` 需要 CadQuery。输入仅有参数件时，除 `--step` 外的基础流程可用系统 Python。输出 `product.step` 是分组装配交换模型，保留 JSON 和工程模型以便编辑。不要将概念交换模型交给制造。

按部件粒度准备文件。例如将散热件替换为 `{"type":"step","file":"cad/spreader.step","rotate":[0,0,90]}`，调整对应来源、版本和基准。导入器按 STEP 文件中的单位换算，保留实体相对位置。一个 STEP 内的多个实体作为一个物理实例，默认沿用指定材质。多口共壳件可通过[安装基准与子口](step-mount.md)为每个插合位置设置拾取范围。若各零件需要独立运动和展开，先从工程软件分别导出并保留共同装配基准。导入前后至少核对已知长度、前面方向和一个不对称特征。

## 空间与动作检查

[合拢态实体检查](solid-checks.md)选项 `--assembly-fit` 在 CadQuery 环境中对同组及跨组的不同实例执行实体求交。它独立于零件内部校验和以下运动检查。新建完整装配宜同时运行三项。旧版示意件维持原几何，显式求交可能暴露简化重叠。

`assembly.checks` 按声明的实例核查间距、安装基准和接触面。模型旋转或替换后复查所选区域。

```json
[
  {"type":"clearance","lower":"capTop_01","upper":"board1","min":1},
  {"type":"contact","lower":"ihs","upper":"pad"},
  {"type":"keepout","part":"quad","bounds":[[-70,-84,3],[-36,-52,25]],"obstacles":["tray","frontCover","trim","lan0"]}
]
```

前两种要求 XY 投影重叠，沿 Z 核对最小间距或相接。第三种用绝对坐标的最小、最大点声明插拔、尾部或弯折空间，列出参与核查的障碍物。没有配套图纸时只能判断模型中是否发生冲突。包围盒无法证明曲面接触、导热垫有效压缩、维护动作可行或整机无碰撞。

`keepout.part` 表示需要这块空间的实例，`obstacles` 必须列出至少一个待检查实例。面板孔位与规则中的实例名均按阵列展开后的 ID 解析，错误信息包含孔位或规则索引。精细示例中 `board0` 的内部禁入区检查 7 个接口，每个接口还有一个外部插拔区，各查 4 个邻近障碍物，共 35 个实例与禁入区配对。插拔区尺寸为演示假设。实际设计还需依据插头包络、锁止动作和线束弯曲半径更新范围。

下列规则和运动检查适用于[精细示例](../assets/examples/studio/assembly.json)。

- `{"type":"aligned","parts":["post00","spacer00"],"axes":"xy","tolerance":0.01}` 逐轴检查实例原点极差。已声明的板件接触还检查支承孔位或板间插头方向、端子数和节距。
- `{"type":"quad","part":"quad","contacts":["jack1","jack2","jack3","jack4"]}` 核对四支同轴件相对壳体的安装位置、朝向与分组。电气映射沿用接线基准。
- `edgeLink` 核对面板插座、转接件、板端接收座与 PCB 的装配关系。`thermalStack` 核对导热垫上下两侧平面是否受支撑，检查台阶、倒角与孔位。两种检查均需在图源中显式声明，见[板件与封装](boards.md)。
- 使用机壳组合件时，工具自动生成 `caseProfile` 和 `caseFastener` 检查结果。前者对照板盖与四周轮廓，后者沿螺杆路径逐层检查。精细示例共 10 条紧固路径，含 4 支顶盖螺钉、2 支前面板螺钉和 4 支均热板螺钉。
- 开启 `verticalTravel` 后，工具对不同运动组中 XY 投影重叠的包围盒检查整个进度区间。相对高度在每个动作分段是三次函数，在分段端点及一阶导数的实根处求最小净距。对通过紧固检查的跨组螺杆与盲孔，另按[分解轨迹](enclosure.md#分解轨迹)校核轴向退出。该项不检查同组内部或旋转路径，其他嵌套件的包围盒可能误报。不要为通过检查而挪动已核实的实物位置。

相机 `yaw` 与 `pitch` 分别为闭合时的水平角和仰角，`openYaw` 与 `openPitch` 为展开时的对应值，单位为弧度。`fov` 是垂直视场角，单位为度。每组用 `id`、`label`、`offset`、`interval` 定义名称、全展开时相对于闭合位置的三轴位移以及 0 到 1 内的生效区间。为上层安排较早的分离时刻，检查过程帧是否穿插。

## 交付核查

`check` 在临时目录生成并回读模型，不写项目源。`build` 会额外运行相邻硬件图校验器并将生成文件写入新目录。`--compare` 需要 `--images blender`，另存浏览器投影和 PNG，比较两端图像内实例原点及组中心。两端还各自与解析透视公式比对。`--fallback` 需要已指定静态图。视频样片通过 `--video --zip` 生成，ZIP 只含视频。所有参数可由 `python3 -B scripts/hardware.py build --help` 查看。

启用组合件并导出 STEP 时，逐件校核实体与结构网格的六个有符号坐标极值，差值应小于 0.02 mm。再次导入装配，检查实体有效性及总外廓，容许曲面离散和印字造成最多 0.1 mm 的误差。这些阈值用于捕获坐标变换错误，与制造公差无关。

完整目录中的清单会记录本地项目范围和待核事项。既有原生图可能含多页及内部信息，模型及网页也可读取部件 ID。对外提供前逐件审核。将单独导出的镜头、回归记录和其他试验文件写在交付目录以外，避免触发摘要核验。更换图纸、基准、零件、材质或动作后使用新目录生成。
