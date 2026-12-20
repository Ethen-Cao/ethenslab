---
title: AAOS 车载音频 23 · 电源策略与服务恢复
type: platform-mechanism
status: unreviewed
publish: true
description: 用电源政策、audioserver 状态和 AudioControl 监听注册三组证据定位唤醒后首播无声。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 23
series: CarAudio
source_verified: '2026-12-09'
tags:
- 电源管理
- 唤醒恢复
- audioserver
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/23-power-and-recovery/
---

# AAOS 车载音频 23 · 电源策略与服务恢复

后排屏幕已经亮起，播放器恢复进度，第一次播放却没有声音。重新打开应用可以恢复。这个现象同时改变了焦点请求、播放轨道和播放时刻，无法单独证明是哪一个环节失效。

## 先按事件区分恢复路径

| 最先观察到的事件 | 应检查的状态 | 不宜直接推断 |
|---|---|---|
| 休眠退出，未见音频进程死亡 | 累积电源政策中的 AUDIO 分量、乘员和设备是否变化 | 所有路由策略都已重建 |
| `audioserver` 退出后重新运行 | 设备连接、策略注册、音区分配和新轨道 | 收到 up 通知就能续播 |
| 仅 AudioControl HAL 死亡 | 新 Binder、焦点监听、增益及模块变化回调 | 原生播放线程一定已退出 |

[CarAudioPowerListener](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioPowerListener.java#45) 读取 `accumulatedPolicy` 中的 AUDIO 分量，仅在它与缓存不同的时候更新。只保存最后一条增量政策，可能漏掉仍然生效的音频限制。

[setAudioEnabled](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3826) 用许可状态的反值设置焦点限制，只有启用组静音时才同步设置组静音限制。未启用组静音时，这个方法没有直接设置主静音。唤醒放开政策后，还需要核对[用户静音和 HAL 限制](caraudio-12-muting-gain-and-activation.md)。

## audioserver 恢复后重新建立哪些对象

[AudioService.onAudioServerDied](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/core/java/com/android/server/audio/AudioService.java#2267) 在系统未就绪或 AudioFlinger 检查未通过时，延迟 500 ms 再投递检查。这个数字是一次重试间隔。检查通过后，框架还要恢复设备、蓝牙和通话等状态。

![车载服务收到 down 时选择性释放对象，up 时重新执行 release 和 init。初始化之后再核对用户与输出。](images/caraudio-23-power-and-recovery-m01.svg)

[CarAudioServerStateCallback](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioServerStateCallback.java#37) 在 down 时传入 `isAudioServerDown=true`。[释放方法](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#772) 仍然清理播放、设备、电源和乘员等回调，但跳过路由、音量、焦点和淡出策略的注销，也跳过控制 HAL 封装的最终释放。源码注释说明，服务器不可用时注销策略可能造成锁竞争。

收到 up 后，回调先调用 `release()` 再调用 `init()`。重新初始化会查询电源政策。若使用异步初始化，要分开记录 up 到达时刻和[初始化成功时刻](caraudio-02-startup-and-configuration.md)。恢复前的输出句柄即使和新值相同，也要用当前用户、设备地址、会话与轨道重新核对。

## 控制 HAL 和音频服务器同时退出

[AudioControlWrapper.binderDied](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/AudioControlWrapper.java#570) 尝试重新获取控制接口。上层 [audioControlDied](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#4226) 先查音频服务器是否运行，再在锁内检查 `mIsAudioServerDown`。任一检查表明服务器不可用，就提前返回。只有两项通过才重设焦点、增益和模块变化监听。

![控制 HAL 死亡后，车载服务根据音频服务器状态决定立即重设监听，还是留到服务器恢复时初始化。](images/caraudio-23-power-and-recovery-m02.svg)

因此，同一时间窗出现两条死亡记录，暂时看不到焦点监听重绑可能符合这段逻辑。若收到 up 并完成初始化，外部收音机仍不能申请焦点，再检查[新 HAL 实例的监听器](caraudio-14-audio-control-hal.md)。

## 怎样比较第一次和第二次播放

1. 保存操作前的用户、乘员、音区、设备、音量组和播放意图。确认乘客是否在休眠前主动暂停。
2. 对齐唤醒、AUDIO 放行、服务恢复和初始化完成的时刻。没有进程死亡证据时，先查政策与设备变化。
3. 对比两次的焦点结果、选中设备、建轨状态、首个正写入量和[线程消费](caraudio-15-playback-pipeline-and-audio-hal.md)。若第一次写入成功而线程未启动，继续查播放器恢复顺序。
4. 挂断后才出现无声，还要比对 [HFP 路由和 A2DP 增益](caraudio-19-bluetooth-and-calls.md)。后排换人或耳机断开时，单独验证是否允许转向公共扬声器。

`android17-release` 的 [两条服务死亡单测](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#2702) 分别检查正常重绑和音频服务器不可用时跳过三类注册。[用户分配恢复用例](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#3063) 检查音区及各区用户。这里只阅读了测试源码，未执行休眠、进程重启或实车首播验证。

## 系列导航

[系列目录](README.md)

[上一篇：动态设备与音区配置切换](caraudio-22-dynamic-devices-and-zone-configs.md)

[下一篇：系统集成与故障定位实战](caraudio-24-debugging-and-integration.md)
