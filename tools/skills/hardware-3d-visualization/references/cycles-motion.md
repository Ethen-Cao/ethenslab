# Cycles 产品环绕与拆解动画

[`scripts/cycles_motion.py`](../scripts/cycles_motion.py) 从已核验的构建目录读取整机 GLB、场景清单和工程审核状态。与 [WebGL 视频](cinematography.md) 共用[分镜脚本](../viewer/story.mjs)。同一模型、画幅、帧率、时长和预设对应相同的相机轨迹、投影方式、分组位移和转场权重。光照、阴影和材质反射由各自的渲染器计算，成片像素会有差异。

## 抽帧和成片

需要 [Blender 的 bpy 环境](blender.md#环境和命令) 和 Node.js。叠化帧的合成与视频编码需要 FFmpeg，成片核验需要 ffprobe。以下命令从 Skill 根目录执行，各次输出使用新目录。

```bash
python3 -B scripts/hardware.py build assets/examples/recorder --strict --out .local/scratch/rec-model

blender="$(python3 -B scripts/hardware.py workspace --path blender)"
"$blender/bin/python" -B scripts/cycles_motion.py \
  --input .local/scratch/rec-model --out .local/scratch/rec-frames \
  --preset cinematic --width 1280 --height 720 --samples 8 --frames 75 220 510 720

"$blender/bin/python" -B scripts/cycles_motion.py \
  --input .local/scratch/rec-model --out .local/scratch/rec-movie \
  --preset assembly --width 1920 --height 1080 --fps 30 --samples 32
python3 -B scripts/hardware.py audit .local/scratch/rec-movie --project assets/examples/recorder --strict
```

| `--preset` | 默认片长 | 镜头与装配 |
| --- | ---: | --- |
| `cinematic`（默认） | 30 秒 | 整机、面板与板卡特写，按装配条件选择内部镜头 |
| `assembly` | 24 秒 | 全景观察各组分离及复位 |
| `arc` | 12 秒 | 相机沿弧线环绕整机，装配始终合拢 |
| `exploded-orbit` | 24 秒 | 展开装配，7–17 秒保持各组位置并绕拍，随后复位。至少两组的展开位移须不同 |

- `--seconds` 按比例调整整段时长。默认 1920 × 1080、30 FPS、每像素最多采样 32 次。4K60 使用 `--width 3840 --height 2160 --fps 60`。
- `--frames` 指定从 0 开始的帧号，输出独立 PNG 和 `rendered.json`。30 秒、60 FPS 的有效范围为 0 至 1799。首轮检查构图时降低分辨率与采样数。定稿前按实际输出参数复核细字、金属接点和主板遮挡。
- 省略 `--frames` 时，Cycles 在 CPU 上逐帧渲染。编码器顺序读取临时 PNG，生成无音轨的 H.264 MP4，色彩矩阵为 BT.709。编码后核验分辨率、帧率、总帧数和逐帧时间戳。此入口不提供 WebGL 的分段续渲，整片工时可用抽帧耗时估算。

复用上述示例的 `rec-model`，用两组全景抽帧分别检查机壳轮廓和完全展开后的层间遮挡。

```bash
"$blender/bin/python" -B scripts/cycles_motion.py \
  --input .local/scratch/rec-model --out .local/scratch/rec-arc \
  --preset arc --samples 8 --frames 0 90 180 270 359
"$blender/bin/python" -B scripts/cycles_motion.py \
  --input .local/scratch/rec-model --out .local/scratch/rec-exploded-orbit \
  --preset exploded-orbit --samples 8 --frames 0 211 360 508 719
```

## 摄影和核验

深色渐变背景只对相机可见。顶部柔光箱、侧后方条形灯和面板补光均随装配范围调整。开场降低主光时保留金属边缘反光。材质复用场景与[棚拍工艺](blender.md#摄影模式与分镜)，概念模型保留 `CONCEPT` 角标。

相机与装配共用右手坐标系，模型单位从毫米换算为米。逐帧核对分组标识、近远裁剪范围和两把 1 毫米标尺的投影。全景检查所有分组的包围盒均在画面内，特写允许局部取景。

- 整机和分解全景采用透视投影。近端标尺至少比远端宽 1%。成片报告的 `minNearFarRatio` 只统计常规透视机位。
- `arc` 和 `exploded-orbit` 全程采用单一连续透视机位，无叠化。用 `python3 -B scripts/quality.py 成片目录` 复核首尾、亮度和画面突跳。未绑定转轴或柔性连接时，分镜摘要一致的成片还会复算零件中心的画面速度和加速度。
- 前后面板（`ports`、`rear`）采用正交投影，相机沿面板法线平视。芯片与板卡（`core`、`board`）采用带俯角的正交投影，沿板卡纵向观察。画面中横、纵轴的偏移均须小于 0.01 像素。`orthoHeight` 表示画幅覆盖的垂直范围，单位为毫米。近远两把标尺均应占据 `画幅像素高度 / orthoHeight` 个像素。成片报告的 `maxOrthoRatioError` 记录两者长度比相对 1 的最大偏差。
- 从外壳转到正面、从抽拉转到芯片时，分镜将透视权重 `perspectiveWeight`（`k`）从 1 降至 0。Cycles 将眼距 `D` 和焦距同时放大至原来的 `1/k` 倍，保持对焦平面上的比例。装配和灯光一起转换到相机坐标系，避免超长焦下的浮点误差使画面偏移。距对焦平面向后 `z` 处的投影分母为 `D + k × z`，两把标尺按各自的深度验证。
- 当 `k` 接近 0 时，正交近似的像素误差上界为 `R × Δ / (D − Δ)`。`R` 为画幅对角线像素数的一半，`Δ` 为所有分组包围盒顶点的 `k × |z|` 最大值。仅在 `Δ < D` 且上界不超过 0.25 像素时切换为正交。抽帧报告的 `orthoApproxBoundPx` 记录该上界，未近似时记 0。成片单独记录过渡机位数 `transitionViews` 及最大上界 `maxOrthoApproxBoundPx`。
- 相邻机位叠化时，每帧只计算一次装配姿态和光照。两个机位分别渲染同一时刻，再按 `dissolve.weight` 混合两张 RGB 图像。叠化中段轻微柔焦，角标区域保持清晰。抽帧报告分别记录两个机位的投影类型和标尺比例。估算工时时，叠化帧需要计入两次渲染。

`rendered.json` 记录分镜摘要、模型摘要、布景引擎、采样数及使用范围。成片目录同时保存 `demo.mp4`、原始 GLB、场景与图源副本及 `manifest.json`。输出经过[脱敏检查](delivery.md)后才移入目标目录。沿用源工程的分发限制，不自动生成网页或分发包。

## 可选转轴与柔性连接

通过 `--articulation path/to/joints.json` 为已有装配增加运动约束。配置独立保存在构建目录之外，渲染记录包含文件摘要。仅 Cycles 读取此配置。未指定时各组仅执行分镜位移。原始 GLB 保持不变。

```json
{
  "version": 1,
  "hinges": [
    {"group":"cover", "axis":[1,0,0], "pivot":[0,0,45], "degrees":8, "interval":[0.2,0.85]}
  ],
  "flex": [
    {"part":"lead", "from":"base", "to":"capture", "start":[-40,-67,20],
     "end":[40,-67,20], "bow":[0,0,4], "maxStrain":0.05}
  ]
}
```

- `hinges` 和 `flex` 可任选其一或同时使用。示例中的分组和导线来自[运动测试工程](../tests/test_cycles_motion.py)。仅使用已有分组和零件 ID。模型没有排线或导线时，省略 `flex`。
- 每组最多一根转轴。在合拢装配坐标系中，先绕经过 `pivot` 的 `axis` 按右手定则旋转，再应用原分组位移。坐标单位为毫米，角度范围为 ±180°。`interval` 指定展开进度区间，默认 [0, 1]。角速度和角加速度在两端归零，收拢时沿原路径返回。
- 软排线（FFC）、柔性电路板（FPC）或导线必须具有沿长度方向细分的独立网格。顶点向合拢时的 `start` 至 `end` 轴投影，两端截面外的顶点分别跟随 `from` 与 `to` 组。中段混合两组变换，叠加完全展开时的中点偏移 `bow`（默认零向量，装配坐标系，毫米）。此模型适用于沿绑定轴单调延伸的线段，不支持回折路径。
- 单条网格边的轴向跨度不得超过绑定段长度的 34%。`maxStrain` 限定每条网格边相对初始边长的变化绝对值，默认 5%，最高 25%。超限时停止渲染。PNG 只检查所选帧。成片逐帧检查，报告最大变化率和投影比例。该指标用于发现可视化变形，无法核验线材应力、最小弯曲半径或运动干涉。
