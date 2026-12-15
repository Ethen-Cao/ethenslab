---
title: "Android Radio 架构与实现：从天线到扬声器"
description: "面向初学者的 AM/FM/DAB 收音原理、AAOS Broadcast Radio 分层架构、HAL 契约与 8295 平台实现排障。"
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
source_verified: "2026-12-14"
---

按下车机上的“收音机”，声音从天线进入、从扬声器出来，中间要经过模拟射频、数字解调、Android 框架、HAL、内核音频驱动和 DSP。对不熟悉 radio 的读者，这条链路最大的门槛不是某个类名，而是分不清“谁在选台、谁在解调、声音到底走哪条路”。

本文先补 radio 的基础知识，再给出 Android Broadcast Radio 的分层架构和关键流程，最后用本平台（8295 / AAOS）的实际实现和日志做对照。读完应能回答三个问题：收音机为什么需要框架和 HAL；调台命令是如何到达 tuner 的；没有声音时应该先查控制面还是数据面。

## 一、先给结论

| 问题 | 一句话回答 |
|---|---|
| Radio 硬件在做什么 | 天线收射频，tuner 选频并放大，解调器把载波上的信息还原成音频或数据 |
| Android 在做什么 | 提供多应用共享 tuner 的控制框架：权限、会话、命令下发和异步回调 |
| 声音经过 App 吗 | 通常不经过。App 只发控制命令和申请音频焦点，PCM 由 tuner/HAL 经 DSP、功放送到扬声器 |
| 厂商在哪里实现 | HAL 进程里。AOSP 定义 `IBroadcastRadio` / `ITunerSession` / `ITunerCallback` 契约，厂商接自己的 tuner、SDR 和音频通路 |

## 二、Radio 基础知识

### 2.1 电磁波、载波和调制

广播电台把声音“搬”到高频电磁波上发射。直接发射声音频率（20 Hz–20 kHz）需要极长的天线，也不现实，所以选一个高频正弦波作为**载波**（carrier），把声音信息加载到载波上，这个过程叫**调制**（modulation）。

- **AM（调幅）**：让载波的**幅度**随声音变化。实现简单、传播远，但抗干扰差，音质有限。
- **FM（调频）**：让载波的**频率**随声音变化。抗干扰好、音质好，但占用带宽更宽，传播距离较短。

收音机做的事正好相反：从天线感应到的微弱电信号中选出想要的频道，放大，再把信息从载波上“卸下来”，这叫**解调**（demodulation）。可以把载波想成货车，调制是装货，解调是卸货；tuner 则是物流园区的门禁，只放行指定车道的车。

### 2.2 天线、调谐器和解调器

典型模拟收音链路：

```text
天线 → 带通滤波 → 低噪声放大(LNA) → 混频器(本振LO) → 中频滤波(IF) → 解调 → 音频
                                      ↑
                                  选台就是改变本振频率
```

- **天线**：把空间中的电磁波转换成电压信号，车载环境通常有 AM/FM 共用或独立天线，部分车型还有分集天线。
- **调谐器（tuner）**：核心是混频器加本振。改变本振频率，就能把不同频道的信号搬到固定的中频（IF），后面的滤波器只让这个中频通过，从而实现“选台”。
- **解调器**：FM 用鉴频器，AM 用包络检波；现代车机常把解调、立体声解码、RDS 解码集成在 tuner 芯片或 DSP 中。
- **AGC（自动增益控制）**：信号弱时加大增益、信号强时减小增益，避免忽大忽小。
- **立体声导频**：FM 立体声在 19 kHz 放一个导频，左右声道差信号调制在 38 kHz 上；收音机用导频恢复立体声。信号弱时会自动切回单声道并做软静音、高频衰减，降低噪声。
- **RDS**：FM 载波上 57 kHz 的附加数据通道，携带电台名称（PS）、节目类型（PTY）、备用频率（AF）、交通信息等。它不改变声音，只提供“节目信息”。

### 2.3 常见频段与中国区配置

| 业务 | 频段 | 步进/说明 |
|---|---|---|
| FM | 87.5–108.0 MHz | 中国常用 100 kHz 步进 |
| AM/MW | 531–1602 kHz | 中国常用 9 kHz 步进 |
| DAB Band III | 174–240 MHz | 按频道划分，如 10A 中心频率 208.064 MHz |

