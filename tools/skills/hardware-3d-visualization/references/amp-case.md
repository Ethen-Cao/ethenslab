# 车载功放散热机壳与板件

[机壳生成器](../scripts/amp_case.py)按插接面建立坐标系。原点位于前面板底边中点，面对设备时 X 向右、Y 向机内、Z 向上。鳍片方向、端部斜坡和前部平整区域参考外观照片。几何尺寸、紧固件位置、板上功率器件及其热接触面属于概念模型，精度标记为 `proxy`。

## 装配关系

| 分组 | 组件 | 几何基准，单位为 mm |
| --- | --- | --- |
| `base` | 底板、侧墙、侧边加强条、后壁和四个支撑柱 | 底板上表面 Z = 2.5，支撑柱顶面 Z = 8，围壁顶面 Z = 34 |
| `pcb` | 电路板、功率器件、散热盖、导热垫、滤波器件和控制器件 | 电路板 Y = 19 至 177，Z = 8 至 10。六组散热盖上表面 Z = 14，导热垫上表面 Z = 15.5 |
| `lid` | 导热凸台、散热盖板和渐薄鳍片 | 凸台 Z = 15.5 至 34，盖板 Z = 34 至 39。默认鳍片顶面 Z = 58 |

前面板单独提供，宽 252、高 34，安装于 Y = 0 至 3。连接器尾部预留空间为 X = −120 至 120、Y = 3 至 18、Z = 5 至 30。使用分解视图时，面板和插座可随电路板分组。散热盖板的每片鳍片由同序截面放样构成，前端形成长斜坡，后端保留短斜坡。鳍根前缘位于 Y = 23，鳍片顶部前缘沿 Y 轴再退入 `setback`。

## 参数与检查

将下列片段用于已启用 `industrial` 材质表的工程生成器。工程还需提供来源、版本、面板、连接器、线束和分组动作。示例按底座、电路板、上盖顺序分别给出 0、42、88 mm 的垂直分解位移，各组共用同一运动区间。

```python
import amp_case

assembly.setdefault("materials", {}).update(amp_case.materials())
assembly.setdefault("parts", []).extend(amp_case.parts(count=19, rise=19, setback=19))
assembly.setdefault("checks", []).extend(amp_case.checks())
```

| 参数 | 默认值 | 允许范围 |
| --- | ---: | --- |
| `count` | 19 | 13 至 27 片，整数。两侧最外鳍片中心距固定为 236 mm |
| `rise` | 19 | 12 至 24 mm，以盖板上表面为基准 |
| `setback` | 19 | 8 至 32 mm，前缘斜坡在 Y 方向的投影长度 |

`amp_case.checks()` 核对板孔与支撑柱、底板与围壁、功率器件与导热凸台的几何接触。测试包含三档细节、截面参数、垂直分解和额外的实体交叠检查。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
python3 -B -m unittest discover -s tests -p test_amp_case.py -v
"$cad/bin/python" -B -m unittest discover -s tests -p test_amp_case.py -v
```

侧面紧固件只保留头部轮廓。模型未定义散热性能、材料牌号、螺纹啮合、导热垫压缩量、电气连接或功率通道数量。
