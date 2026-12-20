---
title: AAOS 车载音频 04 · 音频属性与车载上下文模型
type: platform-mechanism
status: unreviewed
publish: true
description: 对照传统上下文表和核心产品策略，追踪导航播报被归为音乐、后排查不到策略的原因。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 4
series: CarAudio
source_verified: '2026-12-09'
tags:
- AudioAttributes
- CarAudioContext
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/04-audio-attributes-and-contexts/
---

# AAOS 车载音频 04 · 音频属性与车载上下文模型

导航播报使用 `CONTENT_TYPE_SPEECH`，按音量键却改变了音乐音量。先看播放器提交的 usage。如果它仍是 `USAGE_MEDIA`，默认车载上下文会把这段语音归到音乐。换成语音内容类型本身不会改变这次查表结果。

## 同一段语音，两种属性

[默认上下文表](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioContext.java#199) 把 `USAGE_UNKNOWN`、`USAGE_GAME` 和 `USAGE_MEDIA` 放在 `MUSIC`，把 `USAGE_ASSISTANCE_NAVIGATION_GUIDANCE` 放在 `NAVIGATION`。应用可以将用途和内容分别声明。

```java
AudioAttributes guidance = new AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
        .build();
```

如果申请焦点时用了 `guidance`，实际播放时却沿用播放器默认媒体属性，焦点仲裁和轨道选路就可能按不同用途工作。抓取现场时要同时保留两份属性。

传统查表使用 [AudioAttributesWrapper](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioContext.java#916)。两个包装对象都没有有效 context 时，只比较 `getSystemUsage()`。只要一方带有效 context，就改为比较 context ID。这个等价关系仅适用于这里的包装类型，不能外推给产品策略或 `AudioAttributes.equals()`。

框架内部排查还有一个差异。[AudioAttributes.getUsage()](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/media/AudioAttributes.java#643) 会对系统专用用途返回 `USAGE_UNKNOWN`，系统接口 `getSystemUsage()` 保留实际值。若日志只打印前者，不能据此断定原始用途就是 UNKNOWN。

## 核心路由如何查找后排导航

![传统路径查用途映射，核心路径先选产品策略，再检查策略 ID 是否已登记为 context。](images/caraudio-04-audio-attributes-and-contexts-m01.svg)

[CarAudioContext.getContextForAudioAttribute](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioContext.java#579) 不带音区时使用主区。带音区时，对同一个 `guidance` 会出现以下结果。

| 路由配置 | 查找条件 | 返回值 |
|---|---|---|
| 传统路由，默认上下文 | 导航 usage 命中内置映射 | `NAVIGATION` |
| 核心路由，关闭 `multiZoneAudio` | [遍历产品策略](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CoreAudioHelper.java#79)，取第一个支持这组属性的策略 | ID 有效且已登记时返回该 ID，否则 `INVALID` |
| 核心路由，开启 `multiZoneAudio` | [按指定音区查询](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CoreAudioHelper.java#116)，`fallbackOnDefault=false` | 未找到策略或 ID 未登记均为 `INVALID` |

假设后排为音区 1，只有主区配置了匹配导航的策略。多音区查询开启后，不带区号的调用可能成功，显式传入 1 却失败。先比较传入区号和策略返回的 ID，再查 `mContextToNames.indexOfKey(strategyId)`。前者查不到策略与后者缺少登记需要修改不同的配置。

## 分类正确后，音量和焦点还可能不同

两个 context 可以由同一个[音量组](caraudio-11-volume-groups-and-keys.md)控制。导航与音乐同时变化时，核对当前音区配置里两者对应的地址和组号。已经分组却仍同时被压低，再看[设备地址是否共用](caraudio-09-ducking-and-fading.md)。

内置 [FocusInteraction](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/FocusInteraction.java#446) 先按双方 usage 取得传统 context，再按持有者行、申请者列查表。核心路由返回的产品策略 ID 不能直接拿来当[焦点矩阵](caraudio-08-audio-focus.md)下标。

`android17-release` 的 [getContextForAudioAttribute_usingCoreRouting](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioContextTest.java#151) 检查样例音乐属性返回音乐策略 ID，未支持的属性返回无效 context。后排导航是按代码分支推演的配置示例，未运行单测或实车验证。

## 系列导航

[系列目录](README.md)

[上一篇：应用如何接入车载音频](caraudio-03-application-contracts.md)

[下一篇：多音区与多用户](caraudio-05-zones-users-and-occupants.md)
