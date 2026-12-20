---
title: AAOS 车载音频 01 · 总体架构与音频职责边界
type: platform-mechanism
status: unreviewed
publish: true
description: 从 car_service 注册到首条播放轨道，区分车载策略、框架服务、原生音频进程和两类 HAL 的职责。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 1
series: CarAudio
source_verified: '2026-12-09'
tags:
- CarAudioService
- 音频架构
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/01-architecture/
---

# AAOS 车载音频 01 · 总体架构与音频职责边界

车机冷启动后，应用已经拿到车载音频服务，第一首音乐却建轨失败。`CarAudioService` 有一条启动分支专门处理这种时间差。检测到 `audioserver` 未运行时，它保留服务器状态回调，将 `mInitSuccess` 写为真，随后直接返回。音区和路由策略还要等服务恢复。

## 三个就绪信号

| 观测点 | 已经完成的动作 | 仍需核对 |
|---|---|---|
| 服务管理器中出现 `car_service` | 车载总服务已注册 | 音频功能是否启用，子服务能否取得 |
| `getCarService(Car.AUDIO_SERVICE)` 返回 Binder | 音频服务查询已通过相应检查 | 初始化是否处于等待音频服务器恢复的分支 |
| `AudioFlinger::createTrack` 返回有效轨道 | 策略选出可用输出，服务端已建轨 | 是否启动并交付样本，目标设备增益是否可用 |

系统启动入口 [CarService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service-builtin/src/com/android/car/CarService.java#24) 继承 `ServiceProxy`。[CarServiceImpl.onCreate](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/CarServiceImpl.java#54) 构建并初始化 `ICarImpl`，再将它发布为 `car_service`。音频、座椅等业务通过这个总入口查询。

[ICarImpl.getCarService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/ICarImpl.java#656) 先查功能开关。请求音频服务时传入 10 秒等待上限。功能禁用、等待未就绪或线程中断都可能返回空值。这里的 10 秒是一次服务查询的等待参数，不能当作从开机到能听见第一声的时间保证。

[initCarAudioService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#599) 的提前返回有对应单测。[init_withAudioServerDown_asyncInit](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#1165) 同时检查等待成功、音频服务器状态回调已注册、设备回调尚未注册。三条断言放在一起，恰好解释了为什么拿到服务后还要检查[音区配置](caraudio-02-startup-and-configuration.md)和[服务器恢复](caraudio-23-power-and-recovery.md)。

## 一次播放涉及哪些进程

![播放控制关系。图中省略 PCM 和中间适配器，底部两个 AIDL 接口的实际宿主由产品决定。](../../../assets/legacy/aaos-audio-overview.png)

| 进程或接口 | 保存或操作的对象 | 后排媒体无声时可核查的状态 |
|---|---|---|
| 应用进程 | `AudioManager`、`AudioTrack` 客户端 | UID、用途、会话、写入返回值 |
| `com.android.car` | `CarAudioService`、分区焦点、音量组 | [用户对应的音区](caraudio-05-zones-users-and-occupants.md)、设备地址、组限制 |
| `system_server` | `AudioService`、`MediaFocusControl`、策略代理 | 焦点请求来源、外部策略回调、mix 注册结果 |
| `audioserver` | `AudioPolicyService`、`AudioPolicyManager`、`AudioFlinger` | 输出句柄、设备端口、线程与轨道状态 |
| Audio HAL 的 `IModule` | 音频端口、patch、输入输出流 | 输出流是否可用，数据队列是否持续传输 |
| 车载 `IAudioControl` | 外部声音焦点、设备压低或静音等控制 | [音区和地址是否送达对应实现](caraudio-14-audio-control-hal.md) |

[main_audioserver.cpp](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/media/audioserver/main_audioserver.cpp#76) 在同一个原生进程中创建 AudioFlinger 和 AudioPolicyService，分别发布服务。AudioFlinger 向 AudioPolicyService 查询输出时，两端都在 `audioserver`。选路只传控制参数，策略服务不经手 PCM。

## 焦点申请和失焦通知

假设后排音乐已经在播放，导航申请短暂焦点。启用车载外部焦点策略时，框架把请求转给 [CarZonesAudioFocus](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarZonesAudioFocus.java#238)，由目标音区的 [CarAudioFocus](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocus.java#754) 评估，再调用 `setFocusRequestResult` 把结果交回框架。

![外部策略收到请求回调后，通过 AudioManager 提交结果。申请方等待仲裁结果，原持有者可能另外收到焦点变化。](images/caraudio-01-architecture-m01.svg)

[AudioManager](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/AudioManager.java#5095) 对外部策略等待状态另行处理。调用方要检查获批、失败或延迟。`LOSS_TRANSIENT` 是已有持有者可能收到的事件，不能当作申请失败的返回值。导航和音乐能否同时播放，还取决于[当前音区的仲裁条件](caraudio-08-audio-focus.md)。

## 选路和送数

[动态路由策略](caraudio-06-dynamic-routing.md) 已经注册时，后排音乐创建轨道仍需执行一次输出选择。[AudioFlinger](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audioflinger/AudioFlinger.cpp#1092) 通过 `AudioSystem` 按属性查询输出，句柄无效即终止。取得输出后，还要找到对应的播放线程。

![普通混音路径的两次交付。应用写轨道共享缓冲，混音线程将输出样本送给 Audio HAL。](images/caraudio-01-architecture-m02.svg)

应用持续写入时，PCM 不需要绕经车载服务。后排总线已经选对但没有声音，继续查[轨道是否被消费](caraudio-15-playback-pipeline-and-audio-hal.md)和[设备是否受限](caraudio-12-muting-gain-and-activation.md)。如果故障只发生在开机后第一次播放，保留服务器状态变化、设备回调注册和建轨返回的时间，避免重试成功覆盖首次失败的现场。

以上基于 `android17-release` 的框架实现与测试源码，未执行单测或测量车型启动时延。

## 系列导航

[系列目录](README.md)

[下一篇：启动流程与配置体系](caraudio-02-startup-and-configuration.md)
