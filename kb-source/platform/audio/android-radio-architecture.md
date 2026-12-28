---
title: Android 16 车载广播框架与参考设计
type: platform-realization
status: unreviewed
publish: true
description: 从 FM 94.9 MHz 的接收与选台出发，追踪应用、广播服务和 HAL 如何共享调谐器、分发节目列表，以及音频服务如何把调谐器输入接到扬声器。
date: '2026-12-14'
updated: '2026-12-28'
scope:
  software: android16-qpr2-release
weight: 40
series: Android Radio
source_verified: '2026-12-28'
tags:
- 车载广播
- 调谐器
- Android 16
- AAOS
- Radio
- BroadcastRadio
- HAL
- AIDL
- HIDL
- DAB
- HwAudioSource
attachments:
- images/radio/android16-radio.json
url: /domains/android-radio/
---

# Android 16 车载广播框架与参考设计

Android 车载操作系统（Android Automotive OS，AAOS）把接收广播节目和播放声音交给两套服务。驾驶员选择调频广播（Frequency Modulation，FM）94.9 MHz 时，应用向广播服务（Broadcast Radio Service，BRS）提交频率，接收机选出这个频道。应用还要向音频服务申请音频焦点（audio focus），把接收机的音频输出接入车内的播放设备。电台名称和扬声器里的声音来自同一束无线电信号，进入 Android 后沿不同路径传递。

以下实现以 Android 开源项目（Android Open Source Project，AOSP）的 `android16-qpr2-release` 分支为准。默认广播硬件抽象层（Hardware Abstraction Layer，HAL）用内存中的电台表模拟接收机。真实调谐芯片、数字解调和功放接入见 [SA8295 车载广播架构与实现（Android 13）](../../domains/media/sa8295-radio.md)。

## 调谐接口与音频接口

![参考应用经 RadioManager、广播服务访问默认广播 HAL，另经 HwAudioSource 和音频策略服务建立播放通路](images/radio/interfaces.svg)

*图 1　参考应用的两组接口依赖。虚线从调用方指向它使用的服务，右列省略音频客户端和策略管理器。两列通过应用的播放逻辑协调。*

左列从 `RadioManager` 开始。它找到可用的广播模块（radio module），打开调谐会话（tuner session），返回 `RadioTuner`。应用在这个对象上选台或搜索，系统服务把请求交给对应的广播 HAL，再把当前频率、台名和接收状态送回应用。

右列从设备枚举开始。真实接收机将解调后的声音送入音频子系统。音频策略若把这个入口登记为 FM 调谐器输入，应用就能用硬件音源（hardware audio source，`HwAudioSource`）请求播放。音频服务选择输出，建立音频连接（audio patch）。广播接口没有传递脉冲编码调制（Pulse Code Modulation，PCM）样本的方法。

| 运行位置 | 参与者 | 持有的对象与职责 |
| --- | --- | --- |
| 收音机应用进程 | `RadioAppService`、`RadioManagerExt`、`AudioStreamController` | 持有调谐会话和音源，协调用户选台、焦点与播放状态 |
| 同一个应用进程中的框架代码 | `RadioManager`、`TunerAdapter`、`TunerCallbackAdapter` | 包装 Binder 远端接口，把回调投递到指定线程 |
| `system_server` | `BroadcastRadioService`、`RadioModule`、`TunerSession` | 按模块保存当前节目，按客户端保存回调和列表过滤条件 |
| 广播 HAL 进程 | `IBroadcastRadio` 的实现 | 解释节目标识，操作真实调谐器或查询虚拟电台表 |
| `audioserver` | `AudioPolicyService`、`AudioPolicyManager`、`AudioFlinger` | 选择目标设备，建立硬件直连或软件桥接，管理输出音量 |

**模块 ID 和音频端口 ID 分别由两套服务分配。** 前者回答调哪一个模块，后者回答从哪个输入取声音。即使两边都只枚举到一个对象，编号也没有约定的对应关系。多接收机产品需要在集成时明确每个广播模块对应的音频设备类型和地址。

## 从天线到扬声器的信号链

### 选频与解调

天线同时接收到多个电台的射频（Radio Frequency，RF）信号。调谐器（tuner）先选出要接收的频带，解调器（demodulator）再从载波的变化中还原节目。调幅广播（Amplitude Modulation，AM）把信息编码在载波幅度上，FM 把信息编码在瞬时频率的变化上。

以超外差接收机（superheterodyne receiver）为例，前端滤波器抑制带外强信号，低噪声放大器（Low Noise Amplifier，LNA）放大微弱输入。自动增益控制（Automatic Gain Control，AGC）根据输入强度调整增益，避免强台使后级饱和。混频器（mixer）把输入与本地振荡器（Local Oscillator，LO）的信号相乘，产生和频与差频。通过改变本振频率，可以把不同电台依次搬到同一个中频（Intermediate Frequency，IF）滤波器的通带内。

