---
name: architecture-diagram
description: 根据文档或源码创建、修改、审阅独立 HTML 软件架构图及文章嵌入版。适用于 Android、QNX、Linux、多 OS/VM、软硬件协作与共享内存。重点核对部署、技术分层、进程归属和控制/数据路径。纯硬件接线图、一般业务流程和 PPT 另选对应工具。
---

# Architecture Diagram

交付可维护的 v2 JSON 和自包含 HTML。图内文字及无障碍说明使用英文，标识符保留原拼写。用公共 renderer、主题与固定字体生成，保留 24px 节点主名称。页面只包含标题、图和必要图例。除非用户要求，不改原文或已发布图。

在 ethenslab 中，此 Skill 只用于独立 HTML 交付或本地审阅。当前 Wiki 采用离线静态构建，插图按仓库的 `kb-source/AGENTS.md` 与 `builder/DIAGRAMS.md` 管理，正文中不嵌入 HTML、iframe 或脚本。

## 按任务读取

| 任务 | 优先读取 | 检查范围 |
| --- | --- | --- |
| 新图或重构 | [建模规则](references/modeling.md) 中的部署、角色和对应平台小节，下面选定的 JSON，[模型字段](references/schema.md#model-fields) | 先校验语义，再读[布局规则](references/layout.md)安排坐标 |
| 局部改动 | 原 JSON、变更涉及的规则和证据 | 保留已确认的名称、用户调整的走线及无关布局。改动归属或端点需重查语义，改文字或几何需重查整图碰撞 |
| 支持 iframe 的外部站点 | 另读[发布与窄屏适配](references/publishing.md) | 先测 iframe 可用净宽，再定总览与详图。独立原图无需文章宽度 |
| 仅审阅 | 目标模型、相关规则和[验收项](references/schema.md#validation-and-delivery) | 在临时目录复现问题，按影响报告，不覆盖用户文件 |
| 维护模板或脚本 | [构建与回归](references/schema.md#build-workflow)、相关公共源及模板 JSON | 统一重建，用 `build-examples.mjs --check` 复核同步，再验语义、脱敏、浏览器与文章适配 |

通过章节标题定位所需段落。用 JSON 学习结构，用渲染截图审查视觉效果。避免把内嵌字体和脚本的整份 HTML 读入上下文。无需读取无关 OS 示例或 `assets/legacy/`。

## 先确定技术事实

1. 确定粒度 `system` 或 `subsystem`、主视图 `layered` 或补充路径图 `dataflow`。默认 `technical`，明确要求来源或责任时才用 `origin` 或 `responsibility`。
2. 按真实部署选择 `single-domain`、`multi-domain` 或 `virtualized-soc`。保留同一目标平台已确认的承载关系。跨 VM 主图先确定 SoC 骨架，再展开每个涉及的 OS。单 VM 软件切片条件见[部署检查](references/modeling.md#deployment-gate)。
3. 逐项确认实体、所属域、技术角色、运行归属、来源和依赖。系统图允许真实子系统，子模块优先用进程、库文件、类或接口。内核文件接口用 `path · module`。职责放副标题。主链关键事实缺失且已有材料无法补足时再询问，其余停在已确认的父组件。
4. 大层次按技术依赖自上而下，省略无关层。同层围绕实际协调者安排依赖。Android 区分 Java System Services 与 Native Services。QNX 服务的专用辅助工具靠近调用者。跨层运行归属可用 `processRef`。
5. 控制、数据、配置和通知分别建边。跨进程标明已确认的通信机制。只确认依赖时用 `dependency`。共享内存只画一次，沿 `Producer → Buffer → Consumer` 排列实际读写者。按输入、输出方向安排硬件。

## Deployment skeleton reference

以下是用户指定的布局参考，适用于涉及这些域的系统级或跨 VM 主图。可以省略无关部分；参与的对象必须保持图中的包含、并列和上下关系。括号中的 OS 角色及硬件清单是可选示例，按目标平台的实际名称、归属与证据选择，不要求全部出现。

```txt
+-------------------------------------------------------------------------------+    +-------------------+
|SoC                                                                            |    |                   |
|                                                                               |    |                   |
|  +---------------+  +--------------------------+  +------------------------+  |    |                   |
|  |               |  |           PVM            |  |          GVM           |  |    |                   |
|  |               |  |    (QNX/Linux Cluster)   |  |     (Android IVI)      |  |    |                   |
|  |               |  +--------------------------+  +------------------------+  |    |                   |
|  |      TEE      |  +------------------------------------------------------+  |    |    Vehicle MCU    |
|  |  (TrustZone)  |  |                 Hypervisor                           |  |    | (Independent Dom) |
|  |               |  |               (hosts: ["pvm", "gvm"])                |  |    |                   |
|  +---------------+  +------------------------------------------------------+  |    |                   |
|                                                                               |    |                   |
|  +-------------------------------------------------------------------------+  |    |                   |
|  |                               Hardware                                  |  |    |                   |
|  |      (SoC eMMC、Network、CPU、Memory、GPU、NPU、VPU、DPU、aDSP、A2B,etc.)  |  |    |                   |
|  +-------------------------------------------------------------------------+  |    |                   |
+-------------------------------------------------------------------------------+    +-------------------+
```

SoC 包含参与的 TEE、并列 PVM / GVM、承载它们的 Hypervisor 和下方 Hardware；Vehicle MCU 是 SoC 外的独立域。Hypervisor 仅跨越其承载 VM 的左右边界，MCU 外框与 SoC 顶底对齐；各 VM 的内部软件仍须按技术层次自上而下展开。

## 选择模板

每个模板只在标注的范围内使用。跨 Android / QNX VM 的图组合参考多域、Android、QNX 三份 JSON。不要复制无关域、可选层或示例中的业务实体。

| 类别 | 模型源 | 可复用的内容 |
| --- | --- | --- |
| 平台骨架 | [多域](assets/models/multi-domain-system.json) | SoC、VM、Hypervisor、共享硬件和独立 MCU 的相对位置 |
| 平台骨架 | [Android](assets/models/android-system.json) | Core / Car API 同层，Java 服务、Native 服务、库、ART 和 HAL |
| 平台骨架 | [QNX](assets/models/qnx-system.json) · [Linux](assets/models/linux-system.json) | 服务内部依赖、资源管理器及内核边界，按需展开 |
| 技术案例 | [AAOS 音频](assets/models/aaos-audio-overview.json) · [进程与库](assets/models/process-library-subsystem.json) | 进程、实现实体、IPC 与接口 |
| 布局小样 | [QNX OTA](assets/models/qnx-ota-services.json) | 服务协调者、工具启动、库的运行归属和 IPC |
| 技术案例 | [共享内存](assets/models/shared-memory-io.json) · [最小模型](assets/base-model.json) | 输入与输出、数据与通知、简单依赖 |
| 布局小样 | [多域与 TEE](assets/models/soc-vm-mcu-layout.json) · [连线与容器](assets/models/layout-primitives.json) | 只参考几何、端点、跨线弧和分支 |

技术案例只对本例的来源、版本和范围负责。平台骨架提供分层参考，布局小样不能证明组件存在。普通任务移除模板的 `meta.exampleKind` 和 `specimen`，换用目标系统的证据。

## 建模、排版与验收

在 skill 目录执行。新图先写同一份模型中的部署、容器层级、实体与边，可暂缺 `canvas`、坐标和走线。通过语义检查并核对主链证据，再补齐几何。保持稳定 ID，无需维护两份模型。

```bash
node scripts/validate-model.mjs model.json --semantic
# 完成布局后，构建器会再次执行完整校验
node scripts/build-diagram.mjs model.json diagram.html
node scripts/check-publication.mjs diagram.html
node scripts/verify-examples.mjs --input diagram.html --output /tmp/diagram-qa
```

- 先对齐主链和入口，再规划通道、支路与标签。独立端口居中，多端口按来向排序。消除可避免的交叉，保留真实跨线弧。线条、箭头和跨线弧避开标题文字，复查比例提示和截图。
- 默认 `original` 保留原始尺寸。文章另建 `--presentation article`，用 `verify-article.mjs` 验证实际嵌入宽度，节点至少 18px、其余至少 14px。低于门槛先重排，必要时提供窄版总览与独立详图。
- 完整来源留在本地模型。HTML 只保留匿名证据引用。项目有禁用词时，构建和发布检查都加 [`--deny-file`](references/publishing.md#publication-checks)。人工复核可见文字、标识符、文件名及无障碍描述。
- 报告源模型和 HTML 位置、模式、实际测过的宽度、自动检查及技术与目视复核结果。`needs-review` 逐项处理，`failed` 修复后再验。说明未核实的范围与省略项。未检查浏览器或实际站点时明确标注。
