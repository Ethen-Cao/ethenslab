---
title: AAOS 车载音频 13 · OEM 音频策略扩展
type: platform-mechanism
status: unreviewed
publish: true
description: 对照 OEM 焦点、音量和压低策略的可用性检查，定位远端异常、超时与空结果的不同影响。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 13
series: CarAudio
source_verified: '2026-12-09'
tags:
- OEM
- 音频策略
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/13-oem-audio-policies/
---

# AAOS 车载音频 13 · OEM 音频策略扩展

同一次导航申请，OEM 焦点服务还未就绪时，内置策略可能批准请求。等服务就绪后，如果远端评估抛出 `RemoteException`，申请反而可能失败。两种情况发生在不同的判断位置。

## 外部评估从哪里开始

[CarAudioFocus.isExternalFocusEnabled](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocus.java#641) 检查 OEM 服务是否启用、是否已就绪，以及焦点子服务是否存在。任何一项不满足，本次走[内置仲裁](caraudio-08-audio-focus.md)。

选中外部路径后，[请求对象](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocus.java#573)带上音区、当前焦点请求、已静音的音量组、持有者和失焦等待者。复查导航打断音乐时，应同时保留申请者和持有者的属性。只有导航的 usage，无法重现当时的并发关系。

![可用性检查先决定评估入口。进入外部评估后，空结果按失败处理。](images/caraudio-13-oem-audio-policies-m01.svg)

[焦点代理](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/oem/CarOemAudioFocusProxyService.java#89) 捕获远程异常或拿到空 Optional 时返回 [EMPTY_OEM_CAR_AUDIO_FOCUS_RESULTS](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/car-lib/src/android/car/oem/OemCarAudioFocusResult.java#214)。这个对象的请求结果是 `AUDIOFOCUS_REQUEST_FAILED`。这里没有再次调用内置矩阵。

## 同样的超时，影响范围不同

| 决策 | 远程异常时的返回 | 等待超时的处理 | 现场可能看到的现象 |
|---|---|---|---|
| 焦点 | 空焦点结果，申请失败 | [doBinderCallWithTimeoutCrash](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/oem/CarOemProxyServiceHelper.java#386) 进入 `crashCarService` | 车载服务进程退出，原客户端连接失效 |
| [音量调整](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/oem/CarOemAudioVolumeProxyService.java#60) | 空音量变化 | 普通限时调用返回同一默认值 | 该次按键没有改变目标组 |
| [设备压低](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/oem/CarOemAudioDuckingProxyService.java#52) | 空属性列表 | 普通限时调用返回空列表 | 本轮没有新压低对象，旧地址可能收到恢复请求 |

[焦点超时处理](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/oem/CarOemProxyServiceHelper.java#450) 尝试获取诊断信息，在已知 OEM 进程号时请求终止该进程，随后终止 Car 服务进程。等待线程被中断或任务抛执行异常时，帮助方法返回空 Optional。两种异常不能和超时合并统计。

![普通限时调用可以返回默认值，焦点严重超时则进入进程退出路径。](images/caraudio-13-oem-audio-policies-m02.svg)

[车载音量回调](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioPolicyVolumeCallback.java#83) 收到空对象或 `isVolumeChanged()` 为假时直接结束本次调整。压低服务返回的是属性，之后还要计算[共用地址和恢复集合](caraudio-09-ducking-and-fading.md)。空列表也可能是一次正常决策，必须结合代理错误日志判断。

## 代理耗时与策略耗时

同一请求保留四个时间点，代理开始等待、OEM 方法开始、OEM 方法结束、代理返回。使用可对齐的时钟，连同音区和请求标识一起保存。

- 第一段很长，先查代理线程池、Binder 排队和服务端线程可用性。
- OEM 方法本身很慢，检查是否持锁等待其他服务，尤其是同步回调仍在等待本次决策的调用方。
- OEM 已结束而代理仍未返回，检查返回传输、调度和是否已有超时记录。

[帮助类的 dump](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/oem/CarOemProxyServiceHelper.java#505) 可以对照进程号、线程池和两类超时参数。[普通超时单测](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/oem/CarOemProxyServiceHelperTest.java#85) 用 10 ms 等待和 1000 ms 模拟工作量验证默认返回值。这组数字属于测试输入。以上按 `android17-release` 静态核查，未在设备上触发超时或服务退出。

## 系列导航

[系列目录](README.md)

[上一篇：静音、增益限制与激活音量](caraudio-12-muting-gain-and-activation.md)

[下一篇：AudioControl HAL 的设计与应用](caraudio-14-audio-control-hal.md)
