---
title: "AAOS Audio设计原理与应用 01 总体架构与音频职责边界"
description: "从应用播放到扬声器输出建立 AAOS 音频的控制面、数据面与配置边界。"
date: 2026-10-23T12:00:00+08:00
weight: 1
tags: ["Android", "AAOS", "Audio", "Android 16"]
ShowToc: true
TocOpen: true
draft: false
isCJKLanguage: true
url: "/android-automotive-os-dev/caraudio/01-architecture/"
categories: ["音频与语音"]
series: "CarAudio"
source_baseline: "android-16.0.0_r4"
source_verified: "2026-12-09"
---

一辆车可以同时播放驾驶员的音乐、后排乘客的视频和导航提示。它们可能来自同一台 Android 主机，却需要不同的输出设备、音量控制和并发规则。遇到“播放器正在运行，但指定座位没有声音”时，只查看播放器状态或总音量通常不够：播放请求、焦点决定、路由选择和硬件输出是四件相关但独立的事。

AAOS 在 Android 通用音频栈之上增加了座舱语义。理解它的关键，是分清 CarAudioService 管理哪些策略、Android 音频服务执行哪些机制，以及厂商硬件承担哪些实际处理。本文以本地 `android-16.0.0_r4` 源码为基线，先给出结论，再沿着进程、类和控制/数据路径逐层展开。

## 一、先给结论：四个平面，不是一条链路

把 AAOS 音频拆成四个平面，可以避免把“API 调用成功”误认为“声音已经正确输出”。

| 平面 | 拥有什么状态 | 典型入口 | 不能替代什么 |
|---|---|---|---|
| 应用契约面 | `AudioAttributes`、焦点请求、播放器生命周期 | `AudioManager`、`AudioTrack`、`MediaPlayer` | 不能决定音区或设备 |
| 车载策略面 | 音区、zone config、音量组、焦点规则、duck 集合 | `CarAudioManager`、`CarAudioService` | 不能直接产生 PCM 或改硬件增益 |
| Android 音频执行面 | 输出选择、轨道、混音线程、patch | `AudioService`、`AudioPolicyService`、`AudioFlinger` | 不能解释座舱业务语义 |
| 设备控制面 | 流、端口、设备、duck/mute/gain/fade | Audio HAL、AudioControl HAL | 不能替代应用焦点或路由策略 |

最重要的边界是：**PCM 数据不会因为启用了车载音频就逐帧经过 CarAudioService 的 Java 对象。** CarAudioService 建立模型、做策略决定，再把决定转换成 `AudioManager`、`AudioPolicy` 或 AudioControl HAL 调用。排障时，路由规则错误应查策略；写入阻塞和 underrun 应查数据通路。

## 二、源码地图：先确认进程，再确认类

AAOS 的 CarService 有两种构建方式，阅读源码时不能只凭目录名判断进程：

- `service` APK 的包名是 `com.android.car.updatable`。`CarServiceImpl` 在 `onCreate()` 中创建 `ICarImpl`，并把 `car_service` 注册到 ServiceManager，见 `packages/services/Car/service/src/com/android/car/CarServiceImpl.java:54`。
- `service-builtin` 的包名是 `com.android.car`。`CarService extends ServiceProxy`，从 updatable 包加载 `com.android.car.CarServiceImpl` 并在 builtin 进程内运行，见 `packages/services/Car/service-builtin/src/com/android/car/CarService.java:24` 与 `packages/services/Car/service-builtin/src/com/android/car/ServiceProxy.java:35`。
- `system_server` 通过 `CarServiceHelperService` 连接 CarService，见 `frameworks/base/services/java/com/android/server/SystemServer.java:390`；`AudioService` 本身也运行在 `system_server`。
- `audioserver` 运行 `AudioPolicyService` 与 `AudioFlinger`。

因此，“CarService 在哪个进程”取决于构建与启动方式。设备上应先用 `ps -A` 或 `dumpsys activity processes` 确认，再对照源码。把 `com.android.car` 当成唯一进程名，会把 updatable 构建的日志和 dump 找错地方。

### 关键类与职责

