---
title: "AAOS Audio设计原理与应用 08 车载音频焦点仲裁"
description: "沿外部音频策略理解 AAOS 的互斥、并发、延迟请求和焦点恢复。"
date: 2026-10-23T12:00:00+08:00
weight: 8
tags: ["Android", "AAOS", "Audio", "Android 16"]
ShowToc: true
TocOpen: true
draft: false
isCJKLanguage: true
url: "/android-automotive-os-dev/caraudio/08-audio-focus/"
categories: ["音频与语音"]
series: "CarAudio"
source_baseline: "android-16.0.0_r4"
source_verified: "2026-12-09"
---

音乐正在播放时，另一款音乐应用请求播放，原应用通常失去焦点；导航插播时，音乐却可能继续保持焦点并降低声音。两种现象说明，车载 audio focus 不是一个永远只允许单一持有者的锁。它管理的是带有用途、请求类型和音区信息的播放关系。

AAOS 通常通过 CarAudioService 注册的外部音频策略处理焦点。Android 通用入口仍负责接收请求，但车载层在音区内决定互斥、并发或拒绝，再把结果送回应用。焦点结果与真正的出声、duck、fade、强制静音分别由相关机制执行，不能把它们统称为一次“抢焦点”。

## 一、结论：焦点是关系，不是单一锁

当前基线的焦点模型至少包含五种关系：

| 关系 | 代码载体 | 含义 |
|---|---|---|
| 持有 | `CarAudioFocus.mFocusHolders` | 当前被授予焦点的请求 |
| 等待/被阻塞 | `CarAudioFocus.mFocusLosers` + `FocusEntry.mBlockers` | 暂时失焦、仍可能恢复的请求 |
| 延迟 | `CarAudioFocus.mDelayedRequest` | 允许延迟的永久 GAIN 请求，等待后重新评估 |
| 被压低 | `FocusEntry.mIsDucked` | 仍持有焦点，但被要求降低音量 |
| 永久移除 | 从 holders/losers 删除 | 永久 LOSS、abandon 或进程死亡 |

这五种关系解释了一个常见误判：**焦点丢失不等于声音立即停止，焦点授予也不等于声音已经输出。** 前者取决于应用是否处理 LOSS、是否启用 fade/duck、是否被强制执行；后者取决于播放器、路由、音量和 HAL。第 09、10 篇分别展开执行链。

## 二、源码地图

| 层 | 类/方法 | 作用 | 源码锚点 |
|---|---|---|---|
| 应用 API | `AudioManager.requestAudioFocus()` | 应用请求入口 | `frameworks/base/media/java/android/media/AudioManager.java:4755` |
| system_server | `AudioService.requestAudioFocus()` | 系统服务入口 | `frameworks/base/services/core/java/com/android/server/audio/AudioService.java:11901` |
| system_server | `MediaFocusControl.requestAudioFocus()` | 维护系统焦点栈；发现外部策略后转交 | `frameworks/base/services/core/java/com/android/server/audio/MediaFocusControl.java:1162` |
| system_server | `notifyExtFocusPolicyFocusRequest_syncAf()` | 把请求通知外部策略 | `frameworks/base/services/core/java/com/android/server/audio/MediaFocusControl.java:907` |
| system_server | `notifyExtPolicyFocusGrant_syncAf()` | 把外部策略结果回传请求者 | `frameworks/base/services/core/java/com/android/server/audio/MediaFocusControl.java:870` |
| com.android.car | `CarAudioService.setupFocusControlAudioPolicyLocked()` | 创建并注册 focus policy | `packages/services/Car/service/src/com/android/car/audio/CarAudioService.java:2347` |
| com.android.car | `AudioPolicy.Builder.setIsAudioFocusPolicy(true)` | 声明该 policy 接管焦点 | `packages/services/Car/service/src/com/android/car/audio/CarAudioService.java:2368` |
| com.android.car | `CarZonesAudioFocus.onAudioFocusRequest()` | 按 zoneId 分发到音区 | `packages/services/Car/service/src/com/android/car/audio/CarZonesAudioFocus.java:238` |
| com.android.car | `CarAudioFocus.onAudioFocusRequest()` | 单音区焦点入口 | `packages/services/Car/service/src/com/android/car/audio/CarAudioFocus.java:754` |
| com.android.car | `CarAudioFocus.evaluateFocusRequestLocked()` | 资格、重复 client、矩阵、OEM 评估 | `packages/services/Car/service/src/com/android/car/audio/CarAudioFocus.java:243` |
| com.android.car | `CarAudioFocus.canReceiveDelayedFocus()` | 延迟请求的准入条件 | `packages/services/Car/service/src/com/android/car/audio/CarAudioFocus.java:780` |
| com.android.car | `CarAudioFocus.swapDelayedAudioFocusRequestLocked()` | 替换延迟请求并通知旧请求 | `packages/services/Car/service/src/com/android/car/audio/CarAudioFocus.java:770` |
| com.android.car | `CarAudioFocus.removeBlockerAndRestoreUnblockedWaitersLocked()` | 移除 blocker 并尝试恢复 | `packages/services/Car/service/src/com/android/car/audio/CarAudioFocus.java:840` |
| com.android.car | `CarAudioFocus.attemptToGainFocusForDelayedAudioFocusRequestLocked()` | 重新评估延迟请求 | `packages/services/Car/service/src/com/android/car/audio/CarAudioFocus.java:846` |
| com.android.car | `FocusInteraction.evaluateRequest()` | 交互矩阵评估 | `packages/services/Car/service/src/com/android/car/audio/FocusInteraction.java:401` |
| com.android.car | `FocusEntry` | blockers、duck 状态、pause-on-duck | `packages/services/Car/service/src/com/android/car/audio/FocusEntry.java:41` |

