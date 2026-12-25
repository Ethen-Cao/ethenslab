---
title: 智能座舱仪表通信架构
type: architecture
status: unreviewed
publish: true
description: QNX 接入外域行车信息与板载 MCU 帧，分别向本地仪表和 Android 分发。车速、实际挡位与跟车时距档位各有独立的更新条件和失效状态。
date: '2026-09-16'
updated: '2026-12-25'
tags:
- 仪表
- 跨域通信
- 车辆信号
- QNX
- Android
- Instrument Cluster
- SOME/IP
- SHM
- VSOCK
- VHAL
url: /qnx/instrument-communication-architecture/
---

# 智能座舱仪表通信架构

外域电子控制单元（Electronic Control Unit，ECU）通过车载以太网（Automotive Ethernet）发送行车信息，板载微控制器（Microcontroller Unit，MCU）通过串行外设接口（Serial Peripheral Interface，SPI）传送车辆数据帧。QNX 车辆通信服务接收两路数据，向本地仪表（Instrument Cluster）发布车速、挡位和跟车时距等显示状态。

同一条行车通知在 QNX 内部分流。以实际挡位为例，仪表分别接收挡位值和挡位状态。Android 接收行车通知的原始载荷（payload），从中解析实际挡位并更新车辆属性（vehicle property）。仪表显示不依赖 Android 服务就绪。

## 1. 总体架构

座舱域控制器（Cockpit Domain Controller）内的片上系统（System on Chip，SoC）运行 QNX 宿主系统（Host）和 Android 客户虚拟机（Guest Virtual Machine，GVM）。板载 MCU 独立于 SoC 上的两个操作系统。

![外域行车信息在 QNX 分为两路，板载 MCU 独立传送跟车时距请求帧](images/instrument-communication-topology.svg)

外域行车信息采用基于 IP 的可扩展面向服务中间件（Scalable Service-Oriented Middleware over IP，SOME/IP）传输。SOME/IP 路由服务负责服务发现（Service Discovery，SD）和网络消息路由。MCU 网关负责与板载 MCU 交换数据，按帧号向本地订阅者分发。

图中的 `SignalHub`、`McuBridge` 和 `ClusterUI` 分别代表车辆通信服务、MCU 网关和仪表进程，均为功能别名。

![QNX 与 Android 组件架构，箭头表示车辆数据上报方向](images/instrument-communication-architecture-inline-1.svg)

`SignalHub` 通过共享内存（Shared Memory，SHM）向 `ClusterUI` 发布本地主题（topic），通过虚拟机套接字（Virtual Machine Sockets，VSOCK）将行车通知送到 Android 车辆硬件抽象层（Vehicle Hardware Abstraction Layer，VHAL）。

## 2. 车辆信号接入

### 2.1 外域行车信息服务

外域 ECU 将表显车速、实际挡位和换挡模块故障等级等字段封装在同一条字段通知（field notification）中。接收端先通过服务发现定位服务实例，再按事件组（event group）建立订阅。

| 阶段 | 标识 | 用途 |
| --- | --- | --- |
| 服务发现 | 服务标识（Service ID）与实例标识（Instance ID） | 在服务通告中匹配所需的行车信息服务实例 |
| 订阅 | 事件组标识（Eventgroup ID） | 选择该实例中需要接收的一组事件 |
| 通知分发 | 事件标识（Event ID） | 在收到的通知中识别行车信息，交给对应的处理模块 |

`SignalHub` 在服务可用后发起订阅。订阅结果回调（callback）报告对端是否接受订阅。首条行车通知到达后，接收端才有可供解码的载荷。

![行车信息服务发现、事件组订阅与首包或变化包的处理时序](images/instrument-communication-architecture-m01.svg)

### 2.2 板载 MCU 帧

`SignalHub` 与 `McuBridge` 建立本地会话（session），汇总各模块需要的帧号，去重后统一订阅。`McuBridge` 校验收到的 SPI 数据块，提取通道号、帧号、长度和数据，再按帧号查找订阅者。首帧、帧数据变化或强制转发标志置位均可触发分发。

![MCU 网关按帧号分发数据，CAN 解析器提取跟车时距信号](images/instrument-communication-architecture-m02.svg)

以自适应巡航控制（Adaptive Cruise Control，ACC）的跟车时距（time gap）为例，控制器局域网（Controller Area Network，CAN）解析器按信号矩阵（signal matrix）从请求帧中提取显示请求和时距档位。时距模块结合电源模式和信号有效性计算显示结果，仪表据此请求显示或撤销时距卡片。

## 3. QNX 车辆通信服务

### 3.1 行车通知的分流

`SignalHub` 对整包通知和单个显示字段分别进行变化检测。例如，实际挡位变化会触发整包转发。如果有效车速的原始码保持不变，仪表只需更新挡位，不会收到重复的车速消息。

