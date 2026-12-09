---
title: "AAOS Audio设计原理与应用 03 应用播放契约与焦点状态管理"
description: "用一致的音频属性、明确的焦点状态和权限边界构建可靠的车载播放应用。"
date: 2026-10-23T12:00:00+08:00
weight: 3
tags: ["Android", "AAOS", "Audio", "Android 16"]
ShowToc: true
TocOpen: true
draft: false
isCJKLanguage: true
url: "/android-automotive-os-dev/caraudio/03-application-contracts/"
categories: ["音频与语音"]
series: "CarAudio"
source_baseline: "android-16.0.0_r4"
source_verified: "2026-12-09"
---

音乐应用在手机上表现正常，移到车机后却出现导航不压低音乐、切换媒体源后仍有声音、通话结束后错误自动播放等问题。原因常常不是车载音频栈缺少某个特殊播放接口，而是应用没有把用途、焦点请求和播放器状态作为同一份播放意图管理。

普通应用参与 AAOS 音频的主要契约仍是 `AudioAttributes` 与 `AudioFocusRequest`。CarAudioService 根据这些输入实施车载策略；应用应正确描述自己正在做什么，并按请求结果和回调更新播放。座舱系统组件则另外负责音区、音量组和设备配置，两类职责不能混在一起。

## 一、结论：一份播放意图，四个状态

应用侧最容易出错的不是 API 调用，而是状态不一致。建议把一次播放拆成四个维度：

| 维度 | 代表状态 | 决策者 |
|---|---|---|
| 用户意图 | 想播放 / 想暂停 / 已退出 | 应用业务逻辑 |
| 焦点资格 | 未请求 / 等待 / 持有 / 失焦 | 系统焦点策略 |
| 播放器状态 | idle / prepared / started / paused / error | 播放器 |
| 输出状态 | 有无轨道、路由、音量、mute | 平台 / HAL |

只有“用户想播放 + 焦点已授予 + 播放器可启动”同时成立，才应该真正输出。任何单一条件都不能替代其余三个。

## 二、源码地图

| 层 | 类/方法 | 作用 | 源码锚点 |
|---|---|---|---|
| 应用 API | `AudioFocusRequest.Builder.setAudioAttributes()` | 绑定焦点与播放属性 | `frameworks/base/media/java/android/media/AudioFocusRequest.java:493` |
| 应用 API | `setWillPauseWhenDucked()` | 声明被 duck 时是否暂停 | `.../AudioFocusRequest.java:511` |
| 应用 API | `setAcceptsDelayedFocusGain()` | 声明是否接受延迟焦点 | `.../AudioFocusRequest.java:526` |
| 应用 API | `AudioManager.requestAudioFocus()` | 请求焦点 | `frameworks/base/media/java/android/media/AudioManager.java:4755` |
| 应用 API | `AudioManager.abandonAudioFocusRequest()` | 释放焦点 | `.../AudioManager.java:4766` |
| system_server | `HardeningEnforcer.blockFocusMethod()` | AppOps/SDK/特权准入检查 | `frameworks/base/services/core/java/com/android/server/audio/HardeningEnforcer.java:197` |
| system_server | `MediaFocusControl.requestAudioFocus()` | 焦点栈/外部策略入口 | `.../MediaFocusControl.java:1162` |
| 车载 API | `CarAudioManager.setGroupVolume()` | 音量组控制，需权限 | `packages/services/Car/car-lib/src/android/car/media/CarAudioManager.java:552` |
| 车载 API | `CarAudioManager.setZoneIdForUid()` | UID 音区映射，需权限 | `.../CarAudioManager.java:1252` |
| 车载 API | `CarAudioManager.isAudioFeatureEnabled()` | 功能可用性查询 | `.../CarAudioManager.java:519` |
| 车载策略 | `FocusInteraction.evaluateRequest()` | 并发/互斥/拒绝评估 | `packages/services/Car/service/src/com/android/car/audio/FocusInteraction.java:401` |

## 三、属性必须一致

