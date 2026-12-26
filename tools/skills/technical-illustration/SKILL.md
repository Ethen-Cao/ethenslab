---
name: technical-illustration
description: 绘制、改绘或审核技术原理示意图。用于解释信号分发、多源汇聚、处理步骤、前后状态、跨区共享与隔离、指标分解。支持轻量技术课件风格和原有分层色带，保留可编辑 JSON 与独立 SVG。板级接线、组件部署和调用时序另选对应图法。
---

# 技术原理示意图

先写下读者看图后能独立复述的技术结论。每张图集中说明一件事。语言和术语沿用用户的材料，区分已知事实、示意假设与尚未确认的实现。

## 选构图

| 要解释的机制 | 新图的 `layout` | 可编辑示例 |
| --- | --- | --- |
| 一个来源，多种去向或处理结果 | `fanout` | [同帧分送](assets/examples/fanout.json) · [四方订阅](assets/examples/fanout-four.json) |
| 多路同时汇入一个处理点 | `aggregation` | [音区混音](assets/examples/aggregation.json) |
| 一个对象依次经历多个阶段 | `pipeline` | [视频帧处理](assets/examples/pipeline.json) |
| 同一对象在切换前后的活动路径 | `comparison` | [耳机与头枕](assets/examples/comparison.json) |
| 需要同时追踪多个角色、处理域或隔离边界 | `layered` | [共享节目与本地提示](assets/examples/layered.json) |
| 数量构成、串行耗时与阶段边界 | `metrics` | [单帧耗时](assets/examples/metrics.json) |

新图优先采用能讲清机制的最简单构图。已有图源保留原有字段。**省略 `layout` 会走经典分层渲染器**，五份历史图源的路径、默认尺寸和配色不变。读[新旧构图与成图](references/layout-patterns.md)选择起点，需要迁移时按[图源与命令](references/rendering.md)操作。

## 作图流程

1. 按[语义检查](references/semantic-rules.md)列出来源、操作、终点、活动条件与不变量。带数字的结论先核实单位、分母和观测范围。逻辑关系不推导物理接线、缓冲区复制次数或实时性。
2. 按[视觉规则](references/visual-language.md)确定唯一重点和阅读方向。通常左侧输入，右侧结果。分层图按角色分列、自上而下。前后状态共用尺度。用实际可辨识的结果展示变化，例如同一场景的裁剪与叠加。
3. 复制所选 JSON 到作品目录并修改。用 [render.py](scripts/render.py) 离线生成可独立阅读的 SVG，必要时另出 PNG。若模板无法准确表达回路、控制范围、异构分支或特殊几何，保留真实拓扑，按相同规则绘制独立矢量图。用户指定格式时沿用其格式。
4. 用 [validate.py](scripts/validate.py) 核对模型和导出件。逐路正反追踪，核对启用状态、分支数、操作符、图注与数量关系。在实际使用宽度复核字形、接点、空白与阅读顺序。窄屏装不下时拆图或提供原图放大入口。
5. 交付同版图源和成图。去掉参考课件标识、私有路径和无关元数据。嵌入正文时用相对路径和描述性图题，避免与图内文字重复。

板卡、线束、接口的物理连接应使用硬件系统图。进程部署、软件组件与调用时序分别按对应的架构图或时序图表达。需要多种视图时分别绘制，保持术语与边界一致。