例如，假设接收机采用 10.7 MHz 中频和高侧本振。接收 94.9 MHz 时，本振取 105.6 MHz，差频为 10.7 MHz。同一时刻，96.5 MHz 的电台被搬到 9.1 MHz，落在目标通带外。切到 96.5 MHz 时，把本振改成 107.2 MHz 即可继续使用同一个中频滤波器。这是便于计算的接收机示例。低中频或零中频芯片会采用不同的频率规划，Android 只下发目标频道。

### 一路 FM 信号中的立体声与台名

FM 鉴频器输出复合基带（multiplex baseband，MPX）。采用导频制立体声且携带广播数据系统（Radio Data System，RDS）信息的电台，在这一路信号上同时传输声音和数据。

![FM 鉴频后的复合基带分为立体声解码与 RDS 解码两路，分别得到左右声道和电台信息](images/radio/fm-baseband.svg)

*图 2　立体声解码器使用 19 kHz 导频，RDS 解码器提取 57 kHz 副载波上的数据。两个频率都位于鉴频后的基带内。*

- 主信道携带和信号 `M = (L + R) / 2`，单声道接收机可以直接使用。差信号 `S = (L − R) / 2` 调制到 38 kHz 副载波上。接收机利用 19 kHz 导频恢复副载波，解出 S，再用 `M + S`、`M − S` 还原左右声道。弱信号下逐渐减小 S 的权重，声像就会向中间收拢，直至变为单声道。[ITU-R BS.450 立体声传输规范](https://www.itu.int/rec/R-REC-BS.450/en)
- RDS 承载节目标识码（Programme Identification，PI）、台名（Programme Service name，PS）、节目类型（Programme Type，PTY）和备用频率（Alternative Frequencies，AF）等。接收机解出有效数据组后才有台名可上报，因此界面可能先显示频率，稍后补上台名。[ITU-R BS.643 广播数据系统](https://www.itu.int/rec/R-REC-BS.643/en)

车辆驶离一个发射台的覆盖区时，支持 AF 的接收机可以在候选频率上核对 PI，选用同一节目的另一发射频率。具备第二条接收链路的设备还可在后台测量候选台，前台继续播放。Android 客户端能否获得这项能力取决于模块实现和配置。

### 数字广播的频道、业务与业务分量

数字音频广播（Digital Audio Broadcasting，DAB）用正交频分复用（Orthogonal Frequency Division Multiplexing，OFDM）在一个射频频道中传送一组业务。接收机先同步到复用信号（ensemble），再从快速信息信道（Fast Information Channel，FIC）读取业务、业务分量和子信道的对应关系。从主业务信道（Main Service Channel，MSC）提取目标音频分量并完成解码后，才有音频样本。[ETSI EN 300 401 的业务组织与传输结构](https://www.etsi.org/deliver/etsi_en/300400_300499/300401/02.01.01_60/en_300401v020101p.pdf)

这一区别直接影响选台。两个 DAB 节目可以共用一个频率，切换节目时只需改选业务分量。同一节目也可能在多个频率播出，车辆跨区时可以改变接收频率而保持节目选择。

## Android 如何表示一个电台

### 区域配置和频率栅格

广播 HAL 通过 `getAmFmRegionConfig(false)` 返回当前区域配置。传入 `true` 查询硬件可支持的范围。配置中还包括去加重（de-emphasis）和 RDS 制式。去加重在接收端补偿发射端对高频成分的预加重，选错时间常数会改变声音的高频响应。

每个 `AmFmBandRange` 用 `lowerBound + n × spacing` 定义频率栅格（channel grid），n 为非负整数，结果不超过 `upperBound`。四个频率字段均以 kHz 表示。`spacing` 决定手动步进的最小间隔，`seekSpacing` 允许搜索时先按较大的间隔探测，再细调，取值应为前者的整数倍。

| 默认 AIDL 实现的当前配置 | 下限至上限（kHz） | 步进（kHz） | 搜索间隔（kHz） |
| --- | ---: | ---: | ---: |
| FM | 87 500–108 000 | 100 | 100 |
| AM 长波 | 153–282 | 3 | 9 |
| AM 中波 | 531–1 620 | 9 | 9 |
| AM 短波 | 1 600–30 000 | 1 | 5 |

例如，FM 94.9 MHz 对应 `94900`，从下限起正好走 74 步。默认实现查询完整 FM 能力时返回 65 000–108 000 kHz、10 kHz 分辨率。若界面直接采用完整能力，用户就会看到当前区域配置没有提供的频点。上述数值来自 [BroadcastRadio.cpp 的默认区域表](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/android16-qpr2-release/broadcastradio/aidl/default/BroadcastRadio.cpp#56)，实际产品以自身配置为准。

### 节目选择器与当前接收状态

应用用节目选择器（program selector，`ProgramSelector`）表达收听目标。选择器包含一个主标识（primary ID）和可选的辅助标识（secondary IDs）。每个标识都由类型和值组成。框架把 Java 类型转换为 HAL 类型，后者决定如何解释数值。

| 选择方式 | HAL 主标识 | 可用的辅助信息 | 接收机实际选中的频道 |
| --- | --- | --- | --- |
| 指定 FM 94.9 MHz | `AMFM_FREQUENCY_KHZ = 94900` | 可省略 | `94900` kHz |
| 按 RDS 节目选择 | `RDS_PI` | 候选 AM/FM 频率 | 当前采用的发射频率，可能随 AF 切换 |
| 按 DAB 业务分量选择 | `DAB_SID_EXT` | `DAB_ENSEMBLE`、`DAB_FREQUENCY_KHZ` | 当前复用信号的中心频率 |

接收结果由 `RadioManager.ProgramInfo` 表示。`getSelector()` 提供再次选择该节目的信息，`getLogicallyTunedTo()` 指出当前按什么业务身份接收，`getPhysicallyTunedTo()` 指出硬件实际调到哪里。[接口约定](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/android16-qpr2-release/broadcastradio/aidl/android/hardware/broadcastradio/ProgramInfo.aidl#110)中，后两项只对当前节目有意义。默认虚拟模块复用同一套转换逻辑，生成列表条目时也会填入这两个字段。应用应以当前节目回调判断正在收听的频道。

AIDL 的 `DAB_SID_EXT` 从低位到高位依次存放 32 位业务标识（Service Identifier，SId）、8 位扩展国家码（Extended Country Code，ECC）和 4 位业务内分量标识（Service Component Identifier within the Service，SCIdS）。SCIdS 为 0 表示主分量。Android 16 将它转换为 Java 的 `IDENTIFIER_TYPE_DAB_DMB_SID_EXT`。

[虚拟电台表](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/android16-qpr2-release/broadcastradio/aidl/default/VirtualRadio.cpp#123)中有一组可用于验证收藏和列表去重的数据。主标识 `0x0E10000C1C0` 和复用标识 `0xC181` 相同的两个条目，频率分别为 222 064 和 223 936 kHz。应用可以把它们作为一个节目收藏，同时保留两个接收候选项。框架的 `UniqueProgramIdentifier` 在 DAB 主标识之外还保留复用标识和频率，列表缓存因此能区分这两项。

## 模块发现与会话共享

### 服务启动与访问条件

1. `SystemServer` 检查 `PackageManager.FEATURE_BROADCAST_RADIO`，启动 `BroadcastRadioService`，对应用发布名为 `broadcastradio` 的 Binder 服务。
2. BRS 构造时调用 `IRadioServiceAidlImpl.getServicesNames()`，对 `IBroadcastRadio/amfm` 和 `IBroadcastRadio/dab` 使用 `waitForDeclaredService()`。未声明的实例返回空，已声明的实例需要等待服务可用。取得至少一个实例就选择 Android 接口定义语言（Android Interface Definition Language，AIDL）实现，列表为空才走 HAL 接口定义语言（HAL Interface Definition Language，HIDL）实现。选择对整个服务生效。例如只有 AIDL 的 `amfm` 可用时，框架不会再从 HIDL 补入 `dab`。
3. AIDL 的 `BroadcastRadioServiceImpl` 注册服务通知。实例注册后，框架按服务名分配模块 ID，加载 `RadioModule`，读取 `getProperties()` 和支持的区域配置，并监听远端进程死亡。应用随后通过 `listModules()` 取得 `ModuleProperties`。
4. `RadioManager` 属于系统应用编程接口（System API）。列举模块和打开调谐器需要 `signature|privileged` 级别的 `android.permission.ACCESS_BROADCAST_RADIO`。服务还会检查当前用户。用户切换后，原用户会话的调谐命令可能直接返回而没有提交给 HAL。

AIDL 适配器 `ConversionUtils.propertiesFromHalProperties()` 将单个实例映射为一个调谐器和一个音源，并填入 `CLASS_AM_FM`。这些兼容字段无法表示电路板上的芯片数，也不足以区分 DAB 模块。选模块时应检查支持的标识类型，再检查目标频段。

同一适配器在 [amfmConfigToBands()](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/android16-qpr2-release/services/core/java/com/android/server/broadcastradio/aidl/ConversionUtils.java#255) 中把频段上下限和步进从 HAL 复制到 Java 对象，但对区域使用固定值 `REGION_ITU_1`，对 FM 的立体声、RDS 和 AF 等能力暂填 `true`。因此可以用 `getBands()` 判断频点是否在栅格内，实际的 AF 开关则要另查配置。

### 打开一个支持 94.9 MHz 的会话

下面的 Java 示例使用 Android 16 系统 API。它把模块选择、会话打开和调谐请求放在一起，返回值由调用方持有。应用通过 `context.getSystemService(RadioManager.class)` 取得服务，确认非空后传入示例方法，同时提供回调对象和负责接收事件的 `Handler`。示例只发起选台，播放控制见[音频焦点与硬件音源](#音频焦点与硬件音源)。

```java
import android.hardware.radio.ProgramSelector;
import android.hardware.radio.RadioManager;
import android.hardware.radio.RadioTuner;
import android.os.Handler;
import java.util.ArrayList;
import java.util.List;

final class FmExample {
    static RadioTuner tune949(RadioManager manager, RadioTuner.Callback callback,
                              Handler handler) {
        final int khz = 94900;
        List<RadioManager.ModuleProperties> modules = new ArrayList<>();
        int status = manager.listModules(modules);
        if (status != RadioManager.STATUS_OK) {
            throw new IllegalStateException("listModules failed: " + status);
        }
        for (RadioManager.ModuleProperties module : modules) {
            if (!module.isProgramIdentifierSupported(
                    ProgramSelector.IDENTIFIER_TYPE_AMFM_FREQUENCY)) continue;
            for (RadioManager.BandDescriptor band : module.getBands()) {
                if (band.getType() != RadioManager.BAND_FM
                        || khz < band.getLowerLimit() || khz > band.getUpperLimit()
                        || band.getSpacing() <= 0
                        || (khz - band.getLowerLimit()) % band.getSpacing() != 0) continue;

                RadioTuner tuner = manager.openTuner(
                        module.getId(), null, true, callback, handler);
                if (tuner == null) break;
                try {
                    tuner.tune(ProgramSelector.createAmFmSelector(RadioManager.BAND_FM, khz));
                    return tuner;
                } catch (RuntimeException error) {
                    tuner.close();
                    throw error;
                }
            }
        }
        throw new IllegalStateException("No available FM tuner for 94.9 MHz");
    }
}
```

`listModules()` 把结果追加到调用者传入的列表，重新枚举应使用空列表。`openTuner()` 的第一个参数是模块的 `getId()`。即使结果列表只有一项，模块 ID 也可能非零。方法内部先建立 `TunerCallbackAdapter`，再通过 `IRadioService.openTuner()` 获取远端 `ITuner`。返回给应用的 `RadioTuner` 实际由 `TunerAdapter` 实现，后续命令直接发给这条会话。结束使用时调用 `close()`。

### 两种 HAL 的资源边界

Android 16 的 AIDL 与 HIDL 2.0 路径均要求 `withAudio=true`。这个参数决定框架是否接受打开请求，输入设备和输出路由仍要单独建立。两种 HAL 对应用暴露相同的 Java 会话，区别在于框架如何持有底层资源。

| 操作 | AIDL | HIDL 2.0 |
| --- | --- | --- |
| 第一个客户端打开模块 | `RadioModule` 在 `IBroadcastRadio` 上调用 `setTunerCallback()` | 调用 `IBroadcastRadio.openSession()`，缓存返回的 `ITunerSession` |
| 同模块新增客户端 | 新建 Java `TunerSession`，复用模块接口 | 新建 Java `TunerSession`，复用 HAL 会话 |
| 指定节目、步进、搜索 | `IBroadcastRadio.tune()`、`step()`、`seek()` | `ITunerSession.tune()`、`step()`、`scan()` |
| 列表、配置和厂商参数 | 在模块接口上操作 | 在 HAL 会话接口上操作 |
| 最后一个客户端关闭 | `unsetTunerCallback()` 解除回调 | `ITunerSession.close()` 并清空缓存引用 |

假设中控应用 A 已选中 94.9 MHz，媒体应用 B 随后打开同一模块。B 获得自己的 `ITuner` 和回调对象。若模块已有缓存，B 打开时就能收到天线状态和 94.9 MHz 的节目信息，B 此时尚未发出选台命令。如果 B 改选 96.5 MHz，A 也可能收到 96.5 MHz 的更新。B 退出后只移除自己的会话，A 继续使用同一个模块，当前节目不会自动退回 94.9 MHz。

## 调谐请求与节目列表

### 从调用返回到节目更新

`RadioTuner.tune(ProgramSelector)` 返回 `void`。以示例中的 `94900` 为例，`TunerAdapter` 将选择器交给 `ITuner.tune()`。服务端的 `TunerSession` 检查用户和会话，将 Java 标识转换为 HAL 的 `AMFM_FREQUENCY_KHZ`，再调用 `IBroadcastRadio.tune()`。

![一次 AIDL 调谐的同步返回与异步结果，成功时框架转发当前节目信息，失败时转发 onTuneFailed](images/radio/tune.svg)

*图 3　已受理请求的两类异步结果。中间一列合并了服务端会话、模块和客户端回调适配器。图中省略参数错误等同步拒绝分支。*

默认 AIDL 实现先检查模块是否已注册回调、是否支持标识类型、选择器是否合法。例如未注册回调返回 `INVALID_STATE`，标识类型不支持返回 `NOT_SUPPORTED`，格式不合法返回 `INVALID_ARGUMENTS`。通过检查后取消尚未执行的调谐任务，把本次请求放入工作队列。工作线程调用 `tuneInternalLocked()` 查询虚拟电台，生成 `ProgramInfo`，释放模块锁后发送回调。

1. **节目更新。** HAL 调用 `onCurrentProgramInfoChanged()`。`RadioModule` 将处理任务投递到 `system_server` 主线程，转换并缓存节目对象，按用户和目标 SDK 条件分发。应用进程的 `TunerCallbackAdapter` 再通过指定的 `Handler` 调用 `onProgramInfoChanged()`。若有元数据（metadata），还会调用 `onMetadataChanged()`。台名变化也可触发更新。
2. **调谐失败。** `onTuneFailed(result, selector)` 携带失败原因。搜索或步进没有指定目标，选择器可能为空。Android 16 客户端适配器还会向旧接口投递一次 `onError()`。取消操作可能同时看到 `TUNER_RESULT_CANCELED` 和 `ERROR_CANCELLED`，统计时属于一次失败。
3. **连续切台。** 新请求能取消队列中尚未执行的任务。已出队的任务和已在 Binder 或 `Handler` 中传送的回调仍可能到达。应用应让旧会话的监听器失效，把当前接收状态与最新操作目标分开保存。比如用户依次选择 94.9 和 96.5 MHz，迟到的 94.9 MHz 更新不能结束 96.5 MHz 的等待状态。重复选择同一目标时，回调中没有请求序号可供一一配对。

[AIDL 广播接口](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/android16-qpr2-release/broadcastradio/aidl/android/hardware/broadcastradio/IBroadcastRadio.aidl#60)定义的 `TUNER_TIMEOUT_MS` 为 30 000 ms，约束调谐操作的完成时间。扬声器首声还要经过音频通路，不能沿用这个超时值衡量播放体验。

### 从 94.9 MHz 步进、搜台与查询列表

默认 `amfm` 模块的虚拟电台表中有 94.9 和 96.5 MHz，二者之间没有其他 FM 节目。以下各行都从 94.9 MHz 出发，`selector` 表示示例代码中为 `94900` kHz 创建的选择器。结果按默认实现推导。任务延迟来自模拟代码，未计入进程调度、音频路由和设备延时。

| 应用操作 | 默认 HAL 的处理 | 应用可见的结果 | 任务延迟 |
| --- | --- | --- | ---: |
| `tune(selector)` | 命中表项，转换为节目信息 | 94.9 MHz，`isTuned() == true` | 150 ms |
| `step(DIRECTION_UP, false)` | 加一个 100 kHz 步进，表外频点也构造节目信息 | 95.0 MHz，收到回调，`isTuned() == false` | 100 ms |
| `seek(DIRECTION_UP, false)` | 遍历当前频带内可选的节目 | 96.5 MHz，`isTuned() == true` | 200 ms |
| `getDynamicProgramList(filter)` | 首次触发 HAL 订阅时按频带和过滤条件生成节目集合 | 收到列表更新，当前节目仍为 94.9 MHz | 1 s |

单步选择的是下一个频点，越过上限时回到下限。自动搜索会跳过没有可用节目的频点，`skipSubChannel` 决定是否跳过子频道。Java 代理使用 `directionDown`，服务端转为 HAL 的 `directionUp` 时要取反。`step()` 只向 HAL 传方向，`seek()` 还传递跳过子频道的要求。

95.0 MHz 这个反例能区分两个常被混用的状态。默认 HAL 在表内和表外都会设置 `FLAG_SIGNAL_ACQUISITION`。只有命中虚拟节目时才由 `VirtualProgram` 设置 `FLAG_TUNABLE`。Java 的 `isTuned()` 检查后者对应的位（`1 << 4`）。因此界面能显示新频率，`isSignalAcquired()` 也可为真，而该频率并没有可停台的节目。[默认 HAL 调谐实现](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/android16-qpr2-release/broadcastradio/aidl/default/BroadcastRadio.cpp#334)与[虚拟节目转换](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/android16-qpr2-release/broadcastradio/aidl/default/VirtualProgram.cpp#31)

### 列表订阅与当前节目

一个模块可以有多个列表订阅者，HAL 只接收一份合并后的过滤条件。下面用同一模块上的两个独立会话说明。两个会话都只接受以 AM/FM 频率为主标识的条目。A 需要全部频率，B 只关心 94.9 MHz。

![同一批节目按会话过滤，A 收到 94900 和 96500，B 只收到 94900](images/radio/program-list.svg)

*图 4　一次只含两个条目的示例更新。模块保留公共缓存，两个会话分别筛选列表。两边的当前收听节目仍由同一个调谐器决定。*

- **A 先订阅。** `RadioModule` 调用 `startProgramListUpdates()`。HAL 发来更新时，框架先更新模块缓存，再把同一批更新交给各会话的 `ProgramInfoCache` 分别过滤。
- **B 加入。** 标识类型集合和具体标识集合分别取并集，任一会话在某一维度使用空集合，该维度就不受限制。是否包含分类条目取逻辑或，是否排除已有条目的修改取逻辑与。假设其他选项相同，B 的要求已被 A 覆盖，框架直接从模块缓存向 B 补发，无须重新请求 HAL。
- **A 关闭列表。** 只剩 B 时，合并条件收窄到 `94900`，框架更新 HAL 订阅。B 也关闭列表后才调用 `stopProgramListUpdates()`。关闭列表不会关闭调谐会话。同一个 `RadioTuner` 再次取得动态列表时会关闭前一个列表观察对象。

列表以分块（chunk）交付。`purge` 表示清空旧集合，`removed` 删除条目，`modified` 新增或替换条目，`complete` 表示这一轮已经完整。默认虚拟 HAL 一次提交同时带有 `purge` 和 `complete` 的完整集合。真实模块可以持续提交增量。Android 16 AIDL 适配层的 `startBackgroundScan()` 只分发兼容性的完成通知，应用要从 `ProgramList` 获取实际条目。

[框架的分块算法](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/android16-qpr2-release/services/core/java/com/android/server/broadcastradio/aidl/ProgramInfoCache.java#306)还会按客户端重新分块，每块最多携带 100 个新增或更新项、500 个删除项。例如某会话过滤后得到 201 个全新条目，输入块要求清空并标记完整。框架先算出需要 3 块，再均分为 67、67、67 项。只在首块标记清空，只在末块标记完成。客户端可用 `ListCallback` 增量刷新界面，用 `OnCompleteListener` 和 `toList()` 取得本轮完整快照。后续仍会有变化，离开列表时需要调用 `ProgramList.close()`。

### 台标、公告和接收偏好

节目列表描述有哪些台，广播接口还为图像、实时公告和接收偏好提供了不同的访问方式。

| 应用需求 | 接口与对象 | 默认实现与实际集成的差别 |
| --- | --- | --- |
| 显示台标 | 从节目元数据取得图片 ID，再由 `getMetadataImage(id)` 经模块的 `getImage()` 请求图片 | 虚拟节目提供演示图片。图片 ID 属于对应模块，应在正确的模块上取图 |
| 监听交通等公告 | `RadioManager.addAnnouncementListener()` 指定公告类型。`AnnouncementAggregator` 合并支持该能力的各模块当前公告列表，移除监听器时释放注册句柄 | 默认 AIDL 模块对公告注册返回 `NOT_SUPPORTED`。看到节目带交通信息标志也不能推断该接口已启用 |
| 控制备用频率跟随 | 先用 `isConfigFlagSupported()` 查询支持情况，再用 `isConfigFlagSet()`、`setConfigFlag()` 读写对应配置 | 配置标志描述接收偏好，实际切换频率还取决于接收条件和模块实现 |
| 使用厂商扩展 | `setParameters()` 和 `getParameters()` 传递厂商定义的键值对 | 默认 AIDL 模块返回空集合。[SA8295 播放控制](../../domains/media/sa8295-radio.md#焦点调谐与静音分别控制什么)使用这组接口控制厂商播放端 |

## 参考应用的音源与输出路由

### 音频焦点与硬件音源

该分支通过 [RadioPrebuilt](https://android.googlesource.com/platform/packages/apps/Car/RadioPrebuilt/+/refs/heads/android16-qpr2-release/) 的 `android_app_import` 引入 `CarRadioApp.apk`。随包说明注明其源码基线为 2024 年 5 月 13 日。下述应用行为来自随 Android 16 分支交付的预装包。框架和 HAL 则按该分支源码说明。

`RadioAppService.onCreate()` 创建 `RadioManagerExt` 并打开会话。参考应用取模块列表首项的 ID，只有模块声明需要初始化时才等待初始化完成。随后 `RadioTunerExt` 通过 `AudioManager.getDevices(GET_DEVICES_INPUTS)` 独立查找 `TYPE_FM_TUNER` 输入，用找到的设备和媒体用途 `USAGE_MEDIA` 构造 `HwAudioSource`。在有多个广播模块或多个同类型输入的产品上，需要补充明确的配对规则。

一次选台涉及两个独立事件，分别是获得播放许可和收到节目信息。参考应用的 `AudioStreamController.preparePlayback()` 为本次操作分配令牌，申请 `AUDIOFOCUS_GAIN`，允许延迟获准。先后顺序由焦点结果决定。

| 场景 | 调谐行为 | 音源行为 |
| --- | --- | --- |
| 首次播放立即获准 | 准备播放后发起调谐 | 可在调谐之前通过 `unmuteLocked()` 启动音源 |
| 焦点暂时延迟 | 可以继续选台，收到节目回调 | 等待 `AUDIOFOCUS_GAIN` 再启动音源 |
| 暂时失去焦点，或被要求降低音量 | 保留广播会话和当前节目 | 参考应用选择暂停，调用 `HwAudioSource.stop()` |
| 没有找到调谐器音频输入 | 模块仍可能被枚举和打开 | `RadioTunerExt.setMuted(false)` 无可启动的音源，解除静音失败后放弃焦点 |

对指定节目，`RadioTunerExt` 会在回报选择器的同类型标识中匹配请求的主标识。例如请求按频率发出，回报改用 PI 作主标识，原频率仍可作为辅助标识命中。`onTuneCompleted()` 只接受当前操作令牌对应的结果。这里的匹配判定与 `isTuned()` 分别回答目标是否一致和该频道是否有可停台的节目。

还需区分两个名字相近的接口。参考应用的 `RadioTunerExt.setMuted()` 控制硬件音源的启动与停止。框架的 `RadioTuner.setMute()` 通过 Binder 到达 `TunerSession.setMuted()`，在该版本 AIDL 和 HIDL 2.0 适配器中只更新会话内的静音标志。后者无法替代实际音源开关。

### 从设备端口到输出设备

`HwAudioSource.start()` 将输入设备的活动端口配置（audio port configuration）和音频属性（audio attributes）交给 `AudioSystem.startAudioSource()`。请求经原生音频客户端和 `AudioPolicyService` 到达策略管理器。其内部有三种容易混淆的标识。

| 标识 | 分配与使用时机 | 生命周期 |
| --- | --- | --- |
| 输入设备端口 ID | 音频系统枚举设备时得到，指向调谐器输入 | 设备断开并重新连接后可能变化 |
| 音源客户端 `portId` | `startAudioSourceInternal()` 确认端口角色为源、端口类型为设备，再按类型和地址找到可用输入，为本次请求分配 ID | `HwAudioSource` 保存返回的句柄，`stop()` 用它释放音源 |
| 音频连接句柄 `audio_patch_handle_t` | `connectAudioSource()` 依据音频属性选出目标设备，为连接单独申请句柄 | 输出设备改变时可以断开旧连接，为同一音源重建连接 |

例如，接收机仍在收听 94.9 MHz，媒体输出策略却因外部设备接入而改变。音频服务可以重新选择目标并重建连接，广播服务无须重新调谐。`HwAudioSource.isPlaying()` 只检查本地句柄是否大于零。要确认声音到达哪个音区（audio zone），还要看实际选中的输出和下游路由。[音源连接与释放实现](https://android.googlesource.com/platform/frameworks/av/+/refs/heads/android16-qpr2-release/services/audiopolicy/managerdefault/AudioPolicyManager.cpp#6199)

### 音频策略选择与软件桥接

![调谐器音源连接单个输出时，检查模块、版本、路由和增益控制，选择硬件连接或软件桥接](images/radio/bridge.svg)

*图 5　设备端口有效且有一个可用输出时的路径选择。图中省略连接创建失败分支。*

对于 `HwAudioSource` 请求的设备间连接，`AudioPolicyManager::createAudioPatchInternal()` 在下列任一条件成立时选择软件桥接（software bridge）。

- 输入和输出属于不同的音频硬件模块。
- 源模块的音频 HAL 主版本低于 3。
- 源模块没有声明支持这对设备之间的路由。
- 外部音源的输入端口没有增益控制器（gain controller）。

**硬件直连。** 音频策略提交设备到设备的连接请求，`AudioFlinger` 中的 `PatchPanel` 可以调用音频 HAL 的 `createAudioPatch()`。样本由设备侧通路传递，系统仍参与创建和释放连接。观察到 `AudioFlinger` 建立连接，无法单凭这一点判断它是否处理过每一帧 PCM。

**软件桥接。** 策略管理器可以把已有输出的混音端口（mix port）附加为第二个源，携带用于音量控制的流类型。`PatchPanel` 据此复用播放线程。转储中看到两个源时，第一个是调谐器输入，第二个是输出混音端口，实际只有一路广播信号。

普通桥接把连接分成设备到录音线程、播放线程到设备两段。`PatchRecord` 和 `PatchTrack` 使用同一块缓冲区，互相持有对端接口，先启动采集再启动播放。输入和输出都使用直接模式（direct）时，框架可采用由播放线程按需取数的 `PassthruPatchRecord`。

非直通的 FM 桥接还有专门的预填充规则。`PatchPanel` 把传给播放轨的就绪帧数设为缓冲帧数的四分之一。若普通播放轨缓冲为 960 帧、采样率为 48 kHz，传入的阈值就是 240 帧，约含 5 ms 音频。这个数只描述启动时准备的数据量，实际首声还受调谐、调度、路由和输出设备影响。[音频策略的桥接判断](https://android.googlesource.com/platform/frameworks/av/+/refs/heads/android16-qpr2-release/services/audiopolicy/managerdefault/AudioPolicyManager.cpp#5835)与[桥接轨道的创建](https://android.googlesource.com/platform/frameworks/av/+/refs/heads/android16-qpr2-release/services/audioflinger/PatchPanel.cpp#580)

## 集成验证与恢复

### 虚拟模块与真实接收机

默认进程 `android.hardware.broadcastradio-service.default` 注册 `amfm` 和 `dab` 两个实例。虚拟模块能产生节目对象、元数据和列表，在没有天线的条件下也能验证客户端行为。它没有为这些虚拟节目提供对应的接收机音频输入。验证参考应用完整播放路径还需接入实际音频设备或独立的测试音源。

| 验证对象 | 操作 | 能观察到的行为 |
| --- | --- | --- |
| 频点和节目 | 先调到 94.9 MHz，向上步进。回到 94.9 MHz，再向上搜台 | 比较 95.0 和 96.5 MHz 两次回调中的物理频率与 `isTuned()` |
| 会话和列表 | A、B 打开同一模块，使用图 4 的过滤条件。B 切台后先关列表，再关会话 | 两边收到共享的节目更新，列表各自过滤，A 保留控制能力 |
| 真实音源 | 向接收机输入可识别的测试音，分别记录选台结果、输入端口和输出设备 | 确认输入信号、路由和目标扬声器的关系 |
| 导航或电话打断 | 保持当前节目，观察焦点、音源句柄及恢复后的目标音区 | 验证接收状态与播放状态可以独立变化 |

具备调试权限时，可在打开应用前、收到节目更新后、停止播放后各取一次快照。

```bash
adb shell pm list features | grep -F android.hardware.broadcastradio
adb shell dumpsys broadcastradio
adb shell dumpsys audio
adb shell dumpsys media.audio_policy
adb shell dumpsys media.audio_flinger
```

`broadcastradio` 显示模块、会话和当前节目，`audio` 记录焦点持有者，`media.audio_policy` 反映端口与路由。采用软件桥接时可在 `media.audio_flinger` 继续追踪录音与播放端。走硬件直连时，验证终点在音频 HAL、数字信号处理器（Digital Signal Processor，DSP）和功放侧。

### HAL 退出与会话重建

正常退出时，应用关闭动态列表、停止音源、释放调谐会话并按播放策略放弃焦点。如果 HAL 进程意外退出，框架通过 Binder 死亡通知移除模块，以 `ERROR_HARDWARE_FAILURE` 关闭相关会话。同一服务名重新注册时可以沿用先前分配的模块 ID，原有 `ITuner` 已失效。

应用收到错误后应撤销旧监听器，保存用户的节目选择，释放失效会话及关联音源。服务恢复后重新枚举模块并打开会话。只有用户仍选择广播且重新具备播放条件时才恢复输出，避免服务重启打断后来选择的媒体。

## 实现与规范索引

| 阅读目标 | 源码或文档 |
| --- | --- |
| 从应用发出请求 | [RadioManager.openTuner](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/android16-qpr2-release/core/java/android/hardware/radio/RadioManager.java#1975)、[TunerAdapter](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/android16-qpr2-release/core/java/android/hardware/radio/TunerAdapter.java)、[TunerCallbackAdapter](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/android16-qpr2-release/core/java/android/hardware/radio/TunerCallbackAdapter.java#147) |
| 追踪服务注册和客户端共享 | [BroadcastRadioService](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/android16-qpr2-release/services/core/java/com/android/server/broadcastradio/BroadcastRadioService.java)、[RadioModule](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/android16-qpr2-release/services/core/java/com/android/server/broadcastradio/aidl/RadioModule.java#255)、[TunerSession](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/android16-qpr2-release/services/core/java/com/android/server/broadcastradio/aidl/TunerSession.java#172) |
| 核对接口和节目数据 | [广播 HAL 规范](https://source.android.com/docs/automotive/radio/broadcast-radio-hal)、[AIDL 接口与数据类型](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/android16-qpr2-release/broadcastradio/aidl/android/hardware/broadcastradio/)、[HIDL 2.0 接口](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/android16-qpr2-release/broadcastradio/2.0/) |
| 接入音频设备 | [AAOS 音频输入设备接入](https://source.android.com/docs/automotive/audio/optional-player)、[HwAudioSource](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/android16-qpr2-release/media/java/android/media/HwAudioSource.java#141) |

[图 1、图 3 和图 5 的可编辑模型](images/radio/android16-radio.json)
