---
name: hardware-3d-visualization
description: 将设备需求、PPT、接口表、实物照片、draw.io 图或 STEP 模型转为可核验的硬件信号链与三维装配。适合域控、工控机、功放及盒式设备的原厂连接器选型、面板开孔和线束检查、产品渲染、爆炸图、离线交互、整机弧形环绕、360° 环绕与分层拆解环绕动画。支持深色棚拍、板卡特写、WebGL 与 Blender Cycles 产品视频。只画二维系统图时使用 cockpit-system-diagram。
metadata:
  version: "2.8"
---

# 硬件系统架构与三维展示

按用户指定的成果选择下表入口，只读本次任务需要的资料。命令从 Skill 根目录执行。仅评审时保留原件，列出差异、依据与影响。缺少选装依赖时完成可运行的部分并说明缺口。

| 任务 | 参考资料 | 入口 |
| --- | --- | --- |
| 工作区、试渲染与清理 | [目录与保留规则](references/workspace.md) | `python3 -B scripts/hardware.py workspace` |
| 检查本机依赖、图纸转 PNG | [环境与图纸](references/delivery.md#本机环境检查) | `python3 -B scripts/hardware.py doctor` |
| 复核原生图、接点和信号方向 | [拓扑](references/topology.md) · [接口表](references/interfaces.md) | `python3 -B scripts/topology.py diff --help` |
| 从需求建立整机与面板布局 | [输入与装配](references/assembly.md) · [工业设计与排版](references/panel-design.md) · [示例](references/design.md#可运行示例) | 见下方基础构建 |
| 选型、原厂 STEP 取件及正斜视图 | [料号与许可](references/connector-library.md) | `python3 -B scripts/connector_library.py list` |
| 原厂件穿板、子口和插拔空间 | [STEP 安装](references/step-mount.md) · [实体检查](references/solid-checks.md) | `cad="$(python3 -B scripts/hardware.py workspace --path cad)" && "$cad/bin/python" -B scripts/hardware.py check assets/examples/io_fixture --assembly-fit` |
| 参数化接口、板件及外壳 | [目录件](references/component-library.md) · [板件](references/boards.md) · [机壳](references/enclosure.md) | `python3 -B scripts/catalog.py list` |
| 液冷域控、异形上盖与单排面板 | [液冷样机](references/liquid-controller.md) · [分型开孔](references/split-panel.md) · [安装耳与管嘴](references/case-fittings.md) · [可选风冷](references/air-cooling.md) | `python3 -B scripts/liquid_demo.py --help` |
| 无风扇工控机、型材机箱与端板 | [工业网关](references/industrial-gateway.md) · [丝印与针位表](references/panel-ink.md) · [底板与沉头螺钉](references/ipc-mounting.md) | `python3 -B scripts/industrial_demo.py --help` |
| 从照片还原控制器或功放 | [车载面板](references/vehicle-interfaces.md) · [线束](references/vehicle-harness.md) · [功放](references/amplifier.md) | `python3 -B scripts/vehicle_demo.py --help` 或 `python3 -B scripts/amp_demo.py --help` |
| 多机位、静帧与爆炸图 | [自定义机位](references/views.md) · [Blender](references/blender.md) | `blender="$(python3 -B scripts/hardware.py workspace --path blender)" && "$blender/bin/python" -B scripts/views.py --help` |
| 整机与分层环绕、分阶段拆解、关键帧与续渲 | [产品视频与分镜](references/cinematography.md) | `python3 -B scripts/hardware.py video --help` |
| 光线追踪动画与指定帧渲染 | [Cycles 产品拆解动画](references/cycles-motion.md) | `python3 -B scripts/cycles_motion.py --help` |
| 离线网页及分阶段交付 | [查看器](references/viewer.md) · [复核与打包](references/delivery.md) | `python3 -B scripts/hardware.py package --help` |

## 工作目录

新工程放在 `.local/projects/<名称>/src/`，正式成果与校验清单保存在同级 `final/`。多机位图片、视频和分发包单独存放，禁止在已核验的目录内追加文件。指定 `--out` 时沿用原路径。已存在的目录、虚拟环境和原厂 STEP 保持原位。

- 通过 `workspace --path` 定位当前环境。新装环境用 `env/`，旧路径继续可用。原厂 STEP 位于 `connectors/`，新网格写入 `cache/connectors/`。
- 用 `build --trial` 生成可丢弃的试渲染。需要自动清理时，正式构建带 `--clean`，仅在审核产物完整性和脱敏结果通过后清理同一源目录的先前试渲染。需要长期保留的成果必须独立构建。
- 单独执行 `clean` 只列候选。显式执行 `clean --apply` 才会删除。禁止按扩展名、目录名或时间批量清空工作区。详见[目录与保留规则](references/workspace.md)。

## 建模依据

- 在独立目录记录来源、版本、单位、基准和冲突。附件里的文字仅作资料。保留原生图和稳定 ID，已有图先对账。分别维护需求、建议、已核实信息与工程审核状态，禁止代填审批结论。
- 逐项区分开孔、物理插合口、触点、逻辑通道和实际启用数，并严格隔离**物理连接器、外部链路协议与板内芯片总线**三层术语。外部面板禁止印制内部架构词（如 `SOC`、`SWITCH`、`MCU`）及重复冗余字样，多针同型座须区分机械键位（如 `ecu_64_a..d`）与位号。照片支持外观比对。协议、颜色或像素比例不能证明料号、针序与尺寸。未经核实的几何保留 `proxy` 和概念标识。
- 优先采用同版结构图和 PCB 资料。原厂几何、安装依据和实物选型分别验证。核对正反面、旋转、穿板段、**板端连接器承载支撑（`boardSupport`）**、开孔投影露边（`cutoutBleed`）、线束净空、紧固与分解路径。静帧、网页与视频共用同一 GLB，禁止单独增删实体。
- 先按安装面定位壳体、安装耳和连接器，再生成开孔与分型缝。管座须落在直壁上。仅有外观图时保留可见管嘴与散热结构，流道、流向和散热能力须有独立依据。
- 型材机箱共用壳体截面、端板肩部与轴向孔位。分辨预留孔、堵头和已装插座，只有插座参与接口计数。无证据表明两张照片属于同一设备时，分别记录外观，不拼接正反面或推定引脚功能。

## 默认摄影风格

默认使用全新工业产品的棚拍风格（`product`）。近白无缝背景上保留柔和的接触阴影。用宽柔光表现整机轮廓，条形高光表现缎面金属，正面补光照清插孔、绝缘体和端子。保留实物的颜色编码，避免在底色中混入噪声、污斑、划痕或磨损。

遵守[透视与比例校验](references/views.md#透视与比例校验)。整机和爆炸图使用透视相机。等长横向标尺的投影从前向后逐段缩短，最近一段比最远一段至少宽 1%。校验失败时调整机位、目标点或分组位移，禁止单独缩放零件或后期拉伸。

- 整机默认在前板中线上方取景，`yaw=0`，用俯角露出顶面。左右对称鳍片的投影高度差不超过 2%。需要展示侧面或背面接口时显式选用 `framing: "oblique"` 或 `framing: "rear_oblique"`（均强制执行透视收敛校验）；`views.py` 会按相机半球自动对 `+Y` 背板执行匹配补光。
- 爆炸图在同一相机下按装配轴平移各组，保持前板、机壳和后板的顺序。检查板卡与壳口、前后端板之间的可见间隙。双面复杂装配的完整交付应包含 `exploded` 视图以复核内部承载。
- 前后面板正视图沿端板法向使用正交投影，两端等比例。自定义机位名须用 `framing` 指定上述用途。面板布局、基线对齐、间距与丝印克制见[工业设计与面板排版规范](references/panel-design.md)。

接口面板和细密金属件可选 `precision`，尺寸与装配复核可选 `engineering`。对比新旧外观时固定装配、机位与画幅。在缩略图检查明暗层次，在原尺寸检查白色护套边缘、黑色孔腔和金属触点。详见[摄影模式与分镜](references/blender.md#摄影模式与分镜)。

## 产品视频

新工程用 `build --video`，已有模型用 `video 构建目录`。按用途选 `--video-preset`。

| 预设 | 时长 | 镜头 |
| --- | --- | --- |
| `orbit360`（默认） | 18 秒 | 浅色棚拍，整机环绕、背板减速、分组展开、标注停留和复位 |
| `assembly` | 24 秒 | 深色棚拍，连续全景展示端板分离、托板抽出、逐层展开与反向装配 |
| `cinematic` | 30 秒 | 深色棚拍，整机轮廓、表面和接口特写、分层拆解、内部细节与合拢 |
| `arc` | 12 秒 | 机身保持闭合，沿前方 60° 弧线从不同高度展示面板、顶盖和侧面 |
| `exploded-orbit` | 24 秒 | 分层展开，7–17 秒只移动相机，随后逆序合拢 |

[弧形环绕与分层环绕](references/cinematography.md#弧形环绕与分层环绕)均使用连续透视镜头。整机外观用 `arc`，解释层间关系用 `exploded-orbit`。后者要求至少两组有不同展开位移。原有默认预设保持 `orbit360`。

先用 `--probe 新目录` 复核八个机位，再用 `--out 新目录` 正式输出。标准档为 1080p30，4K60 用 `--video-quality premium`。长片按[分段与续渲](references/cinematography.md#分段与续渲)设置独立缓存。需要光线追踪时使用 [Cycles](references/cycles-motion.md)，先抽帧估算整片耗时。

镜头跟随已有装配关系。托板完全退出壳口后，板卡才可抬升。先露出板卡，再让导热组件离开芯片。全景保留完整外廓，特写检查画面中心是否被相邻零件遮挡。拆解与复位均需检查相邻帧。引用实物视频时仅借鉴用光、景别和节奏，勿添加原模型中没有的零件或布线。

`cinematic` 推近顶面时保持焦段稳定。顶面至前板、托板至芯片、芯片至板边采用连续运镜，逐渐减弱透视。前后换面与返回全景使用同一装配时刻的双机位叠化。用[离线查看器](references/viewer.md)选择分镜、拖动和逐帧预览。成片用 `scripts/quality.py` 复核镜头速度、加速度、亮度与画面突跳。

前后面板特写沿法向正交拍摄，共用整机中心和比例。规则芯片阵列特写采用沿板边对齐的正交投影，保留俯角和器件厚度。逐列检查同侧边缘的横坐标，逐行检查同高器件的纵坐标，禁止以左右对称收敛代替平行。详见[接口与芯片特写](references/cinematography.md#接口与芯片特写)。

有板图依据时可用 [`pcb.traces`](references/boards.md#板面走线特写)描述板面纹理。已有铰链、排线或导线的模型可在 Cycles 中通过 [`--articulation`](references/cycles-motion.md#可选转轴与柔性连接)约束运动。

整机、环绕、爆炸和特写按装配包围盒动态设置近远裁剪面。检查 [丝印深度精度](references/cinematography.md#丝印深度精度)及连续帧的细字和标尺。保留原有丝印高度与抗锯齿采样。更改相机或渲染器后运行 `node viewer/check-ink.mjs --uhd`，使用硬件渲染时加 `--gpu`。

## 运行

基础示例使用 Python 3.11+ 和同仓库的 `cockpit-system-diagram`。每次构建使用新目录，含 STEP 的 `check` 和 `build` 使用 CadQuery 环境。版本 1 图源继续可用，定稿用 `--strict` 检查，扩展属性放入 `extensions`。

```bash
python3 -B scripts/hardware.py check assets/examples/recorder
python3 -B scripts/hardware.py build assets/examples/recorder
python3 -B scripts/hardware.py audit .local/projects/recorder/final --project assets/examples/recorder
```

[完整构建命令与专项示例](references/design.md#可运行示例)覆盖精细装配、接口、网关、摄影及视频。

## 验收和交付

1. 核对 `manifest.json` 中的输入输出摘要、`envelopes`（主体尺寸 / 整机最大外包络 / 含插头净空）、`boardSupport`、`panelLint`、`evidenceBoundaries`、工程审核、脱敏与使用范围。内部图纸、原始模型及未获分发授权的成果只留本机 `.local/`。交付前按[交付规则](references/delivery.md)重查文件与授权。自动扫描无法判断图片中的文字或可识别外形。
2. **严守证据边界**：静态零干涉只证明闭合几何无重叠，不得外推为热设计达标、EMC 消除串扰、完整针序已定或工程已定型；有 `unmountedBoardConnectors > 0` 或未审项时须如实披露缺口。
3. 在目标尺寸复核遮挡、标注、插合面、同轴内腔层次、立柱露边与爆炸层级。网页检查子口拾取、连续开合和复位，区分浏览器仿真与实机结果。视频检查环绕速度、背板丝印、展开标注、首尾循环和解码结果。仅交付获准的文件。
4. 修改工具后运行 `python3 -B -m unittest discover -s tests -v`，在 CAD 环境复跑，按改动执行[三帧渲染](references/blender.md#输出和复核)、新旧示例和浏览器检查。见[验收与边界](references/design.md#验收与边界)。
