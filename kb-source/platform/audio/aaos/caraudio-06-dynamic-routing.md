---
title: AAOS 车载音频 06 · 动态路由与音频策略注册
type: platform-mechanism
status: unreviewed
publish: true
description: 从车载配置追踪 AudioMix 注册、属性匹配与设备绑定，定位媒体流选错输出的环节。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release（原版 android-16.0.0_r4）
weight: 6
series: CarAudio
source_verified: '2026-12-20'
tags:
- 动态路由
- AudioMix
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/06-dynamic-routing/
---

# AAOS 车载音频 06 · 动态路由与音频策略注册

给主用户绑定前排扬声器后，后排用户播放音乐，声音仍可能从前排传出。设备亲和性（device affinity）限制指定用户能走哪些设备，不会把这些设备划为该用户独占。

## 同一条媒体请求，两种选路结果

AOSP 的 `AudioPolicyManagerCarTest` 中有两条用例。它们按相同顺序注册三个 `MEDIA` 播放 mix，目标依次为 `bus0_media_out`、`bus100_audio_zone_1`、`bus200_audio_zone_2`。两次调用都来自用户 11、应用 ID 12345，音频格式为 48 kHz、双声道、PCM16，输出标志为 `DIRECT`。

| 用户 0 的设备集合 | 用户 11 的设备集合 | 用户 11 得到的设备端口 |
|---|---|---|
| `bus0_media_out` | 未设置 | `bus0_media_out` |
| `bus0_media_out` | `bus100_audio_zone_1` | `bus100_audio_zone_1` |

第一种配置只排除了用户 0 在另外两个 mix 上的播放资格。用户 11 仍能匹配第一个 mix。第二种配置把用户 11 从前排和另一个后排 mix 中排除，留下 `bus100_audio_zone_1`。

