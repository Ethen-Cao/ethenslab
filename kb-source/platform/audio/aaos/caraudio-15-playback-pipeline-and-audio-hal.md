---
title: AAOS 车载音频 15 · 播放管线与 Audio HAL
type: platform-mechanism
status: unreviewed
publish: true
description: 用部分写入计算 PCM 帧数，再从 outputId、播放线程和 HAL 队列判断样本停在哪一段。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 15
series: CarAudio
source_verified: '2026-12-09'
tags:
- AudioTrack
- AudioFlinger
- Audio HAL
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/15-playback-pipeline-and-audio-hal/
---

# AAOS 车载音频 15 · 播放管线与 Audio HAL

CTS 的 [testWriteShort](https://android.googlesource.com/platform/cts/+/3d1bf2a7eb2b7aaa4636c854ef481f256c40c2dd/tests/tests/media/audio/src/android/media/audio/cts/AudioTrackTest.java#1499) 创建单声道 PCM16 流，检查初始化成功，断言 `track.write(data, 0, data.length)` 返回 `data.length`，然后清空并释放轨道。整个用例没有调用 `play()`。应用完全可以写入一段音乐，却没有开始播放。

## 写入 480，究竟写了多久

一段 48 kHz、双声道、PCM16 音频，10 ms 有 480 帧。每帧左右声道各一个 16 位样本，共 4 字节。这段音频放进 `short[]` 占 960 个元素，放进 `ByteBuffer` 占 1920 字节。

| [AudioTrack.write 重载](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/AudioTrack.java#3463) | 长度和非负返回值的单位 | 返回 480 时接受的双声道帧数 |
|---|---|---|
| `byte[]` 或 `ByteBuffer`，PCM16 | 字节 | 120 帧，2.5 ms |
| `short[]`，PCM16 | short 元素 | 240 帧，5 ms |
| `float[]`，改用 PCM_FLOAT | float 元素 | 240 帧，5 ms |

假设从数组下标 0 开始提交 960 个 short，非阻塞调用只返回 480。下一次从下标 480 继续，长度为剩余的 480。把偏移换成字节数 960 会跳过后半段。换用 [ByteBuffer](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/AudioTrack.java#3749) 时，正返回值已计入 `position()`，再手工推进一次也会丢样本。

原生 [AudioTrack::write](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/media/libaudioclient/AudioTrack.cpp#2323) 按字节计数。同步传输循环以完整帧为单位申请共享缓冲，复制后调用 `releaseBuffer()`。有部分进展后再取缓冲失败，本次返回已交付的字节数。尚未交付时取缓冲失败才返回负错误码。Java 层遇到零进展要保留余量并等待可写机会，遇到负值要先处理错误，不能把错误码加到偏移上。

## 输出句柄把策略选择和播放线程连起来

![普通流式播放的建轨控制与 PCM 传输。应用和 audioserver 共享轨道缓冲，HAL 侧有独立的流队列。](../../../assets/legacy/aaos-audio-playback.png)

图中的应用来自 [Kitchen Sink 音频示例](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/EmbeddedKitchenSinkApp/src/com/google/android/car/kitchensink/audio/AudioTrackPlayer.java#99)。它用 `MODE_STREAM` 建轨，先调用 `play()` 再循环写入短整型样本。

[AudioTrack::createTrack_l](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/media/libaudioclient/AudioTrack.cpp#1816) 将属性、会话和格式等交给 AudioFlinger。后排媒体能否选中正确设备，取决于此时生效的[策略 mix 和设备亲和性](caraudio-06-dynamic-routing.md)。

![创建轨道时先取得输出句柄，再查找对应线程。找不到线程时建轨失败。](images/caraudio-15-playback-pipeline-and-audio-hal-m01.svg)

[AudioFlinger::createTrack](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/AudioFlinger.cpp#1092) 有三处容易混淆的失败点。

| 失败位置 | 当时已有的结果 | 应当核对的对象 |
|---|---|---|
| `getOutputForAttr` 返回错误或句柄为 `AUDIO_IO_HANDLE_NONE` | 尚未取得可用输出 | 策略匹配、设备可用性、输出格式 |
| `checkPlaybackThread_l(output.outputId)` 返回空 | 已有输出句柄 | 同一时刻的播放线程和输出关闭记录 |
| `thread->createTrack_l` 拒绝参数 | 已找到线程 | 该线程允许的格式、声道、采样率、标志和缓冲帧数 |

音频会话可以跨轨道使用，同一混音线程也可以承载多个客户端。定位时在同一时间窗记录 UID、会话、轨道端口和 `outputId`。用输出句柄关联策略与线程，用设备端口和地址核对实际目标总线。切换设备后重新取这一组值。

## 从共享缓冲到 HAL 的两次交付

普通 `MODE_STREAM` 混音输出中，应用提交的是单轨样本。`MixerThread` 从活动轨道取数，在输出格式下混合。假如音乐和导航共用输出，音乐停止供数后，导航仍能让 HAL 的写入量持续增长。仅看总线吞吐量无法确认音乐是否被混入。

![AIDL 输出流从待机进入空闲，写入数据队列后发送 burst，并从回复队列取得本次传输量。](images/caraudio-15-playback-pipeline-and-audio-hal-m02.svg)

[IModule.openOutputStream](https://android.googlesource.com/platform/hardware/interfaces/+/0162af698935100a590b7359581ac8b1b80693e5/audio/aidl/android/hardware/audio/core/IModule.aidl#492) 打开流，[setAudioPatch](https://android.googlesource.com/platform/hardware/interfaces/+/0162af698935100a590b7359581ac8b1b80693e5/audio/aidl/android/hardware/audio/core/IModule.aidl#569) 建立或更新端口配置之间的连接。已有可用输出时，创建新轨道可以复用这条连接。连续样本通过流的数据队列传输。

[StreamHalAidl::transfer](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/media/libaudiohal/impl/StreamHalAidl.cpp#556) 对输出先检查流和数据队列。处于 `STANDBY` 时发送 `start`，回复状态必须是 `IDLE`。随后取请求字节数与数据队列可写空间的较小值，写入数据，发送相同长度的 `burst` 命令，读取回复中的 `fmqByteCount`。

例如上层请求写 1920 字节，队列只空出 1280 字节，本次 `burst` 最多请求 1280。若 HAL 回复 1024，框架向上报告 1024。若回复超过 1280，框架记录警告并截到 1280。该计数描述 HAL 队列的交付量，不能换算为座位上的声学延迟。

AOSP 的 [示例 HAL](https://android.googlesource.com/platform/hardware/interfaces/+/0162af698935100a590b7359581ac8b1b80693e5/audio/aidl/default/Stream.cpp#812) 给出了反例。设备未连接时，`StreamOutWorkerLogic::write` 跳过驱动传输，同步模式下模拟等待 3 ms，仍按整帧累计 `fmqByteCount`。量产 HAL 的断连行为要查对应实现。

## 后排无声时保留哪些现场

在重新播放或重启服务前，连续采两次[策略、线程和车载服务快照](caraudio-24-debugging-and-integration.md)，标记应用写入和设备切换的时间。

- 输出地址已经指向前排，回查用户绑定和 mix。增加写入缓冲不会改变选路。
- 地址正确但轨道未启动，核对 `play()` 调用、播放状态和焦点回调。若轨道已活动而欠载计数持续增加，比对解码产出、正返回值累计量和线程调度。
- 线程在消费，HAL 队列也有进展，仍需确认目标轨道有非零样本、增益可用、patch 连到预期端口。在两个座位播放可区分的信号，分别检查总线、功放与扬声器。

核对范围为 `android17-release` 的流式 PCM 建轨、写入和 AIDL 输出相关代码，未运行 CTS 或实车测试。压缩卸载、直出和 MMAP 的限制见[播放性能与音效](caraudio-16-performance-and-effects.md)。

## 系列导航

[系列目录](README.md)

[上一篇：AudioControl HAL 的设计与应用](caraudio-14-audio-control-hal.md)

[下一篇：混音、低延迟、Offload 与音效](caraudio-16-performance-and-effects.md)
