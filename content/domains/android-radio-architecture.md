---
title: "Android Radio 架构与实现：从天线到扬声器"
description: "面向入门的 AM/FM/DAB 收音原理、AAOS Broadcast Radio 分层架构、HAL 契约与 8295 平台实测。"
date: 2026-12-14T00:00:00+08:00
weight: 40
tags: ["Android", "AAOS", "Radio", "BroadcastRadio", "HAL", "DAB"]
ShowToc: true
TocOpen: true
draft: false
isCJKLanguage: true
url: "/domains/android-radio/"
categories: ["座舱功能域"]
series: "Android Radio"
source_baseline: "android16-qpr2-release"
source_verified: "2026-12-15"
---

## 一、概述

车载广播接收链路由天线、射频前端、调谐与解调、音频输出和 Android 控制框架组成。应用负责选台、收藏、节目信息展示和音频焦点；调谐、解调与音频路由由 HAL、内核驱动和音频 DSP 完成。Android 框架提供多应用共享 tuner 所需的权限、会话和回调管理，并将厂商实现隔离在 HAL 之后，使应用不依赖具体 tuner 芯片。

本文覆盖三个层面：射频与解调的基本概念、AAOS Broadcast Radio 的分层结构与控制流程、本平台（8295 / AAOS）的实现与实测。第二至三节介绍射频与框架基础，第四至六节描述分层结构和 HAL 契约，第七节给出本平台实测。AOSP 行为以本地 `android16-qpr2-release` 源码为准；产品数据以 2026-12-08 的日志包和同构建 perfetto trace 为准。

### 1.1 职责划分

| 层 | 主要职责 | 边界 |
|---|---|---|
| 应用 | 选台、收藏、节目信息展示、音频焦点 | 不直接访问 tuner，不搬运 PCM |
| Java API | 列举模块、打开会话、下发 tune/seek/step、接收回调 | 不包含厂商 tuner 逻辑 |
| 系统服务 | 权限校验、模块注册、会话生命周期、回调分发 | 不操作 tuner 寄存器 |
| HAL | 实现 `IBroadcastRadio` / `ITunerSession`（AIDL 版本合并为 `IBroadcastRadio`），控制 tuner、解调与音频通路 | 不处理 Android 权限和 UI |
| 内核与硬件 | I2C/SPI 寄存器访问、I2S/TDM/AGM 数据搬运、射频与音频输出 | 不做频道与会话管理 |

### 1.2 证据与口径

文中的产品数据来自以下材料，后文引用时不再重复来源：

- **日志**：2026-12-08 的 VLM 日志包，构建 `14.1.0.60-20261206224405`，覆盖 2026-12-06 23:24 至 12-08 21:28 的 logcat、tombstone 和 CPU 采样。
- **Perfetto**：`sys_high_play_20261208_1621.perfetto-trace`，构建指纹与日志包一致，窗口 21.326 s，8 个 CPU；使用 `sched`、`thread_state` 和 `perf_sample` 三张表。
- **源码**：通用框架行为以 AOSP `android16-qpr2-release` 的 `frameworks/base`、`hardware/interfaces/broadcastradio` 和 `packages/apps/Car/Radio` 为准；本平台构建为 Android 13（指纹 `qti/nurburgring/nurburgring:13/TQ3A.230901.001.C2/14.1.0.60-20261206224405`），产品章节的组件与 HAL 版本以该构建为准。框架服务行号引用 AOSP 16，产品 app 行号引用本平台 Android 13 源码树。

两个 CPU 口径需要区分：

- `polaris-monitor` 的 `CpuCollector` 输出的是**整机 8 核百分比**，并且只在有进程超过阈值时输出诊断行。本文的 237 条日志属于条件样本，均值 3.43% 不代表全天占空比。
- Perfetto 的线程占比按 **on-CPU 时间 / 窗口时长** 计算，得到的是“单核百分比”；除以 8 才是整机百分比。

现有 simpleperf 数据（`simpleperf/*.data`、`simpleperf_20261210/vr_scene*.data`、`ahrender_5s.data`）来自 ADAS、渲染等场景；检索 `broadcastradio`、`BcRadioDef` 和 `sdrMainTask` 的命中数均为 0。本文未将其作为 radio 侧证据；radio 的线程级数据来自同构建 perfetto 与 logcat。

## 二、射频与解调基础

### 2.1 载波与调制

广播电台把基带信号搬移到高频载波上发射。接收端从天线感应到的混合信号中选出目标频道，放大，再把信息从载波上还原。AM 让载波幅度随基带变化，FM 让载波频率随基带变化。AM 通常传播更远、占用带宽更窄，但抗幅度干扰能力较弱；FM 通常抗干扰和音质更好，占用带宽更宽。

