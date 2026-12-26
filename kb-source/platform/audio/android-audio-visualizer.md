---
title: Android Visualizer：从播放 PCM 到波形和频谱
type: platform-mechanism
status: reviewed
publish: true
description: Visualizer 在播放效果链中生成单声道波形，应用进程按需计算频谱。音频会话决定采集范围，窗口长度影响频点间距和时间覆盖。
date: '2026-11-28'
updated: '2026-12-26'
tags:
- Android
- Visualizer
- PCM
- FFT
- AudioFlinger
- 音频可视化
url: /android-dev/media/android-audio-visualizer/
---

# Android Visualizer：从播放 PCM 到波形和频谱

`android.media.audiofx.Visualizer` 为播放器提供波形（Waveform）和频谱（Spectrum）。音频播放期间，系统从脉冲编码调制（Pulse Code Modulation，PCM）数据中提取单声道波形。应用请求频谱时，应用进程内的原生客户端读取一段波形，对它执行快速傅里叶变换（Fast Fourier Transform，FFT）。

Visualizer 适合驱动波形图和频谱柱。它每次只返回一段音频的可视化数据，相邻窗口之间可能有空档，短促的鼓点可能完全落在空档内。

## 1. 音频会话与采集范围

构造参数 `audioSession` 指定音频会话（Audio Session）。普通应用使用 [Visualizer](https://developer.android.com/reference/android/media/audiofx/Visualizer) 需要声明并取得 `RECORD_AUDIO` 运行时权限。

| 构造参数 | 采集范围 | 适用场景 |
| --- | --- | --- |
| `AudioTrack.getAudioSessionId()` 或 `MediaPlayer.getAudioSessionId()` 返回的正值 | 使用该会话的播放音轨。多条音轨可以共享同一会话 | 播放器展示当前会话的波形与频谱 |
| `0` | 音频策略所选输出的混音（Output Mix），另需声明 `MODIFY_AUDIO_SETTINGS` | 展示该输出上混合后的音频 |

在多音区（Multi-Zone Audio）座舱中，前排扬声器和后排耳机可能使用不同的输出线程。对于会话 `0`，`AudioPolicyManager` 选择其中一条输出，**不会自动汇总所有音区**。后排播放器可使用独立会话，将可视化范围限定在本会话内。音区与输出设备的对应关系见 [Android Automotive 多屏媒体与音频架构](aaos/multi-display-media-and-audio.md)。

对于指定的播放会话，AudioFlinger 在播放线程中查找匹配的音轨。暂时找不到匹配线程时，它可以先保留效果链（Effect Chain），等相同会话的音轨创建后再挂接。因此，构造成功只能说明效果对象已建立，不能证明已有播放数据流经该效果。

## 2. 播放效果链与波形采集

Android 开源项目（Android Open Source Project，AOSP）的 `android17-release` 分支提供了基于 Android 接口定义语言（Android Interface Definition Language，AIDL）的 Visualizer 软件效果。在图 1 的参考配置中，应用通过 `AudioTrack` 播放 PCM，独立的音频效果硬件抽象层（Hardware Abstraction Layer，HAL）服务加载 `libvisualizeraidl.so`。厂商采用其他效果库或硬件卸载（Offload）路径时，效果的部署位置和处理方式可能不同。

![播放侧通过 FMQ 传递浮点 PCM，采集侧通过 Binder 返回 8 位波形，FFT 在应用进程内计算](images/visualizer-architecture.svg)

[查看高清 PNG](../../assets/images/aosp-visualizer-architecture.png)

**播放路径。** AudioFlinger 按音频块运行效果链。`EffectHalAidl` 把浮点 PCM 通过快速消息队列（Fast Message Queue，FMQ）送入效果服务。`VisualizerImpl` 调用 `VisualizerContext::process()`，逐帧生成 8 位波形并写入环形缓冲区（Ring Buffer）。原始浮点 PCM 经输出 FMQ 返回，继续参与后续播放。Visualizer 的声道合并和缩放只作用于波形副本。

**采集路径。** 应用进程内的 `android::Visualizer` 通过 Binder 向 AudioFlinger 发送 `VISUALIZER_CMD_CAPTURE`。服务端的 `AidlConversionVisualizer` 将命令转换为 `IEffect.getParameter()` 请求，参数标识为 `captureSampleBuffer`。效果服务调用 `VisualizerContext::capture()`，从环形缓冲区复制指定数量的采样点，经 Binder 逐层返回。

两条路径的执行节奏相互独立。播放块到达时更新波形，采集请求到达时读取已有数据。读取不会消耗缓冲区中的样本，连续两次读取可能覆盖部分相同的播放内容。

## 3. 多声道 PCM、单声道波形与电平

### 3.1 声道合并与缩放

一个音频帧（Audio Frame）包含同一采样时刻各声道的样本。`process()` 先将各声道相加，再按缩放模式（Scaling Mode）处理，最后将结果量化为一个无符号 8 位采样点。立体声的 1024 帧包含 2048 个输入样本，对应 1024 字节的单声道波形。

| 模式 | AOSP 软件效果的处理方式 | 波形表现 |
| --- | --- | --- |
| `SCALING_MODE_NORMALIZED`（默认） | 取当前处理块内各帧声道和的绝对峰值。峰值非零时，将峰值缩放至接近满量程 | 弱信号也能显示明显起伏。相邻处理块可能使用不同增益 |
| `SCALING_MODE_AS_PLAYED` | 将每帧的声道和除以声道数 | 保留合并后信号的相对电平变化，仍会发生声道抵消 |

归一化（Normalization）的范围是**播放侧当前处理的音频块**。应用读取的一个窗口可能跨越多个处理块。`setCaptureSize()` 只调整每次读取的点数，播放侧仍按原来的块大小计算增益。

采用 `SCALING_MODE_AS_PLAYED` 时，左右声道在同一帧均为 `+0.5`，平均值为 `+0.5`，量化结果为 `192`。若右声道改为 `−0.5`，两声道相加为零，结果为 `128`。当两路信号始终等幅反相时，左右声道各自仍有信号，单声道波形却会落在静音中线上，基于它计算的频谱也为零。

Java 的 `byte` 带符号，波形字节按无符号值解释。`0x80` 是静音中点，在 Java 中打印为 `-128`。绘制波形时，`(waveform[i] & 0xff) - 128` 将采样值转换到 `[-128, 127]`。

### 3.2 峰值与均方根

电平表可以通过 `setMeasurementMode(Visualizer.MEASUREMENT_MODE_PEAK_RMS)` 启用测量，在效果启用后调用 `getMeasurementPeakRms()` 读取峰值（Peak）和均方根（Root Mean Square，RMS）。

这一路测量发生在声道求和与波形归一化之前。软件效果记录每个输入块中所有声道样本的绝对峰值和均方值，最多保留 25 个块。读取时取各有效块的最大峰值，并对各块均方值求平均后开方。前述反相信号的单声道波形虽然为静音，输入电平仍可测得。

`mPeak` 和 `mRms` 以毫贝（Millibel，mB）表示相对于数字满量程的电平。以浮点数除以 100 可换算为满量程分贝（Decibels Relative to Full Scale，dBFS）。例如 `-600 mB` 对应 `-6 dBFS`。测量作用于效果输入端，无法反映后级功放增益或座位处的实际声压。

## 4. 采集窗口与时间覆盖

### 4.1 轮询与周期采集

| 采集方式 | 一次读取的行为 | 波形与频谱的对应关系 |
| --- | --- | --- |
| 轮询（Polling） | `getWaveForm()` 读取一份波形。`getFft()` 在内部重新读取波形，再执行 FFT | 先后调用两个方法会发出两次请求，期间播放数据可能已经更新 |
| 周期采集（Periodic Capture） | `CaptureThread` 定时调用 `periodicCapture()`，每轮只读取一份波形 | 同时订阅两种数据时，原生客户端用同一窗口生成两份结果，Java 层分两次回调 |

只订阅频谱时，客户端仍要读取波形。只订阅波形时，客户端跳过 FFT。Java 的两种回调没有共享的窗口编号或播放时间戳。若显示逻辑要求两份数据严格配对，应用可复制一份波形并基于该副本计算频谱。

### 4.2 采样率、窗口长度与采集频率

| 参数 | 含义 | 示例 |
| --- | --- | --- |
| `samplingRate` | 音频采样率（Sample Rate），回调和 `getSamplingRate()` 均以毫赫兹（mHz）表示 | `48_000_000` mHz = 48 kHz |
| `N` | 采集窗口长度（Capture Size），即一次返回的波形点数，也是 FFT 数组的字节数 | `1024` 点 |
| `rate` | 传给 `setDataCaptureListener()` 的采集频率（Capture Rate），单位也是 mHz | `20_000` mHz = 每秒 20 次 |

以赫兹表示采样率 `Fs = samplingRate / 1000.0`。一个窗口覆盖 `N / Fs` 秒，相邻两次周期采集的名义间隔为 `1000.0 / rate` 秒。Android 17 参考实现的窗口长度可选 128、256、512、1024 点，周期采集频率上限为 20,000 mHz。

![48 kHz 下两次 1024 点采集的时间范围，红色短时信号落在两个窗口之间](images/visualizer-windows.svg)

图 2 假设播放连续、两次窗口末端相隔 50 ms。期间播放了 2400 帧，第二个窗口只保留其中 1024 帧，另有 1376 帧未被这两次采集覆盖。原生采集线程每轮先休眠再读取，实际间隔还受采集耗时和线程调度影响。每秒 20 次限定的是周期采集的请求频率，实际回调间隔可能更长。

### 4.3 读取位置与播放延迟

AudioFlinger 将下游播放延迟（Downstream Latency）传给效果。读取时，`capture()` 从该延迟中扣除距上次写入经过的时间，将剩余的非负延迟换算为采样点数，尝试将窗口向历史方向移动。

参考实现的环形缓冲区容量只有 1024 点，窗口本身也占用这段历史。选择 1024 点时，没有额外空间用于延迟补偿。应用收到回调的时刻还受消息队列调度影响，不能将它当作对应样本到达扬声器的时刻。

对逐帧定位鼓点、检测短促瞬态等依赖连续样本的任务，播放器可以直接分析送入 `AudioTrack` 的 PCM。采集其他应用的播放内容还受捕获策略和授权限制，参见 [Android 13 播放音频捕获机制与应用接入](audioflinger-playback-capture.md)。

## 5. FFT 数组与频点幅值

`android::Visualizer::doFft()` 将无符号波形转换为以零为中心的有符号样本，把相邻两点打包进一个 32 位整数，再对非静音窗口执行定点实数 FFT（Fixed-Point Real FFT）。`fixed_fft_real(N / 2, ...)` 的首个参数是打包后的整数个数，实际参与变换的仍是 `N` 个采样点。

实数输入的频谱具有共轭对称性（Conjugate Symmetry）。从直流（Direct Current，DC）到奈奎斯特频率（Nyquist Frequency，`Fs / 2`）共有 `N / 2 + 1` 个频点（Frequency Bin）。两个端点各占一个字节，其他频点的实部和虚部各占一个字节，合计正好 `N` 字节。[Android FFT 数组格式](https://developer.android.com/reference/android/media/audiofx/Visualizer#getFft(byte[]))

![1024 字节对应 513 个频点，下标 0 和 1 分别保存直流和奈奎斯特分量，下标 4 和 5 对应 93.75 Hz](images/visualizer-fft.svg)

频点间距为 `Fs / N`，第 `k` 个频点的中心频率为 `k × Fs / N`。在 48 kHz 下，窗口从 1024 点缩短至 256 点，时间跨度从 21.33 ms 缩短至 5.33 ms，频点间距则从 46.875 Hz 增至 187.5 Hz。此时 100 Hz 以下没有独立的非零频点，低频信号仍可能影响邻近频点的幅值。

FFT 各分量是**有符号字节**。计算显示幅值（Magnitude）时，`n` 取 `getCaptureSize()` 返回的采集点数。复用更大的数组时，数组容量不能代替 `n`。

```java
static double magnitude(byte[] fft, int n, int k) {
    if (n <= 0 || (n & 1) != 0 || fft.length < n || k < 0 || k > n / 2) {
        throw new IllegalArgumentException();
    }
    if (k == 0) return Math.abs(fft[0]);
    if (k == n / 2) return Math.abs(fft[1]);
    return Math.hypot(fft[2 * k], fft[2 * k + 1]);
}
```

以图 3 的 `k = 2` 为例，`fft[4] = -3`、`fft[5] = 4` 时，93.75 Hz 频点的显示幅值为 5。若将实部按波形的无符号格式读取，`-3` 会被误读为 `253`。

原生客户端在输出 FFT 时分别对实部和虚部进行移位，使每个分量落在 `[-128, 127]` 内。各分量可能使用不同的移位次数，数组中没有保留这些次数。以上幅值适合绘制频谱柱，无法直接换算成输入信号的 dBFS。

## 6. 应用接入与运行状态核对

### 6.1 配置与释放

1. 取得权限后，用目标会话编号创建 `Visualizer`。记录播放器的会话编号，音轨重建后若编号发生变化，释放旧实例并绑定新会话。
2. 在效果停用时，通过 `getCaptureSizeRange()` 查询范围，选择范围内的 2 的整数次幂并调用 `setCaptureSize(N)`。周期采集还需注册 `setDataCaptureListener(listener, rate, true, true)`，其中 `rate` 取正值且不超过 `getMaxCaptureRate()`，两个布尔值分别控制波形和频谱回调。
3. 调用 `setEnabled(true)` 后开始采集。采用轮询时，两种读取方法均要求数组长度至少为 `N`。效果未启用时，Java 层会抛出 `IllegalStateException`。
4. 检查配置、启用和读取操作的返回状态。只有返回 `Visualizer.SUCCESS` 时才使用读取结果。结束采集时先调用 `setEnabled(false)`，再注销已注册的监听器并调用 `release()`。初始化中途失败也应释放已创建的实例。

周期采集通过 Java 本地接口（Java Native Interface，JNI）向 Java 层投递数据。首次注册监听器时，`Handler` 优先绑定注册线程的 `Looper`，该线程没有 `Looper` 时使用主线程的 `Looper`。原生层会复用数组，跨线程传递或留到下一帧绘制的数据必须在回调返回前复制。[监听器与数组生命周期](https://developer.android.com/reference/android/media/audiofx/Visualizer.OnDataCaptureListener)

### 6.2 播放线程与效果状态

播放期间，`adb shell dumpsys media.audio_flinger` 可查看输出线程、会话及效果链。应用侧同时记录会话编号、`N`、`samplingRate` 和采集返回值，便于与服务端状态对照。

| 现象 | 核对依据 |
| --- | --- |
| 后排有声，频谱却随前排音乐变化 | 查找 `effects for session` 和 `name: Visualizer` 所属的输出线程。会话为 0 时，核对该线程的 `I/O handle` 与目标音轨所在输出 |
| 读取成功，波形长期停在 128 | 核对目标会话的活动音轨、效果的 `Enabled` 和 `Suspended` 状态。若输入电平明显高于静音值，再检查左右声道是否抵消 |
| 频率标注整体偏移 | 对比效果 `Output configuration` 中的 `Smp rate` 与 `samplingRate / 1000.0`。原生客户端初始化时从效果输出配置读取采样率，媒体文件的采样率可能不同 |
| 频谱随音乐变化，音量下降后柱高变化很小 | 核对缩放模式。默认归一化会放大弱信号，电平变化应结合 `mPeak`、`mRms` 判断 |

## 7. AOSP 实现索引

| 处理环节 | Android 17 源码 |
| --- | --- |
| 会话挂接、权限与输出选择 | [AudioFlinger::createEffect](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/AudioFlinger.cpp#4270) · [AudioPolicyManager::getOutputForEffect](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/managerdefault/AudioPolicyManager.cpp#4268) |
| 效果注册与播放数据 | [效果库配置](https://android.googlesource.com/platform/hardware/interfaces/+/0162af698935100a590b7359581ac8b1b80693e5/audio/aidl/default/audio_effects_config.xml#48) · [EffectHalAidl::process](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/media/libaudiohal/impl/EffectHalAidl.cpp#187) · [独立效果服务](https://android.googlesource.com/platform/hardware/interfaces/+/0162af698935100a590b7359581ac8b1b80693e5/audio/aidl/default/android.hardware.audio.service-aidl.example.rc#14) · [效果服务工作线程](https://android.googlesource.com/platform/hardware/interfaces/+/0162af698935100a590b7359581ac8b1b80693e5/audio/aidl/default/EffectImpl.cpp#366) |
| 波形写入与电平统计 | [VisualizerContext::process](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/media/libeffects/visualizer/aidl/VisualizerContext.cpp#228) · [getMeasure](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/media/libeffects/visualizer/aidl/VisualizerContext.cpp#134) · [clamp8_from_float](https://android.googlesource.com/platform/system/media/+/440eb272fd3da0ca7bdae932e61e7fd9be1fd324/audio_utils/include/audio_utils/primitives.h#851) |
| 采集命令与历史窗口 | [visualizerCapture](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/media/libaudiohal/impl/effectsAidlConversion/AidlConversionVisualizer.cpp#141) · [延迟设置](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/Effects.cpp#986) · [capture](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/media/libeffects/visualizer/aidl/VisualizerContext.cpp#177) · [窗口与电平统计常量](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/media/libeffects/visualizer/aidl/VisualizerContext.h#28) · [缓冲区容量](https://android.googlesource.com/platform/system/media/+/440eb272fd3da0ca7bdae932e61e7fd9be1fd324/audio/include/system/audio_effects/effect_visualizer.h#32) |
| 周期采集与回调 | [采集频率上限](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/jni/audioeffect/Visualizer.h#154) · [periodicCapture](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/jni/audioeffect/Visualizer.cpp#355) · [JNI 数据投递](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/jni/audioeffect/android_media_Visualizer.cpp#195) · [Java 监听器](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/audiofx/Visualizer.java#645) |
| 频谱计算 | [getFft 与 doFft](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/jni/audioeffect/Visualizer.cpp#305) · [fixed_fft_real](https://android.googlesource.com/platform/system/media/+/440eb272fd3da0ca7bdae932e61e7fd9be1fd324/audio_utils/fixedfft.cpp#144) |
| 运行状态 | [效果描述与启用状态](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/Effects.cpp#507) · [输入输出配置](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/Effects.cpp#1726) · [会话与活动音轨](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/Effects.cpp#2829) |
