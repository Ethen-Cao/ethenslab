---
title: AAOS 车载音频 21 · 媒体共享与音区镜像
type: platform-mechanism
status: unreviewed
publish: true
description: 对照主区媒体共享与后排音区镜像，核查批准、设备分配、路由迁移和撤销失败后的焦点归属。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 21
series: CarAudio
source_verified: '2026-12-09'
tags:
- 媒体共享
- 音区镜像
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/21-media-sharing-and-mirroring/
---

# AAOS 车载音频 21 · 媒体共享与音区镜像

后排乘客点了“停止共享”，音乐还在主驾播放。撤销路径有一个容易遗漏的分支。恢复原设备亲和性失败时，服务会尝试把媒体焦点重新放回主音区，并向调用方返回 `false`。

## 共享和镜像分别改变什么

| 需求 | 主区媒体共享 | 音区镜像 |
|---|---|---|
| 参与者 | 来源用户与主音区 | 至少两个不同的非主音区，各区有活动用户 |
| 路由变化 | 将主区媒体设备加入来源用户的设备集合 | 分配专用镜像输出设备，设置相关用户的路由 |
| 焦点变化 | 尝试在主区恢复来源用户的媒体焦点 | 新建成功时，将相关媒体焦点集中到音区数组首项 |
| 关键失败点 | 请求已取消、批准方失效、亲和性更新失败 | 参与区冲突、无可用镜像设备、异步设路失败 |

设备集合表示可选设备范围。向集合加入一个地址，并不能单独证明两处扬声器同时收到相同样本。验收时应分别记录实际选路和每个座位的听感。

## 共享请求如何生效

[MediaRequestHandler](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/MediaRequestHandler.java#125) 拒绝复用已登记的回调，返回无效请求号。正常分配编号后再异步通知。批准动作到达前，若请求已被移除，`acceptMediaAudioRequest` 会返回 `false`。

![共享批准的路由步骤。已有媒体焦点先从来源区移出，路由失败时尝试在来源区恢复。](images/caraudio-21-media-sharing-and-mirroring-m01.svg)

[CarAudioService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3133) 暂时移除来源用户的媒体焦点，取得来源区设备，再加入主区媒体设备，调用 `setUserIdDeviceAffinity`。路由成功后还要为批准方的 Binder 注册死亡通知。注册抛出远程异常时，代码尝试在原区恢复焦点后返回失败。此时设备设置已先执行，排查时要另查亲和性。

正常分支在主区尝试恢复媒体焦点，保存死亡通知对象，再调用 `acceptMediaAudioRequest`。这一层没有用该调用的布尔值决定自己的返回值。若批准与取消相邻，按请求号比对状态通知、实际设备和焦点归属。

## 撤销失败时音乐留在哪里

[撤销路径](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3214) 先让该用户在主区暂时失去媒体焦点，再恢复来源区的设备集合。成功后尝试在来源区恢复焦点，清理用户映射并请求结束共享。设备恢复失败时，则尝试在主区恢复焦点并提前返回。

![同一撤销操作的两个分支。恢复失败时仍需核对主区输出，不能仅按界面按钮状态判定已停止。](images/caraudio-21-media-sharing-and-mirroring-m02.svg)

复现时给后排媒体加入可辨认的测试信号。记录撤销前后的用户、原音区、主区媒体端口和两区焦点持有者。若亲和性已恢复但主区仍有声音，先排除主区另一条媒体轨道，再核实设备端路由。

## 镜像设备何时被占用

[新建镜像](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1598)需要至少两个音区。[参数校验](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1723)拒绝重复区号、主音区、没有活动用户的音区以及已向主区共享的参与区。扩展已有镜像时，新增列表允许只有一个区。

通过检查后，服务先分配请求号和镜像设备。设备耗尽时抛出 `IllegalStateException`。分配成功才把后续工作投递给 Handler，因此拿到编号时硬件路由可能还未完成。

[异步执行](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1824)失败时，路由设置失败分支按原区尝试恢复焦点并拒绝请求。[拒绝处理](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioMirrorRequestHandler.java#193)先释放请求号，再异步通知。成功时使用音区数组的第一项管理媒体焦点，再向 HAL 发送镜像参数。排查快速停止和重新申请时，记录编号、音区顺序、发起时刻和回调类型。

[切换音区配置](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3608)也会检查共享和镜像状态。参与区更换耳机配置前，应核实冲突关系确已解除，再对照[设备切换结果](caraudio-22-dynamic-devices-and-zone-configs.md)。

`android17-release` 的 [enableMirrorForAudioZones_afterSharedInPrimaryZone](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#4980) 先批准向主区共享，再尝试镜像，断言冲突引发异常。这里只核对了源码，未运行单测或测量多座位同步误差。

## 系列导航

[系列目录](README.md)

[上一篇：外部音源与 AudioPatch](caraudio-20-external-audio-sources.md)

[下一篇：动态设备与音区配置切换](caraudio-22-dynamic-devices-and-zone-configs.md)