### 2.2 调谐与解调链路

典型模拟接收链路：

```text
天线 → 带通滤波 → 低噪声放大(LNA) → 混频器(本振 LO) → 中频滤波(IF) → 解调 → 立体声解码 / RDS → 音频
                                      ↑
                                  选台：改变本振频率
```

- **天线与带通滤波**：天线把空间电磁波转换为电压信号；带通滤波器抑制目标频段之外的强信号。
- **LNA 与 AGC**：低噪声放大器提高微弱信号，自动增益控制避免强台导致后级饱和。
- **混频器与本振**：改变本振频率，把目标射频搬到固定的中频。中频滤波器只让该频段通过，实现选台。
- **解调**：FM 使用鉴频器恢复频率变化，AM 使用包络检波或同步检波恢复幅度变化。
- **立体声解码**：FM 立体声在 19 kHz 放置导频，左右声道差信号调制在 38 kHz 的副载波上；接收端用导频恢复立体声。信号弱时通常切回单声道并做软静音和高频衰减。
- **RDS**：FM 载波上 57 kHz 的附加数据通道，携带电台名称（PS）、节目类型（PTY）、备用频率（AF）和交通信息。RDS 不改变音频，只提供节目信息。

现代车机通常把调谐、解调、立体声解码和 RDS 解码集成在 tuner 芯片或 DSP 中，HAL 通过 I2C/SPI 配置芯片，通过 I2S/TDM 接收音频或 IQ 数据。

### 2.3 频段与区域配置

| 业务 | 频段 | 步进与说明 |
|---|---|---|
| FM | 87.5–108.0 MHz | 中国常用 100 kHz 步进 |
| AM/MW | 531–1602 kHz | 中国常用 9 kHz 步进 |
| DAB Band III | 174–240 MHz | 按频道划分，10A 的中心频率为 208.064 MHz |

频段起止、步进、去加重时间常数和 RDS 开关由**区域配置**决定。同一颗 tuner 在不同国家或车型上需要不同的 `AmFmRegionConfig`。区域配置由 HAL 提供给框架，应用不硬编码频段表。

### 2.4 DAB/DAB+

DAB 将多套节目复用为一个 **ensemble（复用流）**，用 OFDM 调制在一个较宽的频道上发射。接收端先锁定整个 ensemble，再从复用流中选择某个 service。DAB+ 使用 AAC 编码降低码率。

- DAB 的优点是频谱效率高、抗多径，并支持数据业务和节目单；代价是需要专门的 DAB 解调，硬件或软件 SDR 都会带来额外的功耗和 CPU 开销。
- ensemble 未锁定时，接收端只能得到静音或噪声；此时射频和 IQ 采集仍可能持续运行。
- Android 用 `ProgramSelector` 的 DAB 类型标识（service id 等）表示 DAB 电台，而不是简单的频率。
- 若车型不提供 DAB 业务，常开 DAB 解调只会增加功耗和 CPU，HAL 应在配置层关闭该通路。

### 2.5 控制流与音频流

同一套 radio 硬件包含两条相互独立的流：

| 流 | 方向 | 内容 | 典型承载 |
|---|---|---|---|
| 音频流 | tuner → DSP/功放 → 扬声器 | 解调后的 PCM 或模拟音频 | I2S/TDM、AGM、模拟音频线 |
| 控制流 | App ↔ 框架 ↔ HAL ↔ tuner | 选台、扫描、RDS/DAB 节目信息、状态回调 | Binder、HIDL/AIDL、I2C/SPI |

音频 PCM 通常不进入应用进程，也不经过 `BroadcastRadioService` 的 Java 对象。应用只负责选择电台、申请音频焦点、控制静音和音量；声音由 tuner、HAL 和 DSP 通路输出。排障时先区分控制面和音频面，可以避免在错误的层面上排查。

### 2.6 车载接收的工程约束

- **多 tuner**：部分平台使用主 tuner 播放、后台 tuner 扫描或监听备用频率，以实现无感切台。
- **弱信号处理**：立体声/单声道混合、软静音、高频衰减和多径抑制都在 tuner 或 DSP 内完成。
- **区域差异**：频段、步进、去加重和 RDS 开关依赖区域配置。
- **多应用共享**：收音机、媒体中心和语音助手都可能查询电台列表，需要框架统一管理会话和权限。
- **音频焦点**：导航播报和电话接入时，收音机需要 duck 或暂停；音频焦点由应用侧管理，tuner 不感知上层业务。

