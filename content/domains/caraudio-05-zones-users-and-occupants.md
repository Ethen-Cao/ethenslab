---
title: "AAOS Audio设计原理与应用 05 音区与多用户乘员映射"
description: "解释 audio zone、occupant zone、Android 用户和 UID 如何共同决定座舱播放归属。"
date: 2026-10-23T12:00:00+08:00
weight: 5
tags: ["Android", "AAOS", "Audio", "Android 16"]
ShowToc: true
TocOpen: true
draft: false
isCJKLanguage: true
url: "/android-automotive-os-dev/caraudio/05-zones-users-and-occupants/"
categories: ["音频与语音"]
series: "CarAudio"
source_baseline: "android-16.0.0_r4"
source_verified: "2026-12-09"
---

驾驶员听音乐，后排乘客看视频，两份声音都使用媒体用途，却应该互不抢占并到达不同设备。仅配置两组扬声器还不够：系统必须知道每个播放请求属于哪个用户，该用户关联哪个乘员区域，以及该区域使用哪一个音区。

AAOS 的多音区能力由多层映射共同构成。audio zone 表达音频管理边界，occupant zone 表达乘员位置及其关联资源，Android user 表达运行身份，UID 标识该身份下的应用。它们可能在界面上都对应“后排左侧”，但在代码和配置中不能互换。

## 一、结论：一条身份链，五个标识

一次播放的空间归属可以按下面的链查找：

```mermaid
flowchart LR
    UID[应用 UID] --> User[Android user]
    User --> Occ[occupant zone]
    Occ --> Zone[audio zone]
    Zone --> Config[current zone config]
    Config --> Group[volume group]
    Group --> Device[output device]
    UID -. 显式 UID 映射 .-> Zone
```

| 标识 | 主要含义 | 常见误用 |
|---|---|---|
| audio zone ID | 音频规则、组和输出的范围 | 当成座椅编号或用户编号 |
| occupant zone ID | 乘员位置与关联资源 | 当成音区的固定同义词 |
| user ID | Android 运行身份与设置归属 | 只看当前驾驶员而忽略乘客 |
| UID | 某用户下的应用身份 | 只使用包名判断跨用户播放 |
| zone config ID | 某音区的一套设备配置 | 当成一个新的乘员区域 |

这些数字在某个样例中可能恰好相同，但不存在普遍的等值约束。配置和日志应明确字段名称；一次缺少字段名的 `zone=1` 记录，可能无法判断是乘员区、音区还是显示相关区域。

## 二、源码地图

| 层 | 类/方法 | 作用 | 源码锚点 |
|---|---|---|---|
| 音区模型 | `CarAudioZone` | 音区、当前 config、音量组 | `packages/services/Car/service/src/com/android/car/audio/CarAudioZone.java:52` |
| 音区校验 | `CarAudioZone.validateZoneConfigs()` | 默认 config、组关系校验 | `.../CarAudioZone.java:167` |
| 配置模型 | `CarAudioZoneConfig` | 一套设备/组配置 | `.../CarAudioZoneConfig.java:59` |
| 解析 | `CarAudioZonesHelperImpl.parseAudioZone()` | 解析音区与 occupantZoneId | `.../CarAudioZonesHelperImpl.java:560` |
| 解析 | `parseOccupantZoneId()` | 建立 audio zone → occupant zone | `.../CarAudioZonesHelperImpl.java:630` |
| 乘员服务 | `CarOccupantZoneService` | 乘员区、用户、显示资源 | `packages/services/Car/service/src/com/android/car/CarOccupantZoneService.java:90` |
| UID 查询 | `getZoneIdForUidLocked()` | 显式 UID → 用户 → occupant → 主区 | `.../CarAudioService.java:3012` |
| 用户变化 | `handleOccupantZoneUserChanged()` | 乘员用户关系变化入口 | `.../CarAudioService.java:3907` |
| 用户更新 | `updateUserForOccupantZoneLocked()` | 清理/恢复音量、affinity、焦点 | `.../CarAudioService.java:3978` |
| 显式映射 | `setZoneIdForUid()` | UID 直接切区 | `.../CarAudioService.java:3046` |
| 设备关联 | `setUserIdDeviceAffinityLocked()` | 用户 → 设备集合 | `.../CarAudioService.java:3170` |
| 焦点分发 | `CarZonesAudioFocus.getAudioZoneIdForAudioFocusInfo()` | 焦点请求选择音区 | `.../CarZonesAudioFocus.java:276` |

## 三、音区模型先于用户绑定

Car 配置解析创建 `CarAudioZone`，并解析可选的 `occupantZoneId` 映射。主音区使用 `PRIMARY_AUDIO_ZONE`；其他音区不能占用该编号，解析器还验证音区 ID 唯一性。相关逻辑在 `CarAudioZonesHelperImpl.parseAudioZone()` 与 `parseOccupantZoneId()`，见 `CarAudioZonesHelperImpl.java:560` 与 `630`。

乘员映射不是每个音区都必须显式声明。字段存在时记录 audio zone → occupant zone 关系，并验证乘员区编号不重复；没有映射时，服务仍有默认处理分支。不能因为一个产品没使用 occupant 映射，就断言它没有音区模型。

