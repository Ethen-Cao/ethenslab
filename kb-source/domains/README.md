---
title: 功能域设计
type: topic-guide
status: unreviewed
publish: true
description: 按用户场景查找显示、媒体与电子后视镜设计，核对职责、接口和降级条件。
updated: '2026-12-21'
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

车辆唤醒后，后排能否继续播放取决于当前乘员、耳机连接状态和外放授权。

| 场景 | 需要产品确认的行为 | 如何验证 |
| --- | --- | --- |
| 唤醒后后排乘员和耳机均未变化 | 是否续播，恢复哪个音量和静音状态 | 记录休眠前后的乘员、音区、输出设备、播放位置和实际出声位置，分别检查主驾与后排 |
| 休眠期间耳机断开 | 暂停、提示重新选择或转为外放，哪一种符合隐私约定 | 对照已批准的策略检查切换瞬间和稳定后的真实输出，尤其留意公共扬声器是否短暂出声 |
| 唤醒后乘员变化，或音频服务重启 | 哪些播放和音量状态可沿用，哪些需要重新确认 | 比较用户绑定、路由、焦点和设备可用的先后顺序，再核对各音区的实际播放结果 |

采用 8397 双音区蓝牙方案时，可参照 [A2DP 运行时核验](../platform/audio/8397-a2dp-architecture.md#运行时核验)，对比休眠前后耳机连接、播放器绑定和实际输出设备。

## 目录索引

- [摄像头与电子后视镜](camera/README.md)
- [显示与人机交互](display/README.md)
- [多媒体服务](media/README.md)