## 三、Android 框架的职责

如果每个应用都直接打开 `/dev/i2c-*` 操作 tuner，会出现权限失控、多个应用争抢同一硬件、厂商实现无法替换的问题。Android 的做法是：

1. 把 tuner 抽象为 HAL 接口，厂商只实现 HAL，框架和应用不依赖具体芯片。
2. 由 `system_server` 中的 `BroadcastRadioService` 统一管理模块、会话和权限。
3. 应用通过 `RadioManager` / `RadioTuner` 使用收音机，并持有 `ACCESS_BROADCAST_RADIO` 权限。

`RadioManager` 标注为 `@SystemApi` 且类本身为 `@hide`（`frameworks/base/core/java/android/hardware/radio/RadioManager.java:66`），`ACCESS_BROADCAST_RADIO` 的保护级别为 `signature|privileged`（`frameworks/base/core/res/AndroidManifest.xml:2967`）。这套 API 面向系统应用和特权应用，不是普通第三方 SDK。设备是否具备广播收音能力由 `FEATURE_BROADCAST_RADIO` 声明。

因此，Android 的 radio 架构是**控制面框架加厂商数据面**：框架负责“谁能用、怎么用、状态如何回调”，厂商负责“如何配置 tuner、音频从哪里输出”。

## 四、分层架构

下图是 AAOS Broadcast Radio 的分层架构。控制/IPC 路径与射频/音频数据路径分开表示，虚线表示异步通知。图中省略了 `RadioModule`、节目列表缓存和厂商内部线程，正文会补充。

<figure style="width:min(1400px, calc(100vw - 48px));position:relative;left:50%;transform:translateX(-50%);margin:1.5rem 0;">
  <iframe data-architecture-diagram="android-broadcast-radio-architecture" src="../../diagrams/android-radio-architecture.html" title="Android Broadcast Radio Architecture" loading="lazy" style="display:block;box-sizing:border-box;width:100%;height:900px;border:1px solid #dadce0;border-radius:8px;"></iframe>
  <figcaption style="font-size:0.9rem;margin-top:0.6rem;">图内可滚动查看完整架构，或<a href="../../diagrams/android-radio-architecture.html" target="_blank" rel="noopener">单独打开架构图</a>。图中以 8295 平台的 TDA7708/TDA7707 作为硬件示例；AOSP 不规定具体 tuner 型号。图源模型：<a href="models/android-radio-architecture.diagram.json">android-radio-architecture.diagram.json</a>。</figcaption>
</figure>
<script src="../../diagrams/embed.js" defer></script>

### 4.1 各层组件

| 层 | 真实组件 | 职责 |
|---|---|---|
| 应用 | `com.android.car.radio` | 收音机 UI、`RadioAppService`（MediaBrowserService）、收藏与扫描交互、音频焦点 |
| Java API | `RadioManager`、`RadioTuner` | 列举模块、打开会话、tune/seek/step、注册回调 |
| 系统服务 | `BroadcastRadioService`、`RadioModule`、`TunerSession` | 模块发现、权限校验、会话生命周期、回调分发、节目列表缓存 |
| HAL | `android.hardware.broadcastradio@2.0-service` 或 AIDL 版本 | 实现 `IBroadcastRadio` / `ITunerSession`（AIDL 合并为 `IBroadcastRadio`），控制 tuner、解调与音频通路 |
| 内核 | `i2c-dev`、`snd-pcm` 或厂商音频驱动 | I2C/SPI 寄存器访问，I2S/TDM/AGM PCM 与 IQ 数据搬运 |
| 硬件 | 天线、tuner IC、音频 DSP/功放、扬声器 | 射频接收、调谐、解调、音频放大输出 |

### 4.2 三个容易混淆的边界

**控制面与音频面分离。** `RadioManager.openTuner(..., withAudio=true)` 表示这次会话请求音频源，但音频由 HAL 和 tuner 通路输出，应用不会收到 PCM。应用侧的 `AudioStreamController` 管理的是音频焦点、静音和播放状态，不是音频数据本身。

**多个客户端会话共享同一个 HAL tuner。** HIDL 2.0 路径中，`RadioModule.openSession()` 会缓存 `mHalTunerSession`，多个 Java `TunerSession` 复用同一个 HAL session（`frameworks/base/services/core/java/com/android/server/broadcastradio/hal2/RadioModule.java:201`）。AIDL 路径中，每个模块对应一个 `IBroadcastRadio` 实例，多个 Java `TunerSession` 共享该实例，框架只在第一个会话创建时设置 HAL 回调（`.../broadcastradio/aidl/RadioModule.java:255`）。因此，“应用关闭会话”不等于“HAL 关闭 tuner”。

