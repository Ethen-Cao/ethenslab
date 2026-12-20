---
title: 功能域设计
type: topic-guide
status: unreviewed
publish: true
description: 按用户场景查找显示、媒体与电子后视镜设计，核对职责、接口和降级条件。
updated: '2026-12-19'
weight: 11
aliases:
- /android-automotive-os-dev/
- /android-automotive-os-dev/carservice/
- /android-dev/media/
url: /domains/
local_index: true
---

# 功能域设计

按用户场景查找显示、媒体与电子后视镜设计，核对职责、接口和降级条件。

## 后排音频恢复

做唤醒方案时，先分清乘员期望和系统能够恢复的状态。以下问题来自现有 AAOS 系列，供项目评审使用。

| 场景 | 需要产品确认的行为 | 如何验证 |
| --- | --- | --- |
| 唤醒后后排乘员和耳机均未变化 | 是否续播，恢复哪个音量和静音状态 | 记录休眠前后的乘员、音区、输出设备、播放位置和实际出声位置，分别检查主驾与后排 |
| 休眠期间耳机断开 | 暂停、提示重新选择或转为外放，哪一种符合隐私约定 | 对照已批准的策略检查切换瞬间和稳定后的真实输出，尤其留意公共扬声器是否短暂出声 |
| 唤醒后乘员变化，或音频服务重启 | 哪些播放和音量状态可沿用，哪些需要重新确认 | 比较用户绑定、路由、焦点和设备可用的先后顺序，再核对各音区的实际播放结果 |

**耳机断开后能否自动外放仍需项目决定。** 在 `android-16.0.0_r4` 中，[动态路由](../platform/audio/aaos/caraudio-06-dynamic-routing.md)描述默认配置的回退路径。是否允许将私人媒体送到公共扬声器，还取决于产品策略。审阅时先核对[音区与乘员映射](../platform/audio/aaos/caraudio-05-zones-users-and-occupants.md)，再对照[电源与服务恢复](../platform/audio/aaos/caraudio-23-power-and-recovery.md)和[集成验证方法](../platform/audio/aaos/caraudio-24-debugging-and-integration.md)。实车结果留在对应项目的验证记录中。

## 目录索引

- [摄像头与电子后视镜](camera/README.md)
- [显示与人机交互](display/README.md)
- [多媒体服务](media/README.md)
