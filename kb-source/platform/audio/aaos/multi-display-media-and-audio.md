---
title: Multi-Display Media and Audio · Android Automotive 多屏媒体与音频架构
type: platform-mechanism
status: unreviewed
publish: true
attachments:
- images/mdma/sources/02-architecture.diagram.json
- images/mdma/sources/03-media-proxy.diagram.json
- images/mdma/sources/05-zone-policy.diagram.json
description: Android 17 的多屏座舱中，播放会话归谁控制，声音又如何到达各自的耳机、头枕或车内扬声器？
date: '2026-12-21'
updated: '2026-12-21'
scope:
  software: android17-release
tags:
- Android Automotive
- 多用户
- 多屏
- MediaSession
- 多音区
- CarAudioService
---

# Multi-Display Media and Audio · Android Automotive 多屏媒体与音频架构

## 1. 概述

### 1.1 多屏座舱

驾驶员在中控屏听音乐，导航偶尔插入路口提示。副驾用同一个音乐应用听有声书，声音从自己的头枕传出。后排乘客在看电影，戴着耳机。

这辆车只运行一个 Android Automotive OS（AAOS）实例。三块屏幕上各有一套可操作的界面，三名乘员各自保留账号、播放进度和音量。副驾翻到下一章时，中控屏上的曲目和后排电影都应照常播放。

![左舵车中控屏、副驾屏和后排屏对应三名用户，分别使用主音区、副驾音区和后排音区](images/mdma/01-cabin.png)

*图 1　三屏座舱的乘员、用户与音区分配。U10、U11、U12 为示例用户，Z0 为主音区。*

### 1.2 独立播放与共享

独立播放要求系统同时识别两件事。**媒体控制需要选对播放会话，音频路由需要选对输出设备。** 两者可以单独变化。

| 乘员操作 | 播放会话 | 音频输出 |
| --- | --- | --- |
| 副驾允许驾驶员从中控暂停有声书 | 中控向副驾会话发出暂停命令 | 恢复播放时仍用副驾头枕 |
| 后排从耳机切到头枕 | 电影仍由后排播放器播放 | 后排音区换用另一套设备 |
| 后排把歌曲分享给全车 | 选曲和进度仍由后排播放器维护 | 经驾驶员同意，媒体声转到主音区 |
| 副驾和后排一起听同一本书 | 一个播放器提供节目 | 两个乘客音区接收同一路媒体声 |

### 1.3 Android Automotive 多用户模型