**回调是异步的。** `tune()` 返回成功只代表命令已下发，真正切台完成要看 `onCurrentProgramInfoChanged`；失败通过 `onTuneFailed` 返回；扫描结果通过 `onProgramListUpdated` 分批到达。HIDL 2.0 的 `ITunerSession.hal` 明确要求 tune、scan、step 的结果通过回调上报，方法本身只返回调度状态。只检查 `tune()` 的返回值，无法判断电台是否已经锁定。

## 五、控制流程

### 5.1 开机：HAL 注册与模块发现

1. 厂商 HAL 进程启动，将 `android.hardware.broadcastradio@2.0::IBroadcastRadio/amfm` 注册到 HIDL Service Manager；AIDL 版本则注册 `amfm` 与 `dab` 两个实例。
2. `system_server` 的 `BroadcastRadioService` 在构造时选择实现：如果 `IRadioServiceAidlImpl.getServicesNames()` 返回非空列表，使用 AIDL 实现，否则使用 HIDL 实现（`frameworks/base/services/core/java/com/android/server/broadcastradio/BroadcastRadioService.java:34`）。
3. HAL 2.0 侧通过 `RadioModule.tryLoadingModule()` 调用 `getProperties()`、`getAmFmRegionConfig()` 和 `getDabRegionConfig()`，生成 `ModuleProperties` 并分配 moduleId（调用点 `.../broadcastradio/hal2/BroadcastRadioService.java:72`，实现 `.../hal2/RadioModule.java:161`）。
4. 应用侧 `RadioManager.listModules()` 返回这些模块。

### 5.2 打开收音机

1. 用户点开收音机，`RadioActivity` 通过 `RadioController` 和 `RadioAppServiceWrapper` 以 AIDL 绑定 `RadioAppService`（`packages/apps/Car/Radio/src/com/android/car/radio/RadioController.java:53`）。`RadioAppService` 同时是 `MediaBrowserService`，供媒体浏览使用；它在 `onCreate()` 中创建 `RadioManagerExt` 并调用 `openSession()`（`.../service/RadioAppService.java:109`、`:118`）。
2. `RadioManagerExt.openSession()` 先调用 `listModules()`，本平台固定选择索引 0 的模块，然后调用 `RadioManager.openTuner(moduleId, null, true, callback, handler)`（`.../platform/RadioManagerExt.java:108`、`:123`；框架入口 `frameworks/base/core/java/android/hardware/radio/RadioManager.java:1975`）。第三个参数 `withAudio=true` 表示请求音频源。
3. Binder 进入 `IRadioService.openTuner()`，服务端校验 `ACCESS_BROADCAST_RADIO` 后转给 `RadioModule.openSession()`（`.../broadcastradio/IRadioServiceHidlImpl.java:100`、`.../hal2/RadioModule.java:201`）。
4. `RadioModule` 懒创建 HAL `ITunerSession`，再创建 Java `TunerSession` 返回给客户端，客户端拿到 `RadioTuner`。
5. 如果模块要求初始化，客户端等待 `onConfigurationChanged` 等回调完成后才认为会话可用；`TunerCallbackAdapterExt.waitForInitialization()` 用于处理这一过程。

### 5.3 调台、扫描与节目信息

- **调台**：`RadioTuner.tune(ProgramSelector)` → `ITuner.tune` → Java `TunerSession.tune` → HAL `ITunerSession.tune`。HAL 配置 tuner，锁定后回调 `onCurrentProgramInfoChanged`，框架再转成 `ITunerCallback`。
- **步进**：`RadioTuner.step(direction, skipSubChannel)` 对应 HAL `ITunerSession.step(directionUp)`。
- **搜索**：应用层使用 `RadioTuner.seek(direction, skipSubChannel)`；HIDL 2.0 没有独立的 `seek` 方法，框架把 `seek` 映射到 `ITunerSession.scan(directionUp, skipSubChannel)`（`.../hal2/TunerSession.java:178`）。HIDL 中的 `scan` 是历史命名，语义是 seek 到下一个有效台。
- **节目列表**：现代客户端使用 `RadioTuner.getDynamicProgramList(ProgramList.Filter)`（`RadioTuner.java:411`）获取动态列表；`getProgramList()` 已标记为废弃，当前客户端应使用动态列表 API。HAL 通过 `startProgramListUpdates(filter)` 持续上报增量，`onProgramListUpdated(chunk)` 分批到达，框架的 `ProgramInfoCache` 合并后交给应用。
- **ProgramSelector**：电台的标识结构。FM 以频率作为 primary id，DAB 以 service id 作为 primary id；secondary ids 和 vendor info 用于 AF、HD 子频道等扩展。电台不一定等价于单一频率。

