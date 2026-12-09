---
title: "AAOS Audio设计原理与应用 15 播放管线与Audio HAL"
description: "沿当前源码中的AudioTrack创建、写入、输出选择和AIDL流协议解释音频数据如何到达设备。"
date: 2026-10-23T12:00:00+08:00
weight: 15
tags: ["Android", "AAOS", "Audio", "Android 16"]
ShowToc: true
TocOpen: true
draft: false
isCJKLanguage: true
url: "/android-automotive-os-dev/caraudio/15-playback-pipeline-and-audio-hal/"
categories: ["音频与语音"]
series: "CarAudio"
source_baseline: "android-16.0.0_r4"
source_verified: "2026-12-09"
---

应用取得音频焦点，播放器进度也在走，但目标座位没有声音。焦点成功只解决播放资格，声音还要经过输出选择、轨道建立、缓冲传输、服务端处理和硬件输出。本篇从普通 AudioTrack 播放路径解释这些步骤，区分控制调用与样本数据，并说明 CarAudio 的路由配置如何在 native 层被使用。

压缩卸载、MMAP、直出等路径具有额外分支，不应把一张普通混音时序图理解成所有声音的唯一道路。本文先给出可复用的身份链和缓冲模型，再展开普通流式播放的创建、写入和 HAL 交互。

## 一、结论：五个阶段，两条路径

一次普通播放可以拆成五个阶段：

| 阶段 | 主要执行者 | 产出/状态 | 典型证据 |
|---|---|---|---|
| 资格 | 应用 + `AudioService`/`MediaFocusControl` + `CarAudioFocus` | 焦点结果、播放意图 | `dumpsys audio` 焦点栈 |
| 输出选择 | `AudioPolicyService`/`AudioPolicyManager` | output、device、mix | `dumpsys media.audio_policy` |
| 建轨 | `AudioTrack` + `AudioFlinger` | track handle、共享缓冲、线程 | `dumpsys media.audio_flinger` |
| 供数 | 应用写入 + `PlaybackThread` 消费/混音 | 持续 PCM、缓冲水位 | track/thread dump、trace |
| 输出 | Audio HAL + 设备/硬件 | 流状态、实际声音 | HAL 日志、设备状态、听感 |

**控制路径**（焦点、策略、建轨、patch）和**数据路径**（共享缓冲、混音、HAL 队列）不是同一条链。控制调用成功，只能说明对象或策略建立成功；数据是否持续、是否被消费、是否到达硬件，需要另一组证据。

## 二、源码地图

| 层 | 类/方法 | 作用 | 源码锚点 |
|---|---|---|---|
| 客户端 | `AudioTrack::createTrack_l()` | 创建 native track、请求 AudioFlinger | `frameworks/av/media/libaudioclient/AudioTrack.cpp:1765` |
| 客户端 | `AudioTrack::write()` | 同步/异步写入客户端缓冲 | `frameworks/av/media/libaudioclient/AudioTrack.cpp:2262` |
| audioserver | `AudioFlinger::createTrack()` | 服务端创建 track、选择输出 | `frameworks/av/services/audioflinger/AudioFlinger.cpp:1038` |
| audioserver | `AudioSystem::getOutputForAttr()` 调用点 | createTrack 内请求输出选择 | `frameworks/av/services/audioflinger/AudioFlinger.cpp:1082` |
| audioserver | `AudioFlinger::openOutput_l()` | 打开输出、创建线程 | `frameworks/av/services/audioflinger/AudioFlinger.cpp:2871` |
| audioserver | `AudioPolicyService::getOutputForAttr()` | 策略服务端入口 | `frameworks/av/services/audiopolicy/service/AudioPolicyInterfaceImpl.cpp:360` |
| audioserver | `AudioPolicyManager::getOutputForAttrInt()` | 属性、mix、设备、输出选择 | `frameworks/av/services/audiopolicy/managerdefault/AudioPolicyManager.cpp:1301` |
| audioserver | `PlaybackThread` | 混音/直出线程 | `frameworks/av/services/audioflinger/Threads.h:1064` |
| audioserver | `MixerThread`/`DirectOutputThread`/`OffloadThread`/`SpatializerThread`/`MmapThread` | 不同处理路径 | `frameworks/av/services/audioflinger/Threads.h:1679`、`1812`、`1898`、`2028`、`2291` |
| HAL | `IModule.openOutputStream()` | 打开 HAL 输出流 | `hardware/interfaces/audio/aidl/android/hardware/audio/core/IModule.aidl:491` |
| HAL | `IModule.setAudioPatch()` | 建立/更新端口连接 | `hardware/interfaces/audio/aidl/android/hardware/audio/core/IModule.aidl:568` |
| HAL | `StreamDescriptor` | FMQ、缓冲与流状态机 | `hardware/interfaces/audio/aidl/android/hardware/audio/core/StreamDescriptor.aidl:128` |
| libaudiohal | `StreamOutHalAidl::write()` | 把数据写入 AIDL 流 | `frameworks/av/media/libaudiohal/impl/StreamHalAidl.cpp:1066` |

