---
title: "AAOS Audio设计原理与应用 04 音频属性与车载上下文模型"
description: "说明 AudioAttributes 如何映射到 CarAudioContext，以及用途、内容、策略和设备之间的关系。"
date: 2026-10-23T12:00:00+08:00
weight: 4
tags: ["Android", "AAOS", "Audio", "Android 16"]
ShowToc: true
TocOpen: true
draft: false
isCJKLanguage: true
url: "/android-automotive-os-dev/caraudio/04-audio-attributes-and-contexts/"
categories: ["音频与语音"]
series: "CarAudio"
source_baseline: "android-16.0.0_r4"
source_verified: "2026-12-09"
---

一个“请向右转”的提示同时具有几种特征：它用于导航，内容是语音，可能只需要短暂播放，通常要在驾驶员所在区域可听见。系统不会仅凭音频采样内容推断这些特征。应用提供属性，车载层把属性转换成上下文，再由配置和策略决定焦点、音量与输出。

`AudioAttributes` 与 `CarAudioContext` 是这条转换链的两层语义。前者是 Android 音频请求的描述，后者是车载管理模型中的归类。context 既不是播放器，也不是扬声器；修改 context 映射会影响策略理解，但不会凭空创建物理音频通路。

## 一、结论：context 是“用途集合”，不是 usage 别名

默认 `CarAudioContext` 把多个 usage 归入一个管理分类：

| context ID | 名称 | 默认包含的 usage（示例） |
|---:|---|---|
| 1 | `MUSIC` | UNKNOWN、GAME、MEDIA |
| 2 | `NAVIGATION` | ASSISTANCE_NAVIGATION_GUIDANCE |
| 3 | `VOICE_COMMAND` | ASSISTANCE_ACCESSIBILITY、ASSISTANT |
| 4 | `CALL_RING` | NOTIFICATION_RINGTONE |
| 5 | `CALL` | VOICE_COMMUNICATION、CALL_ASSISTANT 等 |
| 6 | `ALARM` | ALARM |
| 7 | `NOTIFICATION` | NOTIFICATION、NOTIFICATION_EVENT |
| 8 | `SYSTEM_SOUND` | ASSISTANCE_SONIFICATION |
| 9 | `EMERGENCY` | EMERGENCY |
| 10 | `SAFETY` | SAFETY |
| 11 | `VEHICLE_STATUS` | VEHICLE_STATUS |
| 12 | `ANNOUNCEMENT` | ANNOUNCEMENT |

这些 ID 定义在 `CarAudioContext.java:78` 起。**context 是策略管理单位，不是 usage 的另一种拼写。** 多个 usage 可以落到同一 context；同一个 context 在不同音区、不同配置中可以对应不同设备和音量组。

## 二、源码地图

| 层 | 类/方法 | 作用 | 源码锚点 |
|---|---|---|---|
| 模型 | `CarAudioContext` | context 定义、属性映射、系统 usage | `packages/services/Car/service/src/com/android/car/audio/CarAudioContext.java:53` |
| 模型 | `CarAudioContextInfo` | 单个 context 的属性集合与名称 | `.../CarAudioContextInfo.java:39` |
| 映射 | `getContextForAudioAttribute()` | 属性 → context（支持 zoneId） | `.../CarAudioContext.java:587` |
| 非核心路由 | `AudioAttributesWrapper` | 以 system usage 作为比较键 | `.../CarAudioContext.java:898` |
| 核心路由 | `CoreAudioHelper.getStrategyForAudioAttributes()` | 属性 → ProductStrategy | `.../CoreAudioHelper.java:79`、`116` |
| 配置 | `CarAudioZonesHelperImpl.loadCarAudioContexts()` | 默认或自定义 context 装配 | `.../CarAudioZonesHelperImpl.java:366` |
| 配置 | `parseCarAudioContexts()` | 解析 `<oemContexts>` | `.../CarAudioZonesHelperImpl.java:377` |
| 焦点 | `FocusInteraction.getFocusInteractionLocked()` | 默认矩阵使用 legacy context 分类 | `.../FocusInteraction.java:446` |
| 路由 | `CarAudioDynamicRouting` | 用 usage 构建 `AudioMixingRule` | `.../CarAudioDynamicRouting.java:136` |

## 三、usage 与 content type 的分工

- `usage` 描述“为什么播放”：媒体、导航、通信、提示。
- `content type` 描述“内容性质”：音乐、语音、提示音。
- 两者相互补充，不能替代。

同为 speech 的有声书和导航播报，应根据用途选择不同 usage；同为媒体用途的音乐和播客，可以有不同的 content type。用途通常进入路由和 context 选择；内容类型还可能进入渐变、执行等条件。

`AudioAttributes` 还包含 flags、tags 等信息，但不能假定所有消费方都比较全部字段。某些路径只看 usage，另一些路径依赖更丰富的策略匹配。调试时应问“当前这一层如何比较属性”，而不是看到属性对象里有 tag，就认为它必然改变动态路由或默认焦点交互。

## 四、非核心路由：只比较 system usage

