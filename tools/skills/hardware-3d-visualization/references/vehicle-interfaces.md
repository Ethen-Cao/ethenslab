# 车载控制器接口建模与审阅

面板方向统一为观察者面对设备插接面，X 向右，Z 向上，Y 向机内。上排左端为混合线束座，右端为棕色四联座。下排左端为共壳双联座，右端为黑色内退式扁口。俯拍、翻面、倒置的照片先用这几处特征对齐。单独的板卡照片还要核对板边与卡扣朝向。

![双排车载接口面板，上排六组，下排八组](../assets/previews/vehicle-front.png)

## 实物特征与目录件

| 示例位置 | 规格 ID | 面向插口观察的结构 |
| --- | --- | --- |
| P1 | `ecu_12_mixed` | 横向宽壳体。四片扁端子与两排各四根细针分区布置 |
| P2 | `ecu_40_dual` | 长条双排座。两排各 20 针，上沿有成组窗口 |
| P3、P4 | `auto_usb_black`、`auto_usb_gray` | 黑色和灰色方口、外部金属屏蔽壳、内侧导向结构与四根针 |
| P5 | `usb_c_24` | 复用现有低矮 Type-C 外形件，金属口紧贴面板 |
| P6 | `vehicle_quad_brown` | 棕色共腔四联座 |
| M1 | `vehicle_pair_dual` | 共用黑色护套和顶部锁止窗，两只圆角矩形屏蔽口各含两针 |
| M2、M3、M4 | `vehicle_quad_berry`、`vehicle_quad_black`、`vehicle_quad_blue` | 紫红、黑、蓝三款，金属外导体呈 2 × 2 排列 |
| M5、M8 | `auto_recess_white`、`auto_recess_black` | 白色或黑色矩形护套，扁圆金属插口退入壳内，保留侧壁与底部导轨 |
| M6、M7 | `vehicle_quad_white`、`vehicle_quad_green` | 象牙白、绿色两款共腔四联座 |

规格名、针数、间距及配色描述示例模型。照片可用于核对开口形状、接头数量和相对位置。供应商、键码、引脚定义、线序、对端及协议需要配套图纸或接线表。原始照片、标签、条码和内部料号留在获准的本地目录。

### 按照片选择几何

`ecu_12_stacked` 的上排为八根细针，下排为四片扁端子。与原有左右分区的 `ecu_12_mixed` 具有相同的安装包络。灰色四针座 `shielded_keyed_gray` 带阶梯形导向槽，左右内侧的导向筋高度不同。两款均为外观代理件，未定义专用线束。原样机的默认件与已有插头保持不变。

`keyed_8_blue`、`keyed_8_black` 和 `keyed_8_berry` 为三款独立的带键护套座。面对插合口时，蓝、黑、莓红三款的底部防错筋分别偏左、居中、偏右。每座外形宽 16、高 18 mm，面板开孔 16.4 × 18.4 mm，外伸 6 mm，内深 9 mm。两排各四根金属端子，针尖距口沿 2.5 mm。颜色与键位仅用于概念件示意，不对应厂商编码、协议或针脚功能。

用厂商文件替换示意件时保留壳体 ID 和端口 ID，重新核对插合面、定位脚与孔边。一个共壳双口只引入一个实体实例。通过 [STEP 安装与子口](step-mount.md) 中的 `mountSpec` 与 `ports[].pick` 维护开孔和两处选择区域。四联件可用穿板截面外扩的凸多边形孔保留斜肩。外扩量、配色和旋转角仍需对照结构图及防错键位确认。

### 共腔、分口与面板孔

旧版 `mini_quad_z` 有四个分隔腔。六款 `vehicle_quad_*` 在一个共用插腔内布置四套薄壁外导体、绝缘环和内退中心针，外壳含顶部锁止窗、斜肩与侧壁导向筋。零件库采用六套示意筋位。颜色和筋位的对应关系仅在示例内有效。

![共壳双联屏蔽座、紫红色、黑色和蓝色共腔四联同轴座](../assets/previews/vehicle-coax.png)