表中路径均相对本地 AOSP 树；需要在线打开时，可用导读“源码基线”表中的 `android-16.0.0_r4` 标签定位对应项目，再按路径和行号查找。

<figure style="width:min(1560px, calc(100vw - 48px));position:relative;left:50%;transform:translateX(-50%);margin:1.5rem 0;">
  <iframe src="../../../diagrams/aaos-audio-playback.html" title="AAOS Audio Playback Data Path" width="100%" height="1180" loading="lazy" style="display:block;border:1px solid #cbd5e1;border-radius:8px;background:#fff;"></iframe>
  <figcaption style="font-size:0.9rem;margin-top:0.6rem;">绿色为 PCM 数据路径，蓝色为建轨、输出选择与线程创建等控制关系。可<a href="../../../diagrams/aaos-audio-playback.html" target="_blank" rel="noopener">单独打开架构图</a>。</figcaption>
</figure>

## 三、创建轨道：为什么先进入 AudioFlinger

当前基线的普通流式创建顺序不是“应用先调用 AudioPolicyService，再由 APS 创建 AudioFlinger 轨道”，而是：

1. Java `AudioTrack` 完成参数配置，进入 native `AudioTrack::createTrack_l()`。
2. `AudioTrack` 获取 `IAudioFlinger`，把属性、格式、flags、session、客户端信息打包成 `CreateTrackRequest`，调用 `AudioFlinger::createTrack()`。
3. `AudioFlinger::createTrack()` 在创建过程中调用 `AudioSystem::getOutputForAttr()`，向 `AudioPolicyService` 请求输出选择；策略继续进入 `AudioPolicyManager::getOutputForAttrInt()`。
4. 如果目标输出尚未打开，AudioFlinger 通过 `openOutput_l()` 调用 HAL 的 `openOutputStream()`；如果输出已存在，可以复用。
5. AudioFlinger 在选定的 `PlaybackThread` 上创建/挂接 track，返回 track handle、共享缓冲和实际配置。

对应代码：`AudioTrack.cpp:1765`、`AudioFlinger.cpp:1038`、`AudioFlinger.cpp:1082`、`AudioPolicyInterfaceImpl.cpp:360`、`AudioPolicyManager.cpp:1301`、`AudioFlinger.cpp:2871`。

这条顺序有一个重要的诊断含义：**如果 createTrack 失败，继续调用 write 没有意义。** 应先确认策略是否找到输出、设备是否可用、HAL 是否接受所请求的格式和缓冲，而不是先怀疑应用解码。

```mermaid
%%{init: {"sequence": {"useMaxWidth": false}}}%%
sequenceDiagram
    participant App as 应用
    participant AT as AudioTrack
    participant AF as AudioFlinger
    participant APS as AudioPolicyService
    participant APM as AudioPolicyManager
    participant HAL as Audio HAL
    participant PT as PlaybackThread
    App->>AT: new AudioTrack / play
    AT->>AF: createTrack(request)
    AF->>APS: getOutputForAttr(attr, session)
    APS->>APM: getOutputForAttrInt(...)
    APM-->>APS: output / device / mix
    APS-->>AF: output selection
    opt 输出尚未打开
        AF->>HAL: openOutputStream(config)
        HAL-->>AF: stream + actual config
    end
    AF->>PT: 创建/挂接 track
    AF-->>AT: track handle + buffer
    AT-->>App: 初始化结果
    App->>AT: write(PCM)
    AT->>AF: 共享缓冲写入
    PT->>HAL: write / transfer
```