每个音区包含一套或多套 `CarAudioZoneConfig`：

- 共享音区身份，但可使用不同输出设备，例如内置扬声器和耳机；
- 有且只有一套默认配置；
- 每套配置校验所属音区、音量组和设备关系；
- 切换 config 改变设备方案，不切换乘员或 Android user。

`CarAudioZone.validateZoneConfigs()` 在 `CarAudioZone.java:167`。第 22 篇会展开动态设备与 config 切换；本文只需区分“音区身份”和“当前设备方案”。

## 四、请求如何找到音区

`getZoneIdForUidLocked()` 的查找顺序是：

1. `mUidToZoneMap` 中存在显式 UID 映射 → 直接返回；
2. 否则按 UID 的用户查找 occupant zone；
3. 由 occupant zone 获取 audio zone；
4. 仍无有效结果 → 回退 `PRIMARY_AUDIO_ZONE`。

见 `CarAudioService.java:3012`。因此，未知映射可能表现为“声音进入主区”，而不是创建播放失败。

回退行为便于基本播放继续工作，却会掩盖集成缺陷。例如，后排应用误运行在驾驶员用户下时，媒体轨道可能正常出声，只是来自前排。此时修改后排 bus 增益不会解决问题；应首先检查 UID 的用户部分以及 occupant 关联。

焦点分发也要选择音区。`CarZonesAudioFocus.getAudioZoneIdForAudioFocusInfo()` 根据请求选择 zone，见 `CarZonesAudioFocus.java:276`。内部属性 bundle 若携带有效的指定音区信息，可影响焦点分发；普通应用不能只设一个 zone 数字就自动获得对应物理路由。

**焦点区域和数据路由必须一致。** 把焦点请求送到后排，而实际播放器仍按主区路由，可能造成“后排规则允许并发，前排却同时听见两份媒体”。系统扩展指定音区机制时，必须同时说明播放设备如何确定。

## 五、用户变化如何更新音频状态

当乘员用户关系变化，`CarOccupantZoneService` 触发 `CarAudioService.handleOccupantZoneUserChanged()`，见 `CarAudioService.java:3907`。服务读取驾驶员和各乘员区域的用户，对已配置映射的音区逐一调用 `updateUserForOccupantZoneLocked()`，见 `CarAudioService.java:3978`。

更新不是只改一张 `zoneId → userId` 表。它至少涉及：

- 处理主区媒体分享和镜像关系；
- 删除旧用户的 device affinity；
- 为新用户建立适用的设备关联；
- 恢复该用户的音量组设置；
- 更新焦点相关用户设置；
- 重置激活状态；
- 主区可能恢复用户的前后/左右声场平衡。

```mermaid
sequenceDiagram
    participant Occ as CarOccupantZoneService
    participant CAS as CarAudioService
    participant Policy as AudioPolicy
    participant Zone as CarAudioZone
    participant Focus as CarZonesAudioFocus
    Occ-->>CAS: 乘员用户关系变化
    CAS->>CAS: 读取区域与用户映射
    CAS->>CAS: 清理该区域分享/镜像关系
    CAS->>Policy: 移除旧用户 device affinity
    CAS->>Policy: 为新用户设置适用 affinity
    CAS->>Zone: 恢复新用户音量组设置
    CAS->>Focus: 更新音区关联用户设置
    CAS->>CAS: 保存映射并重置激活状态
```

顺序有实际意义：若先恢复新用户音量、却仍保留旧用户路由，新状态可能作用在错误播放上；若忘记撤销镜像，旧用户的分享关系可能继续影响设备。用户切换应作为跨焦点、路由和音量的状态迁移来验证。

## 六、用户 affinity 如何进入路由

动态路由路径中，服务调用 `AudioPolicy.setUserIdDeviceAffinity`，把用户关联到允许使用的设备集合。入口是 `setUserIdDeviceAffinityLocked()`，见 `CarAudioService.java:3170`；它会检查音频服务状态与 routing policy 是否可用。

affinity 不是“无论用途都强制播放到单一设备”：

- 一个音区可能包含音乐、导航、通话等多个设备；
- 用户关联的是设备集合，具体请求仍要经过属性与策略选择；
- 只记录“用户默认扬声器”会遗漏同一用户不同用途分路的事实；
- 共享主区媒体或镜像场景可能临时扩展设备集合，排查时要检查请求生命周期。

## 七、显式 UID 映射与乘员映射不能叠加

`setZoneIdForUid()` 是另一种控制入口，要求 `CAR_CONTROL_AUDIO_SETTINGS` 权限、非 legacy 模式，并明确要求 occupant 映射未启用。代码注释说明 uid 与 occupant zone 映射不能同时使用，见 `CarAudioService.java:3046` 中的 `requiredOccupantZoneMappingDisabledLocked()`。

产品应先决定采用哪种归属模型，再选择控制方式。UID 切区也不是单纯写 Map：

