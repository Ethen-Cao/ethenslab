---
title: AAOS 车载音频 18 · 语音交互与唤醒音频
type: platform-mechanism
status: unreviewed
publish: true
description: 从 DSP 触发事件追踪二次检测、采集会话和识别输入，区分验证拒绝、超时与服务重启。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 18
series: CarAudio
source_verified: '2026-12-09'
tags:
- 语音唤醒
- SoundTrigger
- 声学预处理
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/18-voice-and-hotword/
---

# AAOS 车载音频 18 · 语音交互与唤醒音频

DSP 报告了一次唤醒候选，3.5 秒后仍没收到有效指令。仅凭这段耗时，无法判定检测服务已超时。框架交给服务的验证预算是 3 秒，监视任务按 4 秒调度。后续语音识别还有独立的输入和结束条件。

## 唤醒事件里有没有音频

[SoundTriggerModule](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/voiceinteraction/java/com/android/server/soundtrigger_middleware/SoundTriggerModule.java#321) 根据模型句柄找到相应模型。模型对象携设备句柄和识别配置启动 HAL 检测。启动成功说明检测已被接受，后续才可能收到候选事件。

![启用可信 DSP 检测时，候选事件还需经过验证。接受、拒绝和检测失败分别记录。](images/caraudio-18-voice-and-hotword-m01.svg)

[AlwaysOnHotwordDetector.EventPayload](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/core/java/android/service/voice/AlwaysOnHotwordDetector.java#480) 有两项容易被混用的信息。

| 框架检查项 | 返回条件 | 不能从中推断的内容 |
|---|---|---|
| [getCaptureSession()](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/core/java/android/service/voice/AlwaysOnHotwordDetector.java#540) | `mCaptureAvailable` 为真时返回会话号，否则为空 | 后续应用已经读到了非零样本 |
| 旧接口 `getTriggerAudio()` | 格式为 `DATA_FORMAT_TRIGGER_AUDIO` 时返回载荷数据，其他格式返回空 | 仍有可继续读取的采集会话 |

会话接口属于框架内部观察点，旧音频接口已弃用。若只有候选事件，既没有可用会话也没有触发音频，应核对检测配置和后续采集启动记录。不能把缺少预录片段等同于麦克风损坏。

## 同一次触发的两个时限

[DspTrustedHotwordDetectorSession](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/voiceinteraction/java/com/android/server/voiceinteraction/DspTrustedHotwordDetectorSession.java#234) 向服务传入 `VALIDATION_TIMEOUT_MILLIS = 3000`，另以 `MAX_VALIDATION_TIMEOUT_MILLIS = 4000` 调度监视任务，为跨进程交付保留时间。两者针对同一次验证，不能相加成 7 秒。

![监视任务触发后置位超时标志并上报失败。随后到达的检测结果会检查该标志。](images/caraudio-18-voice-and-hotword-m04.svg)

- `onRejected` 表示该候选没有通过。验证中重启检测进程也可能触发这一回调。
- `ERROR_CODE_DETECT_TIMEOUT` 表示框架已走到检测超时路径。[回调处理](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/voiceinteraction/java/com/android/server/voiceinteraction/DspTrustedHotwordDetectorSession.java#103)会检查超时标志，防止迟到的结果再次交付。
- 检测已接受而识别文本为空，应继续核对识别器实际拿到的数据。检测预算不能用来衡量语音识别耗时。

[CTS 超时用例](https://android.googlesource.com/platform/cts/+/3d1bf2a7eb2b7aaa4636c854ef481f256c40c2dd/tests/tests/voiceinteraction/src/android/voiceinteraction/cts/HotwordDetectionServiceBasicTest.java#575) 注入 5000 ms 检测延迟并检查超时错误码。5000 ms 是该用例的输入。

## 唤醒以后，录音与语音回复分别验证

![语音采集的诊断路径。先确认输入启动和有效样本，再看识别器处理结果。](images/caraudio-18-voice-and-hotword-m02.svg)

记录触发时间、采集会话可用性、实际输入设备、首个有效样本时刻和读取长度。持续读到零样本时按[录音静音路径](caraudio-17-capture-and-privacy.md)检查并发和隐私。声音已经进来但首字缺失时，比较触发前音频覆盖范围与新输入启动间隔。

若问题只在车机播放音乐时出现，分别检查回声消除的参考信号、降噪处理和自动增益变化。对照实验固定座位、说话距离和输入设备，每轮只改变一项，避免把输入切换误认为算法效果。

![语音回复的应用处理示例。播报前单独处理播放焦点，用户取消后停止并释放请求。](images/caraudio-18-voice-and-hotword-m03.svg)

已经拿到正确指令却听不到回复，查[焦点申请](caraudio-03-application-contracts.md)、输出音区与建轨结果。录音获准不会替回复播放器申请焦点。

## 检测进程重启时保留了什么

[HotwordDetectionConnection.audioServerDied](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/voiceinteraction/java/com/android/server/voiceinteraction/HotwordDetectionConnection.java#351) 触发重启流程。若正在验证 DSP 事件，[DSP 会话](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/voiceinteraction/java/com/android/server/voiceinteraction/DspTrustedHotwordDetectorSession.java#275)会尝试报告拒绝。[软件检测会话](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/voiceinteraction/java/com/android/server/voiceinteraction/SoftwareTrustedHotwordDetectorSession.java#231)仅在原本正在进行软件检测时重新启动麦克风监听。复现时把进程重启、拒绝通知与下一次监听请求按时间对齐。

以上依据 `android17-release` 的可信检测路径及测试断言，未执行 CTS 或测试车型唤醒率。

## 系列导航

[系列目录](README.md)

[上一篇：录音链路与麦克风隐私](caraudio-17-capture-and-privacy.md)

[下一篇：蓝牙音乐与通话](caraudio-19-bluetooth-and-calls.md)