> 频段、步进和去加重时间常数由**区域配置**决定。同一个 tuner 在不同国家/车型上需要不同的 `AmFmRegionConfig`，这不是应用随便传一个参数就能解决的。

### 2.4 数字广播 DAB/DAB+

DAB（Digital Audio Broadcasting）把多套节目复用成一个**复用流（ensemble/multiplex）**，用 OFDM 调制在一个较宽的频道上发射。接收端不是“调一个频率出一个台”，而是先锁定整个 ensemble，再从复用流里选择某个 service。

- 优点：频谱效率高、抗多径、支持数据业务和节目单；DAB+ 使用 AAC 编码进一步降低码率。
- 代价：需要专门的 DAB 解调（硬件或软件 SDR），功耗和 CPU 开销高于模拟 FM；信号没锁定（ensemble 解不出来）时，可能只剩噪声或静音。
- 在 Android 里，DAB 台用 `ProgramSelector` 的 DAB 类型标识（service id 等）表示，而不是简单的频率。
- 国内 DAB 尚未大规模商用；如果车型没有 DAB 业务，HAL 不应让 DAB 解调通路常开（见 7.3）。

### 2.5 从射频到声音：两条“流”

同一套 radio 硬件其实有两条流，排障时必须分开：

| 流 | 方向 | 内容 | 典型承载 |
|---|---|---|---|
| 音频流 | tuner → DSP/功放 → 扬声器 | 解调后的 PCM 或模拟音频 | I2S/TDM、AGM、模拟音频线 |
| 数据/控制流 | App ↔ 框架 ↔ HAL ↔ tuner | 选台、扫描、RDS/DAB 节目信息、状态回调 | Binder、HIDL/AIDL、I2C |

**关键结论**：音频流通常不经过 App 进程，也不经过 `BroadcastRadioService` 的 Java 对象。App 只负责“告诉 HAL 播哪个台、申请音频焦点、控制静音/音量”，真正的声音由 tuner/HAL 和 DSP 通路完成。

### 2.6 车载场景的特殊性

- **多 tuner**：主 tuner 播放，后台 tuner 扫描/监听 AF（备用频率），实现无感切台。
- **弱信号处理**：立体声/单声道混合、软静音、高频衰减、多径抑制。
- **区域差异**：频段、步进、去加重、RDS 开关都依赖区域配置。
- **多应用共享**：收音机、媒体中心、语音助手都可能同时查询电台列表，需要框架做会话和权限管理。
- **音频焦点**：导航播报、电话进来时，收音机要 duck/暂停；这由 App 侧音频焦点控制，而不是 tuner 自己决定。

## 三、Android 为什么需要 Radio 框架

如果每个 App 都直接打开 `/dev/i2c-*` 操作 tuner，会出现三个问题：权限失控、多个 App 争抢同一硬件、厂商实现无法替换。Android 的做法是：

1. 把 tuner 抽象成 **HAL 接口**，厂商只实现 HAL，框架和应用不依赖具体芯片。
2. 由 `system_server` 里的 `BroadcastRadioService` 统一管理模块、会话和权限。
3. 应用通过 `RadioManager` / `RadioTuner` 这类系统 API 使用收音机，必须持有 `ACCESS_BROADCAST_RADIO`（`signature|privileged`）权限。

因此，Android 的 radio 架构本质上是**控制面框架 + 厂商数据面**：框架保证“谁能用、怎么用、状态怎么回调”，厂商保证“怎么调 tuner、声音怎么出来”。

## 四、总体架构

下图是 AAOS 的 Broadcast Radio 分层架构。蓝色是控制/IPC，绿色是数据（射频/音频），虚线是异步通知；图中省略了 `RadioModule`、节目列表缓存和厂商内部线程，正文会补上。

