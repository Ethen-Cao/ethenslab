---
name: technical-illustration
description: 绘制、重绘和审核技术原理说明图。适合信号分发与汇聚、处理流程、输入或输出切换、跨域分层、地址引用、耗时分解与预算、并行时间轴、独立指标对照，以及同一组位置的分步技术演示。生成可编辑 JSON、离线 SVG 和可选 PNG，兼容原有分层色带。板级接线、组件部署和调用时序另选对应图法。
---

# 技术原理示意图

先写一句读者能依据图面复述的结论。列出来源、对象、目标、条件、保持不变的部分及证据。沿用材料术语，区分示例、估算、实测和待核信息。

## 按技术关系选图

| 要解释的关系 | layout | 可编辑图源 |
| --- | --- | --- |
| 同一对象分送，部分支路有处理 | `fanout` | [原帧与裁剪](assets/examples/mixed-fanout.json) · [四方订阅](assets/examples/fanout-four.json) |
| 多源汇入，部分输入先筛选 | `aggregation` | [事件汇聚](assets/examples/preprocess.json) · [音区混音](assets/examples/aggregation.json) |
| 一个对象依次经历几个阶段 | `pipeline` | [视频处理](assets/examples/pipeline.json) |
| 互斥选择，切换前后位置一致 | `comparison` | [主备接管](assets/examples/input-switch.json) · [输出切换](assets/examples/comparison.json) |
| 多角色共享、隔离、汇聚或跨层直通 | `layered` | [音区共享](assets/examples/layered.json) · [三路汇聚](assets/examples/layered-merge.json) · [跨层直通](assets/examples/layered-bypass.json) |
| 一个字段引用描述表，表项再引用存储对象 | `references` | [调用消息与张量存储](assets/examples/tensor-references.json) |
| 可加总的构成、串行时间与总预算 | `metrics` | [单帧耗时](assets/examples/metrics.json) · [预算余量](assets/examples/budget.json) |
| 起止时刻、等待、跨帧重叠 | `intervals` | [串行与流水](assets/examples/intervals.json) |
| 独立对象的两期变化，各有自己的分母 | `paired` | [两种输入尺寸的 P95](assets/examples/paired.json) |

**原有图源保留原字段。省略 `layout` 继续走经典分层渲染器。** 五份历史图源的路径、默认尺寸和配色保持不变。先看[构图与成图](references/layout-patterns.md)。需要板卡、线束和物理接口时用系统硬件图，需要部署关系或消息先后时用相应架构图或时序图。

## 绘制与验收

1. 按[语义检查](references/semantic-rules.md)核对已知边界。单张图讲一个机制，先说明关键变化，再决定是否需要局部图。只有两个稳定状态时，禁止补画未经证实的过渡阶段。
2. 按[视觉规则](references/visual-language.md)安排输入、主要操作与结果。通常从左到右，多角色分层从上到下。保留原始参照、统一对照尺度。图标标对象，箭头标关系，形状和文字区分状态。
3. 复制合适的示例到作品目录。按[字段和命令](references/rendering.md)用 [render.py](scripts/render.py) 生成独立 SVG。讲解同一结构的不同路径时，用 `steps` 固定坐标，先交付完整图，再附单步视图。若模板无法准确表达特殊几何或关系，沿用相同规范绘制独立矢量图，保留真实拓扑。
4. 用 [validate.py](scripts/validate.py) 对照 JSON 和成图。正向追到终点，反向检查所有来源和中间操作。核实活动条件、数量、分母、资源占用、读写方向和图注。兼顾正文实际列宽与放大效果，检查字体回退、断线、拥挤和裁切。窄屏可拆图或提供放大入口。
5. 同版交付图源与成图。默认分离 JSON 与 SVG。检查标题、说明、隐藏元数据、路径和来源标记。Wiki 嵌入静态图，用相对路径和简短图题。审阅网页只供本地检查。

修改此技能后按[复核与维护](references/rendering.md#复核与维护)重绘、运行回归并目视审查。