### 5.4 音频输出

以本平台为例（详见第七节）：

1. 应用以 `withAudio=true` 打开会话，HAL 负责建立音频通路。
2. 模拟 FM：tuner 内部完成解调，音频经 I2S/TDM 送入 SoC 音频子系统（AGM/tinyalsa），再由 DSP 和功放输出。
3. DAB：tuner 输出 IQ 样本，HAL 中的 SDR 线程完成数字解调，得到 PCM 后写入音频通路。
4. 应用同时通过 `AudioStreamController` 申请音频焦点（`.../audio/AudioStreamController.java:41`）；导航或电话打断时，应用调用 mute 或 duck，tuner 不一定停止。

### 5.5 关闭、HAL 死亡与竞态

- **关闭会话**：`RadioTuner.close()` → `ITuner.close()` → Java `TunerSession` 从 `RadioModule` 移除；HAL session 按模块生命周期管理。AIDL 路径在最后一个客户端会话关闭时调用 `unsetTunerCallback()`。
- **HAL 死亡**：框架通过 `linkToDeath` 感知，调用 `closeSessions(ERROR_HARDWARE_FAILURE)`，客户端收到 `onError`；应用需要重新 `listModules()` / `openTuner()`。
- **会话销毁竞态**：如果 HAL 在 session 销毁后仍通过旧回调访问会话对象，可能触发 use-after-free。本平台在 2026-12-08 出现过一次，见 7.4。

## 六、HAL 契约：HIDL 2.0 与 AIDL

### 6.1 HIDL 2.0 接口

`IBroadcastRadio`（`hardware/interfaces/broadcastradio/2.0/IBroadcastRadio.hal`）：

| 方法 | 作用 |
|---|---|
| `getProperties()` | 返回模块能力、tuner 数量、支持的频段等 |
| `getAmFmRegionConfig(full)` | 返回 AM/FM 频段、步进、去加重等区域配置 |
| `getDabRegionConfig()` | 返回 DAB 频道表 |
| `openSession(callback)` | 创建 tuner 会话，返回 `ITunerSession` |
| `getImage(id)` | 获取电台图片等元数据 |
| `registerAnnouncementListener(...)` | 注册紧急/交通等公告监听 |

`ITunerSession`：

| 方法 | 作用 |
|---|---|
| `tune(ProgramSelector)` | 调到指定电台 |
| `scan(directionUp, skipSubChannel)` | 搜索下一个/上一个有效台（Java `seek` 的底层实现） |
| `step(directionUp)` | 按步进调谐 |
| `cancel()` | 取消当前 tune/scan/step |
| `startProgramListUpdates(filter)` / `stopProgramListUpdates()` | 开始/停止节目列表上报 |
| `setConfigFlag()` / `isConfigFlagSet()` | 设置/查询配置开关 |
| `setParameters()` / `getParameters()` | 厂商扩展参数 |
| `close()` | 关闭会话 |

HIDL 2.0 的 `ITunerCallback` 包含 `onCurrentProgramInfoChanged`、`onProgramListUpdated`、`onTuneFailed`、`onAntennaStateChange` 和 `onParametersUpdated`。

### 6.2 AIDL 接口

AIDL 版本把模块控制和 tuner 会话合并到同一个 `IBroadcastRadio` 接口中，HAL 侧没有独立的 `ITunerSession` 对象。一个实例对应一个模块（通常对应一个 tuner），默认服务同时暴露 `amfm` 和 `dab` 两个实例（`hardware/interfaces/broadcastradio/aidl/default/broadcastradio-default.rc`）：

```text
service vendor.broadcastradio-default /vendor/bin/hw/android.hardware.broadcastradio-service.default
    interface aidl android.hardware.broadcastradio.IBroadcastRadio/amfm
    interface aidl android.hardware.broadcastradio.IBroadcastRadio/dab
    class hal
    user audioserver
    group audio
```

AIDL `IBroadcastRadio` 提供 `getProperties`、`getAmFmRegionConfig`、`getDabRegionConfig`、`setTunerCallback`、`unsetTunerCallback`、`tune`、`seek`、`step`、`cancel`、`startProgramListUpdates`、`stopProgramListUpdates`、`setConfigFlag`、`isConfigFlagSet`、`setParameters`、`getParameters`、`getImage` 和 `registerAnnouncementListener`。回调 `ITunerCallback` 在 HIDL 2.0 的五个方法之外增加了 `onConfigFlagUpdated`。