非 core routing 分支使用 `AudioAttributesWrapper` 作为映射键。它的默认比较只检查 `getSystemUsage()`，`hashCode` 也使用相同语义，见 `CarAudioContext.java:898`。因此：

- 两个都使用 `USAGE_MEDIA` 的属性对象，即使 content type 或 tag 不同，在 context 查找中仍可能被视为相同用途。
- 若产品想把两种媒体内容分到不同设备，仅加一个自定义 tag 不足以证明传统动态路由能区分它们；必须查看具体路由规则是否消费该字段。
- 当前 `CarAudioDynamicRouting` 构建普通规则时使用 `RULE_MATCH_ATTRIBUTE_USAGE`，见 `CarAudioDynamicRouting.java:136`。

反过来，不同对象匹配到相同 context，不意味着它们的一切行为都一样。后续 fade 配置、执行模块仍可能读取 content type 或完整属性。系统采用分层判断，不能把某一层的相等关系推广到全部音频栈。

## 五、核心路由：属性 → ProductStrategy → context

启用 core routing 时，`CarAudioContext.getContextForAudioAttribute(attributes, zoneId)` 调用 `CoreAudioHelper.getStrategyForAudioAttributes(attributes, zoneId)`。只有返回有效 strategy，且该 ID 在 context 名称表中存在，才返回对应 context；否则为 `INVALID`，见 `CarAudioContext.java:587` 与 `CoreAudioHelper.java:116`。

```mermaid
flowchart TD
    A[AudioAttributes] --> B{core routing 启用?}
    B -- 否 --> C[AudioAttributesWrapper\n只比较 system usage]
    C --> D[context ID 或 INVALID]
    B -- 是 --> E[CoreAudioHelper.getStrategyForAudioAttributes]
    E --> F{strategy 有效且名称已知?}
    F -- 是 --> G[context ID]
    F -- 否 --> H[INVALID]
```

自定义 context 也与此配套：core routing 模式会按 context 名称查找 product strategy，把 strategy ID 作为 context ID，并验证非默认 strategy 支持所声明的属性；默认 strategy 有兜底例外。找不到策略时解析报错，见 `CarAudioZonesHelperImpl.java:377` 起的自定义 context 解析。

这意味着产品策略中的名称、属性规则与 Car 配置中的 context 必须共同维护。只改一侧会导致启动失败或匹配不符，不能把它当普通 UI 文案重命名。

## 六、默认 context 与自定义 context

`loadCarAudioContexts()` 的行为：

- 配置版本低于 3，或没有 `<oemContexts>` 时，使用 `CarAudioContext.getAllContextsInfo()` 的默认定义；
- 有自定义 context 时，把解析出的 `CarAudioContextInfo` 加入列表，再构造 `CarAudioContext`。

`parseCarAudioContexts()` 解析 `<oemContexts>` 下的条目，每个条目包含名称、ID 和属性集合，见 `CarAudioContext.java:199` 与 `CarAudioZonesHelperImpl.java:366`。

但“配置中有哪些 context”不等于“所有策略表都自动支持任意扩展”。一个容易忽略的例子是默认焦点交互：`FocusInteraction` 根据 requested usage 和 holder usage 调用 `getLegacyContextForUsage()`，再查交互矩阵，见 `FocusInteraction.java:446`。**为路由创建新 context 后，不能未经验证就宣称它获得了独立的默认焦点优先级。**

如果产品需要更细的并发策略，应评估 OEM 焦点扩展等正式入口，并保证路由分类与焦点分类能解释同一场景。两个分类不必完全相同，但差异应有设计理由。

## 七、system usage 的边界

部分车载用途属于 system usage。`CarAudioContext.getAudioAttributeFromUsage()` 会判断用途类型，分别调用 `setSystemUsage` 或普通 `setUsage`，见 `CarAudioContext.java:604`；`getSystemUsages()` 在 `CarAudioContext.java:354` 返回系统用途集合。

普通应用不能把这段服务内部构建逻辑照搬成“任意使用系统告警用途”的方案；API 可见性与调用权限也是契约的一部分。系统组件定义车辆提示时，应先确定声音真正所属语义，再决定由哪个具备能力的组件发出。不能为了确保响亮就把普通通知声明成紧急用途；这会改变抢占关系、静音、焦点执行和设备选择。

关键提示在整车中的实现还可能包含 Android 之外的音源。AudioControl HAL 的焦点与元数据接口可以参与协调，但物理产生路径可能不同。context 模型用于描述与协作，不能据此推导所有车辆声音都由 Android 播放器生成，见[外部音源]({{< relref "/domains/caraudio-20-external-audio-sources.md" >}})。

## 八、context、音量组与设备的关系

配置把 context 关联到音区配置内的设备，再由音量组管理相关设备：

- 多个 context 可以共享一个音量组，也可以分到不同组；
- 同一种 context 在不同音区中可以对应不同设备；
- 同一个音量组可以覆盖多个 usage，因此用户调音量时可能影响多类声音；
- 同一设备可能承载多个 context，硬件无法按 context 独立衰减时，duck 粒度受设备限制。

