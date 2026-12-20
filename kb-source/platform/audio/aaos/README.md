---
title: AAOS 车载音频机制与集成导读
type: topic-guide
status: unreviewed
publish: true
description: 按应用开发、系统集成和故障定位查找 24 篇 AAOS 音频文章、6 张架构图和对应的 AOSP 测试。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: -1
series: CarAudio
source_verified: '2026-12-09'
tags:
- 车载音频
- CarAudioService
- 系列导读
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/
attachments:
- ../../../assets/android-automotive-os-dev/caraudio/models/aaos-audio-overview.diagram.json
- ../../../assets/android-automotive-os-dev/caraudio/models/aaos-audio-routing.diagram.json
- ../../../assets/android-automotive-os-dev/caraudio/models/aaos-audio-volume.diagram.json
- ../../../assets/android-automotive-os-dev/caraudio/models/aaos-audio-hal-contracts.diagram.json
- ../../../assets/android-automotive-os-dev/caraudio/models/aaos-audio-playback.diagram.json
- ../../../assets/android-automotive-os-dev/caraudio/models/aaos-audio-capture.diagram.json
---

# AAOS 车载音频机制与集成导读

后排音乐跑到前排时，先按用户和乘员位置查音区，再把应用 UID、策略返回的输出和实际设备地址对齐。通话结束后音乐没有恢复，则从 HFP 路由释放和焦点变化查起。两类问题都可能表现为播放器仍有进度。

## 现场排查

| 现象 | 首个观测点 | 后续证据 |
|---|---|---|
| 后排媒体错区 | [用户、乘员和音区](caraudio-05-zones-users-and-occupants.md) | [设备亲和性](caraudio-06-dynamic-routing.md) → [活动配置](caraudio-22-dynamic-devices-and-zone-configs.md) → [输出与轨道](caraudio-15-playback-pipeline-and-audio-hal.md) → [现场快照](caraudio-24-debugging-and-integration.md) |
| 挂断后音乐无声 | [SCO 断开与 A2DP 增益](caraudio-19-bluetooth-and-calls.md) | [焦点恢复](caraudio-08-audio-focus.md) → [服务和电源状态](caraudio-23-power-and-recovery.md) |
| 识别结果为空 | [录音静音和有效样本](caraudio-17-capture-and-privacy.md) | [唤醒验证与采集会话](caraudio-18-voice-and-hotword.md) → [现场时间线](caraudio-24-debugging-and-integration.md) |
| 音量键调错对象 | [最近一次选中的组](caraudio-11-volume-groups-and-keys.md) | [增益写入路径](caraudio-07-core-audio-routing-and-volume.md) → [限幅和静音](caraudio-12-muting-gain-and-activation.md) |
| 修改配置未生效 | [运行时配置来源](caraudio-02-startup-and-configuration.md) | [HAL 版本和开关](caraudio-14-audio-control-hal.md) → [产品策略映射](caraudio-04-audio-attributes-and-contexts.md) |

## 应用开发与系统集成

### 服务、应用契约与多用户选路

| 文章 | 工程问题 |
|---|---|
| [01 总体架构与音频职责边界](caraudio-01-architecture.md) | 服务已注册，第一条轨道为何仍可能失败？ |
| [02 启动流程与配置生效机制](caraudio-02-startup-and-configuration.md) | HAL 加载和模型校验在哪一步还能回退到 XML？ |
| [03 应用播放契约与焦点状态管理](caraudio-03-application-contracts.md) | 同样返回 FAILED，失败发生在哪一层？ |
| [04 音频属性与车载上下文模型](caraudio-04-audio-attributes-and-contexts.md) | 导航语音为何被归入音乐？ |
| [05 音区与多用户乘员映射](caraudio-05-zones-users-and-occupants.md) | UID 切区失败后旧映射还在吗？ |
| [06 动态路由与音频策略注册](caraudio-06-dynamic-routing.md) | 改变用户绑定后，同一媒体请求为何选中不同端口？ |
| [07 核心音频路由与音量管理](caraudio-07-core-audio-routing-and-volume.md) | 端口增益与框架组索引分别在哪里写入？ |