图中的 `opt` 是条件分支，不是每次 createTrack 都新建硬件流。返回给客户端的采样率、缓冲大小和 flags 也应视为“服务端接受值”，不能直接等同于构造器入参；尤其快速路径只是偏好，AudioFlinger 可以拒绝并调整。

## 四、缓冲与线程：谁拥有什么

普通混音路径至少涉及下列缓冲/队列。具体实现会随线程类型和 HAL 变化，但这张表可以避免把“write 成功”误认为“已经播放”。

| 缓冲/队列 | 所在位置 | 生产者 | 消费者 | 关键语义 |
|---|---|---|---|---|
| 解码/业务缓冲 | 应用进程 | 解码器/音源 | `AudioTrack.write()` | 应用自己的缓存，和系统 underrun 不是同一指标 |
| 客户端共享缓冲 | 应用与 audioserver 映射 | 应用写入 | AudioFlinger track | 写入返回表示接受字节数，不表示已播放 |
| 线程混音缓冲 | audioserver | `PlaybackThread` 混音 | HAL 写入 | 多 track 可混合到同一输出 |
| HAL/FMQ 缓冲 | HAL 进程 | AudioFlinger/`StreamOutHalAidl` | HAL 高优先级线程 | 高频数据不走逐次 Binder |
| 硬件/FIFO | 设备/编解码器 | HAL/DMA | 硬件消费 | 受时钟、供电、总线影响 |

```mermaid
flowchart LR
    subgraph APP[应用进程]
        DEC[解码/音源] --> AT[AudioTrack client]
        AT --> CB[共享缓冲]
    end
    subgraph AS[audioserver]
        AF[AudioFlinger createTrack] --> TR[Track]
        TR --> PT[PlaybackThread]
        PT --> MIX[混音/格式处理]
    end
    subgraph HAL[HAL 进程]
        SO[StreamOut HAL / FMQ]
        DEV[设备/端口]
    end
    AT -. createTrack .-> AF
    AF -. getOutputForAttr .-> APS[AudioPolicyService]
    CB -- write --> TR
    MIX -- transfer --> SO --> DEV
```

图中虚线是控制路径，实线是数据路径；`AudioPolicyService` 只参与输出选择，不在 PCM 样本链上。共享缓冲、线程混音缓冲和 HAL 队列的具体实现会随线程类型变化，不能把这张图当成 MMAP/Offload 的统一模型。

线程类型由格式、flags、设备能力和策略共同决定：

| 线程类型 | 典型用途 | 数据路径特点 |
|---|---|---|
| `MixerThread` | 普通多轨混音 | 软件混音、格式转换、音量处理后写 HAL |
| `DirectOutputThread` | 直出/少处理路径 | 绕过或减少软件混音，具体仍受格式与 HAL 约束 |
| `OffloadThread` | 压缩卸载 | 压缩数据交给硬件解码/播放，CPU 与缓冲模型不同 |
| `SpatializerThread` | 空间音频 | 在混音路径上增加空间化处理 |
| `MmapThread` | MMAP/低延迟 | 客户端与 HAL 共享缓冲，No-IRQ 模式另有约束 |

这些类都在 `Threads.h` 中定义，选择逻辑从 `AudioFlinger::openOutput_l()` 开始。不要把“请求 FAST”直接写成“最终使用 MmapThread”；请求是否被接受，要看输出能力、格式、flags 和 HAL 返回。

## 五、一个硬件输出可以承载多个轨道

AudioFlinger 的 output 对应一条服务端输出路径，track 对应某个客户端的播放实例。普通混音场景下，多条 track 可以进入同一 `MixerThread`，再写往同一个 HAL stream。

这解释了两个常见现象：

- 同一个输出上的多个应用共享硬件路径，某个应用的音量、静音或 duck 可能影响整条输出的听感；设备级 duck 的作用范围不等于单个应用。
- 每个 App 都想象成独占一条扬声器线路，会误解混音、音量组和设备 duck 的影响范围。

共享线程不自动等于音区泄漏，独立线程也不自动证明物理隔离；两者之间还有 mix、patch、HAL 和硬件映射。声学结果与系统对象必须对应验证，不能仅凭线程数量推断座位独立性。