设计时应先定义体验需求，再选择组合，而不是默认每个 context 都需要一根独立 bus。评审要同时考虑独立路由、独立音量、并发混音和 duck 粒度，不能只看一张“用途 → 地址”的映射表。

一个后排耳机场景可以说明这些关系：视频仍是媒体用途，不必创建“后排媒体 usage”；空间分离由用户和音区决定。耳机接入可能改变当前 zone config，但不需要改变应用 content type。应用保持稳定语义，设备变化由平台管理。

## 九、如何验证一份声音分类

按“属性 → context → 音区 → 音量组 → 设备”逐步记录输入和输出：

1. 从应用日志或播放配置取得 `AudioAttributes`（usage、content type、flags、tags）。
2. 查 `getContextForAudioAttribute()` 的结果；非核心路由还要确认是否只按 system usage 匹配。
3. 查该 context 所属音区、当前 zone config 和音量组。
4. 查轨道实际选择的 output/device。
5. 最后才看硬件增益和实际可闻输出。

验证矩阵建议包含：

| 用例 | 目的 |
|---|---|
| 同 usage、不同 content type | 观察 context 是否只按 usage 归类 |
| 不同 usage、同 context | 观察 context 聚合是否符合设计 |
| 同 context、不同音区 | 观察空间隔离 |
| 自定义 context + core routing | 观察名称/策略一致性 |
| 未知/不支持属性 | 观察 INVALID 与回退行为 |

对于自定义 context，增加“改核心策略名称但不改 Car 配置”的用例：应在启动/解析阶段暴露不匹配，而不是悄悄选择默认路由。能出声不是分类正确的充分条件。

### 失败模式矩阵

| 症状 | 第一证据 | 更可能的层 | 下一步 |
|---|---|---|---|
| 导航与音乐互相打断 | 请求/播放器 side 的 usage | 分类/焦点 | 确认导航是否误用 `USAGE_MEDIA`，再查矩阵 |
| 同一 usage 没有分到预期设备 | core routing 是否启用、ProductStrategy | 路由 | 查 strategy 名称、属性规则与 context 映射 |
| 自定义 context 启动失败 | `<oemContexts>` 与 strategy 名称 | 配置 | 对照名称、ID、属性集合，不要只看 XML 语法 |
| 改 tag 后路由不变 | 规则匹配字段 | 非核心路由 | 传统动态路由只按 system usage 匹配 |
| 新 context 没有独立焦点行为 | `FocusInteraction` 的 legacy context | 焦点 | 评估 OEM 焦点扩展，不要假设路由分类自动生效 |

## 十、分类变更的影响评估

新增一种声音时，先判断是否真的需要新语义：

- 只是同一媒体用途在另一个座位播放 → 用音区维度；
- 只是内容从音乐变成语音 → 先考虑 content type；
- 要求不同并发关系或独立音量 → 再检查已有 context 能否表达；
- 过早增加自定义分类，会让应用、策略和测试共同承担额外维护成本。

合并两个 context 也不只是减少配置行数。合并后可能共享音量控制，默认焦点判断也可能继续按原 usage 分类，产生“路由看起来合并，焦点行为仍不同”的结果。评审应分别列出路由、音量、焦点和执行约束的变化。

每种声音建议建立一条语义记录：实际使用场景、属性构建位置、焦点请求属性、播放器属性、预期 context、异常回退。特别要检查“焦点层设置了正确用途，第三方播放器内部却继续使用默认媒体属性”的情况；只有两处输入一致，端到端语义才成立。

## 十一、一个导航分类错误的完整分析

假设导航播报使用 `MEDIA`，音乐也使用 `MEDIA`，产品默认 MUSIC 对 MUSIC 互斥。现象是“导航一来音乐彻底停止”，开发者可能先怀疑 duck 实现。但在焦点入口，两份请求已经被归到同一种媒体交互，系统根本没有按导航对音乐的关系作决策。

修复顺序：

1. 修正导航播放和焦点请求的属性一致性；
2. 重新验证导航请求类型（`MAY_DUCK`/`TRANSIENT`）；
3. 检查音乐是否声明 `pause-on-duck`；
4. 再验证产品 duck/fade 配置。

不要直接修改交互矩阵让所有媒体并发；那会连带改变两款音乐应用的抢占行为，扩大问题范围。context 模型的意义不是增加一层名称，而是把应用用途转换成可复用的座舱策略语言。

## 十二、小结

`AudioAttributes` 描述一次播放的语义，`CarAudioContext` 把它归入可管理的策略分类。非核心路由通常只按 system usage 匹配；核心路由通过 ProductStrategy 建立属性与 context 的显式关联。自定义 context 影响路由，但不自动改写焦点矩阵、音量组或硬件能力。

下一篇文章讨论音区、用户和乘员映射：context 回答“这是什么声音”，身份链回答“这是谁的声音、在哪个空间播放”。

<!-- series-navigation -->
## 系列导航

[系列目录]({{< relref "/domains/caraudio-guide.md" >}})

[上一篇：应用如何接入车载音频]({{< relref "/domains/caraudio-03-application-contracts.md" >}})

[下一篇：多音区与多用户]({{< relref "/domains/caraudio-05-zones-users-and-occupants.md" >}})