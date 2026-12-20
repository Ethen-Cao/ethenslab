---
title: AAOS 车载音频 07 · 核心音频路由与音量管理
type: platform-mechanism
status: unreviewed
publish: true
description: 从运行时开关判断谁负责路由和音量，核对组索引、设备增益及被阻断时的回调。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 7
series: CarAudio
source_verified: '2026-12-09'
tags:
- Core Audio
- CAP
- 音量组
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/07-core-audio-routing-and-volume/
---

# AAOS 车载音频 07 · 核心音频路由与音量管理

音量界面显示第 8 档，在 `AudioManager.setVolumeGroupVolumeIndex` 上却没抓到调用。先确认组的实现类型。如果是车载设备组，写入目标是各设备端口。如果是核心组，最近可听索引已经等于 8 时也可能省掉这次写入。

## 路由与音量的开关分开看

[CarAudioService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#467) 从资源取得动态路由、核心路由与核心音量的初值。[更新音区模型](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#2125)时又会读取配置助手返回的核心路由和音量选项。比对镜像差异时应保存实际加载的配置，并核对服务 dump 里的 `Rely on core audio for routing?` 与 `Rely on core audio for volume?`。

下表用于定位已通过配置校验的音区。核心路由关闭的两行假设动态路由开启。两种路由都关闭时进入[传统模式](caraudio-02-startup-and-configuration.md)，不能直接按下表推断已建立音区组。

| 核心路由 | 核心音量 | 选路核查点 | 音量核查点 |
|---|---|---|---|
| 关 | 关 | 动态 mix、设备地址 | 逐设备增益 |
| 关 | 开 | 动态 mix、设备地址 | 框架组索引 |
| 开 | 关 | 产品策略和音区 | 逐设备增益 |
| 开 | 开 | 产品策略和音区 | 框架组索引 |

[CarVolumeGroupFactory](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolumeGroupFactory.java#64) 要求已经登记 context 对应的设备，再用 `useCoreAudioVolume` 选择实现类。仅凭核心路由开关，无法推断组的实现。

![同一个目标索引进入两类音量组后，分别落到框架组 ID 或设备地址上。](images/caraudio-07-core-audio-routing-and-volume-m01.svg)

## 第 8 档对应哪个值

[CarAudioVolumeGroup](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioVolumeGroup.java#82) 使用 `最小增益 + 索引 × 步长`。假设最小增益为 −3200 mB，步长为 100 mB，索引 8 对应 −2400 mB，即 −24 dB。组内两个地址都要检查，任一端口的写入结果都不能代表另一个。

[CoreAudioVolumeGroup](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CoreAudioVolumeGroup.java#72) 按组名选代表属性，再结合音区取得框架组 ID `mAmId`，从框架查询上下限与最近可听索引。日志中应同时保存车载音区、配置、车载组号和 `mAmId`。套用设备组的线性换算，算不出框架组实际的音量曲线。

## 写入前的三个判断

用户主动设定音量时，[公共入口](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolumeGroup.java#521) 校验范围，遇到阻断直接返回。超过限幅上界时将目标压到上界，存在衰减时重置衰减。若用户已静音，还会尝试解除静音。假设请求 8、上限 6，传入后续分支的索引就是 6。

[核心组单参数重载](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CoreAudioVolumeGroup.java#128) 还会检查以下条件。

| 进入该重载时的状态 | 本次动作 |
|---|---|
| 组被阻断 | 跳过该重载的框架写入与父类存储 |
| 未阻断，目标与最近可听索引相同 | 跳过重复的框架写入，仍调用父类存储 |
| 未阻断，索引不同，用户仍静音 | 该路径禁止改变静音状态，跳过框架写入，仍调用父类存储 |
| 未阻断，索引不同，用户未静音 | 向 `mAmId` 写入目标索引，再调用父类存储 |

![单参数重载在未阻断时调用父类按用户保存索引，框架写入还取决于最近可听值和用户静音。](images/caraudio-07-core-audio-routing-and-volume-m02.svg)

[解除静音](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CoreAudioVolumeGroup.java#172)有单独的同步分支。条件允许时，可以先以 `canChangeMuteState=true` 补写受限索引，再执行 `ADJUST_UNMUTE`。因此，“用户按键前已静音”不足以判断此次操作是否调用过框架。

## 框架回调也可能被拒绝

[onAudioVolumeGroupChanged](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CoreAudioVolumeGroup.java#199) 在阻断期间发现框架组已取消静音，会尝试重新静音，返回零事件标志。[对应单测](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CoreAudioVolumeGroupTest.java#677) 同时检查组维持静音、事件为零、可读索引为最小值。排查界面没有收到变化事件时，应同时保存 HAL 阻断原因和框架静音状态。

以上按 `android17-release` 静态核查，未运行单测。按键选择哪个组见[音量键分发](caraudio-11-volume-groups-and-keys.md)，多个限制叠加后的读数见[静音与增益](caraudio-12-muting-gain-and-activation.md)。

## 系列导航

[系列目录](README.md)

[上一篇：动态音频路由](caraudio-06-dynamic-routing.md)

[下一篇：音频焦点仲裁](caraudio-08-audio-focus.md)