这些锚点用于说明“谁拥有状态”，不是要求读者记住所有行号。表中路径均相对本地 AOSP 树；需要在线打开时，可用导读“源码基线”表中的 `android-16.0.0_r4` 标签定位对应项目，再按路径和行号查找。

## 三、外部策略接管发生在哪里

CarAudioService 在初始化时创建一个 `AudioPolicy`，把监听器设为 `CarZonesAudioFocus`，并调用 `setIsAudioFocusPolicy(true)`。注册成功后，`MediaFocusControl` 不再按手机默认焦点栈独立决定所有结果，而是把请求转交给外部策略。对应代码在 `CarAudioService.java:2347` 的方法体内，关键调用是第 2368 行的 `setIsAudioFocusPolicy(true)` 和第 2373 行的 `registerAudioPolicy()`。

`MediaFocusControl` 的分支有一个容易忽略的返回值：当外部策略存在时，`requestAudioFocus()` 可能先返回 `AUDIOFOCUS_REQUEST_WAITING_FOR_EXT_POLICY`，而不是最终的 GRANTED/FAILED。最终结果由外部策略调用 `setFocusRequestResult()` 后，经 `notifyExtPolicyFocusGrant_syncAf()` 回传。也就是说，**应用收到的第一次返回值可能只是“等待”，不能据此启动播放。**

`CarZonesAudioFocus` 根据 `AudioFocusInfo` 选择 zoneId，再调用该音区的 `CarAudioFocus`，最后通知焦点观察者。两个不同音区的媒体可以分别持有焦点；如果本应独立的播放互相打断，应先核对音区归属，而不是立即修改交互矩阵。

## 四、一次焦点请求的真实时序

下面的时序把“等待外部策略”和“最终结果”分开画。图中省略了 Binder 线程切换、`AudioPolicy` 注册和 fade 分支；这些不影响主链的因果关系。

```mermaid
%%{init: {"sequence": {"useMaxWidth": false}}}%%
sequenceDiagram
    participant B as 新请求应用 B
    participant AM as AudioManager
    participant AS as AudioService
    participant MFC as MediaFocusControl
    participant CZF as CarZonesAudioFocus
    participant CAF as CarAudioFocus
    participant A as 当前持有者 A
    B->>AM: requestAudioFocus(GAIN)
    AM->>AS: Binder requestAudioFocus
    AS->>MFC: requestAudioFocus(aa, type, cb)
    MFC->>MFC: mFocusPolicy != null
    MFC->>CZF: notifyAudioFocusRequest(afi)
    MFC-->>AM: WAITING_FOR_EXT_POLICY
    AM-->>B: 等待外部策略
    CZF->>CZF: 按 zoneId 选择音区
    CZF->>CAF: onAudioFocusRequest(afi, result)
    CAF->>CAF: evaluateFocusRequestLocked(afi)
    CAF->>AM: dispatchAudioFocusChange A LOSS
    AM-->>A: LOSS 回调
    CAF->>AM: setFocusRequestResult(GRANTED)
    MFC->>AM: notifyExtPolicyFocusGrant(GRANTED)
    AM-->>B: GRANTED
    Note over A,B: A 的停止与 B 的启动是异步的，不能假设严格无重叠
```

