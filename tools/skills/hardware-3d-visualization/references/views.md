# 声明式审阅机位

`presentation.json` 中的 `views` 随项目进入 `scene.json`。构建后可重复拍摄，所有视图共用已核验的 `product.glb`。此入口用于带有 `CONCEPT` 标识的概念评审图，正式装配静帧使用 [Blender 静帧流程](blender.md)。

```json
{
  "views": [
    {"id":"front","center":[0,0,28],"width":277,"aspect":3.08,
     "yaw":0,"pitch":0,"distance":6.5,"projection":"orthographic"},
    {"id":"detail","center":[-47,-6,12.9],"width":44,"aspect":1.72,
     "yaw":-21,"pitch":12,"distance":2.3,"lighting":"macro","mark":"right"}
  ]
}
```

上例仅列新增字段。机位的 `center` 为装配坐标中的对焦点，单位为 mm。零角度从 −Y 看向 +Y，+Z 向上。方位角 `yaw` 正值向 +X 偏移，仰角 `pitch` 正值抬高相机，单位为度。`width` 为对焦平面水平视野宽度，单位为 mm。`distance` 为相机到对焦点的距离与视野宽度之比。`aspect` 为画面宽高比。命令行的 `--width` 指输出像素数。

可声明 1 到 32 个机位。`id` 使用小写英文字母开头的短名，可含小写英文字母、数字、下划线和连字符，最多 24 个字符。渲染前校验所有字段，具体范围见 [机位校验](../scripts/view_config.py)。可选字段如下。

| 字段 | 用途 |
| --- | --- |
| `framing` | 取景用途。可选 `assembly`、`oblique`、`rear_oblique`、`exploded`、`front`、`rear`。标准名称（含 `rear_quarter` 映射为 `rear_oblique`）自动匹配，其他整机、斜视、爆炸和端板机位须显式指定 |
| `projection` | 默认 `perspective` 透视投影。端板正视图指定 `orthographic` 正交投影，宽度按 `width` 确定，相机距离不改变成像比例 |
| `lighting` | 整体布光 `studio` 或局部布光 `macro` |
| `exposure` | 曝光补偿，默认 −0.58。机位上显式设置的值优先 |
| `fill` | 面板及孔腔补光系数，默认 1 |
| `lightBounds` | 两个三维坐标指定布光与地台的最小、最大边界，单位为 mm。长线束伸出画面时可固定布光范围 |
| `paper` | 地台表面的线性 RGB 三元组，取值 0 到 1。棚拍模式单独提亮远处背景，保留底座接触阴影 |
| `mark` | 角标位置或大小，支持 `left`、`right`、`center`、`compact` |

```sh
blender="$(python3 -B scripts/hardware.py workspace --path blender)"
"$blender/bin/python" -B scripts/views.py --input BUILD --out NEW --views front detail --width 2160 --samples 24
```

省略 `--views` 渲染全部机位。目录必须是构建目录外的新路径。脚本校验构建清单，在隔离环境中渲染，再次核对输入摘要，检查 PNG 与 `views.json`，全部通过后移入目标目录。图片和清单的扫描无法替代图中文字、实物标识和授权范围的人审。详见 [交付约束](delivery.md)。

旧版样机入口 `scripts/vehicle_views.py` 保留座舱和功放专用的线束、探针及遮挡检查，分别加载 [座舱机位](../assets/views/vehicle.json) 与 [功放机位](../assets/views/amplifier.json)。使用此入口时按样机预设取景。使用 `scripts/views.py` 时仅读取项目机位，需另行确认目标在所选装配状态下可见。

## 透视与比例校验

装配坐标以 −Y 为前，+Y 为后。整机和爆炸图共用模型的毫米尺度，每张图只用一台产品相机。相机从前上方观察，优先调俯角，再调距离与目标点。过大的水平偏角会使同一排鳍片一端显得更高，也可能让近端横向跨度变窄。

| 机位 ID | 投影与装配状态 | 判定 |
| --- | --- | --- |
| `assembly`、`hero` | 透视，合拢。目标点对准前板中线，`yaw=0` | 前宽后窄。近端左右等高线段的投影差除以较短一侧的高度，结果 ≤ 2% |
| `oblique` | 透视，合拢。支持从 −Y 或 +Y 侧斜视，同时展示端板与侧面/顶面。整机 ID 可显式指定此模式 | 按相机所在半球排定近远基准面，检查近远逐段收敛（≥ 1%）并校验水平方向不翻转 |
| `rear_oblique`、`rear_quarter` | 透视，合拢。从 +Y 侧斜视背板、散热鳍片与外伸接口（`views.py` 自动将棚拍灯光转向 +Y 半球） | 强制要求相机位于 +Y 侧，以 +Y 为近端、−Y 为远端检查透视收敛（≥ 1%），建议作为双面设备的标准交付视角 |
| `exploded` | 透视，按各组 `offset` 全展开，至少两组有相对位移 | 近端至远端逐段收敛。端板沿 Y 轴分离时同时检查壳口和端板 |
| `front`、`panel`、`rear` | 正交，合拢。前视 `yaw=0`，后视 `yaw=180`，均取 `pitch=0` | 光轴垂直端板，前后等长标尺投影差 ≤ 0.01%。两张图需要同一比例时保持相同的 `width` 和输出像素宽度 |

其他名称通过 `framing` 指定用途，例如 `{"id":"teardown","framing":"exploded"}` 表示展开取景。未指定用途的非标准名称按局部特写处理，不检查整机比例。既有斜视整机图需显式声明 `oblique`。标准构建的闭合机位由 `presentation.camera.framing` 选择 `assembly`（默认）或 `oblique`，其角度单位见[装配说明](assembly.md)。

### 测量与复核

1. [渲染脚本](../scripts/blender_render.py)读取最终产品相机和各组世界变换。组变换只允许声明的平移，标尺端点必须在相机深度范围内。
2. 具备一条 `extrudedCase` 规则时，使用两侧最外鳍片的中心线测量高度。把鳍顶之间的等长横线放在型材前后端，展开时延伸到前后端板的外表面深度。其余模型和旧版构建在包围盒体积最大的组上设置虚拟标尺，宽度取组宽的 80%，高度取顶部 15%，展开时纳入沿 Y 轴移出的最外端。各深度的标尺保持相同的 X 范围和 Z 高度，避免不同零件尺寸干扰判断。
3. [校验脚本](../scripts/camera_check.py)比较屏幕线段长度和水平跨度，两者都须逐段递减，近端与远端之比均 ≥ 1.01。1% 和 2% 是本 Skill 的出图阈值。校验失败时停止出图，调整机位后重新渲染。
4. 在 `views.json` 的 `views.<id>.projectionCheck` 或 `rendered.json` 的 `hero.projectionCheck`、`exploded.projectionCheck` 复核测量结果。`reference` 为 `fins` 或 `bounds`，`planesYmm` 列出测量平面，`spanPx`、`horizontalPx` 和 `leftRightPx` 分别记录投影长度、水平跨度和左右高度。最后复核缩略图与原图中的遮挡、层间间隙和轮廓。标尺无法判断局部遮挡。
