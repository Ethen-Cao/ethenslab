---
title: AAOS 车载音频 14 · AudioControl HAL 的车载控制契约
type: platform-mechanism
status: unreviewed
publish: true
description: 按 AIDL 版本核对 AudioControl 的控制能力、音区配置来源和回调恢复，区分控制请求与实际硬件动作。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 14
series: CarAudio
source_verified: '2026-12-09'
tags:
- AudioControl HAL
- 设备控制
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/14-audio-control-hal/
---

# AAOS 车载音频 14 · AudioControl HAL 的车载控制契约

车机日志打印了 `Devices to mute` 和正确的总线地址，扬声器却没有静音。AOSP 的 [AudioControl 示例实现](https://android.googlesource.com/platform/hardware/interfaces/+/0162af698935100a590b7359581ac8b1b80693e5/automotive/audiocontrol/aidl/default/AudioControl.cpp#265) 就能产生这样的日志。压低和静音方法逐项打印音区、目标地址和恢复地址，随后返回成功，代码里没有控制功放的动作。

## 两个 HAL 的接口边界

![左侧是 AudioControl 的焦点回调，右侧是 Audio HAL 打开播放流与传输 PCM。进程名取自 AOSP 示例。](../../../assets/legacy/aaos-audio-hal-contracts.png)

[IAudioControl](https://android.googlesource.com/platform/hardware/interfaces/+/0162af698935100a590b7359581ac8b1b80693e5/automotive/audiocontrol/aidl/android/hardware/automotive/audiocontrol/IAudioControl.aidl#96) 的 `onDevicesToDuckChange`、`onDevicesToMuteChange` 和 `registerFocusListener` 都是 `oneway`。调用方无法从一次异步提交得知下游何时完成。普通播放通过 [IModule.openOutputStream](https://android.googlesource.com/platform/hardware/interfaces/+/0162af698935100a590b7359581ac8b1b80693e5/audio/aidl/android/hardware/audio/core/IModule.aidl#492) 打开输出流，样本经[数据队列](caraudio-15-playback-pipeline-and-audio-hal.md)传输。

| 需求 | 传递的对象 | 验收时补看的证据 |
|---|---|---|
| 导航时降低音乐 | 音区、待压低与恢复的设备地址 | [地址是否共用](caraudio-09-ducking-and-fading.md)，DSP 实际施加的衰减与释放时刻 |
| 乘客静音 | 应静音与解除静音的地址 | 功放通道、静音原因和对应座位声压 |
| 硬件限幅反馈 | 增益回调中的原因、设备和索引 | [组内参考值及受限值](caraudio-12-muting-gain-and-activation.md) |
| 左右、前后平衡 | `setBalanceTowardRight`、`setFadeTowardFront` 的位置参数 | 各通道的相对电平。这里的前后平衡与播放器随时间淡出是两个动作 |

## 接口版本和功能开关

本机 `android17-release` 的 [AudioControlWrapper.supportsFeature](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/AudioControlWrapper.java#152) 对 AIDL 能力逐项判定。表中条件仅表示该封装允许使用接口，产品仍需启用相应策略和回调。

| 能力 | 判断条件 |
|---|---|
| 基础焦点、设备压低、组静音 | 该方法直接返回真 |
| 带元数据的焦点、增益回调 | 接口版本高于 1 |
| 音频模块变化回调 | 接口版本高于 2 |
| 查询音频设备配置 | `audioControlHalConfiguration` 开启，接口版本高于 4 |

需要读取接口版本的分支遇到远程异常会返回假。两台车即使都是 V5，也可能同时支持静音通知，只有一台启用了 HAL 配置查询。

## 外部音源请求焦点

[FocusListenerWrapper](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/AudioControlWrapper.java#628) 转交外部音源的请求。[HalAudioFocus](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/HalAudioFocus.java#114) 按音区和属性查已有记录。已有请求时回报当前状态，缺少记录才发起新的评估。

![元数据焦点请求由 HAL 发起，焦点状态由车载服务回送。此过程不建立收音机音频连接。](images/caraudio-14-audio-control-hal-m01.svg)

收音机已经获焦却没有声音，还要核对[硬件源与端口连接](caraudio-20-external-audio-sources.md)。若事件中途消失，查 HAL 是否重启以及新实例是否持有有效监听器。

## 默认路由配置和 XML 回退

[封装方法](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/AudioControlWrapper.java#493) 在配置能力不足、远端异常或不支持操作时返回带有 `DEFAULT_AUDIO_ROUTING` 的默认配置对象。[AudioControlWrapperTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/AudioControlWrapperTest.java#1026) 分别模拟 V5 关闭开关和 V3 开启开关，两例均检查默认路由值。

[车载服务加载音区](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#2179) 有自己的判断。入口条件不满足时可以直接跳过 HAL 加载，得到空音区或捕获加载异常时也返回空值。只有没得到 HAL 模型且存在文件路径，才尝试[读取 XML](caraudio-02-startup-and-configuration.md)。看到默认枚举值，仍不能断定 XML 已解析成功。

## HAL 重启之后

[binderDied](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/AudioControlWrapper.java#570) 清除焦点监听、增益及模块回调注册标志，重新取得接口并绑定死亡监听。[audioControlDied](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#4226) 在音频服务器可用时重新处理三类注册。若 `audioserver` 也已停止，则留到[音频服务恢复](caraudio-23-power-and-recovery.md)处理。

以上仅核对 AIDL、框架代码与单测断言。未运行测试。厂商进程部署、回调时延和设备增益需要在目标平台验证。

## 系列导航

[系列目录](README.md)

[上一篇：OEM 音频策略扩展](caraudio-13-oem-audio-policies.md)

[下一篇：从 AudioTrack 到扬声器](caraudio-15-playback-pipeline-and-audio-hal.md)