| 边界 | 关键类/接口 | 职责 | 源码锚点 |
|---|---|---|---|
| 应用进程 | `AudioManager` | 焦点、音量、设备查询的公共 API | `frameworks/base/media/java/android/media/AudioManager.java:4755` |
| 应用进程 | `AudioTrack` | 创建轨道、写入 PCM、播放状态 | `frameworks/av/media/libaudioclient/AudioTrack.cpp:1765` |
| 应用进程 | `CarAudioManager` | 音区、音量组、镜像、主区共享等车载 API | `packages/services/Car/car-lib/src/android/car/media/CarAudioManager.java:1218` |
| system_server | `AudioService` | 焦点入口、音量与设备策略的系统侧协调 | `frameworks/base/services/core/java/com/android/server/audio/AudioService.java:11901` |
| system_server | `MediaFocusControl` | 焦点栈、焦点回调、延迟请求 | `frameworks/base/services/core/java/com/android/server/audio/MediaFocusControl.java:1162` |
| com.android.car | `CarAudioService` | 车载音频模型、路由/焦点/音量策略的拥有者 | `packages/services/Car/service/src/com/android/car/audio/CarAudioService.java:433` |
| com.android.car | `CarZonesAudioFocus` | 把系统焦点请求分发到各音区 | `packages/services/Car/service/src/com/android/car/audio/CarZonesAudioFocus.java:238` |
| com.android.car | `CarAudioFocus` | 单个音区内的 holders/losers 仲裁 | `packages/services/Car/service/src/com/android/car/audio/CarAudioFocus.java:754` |
| com.android.car | `CarAudioDynamicRouting` | 把 zone/config/volume group 转换成 `AudioMix` | `packages/services/Car/service/src/com/android/car/audio/CarAudioDynamicRouting.java:55` |
| com.android.car | `CarVolumeGroup` | 音量索引、静音、gain 的组模型 | `packages/services/Car/service/src/com/android/car/audio/CarVolumeGroup.java:95` |
| com.android.car | `AudioControlWrapper` | AudioControl HAL 的版本适配与回调桥接 | `packages/services/Car/service/src/com/android/car/audio/AudioControlWrapper.java:69` |
| audioserver | `AudioPolicyService` | 输出选择、mix、设备策略的服务端入口 | `frameworks/av/services/audiopolicy/service/AudioPolicyInterfaceImpl.cpp:360` |
| audioserver | `AudioFlinger` | 创建轨道、管理线程、混音与输出 | `frameworks/av/services/audioflinger/AudioFlinger.cpp:1038` |
| audioserver | `PlaybackThread` | 混音/直出线程，向 Audio HAL 供数 | `frameworks/av/services/audioflinger/Threads.h:1064` |
| HAL | `IAudioControl` | 车载控制：duck、mute、focus、gain、fade、配置 | `hardware/interfaces/automotive/audiocontrol/aidl/android/hardware/automotive/audiocontrol/IAudioControl.aidl:96` |
| HAL | Audio HAL `IModule` | 流、端口、patch 与设备能力 | `hardware/interfaces/audio/aidl/android/hardware/audio/core/IModule.aidl` |

全系列后续文章会分别展开这些类，本文只建立它们之间的边界。表中路径均相对本地 AOSP 树；需要在线打开时，可用导读“源码基线”表中的 `android-16.0.0_r4` 标签定位对应项目，再按路径和行号查找。

## 三、总体架构图怎么读

下图按真实进程和 HAL 契约展开，而不是只画“应用 → 框架 → HAL”三层。蓝色实线是控制/IPC，绿色实线是 PCM 数据，虚线是回调或配置关系。图外说明：

- `system_server` 只画 `AudioService` 与 `MediaFocusControl`；`CarServiceHelperService` 的启动关系在正文说明，避免把服务启动路径画成音频调用路径。
- `com.android.car` 画 `CarAudioService` 及其四个代表对象：`CarAudioFocus`、`CarAudioDynamicRouting`、`CarVolumeGroup`、`AudioControlWrapper`。音量组与 HAL 适配器的细节在第 11、14 篇展开。
- `audioserver` 画 `AudioPolicyService`、`AudioFlinger`、`PlaybackThread`；`AudioPolicyManager` 作为 `AudioPolicyService` 的内部实现不在图中重复。
- Audio HAL 与 AudioControl HAL 可能位于同一或不同 vendor 进程，AOSP 不规定统一进程拓扑；图中按契约分开，不宣称进程归属。
- 厂商 DSP、功放和物理扬声器不在软件视图内；它们的行为必须由产品配置、HAL 实现和实测证明。