| 输出 | 传输路径 | 消息内容 | 接收端 |
| --- | --- | --- | --- |
| 原始行车通知 | VSOCK | 状态头和完整的行车载荷，超时时只含状态头 | Android VHAL 通信后端 |
| 仪表行车主题 | SHM | 单个显示值、有效性和消息元数据 | QNX 仪表行车模块 |

每次收到行车通知，服务先刷新接收时间，再比较报文。首包、长度变化或业务载荷变化都会触发处理。对长度相同的正常报文，比较范围跳过端到端保护头（End-to-End Protection Header，E2E Header）。仅保护头变化时，两路均不重复发布。

`SignalHub` 先请求跨系统转发，再对待处理的载荷进行反序列化（deserialization），分别处理车速和挡位。即使本地解码失败，原始通知的转发请求也已发出。本地解码结果无法说明 Android 是否收到或成功解析了这条通知。

### 3.2 仪表主题的数据格式

仪表主题使用 JSON 编码，消息包含业务值、有效性（validity）、相对值或绝对值标志、时间戳（timestamp）及扩展信息。时间戳记录消息构造时刻，与外域 ECU 的原始采样时刻有别。

车速主题同时传递数值和有效性。数值为零且有效时表示车辆静止，数值为零且无效时表示车速不可用。挡位状态主题的业务值可以表示故障，因此一条有效的挡位状态消息也可能要求仪表显示故障。

## 4. QNX 仪表进程间通信

`SignalHub` 和 `ClusterUI` 各自加载进程间通信（Interprocess Communication，IPC）库，图中以 `libmsgbus.so` 作为该库的别名。两个进程分别创建发布端和订阅端，通过 SHM 传递主题消息。

![车速主题经发布端和订阅端的通信库实例送达仪表行车模块](images/instrument-communication-ipc.svg)

仪表初始化时，行车模块向消息分发器登记关注的主题，接收节点建立底层订阅。消息到达后，接收节点将处理任务投递到执行线程。分发器按主题查找观察者（observer），再将车速消息交给行车模块。

![仪表注册车速主题，收到消息后异步分发并按有效性更新界面绑定](images/instrument-communication-architecture-m03.svg)

车速有效时，行车模块将数值限制在仪表量程内，更新显示值并停止闪烁。车速无效时，模块将数值清零并启动闪烁。界面绑定（data binding）层接收状态变化后，画面还需经过主线程处理和显示刷新才会呈现在屏幕上。

## 5. QNX 与 Android 跨系统通信

### 5.1 原始通知封装与路由

`SignalHub` 在 SOME/IP 载荷之外附加状态头。正常通知保留完整载荷，包括本地比较时跳过的 E2E 头。超时通知只携带状态头，接收端据此区分通信中断和正常报文中的无效字段。

跨系统路由按主题选择传输通道。QNX 作为 VSOCK 宿主端，Android VHAL 通信后端订阅行车通知。双方完成会话握手（handshake）和节点信息交换后传输业务消息。

### 5.2 车辆属性与应用订阅

图中的 Android 侧采用 VHAL 2.0，以硬件抽象层接口定义语言（HAL Interface Definition Language，HIDL）描述车辆接口。通信后端、属性存储和事件分发位于同一个 VHAL 进程。

整车厂（Original Equipment Manufacturer，OEM）通信后端解析行车通知并生成车辆属性值。VHAL 成功更新属性存储后，将属性事件放入队列，按客户端的订阅关系批量分发。

| 客户端 | 服务内的处理 | 应用接收方式 |
| --- | --- | --- |
| Android 车载服务（CarService） | 接收 VHAL 事件并按属性分发给对应的处理模块 | 应用通过标准车辆属性管理器（CarPropertyManager）接收已订阅的事件 |
| OEM 车控服务 | 将应用属性标识映射为 VHAL 属性标识，收到事件后反向转换 | 应用通过 OEM 属性接口接收已订阅的事件 |

以实际挡位为例，应用首次订阅时，OEM 车控服务向 VHAL 建立对应的属性订阅。此处的属性订阅、VHAL 后端的 VSOCK 主题订阅和 QNX 侧的 SOME/IP 事件组订阅分别建立。

![Android 实际挡位的属性订阅、正常更新与超时状态传播](images/instrument-communication-architecture-m04.svg)

## 6. 典型信号的端到端处理

### 6.1 表显车速

车速有效时，`SignalHub` 先对原始码限幅（clamping），再换算并取整。发布条件取决于限幅后的原始码，仪表显示的是换算后的整数。两个不同的原始码可能对应同一个表显值。

