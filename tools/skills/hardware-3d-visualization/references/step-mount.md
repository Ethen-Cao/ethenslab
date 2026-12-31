# STEP 连接器的面板安装

[原厂库](connector-library.md)的 `stage` 命令保留 STEP 坐标、修订号和哈希。安装基准、开孔、端口对应关系由项目提供，依次核对连接器图纸、面板图和接口表。外观相似的候选件保持 `proposal / pending / proxy`。

## 安装基准

在 `assembly.parts` 的 STEP 实例上增加 `mountSpec`，并在面板的 `shape.openings` 中增加 `{"mate":"J1"}`。一个安装件只关联一个主孔。下例为双口插座示意，尺寸单位为 mm。替换为实际装配时保留原厂文件的 `shape.sha256`，并填入相应的来源 ID。

```json
{
  "id": "J1",
  "group": "front",
  "at": [-11, -1, -2],
  "material": "alloy",
  "source": "model",
  "revision": "A",
  "precision": "proxy",
  "shape": {"type": "step", "file": "cad/header.step", "stepColors": true},
  "mountSpec": {
    "spec": "dual_header",
    "label": "Dual header",
    "datum": [3, 1, 2],
    "cutout": [10.4, 10.4],
    "rear": false,
    "termination": "board",
    "sourceRef": "panelDrawing"
  },
  "ports": [
    {"id": "P1", "label": "Left",  "pick": [-2, 0, 3, 5]},
    {"id": "P2", "label": "Right", "pick": [ 2, 0, 3, 5]}
  ],
  "mating": [13, 15, 13]
}
```

基准点 `datum` 取开孔中心在面板外表面的位置，按 `shape.rotate` 旋转后的零件坐标填写。其闭合坐标等于 `at + datum`。例中为 `[-8, 0, 0]`。若前面板中心为 `[0, 1.5, 0]`、厚 3，则外表面在 Y = 0，主孔为 `[-8, 0, 10.4, 10.4]`。原点偏置通过平移处理，无需移动 STEP 内部实体。

| 字段 | 含义 |
| --- | --- |
| `spec`、`label` | 规格 ID 必填，可沿用原目录 ID，也可用完整料号。ID 长度上限 80，首字符为 ASCII 字母或数字，后续还可含点、下划线、短横线和圆括号。接口卡外形名称默认取 `spec`，可用 `label` 指定。规格 ID 不会自动导入目录尺寸 |
| `datum`、`cutout` | 必填。主孔为矩形 `[宽, 高]` 或圆形 `[直径]`。面板显式填写的 `cut` 必须与计算位置、大小一致 |
| `contour` | 可选。给出凸多边形主孔的相对 X、Z 顶点，`cutout` 此时为包络矩形。网格、CAD 实体和截面检查共用这一轮廓 |
| `rear` | 前面板默认朝 −Y，后面板设为 `true` 朝 +Y。该字段指定校验方向，模型自身的旋转仍由 `shape.rotate` 控制。前后面板均按装配 X、Z 轴填写，避免重复镜像 |
| `holes` | 可选的固定孔数组，每项 `[相对孔心 X, 相对孔心 Z, 直径]`。固定孔与主孔独立，不能重叠 |
| `termination` | 可选 `panel`（默认）、`harness`、`board`。前两者与面板同组。板端件可随 PCB 分组，报告记录面板组和零件组 |
| `sourceRef` | 安装依据，可引用独立的 `requirements.sources` 条目，省略时使用零件的 `source`。拒绝的来源不能采用，`verified` 需已接受。接口状态同时考虑模型、安装、映射和链路依据 |

## 梯形与圆角孔

例如，四联同轴插座的插合面上窄下宽。以下轮廓在 16 × 12 mm 包络内用短边近似四角，实际尺寸以安装图为准。

```json
{
  "spec": "quad_header",
  "datum": [0, 0, 0],
  "cutout": [16, 12],
  "contour": [[-7.5, -6], [7.5, -6], [8, -5.5], [6.5, 5.5],
              [6, 6], [-6, 6], [-6.5, 5.5], [-8, -5.5]]
}
```

顶点相对 `datum`，沿边界顺时针或逆时针依次排列，前后面板均使用装配坐标轴。允许 3 至 128 个顶点，首尾自动闭合。所有顶点都应位于包络内，边界可与包络相切。重复点、共线相邻边、自交和凹角均不接受。孔心与子口拾取中心须严格位于轮廓内。

面板仍只填 `{"mate":"J1"}`。程序从 `mountSpec` 生成孔边界，禁止在面板中直接填写 `_contour`。相邻孔、固定孔和面板边界间的间隔按包络矩形保守核对。面板材料实际沿多边形切除，圆角精度取决于短边数量。

## 端口与拾取

单口件直接使用实例 ID。共壳多口件在 `part.ports` 填 2 至 64 个子口，每口给出唯一的 `id` 和 `pick`。拾取矩形按 `[相对孔心 X, 相对孔心 Z, 宽, 高]` 表示，中心应落在开孔和壳体投影范围内，各区不能重叠。根据插合面实际位置设置矩形，避免覆盖壳体的锁止机构。需要映射通道时，逐口成对填写 `connector` 和 `contact`。

- `mapping.interfaces`、`mapping.channels` 使用子口 ID。上例的 `requirements.interfaceCounts` 中 `dual_header` 为 2。接口卡的用途和走向见[接口目录](interfaces.md)。
- `scene.json` 的 `pickPorts` 记录拾取区、所属壳体和前后面。每个子口跟随壳体运动。实体、开孔和装配干涉均按一件处理。
- `studio.macro`、`detailParts`、安装孔和机械检查使用实体 ID，如 `J1`。单件与多件联合特写均可采用同一组 STEP 连接器。

## 检查范围

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
"$cad/bin/python" -B scripts/hardware.py check PROJECT --strict --assembly-fit
```

1. **穿板净空**。按实际板厚裁剪旋转后的三角网格，保留板厚内部顶点和与内外表面的交点。检查深度覆盖，并计算至矩形、48 边近似圆孔或凸多边形的最小边隙 `minEdge`。有 `contour` 时报告保留轮廓，按到各边线段的实际距离判断穿板净空。偏出斜边的零件即使位于矩形包络内也无法通过检查。紧贴板外的法兰、板内的尾脚不参与孔径计算。网格近似、简化几何和加工公差都可能影响实际配合。
2. **插拔空间**。可选 `part.mating` 声明以孔中心 X、Z 为基准的 `[宽, 外伸长度, 高]`。从整件最外端沿面板法线向外检查矩形禁入区。未模拟卡扣行程、配对插头或线束弯折。
3. **板端覆盖**。启用 `installation.boardLinks` 后，每个 `termination: "board"` 的安装件须有一条对应实体的 `edgeLink`。该规则只适用于已建模的板边转接件、接收座与 PCB，检查端面位置及接触区域。直接焊接件需另核对焊盘、引脚和孔位，不能虚构转接件。
4. **闭合与分解**。`--assembly-fit` 复核闭合姿态下不同实体实例的正体积交叠。跨组板端件的截面检查也仅覆盖闭合姿态。`verticalTravel` 按跨组包围盒校验竖直行程，无法证明穿孔件能直接从面板中竖向抽出。装配路径应另行核实。

无 `mountSpec` 的 STEP 继续作为普通零件。显式矩形孔只核对整件包围盒，不自动推断端口、安装孔或板端关系。带凹槽的防错孔、非 Y 向或内退且未贯穿面板的插座，需另行建模并核验。
