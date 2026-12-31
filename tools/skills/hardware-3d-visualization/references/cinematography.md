# 整机 360° 演示

## 选取输入与画质

`build --video` 从源工程构建模型、交互页面和视频。已有经审计的交付目录时，用 `video` 复用其中的 `product.glb`、`scene.json` 与 `system.drawio`。新目录继承原件摘要、评审状态和分发限制，使用本版查看器重新生成页面。旧版 HTML 不作为脚本执行。仅有单个 GLB 时，须先补齐装配分组和展示数据。

| 档位 | 默认画幅与帧率 | 18 秒对应帧数 | 采样 |
| --- | --- | ---: | --- |
| `standard` | 1920 × 1080，30 fps | 540 | 每帧一个 WebGL 姿态 |
| `premium` | 3840 × 2160，60 fps | 1080 | 两个亚像素偏移的三维样本，快速环绕段按角速度加入短曝光，合成后叠加文字 |

两档都请求硬件多重采样抗锯齿（Multisample Anti-Aliasing，MSAA）。实际采样数与渲染器见控制台。默认使用 SwiftShader，Linux 上可用 `--gpu` 请求本机 OpenGL。先通过关键帧确认驱动可用。没有图形设备时去掉该选项。画幅、帧率、时长可分别覆盖，时间轴随片长等比缩放。使用 Chrome、Three.js、Playwright Core 与带 libx264 的 FFmpeg，依赖安装见[查看器](viewer.md#安装)。

## 复用模型

从 Skill 根目录执行，以下各行在同一 Shell 中运行。首次没有交付目录时先构建示例。已有成果时直接指定对应的 `source_build`。

```bash
base="$(python3 -B scripts/hardware.py workspace --path projects)/recorder"
source_build="$base/final"
python3 -B scripts/hardware.py build assets/examples/recorder --out "$source_build"
python3 -B scripts/hardware.py video "$source_build" --video-quality premium --probe "$base/media/probe"
```

`--probe` 生成八张独立 PNG，覆盖前、右、后、左、分离、完全展开、合拢途中和循环末帧。`motion.json` 记录取景、透视标尺与标注范围。`probe.json` 记录来源、渲染器版本及文件摘要。重点检查散热鳍片边缘、接口丝印、端子、展开后主板与机壳的可见间隙，以及引线是否指向正确部件。背板停留时保留整机轮廓。

```bash
cache="$(python3 -B scripts/hardware.py workspace --path cache)/video/recorder-take1"
python3 -B scripts/hardware.py video "$source_build" --video-quality premium \
  --out "$base/media/take1" --cache "$cache"
python3 -B scripts/hardware.py audit "$base/media/take1"
python3 -B scripts/quality.py "$base/media/take1"
```

源工程可用时，追加 `--project 源目录 --strict` 核对输入摘要。目标必须是新目录，不能向已审核的交付目录追加文件。视频保存在 `demo.mp4`，同目录的 `viewer.html` 可离线播放、暂停并切换到手动操作。两者共用几何和归一化镜头轨迹，网页按控件、视口和设备性能调整画面。常规整机演示无需指定接口微距目标，交互特写由 **Detail** 单独调用。

### 分段与续渲

编码器按两秒分段，拼接时复制视频流。末尾仅剩一两帧时并入前一段，避免帧重排延迟不同导致时间戳异常。显式提供 `--cache` 才跨运行保留已完成的片段。缓存与源目录和交付目录互不包含。中断后使用原命令追加 `--resume`，输出仍须指定一个尚不存在的目录。不要同时向同一缓存写入。

复用前核对输入网页、编码和运镜脚本、浏览器、渲染设备、FFmpeg 与输出参数，逐段验证 SHA-256。未登记的中断片段重新生成。已登记片段损坏或渲染条件改变时停止，改用新的缓存目录。缓存目录不进入交付包，工作区 `clean` 也不删除这些缓存。试渲染和正式构建的保留规则见[工作区](workspace.md)。

## 镜头与构图

| 时间 | 动作 | 检查重点 |
| --- | --- | --- |
| 0–1.5 s | 正面定场，缓慢向右起转 | 正面朝向、顶面和面板亮度 |
| 1.5–4.5 s | 右侧环绕，降低俯角 | 鳍片与扣件边缘连续，外廓不出画 |
| 4.5–7.5 s | 背板低角度慢移，6 s 对准背面 | 两侧插座完整，接点与丝印可读 |
| 7.5–10.5 s | 左侧回转 | 角速度过渡平稳，杜绝视角突跳 |
| 10.5–13 s | 转向分解视角，跟随分组拉远 | 外壳、板卡、导热组件层次清楚 |
| 13–16 s | 锁定机位，标注淡入、停留、淡出 | 检查标注范围、引线落点和遮挡 |
| 16–18 s | 按反向轨迹合拢 | 首尾姿态一致，无切镜 |

[时间轴](../viewer/motion.mjs)按装配坐标的正面与背面计算绝对方位。通过积分平滑的角速度曲线完成一周环绕。相机采用透视投影。[取景轨迹](../viewer/orbit.mjs)预采样各组在运动中的投影包络，确定环绕半径、目标点和后退距离。横版分解画面以约 68% 宽度为取景目标，高度和深度限制优先。共用抽拉位移的叠层组件可延后抬升，始末位置保持图源定义。演示路径不能代替干涉检查或实物装配工艺。

## 验收

- 编码时检查实际采样帧的近远标尺、组包围盒投影和已显示标签的边界与相交情况。静止读图阶段可复用相同画面。
- `ffprobe` 检查 H.264、yuv420p、BT.709 标记、画幅、平均帧率及解码帧数。按显示顺序核对从零开始的每帧显示时间戳（Presentation Timestamp，PTS）。60 fps 时相邻帧相差 1/60 秒，包括分段接合处。视频无声，支持快速起播。
- `quality.py` 解码后检查首尾差、锁定区间内的变化和全片亮度步进。浏览器回归见[交互与投影检查](viewer.md#浏览器回归检查)。按目标画幅检查转动中的细线闪烁、板卡遮挡和真实丝印，静态抽帧无法覆盖所有动态瑕疵。