一次音乐播放至少涉及两处属性：焦点请求携带的属性，以及播放器或 `AudioTrack` 使用的属性。若焦点按导航申请，轨道却按媒体播放，系统在仲裁时看到的是导航，在路由和播放监控时看到的却是媒体。后续 duck、音量组选取和执行约束就会面对互相矛盾的输入。

`AudioFocusRequest.Builder.setAudioAttributes()` 的文档明确要求使用与播放一致的属性，见 `AudioFocusRequest.java:493`。最稳妥的实现是在创建播放会话时形成一份不可变属性，并让焦点和播放器使用同一份语义；不要求共享同一个 Java 对象引用，但 usage/content type/flags 必须一致。

- `usage` 回答“为什么播放”：媒体、导航、通信、提示。
- `content type` 回答“内容是什么”：音乐、语音、提示音。
- 同为 speech 的有声书和导航播报，应根据用途选择不同 usage；同为媒体用途的音乐和播客，可以有不同的 content type。
- 不要为抢占其他声音滥用高优先级 usage；这会破坏整车策略对音量、区域和关键提示的假设。

```java
AudioAttributes attributes = new AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_MEDIA)
        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
        .build();

AudioFocusRequest focusRequest = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
        .setAudioAttributes(attributes)
        .setAcceptsDelayedFocusGain(true)
        .setOnAudioFocusChangeListener(focusListener, handler)
        .build();

player.setAudioAttributes(attributes);
int result = audioManager.requestAudioFocus(focusRequest);
```

示例只展示请求配置，不替代完整生命周期；`focusListener`、`handler` 和播放器状态应归同一个控制器管理。

## 四、请求结果不是布尔值

`requestAudioFocus()` 有三种主要结果：

| 结果 | 含义 | 应用动作 |
|---|---|---|
| `AUDIOFOCUS_REQUEST_GRANTED` | 获得焦点 | 按当前用户意图启动/继续播放 |
| `AUDIOFOCUS_REQUEST_DELAYED` | 接受等待，但尚未获得资格 | 保存意图，不启动播放器 |
| `AUDIOFOCUS_REQUEST_FAILED` | 未获批准 | 保持不播放，更新界面/错误状态 |

把所有非 FAILED 都当成功，是车载应用很隐蔽的错误。电话或其他受保护请求存在时，音乐可能被延迟；如果应用立即启动播放器，就在焦点真正获批前输出了音频。产品即使暂时没有启用强制执行，也仍然违反契约。

等待期间还要保存用户意图：用户按下播放 → 系统返回 DELAYED → 用户又按暂停。此时即使稍后收到 GAIN，也不能直接开始播放。可靠条件是“获得焦点，并且当前用户仍希望播放”。

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Requesting: 用户点击播放
    Requesting --> Playing: GRANTED
    Requesting --> Waiting: DELAYED
    Requesting --> Idle: FAILED
    Waiting --> Playing: GAIN 且意图仍有效
    Waiting --> Idle: 用户取消/abandon
    Playing --> PausedByUser: 用户暂停
    Playing --> PausedByLoss: 临时 LOSS
    Playing --> Stopped: 永久 LOSS
    PausedByLoss --> Playing: GAIN 且意图仍有效
    PausedByUser --> Playing: 用户再次播放
    Stopped --> Requesting: 用户重新触发
    Playing --> Idle: 播放结束/错误
