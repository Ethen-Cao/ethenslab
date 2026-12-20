---
title: AAOS 车载音频 17 · 录音链路与麦克风隐私
type: platform-mechanism
status: unreviewed
publish: true
description: 沿录音客户端的 portId 追踪权限与并发裁决，区分启动失败、系统静音、输入无信号和识别器无结果。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 17
series: CarAudio
source_verified: '2026-12-09'
tags:
- AudioRecord
- 麦克风隐私
- 并发录音
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/17-capture-and-privacy/
---

# AAOS 车载音频 17 · 录音链路与麦克风隐私

前排语音助手已经开始录音，后排应用打开麦克风，前排仍然每 10 ms 读到 160 个 short，识别结果却变空了。对 16 kHz、单声道 PCM16，这个长度正好是一块完整数据。它能证明应用拿到了缓冲，不能证明缓冲里有语音。

## 权限拒绝和静音发生在不同位置

![以 CTS Verifier 为客户端，蓝线标出建轨和客户端静音控制，绿线标出普通录音线程的样本传输。](../../../assets/legacy/aaos-audio-capture.png)

图中采用 [AudioFrequencyMicActivity](https://android.googlesource.com/platform/cts/+/3d1bf2a7eb2b7aaa4636c854ef481f256c40c2dd/apps/CtsVerifier/src/com/android/cts/verifier/audio/AudioFrequencyMicActivity.java#893) 作为应用示例，数据路径限定为普通录音线程，未展开 FastCapture 和 MMAP。录音客户端的 `portId` 标识这次输入请求，和物理麦克风的设备端口 ID 用途不同。

[AudioPolicyService::startInput](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/service/AudioPolicyInterfaceImpl.cpp#960) 调用 `startRecording` 检查访问资格。硬拒绝直接返回 `PERMISSION_DENIED`。权限获批时先设 `APP_STATE_TOP`，其余未被硬拒绝的情况先设 `APP_STATE_IDLE`。客户端标为活动后，策略服务重新计算所有相关录音的状态，再尝试启动策略管理器的输入。

![静音变化通过 setRecordSilenced 单独通知。客户端活跃期间，并发或隐私状态变化也会触发重算。](images/caraudio-17-capture-and-privacy-m01.svg)

[updateUidStates_l](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/service/AudioPolicyService.cpp#952) 在传感器隐私策略启用时转入 `silenceAllRecordings_l()`。其他情况下结合 UID 进程状态、输入源、通话和并发客户端判断采集资格。未获准采集时设为 `IDLE`。前后排属于不同播放音区，也可能竞争同一个录音设备。播放焦点无法决定这次仲裁的结果。

## 零样本在哪里产生

[setAppState_l](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/service/AudioPolicyService.cpp#1249) 将 `IDLE` 映射成客户端静音。活动客户端恢复采集时还要重新通过 `startRecording` 检查。检查未通过，函数提前返回，不向 AudioFlinger 发送解除静音的通知。

[AudioFlinger](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/AudioFlinger.cpp#1479) 将 `portId` 和静音状态传给录音线程。[RecordThread](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/Threads.cpp#9731) 按端口找到轨道。[交付缓冲前](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/Threads.cpp#8999)，静音轨道的样本会被清零，帧数仍然有效。直录线程会尝试把硬件增益设为零，硬件静音成功时跳过这次软件清零。

## 保存静音发生时的配置

应用获得录音权限后，可在启动前[注册配置回调](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/AudioRecord.java#2285)。下面的片段接收一个已初始化的 PCM16 单声道 `recorder`，在工作线程观察最多 100 次读取。`executor` 需能独立处理回调，示例结束后释放该录音器。只记录状态和样本峰值，不保留音频。

```java
AudioManager.AudioRecordingCallback observer = new AudioManager.AudioRecordingCallback() {
    @Override public void onRecordingConfigChanged(List<AudioRecordingConfiguration> configs) {
        for (AudioRecordingConfiguration c : configs) {
            Log.i("Mic", SystemClock.elapsedRealtime() + " session="
                    + c.getClientAudioSessionId() + " silenced=" + c.isClientSilenced()
                    + " device=" + c.getAudioDevice());
        }
    }
};
try {
    recorder.registerAudioRecordingCallback(executor, observer);
    try {
        recorder.startRecording();
        if (recorder.getRecordingState() != AudioRecord.RECORDSTATE_RECORDING) return;
        short[] block = new short[160];
        for (int i = 0; i < 100; i++) {
            int n = recorder.read(block, 0, block.length);
            int peak = 0;
            for (int j = 0; j < n; j++) peak = Math.max(peak, Math.abs((int) block[j]));
            Log.i("Mic", SystemClock.elapsedRealtime() + " n=" + n + " peak=" + peak);
            if (n <= 0) break;
        }
    } finally {
        recorder.unregisterAudioRecordingCallback(observer);
    }
} finally {
    recorder.release();
}
```

回调时间是应用收到通知的时刻。将它与前排启动、后排开始和后排结束三次操作对齐，在各阶段用 [getActiveRecordingConfiguration()](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/AudioRecord.java#2305) 补一份快照。只在竞争结束后查一次，可能看不到已经解除的静音。

| 现场 | 接着核对 |
|---|---|
| 未进入录音状态或读取返回负值 | 分开记录权限异常、输入打开失败和对象失效。保留错误码 |
| 有帧、峰值持续为零、静音标志为真 | 对齐隐私开关与并发客户端变化。竞争者退出后观察标志是否恢复 |
| 有帧、峰值持续为零、静音标志为假 | 用已知声源复核活动时的 [getRoutedDevice()](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/AudioRecord.java#1950)、硬件增益和外部 DSP。`setPreferredDevice` 成功只表明偏好请求被接受 |
| 有可辨认的语音但识别为空 | 比对采样率、声道、样本编码、送入识别器的长度与[唤醒会话](caraudio-18-voice-and-hotword.md) |

[播放捕获](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/AudioRecord.java#729) 选择的是允许捕获的播放内容。排查这类零样本还需核对捕获授权、匹配用途和源应用策略，麦克风增益对它没有诊断意义。

本机 `android17-release` 的 [testGetActiveRecordingConfiguration](https://android.googlesource.com/platform/cts/+/3d1bf2a7eb2b7aaa4636c854ef481f256c40c2dd/tests/tests/media/audio/src/android/media/audio/cts/AudioRecordTest.java#1007) 检查录音状态、格式和释放后的空配置。辅助方法调用了 `isClientSilenced()`，未断言它恒为假。以上为静态核查，未执行示例、CTS 或实车录音。

## 系列导航

[系列目录](README.md)

[上一篇：混音、低延迟、Offload 与音效](caraudio-16-performance-and-effects.md)

[下一篇：语音交互与唤醒音频](caraudio-18-voice-and-hotword.md)
