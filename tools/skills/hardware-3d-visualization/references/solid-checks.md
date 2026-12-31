# 合拢态跨实例实体检查

`--assembly-fit` 对合拢状态下不同装配实例的计算机辅助设计（Computer-Aided Design，CAD）实体计算公共体积。检查包括同一运动组、使用相同材料和共用几何配方的零件，适用于发现螺杆穿壁、板卡切入支柱、连接器尾部碰撞等问题。

## 运行与读数

在工具根目录使用已安装 CadQuery 的 Python 环境。第一条命令检查[双面板样例](../assets/examples/io_fixture/)。第二条命令同时检查接口内部和跨实例的实体，再导出 STEP。构建使用新的输出目录。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
"$cad/bin/python" -B scripts/hardware.py check assets/examples/io_fixture --assembly-fit --strict
"$cad/bin/python" -B scripts/hardware.py build assets/examples/io_fixture \
  --out .local/scratch/panel-fit --assembly-fit --step --strict
```

成功时读取检查结果或构建清单中的 `assemblyFit`。双面板样例在细节档 2 下含 38 个实例和 391 个实体。CadQuery 2.6.1 实测有 289 对实体进入求交，涉及 46 对实例，未检出超过容差的体积交叠。候选数随模型细节和几何内核数值精度变化。

| 字段 | 解释 |
| --- | --- |
| `instances`、`solids` | 展开阵列和可独立选取的端口后，实际装入的实例和实体总数 |
| `instancePairs`、`candidates` | 进入求交的不同实例对数和实体对数。同一对实例可能有多对候选实体；挤压型材内部严格落入空腔的零件对自动剪枝并计入 `prunedVoidPairs`（数学等价无漏检） |
| `volumeToleranceMM3` | 单对实体公共体积的数值阈值，单位 mm³ |
| `ok`、`overlaps` | 是否通过及超限实体对。每条含 `first`、`second` 实例 ID、从零开始的 `firstSolid`、`secondSolid` 实体序号及 `volumeMM3` |

发现超限交叠时，命令停止，错误信息列出冲突总数及前几对实例。需要完整清单时，可在项目加载后调用 [`interference.inspect_fit(parts, root)`](../scripts/interference.py)。实体序号只适用于当前几何版本与细节档。跨版本定位使用实例 ID。计算失败、无效实体或空装配均不能给出通过结论。

## 几何与适用边界

1. 按 STEP 导出使用的零件几何和局部基准生成实体。保留导入 STEP 的原点与旋转。目录件保留分口、转角与后置方向。随后按实例 `at` 放到装配坐标。仅用于显示的丝印不进入实体求交。
2. 对实体的轴对齐包围盒做空间筛选，逐对计算不同实例的实体交集。孔内同轴且仅贴合的轴和套筒允许通过。若轴心偏移使轴切入套筒，则按相交体积判定。
3. 每对实体的公共体积超过 10⁻⁷ mm³ 即记录冲突。该阈值仅用于处理数值误差。零体积接触并不证明存在插拔余量。多条记录的体积可能包含同一空间，不宜相加作为总侵入体积。
4. 组件内部由[接口组件检查](component-library.md#检查范围)单独覆盖。分解过程由[空间与动作检查](assembly.md#空间与动作检查)核对。板端连接器是否具备实际承载板由 `mounting.check_board_support`（以及可选的 `assembly.checks` `boardSupport` 严格规则）单独报告；端板后方立柱是否侵入非配对开孔投影由 `mounting.check_cutout_bleed` 单独报告。静态求交本身不能确认紧固预载、材料压缩、热设计、EMC、加工公差或运动中的干涉。未提供配对插头、线束和工装时，应在评审中列明检查缺口。

旧版轻量示例为简化外观件，部分装饰条、导轨、螺钉和电子器件存在实体交叠。兼容读取保留原几何。主动启用跨实例检查将报告这些冲突。迁移时应依据实物资料补齐孔、台阶与接触界面，不应通过排除同组零件或提高阈值消除报告。
