# 车载插头与局部线束

[线端件生成器](../scripts/vehicle_harness.py)将每个选定插口建成独立的插头和一段线缆。共壳插座可逐腔插拔。端子位置、接触面和护套尺寸均属外观示意，模型精度为 `proxy`。接入位置不代表通道已启用，线色不代表电气定义。

## 选择插口

从 Skill 根目录运行[双板示例](../scripts/vehicle_demo.py)。每条命令使用新目录。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
python3 -B scripts/vehicle_demo.py .local/projects/cockpit/empty/src
python3 -B scripts/vehicle_demo.py .local/projects/cockpit/partial/src --plug M1_1 M2_2 M4_3 P1 P2 M8
python3 -B scripts/vehicle_demo.py .local/projects/cockpit/detail/src --plug P1 P2 M1_1 M2_2 M4_3 --long-leads
python3 -B scripts/vehicle_demo.py .local/projects/cockpit/full/src --all-ports
python3 -B scripts/vehicle_demo.py .local/projects/cockpit/detached/src --plug M2_1 M2_2 M2_3 M2_4 --gap 12
"$cad/bin/python" -B scripts/hardware.py check .local/projects/cockpit/partial/src --strict --interference --assembly-fit
```

| 示例位置 | 线端件 | 可见结构 |
| --- | --- | --- |
| P1、P2 | 12 位混合插头、40 位双排插头 | 黑色或白色外壳、锁扣、不同线径和分束绑带 |
| P3、P4 | 带屏蔽的车载插头 | 金属前端、握持筋、防折护套 |
| P5 | Type-C 外形插头 | 扁圆口、注塑外壳和护套 |
| P6、M2、M3、M4、M6、M7 | 四联座中的独立同轴接头 | 金属套筒、压接段和防折纹 |
| M1 | 双联座中的独立差分插头 | 屏蔽外壳、锁止舌和线缆编织纹 |
| M5、M8 | 内退式扁口插头 | 加长前段、握持筋和线缆编织纹 |

`--all-ports` 选中全部插口，与 `--plug` 互斥。单口使用壳体 ID。多口使用 `ports[].id`。面对未旋转的前面板，四联座的 `_1` 至 `_4` 分别为左上、右上、左下和右下，双联座的 `_1`、`_2` 分别为左、右。翻转或后置时编号随零件移动。示例有 14 个插座，共 33 个可独立选用的插合位置。

长线特写使用 `--long-leads`。插合时各线段沿插拔轴延伸至距面板 165 mm 的截面，12 位和 40 位插头的导线分别收拢为两束和四束。斜视镜头以插座为取景中心，让线束尾端延伸到画面之外。长线同时改变 GLB 与 STEP 的实体范围，整机和爆炸图可保留默认短线。

## 自定义装配

在展开 `ports` 之前调用 `harness_parts(parts, selected, gap=0, extended=False)`，将返回数组并入原始 `assembly.parts`。空列表保留空座。一个调用中的全部插头沿各自插拔轴后退相同的 `gap`，单位为 mm。零间距表示插头前端抵达模型接触平面。插座必须显式填写 `at`，装配默认值应提供 `source` 和 `revision`。每个输出件以 `plug_` 加原 ID 命名，最长 60 字符。移动插座或更改 `roll`、`rear` 后，需根据原始列表重新生成线端件。

含线端件的装配须在 `presentation.groups` 声明 `harness` 分组。示例先沿负 Y 方向拔出线端件，再分离板卡。前后面板同时带线时，应分别设置分组和相反的拔出方向。检查空座的插拔预留空间时使用 `mating`，检查带线模型时在相应插座移除这一占位声明，并执行实体交叠检查。

精细模型在 LOD 2 下显示编织表纹。表纹与印字共用非结构细节通道，仅进入 GLB 和派生画面。插头壳、线段、防折护套和绑带参与实体检查。线缆局部模型用于评审接头外观，未模拟锁舌弹性、真实插入行程、导通、线束弯曲半径或车辆走线。