两条[原生测试用例](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/tests/audiopolicymanager_tests.cpp#3653)分别以 `ForOneUser` 和 `ForTwoUsers` 结尾。断言比较的是返回的 `selectedDeviceIds[0]` 与设备端口 ID。扬声器接线、功放增益以及车内是否串音不在测试范围内。

## 音区配置如何生成 AudioMix

![动态路由的进程边界。CarAudioService 构建策略，AudioService 注册策略，audioserver 在创建轨道时选择输出。](../../../assets/legacy/aaos-audio-routing.png)

`CarAudioService.setupRoutingAudioPolicyLocked()` 在 `mUseDynamicRouting` 关闭时直接返回 `null`。开启时先加入镜像设备策略，再由 `CarAudioDynamicRouting` 逐音区填充同一个 `AudioPolicy.Builder`。应用的 PCM 不经过 CarAudioService。

### 配置的选择和顺序

[setupAudioDynamicRouting()](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioDynamicRouting.java#55) 逐音区构建规则。非默认配置必须同时满足 `isSelected()` 和 `isActive()`，才会生成路由并把 `foundSelected` 置为真。默认配置在这次遍历中暂存，循环结束后只要它已选中，也会把 `foundSelected` 置为真。

如果 `foundSelected` 仍为假，方法会抛出 `IllegalStateException`。检查通过后，无论默认配置是否选中，方法都会在该音区最后处理它。普通播放按顺序寻找首个符合条件的主 mix，排在前面的动态设备规则未命中时，仍有机会匹配默认设备。

[CarAudioDynamicRoutingTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioDynamicRoutingTest.java#239) 的 `setupAudioDynamicRouting_withoutSelectedConfig` 覆盖了没有有效选中项时的异常分支。运行中拔掉耳机涉及设备移除回调、配置切换和重新选路，见[动态设备与音区配置切换](caraudio-22-dynamic-devices-and-zone-configs.md)。是否允许转到公共扬声器，取决于产品的隐私和续播策略。

### 从设备地址到用途规则

同一音量组可以包含多个设备地址。对每个允许动态选路的地址，`setupAudioDynamicRoutingForGroup()` 取出其关联的 context，把每个 context 展开成 `AudioAttributes`，按 `RULE_MATCH_ATTRIBUTE_USAGE` 添加规则。没有关联 context 的地址不创建空规则 mix。

以同一音区内的两条输出为例，地址为示意值。

| 地址 | 对应的用途示例 | 形成的规则 |
|---|---|---|
| `bus_media` | 媒体、游戏 | usage 为 `MEDIA` 或 `GAME` |
| `bus_nav` | 转向提示 | usage 为 `ASSISTANCE_NAVIGATION_GUIDANCE` |

`addMix()` 将目标设备、依据设备信息构造的格式和 `ROUTE_FLAG_RENDER` 放进 mix。这里描述的是设备渲染路径。监听播放内容用的 `LOOP_BACK | RENDER` mix 在原生层另作次输出处理。

非核心路由模式下，同一配置把同一 usage 分配给两个不同地址，或让同一地址出现在两个音量组中，都会使 [CarAudioZoneConfig 的校验](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioZoneConfig.java#193)失败。跨区地址复用还受 `CarAudioZonesValidator` 限制。开启核心路由后，本机这段校验会清除本次遍历设备的动态 mix 路由标志，构建阶段据此跳过这些设备。排查缺少 mix 时先核对[核心路由开关和产品策略](caraudio-07-core-audio-routing-and-volume.md)。

## 注册策略与创建轨道

![策略注册先于播放。创建轨道时 AudioFlinger 通过 AudioSystem 查询输出，AudioPolicyManager 返回选择结果。](images/caraudio-06-dynamic-routing-m01.svg)

注册失败时，Car 侧常见的 `Audio routing policy registration, error` 只带返回码。具体原因要沿注册链查。

| 位置 | 判定条件 | 失败表现 |
|---|---|---|
| [AudioService.registerAudioPolicy](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/core/java/com/android/server/audio/AudioService.java#15182) | 调用方权限、策略回调 Binder 是否重复注册 | 返回空注册 ID |
| `AudioPolicyProxy.connectMixes()` | 先尝试注销原 mixes，再注册当前集合，以注册返回值为准 | 构造代理失败，外层返回空注册 ID |
| [AudioPolicyManager::registerPolicyMixes](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/managerdefault/AudioPolicyManager.cpp#4477) | 对渲染 mix 按设备类型和地址查设备，再查可用输出或直出 profile | 找不到设备或可用路径时注册失败，回滚本批规则 |

`AudioManager` 把空注册 ID 转成 `ERROR`，Car 侧收到非 `SUCCESS` 时抛出异常。存在可用直出 profile 时，注册阶段可以还没有打开对应的输出流。

## 原生层如何筛选输出

创建播放轨道时，`AudioFlinger::createTrack()` 通过 `AudioSystem::getOutputForAttr()` 查询输出。请求包含属性、UID、会话、格式、输出标志以及可选的指定设备。对普通播放，以下几处会改变选择结果。

1. **用户与 UID。** [用户设备亲和性](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/common/managerdefinitions/src/AudioPolicyMix.cpp#658)按类型和地址比较设备集合。在符合条件且没有正向用户限定的播放 mix 上，集合外设备会增加该用户的排除规则。用户 ID 从完整 UID 推导，单独的应用 ID 无法区分不同乘员。Car 侧映射见[音区与用户](caraudio-05-zones-users-and-occupants.md)。
2. **格式和规则。** 对已指定格式的非回环播放 mix，直出要求格式相同，可混音路径要求双方都是线性 PCM。格式检查后，设备地址与属性标签匹配、普通规则匹配两者满足其一即可。在普通规则内，排除项命中即失败，同一维度的正向条件取“或”，不同维度之间取“且”。
3. **主输出与首选设备。** [AudioPolicyMixCollection::getOutputForAttr](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/common/managerdefinitions/src/AudioPolicyMix.cpp#317) 保留遍历中第一个匹配的主 mix。显式请求的有效设备通常优先。若对应 mix 带有禁止首选设备的标志，且排除了该用户，策略可以否决这次指定。
4. **目标设备与输出句柄。** [getOutputForAttrInt()](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/managerdefault/AudioPolicyManager.cpp#1392) 在使用主 mix 时仍需取得可用输出。目标设备可用却没有输出会返回 `INVALID_OPERATION`。若设备不可用且没有对应输出，普通媒体可转交默认引擎选择。这里没有按 mix 顺序逐条重试的保证。

## 后排音乐从前排传出

在同一次播放中记录完整 UID、usage、请求设备、返回的设备端口、输出句柄和采集时间。应用指定的设备 ID 和系统返回的设备 ID 分两列保存。复现必须保留原轨道，先取现场再重建播放器，避免丢掉切换前的状态。

| 采集入口 | 先核对什么 | 如何缩小范围 |
|---|---|---|
| `adb shell dumpsys car_service --services CarAudioService` | 乘员、用户、音区、当前配置、设备地址 | 用户仍在主区时，先查乘员绑定和用户切换 |
| `adb shell dumpsys audio` | 已注册策略、用户或 UID 的设备集合、设备连接状态 | 已分到后排但设备集合未更新时，查服务恢复和亲和性设置结果 |
| `adb shell dumpsys media.audio_policy` | mix 规则、设备端口、输出描述和 patch | 后排地址存在却选到前排时，检查排除条件、应用首选设备与格式 |
| `adb shell dumpsys media.audio_flinger` | 对应 UID、session、轨道和输出线程 | 轨道已在预期输出时，沿[播放管线](caraudio-15-playback-pipeline-and-audio-hal.md)继续查 HAL 路由和功放映射 |

不同构建的 dump 字段可能不同。缺少请求参数时，补采调用侧记录或策略日志，不能从返回设备反推应用的原始请求。耳机拔出场景分别取断开前、回调时和状态稳定后的快照，比较前后排两个输出，定位首次偏离预期的时点。

## 源码版本

本篇按本机 `android17-release` 的代码和测试断言核对，未运行设备测试。原系列基线为 `android-16.0.0_r4`，可对照旧版的 [Car 路由构建](https://android.googlesource.com/platform/packages/services/Car/+/android-16.0.0_r4/service/src/com/android/car/audio/CarAudioDynamicRouting.java)、[策略注册](https://android.googlesource.com/platform/packages/services/Car/+/android-16.0.0_r4/service/src/com/android/car/audio/CarAudioService.java)和[原生选路](https://android.googlesource.com/platform/frameworks/av/+/android-16.0.0_r4/services/audiopolicy/managerdefault/AudioPolicyManager.cpp)。本机缺少对应旧版提交，以上分支条件不作跨版本保证。

## 系列导航

[系列目录](README.md)

[上一篇：多音区与多用户](caraudio-05-zones-users-and-occupants.md)

[下一篇：Core Audio 路由与音量方案](caraudio-07-core-audio-routing-and-volume.md)