## 六、写入语义：write 返回字节数，不是播放进度

`AudioTrack::write()` 在同步写模式下反复获取可写缓冲、拷贝数据并释放缓冲，见 `AudioTrack.cpp:2262`。返回值表示本次实际接受的字节数，不是扬声器已经播放的字节数。

应用必须处理部分写入：

```text
remaining = validBytes
position = 0
while remaining > 0 and playbackStillRequested:
    accepted = write(buffer, position, remaining, chosenWriteMode)
    if accepted > 0:
        position += accepted
        remaining -= accepted
    else if accepted == 0:
        waitForNextWritableOpportunity()
    else:
        handleTrackError(accepted)
        break
```

实际代码还要保证有效数据长度与音频帧大小一致。若把短整型数组元素数当成字节数，或把双声道样本数当成帧数，写入长度、进度和延迟统计都会出错。单声道素材可能掩盖问题，切到双声道或不同编码后才暴露。

写入缓冲与服务端消费异步进行：

- `write` 很快返回，只说明数据进入客户端/共享缓冲；下游仍有混音周期、HAL 缓冲和硬件处理。
- `write` 阻塞可能只是缓冲暂时已满，不能直接判断为 Binder 卡死。
- 应用暂停/停止后，已排队的数据仍可能被服务端消费；要区分“立即停止”和“播放完已提交尾音”。

## 七、AIDL 流用队列承载高频交互

Core Audio HAL 的 `StreamDescriptor` 描述快速消息队列和缓冲，它为流接口提供不同于逐次 Binder 事务的音频数据和命令通道。接口要求 HAL 在专用高优先级线程处理数据与命令，并协调 AIDL 调用和队列命令对流内部状态的访问，见 `StreamDescriptor.aidl:128`。

因此“系统通过 Binder 播放声音”只是过度简化的说法：

- Binder 负责建立/控制对象、传递配置和状态。
- 高频 PCM 数据和部分命令通过共享缓冲/FMQ 传递。
- 把每次 write 都画成远程调用携带整块 PCM，会高估通信成本，同时忽略真正的缓冲和线程调度问题。

framework 侧的 `libaudiohal` AIDL 实现负责把旧式内部接口调用转换为对应协议。`StreamOutHalAidl::write()` 进入共同 transfer 路径，见 `StreamHalAidl.cpp:1066`。遇到 AIDL HAL 交互问题时，这一适配层是连接 AudioFlinger 行为与 HAL 队列状态的重要观察点。

## 八、Port 配置和 Patch 描述连接关系

HAL 的 module 暴露端口及其配置，patch 将允许连接的端口配置关联起来。开输出流要求指定已经配置的 mix port；接口允许一些调用顺序，但说明先建立合适连接与缓冲需求的重要性。请求缓冲大小以帧为单位，HAL 可以提供更大缓冲，因此调用者请求值不是最终分配值，见 `IModule.openOutputStream()` 与 `IModule.setAudioPatch()`。

更新 patch 时，HAL 必须满足接口关于连续流处理的约束；无法避免状态变化或需要重建流时应返回相应错误，由客户端协调重新配置。它不是任意把一条连线改到另一个扬声器就必然无缝的承诺。设备切换可能需要不同格式、缓冲与时间同步，用户体验必须沿完整路径验证。

对车载系统，bus address 是连接上层语义与底层端口的重要标识，但它不是 PCM 文件路径。配置 review 应核对 mix port、device port、route、address 和能力组合，而不是只确认某个名字在两份 XML 中都出现。

## 九、用身份链定位无声问题

播放器实例具有 player id，媒体效果关联 session，策略客户端与设备关联 port，服务端输出还有 output handle。这些标识不应混成一个“音频 ID”。

建议按下面的顺序建立身份链：

1. 应用：包名、UID、`AudioAttributes`、session、player id。
2. 策略：mix、output、selected device、device address。
3. 服务端：track、output、thread、patch。
4. HAL：stream、port、actual config、state。
5. 硬件：设备连接、供电、总线、实际可闻输出。