| 有效车速样本的变化 | 车速主题 | 仪表读数 |
| --- | --- | --- |
| 首个有效样本表示静止 | 发布有效零速 | 0 km/h |
| 车速维持在 60 km/h，仅实际挡位变化 | 车速原始码未变，抑制重复发布 | 保持 60 km/h |
| 原始码变化，换算后仍取整为 60 km/h | 再次发布车速 | 保持 60 km/h |
| 两次输入均超过上限，限幅后相同 | 后一次不重复发布 | 保持量程上限 |

本地表显车速经 SHM 送达仪表。Android 侧存在车速属性映射，但尚未确认该本地主题到 Android 订阅端的转发路径。

### 6.2 实际挡位

QNX 仪表分别接收挡位值、挡位状态和超时标记。Android VHAL 从原始行车通知中提取实际挡位，按变化上报属性事件。

| 输入条件 | QNX 仪表侧 | Android VHAL 侧 |
| --- | --- | --- |
| 挡位有效且编码合法 | 首次有效、挡位码或有效标志变化均可触发挡位值发布 | 更新实际挡位属性 |
| 挡位码无效 | 挡位状态置为不显示，不发布新的挡位值 | 以无效编码表示本次字段异常 |
| 通信超时 | 挡位状态置为故障，另行上报超时标记 | 已有缓存时保留旧值，更新时间戳，并将属性状态置为不可用（UNAVAILABLE） |

换挡模块报告严重故障时，仪表侧可同时收到故障状态和合法的挡位值。通信超时则可能使 Android 继续保留最后一次的挡位数值。例如，超时前车辆处于 P 挡，缓存中仍可读到 P 挡，但该属性已不可用，无法据此判断车辆当前挡位。

### 6.3 跟车时距档位

时距模块读取显示请求和时距档位。任一信号读取失败时，模块结束本轮处理，不发布新结果。

两个信号均读取成功时，只有电源处于开启状态、显示请求已置位、档位合法且两个信号均未超时，模块才采用输入档位。其余情况下，计算结果为撤销显示请求。

时距模块仅在计算结果变化时发布主题。仪表收到有效档位后更新文字并请求显示时距卡片。卡片能否出现在屏幕上由卡片仲裁器（card arbiter）决定。

## 7. 通信初始化与生命周期

### 7.1 启动依赖

QNX 系统启动与监控器（System Launch and Monitor，SLM）管理通信服务和仪表进程。服务进程启动、协议订阅建立和首个有效样本到达是三个独立事件。

| 阶段 | 启动行为 |
| --- | --- |
| 通信服务启动 | `SignalHub` 的启动依赖包括 MCU 网关和 SOME/IP 路由服务 |
| 信号处理初始化 | 车辆通信服务建立 IPC 节点，初始化信号输入、超时管理、CAN 解析器、信号处理模块和 SOME/IP 客户端 |
| 仪表启动 | `ClusterUI` 可独立启动或异常重启，主题订阅与上游首包到达的先后顺序不固定 |
| Android 服务启动 | VHAL 注册车辆接口，车载服务连接 VHAL 后按需订阅属性 |

### 7.2 重新订阅与缓存补发

外域行车信息服务恢复可用后，`SignalHub` 重新发起事件组订阅。仪表进程重启后也需要重建本地主题订阅。普通发布路径不保证新加入的订阅者立即收到上一次发布的值。

Android 通信就绪后，QNX 会补发部分已缓存的信号。行车通知的整包去重缓存与补发缓存分开管理。车速主题和行车信息原始通知均不在这条补发路径中。

## 8. 通信超时与恢复

`SignalHub` 注册行车通知的超时监测时，以单调时钟（monotonic clock）记录计时起点。接收端每次收到通知时刷新计时，车速与实际挡位共用这条通知的超时判定。检查线程周期性比较经过时间与超时门限，实际报告时刻还受轮询相位和线程调度影响。

| 输入或状态变化 | QNX 仪表侧 | 跨系统原始通知 |
| --- | --- | --- |
| 周期通知持续到达，业务载荷相同 | 保持已有状态，接收计时持续刷新 | 抑制重复通知 |
| 业务载荷变化，车速标记为无效 | 发布无效零速，下次有效车速按首个样本处理 | 转发完整通知，保留原始字段 |
| 新载荷反序列化失败 | 本次不更新本地字段，接收时间已刷新 | 已请求转发该载荷 |
| 行车信息首次超时 | 发布无效零速，挡位状态置为故障 | 发送仅含状态头的超时通知 |
| 超时后恢复，载荷与中断前相同 | 重新处理车速与实际挡位，按有效性发布 | 超时时已重置去重依据，恢复首包重新转发 |

启动后始终没有收到首包也会触发超时。匀速行驶时，只要行车通知持续在门限内到达，即使仪表长时间没有收到新的车速主题，通信仍可保持正常。
