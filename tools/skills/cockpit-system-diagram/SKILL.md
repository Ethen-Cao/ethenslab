---
name: cockpit-system-diagram
description: 使用原生可编辑 draw.io 绘制、重构或审核智能座舱系统架构图、硬件连接图和子系统信号链。适用于 ECU、板卡、SoC、摄像头、显示、音频、供电和车载网络的物理边界、端口与方向核对，支持图标和纯方框两种模式。软件分层、VM 部署和调用时序应另选对应视图。
---

# Cockpit System Diagram

交付可编辑的 `.drawio` 和经过目视检查的预览。默认图内英文，实体和接口保留已确认的拼写。用户只要求评审时，按影响程度说明证据、后果和修正建议，保留原文件。下述尺寸和配色是本 Skill 的制图约定。

## 确定图要表达的信息

1. **系统上下文**画出系统边界、外部设备、对端控制器和接口。**硬件连接**进一步展开芯片、板卡、接插件、物理链路、供电与控制。**子系统工作原理**围绕实际信号流展开。软件进程、驱动 API、虚拟机部署和内存帧布局另图说明。
2. 对照目标版本的资料，沿每条主链记录源端口、经过的物理器件、目的端口、方向、参数与依据。区分图纸设计、配置启用、实测结果和示例假设。关键矛盾先核实，缺资料时在相应位置标 `Unverified` 或明确省略范围。模板中的型号、速率、连接器、管脚与功能组合均不能作为项目证据。
3. 使用已有图时先核对 XML、手调位置、当前模式和连接。保留有效 ID 与父子关系，局部修改。不得从旧脚本覆盖用户编辑。另存临时副本验证移动和往返。
4. 涉及对外提供或脱敏时，按用户与项目要求确定可保留的内容。内部证据清单单独保存。别名需说明是示意编号。清查可见内容、图源隐藏字段及导出附件，详见[原生工作流](references/native-workflow.md#公开与脱敏)。

## 模板与参考

绘制、重构或检查前阅读[视觉与信号规则](references/visual-contract.md)及[原生工作流](references/native-workflow.md)。[tokens.json](assets/tokens.json) 是布局和样式的参数来源。脚本及字体均在本 Skill 内。所有相对路径以本目录为起点。

- 新图默认选 [icons 图标模板](assets/cockpit-hardware-symbols.drawio)。已有图沿用原模式。要求纯方框、无图标时使用 [plain 模板](assets/cockpit-hardware-blocks.drawio)，取消图标与占位，同页统一模式。
- 复制实际需要的原生子树，保留字体、端口、图例和引用关系。只看对应页的预览。两种模式都包含以下五页。

| 页 | 用途 | icons | plain |
| --- | --- | --- | --- |
| 1 | 器件符号、标题、型号 | [器件](assets/previews/01-symbols.png) | [方框](assets/previews/plain/01-symbols.png) |
| 2 | 物理边界、功能组、对端 ECU、线型与图例 | [连接](assets/previews/02-connections.png) | [连接](assets/previews/plain/02-connections.png) |
| 3 | 同一板卡上的 SoC 和外部 DSP，音频主链与管理总线 | [音频](assets/previews/03-audio-example.png) | [音频](assets/previews/plain/03-audio-example.png) |
| 4 | 按已知物理形态选择接插件 | [接插件](assets/previews/04-connector-symbols.png) | [接插件](assets/previews/plain/04-connector-symbols.png) |
| 5 | 多通道入口、对齐的芯片列、展开处理器、双向物理网络 | [Camera](assets/previews/05-camera-example.png) | [Camera](assets/previews/plain/05-camera-example.png) |

若本机存在 `.local/system-reference.drawio`，可按授权参考既有总图的物理归属与链路组织，保留该图原貌。没有本机资料时直接使用两套模板。新图优先参照第 5 页的展开端口和边界画法，不照搬示例系统的硬件参数。

## 布局和信号

- **先画真实关系**。先定物理边界、直接连接者和端口顺序，再优化交叉、折线与对齐。外置 DSP 可以与 SoC 在同一板上，麦克风与扬声器围绕实际音频链布局。一个实体只画一次。实体容器和虚线功能组分开表示。
- **再按角色组织列**。同一列的普通器件以最长内容定宽并按 16 px 取整。单独的卡片与紧凑接插件按 8 px 取整。图标版普通器件及紧凑接插件高 80 / 48 px，纯方框版高 64 / 32 px。三路入口可用 72 px 端子容器。面板接插件贴齐所属实体边界。
- **按实际端口展开 SoC 或 MCU**。浅底、顶部标题区、边缘硬件子端口。端口和接插件均应随其所有者移动。普通 DSP、桥接芯片或电源芯片保持标准高度。新图按[原生字段表](references/native-workflow.md#原生字段)声明适用的端口、通道和线型信息。
- **线色表示信号族，粗细表示主次**。高速视频、音频和骨干网络主链 2.4 px，管理、使能及供电辅线 1.5 px。单向、双向和方向未知分别使用单箭头、双箭头和无箭头。线上放协议或速率，线下补通道和复用说明。参数用等宽字体。图例分组列出实际使用的信号族及方向、预留等语义。

## 渲染前的架构核查

1. **逐线追踪**。核对接插件内外物理通道的数量、身份和顺序。双向线只计一次。区分线缆、虚拟通道、视频流与会话。预留口只标端口，已确认布线的预留链路画虚线并标 `Reserved`，图例说明其含义。区分 Optional 和 DNP。
2. **检查方向与复用**。参照[复合链路](references/visual-contract.md#复合链路)。核对同轴供电的各个注入点及负载，区分以太网全双工连接和媒体流向。显示视频、反向触控与中断按实际接口标注。共享总线有真实连接点，独立输入不能合并。
3. **核实控制面与容量**。逐颗确认相关的控制、管理和回读路径，统一注明未展示的支路。分段核对线束和板内接口、代际、速率及单位。需要评估带宽时说明有效像素、压缩码率、标称线速和有效载荷上限各自的口径。器件能力不能证明实际启用配置。
4. **核实范围**。标题涵盖实际链路，采集与显示同页时可用 `Camera & Display`。区分事实和估算。未确认的串行链路不能由显示分辨率或压缩比反推。

## 验收与交付

在 Skill 目录运行 `python3 -B scripts/check-drawio.py /absolute/path/result.drawio`。逐页查看错误、警告、双侧通道 `connectorChannels` 和单侧接口 `singleSidedChannels`。核对缺失项，不能靠删除元数据通过校验。旧图中未声明的约束需人工补查。

按[原生工作流](references/native-workflow.md)实际渲染，在目标阅读宽度和 100% 局部查看缩放、端口落点、文字、线型和图例。密集系统图缩小后难读时，保留完整图并补充关键链路简图。检查原生保存往返，在临时副本移动处理器与物理边界。交付时说明已验证内容、未确认参数及未完成的检查，不将图形校验描述为硬件验证。

## 维护本 Skill

变更参数、符号或结构时同步更新 tokens、生成器、校验、两套模板及预览。在临时副本中生成并验证，再替换本次维护的资产。模板生成器只维护示例库。保留原始系统总图和用户手调文件。

```bash
node scripts/build-template.mjs --style icons --output assets/cockpit-hardware-symbols.drawio --overwrite
node scripts/build-template.mjs --style plain --output assets/cockpit-hardware-blocks.drawio --overwrite
python3 -B scripts/test-check-drawio.py
python3 -B scripts/audit-templates.py --render /absolute/path/new-review-directory
```

`--render` 要求新目录。逐页检查导出的 PNG 后，将 `icons/*.png` 同步到 `assets/previews/`，将 `plain/*.png` 同步到 `assets/previews/plain/`。再运行 `python3 -B scripts/audit-templates.py` 离线重建比对。安装到其他位置后从安装目录复跑，确认不依赖外部工作文件。