<figure style="width:min(1400px, calc(100vw - 48px));position:relative;left:50%;transform:translateX(-50%);margin:1.5rem 0;">
  <iframe data-architecture-diagram="android-broadcast-radio-architecture" src="../../diagrams/android-radio-architecture.html" title="Android Broadcast Radio Architecture" loading="lazy" style="display:block;box-sizing:border-box;width:100%;height:900px;border:1px solid #dadce0;border-radius:8px;"></iframe>
  <figcaption style="font-size:0.9rem;margin-top:0.6rem;">图内可滚动查看完整架构，或<a href="../../diagrams/android-radio-architecture.html" target="_blank" rel="noopener">单独打开架构图</a>。图中以 8295 平台的 TDA7708/TDA7707 作为硬件示例；AOSP 不规定具体 tuner 型号。图源模型：<a href="models/android-radio-architecture.diagram.json">android-radio-architecture.diagram.json</a>。</figcaption>
</figure>
<script src="../../diagrams/embed.js" defer></script>

### 4.1 各层职责

| 层 | 真实组件 | 职责 | 不该做什么 |
|---|---|---|---|
| 应用 | `com.android.car.radio` | 收音机 UI、`RadioAppService`（MediaBrowserService）、收藏/扫描交互、音频焦点 | 不直接操作 tuner，不搬运 PCM |
| Java API | `RadioManager`、`RadioTuner` | 列举模块、打开会话、tune/scan/step/seek、注册回调 | 不做厂商相关逻辑 |
| 系统服务 | `BroadcastRadioService`、`RadioModule`、`TunerSession` | 模块发现、权限校验、会话生命周期、回调分发、节目列表缓存 | 不实现 tuner 控制细节 |
| HAL | `android.hardware.broadcastradio@2.0-service`（或 AIDL 版本） | 实现 `IBroadcastRadio`/`ITunerSession`，控制 tuner、解调、音频通路 | 不处理 Android 权限和 UI |
| 内核 | `i2c-dev`、`snd-pcm`（或厂商音频驱动） | I2C 寄存器访问、I2S/TDM/AGM PCM 与 IQ 数据搬运 | 不做频道管理 |
| 硬件 | 天线、tuner IC、音频 DSP/功放、扬声器 | 射频接收、调谐、解调、音频放大输出 | 不感知 Android 会话 |

### 4.2 三个容易混淆的边界

**边界一：控制面与音频面分离。**
`RadioManager.openTuner(..., withAudio=true)` 里的 `withAudio` 表示“这次会话需要音频”，但音频由 HAL/tuner 通路输出，App 并不会收到 PCM。App 侧 `AudioStreamController` 管理的是音频焦点、静音和播放状态，不是音频数据。

**边界二：多个 App 会话共享一个 HAL 会话。**
HAL 2.0 的 `RadioModule.openSession()` 会缓存 `mHalTunerSession`，多个 Java `TunerSession`（每个客户端一个）复用同一个 HAL tuner session（见 `frameworks/base/services/core/java/com/android/server/broadcastradio/hal2/RadioModule.java:201`）。因此“App 关闭会话”不等于“HAL 关闭 tuner”。

**边界三：回调是异步的。**
`tune()` 返回成功只代表命令下发成功，真正切台完成要看 `onCurrentProgramInfoChanged`；扫描结果通过 `onProgramListUpdated` 分批回来。只看 `tune()` 返回值会误判“已经播了”。

## 五、关键流程

### 5.1 开机：HAL 注册与模块发现

1. 厂商 HAL 进程启动，把 `android.hardware.broadcastradio@2.0::IBroadcastRadio/amfm` 注册到 HIDL Service Manager（AIDL 版本还会单独暴露 `dab` 实例）。
2. `system_server` 的 `BroadcastRadioService` 在构造时注册服务通知监听（`IServiceManager.registerForNotifications`），见 `BroadcastRadioService.java:33`。
3. 收到通知后，`hal2.BroadcastRadioService` 通过 `RadioModule.tryLoadingModule()` 调用 HAL 的 `getProperties()`、`getAmFmRegionConfig()`、`getDabRegionConfig()`，生成 `ModuleProperties`，分配 moduleId。
4. 应用侧 `RadioManager.listModules()` 看到的就是这些模块。

### 5.2 打开收音机

