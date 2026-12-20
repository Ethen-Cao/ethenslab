---
title: AAOS 车载音频 11 · 音量组与音量按键
type: platform-mechanism
status: unreviewed
publish: true
description: 用导航结束后的连续按键解释音量目标保留窗口，追踪音区、上下文、音量组和设备增益。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 11
series: CarAudio
source_verified: '2026-12-09'
tags:
- 音量组
- 方向盘按键
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/11-volume-groups-and-keys/
---

# AAOS 车载音频 11 · 音量组与音量按键

导航播报时，乘客按了一次音量加，选中了导航音量。播报刚结束，音乐仍在播放，乘客再按一次，变化的还是导航音量。车载内置策略会保留最近一次选中的声音类别。只要这次选择仍在有效期内，即使播放列表已经变化，也可能继续调原来的组。

## 第 3000 毫秒和第 3001 毫秒

[默认资源](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/res/values/config.xml#76) 将 `audioVolumeKeyEventTimeoutMs` 设为 3000 ms。实际值见 `CarAudioService` dump 中的 `Volume key event timeout ms`。下例假设导航与音乐分组，第一次按键已经选中导航，此后导航结束，只剩音乐可选。期间没有额外查询或重置。

| 操作序列 | 距上次保存的间隔 | 结果 |
|---|---|---|
| 0 ms 按一次，3000 ms 再按 | 3000 ms | 继续选导航，计时起点更新到 3000 ms |
| 延续上一行，3001 ms 再按 | 1 ms | 仍选导航，计时从 3001 ms 重新开始 |
| 另一次实验，0 ms 后一直等到 3001 ms 才按 | 3001 ms | 导航选择已过期，按当前输入重新选到音乐 |

[hasExpired](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioUtils.java#76) 的判定式是 `currentTimeMs - startTimeMs > timeoutMs`。[保存上下文](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolume.java#265) 读取 `uptimeMillis()`。计时起点是最近保存选择的时刻，不能用导航播报结束的时刻代替。

## 按键如何找到音量组

[内置音量调整](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioPolicyVolumeCallback.java#146) 通过 [CarVolumeInfoWrapper](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolumeInfoWrapper.java#38) 取得当前音区的建议 context，再把 context 映射为组号。如果得到无效组号，本次调整直接返回。[OEM 音量策略](caraudio-13-oem-audio-policies.md)可以使用不同的选择规则。

![内置调整先得到声音类别，再由音区配置确定组号。无有效组时不下发调整。](images/caraudio-11-volume-groups-and-keys-m01.svg)

[CarAudioService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3885) 提供当前音区的播放属性、通话状态、HAL 活跃属性和不可选属性。若按键允许控制动态设备，不可选属性列表为空，否则从当前配置提取动态设备相关属性。

[CarVolume](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolume.java#195) 先检查缓存的 context 是否有效且未超时。命中后立即保存并返回，跳过本轮优先级比较。需要重算时，[选择函数](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolume.java#217) 跳过不可选或没有优先级的 context，在剩余活跃项中选择优先级最高的一项。没有合适的活跃项时使用默认项。若默认项也不可选，按优先级列表查找下一项，全部不可选则返回无效值。

重算后[第 212 行](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolume.java#212)无条件保存返回的 context 和运行时间，即使这次选出的是无效值。下次查询时，[有效性检查](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolume.java#331)会先排除这个无效值，立即重算。

![导航停止只改变活跃输入。缓存仍有效时，本次查询会沿用导航并刷新计时。](images/caraudio-11-volume-groups-and-keys-m02.svg)

## 组号正确，为什么响度还没有变化

![车载音量组在构造时选择设备增益或核心音量实现。蓝线为控制调用，省略厂商硬件和音频样本。](../../../assets/legacy/aaos-audio-volume.png)

以一次按键为单位记录音区、活动配置、组号、旧索引和目标索引。组号只在其音区和配置下有意义。再根据[音量组实现](caraudio-07-core-audio-routing-and-volume.md)选择观测点。

| 实现 | 调整路径 | 目标正确但无明显变化时 |
|---|---|---|
| `CarAudioVolumeGroup` | 索引换成毫贝，按地址向设备端口设置增益 | 检查发声设备是否属于该组，以及各地址实际收到的值 |
| `CoreAudioVolumeGroup` | 解析框架组 ID，经 AudioManager 和 AudioService 设置索引 | 核对最近可听值、用户静音和阻断状态 |

两路都受[音量限制](caraudio-12-muting-gain-and-activation.md)影响。若导航和音乐本来就映射到同一组，仅靠界面上的组号不能分辨这次选择了哪个 context。

`android17-release` 的 [CarVolumeTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarVolumeTest.java#423) 先选中助手，模拟时钟推进到第 4 秒，清空活跃输入后断言回到默认属性对应的 context。上面的导航时间表按源码推演，未执行单测或实车按键测试。

## 系列导航

[系列目录](README.md)

[上一篇：音频焦点强制执行](caraudio-10-focus-enforcement.md)

[下一篇：静音、增益限制与激活音量](caraudio-12-muting-gain-and-activation.md)
