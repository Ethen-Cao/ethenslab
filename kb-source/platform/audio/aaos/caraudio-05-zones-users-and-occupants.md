---
title: AAOS 车载音频 05 · 音区与多用户乘员映射
type: platform-mechanism
status: unreviewed
publish: true
description: 追踪用户、乘员区与音区的映射，解释显式 UID 切区失败后旧绑定为何可能已经消失。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 5
series: CarAudio
source_verified: '2026-12-09'
tags:
- 音区
- 乘员映射
- 多用户
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/05-zones-users-and-occupants/
---

# AAOS 车载音频 05 · 音区与多用户乘员映射

驾驶员和后排乘客打开同一个音乐应用，两个实例都使用 `USAGE_MEDIA`。包名和用途相同，Android 用户不同，进程的完整 UID 也不同。排查串区时，按包名合并日志会把两次独立的路由请求混在一起。

## 从应用 UID 查到音区

[CarAudioService.getZoneIdForUidLocked](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3043) 先查 `mUidToZoneMap`。没有显式映射时，从 UID 取得用户，向乘员区服务查询该用户所在的位置，再用乘员区 ID 查音区。没有乘员信息，或查到无效音区，结果都回到主音区。

![显式 UID 映射优先。未命中时按用户和乘员位置查音区，缺少有效结果时回到主区。](images/caraudio-05-zones-users-and-occupants-m01.svg)

假设驾驶员使用用户 10，后排使用用户 11。下面的数字只表示本例配置，乘员区 ID 和音区 ID 分别编号。

| 播放实例 | 乘员区 | 音区查询结果 | 需要另查的条件 |
|---|---|---|---|
| 用户 10 的音乐 | 驾驶位 0 | 主音区 0 | 主区媒体地址 |
| 用户 11 的音乐 | 后排 3，关联音区 1 | 后排音区 1 | 当前配置是否仍含后排设备 |
| 用户 11 换座，暂时查不到乘员区 | 无 | 主音区 0 | 新位置何时分配，用户设备亲和性是否更新 |

表中假设没有显式 UID 映射。查询结果描述车载服务将请求归到哪个区。策略最终为播放轨道选出的设备，要从另一处确认。

## 用户绑定如何影响播放设备

在[更新用户设备亲和性](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#4106)的路径上，服务从音区当前支持动态 mix 的设备取得列表。列表非空才调用 `setUserIdDeviceAffinity`，调用失败会抛出异常。检查时同时记录活动配置和可用地址，不能直接用默认配置里的设备替代当前列表。

一个用户被限制在主区，并不会自动禁止其他用户使用主区设备。[原生选路对照](caraudio-06-dynamic-routing.md)中，只有用户 0 绑定前排时，用户 11 仍选到前排媒体端口。为用户 11 单独设置后排亲和性后，才选中后排端口。

## 为单个 UID 切区的失败窗口

[setZoneIdForUid](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3077) 检查控制权限、非传统路由模式和目标音区，随后要求[乘员区映射未启用](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3878)。产品已有乘员映射时，不能叠加显式 UID 切区。[对应单测](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#1619) 即使指定主音区，也断言抛出 `IllegalStateException`。

以下只讨论允许显式切区且 UID 已绑定旧区的情况。服务先取出旧区中该 UID 的失焦请求和焦点持有者，依次临时移除。先移除失焦请求，能避免持有者离开时，旧请求在旧区提前恢复。

![切区先解绑再绑定。只有新绑定成功，才在目标区按顺序尝试恢复原有焦点。](images/caraudio-05-zones-users-and-occupants-m02.svg)

| 失败位置 | 映射表发生了什么 | 现场怎么查 |
|---|---|---|
| [旧亲和性移除失败](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3358) | 旧记录尚未删除 | 核对原设备约束和焦点列表，焦点处理可能已先执行 |
| [旧绑定删除，新亲和性设置失败](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3330) | 旧记录已删，新记录尚未写入 | 重查有效音区、设备亲和性和当前持有者，不能假定回滚到了旧区 |
| 新亲和性设置成功 | 写入新映射，随后尝试恢复焦点 | 比对新音区的焦点仲裁和实际输出，映射成功不保证所有旧请求重新获批 |

[恢复顺序](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3112) 是原失焦者在前、原持有者在后。遇到切换失败，保留失败时的状态再重试。若还涉及耳机拔出，同时看[设备移除和配置切换回调](caraudio-22-dynamic-devices-and-zone-configs.md)有没有改变可用地址。

以上按 `android17-release` 代码及测试断言核对。换座和绑定失败是分支推演，未执行设备测试。

## 系列导航

[系列目录](README.md)

[上一篇：声音的语义模型](caraudio-04-audio-attributes-and-contexts.md)

[下一篇：动态音频路由](caraudio-06-dynamic-routing.md)