1. 用户点开收音机，`RadioActivity` 通过 `RadioController` / `RadioAppServiceWrapper` 以 AIDL 绑定 `RadioAppService`（它同时是 `MediaBrowserService`，供媒体浏览）；`RadioAppService` 在 `onCreate()` 里创建 `RadioManagerExt` 并调用 `openSession()`（`RadioAppService.java:109`）。
2. `RadioManagerExt.openSession()` 先 `listModules()`，默认选第一个模块，然后调用 `RadioManager.openTuner(moduleId, null, true, callback)`（`RadioManager.java:1975`）。
3. Binder 进入 `IRadioService.openTuner()`，`BroadcastRadioService` 校验权限后转给 `RadioModule.openSession()`。
4. `RadioModule` 懒创建 HAL `ITunerSession`（`mService.openSession()`），再创建 Java `TunerSession` 返回给客户端，客户端拿到 `RadioTuner`。
5. 如果模块要求初始化，客户端等待 `onConfigurationChanged` 等回调完成后才认为会话可用。

### 5.3 调台、扫描与节目信息

- **调台**：`RadioTuner.tune(ProgramSelector)` → `ITuner.tune` → `TunerSession.tune` → HAL `ITunerSession.tune`。HAL 调 tuner，锁定后回调 `onCurrentProgramInfoChanged`，框架再转成 `ITunerCallback`。
- **扫描/步进**：`scan(direction)`、`step(direction)`、`seek(direction)` 对应 HAL 的扫描/步进；每锁定一个台，HAL 会上报节目信息，框架更新缓存。
- **节目列表**：`startProgramListUpdates(filter)` 让 HAL 持续上报扫描到的台；`onProgramListUpdated(chunk)` 分批到达，`ProgramInfoCache` 合并后给应用。`RadioTuner.getProgramList()` 可以拿当前快照。
- **ProgramSelector**：电台的“身份证”。FM 用频率作为 primary id，DAB 用 service id；secondary ids 和 vendor info 用于 AF、HD 子频道等扩展。不要假设“台 = 一个频率”。

### 5.4 声音是怎么出来的

以本平台为例（详见第七节）：

1. App `withAudio=true` 打开会话，HAL 负责建立音频通路。
2. 模拟 FM：tuner 内部完成解调，音频经 I2S/TDM 送到 SoC 音频子系统（AGM/tinyalsa），再由 DSP/功放输出。
3. DAB：tuner 输出 IQ 样本，HAL 里的 SDR 线程做数字解调，得到 PCM 后送入音频通路。
4. App 同时通过 `AudioStreamController` 申请音频焦点；导航/电话打断时，App 调 mute/duck，tuner 不一定停止。

### 5.5 关闭与异常

- 关闭：`RadioTuner.close()` → `ITuner.close()` → Java `TunerSession` 从 `RadioModule` 移除；HAL session 按模块生命周期管理。
- HAL 死亡：框架通过 `linkToDeath` 感知，调用 `closeSessions(ERROR_HARDWARE_FAILURE)`，客户端收到 `onError`；App 需要重新 `listModules/openTuner`。
- 会话销毁与 HAL 回调存在竞态：如果 HAL 在 session 销毁后仍向旧回调发送数据，可能触发 use-after-free（本平台曾出现，见 7.3）。

## 六、HAL 契约：HIDL 2.0 与 AIDL

### 6.1 服务端接口

`IBroadcastRadio`（HIDL 2.0，`hardware/interfaces/broadcastradio/2.0/IBroadcastRadio.hal`）：

| 方法 | 作用 |
|---|---|
| `getProperties()` | 返回模块能力、tuner 数量、支持的频段等 |
| `getAmFmRegionConfig(full)` | 返回 AM/FM 频段、步进、去加重等区域配置 |
| `getDabRegionConfig()` | 返回 DAB 频道表 |
| `openSession(callback)` | 创建 tuner 会话，返回 `ITunerSession` |
| `registerAnnouncementListener(...)` | 注册紧急/交通等公告监听 |
| `getImage(id)` | 获取电台图片等元数据 |

`ITunerSession`：

| 方法 | 作用 |
|---|---|
| `tune(ProgramSelector)` | 调到指定电台 |
| `scan(direction, skipSubChannel)` | 扫描下一个/上一个台 |
| `step(direction)` | 按步进调谐 |
| `seek(direction)` | 搜索有效台 |
| `cancel()` | 取消当前 scan/seek |
| `startProgramListUpdates(filter)` / `stopProgramListUpdates()` | 开始/停止节目列表上报 |
| `setConfigFlag()` / `isConfigFlagSet()` | 设置/查询配置开关 |
| `setParameters()` / `getParameters()` | 厂商扩展参数 |
| `close()` | 关闭会话 |