- 当 UID 已有显式音区映射时，服务先取出原区的焦点持有者与等待者；
- 先移除等待者，再移除持有者，避免等待者在持有者移除时被意外恢复；
- 修改设备关联后，按“先等待者、后持有者”的顺序在新音区恢复；
- 目标区仍可能存在其他声音，恢复请求必须经过目标区规则。

相关顺序在 `setZoneIdForUid()` 的 3081–3092 行附近。不能把“移动应用到另一音区”理解为无条件保留原区的一切播放权利。系统控制界面应等待操作结果，并通过当前状态确认最终归属。

## 八、多音区与多焦点、多音量的关系

两个音区中的媒体可以各自持有焦点，因为它们由不同音区的 `CarAudioFocus` 管理。这里的隔离来自请求归属，而不是把媒体用途扩展成“前排音乐”“后排音乐”等大量新 usage。保持用途稳定、以空间维度隔离，是多用户架构能够扩展的重要原因。

音区边界不是物理声学隔离的保证。若两区最终连接到相同物理扬声器，或硬件路由配置错误，逻辑上各自持有焦点仍可能听到混音。逻辑模型负责决策边界，硬件设计负责输出边界，验收时二者都要检查。

播放音区也不自动解决录音隔离。输入设备归属、录音权限和并发录音策略有独立机制，见[录音与隐私]({{< relref "/domains/caraudio-17-capture-and-privacy.md" >}})。

## 九、可复现的双音区实验

1. 驾驶员用户与后排用户分别启动同一测试媒体应用，两份轨道都声明 `MEDIA`。
2. 先独立播放，确认各自设备；再同时播放，检查两区焦点列表均存在对应请求。
3. 只调整后排音量，观察驾驶员组不受影响；停止一侧，确认另一侧保持。
4. 执行用户退出与替换：新用户进入后检查音量是否按设计恢复，旧用户的分享/镜像是否清理，旧 UID 的轨道是否仍有有效路由。
5. 插拔后排动态设备，验证变化的是当前 output config，而不是错误修改 occupant 映射。

每一步都保存操作前后的四种身份：user ID、UID、occupant zone ID、audio zone ID，以及当前 config/设备集合。只有同时播放成功，不能证明音量隔离；只有音量条独立，也不能证明物理输出隔离。

## 十、观测与失败矩阵

| 观察对象 | 命令/入口 | 看什么 |
|---|---|---|
| 音区/用户映射 | `adb shell dumpsys car_service` | zone、occupant 映射、当前 config、volume group |
| 当前用户 | `adb shell am get-current-user` | 前台/当前用户 |
| 应用 UID | `adb shell dumpsys package <pkg>` / `ps -A` | 包名对应的 UID、运行用户 |
| 焦点区域 | `dumpsys audio` + `dumpsys car_service` | 焦点请求所在 zone |
| 设备关联 | `dumpsys media.audio_policy` | mix/output/device、用户 affinity 结果 |

| 症状 | 第一证据 | 更可能的层 | 下一步 |
|---|---|---|---|
| 后排视频从前排出声 | 播放 UID、用户、occupant 映射 | 身份链 | 查 UID 用户部分与 occupant 关联 |
| 用户切换后音量继承上一位乘客 | 音量设置恢复日志 | 用户更新 | 查 `updateUserForOccupantZoneLocked` |
| 切换用户后声音错位 | zone/user 映射 | 音区 | 查 `handleOccupantZoneUserChanged` 与 affinity |
| 分享结束后仍串音 | 镜像/分享请求生命周期 | 共享状态 | 查请求清理与 affinity 回收 |
| audioserver 重启后串区 | 初始化时现有用户处理 | 恢复 | 查 `mHandler.post(this::handleOccupantZoneUserChanged)` 与重注册 |
| 显式 UID 映射不生效 | occupant 映射是否启用 | 配置模型 | `setZoneIdForUid()` 要求 occupant 映射未启用 |

## 十一、常见误区

- **把 occupant zone 当成 audio zone**：两者可以有关联，但不是同一个 ID。
- **只看包名判断用户**：同一包在不同用户下 UID 不同。
- **把显示屏位置当成音频位置**：窗口在后排屏，不代表轨道在后排 zone。
- **把主区回退当成正常**：回退能让声音出来，但可能掩盖用户/乘员配置错误。
- **把逻辑隔离当成声学隔离**：共享扬声器或硬件路由错误仍会串音。
- **把音区切换当成用户切换**：config 切换改变设备方案，不改变 user/occupant。

## 十二、小结

多音区的核心是一条身份链：UID → user → occupant zone → audio zone → zone config → volume group → device。`getZoneIdForUidLocked()` 提供显式 UID、用户/乘员和主区回退三种路径；用户变化会同时影响分享、镜像、affinity、音量和焦点。把这些状态作为一次跨层迁移来验证，才能避免“界面位置正确、声音归属错误”。

<!-- series-navigation -->
## 系列导航

[系列目录]({{< relref "/domains/caraudio-guide.md" >}})

[上一篇：声音的语义模型]({{< relref "/domains/caraudio-04-audio-attributes-and-contexts.md" >}})

[下一篇：动态音频路由]({{< relref "/domains/caraudio-06-dynamic-routing.md" >}})