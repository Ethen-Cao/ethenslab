---
title: AAOS 车载音频 02 · 启动流程与配置生效机制
type: platform-mechanism
status: unreviewed
publish: true
description: 区分 HAL 配置加载失败、XML 解析失败和统一校验失败，核对资源开关与运行时音区。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 2
series: CarAudio
source_verified: '2026-12-09'
tags:
- CarAudioService
- 音频配置
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/02-startup-and-configuration/
---

# AAOS 车载音频 02 · 启动流程与配置生效机制

同一套 vendor XML，在 AudioControl HAL 返回空音区时能生效，换成一份包含错误设备地址的 HAL 配置后却可能连启动都失败。差别在于错误发生在加载期间，还是发生在两种来源共用的音区校验阶段。

## 哪些启动路径会读取音区

[构造阶段](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#459) 保存文件路径，从资源取得 `audioUseDynamicRouting`、`audioUseCoreRouting` 和 `audioUseCoreVolume` 的初值。调试产品镜像时要核对实际资源覆盖值。[runInLegacyMode()](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#4363) 只看前两个路由开关。同时关闭才返回真，单独打开核心音量不会使服务进入多音区加载流程。

[init()](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#543) 的同步路径直接执行初始化。异步路径捕获运行时异常，最终写入完成标记并唤醒等待方。异步模式下 [waitForInitComplete()](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#570) 需要完成和成功两个条件同时成立才返回真。同步模式的等待方法直接返回真，初始化本身的异常另行传播。

![异步初始化的完成与成功分开记录。音频服务器未运行时先保留回调，当前初始化可以成功返回。](images/caraudio-02-startup-and-configuration-m01.svg)

处于等待 `audioserver` 恢复的分支时，单看成功位无法确认音区已加载。对应的启动用例见[总体架构](caraudio-01-architecture.md)。

## HAL 返回什么才会改读 XML

进入非传统模式的音区加载后，[loadAndInitCarAudioZonesLocked](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#2152) 先尝试 HAL。切换到文件路径必须同时满足两个条件，HAL 加载结果为 `null`，且 `mCarAudioConfigurationPath` 不为 `null`。

![两种来源共用音区校验。模型到达校验阶段后，失败不会回到文件选择分支。](images/caraudio-02-startup-and-configuration-m02.svg)

| 现场条件 | 本机实现的处理 |
|---|---|
| `audioControlHalConfiguration` 关闭 | 不加载 HAL 音区 |
| 功能开启，AIDL 接口版本不高于 4，或读取版本发生远程异常 | [supportsFeature](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/AudioControlWrapper.java#173) 对配置能力返回假 |
| HAL 音区集合为空，或加载阶段抛出被捕获的异常 | [HAL 加载方法](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#2179) 返回 `null`，有文件路径时尝试 XML |
| HAL 加载成功，返回非空模型 | 记录 HAL 来源，直接进入统一校验 |
| HAL 未得到模型，文件路径也为空 | 跳过文件读取。后续校验没有可用音区，无法正常完成初始化 |

假设功能已开启，版本为 5，HAL 交付了两个音区。若模型已从加载方法返回，随后才因跨区地址冲突被 [CarAudioZonesValidator](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioZonesValidator.java#67) 拒绝，XML 不会再被读取。只有校验通过，才会逐个执行音区初始化。

## vendor 和 system 同时存在时

[路径查找](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#2576) 依次检查 `/vendor/etc/car_audio_configuration.xml` 和 `/system/etc/car_audio_configuration.xml`，返回第一个存在的文件。存在性检查发生在解析之前。vendor 文件已选中但内容损坏时，[文件加载方法](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#2085) 将 I/O 或 XML 解析异常包装成 `Failed to parse audio zone configuration`，不会继续试 system 文件。

取一份当次启动的 `adb shell dumpsys car_service --services CarAudioService`。先看异步初始化结果和 `Run in legacy mode?`，再看 `Configured using audio control?`。文件路径非空时就会打印，即使来源为 HAL。确认来源后，再核对运行时音区数、乘员映射、输出地址和[路由规则](caraudio-06-dynamic-routing.md)。

[init_withCarAudioControlHALDisabled_initsFileConfigZones](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#1254) 在禁用 HAL 配置的条件下检查文件加载结果，断言没有使用 HAL，样例中有主区和第二区，乘员映射为空。这些数量只适用于测试输入。以上按 `android17-release` 静态核查，未运行单测或设备命令。

## 系列导航

[系列目录](README.md)

[上一篇：总体架构与设计目标](caraudio-01-architecture.md)

[下一篇：应用如何接入车载音频](caraudio-03-application-contracts.md)