回调 `ITunerCallback` 包含 `onCurrentProgramInfoChanged`、`onProgramListUpdated`、`onAntennaState`、`onTuneFailed`、`onParametersUpdated`、`onConfigFlagUpdated` 等。

### 6.2 HIDL 与 AIDL 的关系

- HIDL 2.0 是较老的接口（本平台在用）；较新的 Android 版本引入了 AIDL 版本（`hardware/interfaces/broadcastradio/aidl`），框架通过 `IRadioServiceAidlImpl.getServicesNames()` 自动选择 AIDL 或 HIDL 实现。
- AIDL 默认服务 `android.hardware.broadcastradio-service.default` 同时暴露 `amfm` 和 `dab` 两个实例，进程以 `audioserver` 用户、`audio` 组运行（`broadcastradio-default.rc`）。
- 对应用来说两者无感：`RadioManager`/`RadioTuner` API 不变，差别在 HAL 实现和厂商适配。

### 6.3 区域配置和节目列表的归属

- HAL 2.x 把区域选择从应用移到 HAL/服务侧：应用不再自己算频段，`AmFmRegionConfig` 由 HAL 提供（`RadioManagerExt` 的注释也说明了这一点）。
- 节目列表由 HAL 持续上报，框架缓存并合并，应用拿到的是增量 chunk，不是每次都全量扫描。

## 七、本平台实现（8295 / AAOS 示例）

以下内容来自本平台 2026-12-08 的 logcat 和同构建 perfetto，属于**产品实现**，不是 AOSP 的强制要求。

### 7.1 组件与证据

| 组件 | 实际实现 | 证据 |
|---|---|---|
| HAL 进程 | `/vendor/bin/hw/android.hardware.broadcastradio@2.0-service`，厂商库 `BcRadioDef` | 进程名、`HidlServiceManagement` 注册日志 |
| 模拟 tuner | TDA7708LX52，I2C 地址 0x61，`/dev/i2c-10` | `[SdrTunerControl] type: EStTda7708 - TDA7708LX52` |
| DAB tuner | TDA7707EB，I2C 地址 0x60 | `[SdrTunerControl] type: EStTda7707 - TDA7707EB` |
| DAB 解调 | 软件 SDR（a-Infuser，`dab Only`），IQ 从 `/dev/hs3_i2s` mmap 读取 | `[SdrMainControl] library Standard: 01 (dab Only)`、`[IQ rx inf:mmp]` |
| FM 音频 | `radiotinyalsa` 打开 `radio_fm_capture`，AGM 用例 `TDM-LPAIF_SDR-TX-TERTIARY`，48 kHz/2ch/16bit | `radio_fm_capture_init/open` 日志 |
| 工程数据 | 1 Hz 采集 ANA（FM 87.5 MHz）+ DIG（DAB 208.064 MHz），通过 `sendEngneeringData` 回调上报 | 47,629/47,613/47,027 条日志 |

### 7.2 CPU 与线程分布

- logcat 的 `polaris-monitor` 采样中，HAL 在有会话时整机 CPU 约 2.6–3.9%（8 核折算单核 21–31%），峰值 5.8%；237 次 CPU 超阈值采样里 237 次都进入 Top 进程列表。
- 同构建 12/8 perfetto（21.3 s）：HAL 合计 16.3% 单核（整机 2.0%），其中 `sdrMainTask` 5.0% + `thrHSI2s(0)` 4.1%，SDR+IQ 合计约 56%；`radiomai` 控制/工程数据线程约 26%。
- 同期收音机 App `com.voyah.cockpit.radio` 仅 1.2 ms（0.01% 单核）——CPU 主要花在 HAL/vendor 侧，不是 App 或 Binder 调用风暴。

### 7.3 两个典型问题

**工程数据常开**：只要 tuner session 存在，HAL 每秒采集并上报 FM/DAB 的信号质量（电平、SNR、RDS、DAB 帧统计），即使 DAB 无信号（-77 dBm、0 帧）也持续空转。工程数据所在的 `radiomai` 控制线程合计约占 HAL CPU 的 1/4，且产生约 6–7 行/秒日志。量产可改为按需/降频。