### 焦点、音量与厂商控制

| 文章 | 工程问题 |
|---|---|
| [08 车载音频焦点仲裁](caraudio-08-audio-focus.md) | 音乐与导航互换申请顺序后谁会失焦？ |
| [09 Ducking 与淡入淡出](caraudio-09-ducking-and-fading.md) | 为什么共用总线会从压低集合中剔除？ |
| [10 音频焦点强制执行](caraudio-10-focus-enforcement.md) | 同一 UID 下什么标签差异会导致静默？ |
| [11 音量组与音量按键](caraudio-11-volume-groups-and-keys.md) | 第 3000 毫秒再次按键会调哪一组？ |
| [12 静音增益限制与激活音量](caraudio-12-muting-gain-and-activation.md) | 显示同为第 4 档，限幅解除后为何不同？ |
| [13 OEM 音频策略扩展](caraudio-13-oem-audio-policies.md) | 服务未就绪、远程异常和超时各走哪条路径？ |
| [14 AudioControl HAL 的车载控制契约](caraudio-14-audio-control-hal.md) | 收到静音请求后还要检查哪些硬件动作？ |

### 播放、采集与外部音源

| 文章 | 工程问题 |
|---|---|
| [15 播放管线与 Audio HAL](caraudio-15-playback-pipeline-and-audio-hal.md) | 写入 480 个 short 对应多少帧？ |
| [16 音频性能路径与音效](caraudio-16-performance-and-effects.md) | FAST 请求在哪一步被移除？ |
| [17 录音链路与麦克风隐私](caraudio-17-capture-and-privacy.md) | 为什么录到完整帧仍可能全是零？ |
| [18 语音交互与唤醒音频](caraudio-18-voice-and-hotword.md) | 3 秒预算和 4 秒监视任务分别管什么？ |
| [19 蓝牙音乐与通话](caraudio-19-bluetooth-and-calls.md) | 谁打开 SCO，挂断后谁恢复媒体增益？ |
| [20 外部音源与 AudioPatch](caraudio-20-external-audio-sources.md) | 为何释放成功也可能打印错误日志？ |

### 跨区协作与恢复

| 文章 | 工程问题 |
|---|---|
| [21 媒体共享与音区镜像](caraudio-21-media-sharing-and-mirroring.md) | 共享撤销失败时焦点留在哪一区？ |
| [22 动态设备与音区配置切换](caraudio-22-dynamic-devices-and-zone-configs.md) | 自动切换通知能否证明耳机已回退？ |
| [23 电源策略与服务恢复](caraudio-23-power-and-recovery.md) | 唤醒、音频进程重启与控制接口死亡如何区分？ |
| [24 系统集成与故障定位实战](caraudio-24-debugging-and-integration.md) | 五类故障在重试前要保存哪些状态？ |

## 架构图与可编辑模型

架构图按进程和接口划分。播放与录音图用绿色标出样本路径，蓝色表示控制调用。图中的进程名以所引 AOSP 实现为准。手机上可点开原图放大。

| 视图 | 架构图 | 源模型 |
|---|---|---|
| 总体架构 | [查看架构图](../../../assets/legacy/aaos-audio-overview.png) | [下载模型](../../../assets/android-automotive-os-dev/caraudio/models/aaos-audio-overview.diagram.json) |
| 动态路由 | [查看架构图](../../../assets/legacy/aaos-audio-routing.png) | [下载模型](../../../assets/android-automotive-os-dev/caraudio/models/aaos-audio-routing.diagram.json) |
| 音量路径 | [查看架构图](../../../assets/legacy/aaos-audio-volume.png) | [下载模型](../../../assets/android-automotive-os-dev/caraudio/models/aaos-audio-volume.diagram.json) |
| 两类 HAL 契约 | [查看架构图](../../../assets/legacy/aaos-audio-hal-contracts.png) | [下载模型](../../../assets/android-automotive-os-dev/caraudio/models/aaos-audio-hal-contracts.diagram.json) |
| 播放数据路径 | [查看架构图](../../../assets/legacy/aaos-audio-playback.png) | [下载模型](../../../assets/android-automotive-os-dev/caraudio/models/aaos-audio-playback.diagram.json) |
| 录音与静音控制 | [查看架构图](../../../assets/legacy/aaos-audio-capture.png) | [下载模型](../../../assets/android-automotive-os-dev/caraudio/models/aaos-audio-capture.diagram.json) |