这条时序也解释了为什么“B 已获批”与“A 已停止”不能画成同步屏障。CarAudioFocus 先把 LOSS 分发给 A，再把 B 放进 holders；但 A 在应用线程处理回调、停止播放器需要时间。即使没有 fade，B 开始播放与 A 真正停止也可能重叠。

## 五、焦点状态模型

`CarAudioFocus` 用两个 `ArrayMap` 保存 holders 和 losers，用 `FocusEntry.mBlockers` 记录“谁阻止我恢复”，用 `mDelayedRequest` 保存单个延迟请求。把这些字段画成状态迁移，比只记“焦点栈”更接近实现：

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Evaluating: requestAudioFocus
    Evaluating --> Rejected: FAILED
    Evaluating --> Delayed: REQUEST_DELAYED
    Evaluating --> Holder: GRANTED
    Holder --> HolderDucked: MAY_DUCK + 未要求暂停
    HolderDucked --> Holder: 恢复
    Holder --> Loser: 被 transient/exclusive 阻塞
    Loser --> Holder: blockers 为空 + dispatch GAIN
    Loser --> Removed: 永久 LOSS
    Delayed --> Holder: attemptToGainFocus 成功
    Delayed --> Removed: FAILED / abandon / 被替换
    Holder --> Removed: abandon / 进程死亡
    Rejected --> [*]
    Removed --> [*]