[规格表](../assets/catalog/vehicle_io.json)中的 `cutout` 是开孔外接尺寸。[轮廓生成器](../scripts/components/vehicle_io.py)按同一基准生成插座和面板的异形轮廓。面板用 `{"mate":"M2"}` 引用壳体，禁止另填内部字段 `_contour`。翻转或旋转后，孔和接点一同变换。`minEdge` 取穿板截面采样点到孔轮廓的最小有符号距离。凹形边界、插头壳与相邻零件的实际交叠另用 `--assembly-fit` 检查。

每组插座占用一个主孔。六组四联、一个双联和七个单口合计 14 个主孔、33 个可选插合位置。四联子口按左上、右上、左下、右下编号，双联按左、右编号。插头以子口 ID 对齐。P1 和 P2 各作为一个整体插头选取。示例的 `mapping.channels` 为空，`enabled` 为 0。

## 生成审阅图

在 Skill 根目录运行。各命令写入新目录。创建项目和构建 GLB 只需标准库。静帧示例使用装有 bpy 的 [Blender Python 环境](blender.md)。[双板机壳](vehicle-case.md)与[线束](vehicle-harness.md)可以独立复用。

```bash
blender="$(python3 -B scripts/hardware.py workspace --path blender)"
python3 -B scripts/vehicle_demo.py .local/projects/cockpit/src
python3 -B scripts/hardware.py build .local/projects/cockpit/src --out .local/projects/cockpit/final --strict
"$blender/bin/python" -B scripts/vehicle_views.py --input .local/projects/cockpit/final \
  --out .local/projects/cockpit/images --width 2304 --samples 24

python3 -B scripts/vehicle_demo.py .local/projects/cockpit/lower/src \
  --plug M1_1 M2_2 M3_1 M3_3 M3_4 M4_3 --long-leads
python3 -B scripts/hardware.py build .local/projects/cockpit/lower/src --out .local/projects/cockpit/lower/final --strict
"$blender/bin/python" -B scripts/vehicle_views.py --input .local/projects/cockpit/lower/final \
  --out .local/projects/cockpit/lower/images --views mating --width 2304 --samples 24

python3 -B scripts/vehicle_demo.py .local/projects/cockpit/wired/src --plug M1_1 M2_2 M4_3 P1 P2 M8 --long-leads
python3 -B scripts/hardware.py build .local/projects/cockpit/wired/src --out .local/projects/cockpit/wired/final --strict
"$blender/bin/python" -B scripts/vehicle_views.py --input .local/projects/cockpit/wired/final \
  --out .local/projects/cockpit/wired/images --views harness --width 2304 --samples 24
```

| 镜头 | 核对重点 |
| --- | --- |
| `front` | 上下两排顺序、开孔朝向、颜色与接口高度 |
| `coax`、`detail` | 共用插腔、双联屏蔽口、金属薄壁、针芯内退量和侧壁筋 |
| `headers`、`service` | 宽座端子排列、方口屏蔽壳、低矮扁口和深护套的区别 |
| `mating`、`harness` | 下排局部插合、上排成束引线。分别拍摄以免宽线束遮住同轴端子 |
| `case` | 安装耳、壳体分界、盖板筋位和两只保护帽 |

这些镜头对准[示例](../scripts/vehicle_demo.py)中的固定坐标。移动插座后同步调整 [VIEWS](../scripts/vehicle_views.py) 的中心与视野宽度。渲染前先校验构建清单。视图目录独立于构建目录，含 PNG 和 `views.json`。其中记录 GLB、场景与各 PNG 的摘要、取景参数和采样数。只调整观察方向和照明，所有实体来自同一状态的 GLB。

## 装配核验

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
"$cad/bin/python" -B scripts/hardware.py check .local/projects/cockpit/wired/src --strict --interference --assembly-fit
"$cad/bin/python" -B scripts/hardware.py build .local/projects/cockpit/src --out .local/scratch/cockpit-assembly \
  --strict --interference --assembly-fit --viewer --images blender --width 1920 --height 1440 --samples 18
python3 -B scripts/hardware.py audit .local/scratch/cockpit-assembly --project .local/projects/cockpit/src --strict
python3 -B scripts/quality.py .local/scratch/cockpit-assembly
```

用空座项目核对垂直分解行程，用带线项目检查当前姿态的实体交叠。带线分解先向外拔出线端件，再分离各组。多轴运动、锁止弹性、触点接触、线缆最小弯曲半径和实际冷却回路均需单独验证。输出保留概念标识。