### 6.3 两套实现的选择与差异

- 框架在启动时通过 `IRadioServiceAidlImpl.getServicesNames()` 探测 AIDL 服务；列表非空时选择 AIDL，否则回退到 HIDL 2.0（`BroadcastRadioService.java:34-37`）。
- HIDL 2.0 的会话由 `ITunerSession` 对象表示，多个 Java 会话共享缓存的 HAL session；AIDL 在 HAL 侧没有 session 对象，多个 Java 会话共享同一个 `IBroadcastRadio` 实例，回调只在第一个会话建立时设置，最后一个会话关闭时取消。
- 对应用而言两套实现的 `RadioManager` / `RadioTuner` API 相同，差异在框架的 HAL 适配层和厂商实现。

### 6.4 区域配置与节目列表的归属

- HIDL 2.x 与 AIDL HAL 把区域选择从应用移到 HAL/服务侧：应用不再计算频段，`AmFmRegionConfig` 由 HAL 提供。
- 节目列表由 HAL 持续上报，框架缓存并合并，应用收到的是增量 chunk；完整列表通过 `ProgramList` 的当前快照获取，而不是每次触发全量扫描。

## 七、本平台实现与实测

以下内容属于产品实现，不是 AOSP 的强制要求。日志构建为 `14.1.0.60-20261206224405`；perfetto 的构建指纹与之相同。

### 7.1 组件与证据

| 组件 | 实际实现 | 证据 |
|---|---|---|
| HAL 进程 | `/vendor/bin/hw/android.hardware.broadcastradio@2.0-service`，厂商库 `BcRadioDef` | 进程名、`HidlServiceManagement` 注册日志 |
| 模拟 tuner | TDA7708LX52，I2C 地址 0x61，`/dev/i2c-10` | `valid address(0/0x61)`、`type : EStTda7708 - TDA7708LX52` |
| DAB tuner | TDA7707EB，I2C 地址 0x60 | `valid address(1/0x60)`、`type : EStTda7707 - TDA7707EB` |
| DAB 解调 | 软件 SDR（a-Infuser，`dab Only`），IQ 从 `/dev/hs3_i2s` mmap 读取 | `library Standard : 01 (dab Only)`、`[IQ rx inf:mmp]` |
| FM 音频 | `radiotinyalsa` 打开 `radio_fm_capture`，AGM 用例 `TDM-LPAIF_SDR-TX-TERTIARY`，48 kHz/2ch/16 bit | `radio_fm_capture_init/open` 日志 |
| 工程数据 | ANA 与 DIG 各约 1 Hz 采集，通过厂商拼写为 `sendEngneeringData` 的回调上报 | ANA 47,613 条、DIG 47,630 条、`sendEngneeringData` 95,269 条 |

本平台只注册了一个 `amfm` HAL 实例，DAB 由同一 HAL 进程内的 SDR 通路处理；这与 AIDL 默认服务分别暴露 `amfm` 和 `dab` 两个实例的设计不同。

### 7.2 CPU 实测

**日志采样。** `polaris-monitor` 的 237 条超阈值日志中，HAL 进程的整机 CPU 占比最低 1.8%，最高 5.8%，均值 3.43%；每条日志都包含 HAL 进程。样本包含多个 HAL 实例 pid（769、781、788 等），说明观察期内存在多个 HAL 实例，其中包括重启后的实例。

**同构建 perfetto。** 窗口 21.326 s，HAL（pid 788）合计 on-CPU 3,452.9 ms，等于单核的 16.19%、8 核整机的 2.02%。主要线程分布如下：

| 线程 | on-CPU (ms) | 单核占比 | 内核态 perf 样本 | 调度切换/秒 | 备注 |
|---|---:|---:|---:|---:|---|
| `sdrMainTask` | 1,069.1 | 5.01% | 39.1% | 128 | DAB SDR 主循环 |
| `thrHSI2s(0)` | 865.3 | 4.06% | 82.9% | 255 | IQ 数据搬运 |
| `radiomai` (894) | 506.4 | 2.37% | 89.3% | 1,342 | D 状态 3,809.3 ms，11,626 次阻塞 |
| `broadcastradio@` (881) | 332.0 | 1.56% | 65.8% | 856 | HAL 主线程 |
| `mainAlphaTrinit` (879) | 215.4 | 1.01% | 63.2% | 931 | 厂商控制线程 |
| `radiomai` (893) | 206.6 | 0.97% | 91.3% | 932 | 控制/轮询 |
| `radiomai` (878) | 165.5 | 0.78% | 31.3% | 108 | 控制线程 |
| `thrPcm(0)` | 46.3 | 0.22% | — | 25 | PCM 输出 |