```

图中的 `HolderDucked` 不是独立容器，而是 `FocusEntry.mIsDucked=true` 的持有者；`Loser` 对应 `mFocusLosers` 中 blockers 非空的条目。永久 LOSS 的条目不会无限保留在 losers 中，而是从 holder/loser 列表移除，并清理它作为 blocker 的关系。

### 5.1 blockers 不是“最后一个打断者”

`FocusEntry` 的 `mBlockers` 是列表。一个等待者可以同时被 B、C 两个请求阻塞；B 结束后，如果 C 仍在，等待者不能恢复。只有 `mBlockers` 为空，才满足恢复条件。对应清理逻辑在 `removeBlockerAndRestoreUnblockedWaitersLocked()`，见 `CarAudioFocus.java:840`。

这比“最近一次打断我的请求”模型更准确。多份临时声音交错时，单字段模型会过早恢复，导致用户听到本应继续等待的旧媒体。

### 5.2 延迟请求是单槽，不是 FIFO

`canReceiveDelayedFocus()` 要求请求是 `AUDIOFOCUS_GAIN`，并且带有 `AUDIOFOCUS_FLAG_DELAY_OK`；临时请求不能仅凭应用设置就假定进入延迟流程，见 `CarAudioFocus.java:780`。

当前实现只维护一个 `mDelayedRequest`。新的不同 client 替换它时，`swapDelayedAudioFocusRequestLocked()` 会先向旧请求发送 LOSS，再保存新请求，见 `CarAudioFocus.java:770`。因此它不是无限队列：已有延迟媒体时又来一份媒体，旧请求会被替换，而不是排队等待。

当 blocker 被移除时，`attemptToGainFocusForDelayedAudioFocusRequestLocked()` 会重新评估延迟请求；成功则补发 GAIN，失败则发送永久 LOSS，见 `CarAudioFocus.java:846`。延迟请求被 abandon 或进程死亡时，`mDelayedRequest` 清空，不留下“稍后自动播放”的幽灵状态。

## 六、交互矩阵不是一列优先级数字

`FocusInteraction` 用矩阵表达“当前持有者 × 新请求”的关系，值为 `REJECT`、`EXCLUSIVE`、`CONCURRENT`。默认矩阵的核心行如下（代码在 `FocusInteraction.java:110` 起）：

| 当前持有 \ 新请求 | MUSIC | NAVIGATION | VOICE_COMMAND | CALL_RING | CALL | ALARM |
|---|---|---|---|---|---|---|
| MUSIC | EXCLUSIVE | CONCURRENT | EXCLUSIVE | EXCLUSIVE | EXCLUSIVE | EXCLUSIVE |
| NAVIGATION | CONCURRENT | CONCURRENT | EXCLUSIVE | CONCURRENT | EXCLUSIVE | CONCURRENT |
| CALL | REJECT | CONCURRENT | REJECT | CONCURRENT | CONCURRENT | CONCURRENT |

这张表只表达“关系类型”，不表达最终的焦点结果。`CONCURRENT` 还要满足额外条件：

- 新请求必须允许 duck（例如 `AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK`）。
- 旧持有者不能声明 `AUDIOFOCUS_FLAG_PAUSES_ON_DUCKABLE_LOSS`，否则它应按暂停处理，而不是继续 duck。
- `FocusEntry` 的 `mIsDucked`、`receivesDuckEvents()` 和 `wantsPauseInsteadOfDucking()` 会影响后续事件，见 `FocusEntry.java:49`、`94`。

因此，不能把矩阵单元直接翻译成“导航一定能和音乐并存”。产品需求应明确 gain 类型、pause-on-duck 标志和旧应用行为；单贴一张矩阵不足以定义完整体验。

矩阵还可能随用户设置变化。通话期间是否拒绝导航可修改 CALL 对 NAVIGATION 的交互，见 `FocusInteraction.setRejectNavigationOnCallLocked()`（`FocusInteraction.java:364`）。复现这类问题时，应记录用户和设置状态，而不是把源码静态初始化值当成设备当前结果。

## 七、重复 client 与请求替换

CarAudioFocus 不允许同一个监听器身份同时承载无法区分的不同请求。当前持有者再次请求同一 context 时，可以替换旧请求；不同 context 通常被拒绝；通话与铃声之间有一个特定交换路径。相关分支在 `CarAudioFocus.evaluateFocusRequestLocked()` 的重复 client 检查中，见 `CarAudioFocus.java:243`。

这是应用设计应尊重的边界：

- 一个同时具备媒体与语音功能的应用，不应把同一个 listener 当作任意用途共用的请求槽，却期待回调自动告诉它究竟哪份播放受影响。
- 应明确定义会话和监听器关系，并在切换用途时正确释放或替换请求。
- 无节制创建新 listener 也不合理：旧请求可能继续存在，形成应用自身的阻塞关系。

系统日志中的 client ID 是排查这类问题的重要依据。包名相同并不代表只有一个焦点请求；同一应用可以有多个 client ID，也可以因为复用 listener 而被拒绝。

## 八、OEM 策略与执行约束的边界

CarAudioFocus 可以走内部评估，也可以在 OEM 服务启用且就绪等条件满足时请求外部评估。默认矩阵因此不是所有量产产品的最终规则。分析某款车的行为，应先确认 OEM 焦点服务是否实际参与，再使用相应结果解释 holders、losers 和延迟状态。

OEM 扩展改变的是决策来源，焦点执行仍需通过服务更新状态和分发结果。另一方面，[焦点强制执行]({{< relref "/domains/caraudio-10-focus-enforcement.md" >}})处理不遵守焦点的播放，是另一个机制。被授予焦点与播放器真正出声、丢失焦点与数据立即停止，都不能在没有执行证据时画等号。

## 九、运行观测

| 观察对象 | 命令/入口 | 看什么 | 不能证明什么 |
|---|---|---|---|
| 系统焦点栈 | `adb shell dumpsys audio` | `MediaFocusControl` 的 focus stack、external focus policy、focus owners | 不能证明应用已处理回调 |
| 车载焦点/执行 | `adb shell dumpsys car_service` | 音区、焦点执行、duck/静音状态 | 不能证明系统焦点栈的完整内容 |
| 焦点事件日志 | `logcat -s CarAudioFocus` 或按实际 tag 过滤 | `Evaluating ...`、`resulted in ...`、client ID、gain type | 不能证明扬声器实际输出 |
| 播放器/轨道 | `adb shell dumpsys audio`、`dumpsys media.audio_flinger` | 活动播放器、track、thread | 不能证明焦点规则为什么拒绝 |
| 用户/音区 | `dumpsys activity`、`am get-current-user` | 当前用户、前台应用 | 不能证明 occupant zone 映射正确 |

`MediaFocusControl.dump()` 在 `MediaFocusControl.java:496` 附近会打印 “External focus policy” 与 focus owners；如果这里显示 `No external focus policy`，说明 CarAudioService 的焦点策略没有注册成功，应先查初始化日志，而不是继续分析矩阵。

一个可复用的排查顺序：

1. 请求是否到达 `MediaFocusControl`？返回值是不是 `WAITING_FOR_EXT_POLICY`？
2. 外部策略是否注册？`dumpsys audio` 是否显示 external focus policy？
3. 请求被分到哪个 zone？zone 选择是否符合用户/属性预期？
4. `CarAudioFocus` 的评估结果是什么？FAILED、GRANTED、DELAYED 还是 LOSS？
5. 旧应用是否收到 LOSS？它是否真的停止？
6. 如果“焦点正确但声音不对”，转到执行链（第 09、10 篇），不要继续改矩阵。

## 十、失败模式矩阵

| 症状 | 第一证据 | 更可能的层 | 下一步 |
|---|---|---|---|
| 请求一直 FAILED | `dumpsys audio` 的 external policy、请求 flags | 策略注册/矩阵/重复 client | 查 `CarAudioService` 初始化日志与 client ID |
| 请求返回 WAITING 后没有最终结果 | `MediaFocusControl` 日志、`CarAudioFocus` 日志 | 外部策略回调/Binder | 查 `notifyExtPolicyFocusGrant_syncAf` 与 `setFocusRequestResult` |
| 新应用获批但旧应用还在响 | 旧应用 LOSS 回调、播放器状态 | 应用/执行 | 查应用是否处理 LOSS，再看第 10 篇强制执行 |
| 导航结束后音乐不恢复 | losers 的 blockers、delayed request | 焦点恢复 | 查 blocker 是否清空、是否被永久 LOSS |
| 延迟请求永远不获批 | `canReceiveDelayedFocus` 条件、blockers | 延迟逻辑 | 确认 GAIN + DELAY_OK、是否被替换/abandon |
| 两个音区互相打断 | zoneId 选择、用户映射 | 音区 | 查 `CarZonesAudioFocus` 的 zone 选择与用户绑定 |
| 通话中导航行为与预期不同 | 用户设置、CALL 行矩阵 | 配置/OEM | 查 `setRejectNavigationOnCallLocked` 与 OEM 服务 |

表中“更可能的层”不是结论，只是缩小范围的起点。焦点问题的责任经常跨应用、系统服务和车载策略三层，必须用同一时间线把请求、结果、回调和播放器状态串起来。

## 十一、验收矩阵

| 用例 | 输入 | 期望 | 关键断言 |
|---|---|---|---|
| 两款媒体切换 | A 持有 MUSIC，B 请求 GAIN | B 获批，A 永久 LOSS | A 的 client ID 从 holders 移除；B 进入 holders |
| 导航 duck | 音乐持有焦点，导航请求 MAY_DUCK | 双方保持；音乐收到 duck 事件 | `mIsDucked` 状态与回调一致 |
| 导航暂停 | 音乐声明 pause-on-duck | 音乐按暂停处理 | `wantsPauseInsteadOfDucking()` 为 true |
| 通话互斥 | 通话持有 CALL，音乐请求 | 音乐被拒绝或按矩阵处理 | CALL 行结果与设置一致 |
| 延迟请求 | 媒体请求 GAIN + DELAY_OK | 先 DELAYED，blocker 清除后 GAIN | `mDelayedRequest` 生命周期正确 |
| 多 blocker | A 被 B、C 依次阻塞 | B 结束不恢复；C 结束才恢复 | `mBlockers` 列表与恢复顺序 |
| 重复 client | 同一 listener 请求不同 context | 拒绝并保留原请求 | client ID/context 检查生效 |

每个用例至少记录：应用包名/UID、client ID、usage/content type、gain 类型、flags、zoneId、请求结果、回调时间、播放器状态。只记录“听起来对/不对”不足以定位多 blocker 或异步回调问题。

## 十二、小结

车载焦点的核心不是“谁优先级高”，而是“谁在什么音区、以什么关系持有或等待，以及谁阻止了恢复”。`CarAudioFocus` 的 holders/losers/blockers、`mDelayedRequest` 和 `FocusEntry` 的 duck/pause 标志共同表达这些关系；`MediaFocusControl` 的外部策略分支负责把系统请求接进来，再把结果送回去。

下一篇文章讨论 ducking 与 fade：焦点决定资格，duck/fade 决定声音如何过渡，两者不能互相替代。

<!-- series-navigation -->
## 系列导航

[系列目录]({{< relref "/domains/caraudio-guide.md" >}})

[上一篇：Core Audio 路由与音量方案]({{< relref "/domains/caraudio-07-core-audio-routing-and-volume.md" >}})

[下一篇：压低音量与淡入淡出]({{< relref "/domains/caraudio-09-ducking-and-fading.md" >}})