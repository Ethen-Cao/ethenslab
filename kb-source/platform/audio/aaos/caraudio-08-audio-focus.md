---
title: AAOS 车载音频 08 · 车载音频焦点仲裁
type: platform-mechanism
status: unreviewed
publish: true
description: 按持有者和申请者演算音乐、导航与通话的焦点交互，区分并发、暂时失焦和延迟申请。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 8
series: CarAudio
source_verified: '2026-12-09'
tags:
- 焦点仲裁
- CarAudioFocus
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/08-audio-focus/
---

# AAOS 车载音频 08 · 车载音频焦点仲裁

音乐正在播放，导航申请焦点，矩阵给出 `CONCURRENT`。把两者对调，矩阵仍给出 `CONCURRENT`，导航却可能收到失焦通知。两次请求的增益类型不同，改变了持有者能否继续保留焦点。

## 持有者选行，申请者选列

同一音区内，[CarAudioFocus](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocus.java#508) 选择 OEM 或内置仲裁。以下取内置路径，假定请求来自不同客户端，没有其他持有者和失焦等待者。使用[默认矩阵](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/FocusInteraction.java#110)，通话中拒绝导航的用户设置关闭。

| 已持有焦点 ↓ ／ 新申请 → | 音乐 MUSIC | 导航 NAVIGATION | 铃声 CALL_RING | 通话 CALL |
|---|---|---|---|---|
| 音乐 | 独占 | 并发 | 独占 | 独占 |
| 导航 | 并发 | 并发 | 并发 | 独占 |
| 铃声 | 拒绝 | 并发 | 并发 | 并发 |
| 通话 | 拒绝 | 并发 | 并发 | 并发 |

[查表方法](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/FocusInteraction.java#446) 将双方的用途换成传统 context。独占格把原持有者列为失焦对象，新申请在这次比较中获批。拒绝格还要检查申请能否等待。并发格需要继续判断请求类型和持有者的约定。

## 同一格为什么产生两种结果

[并发分支](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/FocusInteraction.java#421) 只有在以下三个条件同时满足时，才不会把原持有者加入失焦列表。

- 新请求为 `AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK`。
- 原持有者没有要求在可压低时暂停。
- 原持有者没有要求接收车载压低事件。

例如，音乐持有者满足后两项，导航以 `MAY_DUCK` 插播，两者可以保留焦点。此时音乐实际衰减多少，要查[设备和播放器的处理](caraudio-09-ducking-and-fading.md)。

反过来，导航正在播报，音乐以长期 `AUDIOFOCUS_GAIN` 申请。第一项不满足，导航进入失焦列表。对长期占用和暂时打断，[分发分支](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocus.java#448) 分别处理永久失焦与带阻塞关系的暂时失焦。矩阵中的并发只决定如何进入这次比较。

![内置仲裁先比较持有者，再比较等待恢复的旧请求。任一阶段失败都能否决新申请。](images/caraudio-08-audio-focus-m01.svg)

多个客户端同时存在时，[汇总逻辑](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocus.java#525) 依次评估当前持有者和已经失焦的等待者。任一阶段失败即返回失败。两个阶段都未失败，但其中一方要求延迟时，最终结果仍是延迟。

## 通话期间的两条测试

**通话持有，导航申请。** [通话中拒绝导航的测试](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/FocusInteractionTest.java#199) 名字以 `returnsConcurrent` 结尾，实际却把用户设置置为真，使用 `USAGE_VOICE_COMMUNICATION` 作持有者，导航请求不允许延迟。最后断言 `AUDIOFOCUS_REQUEST_FAILED`。排查时要核对音区当前关联用户的设置。

**通话持有，音乐申请。** [拒绝格允许延迟的测试](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/FocusInteractionTest.java#318) 直接把 `allowsDelayedFocus` 设为真，断言 `AUDIOFOCUS_REQUEST_DELAYED`。实际请求能否取得这种资格，还要经过 [canReceiveDelayedFocus](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocus.java#780)，要求长期 `GAIN` 并带延迟许可。瞬时请求只设置许可位仍然不够。

## 挂断后谁有资格恢复

![新请求尚未获批时进入延迟槽。曾经获得焦点的请求暂时失焦后，在阻塞关系解除时才有机会恢复。](images/caraudio-08-audio-focus-m02.svg)

已经播放的音乐被通话暂时打断，服务要记录是哪个请求阻塞了它。通话结束后，如果仍有其他阻塞者，就不能只看挂断事件决定恢复。

通话中才点击播放的音乐可能进入[延迟槽](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocus.java#772)。同一 `CarAudioFocus` 实例只保存一条 `mDelayedRequest`。不同客户端的新延迟请求替换旧请求时，旧客户端会收到永久失焦。用户在等待期间停止，应[撤销原请求](caraudio-03-application-contracts.md)。

[重新申请](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocus.java#846)获批后还要成功通知客户端。蓝牙音乐没有恢复时，要继续核对 [HFP 断开与 A2DP 本地增益](caraudio-19-bluetooth-and-calls.md)。上述结论基于 `android17-release` 源码与测试断言，未执行通话或导航测试。

## 系列导航

[系列目录](README.md)

[上一篇：Core Audio 路由与音量方案](caraudio-07-core-audio-routing-and-volume.md)

[下一篇：压低音量与淡入淡出](caraudio-09-ducking-and-fading.md)
