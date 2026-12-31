# 用 Blender 渲染整机、爆炸图和局部特写

`scripts/blender_render.py` 读取同一批生成的 `scene.json` 和 `product.glb`，用 Cycles 输出静态图及可编辑场景。几何、面板字样、基础颜色、金属度和初始粗糙度均来自共享模型。整机与爆炸图沿用查看器的相机和分组位移。特写单独取景。

主图和爆炸图执行[透视与比例校验](views.md#透视与比例校验)。`presentation.camera.framing` 默认为 `assembly`。展示侧面时可设为 `oblique`，前后比例检查仍然生效。构建器按相机位置和焦距独立复算 Blender 与 Web 静帧的投影，在 `manifest.json` 的 `projectionChecks` 中记录结果。校验脚本变更后需重新渲染，旧静帧缓存失效。

## 环境和命令

以下命令从本工具目录运行。Linux 示例使用 Python 3.11 与 `bpy==5.0.1`。首次安装需要访问软件包源，已有可用环境时跳过安装。[工作区](workspace.md)命令 `python3 -B scripts/hardware.py workspace --path blender` 返回当前环境目录，兼容旧版路径。

```bash
UV_PYTHON_INSTALL_DIR="$PWD/.local/env/blender/python" uv venv --python 3.11 --allow-existing .local/env/blender
uv pip install --python .local/env/blender/bin/python bpy==5.0.1
```

用[演示项目](../assets/examples/studio/)生成模型和三张静态图。构建入口默认查找工作区的 Blender 环境，缺失时尝试系统 `blender`。显式设置 `BPY_PYTHON` 时，可填写已安装 bpy 的可执行解释器路径或 PATH 中的命令名。配置错误会停止构建。每次构建使用新目录。

```bash
python3 -B scripts/hardware.py build assets/examples/studio --out .local/scratch/stills \
  --images blender --width 1600 --height 1200 --samples 24
python3 -B scripts/hardware.py audit .local/scratch/stills --project assets/examples/studio
```

非 ASCII 组名需要含对应字形的字体。完整构建和独立渲染均接受 `--font`，命令行设置优先于 `HARDWARE_3D_FONT`。支持 TTF、OTF 和 TTC。下例假定已将允许嵌入和分发的字体放入本地字体目录。

```bash
python3 -B scripts/hardware.py build assets/examples/studio --out .local/scratch/labelled \
  --images blender --font .local/projects/studio/fonts/labels.otf --width 1600 --height 1200 --samples 24
```

需要调整采样数或宽高时，可单独读取已有模型。直接渲染会覆盖同名文件，输出使用独立新目录，禁止写入已核验的 `final/`。脚本默认输出 1600 × 1200 像素，CPU 每像素最多采样 16 次。低采样图供检查构图，金属反光、细线和小字需在最终尺寸与采样数下复查。

```bash
blender_env="$(python3 -B scripts/hardware.py workspace --path blender)"
"$blender_env/bin/python" -B scripts/blender_render.py \
  --input .local/scratch/stills --out .local/scratch/proof --width 800 --height 600 --samples 4
```

也可用自带 glTF 导入器和 Cycles 的 Blender 5.0 命令行程序。脚本会重新初始化空场景，必须在独立后台进程中运行。`--python-exit-code 1` 将脚本异常传递给外层命令。

```bash
blender --background --factory-startup --python-exit-code 1 --python scripts/blender_render.py -- \
  --input .local/scratch/stills --out .local/projects/studio/images --width 3840 --height 2880 --samples 48
```

## 布光和材质

[基础示例](../assets/examples/recorder/)省略 `presentation.json` 的 `studio` 字段时，使用全新工业产品棚拍风格。整机和爆炸图分别采用 `studio` 与 `exploded` 布光。需要更换布光或增加特写时，可在项目的 `presentation.json` 加入下列配置并重新构建。省略 `macro` 只生成整机图和爆炸图。

```json
{
  "studio": {
    "closed": "studio",
    "open": "exploded",
    "lod": 2,
    "macro": "jack1",
    "photography": "product",
    "guides": true
  }
}
```

| 设置 | 用途 |
| --- | --- |
| `closed`、`open` | 分别指定合拢和展开布光。启用配置时默认使用 `studio`、`exploded`。两者也可选 `engineering` |
| `studio` | 宽幅柔光表现机壳轮廓，条形反光勾勒金属边缘与散热鳍片，正面补光照亮插孔 |
| `exploded` | 重新布置光源并提高环境亮度，减轻上盖、导热片上的集中高光，保留板间暗部 |
| `engineering` | 四盏大面积光源，便于检查轮廓、开孔和层次 |
| `lod` | 装配生成时采用的组件细节等级，取 0、1 或 2，见[装配规则](assembly.md) |
| `macro` | 填写项目中的零件实例 ID，启用独立的近距离相机位置和面向目标的灯光 |
| `photography` | 摄影风格，默认 `product`。可选 `engineering`、`macro` 或 `precision` |
| `guides` | 默认关闭。启用后，在爆炸图的板间安装孔轴线上绘制分段引导线 |

各组灯具按当前装配包围盒的最长边缩放。距离和灯面边长按相同比例变化，功率按该比例的平方变化。外壳与板件始终使用相同的基础材质。切换布光时可检查同一零件受光面和暗部的变化。

`assembly.json` 的 `"palette": "industrial"` 引用[工业材质表](../assets/materials.json)。启用 `studio` 时，构建器将各材质的 `finish` 传入场景。Blender 对每个匹配的材质添加物体局部坐标驱动的三维噪声。纹理随零件一起移动，不依赖外部贴图。以铝合金为例，`grain` 表示纹理尺度，单位为毫米，`stretch` 逐轴缩放采样坐标，小于 1 的分量使纹理沿对应轴伸长。`spread` 控制粗糙度在基础值两侧的变化范围，结果限制在 0 到 1。`depth` 以毫米指定凹凸节点的距离，影响着色法线，不改变尺寸、轮廓或 STEP 实体。以上参数用于外观表达，不能据此推断加工粗糙度。

## 摄影模式与分镜

| 模式 | 布光和表面 | 景深 |
| --- | --- | --- |
| `engineering` | 默认两幅主图使用工程照明，保留项目基础材质和原来的细节纹理。显式配置的 `closed`、`open` 优先 | 所有零件清晰，适合核查端口和装配 |
| `product`（默认） | 近白无缝背景，保留接触阴影。整机突出轮廓，展开后加强正面补光，近景收窄接口反光 | 所有零件清晰，适合主图及技术特写 |
| `precision` | 在产品材质上叠加[定向金属与工程塑料](../assets/finishes-gateway.json)。合拢用长条灯勾勒鳍片，分解补亮板件，特写用低位灯分离端子与内壁 | 全景深。带独立接点的插座按护套外廓紧凑构图 |
| `macro` | 沿用产品布光和工艺，只在指定了目标零件时启用特写镜头 | 整机和爆炸图清晰，仅特写使用 f/11 的光圈模拟 |

`studio.macro` 决定特写目标，`studio.photography` 决定拍摄风格。对照图应尽量使用同一版模型、机位、画幅和采样数。保持各镜头独立的环境光值，在最终画幅下同时复核散热槽暗部、金属边高光、丝印笔画和接点间隔。无需为增加反差统一压暗环境。

`product`、`macro` 和 `precision` 按材质名叠加[表面工艺预设](../assets/photography.json)，同名字段以预设为准。带 `castAlloy`、`railAlloy` 或 `ampAluminum` 表面参数的项目还会使用[车载金属预设](../assets/finishes-vehicle.json)。独立外观可使用未被预设占用的材质名。工艺节点只参与着色。导出 GLB 保留基础 PBR 材质。网页使用实时近似，反射与阴影需分别复核。

- 金属和塑料保留原有底色。表面细纹只调节法线与粗糙度，默认关闭大尺度斑纹。大面亮暗过渡由灯具的反射形成。无缝背景只对相机提亮，底座附近按遮挡程度保留真实阴影。纹理尺度以毫米计，喷砂、涂层和阻焊的效果仅作示意，不能用来确定磨料粒径或涂层厚度。
- `turned` 用于局部 Y 轴上的同轴接口外圈。以 XZ 平面上的半径生成端面环纹，以圆周切向驱动各向异性。预设中的 `pitch` 为环纹周期，单位为毫米。板级屏蔽罩使用 `satin`，螺钉使用 `blackSteel`，导光件使用 `optic`，局部板面标记使用 `maskDetail`。导热垫 `thermal` 使用较高粗糙度，不假定表面露出纤维。
- `waterBlue`、`resin`、`satin` 和 `blackSteel` 叠加 4 采样的 Cycles Bevel 着色节点。半径随材料设置，毫米值转为米后传入节点。其法线继续进入 Bump 节点。此效果不会改变轮廓、实际倒角、装配间隙或 STEP。已有实体轮廓的主箱体、散热鳍片和同轴接口不启用该节点。
- 特写景深以目标附近首个命中可见面的采样点为依据。取距采样网格中心最近的最多九个命中点，计算沿最终相机光轴的深度中位数。记录中的 `focus_mm` 表示对焦面深度，`distance_mm` 表示相机到构图基准点的直线距离，两者可以不同。带概念标记时，使用独立无景深场景渲染可编辑文字与短线，再通过 Blender 5 合成器叠加，避免近处标识模糊。工程核验应同时查看全清晰视图。
- 启用 `guides` 时，只连接校验通过的跨组支撑件和 PCB 安装孔。板件仅沿 Z 轴分解。引导线以真实间隙为范围，保留两端空隙，按三维深度自然遮挡，不投影到零件上。它们仅为爆炸图标注，不进入零件清单。可在 `rendered.json` 的 `exploded.guides` 中检查配对、孔位、展开后的起止高度 `gap_mm` 及虚线段数。

## 可编辑工程的路径隔离

完整构建在独立临时目录中初始化 Blender 的用户目录、配置和缓存。独立渲染脚本也会在恢复出厂场景时将主目录临时指向中性相对目录，避免文件浏览器将本机用户名写入工程。PNG 通过 `Render Result.save_render()` 输出，场景中的渲染路径保持相对形式。自定义字体按原格式暂存为 `labels.ttf`、`labels.otf` 或 `labels.ttc`，从相对文件名载入并打包。暂存副本在载入后清理。字体内部的授权信息及字库内容仍会保留，分发前核查许可。

已有工程可能含有定长字段尾部的旧路径。直接修改界面中的路径、重新打包字体或只扫描压缩文件都无法验证旧字节已经清除。交付时应从已核实的场景输入重建，再使用 `hardware.py audit` 复查完整构建目录。独立渲染仅生成场景与图像，不生成完整交付清单。机器检查不能识别所有项目专属名称，需人工检查标签、材料和模型元数据。

## 多个插座联合取景

`presentation.detailParts` 适用于同一面板上的多个独立插座。首项须等于 `studio.macro`。相机以各实例包围盒的联合中心为观察点，按画幅和投影深度计算距离。依次尝试斜向、正向和反向偏航。每个目标独立发射 81 条采样射线，单件命中少于 4 次则更换角度，合拢时无法同时看清可尝试展开状态。所有位置均不满足时中止。各件命中数见 `macro.visibleByPart`，原先的 `visibleSamples` 仍对应首项。

采样命中插座外壳不代表针芯可见。另用网页特写检查正面针芯与独立选取，人工复核护套、侧壁和线束遮挡。共享外壳仍可按原配置只指定一个子口，不必另填目标列表。

## 输出和复核

| 文件 | 复核要点 |
| --- | --- |
| `hero.png` | 前面板方向、接点数量、外壳接缝和散热轮廓 |
| `exploded.png` | 各组名称和引线、板件相对位置、紧固件与接插件归属 |
| `macro.png` | 仅在指定目标时生成。检查触点内腔、镀层、标识和相邻件遮挡 |
| `product.blend` | 时间轴第 1 帧为整机，第 2 帧为爆炸图，可选第 3 帧为特写。灯光、材质、相机和标注可编辑 |
| `rendered.json` | 各帧相机位置、灯光方案、采样上限和 PNG 统计值，主图的分组与零件投影，展开引线命中点和特写目标 |

- 以 `instance_id` 核对父组和包围盒。场景以毫米记录，向右为 +X、向后为 +Y、向上为 +Z，导入 Blender 时使用米。分解时仅对父组施加位移。包围盒相同的模型也可能有不同的几何和材质，交付时仍需核对输入摘要。
- `*_px` 以左上角为原点，向右向下为正。主图按相同画幅、视场角、朝向和开合状态比对投影。组中心和零件原点可能被遮挡。`exploded.leaders` 的 `part` 和 `point_mm` 记录相机射线实际命中的零件及表面位置。启用分镜时还检查圆点周围八个方向的零件与材质，并优先选择未被元件占据的表面。窄幅构图会采样层间空白。无可见锚点或文字区过小时，调整展开间距、相机、组名或画幅。
- 四腔护套的特写以护套前缘附近为构图基准，参考安装朝向选择斜前方机位，射线核对的仍是指定触点。该模式下计算相机到该触点包围盒中心的距离，取 `camera_mm` 与 `target_mm` 的欧氏距离。指定背装面的接口从 +Y 侧布置机位。低角度拍摄目录件时，仅相机直视的远景延续底纸颜色。普通特写依次尝试合拢和展开状态，从正面、侧面、背面和上方寻找可见目标。在零件的投影范围采样 9 × 9 条射线，至少 4 条首先命中目标才接受该视角。检查 `macro.pose`、`part` 和 `visibleSamples` 后再查看原图。小型触点、空心或被包围的零件可能没有合适的视角。
- 各帧 `image` 从渲染后的 PNG 回读宽高，按 sRGB 解码计算相对亮度均值 `meanLuminance`、亮度不超过 0.003 的像素占比 `nearBlackFraction` 和不低于 0.95 的占比 `nearWhiteFraction`。指标包含背景及标注，用于发现异常曝光。仍需放大检查金属高光、暗部细节和文字对比度。
- 默认内置字体用于 ASCII 组名。使用自定义字体后，重新打开工程检查字形、嵌入状态与文字边界。相机下的文字和引线使用屏幕坐标布局，修改相机或装配后需重新生成并核对。
- `concept: true` 时所有静态图保留 `CONCEPT MODEL / NOT FOR FABRICATION` 标识。渲染结果不验证机械干涉、插拔空间和可制造性。修改 Blender 文件不会自动更新网页、视频或源项目。需要同步时修改共享输入后重新构建。

可在安装 bpy 的解释器中单独运行渲染回归。路径回归使用本机 `zstd` 解压工程，核查包含空字节后内容的完整数据。字体用例默认使用本机 DejaVu Sans，可用 `HARDWARE_3D_TEST_FONT` 指定允许嵌入的测试字体。缺少对应依赖时相关用例会跳过。测试会重新打开生成的 Blender 文件，逐帧复核灯光、相机和标注，再从相机向记录的引线命中点发射射线，核对零件及其父组。

```bash
blender="$(python3 -B scripts/hardware.py workspace --path blender)"
"$blender/bin/python" -B -m unittest discover -s tests -p test_studio.py -v
```

### 补拍视角与元数据

从已保存的工程复拍时，Blender 已知道工程的本地路径。导出前关闭 `RenderSettings.use_stamp_filename` 及不必要的 `use_stamp_*` 字段。即使没有在画面中显示标记，也应扫描生成 PNG 的文本块、压缩文本块和其他元数据。已核验的交付目录保持不变，补图单独存放并复查。

检查四联座时使用第 3 帧的完整装配。正面镜头正对 −Y 面，斜视镜头相对正面偏航 45° 并略微提高机位。镜头聚焦护套前缘，保留针脚和整个锁扣窗。对四个针尖分别回投射线，先核对实例，再核对被击中面的材质，最后检查可辨识度。光学可见性不能证明插合公差。
