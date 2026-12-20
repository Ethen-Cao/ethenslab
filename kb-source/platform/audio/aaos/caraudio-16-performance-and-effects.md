---
title: AAOS 车载音频 16 · 音频性能路径与音效
type: platform-mechanism
status: unreviewed
publish: true
description: 沿 AudioTrack 建轨过程排查 FAST 标志在哪一步丢失，对照缓冲、效果链、欠载与端到端时延。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 16
series: CarAudio
source_verified: '2026-12-09'
tags:
- 低延迟
- 音效
- Offload
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/16-performance-and-effects/
---

# AAOS 车载音频 16 · 音频性能路径与音效

48 kHz 输出每次处理 192 帧，这批样本覆盖 4 ms。应用打开低延迟模式后，即使得到的缓冲恰好也是 192 帧，按钮按下到扬声器出声仍可能明显超过 4 ms。调度、排队、混音、DSP 和设备缓冲都占用时间。

## 申请低延迟后，哪一步还能改变结果

[AudioTrack.Builder](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/AudioTrack.java#1482) 在请求低延迟时设置 `LOW_LATENCY` 并清除 `DEEP_BUFFER`。如果同时要求卸载播放，构造阶段会抛出 `UnsupportedOperationException`。仅当轨道创建成功，才有实际播放模式可查。

![FAST 既可能在客户端被移除，也可能在服务端因线程或效果链不兼容被清除。](images/caraudio-16-performance-and-effects-m01.svg)

[AudioTrack::createTrack_l](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/media/libaudioclient/AudioTrack.cpp#1830) 收到 FAST 请求后先看共享缓冲参数和传输模式。静态共享缓冲、回调及 obtain/release 传输可以通过这一步。同步写入和同步通知模式还要求 `mThreadCanCallJava`。若被客户端清掉，日志中可以看到 `AUDIO_OUTPUT_FLAG_FAST denied by client`。

进入 [PlaybackThread::createTrack_l](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/Threads.cpp#2639) 后，还要满足线性 PCM、声道转换条件、轨道和播放线程采样率相同、存在 FastMixer 且仍有空槽位。即使同一素材和配置，另一条轨道占用最后一个槽位也会改变结果。

对于进入这段快速路径检查且没有静态共享缓冲的轨道，代码会取请求帧数与 `mFrameCount × sFastTrackMultiplier` 的较大值。应用请求的最小帧数不能直接当作服务端分配结果。

## 应用没开音效，为什么还要查效果链

[建轨检查](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/Threads.cpp#2669) 依次覆盖设备、输出阶段、输出混音以及轨道自己的会话。任一相关效果链都可能改变输出标志。[EffectChain::checkOutputFlagCompatibility](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/Effects.cpp#3083) 在 `isFastCompatible()` 为假时清除 FAST。

![检查范围超过应用会话。一次不兼容的效果链检查即可清掉 FAST。](images/caraudio-16-performance-and-effects-m02.svg)

[客户端](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/media/libaudioclient/AudioTrack.cpp#1984) 最后保存服务端返回的 flags。[getPerformanceMode()](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/AudioTrack.java#2630) 从实际标志判断，优先报告 FAST 对应的低延迟模式，其次是深缓冲对应的省电模式，否则返回 `PERFORMANCE_MODE_NONE`。量产日志中没有详细级别的拒绝记录时，仍应比对实际模式和线程。

直出关注是否走专用输出，压缩卸载关注解码或播放处理在哪里完成。验证卸载可查 `isOffloadedPlayback()`。这两项都不能替代 FAST 准入检查。MMAP 有独立的缓冲契约，不能用普通混音轨道的槽位条件解释。

## 给效果开关做一次对照

固定同一车机、输出地址、音量组、素材、声道和采样率。先关闭目标效果建轨，记录结果后释放轨道，再开启效果重新建轨。每轮都记录其他活动轨道，防止槽位占用混入实验。

| 观测点 | 两轮分别保存 | 可据此判断 |
|---|---|---|
| 应用构造 | 请求模式、实际模式、缓冲容量与有效帧数 | 请求是否落实，帧数是否被调整 |
| 服务端建轨 | 会话、输出句柄、线程类型、采样率、效果链和返回 flags | 两轮是否仍在同一输出路径 |
| 稳态播放 | 相同时窗起止的 `getUnderrunCount()`、写入间隔和调度记录 | 小缓冲是否增加供数风险 |
| 声学测量 | 同一触发标记到目标座位首个可识别信号的时间 | 端到端延时分布是否改善 |

每条轨道单独计算欠载计数增量。若两轮 FAST 都保留而延迟增加，应继续比较效果处理耗时及下游队列。若 FAST 消失，先定位是哪一项准入条件变化，再讨论调小缓冲。

`android17-release` 的 [testGetUnderrunCount](https://android.googlesource.com/platform/cts/+/3d1bf2a7eb2b7aaa4636c854ef481f256c40c2dd/tests/tests/media/audio/src/android/media/audio/cts/AudioTrackLatencyTest.java#429) 检查初始计数、缩小缓冲后的欠载以及扩大缓冲后的变化。这里只核对了测试源码，未执行 CTS 或得出车型时延数据。

## 系列导航

[系列目录](README.md)

[上一篇：从 AudioTrack 到扬声器](caraudio-15-playback-pipeline-and-audio-hal.md)

[下一篇：录音链路与麦克风隐私](caraudio-17-capture-and-privacy.md)