<figure style="width:min(1560px, calc(100vw - 48px));position:relative;left:50%;transform:translateX(-50%);margin:1.5rem 0;">
  <iframe src="../../../diagrams/aaos-audio-overview.html" title="AAOS Audio Runtime Architecture" width="100%" height="1680" loading="lazy" style="display:block;border:1px solid #cbd5e1;border-radius:8px;background:#fff;"></iframe>
  <figcaption style="font-size:0.9rem;margin-top:0.6rem;">图中可滚动查看完整架构，或<a href="../../../diagrams/aaos-audio-overview.html" target="_blank" rel="noopener">单独打开架构图</a>。图中省略了音量组内部字段、AudioControl 回调细节和 vendor 进程拓扑，分别见第 11、14 篇与产品配置。</figcaption>
</figure>

## 四、CarAudioService 的四组对象

CarAudioService 不是“车载混音器”，而是一个策略与状态协调器。它的字段可以按四组职责理解：

| 组 | 代表对象 | 回答的问题 | 生命周期/所有权 |
|---|---|---|---|
| 配置模型 | `CarAudioContext`、`CarAudioZone`、`CarAudioZoneConfig`、`CarVolumeGroup` | 这是什么声音、属于哪个音区、用哪套输出配置、归哪个音量组 | 初始化时从 HAL 或 XML 建立；配置切换时替换或更新 |
| 策略 | `CarZonesAudioFocus`、`CarAudioFocus`、`CarAudioDynamicRouting`、音量策略回调 | 谁可以播放、多个声音如何并发、播放落到哪个输出 | 初始化时注册；用户/设备/焦点变化时更新 |
| HAL 适配 | `AudioControlWrapper`、`HalAudioFocus`、`HalAudioGainCallback`、`HalAudioModuleChangeCallback` | 如何把车载控制意图传给 HAL、如何接收 HAL 回调 | 与 HAL 绑定；Binder 死亡时重连或降级 |
| 运行协调 | 用户切换、设备回调、播放监控、电源/恢复 | 系统状态变化后，前面的模型如何保持一致 | 跟随 CarService 生命周期；audioserver 重启后重建 |

这四组对象的存在，解释了一个常见误判：**音量面板显示非零，不代表硬件非静音；焦点已授予，不代表播放器已 started；路由配置存在，不代表轨道已经落到该输出。** 每个对象只回答一部分问题，必须联合观察。

## 五、控制面：一次焦点请求如何跨进程

焦点是应用契约与车载策略的交汇点。当前基线的真实路径不是“应用直接调用 CarAudioFocus”，而是：

1. 应用调用 `AudioManager.requestAudioFocus()`。
2. `AudioService.requestAudioFocus()` 把请求交给 `MediaFocusControl.requestAudioFocus()`，见 `AudioService.java:11901` 与 `MediaFocusControl.java:1162`。
3. CarAudioService 在初始化时通过 `AudioPolicy.Builder.setIsAudioFocusPolicy(true)` 注册了一个焦点策略，监听器是 `CarZonesAudioFocus`，见 `CarAudioService.java:2368` 与 `CarAudioService.java:2373`。
4. `CarZonesAudioFocus.onAudioFocusRequest()` 根据 `AudioFocusInfo` 找到对应音区，再调用该音区的 `CarAudioFocus.onAudioFocusRequest()`，见 `CarZonesAudioFocus.java:238` 与 `CarAudioFocus.java:754`。
5. `CarAudioFocus` 在 `mFocusHolders` / `mFocusLosers` 中维护结果，并把 GRANTED、LOSS、DELAYED 等结果回传。

这条路径有一个容易漏掉的事实：**CarAudioService 注册的是“焦点策略”，不是普通的路由 mix。** 因此它能接管焦点仲裁，绕开 framework 默认的 ducking 逻辑；但焦点策略注册失败会抛出 `IllegalStateException`。异步初始化路径会捕获该异常并记录 `car audio service initialization failed`，随后仍把 `mInitCompleted` 置为 true，见 `CarAudioService.java:542`。所以“初始化完成”不等于所有策略都注册成功，必须结合日志和 dump 判断。

