# 车载功放的插座、压接端与线束

![功放台架接线与鳍片方向](../assets/previews/amplifier.png)

[样例生成器](../scripts/amp_demo.py)共用一套[散热机壳](amp-case.md)、前面板与四只插座。正对面板时，X 向右，Y 指向机内，Z 向上。机外引线从端子或插头尾部沿 −Y 出线。台架上的转接器、支架和无关线缆不进入功放模型。

## 面板与插合状态

从左到右使用 A1 至 A4 标识四个安装位置。这些标识、针位数量、颜色和尺寸均为示意。照片可以确定相对位置、隔墙和可见的接线外观。确切针号、功能、线规和锁止配合需查实物图纸及接线表。示例保持 `proxy` 精度和空的 `mapping.channels`。

| 位置 | 目录 ID | 模型中的插座结构 | 台架接线 |
| --- | --- | --- | --- |
| A1 | `amp_left` | 黑色宽间距双排座 | 插头引出一组粗线，靠近出口的包扎带收拢分股 |
| A2 | `amp_split` | 象牙白双腔座，左腔每排 4 个较宽端子，右腔每排 10 个较窄端子 | 左腔连接四个独立压接端，右腔保持敞开 |
| A3 | `amp_bank` | 黑色密排双排座 | 黑白线对由平行直出过渡至不同绞距，交错收束后包扎 |
| A4 | `amp_small` | 黑色紧凑双排座 | 细线先成对绞合，再从中间向两侧分开 |

![双腔插座的四根独立引线、隔墙与空余端子](../assets/previews/amplifier-probes.png)

`--mode bare` 保留全部空座。`bench` 为默认的台架接线。`probes` 只在 A2 上装单根引线。`full` 为四只整插头全部插合的构图，适合检查遮挡和出线空间。

`bench` 和 `probes` 可用 `--pins` 指定 A2 的局部位置。面对插座从左至右编号，上排为 1 至 14，下排为 15 至 28。左腔对应 1 至 4、15 至 18。默认选取 2、16、4、18，同列上下两根分别组成细线对和粗线组。选取其他位置时使用通用平行出线路径。位置不得重复。

## 生成审阅图

从 Skill 根目录运行。每个项目、模型及视图使用独立的新目录。生成图源、线间距检查和 GLB 构建只需基础环境。通过[工作区](workspace.md)定位 CadQuery 和 [Blender Python 模块](blender.md)所在环境。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
blender="$(python3 -B scripts/hardware.py workspace --path blender)"
python3 -B scripts/amp_demo.py .local/projects/amplifier/bare/src --mode bare
python3 -B scripts/amp_demo.py .local/projects/amplifier/bench/src --mode bench --pins 2 16 4 18
for state in bare bench; do
  project=".local/projects/amplifier/$state"
  src="$project/src"
  "$cad/bin/python" -B scripts/hardware.py check "$src" --strict --interference --assembly-fit
  python3 -B scripts/hardware.py build "$src" --out "$project/final" --strict
  python3 -B scripts/hardware.py audit "$project/final" --project "$src" --strict
done
"$blender/bin/python" -B scripts/vehicle_views.py \
  --input .local/projects/amplifier/bare/final --out .local/projects/amplifier/bare/images \
  --views amplifier panel socket --width 2304 --samples 20
"$blender/bin/python" -B scripts/vehicle_views.py \
  --input .local/projects/amplifier/bench/final --out .local/projects/amplifier/bench/images \
  --views bench loom bundle probes terminal --width 2304 --samples 20
```

| 镜头 | 复核内容 |
| --- | --- |
| `amplifier`、`panel`、`socket` | 空座整机、正视面板、双腔端子的间距及内退量 |
| `bench`、`loom` | 带线整机、四组出线的走向和包扎点 |
| `bundle` | A3 和 A4 的锁扣、出线孔、绞合与分支。要求 A3 装入插头 |
| `probes`、`terminal` | A2 整座和左腔微距。后者要求左腔至少有一根独立引线 |

特写读取构建目录中的 `scene.json` 和 `product.glb`。`views.json` 记录输入摘要、相机和各 PNG 摘要。镜头针对样例坐标设置，变更插座位置时同步调整 [AMP_VIEWS](../scripts/vehicle_views.py)。只改变视角无需重建几何。

## 走线与检查

1. [插座与插头](../scripts/components/amp_headers.py)共用面板基准。单线压接端按 `pins()` 的扁端子尖端定位，导线从压接端后缘引出。整插头按 `exits()` 的尾孔定位。示例路径使用朝前、未旋转的接口，反装时应同步变换端点和路径。
2. [线束生成器](../scripts/amp_harness.py)中的 `_RUNS` 按离出线面的距离记录横移量、距台面高度、横向间距比例和半行距。先保留直段，再用分段三次曲线控制下垂。线对绕共同中心旋转，绞合从直段之后逐步引入。包扎带内保持稳定截面，带外再分支。不同线组可分别调整直径、收束距离和绞距。
3. 自定义 `wireRun` 时，将实例的 `at` 设在出线点。`points` 给出相对于此点的 2 至 1,024 个毫米坐标。避免重合点、折返和急弯。护套与纵纹使用材质表里的名称。[截面扫掠](../scripts/wire_sweep.py)沿中心线平行移动，双色纵纹与护套共用曲面，CAD 中只保留外形。

```json
{
  "type": "component", "kind": "wireRun",
  "diameter": 1.42, "jacket": "jacketGreen", "stripe": "jacketGold",
  "points": [[0, 0, 0], [0, -4, 0], [-0.3, -7, -0.2], [-1.2, -10, -0.8]]
}
```

[间距检查](../scripts/wire_clearance.py)对不同导线的有限中心线段求最短距离，再扣除两根导线的绝缘外半径。存在超出数值容差的重叠时构建会停止，错误列出导线 ID。调整导向点、分束高度或绞距，保留端子基准。带线模型的 `wireClearance` 报告包括最小净距 `minGapMM`、最近线对 `closest`、按连续三点估算的最小弯曲半径 `minRadiusMM` 和各段累计线长 `lengthsMM`。

净距检查只覆盖不同导线的采样路径。用 `--assembly-fit` 另查合拢时的机壳、插头、包扎带和导线之间的干涉。两项检查均不覆盖单根导线自交、运动中的线束变形、制造公差或电气安全。线长只计画面所用的示意段，不能作为裁线数据。
