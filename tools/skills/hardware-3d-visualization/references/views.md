# 声明式审阅机位

`presentation.json` 中的 `views` 随项目进入 `scene.json`。构建后可重复拍摄，所有视图共用已核验的 `product.glb`。此入口用于带有 `CONCEPT` 标识的概念评审图，正式装配静帧使用 [Blender 静帧流程](blender.md)。

```json
{
  "views": [
    {"id":"front","center":[0,0,28],"width":277,"aspect":3.08,
     "yaw":0,"pitch":1.2,"distance":6.5,"lighting":"studio"},
    {"id":"detail","center":[-47,-6,12.9],"width":44,"aspect":1.72,
     "yaw":-21,"pitch":12,"distance":2.3,"lighting":"macro","mark":"right"}
  ]
}
```

上例仅列新增字段。机位的 `center` 为装配坐标中的对焦点，单位为 mm。零角度从 −Y 看向 +Y，+Z 向上。方位角 `yaw` 正值向 +X 偏移，仰角 `pitch` 正值抬高相机，单位为度。`width` 为对焦平面水平视野宽度，单位为 mm。`distance` 为相机到对焦点的距离与视野宽度之比。`aspect` 为画面宽高比。命令行的 `--width` 指输出像素数。

可声明 1 到 32 个机位。`id` 使用小写英文字母开头的短名，可含小写英文字母、数字、下划线和连字符，最多 24 个字符。渲染前校验所有字段，具体范围见 [机位校验](../scripts/view_config.py)。可选字段如下。

| 字段 | 用途 |
| --- | --- |
| `lighting` | 整体布光 `studio` 或局部布光 `macro` |
| `exposure` | 曝光补偿，默认 −0.58。机位上显式设置的值优先 |
| `fill` | 面板及孔腔补光系数，默认 1 |
| `lightBounds` | 两个三维坐标指定布光与地台的最小、最大边界，单位为 mm。长线束伸出画面时可固定布光范围 |
| `paper` | 地台表面的线性 RGB 三元组，取值 0 到 1。棚拍模式单独提亮远处背景，保留底座接触阴影 |
| `mark` | 角标位置或大小，支持 `left`、`right`、`center`、`compact` |

```sh
.local/blender/bin/python -B scripts/views.py --input BUILD --out NEW --views front detail --width 2160 --samples 24
```

省略 `--views` 渲染全部机位。目录必须是构建目录外的新路径。脚本校验构建清单，在隔离环境中渲染，再次核对输入摘要，检查 PNG 与 `views.json`，全部通过后移入目标目录。图片和清单的扫描无法替代图中文字、实物标识和授权范围的人审。详见 [交付约束](delivery.md)。

旧版样机入口 `scripts/vehicle_views.py` 保留座舱和功放专用的线束、探针及遮挡检查，分别加载 [座舱机位](../assets/views/vehicle.json) 与 [功放机位](../assets/views/amplifier.json)。使用此入口时按样机预设取景。使用 `scripts/views.py` 时仅读取项目机位，需另行确认目标在所选装配状态下可见。
