---
title: AAOS 车载音频 12 · 静音增益限制与激活音量
type: platform-mechanism
status: unreviewed
publish: true
description: 比较限幅期间用户调音和激活校正的结果，区分组内参考索引、对外读数与设备端增益。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 12
series: CarAudio
source_verified: '2026-12-09'
tags:
- 静音
- 增益
- 激活音量
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/12-muting-gain-and-activation/
---

# AAOS 车载音频 12 · 静音增益限制与激活音量

同一个音量组，两次都显示第 4 档。解除限制后，第一次回到第 5 档，第二次却留在第 4 档。区别在于限幅期间是谁修改了 `mCurrentGainIndex`。

## 参考值从 3 开始的两次操作

假设设备增益组允许索引 0 到 10，当前参考值为 3，限幅上界为 4，激活下界为 5。没有静音、阻断或衰减，两行从相同初始状态分别执行。

| 操作 | 之后的内部参考值 | 限幅时读数 | 解除限幅后读数 |
|---|---|---|---|
| 命中激活类型，低于下界，触发校正 | 5 | 4 | 5 |
| 用户主动请求第 5 档 | 4 | 4 | 4 |

[handleActivationVolume](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolumeGroup.java#553) 比较触发类型位掩码与配置，再以内部索引判断是否越界。第一行将参考值校正到 5，读数仍被限到 4。[用户设置入口](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolumeGroup.java#521) 则先把过大的请求裁到上界，第二行直接保存 4。

[对应单测](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarVolumeGroupUnitTest.java#644) 使用的起始值和上限分别比激活下界低两档和一档，断言解除限制后读数等于激活下界。表中 3、4、5 是代入这组关系的示例，第二行根据用户设置分支推演。

## 静音、阻断、限幅和衰减如何叠加

[读取组音量](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolumeGroup.java#485) 的判断有先后顺序。用户静音和 HAL 静音分别记录，任一生效都会让读数回到最小索引。未静音时，才继续比较阻断、超限和衰减。

![先检查静音，再按阻断、超限和衰减顺序取值。每次读取只返回第一个命中的结果。](images/caraudio-12-muting-gain-and-activation-m01.svg)

设参考索引保持为 8，最小索引为 0。下面是针对读取函数的状态组合，逐行增加条件，不代表一次 HAL 回调可以为不同原因携带不同索引。

| 当前叠加状态 | 返回值 | 命中的判断 |
|---|---|---|
| 无限制 | 8 | 原值 |
| 增加衰减，衰减索引 3 | 3 | 衰减 |
| 再加限幅，上界 6 | 6 | 8 超过 6，提前返回 |
| 再加阻断，阻断索引 2 | 2 | 阻断 |
| 再加用户静音 | 0 | 静音 |

阻断时用户调节会提前退出。未阻断时用户设值会重置已有衰减，必要时尝试解除用户静音。另一个容易误读的返回值是激活校正的 `false`。触发类型不符或原值已在区间内时没有修改。若已经越界，静音或阻断也能抑制通知，但内部索引仍会更新。

## HAL 回报如何影响组内设备

[CarAudioGainMonitor](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioGainMonitor.java#113) 按原因判断需要更新哪些状态。同一个原因可以命中多项判断。

| 原因示例 | 服务端动作 |
|---|---|
| `FORCED_MASTER_MUTE` | 阻断音量请求 |
| `TCU_MUTE`、`REMOTE_MUTE` | 阻断请求，启用组静音时还更新 HAL 静音状态 |
| `THERMAL_LIMITATION`、`SUSPEND_EXIT_VOL_LIMITATION` | 限制增益上界 |
| `ADAS_DUCKING`、`NAV_DUCKING` | 更新衰减 |
| `EXTERNAL_AMP_VOL_FEEDBACK` | 允许按反馈值与当前受限值的差异更新参考索引 |

![HAL 回调先更新限制状态，再计算同步用的索引，静音动作另行处理。](images/caraudio-12-muting-gain-and-activation-m02.svg)

[onAudioGainChanged](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolumeGroup.java#912) 更新限制后会算出受限索引，调用组实现进行同步，再应用完整静音状态。对[车载设备组](caraudio-07-core-audio-routing-and-volume.md)还要把传入索引换成毫贝，按地址检查实际下发。激活校正分支直接传入校正后的内部值，不能把表中的界面读数当作端口写入日志。

本篇按 `android17-release` 静态核查，未运行单测或测量功放输出。

## 系列导航

[系列目录](README.md)

[上一篇：音量组与音量键](caraudio-11-volume-groups-and-keys.md)

[下一篇：OEM 音频策略扩展](caraudio-13-oem-audio-policies.md)
