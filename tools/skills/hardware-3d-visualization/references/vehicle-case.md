# 车载双板机壳与冷板示例

[vehicle_case.py](../scripts/vehicle_case.py) 生成四组可拆分零件。面向插接面观察时，X 向右、Y 向机内、Z 向上。尺寸单位为 mm。零件的精度为 `proxy`，板上元件、支承点、导热链和箭头均为示例布置。图形可用于比较造型与装配空间，不能用于确定量产件的材料、尺寸或管路方向。

## 接入已有工程

在 `scripts/` 已加入 Python 导入路径的工程生成器中，将片段加入采用 `industrial` 材质表的装配。源文件的 `assembly.defaults` 应提供已登记的 `source` 与 `revision`。每个工程只调用一次，合并前检查实例 ID、分组和材质命名。使用原生接口目录时同时保留接口目录所需的材质。

```python
import vehicle_case

assembly.setdefault("materials", {}).update(vehicle_case.materials())
assembly.setdefault("parts", []).extend(vehicle_case.parts(capped=True))
assembly.setdefault("checks", []).extend(vehicle_case.checks())
```

| 分组 | 零件 | 高度和接触面 |
| --- | --- | --- |
| `base` | 底板、左右壁、后壁、四个带贯穿孔和加强筋的安装耳 | 底板 Z = 0 至 2，侧壁顶面 Z = 41 |
| `main` | 主板、三只向上板间连接器、四根隔柱、封装盖、导热垫、均热块和鳍片 | 主板 Z = 2 至 4，板间连接器对接面 Z = 17，隔柱顶面 Z = 30 |
| `aux` | 接口板、向下的配对连接器、紧固件、屏蔽罩和示意热源 | 接口板 Z = 30 至 32，导热垫上表面 Z = 37 |
| `lid` | 导热凸台、冷板、带加强筋和螺钉头的上盖、侧向管嘴 | 凸台 Z = 37 至 41，冷板 Z = 41 至 53，盖板最高点 Z = 56 |

前面板由工程单独提供，宽 210、高 56，占 Y = 0 至 3。面板开孔、端口位置和随板移动方式由装配项目定义。板件前沿 Y = 9，左右壁内侧 X = ±102，前部悬边下表面 Z = 52。仅按样例摆放插座不会自动建立焊脚或电气连接。使用板边转接件时按[板件规则](boards.md)重新留出纵深。

## 外形件和可见结构

| `kind` | 参数 | 局部基准 |
| --- | --- | --- |
| `vehicleLug` | `side` 为整数 1 或 −1 | 根部贴靠侧壁。孔径 8，孔心向外偏移 9，凸台与筋板随侧向翻转 |
| `coolantStub` | 布尔量 `capped` | 管根沿 +X 伸出。取 `false` 显示中空口和挡肩，取 `true` 增加红色保护帽 |
| `vehicleCover` | 无 | 盖板底面中心为原点，X 向宽 210，Y 向深 142 |

管口、保护帽和箭头仅说明外观。顶部冷板以实体包络表示，未构造内部流道、密封圈、泵或连接软管。上盖螺钉显示头部外形，不验证啮合深度。导热接触检查覆盖几何面和垫片轮廓，不计算压缩、温升或流阻。

## 校验

四组沿 Z 轴自下而上取递增位移，保持相邻接触面在全行程内不交叉。引导线可使用 `studio.guides` 根据已核验的隔柱与板孔生成。独立测试覆盖三个细节级别、两条导热链、板间连接、分解行程和管帽状态。安装 CadQuery 后还会检查新增铸件的内部实体和整组装配的跨实例公共体积。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
python3 -B -m unittest discover -s tests -p 'test_vehicle_case.py' -v
"$cad/bin/python" -B -m unittest discover -s tests -p 'test_vehicle_case.py' -v
```

装入面板、线束和其他模块后，须对合并后的工程重新执行 `hardware.py check --strict --interference --assembly-fit`，并分别检查闭合和分解姿态。
