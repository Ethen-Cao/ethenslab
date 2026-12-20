---
title: AAOS 车载音频 10 · 音频焦点强制执行
type: platform-mechanism
status: unreviewed
publish: true
description: 核对主音区播放器静默时的 UID、系统用途和标签，区分受管范围、豁免与恢复动作。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 10
series: CarAudio
source_verified: '2026-12-09'
tags:
- 焦点强制执行
- 播放限制
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/10-focus-enforcement/
---

# AAOS 车载音频 10 · 音频焦点强制执行

主音区的音乐应用已经获焦，播放器也在运行，却被系统把音量设成了零。若焦点请求的标签是 `"music"`，播放器使用 `"music "`，末尾多出的空格就足以让这两份属性在焦点强制执行时匹配失败。

## 先确定这个播放器是否受管

[CarAudioService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#502) 在构造时读取功能标志 `audioFocusEnforcement()`、非传统模式条件以及资源 `audioEnableAudioFocusEnforcement`。同时满足才启用这条机制。配置中的 `audioFocusEnforcementUsages` 指定受管用途，`audioFocusEnforcementDoNotSilenceAttributes` 指定豁免属性。

[焦点变化和播放变化入口](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocusEnforcement.java#389) 都会跳过非主音区。后排媒体无声时，先确认它实际上被归入哪个区。若仍在后排区，转查[选路和音量组](caraudio-24-debugging-and-integration.md)。

![焦点集合或活动播放器发生变化时，都可能触发主区的重新评估。](images/caraudio-10-focus-enforcement-m01.svg)

[受管筛选](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocusEnforcement.java#225) 要求与配置属性的匹配得分至少达到 `ATTR_MATCH_SCORE_USAGE`。进入 [shouldSilence](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocusEnforcement.java#317) 后，命中豁免配置则要求 `ATTR_MATCH_SCORE_EXACT`。两个门槛不同。

## 一个 UID 下的两个播放器

普通执行模式下，已纳入管理且没有豁免的播放器，需要找到一份同时满足以下条件的焦点记录。客户端 UID 相同，`getSystemUsage()` 相同，过滤后的标签集合相同。焦点记录为空或全部不匹配时，判为需要静默。

![先排除不受管和精确豁免的属性，再查是否有任一持有者与播放器匹配。](images/caraudio-10-focus-enforcement-m02.svg)

假设主区只有一份焦点，属于 UID 10042，用途为 MEDIA，标签为 `{"music"}`。表中播放用途均假设已纳入管理。

| 播放 UID | 用途 | 标签集合 | 判定 |
|---|---|---|---|
| 10042 | MEDIA | `{"music"}` | 匹配 |
| 10042 | MEDIA | `{"music", ""}` | 去掉空标签后匹配 |
| 10042 | MEDIA | `{"music "}` | 尾部空格保留，不匹配 |
| 10042 | GAME | `{"music"}` | 系统用途不同，不匹配 |
| 10043 | MEDIA | `{"music"}` | UID 不同，不匹配 |

[removeEmptyTags](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocusEnforcement.java#380) 删除空值、空字符串和 `trim()` 后为空的标签，收集时仍使用原字符串。集合比较忽略顺序。即使 GAME 和 MEDIA 在[传统分类](caraudio-04-audio-attributes-and-contexts.md)里都归到 MUSIC，这里仍然逐项比较系统用途。

[标签不一致的单测](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioFocusEnforcementUnitTest.java#428) 检查代理收到一次音量为零的操作。紧接着的空标签用例把无标签焦点与只有空字符串标签的播放配对，断言没有音量操作。尾部空格一行是依据过滤代码推演的额外边界。

## 同一个播放器何时恢复

[enforceAudioFocus](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocusEnforcement.java#247) 按播放器接口 ID 记录已经静默的对象。状态未改变时避免重复下发。需要静默时调用播放器代理设置 `0.0f`，解除时设 `1.0f`，代理调用异常时回滚集合中的记录。排障日志要把播放器 ID 与 UID 分开，同一应用的两条播放可能只有一条被处理。

[停车放宽分支](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioFocusEnforcement.java#171) 要求放宽模式生效且没有关键焦点请求。服务只尝试恢复本机制先前静默、目前仍活跃的播放器。停车后若仍有关键焦点，继续走常规判断。

恢复到 `1.0f` 仅说明播放器侧执行了恢复动作。音量组仍可能被[设备限制或 HAL 静音](caraudio-12-muting-gain-and-activation.md)。以上核对 `android17-release` 源码，未运行单测或车辆状态切换测试。

## 系列导航

[系列目录](README.md)

[上一篇：压低音量与淡入淡出](caraudio-09-ducking-and-fading.md)

[下一篇：音量组与音量键](caraudio-11-volume-groups-and-keys.md)
