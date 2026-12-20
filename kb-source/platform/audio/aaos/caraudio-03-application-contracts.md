---
title: AAOS 车载音频 03 · 应用播放契约与焦点状态管理
type: platform-mechanism
status: unreviewed
publish: true
description: 区分焦点请求的构造异常、框架准入和音区仲裁，处理延迟获焦期间用户取消播放的情况。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 3
series: CarAudio
source_verified: '2026-12-09'
tags:
- 音频焦点
- 应用接入
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/03-application-contracts/
---

# AAOS 车载音频 03 · 应用播放契约与焦点状态管理

通话中点播放，应用收到 `AUDIOFOCUS_REQUEST_DELAYED`。乘客随即点停止，挂断后音乐却自动响起。排查这类问题需要同时看两份状态，应用是否仍想播放，服务端是否还保留原来的请求。

## 申请之前先检查请求对象

[AudioFocusRequest.Builder.build()](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/AudioFocusRequest.java#572) 在允许延迟获焦或要求被压低时暂停的情况下，要求注册监听器。缺少监听器会抛出 `IllegalStateException`，请求还没有进入系统服务。

以希望在通话结束后继续等待播放的音乐应用为例，播放器和焦点请求使用相同的媒体属性。以下片段假设 `listener`、`handler` 和 `audioManager` 已由播放器控制器提供。

```java
AudioAttributes media = new AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_MEDIA)
        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
        .build();
AudioFocusRequest request = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
        .setAudioAttributes(media)
        .setAcceptsDelayedFocusGain(true)
        .setOnAudioFocusChangeListener(listener, handler)
        .build();
int result = audioManager.requestAudioFocus(request);
```

保存这次申请的 `request`。收到 `GRANTED` 才按当前意图启动，`DELAYED` 保持等待，`FAILED` 结束本次尝试。应用收到的焦点变化回调与这三个申请结果分开处理。

![应用播放控制示例。等待期间停止要撤销请求，暂时失焦后的恢复也要检查用户意图。](images/caraudio-03-application-contracts-m01.svg)

## 同样返回 FAILED，在哪一层失败

[AudioService.requestAudioFocus](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/core/java/com/android/server/audio/AudioService.java#12785) 会检查包名、客户端 ID 和音频属性。任一为 `null` 时提前返回失败。若看到 `Audio focus request blocked by hardening`，同一次请求在框架准入阶段就已结束。此时调整车载焦点矩阵不会影响结果。

[HardeningEnforcer.blockFocusMethod](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/core/java/com/android/server/audio/HardeningEnforcer.java#405) 先记录 AppOps 判定，再根据执行级别决定是否拦截。

| AppOps 检查 | 部分执行 | 完整执行 |
|---|---|---|
| `OP_TAKE_AUDIO_FOCUS` 未通过 | 拦截 | 拦截 |
| 第一项通过，`OP_CONTROL_AUDIO` 未通过 | 放行 | 拦截 |
| 两项均通过 | 直接放行，不进入分级分支 | 同左 |

这里的放行只表示通过本次检查。以默认覆盖设置为例，普通应用没有特权、精确闹钟或蓝牙权限相关例外时，[目标 SDK](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/core/java/android/os/Build.java#1307) 与开关按下列顺序起作用。

- 目标低于 35 且 `hardeningPartial()` 关闭，放行。
- 未命中上一条且目标低于 37，采用部分执行。
- 目标至少为 37，`hardeningStrict()` 开启时采用完整执行，关闭时仍为部分执行。

[实际分支](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/core/java/com/android/server/audio/HardeningEnforcer.java#426) 对特权调用方放行。闹钟用途配合指定精确闹钟权限时进入部分执行。蓝牙连接权限分支也使用部分执行，但排在旧目标版本放行条件之后。覆盖设置还有强制执行、禁用和抛出异常等路径，不能把这些例外统称为免检。

通过入口后，请求进入 `MediaFocusControl`。[AudioManager](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/AudioManager.java#5487) 对等待外部策略的内部状态另行处理。确认请求已到达车载服务，再按同一客户端 ID 和音区核对[持有者与申请者的交互](caraudio-08-audio-focus.md)。只看到应用打印 FAILED，不能直接归因于车载拒绝。

## 用户停止后不再恢复

应用侧可将播放操作、焦点事件和结束操作串行交给同一控制线程。每次播放记录当前请求及对应的播放意图。用户点击停止时，先清除等待和自动续播标记，再用 `audioManager.abandonAudioFocusRequest(request)` 撤销原申请。迟到的 `GAIN` 只有在请求仍有效、用户仍希望播放时才允许恢复。

[CarAudioFocus.removeFocusEntryLocked](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocus.java#811) 按客户端 ID 从延迟槽移除匹配请求。[延迟请求撤销单测](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioFocusUnitTest.java#884) 验证了两个缺席的回调，取消时没有分发失焦，之后通话结束也没有重新授予焦点。应用若依赖 `LOSS` 才清除等待标记，界面就可能一直停在待播放状态。

本篇按 `android17-release` 静态核查。示例仅演示申请参数，未执行设备测试。实际压低和淡出见[播放器与设备的不同处理](caraudio-09-ducking-and-fading.md)。

## 系列导航

[系列目录](README.md)

[上一篇：启动流程与配置体系](caraudio-02-startup-and-configuration.md)

[下一篇：声音的语义模型](caraudio-04-audio-attributes-and-contexts.md)
