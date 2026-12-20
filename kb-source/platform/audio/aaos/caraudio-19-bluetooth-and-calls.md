---
title: AAOS 车载音频 19 · 蓝牙音乐与通话
type: platform-mechanism
status: unreviewed
publish: true
description: 从 A2DP Sink 本地增益、HFP Client 的 SCO 路由和焦点请求，定位挂断后蓝牙音乐未恢复的环节。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 19
series: CarAudio
source_verified: '2026-12-09'
tags:
- 蓝牙通话
- A2DP Sink
- HFP
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/19-bluetooth-and-calls/
---

# AAOS 车载音频 19 · 蓝牙音乐与通话

手机仍显示音乐在播放，车机挂断电话后却没有声音。一个可能的原因是车机的 A2DP Sink 在暂时失焦时把本地播放增益设为零。手机端的播放进度和蓝牙连接图标都不会显示这个值。

这里的车机接收手机音乐，同时作为 HFP Client 接入电话。车机向耳机发送媒体时使用的 A2DP Source 是另一条路径。

## 从手机按播放和从车机按播放

[A2dpSinkStreamHandler](https://android.googlesource.com/platform/packages/modules/Bluetooth/+/c77db469de80f86660bc053bec4dee0c5d4b947c/android/app/src/com/android/bluetooth/a2dpsink/A2dpSinkStreamHandler.java#154) 把流是否可用和是否申请焦点分成两项状态。以下判断发生在消息送达处理器之后。

| 消息 | 流标记变化 | 何时调用 `requestAudioFocusIfNone()` |
|---|---|---|
| `SRC_STR_START`，远端流开始 | 设为可用 | 电视设备或开启自动申请 |
| `SRC_PLAY`，远端播放 | 设为可用 | IoT 设备、电视设备或开启自动申请 |
| `SNK_PLAY`，本地播放 | 该分支不改标记 | 直接调用 |
| `SRC_PAUSE` 或 `SNK_PAUSE` | 设为不可用 | 这两个分支不发起请求 |

[默认资源](https://android.googlesource.com/platform/packages/modules/Bluetooth/+/c77db469de80f86660bc053bec4dee0c5d4b947c/android/app/res/values/config.xml#88) 中 `a2dp_sink_automatically_request_audio_focus` 为 `false`。一台既非 TV 又非 IoT、沿用默认值的车机，可以出现手机按播放只改变流标记，而车机按播放会发起焦点请求的差异。还需核对产品资源覆盖和其他请求入口。

`requestAudioFocusIfNone()` 实际判断当前值是否为 `AUDIOFOCUS_GAIN`。申请获批时，处理器将增益事件放到消息队列前端，随后通知 native 层焦点已获批、轨道增益为 1。未获批时记录返回值。

![暂时失焦只将本地增益置零。手机是否暂停还取决于遥控消息和播放器处理。](images/caraudio-19-bluetooth-and-calls-m02.svg)

[焦点事件分支](https://android.googlesource.com/platform/packages/modules/Bluetooth/+/c77db469de80f86660bc053bec4dee0c5d4b947c/android/app/src/com/android/bluetooth/a2dpsink/A2dpSinkStreamHandler.java#187) 对 `CAN_DUCK` 使用资源百分数除以 100，合法范围为 0 到 100，越界时改用默认值。缺省资源 25 对应线性增益 0.25。`LOSS_TRANSIENT` 直接设为 0，永久 `LOSS` 归还焦点。处理器还把焦点变化转给可用的 AVRCP Controller，远端暂停要看实际发出的命令和手机回应。

## 通话音频接通时由哪个状态处理

SCO 音频连接事件由 [Connected.processAudioEvent](https://android.googlesource.com/platform/packages/modules/Bluetooth/+/c77db469de80f86660bc053bec4dee0c5d4b947c/android/app/src/com/android/bluetooth/hfpclient/HeadsetClientStateMachine.java#1683) 接收。若不允许音频路由，就请求断开音频。已有 SCO 在路由时，处理器延迟重投事件，不能把这一刻看到的连接报告当成新通话已接管通道。

正常路径根据协商结果选择采样率，超宽带 32 kHz，宽带 16 kHz，其余 8 kHz。随后打开 HFP 路由，申请暂时焦点，设置通话音量，转入 `AudioOn`。

![一次通话打断音乐的可能顺序。音乐失焦与恢复取决于实际仲裁，断开 SCO 不会直接启动远端播放器。](images/caraudio-19-bluetooth-and-calls-m01.svg)

[requestAudioFocus](https://android.googlesource.com/platform/packages/modules/Bluetooth/+/c77db469de80f86660bc053bec4dee0c5d4b947c/android/app/src/com/android/bluetooth/hfpclient/HeadsetClientStateMachine.java#943) 即使记录 `AudioFocus NOT granted`，也会返回请求对象。仅凭 `mAudioFocusRequest` 非空或状态为 `AudioOn`，无法确定申请是否成功。断开事件则由 [AudioOn](https://android.googlesource.com/platform/packages/modules/Bluetooth/+/c77db469de80f86660bc053bec4dee0c5d4b947c/android/app/src/com/android/bluetooth/hfpclient/HeadsetClientStateMachine.java#1914) 处理，关闭 HFP 路由，按需归还焦点并回到 `Connected`。

## 挂断后按设备和时间定位

把接听前、SCO 接通、挂断、恢复尝试四个时刻分别记录下来。双手机场景要分清媒体源和通话设备，避免用手机乙的音频断开事件解释手机甲的播放状态。

| 现场证据 | 后续检查 |
|---|---|
| Telecom 已结束通话，HFP 仍在 `AudioOn` | 比较 `dumpsys telecom` 和 `dumpsys bluetooth_manager`，查音频断开事件是否到达相应设备的状态机 |
| HFP 已关闭路由，音乐没有收到 `GAIN` | 在 `dumpsys audio` 中查仍持有焦点的客户端，区分[暂时失焦与永久失焦](caraudio-08-audio-focus.md) |
| 已收到 `GAIN`，手机处于暂停 | 核对 `dumpsys media_session` 与 AVRCP 事件，区分通话触发的暂停和用户主动暂停 |
| 手机在传输，车机增益已恢复 | 查看[输出地址与轨道消费](caraudio-24-debugging-and-integration.md)。若发生服务重启，再检查[旧对象是否失效](caraudio-23-power-and-recovery.md) |

在 `android17-release` 的 [A2dpSinkStreamHandlerTest](https://android.googlesource.com/platform/packages/modules/Bluetooth/+/c77db469de80f86660bc053bec4dee0c5d4b947c/android/app/tests/unit/src/com/android/bluetooth/a2dpsink/A2dpSinkStreamHandlerTest.java#254) 中，`testFocusTransientMayDuck` 检查比例增益，`testFocusLostTransient` 检查增益置零且未归还焦点。这里只核对了源码断言，未运行测试，也未验证手机暂停和恢复行为。

## 系列导航

[系列目录](README.md)

[上一篇：语音交互与唤醒音频](caraudio-18-voice-and-hotword.md)

[下一篇：外部音源与 AudioPatch](caraudio-20-external-audio-sources.md)