| 观察结果 | 下一步检查 |
|---|---|
| 焦点已授予但没有活动 track | 应用准备、构造错误与生命周期 |
| createTrack 输出选择失败 | 策略规则、设备连接与能力 |
| track 活动但数据不足 | 应用写入、解码缓存和调度 |
| 数据持续消费但设备无声 | 路由、有效增益、静音与 HAL 执行 |
| 仅某个 zone 无声 | UID 归属、mix 匹配与目标地址 |
| 切换设备后才无声 | port/patch 重配、流重建和旧状态 |
| 偶发咔哒/underrun | 缓冲水位、写入节奏、线程调度和 HAL 周期 |

排障命令可以从 `dumpsys media.audio_flinger`、`dumpsys media.audio_policy`、`dumpsys car_service` 和 `dumpsys audio` 获取互补状态，但每份输出都应带同一时间背景。用户在抓取过程中切换音源会改变标识，事后把不同时间的 track 和 output 拼接，容易构造出不存在的因果链。

## 十、失效与恢复属于播放契约

客户端可能遇到无效对象或服务死亡相关错误。应用不能无限重试同一失效轨道，也不能在错误后只把界面播放按钮改为暂停而保留资源。应按实际返回和生命周期重建必要对象，并重新确认属性、路由、焦点资格和效果绑定。

系统侧恢复 audioserver 后，策略、设备状态和车载 callback 也需要重建。一个新 AudioTrack 成功创建，不能证明旧的 HAL 控制状态已经恢复；一条外部静音要求仍然可能存在。恢复验证应贯穿资格、轨道、数据、路由和增益，避免只检查服务进程是否存活。

## 十一、性能路径不是“越快越好”

低延迟、省电、直出、卸载和普通混音是不同目标，不能用一个“性能模式”概括：

- 低延迟需要更小的缓冲和更紧的线程调度，但更容易 underrun。
- 省电路径可能增加缓冲或依赖硬件卸载，延迟不一定最低。
- Direct/Offload 绕过部分软件处理，但受格式、HAL 和硬件能力限制。
- 音效可能改变处理位置和线程路径，不能只看 API 是否成功。

评估性能时，至少记录：线程类型、采样率/格式、缓冲帧数、写入周期、underrun 计数、HAL 周期、CPU 调度和实际测量起止点。没有这些上下文，单独一个“延迟 50 ms”无法比较。

## 十二、验收：两个座位、暂停恢复、设备切换

| 用例 | 操作 | 期望 | 记录 |
|---|---|---|---|
| 双座播放 | 主区与后排各播放可辨认信号 | 两路进入预期 output/device | 属性、UID、session、track、output、device |
| 暂停/恢复 | 暂停后恢复同一 track | 数据继续、无重建错误 | track 状态、缓冲水位、underrun |
| 设备切换 | 拔插/切换输出设备 | 新流/端口/补丁建立，声音到达新设备 | port、patch、HAL stream、actual config |
| audioserver 重启 | 恢复后重新播放 | 策略/轨道/回调重建 | 新旧 track/output、HAL 状态 |
| 双声道/格式变化 | 单声道切双声道或不同采样率 | 写入长度、帧数、延迟统计正确 | frame size、buffer size、accepted bytes |

对只能在真车复现的无声问题，应尽量保留失败时的当前状态，再做恢复动作。重启播放器会销毁原有身份链，虽然可能让声音恢复，却也消除分析所需的 track、port 和输出证据。可以先采集关键 dump 和短时间 trace，再进行恢复，并分别记录恢复前后的对象变化。

## 十三、小结

播放管线的核心不是“调用哪个 API”，而是“控制路径建立了什么对象、数据路径把哪些缓冲连起来”。焦点解决允许播放，策略解决送往哪里，轨道和缓冲解决如何提交数据，处理线程决定怎样加工，HAL 与硬件决定怎样输出。把这些职责连接起来，才能从“应用正在播放”走到“目标座位实际听到正确声音”。

<!-- series-navigation -->
## 系列导航

[系列目录]({{< relref "/domains/caraudio-guide.md" >}})

[上一篇：AudioControl HAL 的设计与应用]({{< relref "/domains/caraudio-14-audio-control-hal.md" >}})

[下一篇：混音、低延迟、Offload 与音效]({{< relref "/domains/caraudio-16-performance-and-effects.md" >}})