---
title: AAOS 车载音频 09 · Ducking 与淡入淡出
type: platform-mechanism
status: unreviewed
publish: true
description: 用两轮地址集合计算设备压低和恢复，再对照播放器淡出的准入条件与恢复对象。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 9
series: CarAudio
source_verified: '2026-12-09'
tags:
- Ducking
- 淡入淡出
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/09-ducking-and-fading/
---

# AAOS 车载音频 09 · Ducking 与淡入淡出

音乐和导航都接到总线 A。策略要求音乐降低音量，导航保持原响度。若把 A 的增益直接调低，两路声音都会变小。车载服务在计算待压低设备时，会把这个共用地址剔除。

## 从焦点持有者算到设备地址

[CarDucking.onFocusChange](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarDucking.java#72) 按发生变化的音区计算新状态。服务将当前音量组、持有焦点的属性等交给[压低策略](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarDucking.java#120)，根据外部服务可用性选择 OEM 或内置评估。得到待压低的属性后，仍需将它们映射为设备地址。

![策略先选择待压低属性，再由音区配置将属性转换为设备地址。](images/caraudio-09-ducking-and-fading-m01.svg)

[CarDuckingUtils](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarDuckingUtils.java#56) 先求待压低 context 的地址集合，再减去其余活跃且需要保持音量的 context 所用地址。恢复集合取上次压低集合减本次压低集合。

![保留原响度的活跃 context 所占地址会被排除。上轮有、本轮没有的地址进入恢复列表。](images/caraudio-09-ducking-and-fading-m02.svg)

假设音乐始终连接 A，导航要保持原响度，只有音乐被策略列为压低对象。

| 本次路由 | 上次已压低 | 候选地址 | 需要保持的地址 | 本次压低 | 本次恢复 |
|---|---|---|---|---|---|
| 音乐 A，导航 B | 空 | A | B | A | 空 |
| 音乐和导航共用 A | A | A | A | 空 | A |

第二轮即使策略仍然选中音乐，HAL 也会收到恢复 A 的请求。若产品要求仅降低音乐，需要确认两路声音在哪里混合，以及混合前是否仍有独立的增益控制。

[generateDuckingInfo_succeed](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarDuckingUtilsTest.java#120) 使用另一组输入，媒体、安全提示和导航同时活跃，断言媒体及导航地址进入压低列表，恢复列表为空。测试覆盖的是地址计算，设备的实际衰减量和恢复斜率仍由下游实现决定。

## 切换音乐应用时，哪一侧在淡出

应用乙取得长期焦点，应用甲失去焦点。[CarAudioFocus.sendFocusLossLocked](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocus.java#196) 只有在支持淡出管理且本次 `shouldFade` 为真时，才分发带淡出配置的失焦请求。否则走普通失焦分发。

![播放器淡出按失焦方 UID 查找播放器，需同时满足焦点和播放器条件。](images/caraudio-09-ducking-and-fading-m03.svg)

[FadeOutManager.canCauseFadeOut](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/core/java/com/android/server/audio/FadeOutManager.java#141) 在两个条件下直接返回假。其一，新申请方的内容类型为 `CONTENT_TYPE_SPEECH`。其二，原持有者设置了遇可压低失焦时暂停的标志。

[PlaybackActivityMonitor](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/core/java/com/android/server/audio/PlaybackActivityMonitor.java#985) 继续筛选属于甲、不同于乙 UID、处于 `STARTED` 状态的播放器。此处若遇到不允许淡出的候选播放器，会提前返回假。检查完成且存在合格播放器时，才对甲的 UID 调用 `fadeOutUid`。

[unfadeOutUid](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/core/java/com/android/server/audio/FadeOutManager.java#214) 处理先前已被淡出的 UID 及其播放器。乙若从未被淡出，甲的淡出过程本身不会为乙创建一条从零开始的淡入曲线。验证交叉淡化时，要分别测量甲的减弱区间和乙第一帧有效样本的到达时间。

## 从异常听感选取证据

- 导航一响，音乐和提示同时变小。对齐两路属性、总线地址和 HAL 收到的列表，确认衰减发生在混合前还是混合后。
- 导航结束，音乐持续偏小。对比连续两次设备列表，查 A 是否进入恢复列表，再查设备是否执行。蓝牙源还要看 [A2DP Sink 本地增益](caraudio-19-bluetooth-and-calls.md)。
- 切换音乐直接中断。比对甲停止的时刻、乙的内容类型、甲的请求标志和可淡出播放器集合。甲先自行停止时，框架可能已没有活动播放器可处理。

本机 `android17-release` 的 [FadeOutManagerTest](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/tests/audio/src/com/android/server/audio/FadeOutManagerTest.java#85) 覆盖允许淡出、语音请求和暂停标志。仅核对代码与断言，未运行测试或测量声学曲线。

## 系列导航

[系列目录](README.md)

[上一篇：音频焦点仲裁](caraudio-08-audio-focus.md)

[下一篇：音频焦点强制执行](caraudio-10-focus-enforcement.md)