按线程分组：

- SDR/IQ 数据面（`sdrMainTask` + `thrHSI2s`）合计 1,934.4 ms，占 HAL on-CPU 的 56.0%。
- 三个 `radiomai` 控制线程合计 878.5 ms，占 HAL 的 25.4%。
- `com.voyah.cockpit.radio` 进程（pid 6381，trace 中主线程名为截断后的 `h.cockpit.radio`）合计 13.2 ms，占单核 0.06%。CPU 主要消耗在 HAL 和厂商线程，不在应用进程。

线程状态还显示明显的调度压力：`radiomai` 894 的 Runnable 状态为 1,323.1 ms（占窗口 6.2%），`broadcastradio@` 为 1,262.8 ms（5.9%）；`radiomai` 894 的 D 状态为 3,809.3 ms（17.9%），共 11,626 次阻塞，折合约 545 次/秒。高切换率与阻塞并存，符合线程频繁等待 I2C/硬件访问的特征，而不是长时间计算。

### 7.3 工程数据与高频轮询

日志中 ANA 与 DIG 各约 1 Hz，合计约 2 次/秒，`sendEngneeringData` 共 95,269 条；另有 `generateRfControlIfStatusNoti` 47,943 条，也接近 1 Hz。本次日志中，工程数据的采集频点固定为 ANA 87.5 MHz、DIG 208.064 MHz，不随节目列表变化。全部 47,630 条 DIG 记录的 `Total Frame` 均为 0，约 98% 的记录电平在 -76 至 -78 dBm；按日志字段，DAB 在整个观察期内没有锁定，但采集和回调仍在持续。

1 Hz 的上报频率不足以解释 HAL 的控制面开销。同构建 trace 中，`radiomai` 894 每秒发生约 1,342 次调度切换，89.3% 的 perf 样本落在内核态，并有 11,626 次 D 状态阻塞；`radiomai` 893 为 932 次/秒、内核态 91.3%；`broadcastradio@` 为 856 次/秒、内核态 65.8%；`mainAlphaTrinit` 为 931 次/秒、内核态 63.2%。这些数据与高频 I2C/硬件轮询的行为一致；工程数据只是该循环上层的 1 Hz 消费者。

从工程角度看，可优化的点有三类：

1. **工程数据按需开启**：量产版本不需要常开 ANA/DIG 工程采集；改为诊断开关或降低频率，可直接减少回调、日志和上层解析。
2. **控制循环事件化或退避**：把固定高频轮询改为中断/状态变化驱动，或在无信号、无会话时降低轮询频率，减少 D 状态阻塞和调度切换。
3. **无业务时关闭 DAB 通路**：DAB 未锁定且车型不提供 DAB 业务时，继续运行 SDR 和 IQ 搬运只会消耗 CPU；应在配置层关闭。

### 7.4 HAL 崩溃案例

2026-12-08 20:58:15.965，HAL 进程（pid 781）的 `radiomai` 线程（tid 854）触发：

```text
FORTIFY: pthread_mutex_lock called on a destroyed mutex (0xb400007b2aa8f920)
```

崩溃前 20:58:14.960 连续出现两条 `Failed sendEngneeringData`（ANA 与 DIG 各一条）。崩溃转储的调用栈为：

```text
CRadioCtrl::execute
  → CRadioManager::execute
  → CRadioManager::updateTunerEngState
  → CRadioApiCb::tunerEngStateUpdated
  → TunerSession::sendEngneeringData
  → std::__1::mutex::lock
  → pthread_mutex_lock
```

从 FORTIFY 报错和调用栈看，tuner session 对象在回调到达前已经销毁，但 `CRadioManager` 的工程状态更新路径仍持有指向旧 session 的指针，并在 `sendEngneeringData` 中对其成员互斥量加锁。这是会话生命周期与异步回调之间的竞态，不是单纯的 tuner 通信失败。HAL 随后由 `tombstoned` 记录为 `tombstone_22` 并重启；重启后重新下载 tuner bootcode、重建实例。

修复方向是明确 session 的所有权：在 session 销毁时注销工程状态回调，或在回调路径上持有弱引用/生命周期令牌；同时保证互斥量与 session 同生命周期。该路径应有回归测试，覆盖“会话关闭与工程数据回调并发”的场景。