Android 将当前前台用户的界面放在默认显示屏上。启用[可见后台用户](https://source.android.com/docs/devices/admin/multi-user)后，乘客用户可以同时在各自的副显示屏上运行可见的 Activity。这里的“后台”描述用户在系统里的身份，副驾仍能在自己的屏上操作应用。

| 对象 | 标识 | 在座舱里的含义 |
| --- | --- | --- |
| User | `userId` | Android 用户。应用数据、账号与应用运行身份按用户隔离 |
| Display | `displayId` | 窗口的显示目标。中控屏与仪表屏可以同属驾驶员 |
| Occupant Zone | `occupantZoneId` | 乘员位置。将座位、显示屏和当前使用者关联起来 |
| Audio Zone | `audioZoneId` | 音频策略管理的范围。包含输出配置、音量组和焦点管理 |

连接屏幕和音区的是乘员区。以副驾为例，车辆配置把副驾屏分到乘员区 1，把音区 Z1 关联到该乘员区。U11 登录后，车载服务才有了“哪位用户正在使用 Z1”的答案。换人登录时，座位和屏幕保持不变，音频策略要改为匹配新用户。

示例里乘员区和音区的编号恰好相同。它们属于两套编号体系，显示端口、运行时 `displayId` 和 `userId` 也各有来源。Android 17 的 [CarOccupantZoneService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/CarOccupantZoneService.java#952) 提供按用户查乘员区的入口，音区则由[乘员区映射](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/CarOccupantZoneService.java#578)取得。

## 2. 系统总体架构

### 2.1 媒体控制与音频输出

中控和副驾可以使用相同包名的播放器。Android 给两个用户下的应用实例分配不同的 UID，每个播放器又可以创建自己的媒体会话。UID 中包含用户标识和应用标识。控制端用会话令牌区分两位乘员的播放器，音频策略则根据实际播放者的 UID 和音频用途区分两路声音。

![左侧为按用户选择媒体源和注册音频策略的服务，中间为会话控制，右侧为 AudioTrack 经过 AudioFlinger 到 Core Audio HAL 的 PCM 通路](images/mdma/02-architecture.png)

*图 2　Android 17 的媒体控制与音频输出。绿色线表示普通 PCM 流式播放，蓝色线表示调用，虚线表示策略配置。*

### 2.2 组件职责

| 所在位置 | 组件 | 职责 |
| --- | --- | --- |
| 座舱界面 | MediaBrowser、MediaController | 浏览内容，读取曲名和进度，向目标会话发送命令 |
| 媒体应用 | MediaBrowserService、MediaSession、播放器 | 提供媒体目录，处理控制命令，解码并提交音频 |
| Car Service | CarMediaService、CarOccupantZoneService、CarAudioService | 分别管理用户的媒体源、乘员与显示屏的对应关系、分区音频策略 |
| `system_server` | MediaSessionService、AudioService | 管理会话记录和控制连接，注册音频策略并协调焦点请求 |
| `audioserver` | AudioPolicyService、AudioPolicyManager、AudioFlinger | 处理输出请求，选择输出设备，混合并写出音频帧 |
| 车辆音频硬件 | Core Audio HAL、AudioControl HAL、DSP 和功放 | 承接音频流，交换车载控制信息，实现通道分配、增益和最终出声 |

### 2.3 一次播放经过哪些组件

副驾在屏上点选一本书，媒体浏览服务返回的是章节、封面和媒体条目标识。点击播放后，播放器收到会话命令，读取并解码内容，按音频用途申请焦点。以普通 PCM 播放为例，播放器通过 `AudioTrack` 提交采样数据，AudioFlinger 将音频写入策略选中的输出流，Core Audio HAL 把这路数据交给底层音频设备。

如果此时驾驶员从中控发出“下一章”，变化的是命令的发起位置。继续提交音频的仍是 U11 下的播放器。中控无需下载这本书，也无需转发副驾的 PCM。

## 3. 多用户并发媒体

### 3.1 媒体源、媒体会话与控制器

“正在浏览哪个应用”和“正在播放哪个应用”可能有不同答案。副驾听书时打开在线电台，可能只想看看节目表。AAOS 的 [CarMediaService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/CarMediaService.java#488) 按用户保存浏览源和播放源。启用独立模式时，切换 `MEDIA_SOURCE_MODE_BROWSE` 可以保留原来的 `MEDIA_SOURCE_MODE_PLAYBACK`。关闭独立模式时，[切换媒体源会同时更新两项](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/CarMediaService.java#1361)。

调用 [CarMediaManager](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/car-lib/src/android/car/media/CarMediaManager.java#91) 的 `getMediaSource(mode)` 和 `setMediaSource(component, mode)` 时，应用无需传入 `userId`。管理器从 `Context` 取得目标用户 ID，通过 `ICarMedia` 传给服务端。每个用户有[独立的媒体源、监听器、活动控制器和播放状态](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/CarMediaService.java#1121)。

U10 的中控进程可以用 `createContextAsUser()` 创建 U11 的上下文，但进程的 UID 不变。如果管理器据此请求 U11 的媒体源，Binder 识别的调用用户仍是 U10。[CarMediaService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/CarMediaService.java#962) 发现两个用户不一致，会抛出 `SecurityException`。系统用户 U0 可以免除这项检查，[读写媒体源](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/CarMediaService.java#822)仍需 `MEDIA_CONTENT_CONTROL` 权限。

媒体源记录的是服务组件。控制具体一次播放还需要 `MediaSession.Token`。同一个应用可以有多个会话，包名和当前浏览源都不足以唯一指定一个播放对象。

| 接口 | 交换的内容 |
| --- | --- |
| `MediaBrowser` 与 `MediaBrowserService` | 根节点、目录订阅、媒体条目、会话令牌 |
| `MediaController` 与 `MediaSession` | 播放、暂停、跳转等命令，以及播放状态、元数据和队列更新 |

### 3.2 中控怎样连接副驾的播放器

以 Android 17 自带的 [EmbeddedKitchenSinkApp](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/EmbeddedKitchenSinkApp/src/com/google/android/car/kitchensink/media/MultidisplayMediaFragment.java#518) 为例。它使用框架 `android.media.browse.MediaBrowser`，在驾驶员和乘客用户下安装同一测试应用。中控界面运行在 U10，代理服务运行在 U11，播放器也运行在 U11。

![U10 的 KitchenSink 使用 U11 的上下文绑定代理，代理在 U11 下连接播放器，控制器通过系统会话记录发送命令](images/mdma/03-media-proxy.png)

*图 3　KitchenSink 的跨用户媒体访问。图中的代理属于测试应用，右上角的媒体服务是样例选用的目标组件。*

KitchenSink 把连接拆成两段。

1. **同一应用，跨用户绑定。** 中控用[副驾用户的上下文](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/EmbeddedKitchenSinkApp/src/com/google/android/car/kitchensink/media/MultidisplayMediaFragment.java#546)绑定 U11 下同包的 [MediaBrowserProxyService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/EmbeddedKitchenSinkApp/AndroidManifest.xml#552)。当 U10 和 U11 不在同一用户资料组时，`INTERACT_ACROSS_USERS` 允许[显式绑定同包服务](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/core/java/com/android/server/am/ActiveServices.java#5484)。仅凭这项权限，U10 无法直接绑定 U11 下的第三方播放器。
2. **同一用户，跨应用连接。** 代理在 U11 下连接播放器。播放器的 [MediaBrowserService](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/service/media/MediaBrowserService.java#243) 校验传入的包名是否属于 Binder 调用 UID。这次调用的包名和 UID 都对应 U11 的 KitchenSink，播放器本身可以属于另一个包。播放器仍可在 [onGetRoot()](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/service/media/MediaBrowserService.java#783) 中拒绝该客户端。

示例的 [Manifest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/EmbeddedKitchenSinkApp/AndroidManifest.xml#143) 还声明了 `INTERACT_ACROSS_USERS_FULL`。获得这项权限可以通过[跨用户绑定检查](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/core/java/com/android/server/am/UserController.java#3364)，但乘客是否同意代控由应用另行判断。中控执行暂停等操作前，会读取副驾用户的 [KEY_DRIVER_ALLOWED_TO_CONTROL_MEDIA](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/EmbeddedKitchenSinkApp/src/com/google/android/car/kitchensink/media/MultidisplayMediaFragment.java#342)。乘客撤回授权后，即使浏览连接仍在，中控也应停止发送控制命令。

### 3.3 从连接到暂停

![副驾代理向真实媒体服务传递中控回调，媒体服务直接返回令牌，后续暂停命令经系统会话记录到达副驾](images/mdma/04-control-sequence.png)

*图 4　浏览连接与暂停命令的时序。图中假定已取得授权，且播放器接受连接。*

中控在 `rootHints` 中指定[目标播放器的服务组件](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/EmbeddedKitchenSinkApp/src/com/google/android/car/kitchensink/media/MultidisplayMediaFragment.java#499)。播放器返回的会话令牌要直接送到中控，代理需要把中控浏览器的回调对象交给播放器。

框架的 `MediaBrowserService` [自行管理连接和回调](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/service/media/MediaBrowserService.java#768)，应用覆写的 `onGetRoot()` 只接收包名、UID 和提示参数。KitchenSink 的代理继承 `Service`，内部[实现 `IMediaBrowserService.Stub`](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/EmbeddedKitchenSinkApp/src/com/google/android/car/kitchensink/media/MediaBrowserProxyService.java#66)，从这个[隐藏 AIDL 接口](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/media/java/android/service/media/IMediaBrowserService.aidl#12)的 `connect()` 取得原始的 `IMediaBrowserServiceCallbacks`。

代理取出组件名，绑定 U11 下的播放器，把包名、剩余的 `rootHints` 和[原始回调](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/EmbeddedKitchenSinkApp/src/com/google/android/car/kitchensink/media/MediaBrowserProxyService.java#257)一起传给播放器。根节点和会话令牌经回调直接返回中控，后续目录订阅仍由代理转交。

浏览器连接成功后，控制器只需持有目标会话令牌。在 `onConnected()` 中注册会话回调，用户点击暂停时再向这个控制器发命令。

```java
MediaController controller = new MediaController(
        passengerContext, browser.getSessionToken());
controller.registerCallback(sessionCallback);

// 中控界面已确认乘客授权，且当前会话正在播放。
controller.getTransportControls().pause();
```

[MediaSessionRecord](https://android.googlesource.com/platform/frameworks/base/+/94b4c163b7dfe5ce3607f7bb8456f9573f7de57d/services/core/java/com/android/server/media/MediaSessionRecord.java#2389) 将命令交给会话所属的播放器。界面根据播放器上报的 `PlaybackState` 刷新播放键。命令已经送出时，播放器可能还在缓冲，也可能没有接受这次操作。

如果驾驶员刚从“副驾”切到“后排”，副驾先前的曲目信息可能恰好在此时返回。KitchenSink 为每个用户保存单独的控制器，在[元数据与播放状态回调](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/EmbeddedKitchenSinkApp/src/com/google/android/car/kitchensink/media/MultidisplayMediaFragment.java#619)里比对回调所属用户和界面当前选择的用户，避免把副驾的章节名显示在后排电影上。

乘客退出、会话销毁或授权撤回时，控制端应注销旧回调、断开浏览连接、清除缓存的令牌。若新乘客登录同一块屏幕，按旧 `displayId` 复用控制器就可能把上一位乘客的曲名和进度留在界面上。

## 4. 多音区音频架构

### 4.1 一个音区里的设备与音量

驾驶员听歌时，导航提示要从同一组车内扬声器传出，同时还要能单独调节提示音量。后排乘客调高电影音量时，前排的导航音量应保持原值。AAOS 把这两种需求分别落实到音区内部的分组和不同音区之间的隔离。

| 配置对象 | 作用 | 主音区示例 |
| --- | --- | --- |
| `zone` | 确定音区及关联的乘员区 | 驾驶员所在的主音区 Z0 |
| `zoneConfig` | 描述一套可同时使用的输出配置 | 主音区默认配置 |
| `group` | 将需要联动音量的设备编为一组 | 媒体和导航分属不同组 |
| `device` | 指向音频策略可识别的输出地址 | `bus0_media_out`、`bus1_navigation_out` |
| `context` | 将相关的音频用途归类，分配给设备 | `music`、`navigation` |

应用通过 `AudioAttributes` 描述播放用途。车载音频上下文（CarAudioContext）把一组用途映射到同一种车载策略。例如常规媒体使用 `USAGE_MEDIA`，导航播报使用 `USAGE_ASSISTANCE_NAVIGATION_GUIDANCE`。在本文使用的[模拟器配置](https://android.googlesource.com/platform/device/generic/car/+/f7883270a86b40fb7c3f11f2f755af4a43d0beef/emulator/multi-display/car_audio_configuration.xml#30)中，二者分别进入 `music` 和 `navigation` 所在的总线。

### 4.2 同样是 USAGE_MEDIA，怎样选中不同的输出

在 Android 17 的动态路由实现中，车载服务先为设备建立用途匹配规则，再根据乘员分配限制每位用户可匹配的设备。播放请求到来时，原生音频策略同时使用这两类信息。

![CarAudioService 配置按用户区分的音频策略，AudioPolicyManager 选择输出，焦点请求由 CarZonesAudioFocus 分派](images/mdma/05-zone-policy.png)

*图 5　动态路由和焦点分派。设备选择发生在原生音频策略中，焦点请求返回车载服务处理。*

以后排电影的音轨为例，U12 使用 Z2 的默认配置，副驾 U11 同时在 Z1 播放有声书。

1. **为设备建立规则。** [CarAudioDynamicRouting](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioDynamicRouting.java#113) 遍历音量组里的总线地址，把对应上下文展开为一组 usage 匹配规则，为每个可动态路由的输出创建 `AudioMix`。副驾和后排的媒体总线都能匹配 `USAGE_MEDIA`。
2. **限制用户可用的设备。** [CarAudioService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#4106) 通过 `AudioPolicy.setUserIdDeviceAffinity()` 建立用户与设备的关联。原生层对关联集合之外的相关混音规则[加入用户排除条件](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/common/managerdefinitions/src/AudioPolicyMix.cpp#658)。这样，U12 的媒体不会仅因用途相同就进入副驾总线。
3. **为音轨选择输出。** [AudioPolicyManager](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/managerdefault/AudioPolicyManager.cpp#1440) 查询与音频属性、播放 UID 等条件相符的策略混音。后排电影匹配 `bus200_audio_zone_2`，副驾有声书匹配 `bus100_audio_zone_1`。

这里的 UID 来自实际播放进程。如果三个屏幕把音频都交给同一个常驻系统进程代播，音频策略看到的可能始终是同一个用户。即使三个界面都显示了正确的曲名，按用户划分的路由规则仍然无法区分这三路播放。

### 4.3 焦点、音量和实际出声

[CarZonesAudioFocus](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarZonesAudioFocus.java#238) 把焦点请求分发给对应音区的 `CarAudioFocus`。在独立播放状态下，Z0 的导航请求与 Z0 的音乐发生交互，Z1 的有声书可以继续播放。主音区音乐是暂停、降低音量还是保持原音量，取决于[焦点交互规则](https://source.android.com/docs/automotive/audio/audio-focus)、应用的焦点选项和车辆的衰减策略。

音量操作还需要指定音量组。同一个 `groupId` 在不同音区可以代表不同设备。以 Z0 为例，若先在 Android 内把音乐和导航混成一条 PCM，再将它交给功放，功放只能整体调节这路输入。保留两条总线，DSP 才有条件在播报路口时只压低音乐，随后把两路信号混到同一组扬声器。

![主区导航与音乐经 BUS 1 和 BUS 0 分别调节增益，再混音送入车内扬声器。副驾有声书走 BUS 100 到头枕，后排电影走 BUS 200 到耳机](images/mdma/06-endpoints.png)

*图 6　三音区独立播放。点线表示音频通路，加号表示混音。BUS 编号取自模拟器配置，头枕、耳机与扬声器的接法为示例。*

总线地址是 Android 与底层音频实现之间的约定。它不描述扬声器安装位置，也无法保证声学隔离。副驾头枕是否漏音到驾驶位，还取决于扬声器指向、增益和座舱声学设计。

### 4.4 同一座位换了用户

假设 U12 正在分享歌曲，另一名乘客随后在后排屏登录。Z2 和两条输出总线都没有变化，但分享许可属于上一位乘客。Android 17 的[用户变更处理](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#4012)会清理该乘员区原有的主音区共享请求，让该音区退出镜像，并解除旧用户的设备关联。新用户登录后，服务再为其设置焦点管理和设备关联。

从产品界面看，换人时有两项状态需要分别更新。媒体卡片重新连接新用户的会话，音频面板重新查询当前音区的配置和共享状态。

## 5. 动态音区配置（Dynamic Zone Configurations）

### 5.1 后排从耳机切到头枕

后排乘客想摘下耳机继续看电影。播放器可以沿用当前会话，系统只需更换 Z2 的输出配置。车辆可以给一个音区预置多套 `zoneConfig`，每次选用一套。

![同一部电影在 Z2 从配置 0 的耳机切换到配置 1 的头枕，媒体输出从 BUS 200 改为 BUS 210，分别使用乘客保存的第 4 档和第 8 档音量](images/mdma/07-zone-switch.png)

*图 7　后排从耳机切到头枕。红线标出当前媒体通路，灰色设备未启用。两套配置的音量档位为示例。*

[后排音区 XML](https://android.googlesource.com/platform/device/generic/car/+/f7883270a86b40fb7c3f11f2f755af4a43d0beef/emulator/multi-display/car_audio_configuration.xml#133) 中还有第二组设备。切换配置时，它也会一起变化。

| Z2 的音频用途 | 配置 0，默认 | 配置 1 |
| --- | --- | --- |
| 媒体 | `bus200_audio_zone_2` | `bus210_audio_zone_2` |
| 导航、通话、通知等 | `bus201_audio_zone_2` | `bus211_audio_zone_2` |

如果产品希望电影改由头枕播放，但通话仍留在耳机，集成时就要逐一核对两套配置中各个上下文的设备去向。切换按钮上写着“媒体输出”，底层接口切换的却是整套音区配置。

### 5.2 请求切换与确认结果

具备车载音频设置权限的系统界面可以通过 [CarAudioManager](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/car-lib/src/android/car/media/CarAudioManager.java#1106) 查询可用配置。以下 Java 片段假定 `audio` 是已连接的 CarAudioManager，`executor` 用于接收回调，`zoneId` 和 `configId` 来自当前乘员区与界面选择。

```java
CarAudioZoneConfigInfo target = audio.getAudioZoneConfigInfos(zoneId).stream()
        .filter(config -> config.getConfigId() == configId)
        .findFirst()
        .orElseThrow(() -> new IllegalArgumentException("Unknown configuration"));

audio.switchAudioZoneToConfig(target, executor, (requested, success) -> {
    CarAudioZoneConfigInfo current = audio.getCurrentAudioZoneConfigInfo(zoneId);
    Log.i("ZoneSwitch", "requested=" + requested.getName()
            + " success=" + success + " current=" + current);
});
```

配置 ID 在音区内有意义。示例 XML 的解析器[按出现顺序分配编号](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioZonesHelperImpl.java#702)。产品更换配置后，同一个编号可能指向另一套设备，界面应当重新查询并使用服务返回的配置对象。

只有通过[同步校验](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3500)的请求才会进入异步处理。目标配置已失效、乘员已退出等情况会直接抛出异常。[实际切换时](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3668)，服务让该区当前焦点持有者暂时失去焦点，更新配置和路由策略，载入当前用户的音量组设置，再重新评估焦点。设置新策略失败时，服务会尝试恢复前一配置。

假设 U12 把耳机调到第 4 档，换到头枕后调到第 8 档。**切回耳机时，音量恢复到第 4 档。** 两套配置中的媒体组编号都是 0，但 `configId` 不同。[CarAudioSettings](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioSettings.java#57) 按 `(userId, zoneId, configId, groupId)` 分开保存增益索引。没有记录或索引超出该组范围时，[CarVolumeGroup](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolumeGroup.java#841) 使用该组默认值。

切换回调只报告请求结果。新配置的音量组数量、设备和音量范围都可能变化。支持 `AUDIO_FEATURE_VOLUME_GROUP_EVENTS` 时，音量面板可在切换前调用 [`registerCarVolumeGroupEventCallback()`](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/car-lib/src/android/car/media/CarAudioManager.java#2107) 注册监听。配置变更后，面板在 `CarVolumeGroupEventCallback` 的 `onVolumeGroupEvent()` 中处理 [`EVENT_TYPE_ZONE_CONFIGURATION_CHANGED`](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3819)，用事件的 `getCarVolumeGroupInfos()` 返回的新组列表重建滑块。

[重复选择当前配置](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3630)也会返回成功，但不会触发这次配置变化事件。面板首次打开或错过事件时，可用 [getVolumeGroupInfosForZone(zoneId)](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/car-lib/src/android/car/media/CarAudioManager.java#996) 查询当前各组。

### 5.3 拔出耳机时的行为

手动选择配置和设备消失是两条路径。Android 17 在支持动态设备的配置中检测到当前配置失效时，会[尝试切回默认配置](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#4460)。如果系统只看得到两条始终在线的固定 BUS，物理耳机被拔出时，Android 可能根本收不到设备移除事件。

因此，“拔耳机后暂停电影”和“切到默认配置”需要分开设计。若默认设备是外放，产品还需确定谁负责在路由变化前暂停或静音，以及是否需要乘客确认才能继续播放。焦点重新授予也无法保证播放器一定续播或切换期间没有短暂断音。

## 6. 主音区媒体共享（Primary Zone Audio Cast）

### 6.1 后排选歌，车内扬声器播放

后排乘客想让全车听一首歌。驾驶员同意后，歌曲从主音区的媒体设备播放，播放列表和播放进度仍在 U12。此时后排收到通话，按图中的配置，通话仍使用 Z2 的通话设备。

![后排音乐获批后从 Z2 转到主音区 BUS 0，与主区导航共用车内扬声器。后排通话和导航留在 BUS 201，仍从后排耳机出声](images/mdma/08-primary-cast.png)

*图 8　红线表示获批的后排音乐，点线表示各区的本地音频。图中假设驾驶员的音乐已暂停。*

这里的 Cast 在同一个 AAOS 实例中完成，不依赖无线投送协议。授权对象是乘员区所对应用户的媒体音频。接口没有接收曲目 ID、应用包名或会话令牌，因此也没有把许可限制在当前这首歌。后排更换播放器时，系统界面仍应明确显示共享状态。

### 6.2 申请、审批与停止

主音区的系统界面先注册 `PrimaryZoneMediaAudioRequestCallback`。后排系统界面用自己的 `OccupantZoneInfo` 发起申请。两端用同一个 `requestId` 跟踪状态。

```java
// 后排界面。rearOccupant 是乘员区对象。
long requestId = passengerAudio.requestMediaAudioOnPrimaryZone(
        rearOccupant, executor, (occupant, id, status) ->
                Log.i("AudioCast", "request=" + id + " status=" + status));
```

```java
// 主音区界面初始化时注册。approver 实现 PrimaryZoneMediaAudioRequestCallback。
boolean registered = driverAudio.setPrimaryZoneMediaAudioRequestCallback(
        executor, approver);
```

审批方在 `onRequestMediaOnPrimaryZone(occupant, requestId)` 中取得乘员区和请求编号。驾驶员对这条申请作出选择后，界面再提交决定。

```java
boolean handled = driverAudio.allowMediaAudioOnPrimaryZone(
        requestId, driverAccepted);
```

![驾驶员注册审批回调，后排请求共享，驾驶员确认后双方收到 APPROVED，后排停止后双方收到 STOPPED](images/mdma/09-cast-sequence.png)

*图 9　一次获批并由后排主动停止的共享请求。回调里的状态名省略了 `AUDIO_REQUEST_STATUS_` 前缀。*

[审批接口](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/car-lib/src/android/car/media/CarAudioManager.java#1479)要求使用已注册回调的管理器。返回有效请求编号只表示已提交申请，`INVALID_REQUEST_ID` 表示提交失败。界面依据[状态回调](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/MediaRequestHandler.java#369)区分结果。

| 状态 | 场景 |
| --- | --- |
| `APPROVED` | 请求获批，服务完成共享设置 |
| `REJECTED` | 审批方拒绝，或请求未能得到有效处理 |
| `CANCELLED` | 请求方在获批前调用 `cancelMediaAudioOnPrimaryZone(requestId)` 撤回 |
| `STOPPED` | 已生效的共享结束。请求方可以按编号停止，主音区也可以用 `resetMediaAudioOnPrimaryZone(occupant)` 按乘员区停止 |

### 6.3 后排音乐为何从主音区播放

驾驶员同意共享后，[CarAudioService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3169) 保留 U12 在 Z2 的设备，包括媒体总线 `bus200_audio_zone_2`，再追加 Z0 的 `bus0_media_out`。两条总线都允许 U12 使用，也都匹配 `USAGE_MEDIA`。

在图 8 的动态路由配置中，车载服务以[音区 ID 为键](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioZonesHelperImpl.java#533)保存各区，[按 ID 升序添加混音规则](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioDynamicRouting.java#58)。**`bus0_media_out` 虽然后加入 U12 的设备列表，匹配规则却排在 Z2 之前。** 普通 PCM 播放未显式指定设备时，[原生策略](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/common/managerdefinitions/src/AudioPolicyMix.cpp#352)选中首个匹配的主输出后会跳过后续主输出候选。歌曲因此从 Z0 播放。通话和导航不匹配这条媒体规则，仍走 Z2 的 `bus201_audio_zone_2`。

共享还改变了焦点仲裁的位置。服务将 [U12 在 Z2 的媒体焦点请求](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3133)交给 Z0 重新评估。[后续媒体请求](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#4323)也默认交给 Z0。驾驶员原来听的歌是否暂停，取决于 Z0 的焦点策略和播放器的响应。

[停止共享](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3234)时，服务先恢复 U12 的本区设备关联，成功后把媒体焦点请求交回 Z2。若主音区的审批进程在共享期间退出，服务会收到[审批回调 Binder 的死亡通知](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3214)，尝试执行同一停止流程。

## 7. 多音区音频镜像（Multi-Zone Audio Mirror）

### 7.1 一路节目，两个乘客音区

副驾和后排想一起听有声书，驾驶员继续听自己的音乐。让两台播放器从同一个时间点开始播放，需要应用持续处理缓冲、跳转和时钟偏差。AAOS 的音频镜像允许两名乘客共用一路音频。副驾翻到下一章时，后排听到的内容随之改变。

![副驾的有声书经虚拟输出 BUS 1000 分送到 BUS 100 和 BUS 200。两端分别调节媒体增益，副驾导航和后排通知各自在本区混音](images/mdma/10-zone-mirror.png)

*图 10　Z1 与 Z2 共听副驾的有声书。红线表示共享节目，点线表示本地通路。图中以 HAL 或 DSP 分流、两端分别调节增益为例。*

车载服务在常规混音规则之前[注册镜像设备](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#2282)。[镜像规则](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioDynamicRouting.java#156) 匹配 `USAGE_MEDIA`，并排除系统用户。建立镜像时，服务把同一个虚拟输出加入两个乘客用户的设备关联集合。[原生策略](https://android.googlesource.com/platform/frameworks/av/+/475269ec44acec82792be6b01fb8e16357d4d2c8/services/audiopolicy/common/managerdefinitions/src/AudioPolicyMix.cpp#352) 找到匹配的主输出混音后跳过后续同类候选。这样的规则顺序使参与用户的媒体可以优先进入镜像总线。

服务还会通过 `setParameters()` 向音频底层发送[源地址和目标地址列表](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1873)。把图 10 的设备地址代入，得到如下参数。

```text
mirroring_src=bus1000_mirror_device;mirroring_dst=bus100_audio_zone_1,bus200_audio_zone_2;
```

HAL 或其连接的 DSP 需要把这一路媒体送到两条目标通路，并处理两端的增益和时延。画面同步、字幕和播放进度界面仍由应用负责。即使两个乘客听到相同的内容，后排屏也不会因此自动获得副驾的会话令牌。

### 7.2 创建、扩展和退出镜像组

创建镜像组需要至少两个不同的非主音区，每个音区都有已分配的用户。发起前，系统界面可以分别查询功能支持情况和空闲镜像设备。

```java
if (audio.isAudioFeatureEnabled(CarAudioManager.AUDIO_FEATURE_AUDIO_MIRRORING)
        && audio.canEnableAudioMirror() == CarAudioManager.AUDIO_MIRROR_CAN_ENABLE) {
    boolean registered = audio.setAudioZoneMirrorStatusCallback(
            executor, (zones, status) -> Log.i("AudioMirror", zones + " status=" + status));
    if (registered) {
        long mirrorId = audio.enableMirrorForAudioZones(List.of(1, 2));
        Log.i("AudioMirror", "request=" + mirrorId);
    }
}
```

`canEnableAudioMirror()` 只反映查询当时的资源情况。其他请求可能先占用最后一个镜像输出。[创建接口](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1598)会再次校验并分配资源，找不到设备时可能同步抛出 `IllegalStateException`。返回的 `mirrorId` 用于后续操作，建立结果由 `setAudioZoneMirrorStatusCallback()` 注册的回调报告。

| 操作 | Android 17 接口 |
| --- | --- |
| 查询本次镜像的成员 | `getMirrorAudioZonesForMirrorRequest(mirrorId)` |
| 按音区查询镜像组成员 | [`getMirrorAudioZonesForAudioZone(zoneId)`](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/car-lib/src/android/car/media/CarAudioManager.java#1805) |
| 增加已分配用户的乘客音区 | `extendAudioMirrorRequest(mirrorId, additionalZoneIds)` |
| 让某个音区退出 | `disableAudioMirrorForZone(zoneId)` |
| 结束整组镜像 | `disableAudioMirror(mirrorId)` |

状态回调给出音区列表和状态码。副驾发起镜像后，后排屏即使没有 `mirrorId`，重新打开界面时也可以调用 `getMirrorAudioZonesForAudioZone(2)`。图 10 中返回的列表包含 Z1 和 Z2。[后排未参与镜像时](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1675)返回空列表。按请求扩展或结束整组镜像时，仍需使用发起方保存的 `mirrorId`。

退出界面时，`clearAudioZonesMirrorStatusCallback()` 只注销监听。调用停用接口后，若[剩余成员不足两个](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1967)，服务就会解散整组。图 10 中任一乘客退出，服务都会向 HAL 发送以下[关闭命令](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1893)。末尾的 [`mirroring=off`](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#186) 表示停止分流。

```text
mirroring_src=bus1000_mirror_device;mirroring=off;
```

### 7.3 播放焦点与两端音量

副驾正在听书，后排另一个播放器申请焦点时，可能打断副驾的播放。以 `List.of(1, 2)` 为例，Android 17 建立镜像时把 [Z1 和 Z2 的焦点栈](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarZonesAudioFocus.java#373)交给[列表首区 Z1](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1859) 重新评估。[后续焦点请求](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#4332)默认也由 Z1 处理。

镜像总线只接收 `USAGE_MEDIA` 音频。焦点迁移的范围更大，涵盖两个音区中持有焦点和暂时失去焦点的应用。即使导航声仍从本区输出，导航的焦点请求也可能影响另一音区的音乐。

图 10 中的 `bus1000_mirror_device` 单独声明在 [`mirroringDevices`](https://android.googlesource.com/platform/device/generic/car/+/f7883270a86b40fb7c3f11f2f755af4a43d0beef/emulator/multi-display/car_audio_configuration.xml#26) 中。Z1、Z2 各自保留媒体音量组。采用车载音量组控制端口增益时，服务按 [`zoneId` 和 `groupId`](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1219) 找到当前组，只向[组内设备](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioVolumeGroup.java#82)下发增益。副驾调低头枕音量时，改变的是 `bus100_audio_zone_1` 的增益，后排 `bus200_audio_zone_2` 的增益索引保持不变。

如果只调低副驾音量，后排滑块没动，耳机里的声音却也变小了，就要检查 HAL 或 DSP 的增益控制点。增益加在分流前会同时影响两端，分流后分别调节才能保留独立音量。

## 8. 三种机制的选择

| 比较项 | 动态音区配置 | 主音区媒体共享 | 多音区音频镜像 |
| --- | --- | --- | --- |
| 乘员意图 | 换一副输出设备 | 让车内扬声器播放乘客选的歌 | 几名乘客听同一节目 |
| 音区范围 | 同一音区 | 一个乘客区与主音区 | 至少两个乘客区，排除主音区 |
| 路由变化 | 选择另一套音量组和设备 | 增加主音区媒体设备的关联 | 增加镜像设备关联，由底层分流 |
| 焦点处理 | 在原音区重新评估 | 共享用户的媒体焦点转交主音区 | 当前实现由镜像列表首区管理 |
| 音量控制 | 按用户恢复目标配置的组音量 | 共享媒体由主音区媒体组调节 | 保留各区媒体组，分流后分别控制增益 |
| 关键前提 | 目标配置有效且设备可用 | 主音区有注册的审批方并同意 | 有空闲镜像设备且底层支持分流 |

三种机制在同一乘客音区上有互斥约束。[配置切换检查](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3581)会拒绝正在共享或镜像的音区。[申请共享](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1418)和[审批共享](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1490)都会检查镜像状态，[创建镜像](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#1721)也会检查参与者是否已在向主音区共享。

例如，后排正在与副驾一起听书，又想把耳机改成头枕。界面应先让 Z2 退出镜像，等状态回调确认退出，再查询和切换 Z2 的配置。若乘客仍想一起听，需要用新配置下的设备重新建立镜像。仅仅切换后排界面正在控制的播放器，无法完成这一操作。

## 9. Android 17 平台集成

### 9.1 用户与显示屏配置

模拟器的[多用户资源覆盖](https://android.googlesource.com/platform/device/generic/car/+/f7883270a86b40fb7c3f11f2f755af4a43d0beef/emulator/multi-display/androidRRO/res/values/config.xml#25)分别配置可创建用户数、同时运行用户数和 `config_multiuserVisibleBackgroundUsers`。三名乘员同时使用时，采用无界面系统用户模式的产品还需为系统用户预留运行名额。

[乘员区资源覆盖示例](https://android.googlesource.com/platform/device/generic/car/+/f7883270a86b40fb7c3f11f2f755af4a43d0beef/emulator/multi-display-dynamic/CarServiceMultiDisplayOverlayEmulator/res/values/config.xml#26)用 `config_occupant_zones` 描述座位，用 `config_occupant_display_mapping` 将显示端口或唯一标识关联到乘员区。同一个驾驶员乘员区可以同时关联 `MAIN` 与 `INSTRUMENT_CLUSTER` 两类显示屏。

这里分别引用模拟器的显示配置和音区配置示例。不同产品会选用不同的资源覆盖，移植时要对照实际构建目标，尤其要核对后排两个座位的编号顺序。

### 9.2 音区配置与音频策略

本文的动态混音路径使用 `audioUseDynamicRouting`。启用其他路由策略的产品还需检查 `audioUseCoreRouting` 和实际生效的音频策略引擎。Android 17 的[音区加载逻辑](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#2152)在功能开关和 HAL 能力具备时优先尝试从 AudioControl HAL 读取配置。未取得可用配置且存在配置文件时，服务再读取车载音频 XML。

采用 XML 的产品需要对齐两份配置。[车载音区配置](https://android.googlesource.com/platform/device/generic/car/+/f7883270a86b40fb7c3f11f2f755af4a43d0beef/emulator/multi-display/car_audio_configuration.xml#138)描述地址在音区中的用途。下例摘自 Z2 默认配置的第一个音量组。

```xml
<group>
    <device address="bus200_audio_zone_2">
        <context context="music"/>
    </device>
</group>
```

[音频策略配置](https://android.googlesource.com/platform/device/generic/car/+/f7883270a86b40fb7c3f11f2f755af4a43d0beef/emulator/audio/audio_policy_configuration.xml#320)中，相同地址必须有对应的输出设备端口和可到达的路由。下面列出本文三屏示例的核对项。

| 音区 | 乘员区 | 默认媒体地址 | 另一套媒体地址 |
| --- | --- | --- | --- |
| Z0 | 0 | `bus0_media_out` | 示例未配置 |
| Z1 | 1 | `bus100_audio_zone_1` | `bus110_audio_zone_1` |
| Z2 | 2 | `bus200_audio_zone_2` | `bus210_audio_zone_2` |

镜像设备 `bus1000_mirror_device` 另外声明在 `mirroringDevices` 中。它占用一个可分配的虚拟输出，座舱没有因此增加一名乘客或一块显示屏。

### 9.3 Audio HAL 与 DSP 的分工

Core Audio HAL 承接输出流和设备路由。AudioControl HAL 负责车载控制交互，可按实现支持音频焦点、设备衰减、增益通知和音区配置。镜像源与目标参数由车载服务走音频参数通道下发。仅实现 AudioControl HAL 的焦点回调，仍不足以让两副耳机收到镜像数据。

设备调试时，需要从 Android 的总线地址一直对到功放声道或耳机端点。两条逻辑总线如果在 DSP 内提前合并，Android 端看到的分区、焦点和音量组都可能正确，车内却仍然会串音。

### 9.4 系统接口与权限

第 5 至 7 节使用 [CarAudioManager 系统 API](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/car-lib/src/android/car/media/CarAudioManager.java#1106)。音区切换、共享审批和镜像管理需要 `android.car.permission.CAR_CONTROL_AUDIO_SETTINGS`。查询音量组、调节音量和[注册音量组事件](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#3385)需要 `android.car.permission.CAR_CONTROL_AUDIO_VOLUME`。平台将[这两项权限](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/AndroidManifest.xml#662)都设为 `signature|privileged`。普通媒体应用通过媒体会话、音频属性和焦点接口参与播放。

动态设备相关的 `isActive()`、`setAudioZoneConfigsChangeCallback()` 等接口在此源码基线带有 `android.car.feature.car_audio_dynamic_devices` 标记。集成时还需核对目标系统的功能开关与 SDK 接口，分别处理参数校验失败、资源占用和异步回调失败。

### 9.5 实车验证

以下为按场景设计的验证项目，尚未在具体车型上实测。

| 操作 | 系统侧观察 | 车内确认 |
| --- | --- | --- |
| 两个用户打开同一个播放器，中控代控副驾 | 比对用户、会话令牌、播放 UID 与暂停前后的状态 | 只有副驾暂停，驾驶员音乐仍在播放 |
| 后排给耳机和头枕设不同音量，再切回耳机 | 核对配置 ID、组增益索引与音量组变更事件 | 耳机恢复此前档位，面板显示当前设备的音量范围 |
| 播放中拔掉后排耳机 | 确认是否上报设备移除，记录当前配置与设备地址 | 检查是否按产品约定暂停、静音或切换输出，留意短暂外放 |
| 后排申请共享，分别执行拒绝、同意和停止 | 关联请求编号、审批回调、Z0 与 Z2 的媒体焦点和实际输出 | 拒绝后主区保持原播放，获批后媒体走主区，通话留在后排 |
| Z1 和 Z2 镜像，只调低 Z1 音量，随后 Z2 退出 | 比对两区音量组、目标端口增益和镜像关闭命令 | Z2 响度保持不变，驾驶员音乐不受影响。退出后两区可分别播放 |

在允许调试的系统上，可以在操作前后各保留一组快照。`media_session` 显示会话所属用户和播放状态，`audio` 用于查看焦点与策略，`media.audio_policy` 和 `media.audio_flinger` 用于核对输出与活动音轨。

```bash
adb shell dumpsys car_service
adb shell dumpsys media_session
adb shell dumpsys audio
adb shell dumpsys media.audio_policy
adb shell dumpsys media.audio_flinger
```

一条镜像请求收到 `APPROVED` 时，如果后排仍然无声，可对照同一时间段的三份记录。先看 Z2 是否在该镜像组内，再看播放音轨是否选中镜像输出，最后看底层接收的目标地址是否包含 Z2 当前媒体设备。三项都成立时，还需在 HAL、DSP 和耳机端实测信号与增益。

## 10. 参考资料

本文使用 AOSP `android17-release` 分支的本地检出版本。源码链接固定到对应仓库的提交，便于在后续版本中比对实现差异。

### 10.1 平台文档

- [多用户支持](https://source.android.com/docs/devices/admin/multi-user) 介绍可见后台用户与多显示屏配置。
- [多音区音频路由](https://source.android.com/docs/automotive/audio/audio-multizone-routing) 说明动态音区配置、主音区共享和多音区镜像的产品场景。
- [车载音频配置](https://source.android.com/docs/automotive/audio/audio-policy-configuration) 说明音频上下文、总线设备与音量组之间的关系。
- [车载音频焦点](https://source.android.com/docs/automotive/audio/audio-focus) 给出并发、独占和拒绝等焦点交互规则。

### 10.2 Android 17 源码与测试用例

| 复核内容 | 源码入口 |
| --- | --- |
| 不同用户的浏览源与播放源 | [CarMediaServiceTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/CarMediaServiceTest.java#293) |
| 跨用户浏览连接、控制器和会话销毁 | [MultidisplayMediaFragment](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/EmbeddedKitchenSinkApp/src/com/google/android/car/kitchensink/media/MultidisplayMediaFragment.java#539)、[MediaBrowserProxyService](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/EmbeddedKitchenSinkApp/src/com/google/android/car/kitchensink/media/MediaBrowserProxyService.java#246) |
| 切换配置时的互斥、焦点恢复与音量组变化 | [CarAudioServiceUnitTest 的配置切换用例](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#5193) |
| 共享审批、撤回及路由恢复 | [共享申请](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#3517)、[批准前后取消](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#3886) |
| 镜像源和目标参数、主音区限制与资源耗尽 | [镜像用例](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#4892) |

### 10.3 可编辑图源

- 架构模型（JSON）　[图 2 媒体控制与音频输出](images/mdma/sources/02-architecture.diagram.json) · [图 3 跨用户媒体访问](images/mdma/sources/03-media-proxy.diagram.json) · [图 5 动态路由和焦点分派](images/mdma/sources/05-zone-policy.diagram.json)
- 场景图（SVG）　[图 1 三屏座舱](images/mdma/sources/01-cabin.svg) · [图 6 独立播放](images/mdma/sources/06-endpoints.svg) · [图 7 后排输出切换](images/mdma/sources/07-zone-switch.svg) · [图 8 共享到主音区](images/mdma/sources/08-primary-cast.svg) · [图 10 乘客音区镜像](images/mdma/sources/10-zone-mirror.svg)
- 时序图（SVG）　[图 4 浏览连接与暂停](images/mdma/sources/04-control-sequence.svg) · [图 9 共享请求与停止](images/mdma/sources/09-cast-sequence.svg)