```

`PausedByUser`、`PausedByLoss`、`Stopped` 必须区分。只维护一个 `isPlaying` 布尔值，无法解释“为什么没有恢复”，也无法避免迟到回调重新启动旧会话。

## 五、焦点回调与恢复条件

| 事件 | 播放动作 | 恢复条件 |
|---|---|---|
| 永久 LOSS | 停止本次自动恢复链 | 用户重新触发播放 |
| 临时 LOSS | 暂停，保留会话意图 | GAIN 且用户未取消 |
| CAN_DUCK | 按声明降低音量或暂停 | 收到恢复/用户操作 |
| GAIN | 检查意图后恢复 | 意图仍有效 |
| 用户暂停 | 停止自动恢复 | 用户再次播放 |
| 播放器错误 | 停止、释放焦点 | 重新准备并请求 |

不要只维护一个布尔值。至少保存：当前播放意图、是否持有焦点、是否等待焦点、是否允许失焦后恢复、当前会话标识。实现可以是状态机，也可以是受统一线程保护的一组字段，但每种恢复都要有可解释的前置条件。

状态应绑定一次播放会话，而不是整个进程。旧播放器释放、新播放器创建后，旧会话的异步回调不应重新启动新会话。可以用会话代次或等效标识丢弃过期事件；多源切换频繁的座舱会放大这类竞态。

## 六、ducking 与 fade 不能靠回调次数判断

AAOS 的外部焦点策略可以允许两个请求并发，并通过 AudioControl HAL 降低某些输出设备的音量。在这种分支中，原焦点持有者不一定收到 `CAN_DUCK` 回调。应用不能把“没有失焦通知”解释为“系统没有降低声音”，也不应在每次导航出现时自行猜测并降低媒体音量。

如果内容不适合被压低（例如需要完整听清的有声书），可以通过 `setWillPauseWhenDucked(true)` 声明希望暂停。`FocusInteraction.evaluateRequest()` 会检查 `wantsPauseInsteadOfDucking()` 和 `receivesDuckEvents()`；即使默认矩阵允许并发，也可能把持有者加入失焦集合，见 `FocusInteraction.java:401`。

声明必须与实际行为一致：设置 `setWillPauseWhenDucked(true)` 后仍继续全音量播放，会让系统状态与用户听感不一致。反过来，声明可 duck 却自行暂停，也会与平台预期不符。

系统 fade、HAL duck 和应用自身渐变要分别管理。一次焦点抢占并不保证新应用自动淡入；若播放器库已经做了渐变，应用再叠加一套相同动画可能拉长过渡或造成错误恢复。需要听感优化时，先识别产品启用的机制，再设计应用侧行为，见[降低音量与渐变]({{< relref "/domains/caraudio-09-ducking-and-fading.md" >}})。

## 七、权限与前后台边界

`requestAudioFocus` 可能在到达车载交互矩阵之前就被拒绝。当前 `HardeningEnforcer.blockFocusMethod()` 结合 AppOps、target SDK、特权身份和功能 flag 判断是否阻止请求，见 `HardeningEnforcer.java:197`。排查 FAILED 时，除了用途竞争，还要检查应用运行资格和平台拒绝原因，不能直接归咎于 `CarAudioFocus`。

车载系统控制接口是另一套权限：

| 操作 | 权限 | 说明 |
|---|---|---|
| `setGroupVolume()` | `CAR_CONTROL_AUDIO_VOLUME` | 普通播放不需要 |
| `setZoneIdForUid()` | `CAR_CONTROL_AUDIO_SETTINGS` | 且要求非 legacy、occupant 映射未启用 |
| 查询/修改音区/组信息 | 对应 audio settings/volume 权限 | 以 API 注解为准 |
| 镜像/主区共享 | 对应 audio settings 权限 | 需先查询功能是否启用 |

座舱设置应用应先调用 `isAudioFeatureEnabled()`，再决定展示哪些操作。镜像、组静音或激活音量可能因产品配置不可用；界面不应因为编译时存在 API 就展示必然成功的按钮。服务连接失效时，也要刷新能力状态。

## 八、正确释放焦点与监听器

当本次播放意图结束，应用应使用对应的 `AudioFocusRequest` 调用 `abandonAudioFocusRequest()`，而不是只停止写音频数据。焦点管理器不会通过“听不到声音”自动推断业务结束；未释放的请求可能继续影响其他应用的仲裁。

接口要求 abandon 使用先前的请求对象，见 `AudioManager.java:4766`。持有请求和监听器的生命周期应与播放控制器一致：

- 不要为每个短提示创建无节制的焦点会话；
- 不要在缓冲/网络短暂停顿时频繁 abandon/request；
- 资源错误、解码失败、用户退出时，取消等待、停止播放器、释放焦点；
- 清理动作应可重复调用，避免用户停止与播放器错误同时到达时留下部分状态。

## 九、控制线程与迟到事件

焦点回调、播放器状态和用户操作通常不是同一个来源。最容易出现的竞态是用户停止与 GAIN 几乎同时到达；如果两个回调各自直接控制播放器，最终状态取决于线程调度。

建议：

1. 把事件集中到一个播放控制器，按当前意图决定动作；
2. 为每次用户发起的播放意图生成内部会话标识；
3. 异步准备、焦点获批、错误通知都关联会话标识；
4. 控制器只接受当前会话的事件，旧事件只用于清理旧资源；
5. 准备和播放分开：等待焦点时可以准备媒体，但真正输出受焦点与意图约束。

音量恢复也要区分来源：如果应用因 `CAN_DUCK` 自行降低了播放器音量，恢复时只能撤销自己施加的变化，不能覆盖用户刚调低的音量。可以分别管理“用户目标音量”和“临时策略系数”，再合成最终播放器音量。

## 十、观测与失败矩阵

| 观察对象 | 命令/入口 | 看什么 | 不能证明什么 |
|---|---|---|---|
| 焦点栈 | `adb shell dumpsys audio` | 请求结果、holders/losers、external policy | 不能证明应用已处理回调 |
| 焦点事件 | logcat `CarAudioFocus`/`MediaFocusControl` | client ID、usage、gain type、结果 | 不能证明播放器已停止 |
| 播放器/轨道 | `dumpsys audio`、`dumpsys media.audio_flinger` | 活动播放器、track、thread | 不能证明路由/音量 |
| 车载能力 | `CarAudioManager.isAudioFeatureEnabled()` | 功能是否可用 | 不能证明本次操作有权限 |
| 车载 dump | `adb shell dumpsys car_service` | zone/group/焦点执行 | 不能证明系统焦点栈 |

| 症状 | 第一证据 | 更可能的层 | 下一步 |
|---|---|---|---|
| 请求一直 FAILED | 请求 flags、AppOps、焦点日志 | 准入/矩阵 | 查 `HardeningEnforcer` 与 `CarAudioFocus` |
| 返回 DELAYED 后播放器启动 | 应用状态机 | 应用 | 检查是否把 DELAYED 当 GRANTED |
| 永久 LOSS 后自动恢复 | 应用回调日志 | 应用 | 检查是否区分永久/临时 LOSS |
| 用户暂停后收到 GAIN 又播放 | 会话标识/意图 | 应用 | 检查意图是否仍有效 |
| 导航时音乐未被压低 | HAL duck 状态、能力开关 | 平台/HAL | 检查 `audioUseHalDuckingSignals` 与 HAL 实现 |
| 应用自行降音量后未恢复 | 应用音量系数 | 应用 | 只撤销自己施加的变化 |

## 十一、验收清单

至少覆盖：

1. 两款音乐应用互抢；
2. 导航 `MAY_DUCK` 与音乐允许/拒绝 duck；
3. 通话临时打断；
4. 请求延迟后用户取消；
5. 用户暂停后收到迟到 GAIN；
6. 永久 LOSS 后不自动恢复；
7. 播放器错误后的焦点释放；
8. 有/无系统 fade、HAL duck、后排用户的组合。

每个场景记录：请求结果、焦点回调、用户意图、播放器状态、轨道/路由状态。四类日志采用同一时间基准，才能区分策略决定与应用响应延迟。测试不能只看最终是否出声；先检查应用是否在 GRANTED 前启动、是否在永久 LOSS 后仍自动恢复，再观察声音过渡和路由。

## 十二、小结

应用契约的核心是“一份播放意图 + 四个状态维度”。属性一致让系统理解声音；焦点结果决定资格；状态机决定何时启动/恢复；权限与能力查询决定系统组件能做什么。把这些边界守住，平台策略变化才不会变成应用层的随机故障。

<!-- series-navigation -->
## 系列导航

[系列目录]({{< relref "/domains/caraudio-guide.md" >}})

[上一篇：启动流程与配置体系]({{< relref "/domains/caraudio-02-startup-and-configuration.md" >}})

[下一篇：声音的语义模型]({{< relref "/domains/caraudio-04-audio-attributes-and-contexts.md" >}})