### 7.5 证据边界

- perfetto 是 21.326 s 的单窗口，文件名包含 `play`，采集于 12-08 16:21。它足以说明该窗口内的线程分布，但不能代表全天或所有业务场景的占空比。
- `polaris-monitor` 只在有进程超过阈值时输出诊断行，237 条日志的均值 3.43% 是条件均值；不能把它当作 HAL 在全天的平均 CPU。
- 现有 simpleperf 文件检索不到 radio 符号，不能用它们计算 `broadcastradio` 的 CPU 占比；radio 的线程级证据来自同构建 perfetto 的 `sched` / `thread_state` 和 `perf_sample`。
- 7.1 的硬件型号、I2C 地址和音频用例来自本平台日志，换车型或换 HAL 版本后需要重新核对。

## 八、排障入口

先判断问题在控制面还是音频面，再决定检查哪一层。

| 现象 | 优先检查 | 常用手段 |
|---|---|---|
| 完全没声音 | 是否 tune 成功、音频焦点、mute、`withAudio`、DSP/功放路由 | `logcat` 看 `onCurrentProgramInfoChanged` 和 `AudioStreamController`；`dumpsys media.audio_flinger` |
| 有台但声音断续或噪声 | 信号强度、天线、立体声/单声道切换、多径 | HAL 信号质量日志、RDS/DAB SNR |
| 搜索不到台 | 区域配置、天线、seek 阈值、tuner I2C 初始化 | `[SdrTunerControl]` 初始化日志、I2C 错误 |
| 节目名或 RDS 不更新 | RDS 解码、节目列表回调、信号质量 | `onProgramListUpdated`、`sendProgramListInfo` |
| HAL 反复重启 | tombstone、`linkToDeath`、会话销毁竞态 | `/data/tombstones`、`DEBUG` 日志 |
| CPU 偏高 | SDR/DAB 是否常开、控制轮询频率、工程数据与日志量 | `top -H -p <hal_pid>`、perfetto `sched` 和 `thread_state` |

常用命令：

```bash
# 确认 HAL 进程和线程
ps -A | grep -i broadcastradio
top -H -p <hal_pid>

# 查看 radio 相关日志（tag 随厂商实现不同）
logcat -b all -s BcRadioDef RadioService BcRadio2Srv RadioModule

# 查看音频通路
dumpsys media.audio_flinger
```

## 九、术语表

| 术语 | 含义 |
|---|---|
| Tuner | 调谐器，负责选频、放大和混频，常与解调器集成 |
| 解调（Demod） | 从载波上还原音频或数据 |
| IF | 中频，混频后的固定频率，便于滤波和放大 |
| AGC | 自动增益控制 |
| RDS | FM 上的数据通道，提供台名、节目类型、备用频率等 |
| DAB/DAB+ | 数字音频广播，多套节目复用一个 ensemble |
| Ensemble/Multiplex | DAB 的复用流，包含多个 service |
| ProgramSelector | Android 中标识电台的结构（类型、id 和扩展） |
| HAL | 硬件抽象层，厂商实现、框架调用 |
| HIDL/AIDL | Android 的两种 HAL 接口描述与传输方式 |
| Binder | Android 进程间通信机制 |
| SDR | 软件定义无线电，用软件完成解调 |
| IQ | 同相/正交采样，SDR 的原始数据形式 |
| PCM | 脉冲编码调制，数字音频样本 |
| AGM | Qualcomm 音频通用接口，连接 DSP 与音频流 |
| DSP | 数字信号处理器，负责音频路由、音效和放大前处理 |

## 十、参考资料

- AOSP：`frameworks/base/core/java/android/hardware/radio/RadioManager.java`、`RadioTuner.java`、`ITuner.aidl`
- AOSP：`frameworks/base/services/core/java/com/android/server/broadcastradio/`（HIDL 2.0、AIDL 与 HAL 1 实现）
- AOSP：`hardware/interfaces/broadcastradio/2.0/` 与 `hardware/interfaces/broadcastradio/aidl/`
- AOSP Car Radio：`packages/apps/Car/Radio`（`RadioActivity`、`RadioAppService`、`RadioManagerExt`）
- Linux：`Documentation/i2c/dev-interface.rst`、ALSA PCM 文档
- 本平台日志：2026-12-08 logcat（`BcRadioDef`、`radiotinyalsa`、`polaris-monitor`）与同构建 perfetto `sys_high_play_20261208_1621.perfetto-trace`