**HAL 崩溃（use-after-free）**：2026-12-08 20:58:15，HAL 在 `TunerSession::sendEngneeringData` 中报 `FORTIFY: pthread_mutex_lock called on a destroyed mutex` 后 SIGABRT。原因是 tuner session 已销毁，radiomain 线程仍在向旧 session 回调；HAL 随后重启并重新下载 tuner bootcode、重建实例。修复方向是会话销毁时注销/加锁回调，避免悬空指针。

## 八、排障入口

先把问题分到控制面还是音频面，再决定看哪一层。

| 现象 | 优先检查 | 常用手段 |
|---|---|---|
| 完全没声音 | 是否 tune 成功、音频焦点、mute、`withAudio`、DSP/功放路由 | `logcat` 看 `onCurrentProgramInfoChanged`、`AudioStreamController`；`dumpsys media.audio_flinger` |
| 有台但声音断续/噪声 | 信号强度、天线、立体声/单声道切换、多径 | HAL 信号质量日志、`RDS`/DAB SNR |
| 扫描不到台 | 区域配置、天线、seek 阈值、tuner I2C 初始化 | `[SdrTunerControl]` 初始化日志、I2C 错误 |
| 节目名/RDS 不更新 | RDS 解码、节目列表回调、信号质量 | `onProgramListUpdated`、`sendProgramListInfo` |
| HAL 反复重启 | tombstone、`linkToDeath`、会话销毁竞态 | `/data/tombstones`、`DEBUG` 日志 |
| CPU 偏高 | SDR/DAB 是否常开、工程数据频率、日志量 | `top -H -p <hal_pid>`、perfetto sched 数据 |

常用命令：

```bash
# 确认 HAL 进程和线程
ps -A | grep -i broadcastradio
top -H -p <hal_pid>

# 看 radio 相关日志（具体 tag 随厂商实现不同）
logcat -b all -s BcRadioDef RadioService BcRadio2Srv RadioModule

# 音频通路
dumpsys media.audio_flinger
```

## 九、术语表

| 术语 | 含义 |
|---|---|
| Tuner | 调谐器，负责选频、放大、混频，常与解调器集成 |
| 解调（Demod） | 从载波上还原音频或数据 |
| IF | 中频，混频后的固定频率，便于滤波和放大 |
| AGC | 自动增益控制 |
| RDS | FM 上的数据通道，提供台名、节目类型、备用频率等 |
| DAB/DAB+ | 数字音频广播，多套节目复用一个 ensemble |
| Ensemble/Multiplex | DAB 的复用流，包含多个 service |
| ProgramSelector | Android 中标识电台的结构（类型 + id + 扩展） |
| HAL | 硬件抽象层，厂商实现、框架调用 |
| HIDL/AIDL | Android 的两种 HAL 接口描述/传输方式 |
| Binder | Android 进程间通信机制 |
| SDR | 软件定义无线电，用软件做解调 |
| IQ | 同相/正交采样，SDR 的原始数据形式 |
| PCM | 脉冲编码调制，数字音频样本 |
| AGM | Qualcomm 音频通用接口，连接 DSP 与音频流 |
| DSP | 数字信号处理器，做音频路由、音效、放大前处理 |

## 十、参考资料

- AOSP：`frameworks/base/core/java/android/hardware/radio/RadioManager.java`、`RadioTuner.java`、`IRadioService.aidl`
- AOSP：`frameworks/base/services/core/java/com/android/server/broadcastradio/`（HAL 1/2 与 AIDL 实现）
- AOSP：`hardware/interfaces/broadcastradio/2.0/` 与 `hardware/interfaces/broadcastradio/aidl/`
- AOSP Car Radio：`packages/apps/Car/Radio`（`RadioActivity`、`RadioAppService`、`RadioManagerExt`）
- Linux：`Documentation/i2c/dev-interface.rst`、ALSA PCM 文档
- 本平台日志：2026-12-08 logcat（`BcRadioDef`、`radiotinyalsa`、`polaris-monitor`）与同构建 perfetto