```mermaid
%%{init: {"sequence": {"useMaxWidth": false}}}%%
sequenceDiagram
    participant App as 媒体应用
    participant AM as AudioManager
    participant AS as AudioService
    participant MFC as MediaFocusControl
    participant CZF as CarZonesAudioFocus
    participant CAF as CarAudioFocus
    App->>AM: requestAudioFocus(request)
    AM->>AS: Binder requestAudioFocus
    AS->>MFC: requestAudioFocus(aa, type, cb)
    MFC->>CZF: onAudioFocusRequest(afi, result)
    CZF->>CZF: 按 zoneId 选择音区
    CZF->>CAF: onAudioFocusRequest(afi, result)
    CAF->>CAF: 更新 holders / losers / delayed
    CAF-->>MFC: 焦点结果
    MFC-->>AS: 结果
    AS-->>AM: 结果
    AM-->>App: GRANTED / LOSS / DELAYED
```

图中省略了 `AudioPolicy` 注册和 Binder 线程切换；注册入口在 `CarAudioService.setupFocusControlAudioPolicyLocked()`，焦点栈字段在 `CarAudioFocus` 的 `mFocusHolders`、`mFocusLosers` 与 `mDelayedRequest`。这些细节会在第 08 篇展开。

## 六、数据面：PCM 如何到达 HAL

数据面与控制面是两条不同的路径。当前基线的普通流式播放顺序是：

1. 应用创建 `AudioTrack`，native 侧进入 `AudioTrack::createTrack_l()`，见 `AudioTrack.cpp:1765`。
2. `AudioTrack` 通过 Binder 请求 `AudioFlinger::createTrack()`，见 `AudioFlinger.cpp:1038`。
3. AudioFlinger 在创建轨道的过程中调用 `AudioPolicyService::getOutputForAttr()` 选择输出，见 `AudioPolicyInterfaceImpl.cpp:360`；策略实现继续进入 `AudioPolicyManager`。
4. AudioFlinger 在选定的输出线程上创建/挂接 track，`PlaybackThread` 负责混音或直出。
5. 应用写入的 PCM 进入 AudioFlinger 的共享缓冲/轨道，由 `PlaybackThread` 周期性送到 Audio HAL。

因此，不能把顺序画成“应用先调用 AudioPolicyService，再由 APS 创建 AudioFlinger 轨道”。**AudioTrack 先进入 AudioFlinger，AudioFlinger 在 createTrack 内部向 APS 要输出选择**，这是当前实现的关键顺序。

```mermaid
%%{init: {"sequence": {"useMaxWidth": false}}}%%
sequenceDiagram
    participant App as 媒体应用
    participant AT as AudioTrack
    participant AF as AudioFlinger
    participant APS as AudioPolicyService
    participant APM as AudioPolicyManager
    participant PT as PlaybackThread
    participant HAL as Audio HAL
    App->>AT: new AudioTrack / write
    AT->>AF: createTrack(request)
    AF->>APS: getOutputForAttr(attr, session)
    APS->>APM: getOutputForAttr(...)
    APM-->>APS: output / device
    APS-->>AF: output selection
    AF->>PT: 创建/挂接 track
    AF-->>AT: track handle
    App->>AT: write PCM
    AT->>AF: 共享缓冲写入
    PT->>HAL: write / transfer PCM
```

图中的 `PlaybackThread` 可能是普通混音线程、直出线程或 mmap 线程；具体类型取决于格式、flags、设备能力和策略，第 15、16 篇会展开。本文只需要记住：**CarAudioService 不在 PCM 路径上，AudioControl HAL 也不在 PCM 路径上。**

## 七、配置面：默认值与真实来源

音频行为首先由资源开关决定。当前基线的基础 `config.xml` 默认值如下（产品 overlay/RRO 可以覆盖）：

| 资源 | 默认值 | 影响 |
|---|---:|---|
| `audioUseDynamicRouting` | `false` | false 时走 legacy 模式，不建立动态 zone/mix |
| `audioUseCoreVolume` | `false` | 是否使用 core audio volume group |
| `audioUseCoreRouting` | `false` | 是否使用 core audio routing/ProductStrategy |
| `audioUseCarVolumeGroupMuting` | `false` | 是否启用音量组静音模型 |
| `audioUseHalDuckingSignals` | `true` | 是否把 duck 请求发给 AudioControl HAL |
| `audioEnableAudioFocusEnforcement` | `true` | 是否启用焦点强制执行 |
| `audioFocusEnforcementRelaxedWhileParked` | `true` | 停车时是否放宽执行 |
| `audioUseFadeManagerConfiguration` | `false` | 是否使用 fade manager 配置 |
| `audioUseIsolatedAudioFocusForDynamicDevices` | `false` | 动态设备是否使用隔离焦点 |

