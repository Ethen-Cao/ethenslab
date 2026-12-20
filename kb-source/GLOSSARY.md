---
title: 座舱工程术语表
description: 常见缩写、适用语境和对应的工程文档。
weight: 120
type: glossary
status: unreviewed
publish: true
updated: '2026-12-19'
---

# 座舱工程术语表

| 缩写 | 含义 | 阅读入口 |
| --- | --- | --- |
| AAOS | Android Automotive OS，运行在车载硬件上的 Android 系统。 | [AAOS 车载音频机制与集成导读](platform/audio/aaos/README.md) |
| AVM | Around View Monitor，全景环视。多路图像的传输布局和最终拼接算法需分别确认。 | [环视摄像头虚拟化架构与图像交付](platform/virtualization/camera-virtualization-architecture.md) |
| DRM | 媒体播放中的数字版权管理。显示驱动语境也可能指 Direct Rendering Manager。 | [Chromium + Android Widevine：L1/L3 选择与视频播放架构](platform/media/chromium-drm.md) |
| HAB | Hypervisor Abstraction，本文档中的跨虚拟机通信与内存共享接口。 | [HAB 通信机制与原理](platform/virtualization/hab-communication-mechanism.md) |
| HAL | Hardware Abstraction Layer，隔离系统框架与硬件实现的接口。 | [AAOS 车载音频 14 · AudioControl HAL 的车载控制契约](platform/audio/aaos/caraudio-14-audio-control-hal.md) |
| HDCP | High-bandwidth Digital Content Protection，数字显示链路内容保护。 | [Android HDCP 级别查询与 DSI、DP 显示接口](platform/graphics/hdcp-level-and-display-interfaces.md) |
| PVM / GVM | 平台主虚拟机与客户虚拟机。具体职责以项目的设备归属和系统拓扑为准。 | [虚拟化与跨域通信](platform/virtualization/README.md) |
| SOME/IP | Scalable service-Oriented MiddlewarE over IP，车载网络中的面向服务通信协议。 | [智能座舱中的 SOME/IP：协议、VLAN 与部署实践](architecture/someip-deployment-in-smart-cockpit.md) |
| STR | Suspend to RAM，保留内存状态的休眠方式。 | [AAOS 车载音频 23 · 电源策略与服务恢复](platform/audio/aaos/caraudio-23-power-and-recovery.md) |
| VMM | Virtual Machine Manager，在此指虚拟机生命周期管理服务。 | [Gunyah VMM 服务](platform/virtualization/vmm/README.md) |
