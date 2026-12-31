# 无风扇四路视觉网关的整机装配

[网关示例](../assets/examples/gateway/)把双面板样件的目录件装进一台带双板、均热板和安装耳的概念机。使用前按项目资料替换尺寸、接口和映射。图源保留 `proxy` 和两项待审状态。没有独立线表和供应商数据时，插合、针序、额定功率、加工公差和散热能力均待核实。

![前置四联相机座、双网口及两侧安装耳](../assets/previews/gateway/hero.png)

## 从信号链到实体

从 v1.5 起，[需求数量](../assets/examples/gateway/requirements.json)与[接口目录](../assets/examples/gateway/mapping.json)分别维护。网页按前后面板列出 11 个可选取端口。选择 `J2.1` 可核对双网口中的上联口及处理器到上联网络的路径。选择 `J6.1` 可转到后面板上方维护口。两只维护口未在采集主链中声明，不显示推测的接线路径。字段和覆盖规则见[接口说明](interfaces.md)。

四条相机链路接入 J1。A、B 对应第一路串行相机输出的虚拟通道 0、1，C、D 对应第二路的 0、1。每个接点在网页中可单独选取。四路共用一处面板开口、一个转接件和一个板边座。相机口的水蓝色用于区分外形，不能据此确定供应商或机械键位。

处理器连接本地存储、外部显示器和网络交换机。双网口分别连向上联和本地网络。架构简图只表达采集、录像、显示与网络主链。供电和维护接口保留为装配对象。监视器及网络对端不属于箱内装配。转接件用于检查机械跨度，不表达引脚和走线。

| 安装面 | 目录规格 | X 中心 / mm | 连接位置 |
| --- | --- | ---: | --- |
| 前 | `mini_quad_z` | −57 | 相机 A 至 D |
| 前 | `rj45_dual` | −21 | 两个网络口 |
| 前 | `usb_c_24` | 9 | 维护 |
| 前 | `hdmi_a` | 32 | 显示输出 |
| 前 | `terminal_2` | 58 | 直流输入 |
| 后 | `usb_a_stack` | −34 | 上下两个维护口 |

## 基准与装配顺序

基准为底板下表面 Z = 0，正面朝 −Y。机壳主体宽 168、深 116，加左右安装耳后总宽 204。鳍顶距安装面 50。尺寸以毫米计。前后面板基准为 Y = ±58，插座和配对插头的外伸空间另计。

![从底壳到散热上盖的五个运动组](../assets/previews/gateway/exploded.png)

| 部分 | 装配关系 | 核查方法 |
| --- | --- | --- |
| 底壳与接口 | 两只[双槽安装耳](machining.md)按底板一体延伸设计，用分立几何表达，四个安装槽贯通。面板和六个转接件跟随底壳 | 安装耳内侧贴合、底面齐平。凹槽边距和面板开孔按零件模型复核 |
| 采集板 | 板前后沿为 Y = −37、+39。六个接收座焊接面在 Z = 12.6 | `edgeLink` 检查前后方向、板边端面和接触区域。双网口允许跨插芯隔缝 |
| 计算板 | 上下板由四根支柱支承，板间座相对装配 | 核对孔轴、接触面和运动组。板上螺钉仅作外观示意 |
| 导热层 | 芯片顶盖、下垫、均热板、上垫与机盖的四个接触面依次位于 Z = 30.2、31.4、34.4、37 | `thermalStack` 核对名义接触面积和高度，实际压缩量须以材料数据验证 |
| 上盖 | Z = 41 的上表面承托两列各 11 片圆肩散热鳍片和中间铭牌。鳍片节距 5.9 | 核对支承面、孔口遮挡、相邻零件和分组。鳍片与盖板按一体成形表达 |

十条带孔轴检查的紧固路径包括四条机盖、四条均热板和两条前面板螺钉路径。分解图按组展示装配关系，轴向抽离检查只覆盖声明的行程。组内螺钉跟随所属分组，实际拆机需先解锁并移除相应紧固件。

## 新项目选项

在 `assembly.json` 顶层添加下列配置。两块基准板都必须为 `casePlate`。分别使用 `bottom` 和 `top` 面。

```json
{
  "installation": {"base": "tray", "cover": "lid", "boardLinks": true}
}
```

- `boardLinks` 为可选布尔值。开启后，每件标为 `termination: "board"` 的目录总成都需要一条板边连接。一个总成内的多个独立接点不重复计数。线束件和纯机械件遵循各自的安装要求。
- `mountWing` 归底板组，`coolingRib` 与 `identityPlate` 归机盖组。检查外伸方向、支承面、顶盖通孔和相邻包围盒。靠近圆角时采用保守边距，异形避让需结合实体复核。
- [板件规则](boards.md)中的 `edgeAdapter.joint` 选 `flush` 时，斜接件两端与端座平齐。`pcb` 和 `spreader` 选 `matchedDrills: true` 时，孔壁和内衬采用同一截面。省略这些选项保留原有外形。
- 下例给出铭牌的 `shape`。局部原点为底面中心，长边沿 Y，印字和装饰线仅进入显示模型。`finish` 对应装配材质表的深色涂层。

```json
{
  "type": "component", "kind": "identityPlate",
  "size": [22, 98, 2.2], "text": "V I S I O N   /   0 4",
  "height": 5, "finish": "enamel"
}
```

![四腔连接器的编码护套、内退金属套与针芯](../assets/previews/gateway/macro.png)

## 复现与审查

使用具备 CadQuery 的本地解释器，网页和静帧按[离线查看器](viewer.md)与[渲染环境](blender.md)准备。每次构建使用新目录。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
"$cad/bin/python" -B scripts/hardware.py check assets/examples/gateway \
  --strict --interference --assembly-fit
"$cad/bin/python" -B scripts/hardware.py build assets/examples/gateway \
  --out .local/projects/gateway/final --strict --step --interference --assembly-fit \
  --images blender --width 1600 --height 1200 --samples 32 \
  --viewer --compare --fallback
node viewer/check.mjs --input .local/projects/gateway/final/viewer.html --fallback
python3 -B scripts/hardware.py audit .local/projects/gateway/final --project assets/examples/gateway --strict
python3 -B scripts/quality.py .local/projects/gateway/final
python3 -B scripts/hardware.py build assets/examples/gateway \
  --out .local/projects/gateway/video --strict --width 1440 --height 900 \
  --video --seconds 8 --fps 24 --zip
python3 -B scripts/quality.py .local/projects/gateway/video
python3 -B scripts/hardware.py package .local/projects/gateway/final --strict --project assets/examples/gateway \
  --video-from .local/projects/gateway/video --out .local/projects/gateway/review.zip
```

分开输出静帧和视频时，核对两份 `product.glb`、`scene.json` 和 `system.drawio` 的摘要。对外分享带静态回退的单文件网页时选第一份构建的 `viewer.html`。生产图纸、原始资料、装配清单和未授权的中间文件留在本地。

[闭合实体求交](solid-checks.md)与接口内部求交分别出报告。前者检查不同装配实例，后者检查目录件、启用了匹配孔壁的板件和齐平转接件。合拢时无交叠仍需独立核对配对件、装配公差、紧固预载、线束弯折和导热测试。