这些默认值来自 `packages/services/Car/service/res/values/config.xml:27` 起的资源定义。**基础资源默认 `audioUseDynamicRouting=false`，不等于所有 AAOS 产品都运行在 legacy 模式**；模拟器和产品通常通过 overlay 打开。分析设备时必须同时看：资源覆盖、aconfig flag、HAL 能力和实际运行日志。

配置加载顺序也不是“只读一个 XML”：

- 先尝试通过 AudioControl HAL 获取音区配置，前提是 `Flags.audioControlHalConfiguration()` 打开且 HAL 支持 `AUDIOCONTROL_FEATURE_AUDIO_CONFIGURATION`。
- 条件不满足或 HAL 没有返回配置时，回退到 `car_audio_configuration.xml`。
- 加载后必须通过 `CarAudioZonesValidator.validate()` 校验；校验失败会阻止后续策略注册。

对应入口是 `CarAudioService.loadAndInitCarAudioZonesLocked()`，见 `CarAudioService.java:2152`；更完整的解析、校验和失败分类在第 02 篇展开。

## 八、两类 HAL 的契约边界

Audio HAL 与 AudioControl HAL 都带 “Audio”，但职责不同：

| 能力 | Audio HAL | AudioControl HAL |
|---|---|---|
| 流/端口/patch | 是，核心契约 | 否 |
| PCM 传输 | 是，AudioFlinger 通过流写入 | 否 |
| duck 设备列表 | 否 | 是，`onDevicesToDuckChange()` |
| mute 设备列表 | 否 | 是，`onDevicesToMuteChange()` |
| 外部音源焦点请求 | 否 | 是，`registerFocusListener()` / `IFocusListener` |
| 设备 gain 反馈 | 否 | 是，`setAudioDeviceGainsChanged()` / `registerGainCallback()` |
| 前后声场 fade | 否 | 是，`setFadeTowardFront()` |
| 音区配置下发 | 否 | 可选，`getCarAudioZones()` 等配置接口 |

关键方法在 `hardware/interfaces/automotive/audiocontrol/aidl/android/hardware/automotive/audiocontrol/IAudioControl.aidl`：`onDevicesToDuckChange` 第 96 行、`onDevicesToMuteChange` 第 108 行、`registerFocusListener` 第 120 行、`setFadeTowardFront` 第 142 行、`setAudioDeviceGainsChanged` 第 175 行、`registerGainCallback` 第 189 行、`setModuleChangeCallback` 第 202 行、`getCarAudioZones` 第 248 行。

需要特别区分三种“fade”：

- **ducking**：为了并存而临时压低某路声音，导航结束后恢复。
- **fade-out/fade-in**：焦点切换时播放器增益随时间的曲线。
- **fader**：AudioControl HAL 的前后声场分布，参数不是时间。

把三者都叫 “fade”，会在配置评审和排障中直接产生责任错配。

## 九、运行观测：先取快照，再做定向过滤

一次播放问题，建议按“进程 → 模型 → 策略 → 数据 → 设备”的顺序取证据：

| 观察层 | 命令 | 看什么 | 不能单独证明什么 |
|---|---|---|---|
| 进程 | `adb shell ps -A \| grep -E 'car|audioserver'` | CarService 实际进程名、audioserver 是否存在 | 不能证明服务已初始化完成 |
| 车载模型 | `adb shell dumpsys car_service` | zones、zone config、volume groups、focus enforcement、HAL 状态 | 不能证明应用已获得焦点 |
| 系统焦点/音量 | `adb shell dumpsys audio` | focus stack、播放器、音量、mute | 不能证明轨道落到哪个设备 |
| 播放线程 | `adb shell dumpsys media.audio_flinger` | tracks、threads、patches、underrun 计数 | 不能证明策略为什么选这个输出 |
| 策略/mix | `adb shell dumpsys media.audio_policy` | mixes、outputs、devices、策略 | 不能证明 HAL 已实际发声 |
| 用户 | `adb shell am get-current-user` / `dumpsys activity` | 当前用户、前台应用 | 不能证明 occupant zone 映射正确 |