## 源码基线

本轮源码基线为 `android17-release`，清单仓库提交为 `ad156f32caaa`。正文源码链接按项目固定到提交。产品行为还取决于资源覆盖、功能标志和厂商实现。

| AOSP 仓库 | 本轮提交 | 核查入口 |
|---|---|---|
| `packages/services/Car` | [9f04df65daa8](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76) | `service/src/com/android/car/audio` 与 `oem`，音区和策略 |
| `frameworks/base` | [94b4c163b7df](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d) | `media/java/android/media`、`services/core` 和 `services/voiceinteraction` |
| `frameworks/av` | [475269ec44ac](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8) | `media/libaudioclient`、`media/libaudiohal`、`services/audioflinger` 与 `services/audiopolicy` |
| `hardware/interfaces` | [0162af698935](https://android.googlesource.com/platform/hardware/interfaces/+/0162af698935100a590b7359581ac8b1b80693e5) | `automotive/audiocontrol/aidl` 和 `audio/aidl` |
| `packages/modules/Bluetooth` | [c77db469de80](https://android.googlesource.com/platform/packages/modules/Bluetooth/+/c77db469de80f86660bc053bec4dee0c5d4b947c) | `android/app` 下的 A2DP Sink 与 HFP Client |
| `system/media` | [440eb272fd3d](https://android.googlesource.com/platform/system/media/+/440eb272fd3da0ca7bdae932e61e7fd9be1fd324) | 音频类型与样本格式 |
| `device/generic/car` | [f7883270a86b](https://android.googlesource.com/platform/device/generic/car/+/f7883270a86b40fb7c3f11f2f755af4a43d0beef) | 模拟器配置和资源覆盖 |
| `build/release` | [c85f4aebe467](https://android.googlesource.com/platform/build/release/+/c85f4aebe46714235599a9bd6430a0fe30c6e8d5) | 功能开关和发布配置 |
| `cts` | [3d1bf2a7eb2b](https://android.googlesource.com/platform/cts/+/3d1bf2a7eb2b7aaa4636c854ef481f256c40c2dd) | 媒体音频、语音交互兼容性用例 |

### 原版记录

下表沿用原版 `android-16.0.0_r4` 的七个提交记录。本轮本地仓库未能解析这些历史提交，未做两版行为对比。

| 项目 | 标签 | 原版记录的 HEAD |
|---|---|---|
| `frameworks/base` | [`android-16.0.0_r4`](https://android.googlesource.com/platform/frameworks/base/+/android-16.0.0_r4) | `45034f0663f960d9ee5fb0a101a4732b71f6e2f4` |
| `frameworks/av` | [`android-16.0.0_r4`](https://android.googlesource.com/platform/frameworks/av/+/android-16.0.0_r4) | `22fd1c5d895e45a49df5582a4b345d8e3b75e46b` |
| `packages/services/Car` | [`android-16.0.0_r4`](https://android.googlesource.com/platform/packages/services/Car/+/android-16.0.0_r4) | `b8fe0e1e8ffd792d9601d53d70ccf47d6edf4906` |
| `hardware/interfaces` | [`android-16.0.0_r4`](https://android.googlesource.com/platform/hardware/interfaces/+/android-16.0.0_r4) | `aa229558cbf04bc997ed27465c5e7ad497123d1b` |
| `packages/modules/Bluetooth` | [`android-16.0.0_r4`](https://android.googlesource.com/platform/packages/modules/Bluetooth/+/android-16.0.0_r4) | `5323f31677c7dfa04de2e6e9fce1012ef4edaff2` |
| `device/generic/car` | [`android-16.0.0_r4`](https://android.googlesource.com/platform/device/generic/car/+/android-16.0.0_r4) | `586533a2e8b95824b2b50055d895dbb4e384832a` |
| `build/release` | [`android-16.0.0_r4`](https://android.googlesource.com/platform/build/release/+/android-16.0.0_r4) | `0998133091794b56253fd6bd5c33ed0e0e5bd9de` |

## 可核对的测试断言

本轮只阅读源码和断言，未运行以下测试。设备上的出声位置、响应时延和隐私行为还需要对应的实测记录。

| 文章 | 测试入口 | 观察结果 |
|---|---|---|
| 01 | [CarAudioServiceUnitTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#1165) | 服务器停止时初始化等待与设备回调状态 |
| 03 | [CarAudioFocusUnitTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioFocusUnitTest.java#884) | 撤销延迟申请后不再获焦 |
| 05 | [CarAudioServiceUnitTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#1619) | 乘员映射与显式切区冲突 |
| 06 | [audiopolicymanager_tests](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/tests/audiopolicymanager_tests.cpp#3653) | 用户绑定变化后的设备端口 |
| 08 | [FocusInteractionTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/FocusInteractionTest.java#199) | 通话中拒绝导航的设置 |
| 09 | [FadeOutManagerTest](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/tests/audio/src/com/android/server/audio/FadeOutManagerTest.java#85) | 语音及暂停标志对淡出的影响 |
| 10 | [CarAudioFocusEnforcementUnitTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioFocusEnforcementUnitTest.java#428) | 不一致标签与空标签的差异 |
| 11 | [CarVolumeTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarVolumeTest.java#423) | 超时后回到默认上下文 |
| 12 | [CarVolumeGroupUnitTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarVolumeGroupUnitTest.java#644) | 解除限制后回到激活下界 |
| 13 | [CarOemProxyServiceHelperTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/oem/CarOemProxyServiceHelperTest.java#85) | 普通超时的默认返回值 |
| 14 | [AudioControlWrapperTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/AudioControlWrapperTest.java#1026) | 配置开关或版本不足时的默认值 |
| 15 | [AudioTrackTest](https://android.googlesource.com/platform/cts/+/3d1bf2a7eb2b7aaa4636c854ef481f256c40c2dd/tests/tests/media/audio/src/android/media/audio/cts/AudioTrackTest.java#1499) | 未开始播放时的写入返回值 |
| 16 | [AudioTrackLatencyTest](https://android.googlesource.com/platform/cts/+/3d1bf2a7eb2b7aaa4636c854ef481f256c40c2dd/tests/tests/media/audio/src/android/media/audio/cts/AudioTrackLatencyTest.java#429) | 缓冲调整前后的欠载 |
| 17 | [AudioRecordTest](https://android.googlesource.com/platform/cts/+/3d1bf2a7eb2b7aaa4636c854ef481f256c40c2dd/tests/tests/media/audio/src/android/media/audio/cts/AudioRecordTest.java#1007) | 活动录音配置的生命周期 |
| 18 | [HotwordDetectionServiceBasicTest](https://android.googlesource.com/platform/cts/+/3d1bf2a7eb2b7aaa4636c854ef481f256c40c2dd/tests/tests/voiceinteraction/src/android/voiceinteraction/cts/HotwordDetectionServiceBasicTest.java#575) | DSP 验证超时错误码 |
| 19 | [A2dpSinkStreamHandlerTest](https://android.googlesource.com/platform/packages/modules/Bluetooth/+/c77db469de80f86660bc053bec4dee0c5d4b947c/android/app/tests/unit/src/com/android/bluetooth/a2dpsink/A2dpSinkStreamHandlerTest.java#254) | 暂时失焦和压低的本地增益 |
| 20 | [CarAudioServiceUnitTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#1464) | 旧接口的开关与端口 |
| 21 | [CarAudioServiceUnitTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#4980) | 批准共享后拒绝冲突镜像 |
| 22 | [CarAudioServiceUnitTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#5682) | 移除设备时的配置通知 |
| 23 | [CarAudioServiceUnitTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#2702) | 控制服务重绑与服务器不可用时的差异 |
