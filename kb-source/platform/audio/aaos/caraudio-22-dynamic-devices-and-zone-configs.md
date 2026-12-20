---
title: AAOS 车载音频 22 · 动态设备与音区配置切换
type: platform-mechanism
status: unreviewed
publish: true
description: 对照手动请求回调和设备移除通知，核对配置可用性、选中状态和最终播放地址。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 22
series: CarAudio
source_verified: '2026-12-09'
tags:
- 设备热插拔
- 音区切换
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/22-dynamic-devices-and-zone-configs/
---

# AAOS 车载音频 22 · 动态设备与音区配置切换

后排蓝牙耳机断开后，应用收到了 `CONFIG_STATUS_AUTO_SWITCHED`。这时能否继续播放私密媒体，取决于接下来的实际输出。仅凭这条通知，无法确认默认配置已被选中，更无法判断公共扬声器是否会出声。

## 同一份配置的三个状态

[CarAudioZoneConfig](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioZoneConfig.java#498) 将可用、选中和默认分别写入配置信息。三个字段可以同时为真，也可能只变化其中一项。

| 字段 | 判断依据 | 后排耳机示例 |
|---|---|---|
| `active` | 逐个检查音量组，有组未激活就返回假 | 耳机接入后还要看其余组是否可用 |
| `selected` | 这份配置是否已被选中 | 设备接入不等于乘客选择该设备 |
| `default` | 这份配置是否承担默认配置角色 | 耳机断开时可能尝试回到车内扬声器配置 |

[设备回调](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioDeviceCallback.java#41) 把增删事件交给 CarAudioService。设备移除后，服务更新受影响的音区。若当前配置仍被选中但已经失活，才需要考虑自动切换。

![设备移除后的分支。普通配置变更通知与自动切换通知使用不同状态值。](images/caraudio-22-dynamic-devices-and-zone-configs-m01.svg)

## 自动通知为何不足以证明成功

[handleDevicesRemoved](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#4433) 跳过 `zonesToSkip` 指定的音区。对于其他受影响的音区，当前配置未选中或仍活动时，收集配置状态用于普通变更通知。如果已选配置失活，且跳过列表非空，方法也会跳过这次自动切换，避免递归。

在允许自动切换的分支中，服务依次执行以下操作。

1. 取当前音区的默认配置，调用 `handleSwitchZoneConfig(defaultConfig)`。
2. 不检查该调用的布尔返回值，重新读取默认配置与原配置的信息。
3. 将两份信息加入 `CONFIG_STATUS_AUTO_SWITCHED` 通知，交给 Handler 分发。

如果切换函数返回 `false`，后面的通知构造仍可能执行。收到通知后按音区和配置 ID 区分两条记录，比较各自的 `selected` 与 `active`，再核对当前策略的设备地址和[用户亲和性](caraudio-05-zones-users-and-occupants.md)。

## 手动请求有单独的执行结果

[switchZoneToConfig](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3495) 先验证权限、运行模式和配置。[请求校验](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3581) 还会检查目标是否存在、是否可用、有无用户以及[共享和镜像冲突](caraudio-21-media-sharing-and-mirroring.md)。同步校验抛出异常时，任务尚未投递。

![手动切换通过预检后异步执行。回调带有更新后的目标配置信息与实际执行结果。](images/caraudio-22-dynamic-devices-and-zone-configs-m02.svg)

[执行阶段](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3622) 若目标已是当前配置，直接返回真。排队期间用户离开或新增共享、镜像冲突时，执行可能返回假。进入变更分支后，服务切换配置，更新音频策略和用户音量组设置，再重新评估焦点。

若变更期间捕获异常，服务恢复原配置引用。新建策略非空且不同于当前路由策略时，还会异步注销新策略。此时仅能从代码确认这些恢复动作，设备端路由、音量及焦点仍需逐项核实。

## 快速拔插时怎样还原现场

按时间保留拔出前、收到自动通知、重新连接后和再次播放时的配置记录。每条记录附上音区、配置 ID、三个状态位和实际输出地址。

- 原配置失活，默认配置仍未选中。查切换返回路径、活动用户及冲突状态。
- 默认配置已选中，轨道仍指向旧设备。对齐[策略发布和建轨时刻](caraudio-06-dynamic-routing.md)，查旧轨道是否已经重选输出。
- 耳机重新可用，播放仍在扬声器。确认是否有切回耳机的请求，以及产品是否允许自动恢复。隐私验收要覆盖拔出到暂停之间的短暂外放。

`android17-release` 的 [设备移除单测](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#5682) 断言回调状态和原蓝牙配置失活，未断言默认设备已出声。本篇仅核对测试源码，未执行拔插或实车隐私测试。

## 系列导航

[系列目录](README.md)

[上一篇：媒体共享与音区镜像](caraudio-21-media-sharing-and-mirroring.md)

[下一篇：电源策略与服务恢复](caraudio-23-power-and-recovery.md)
