---
title: AAOS 车载音频 20 · 外部音源与 AudioPatch
type: platform-mechanism
status: unreviewed
publish: true
description: 对照收音机的焦点请求、硬件源启动和旧版 patch，解释主音区限制、端口匹配与释放日志的误判。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 20
series: CarAudio
source_verified: '2026-12-09'
tags:
- 外部音源
- AudioPatch
- HwAudioSource
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/20-external-audio-sources/
---

# AAOS 车载音频 20 · 外部音源与 AudioPatch

FM 已锁定频点，焦点也已获批，扬声器仍然无声。调谐器可以正常上报节目名，音频策略却找不到对应输入设备。把调谐状态、焦点结果和实际连接分开记录，才能区分这两种故障。

## 外部音源如何参与焦点仲裁

[HalAudioFocus.requestAudioFocus](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/HalAudioFocus.java#114) 接收播放元数据、音区和焦点类型。音区必须已登记。服务将元数据转成音频属性，用音区和属性包装对象查找已有请求。

![相同音区和属性已有请求时，直接向 AudioControl HAL 回报当前状态。](images/caraudio-20-external-audio-sources-m01.svg)

在这个入口看不到创建端口连接的操作。外部 DSP 承载收音机音频时，需要另查 DSP 中的信号路径和实际增益。多路音源在 DSP 内提前混到同一总线，后续仅按总线压低音量会同时影响各路声音。

## HwAudioSource 的正句柄能说明什么

[CarAudioManager](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/car-lib/src/android/car/media/CarAudioManager.java#806) 将旧的创建和释放 patch 接口标为弃用，建议改用 `HwAudioSource`。后者标有 `@SystemApi`，接入方需要具备相应系统接口访问条件。

[HwAudioSource.start()](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/HwAudioSource.java#141) 要求对象当前未播放，取输入设备端口的活动配置和播放属性，调用 `AudioSystem.startAudioSource`。沿原生策略追到 [startAudioSourceInternal](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/managerdefault/AudioPolicyManager.cpp#6424)，可以区分两类设备配置错误。

| 检查点 | 返回值 | FM 输入应核对的内容 |
|---|---|---|
| 端口角色不是 `SOURCE` 或类型不是 `DEVICE` | `INVALID_OPERATION` | 是否误传了输出设备或 mix 端口 |
| 根据设备类型和地址找不到可用输入 | `BAD_VALUE` | 对照当前在线列表中的类型和地址，确认设备重连后仍然有效 |

`BAD_VALUE` 还有其他来源，应结合失败位置定位。[isPlaying()](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/HwAudioSource.java#189) 只判断 `mNativeHandle > 0`。正句柄不能证明射频端有有效声音、连接指向正确座位或放大器已开启。切走硬件源时由持有该对象的一方调用 `stop()`，正句柄分支通知系统停止音源并将本地句柄清零。

## 存量产品的 CarAudioPatch

[旧接口](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#2690) 先检查 `Car.PERMISSION_CAR_CONTROL_AUDIO_SETTINGS`，再检查 [ro.android.car.audio.enableaudiopatch](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/SystemPropertiesWrapper.java#29)，属性缺省为 `false`。调用因权限不足而失败时还没检查产品开关。开关关闭会抛出 `IllegalStateException`，只影响此处的旧接口。

![旧接口用输入地址和 usage 选端口。目标固定在主音区，成功后返回带地址的 patch 句柄。](images/caraudio-20-external-audio-sources-m02.svg)

[createAudioPatchLocked](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#2720) 遍历输入设备并取首个地址相同的端口。未匹配时在 `requireNonNull` 处失败。匹配后按 usage 查主音区输出，将源增益以毫贝传给创建接口，随后以当前组音量设置主音区的对应组。

即使后排应用发起这次调用，参数里也没有后排音区。若需求是后排单独收听电台，验收时要核对实际目标地址和前排是否漏音，仅确认调谐成功或获得后排焦点不足以证明隔离。

### 为什么释放成功也有错误日志

调用方要保留创建返回的源地址、目标地址和句柄，退出时传回 `releaseAudioPatch`。本机 [releaseAudioPatchLocked](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#2754) 在底层返回真时先记录成功，随后仍会执行 `releaseAudioPatch found no match` 对应的错误日志。两条日志之间没有 `else` 或提前返回。

现场若只有错误日志，调试日志可能被过滤。按同一组地址和句柄对照释放前后的策略 patch 列表，再查底层返回值。反复调用释放会改变现场，无法还原第一次调用的结果。

`android17-release` 中的 [CarAudioServiceUnitTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#1464) 覆盖开关禁用异常和模拟端口下的创建结果，后者检查地址与句柄。这里只读了测试源码，未验证实际音频连接、增益或释放时序。

## 系列导航

[系列目录](README.md)

[上一篇：蓝牙音乐与通话](caraudio-19-bluetooth-and-calls.md)

[下一篇：媒体共享与音区镜像](caraudio-21-media-sharing-and-mirroring.md)