`CarAudioService.dump()` 的入口在 `CarAudioService.java:917`。不同产品可能增删字段，阅读时应以当前实现的 dump 代码为准，不要只记某次输出的固定文本。

一个可复用的判断顺序：

1. 播放器是否真正 started，并持续写入？
2. 焦点请求结果是什么？是 GRANTED、LOSS、DELAYED，还是应用根本没有请求？
3. 属性映射到哪个 `CarAudioContext`、哪个音区、哪个 zone config？
4. 轨道被 APS/AudioFlinger 选到哪个 output/device？
5. 对应音量组的 index、mute、gain 限制是什么？
6. 数据是否持续到达 HAL？设备是否接通？HAL 控制回调是否成功？

第一处与预期不一致的状态，通常比最后一条错误日志更接近问题边界。

## 十、失败模式矩阵

| 症状 | 第一证据 | 更可能的层 | 下一步 |
|---|---|---|---|
| 播放器显示播放但完全无声 | 焦点结果、音量组 index/mute | 应用契约 / 音量 | 查 `dumpsys audio` 与 `dumpsys car_service` 的组状态 |
| 后排媒体从驾驶舱出声 | 当前用户、occupant zone、zone 映射 | 身份/音区 | 查 `CarAudioZone` 与用户绑定，不要先调功放 |
| 导航播报后音乐不恢复 | 焦点 holders、duck 设备列表 | 焦点 / duck | 查 `CarAudioFocus` 状态与 HAL unduck 回调 |
| 通话结束后音乐不恢复 | 失焦/恢复回调、应用播放状态 | 应用 / 焦点 | 区分永久失焦、transient loss 与 duck |
| 音量键变化但声音不变 | 选中的 volume group、mute、gain 限制 | 音量 / HAL | 查组选择与 `CarAudioGainMonitor`，不要只看音量条 |
| 切换用户后声音错位 | 当前用户、zone/user 映射 | 音区/用户 | 查用户切换回调与 `setZoneIdForUid()` 结果 |
| audioserver 重启后无声 | `dumpsys car_service` 的恢复状态 | 生命周期 | 查 `CarAudioServerStateCallback` 与策略重注册，见第 23 篇 |

这张表不是排障手册的替代品；它只规定“先看哪一层”。第 24 篇会把五类案例展开成完整的证据链。

## 十一、验收：三条最小用例

在进入具体功能前，建议先建立三条可重复用例：

1. **单应用媒体播放**：固定用户、固定音区、固定 usage。记录属性、context、zone、output device、volume group、焦点结果和实际可闻输出。
2. **两个媒体应用切换**：观察焦点 holders/losers、旧应用是否收到 LOSS、新应用是否真正 started；不要把“新应用开始播放”直接当成“旧应用已停止”。
3. **后排媒体**：指定后排用户/乘员，验证 occupant zone → audio zone → zone config → device 的映射；再验证音量键是否作用于正确的组。

每条用例至少记录：源码基线、构建号、设备、用户、应用包名/UID、`AudioAttributes`、焦点结果、zone/group/device 标识、观测命令与时间点。只记录“听起来正常/不正常”，无法支持后续回归。

## 十二、这一篇在系列中的位置

前八篇先建立模型和调用链：02 讲启动与配置，03 讲应用契约，04 讲属性与 context，05 讲音区/用户/乘员，06 讲动态路由，07 讲 core routing/volume，08 讲焦点。随后进入 duck/fade、执行、音量、HAL、播放、录音、语音、蓝牙、外源、共享、动态设备、电源恢复与排障。

读完后应能回答三个问题：

- 一个播放请求在哪些进程、哪些类之间流转？
- 哪些状态属于应用、哪些属于 CarAudioService、哪些属于 Android 音频栈或 HAL？
- 遇到“没声音/走错音区/被压低/音量无效”时，第一份证据应该取什么？

如果这三个问题还答不清，先不要进入具体配置调优；否则很容易把策略问题当成数据问题，或把 HAL 问题当成应用问题。

<!-- series-navigation -->
## 系列导航

[系列目录]({{< relref "/domains/caraudio-guide.md" >}})

[下一篇：启动流程与配置体系]({{< relref "/domains/caraudio-02-startup-and-configuration.md" >}})