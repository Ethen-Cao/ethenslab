---
title: 智能座舱中的 SOME/IP：协议、VLAN 与部署实践
type: architecture
status: reviewed
publish: true
description: 车速与车门状态共用一条车载以太网干线，分属不同 VLAN。Linux 负责服务发现、事件订阅和信号解码，Android 通过车辆属性向应用分发数据。
date: '2026-08-04'
updated: '2026-12-26'
tags:
- SOME/IP
- SOME/IP-SD
- 服务发现
- 车载以太网
- Automotive Ethernet
- VLAN
- Linux
- Android
- Virtualization
- IPC
url: /gunyah/someip-deployment-in-smart-cockpit/
attachments:
- attachments/someip-system.drawio
- attachments/someip-vlan.drawio
---

# 智能座舱中的 SOME/IP：协议、VLAN 与部署实践

## 1. 智能座舱通信架构

座舱通过 SOME/IP（Scalable service-Oriented MiddlewarE over IP）接收外域电子控制单元（Electronic Control Unit，ECU）发布的车辆信号。服务接口（Service Interface）定义数据含义和访问方式，服务发现（Service Discovery，SD）协议公布服务实例（Service Instance）及其网络端点（Network Endpoint）。

在这套双虚拟机（Virtual Machine，VM）参考设计中，车辆动态控制器提供车速，车身控制器提供车门状态，动力系统控制器提供挡位。三个 ECU 与车载通信终端（Telematics Box，T-Box）共用一条通往座舱的车载以太网（Automotive Ethernet）干线（Trunk）。高级驾驶辅助系统（Advanced Driver Assistance System，ADAS）的控制器通过独立链路传输视频和数据。

座舱板载交换机（On-board Ethernet Switch）将两路流量分别送至主机端口 A 和 B。端口 A 连接车辆网口 `net0`，转发时保留虚拟局域网（Virtual Local Area Network，VLAN）标签。端口 B 连接辅助驾驶网口 `net1`。

![整车交换机、座舱板载交换机与双虚拟机网络拓扑](images/someip-system.svg)

[查看高清 PNG](images/someip-system.png) · [下载网络拓扑图源（draw.io）](attachments/someip-system.drawio)

Linux 主虚拟机（Primary Virtual Machine，PVM）管理两个物理网口。通信中间件（Middleware）分别在 `net0.101` 和 `net0.202` 接收车速和车门状态通知。车辆服务代理（Vehicle Service Proxy）解码报文载荷（Payload），通过虚拟机套接字（Virtual Machine Socket，VSOCK）将信号送往 Android 客户虚拟机（Guest Virtual Machine，GVM）。车辆硬件抽象层（Vehicle Hardware Abstraction Layer，VHAL）将信号映射为应用可读的车辆属性（Vehicle Property）。

协议语义依据 AUTOSAR Foundation R25-11。拓扑、端口编号、服务名称、业务标识、网络配置和时序参数均为示例。

## 2. SOME/IP 服务模型

### 2.1 服务接口与实例

服务接口规定一组方法、事件和字段。一个服务接口可以有多个实例，每个实例通过一个或多个端点提供服务。车辆状态服务（Vehicle State Service）的接口版本为 `1.0`，车辆动态控制器提供实例 `0x0021`。在这组交互中，车辆动态控制器是服务端（Server），座舱是客户端（Client）。同一 ECU 可以同时提供本域服务并使用其他域的服务。

![车速字段的读取与通知使用 SOME/IP，事件组订阅使用 SOME/IP-SD](images/someip-stack.svg)

### 2.2 方法、事件与字段

| 接口元素 | 通信语义 | 车辆状态服务示例 |
| --- | --- | --- |
| 方法（Method） | 客户端发起一次操作。请求应答（Request/Response）方法返回结果，单向方法（Fire & Forget）不返回响应 | 车速读取方法返回服务端保存的当前值 |
| 事件（Event） | 服务端向订阅者发送通知（Notification），可按周期或条件触发 | 服务端每 20 ms 发送一次车速 |
| 字段（Field） | 表示有当前值的状态，可定义读取方法（Getter）、写入方法（Setter）和通知器（Notifier） | `Speed` 为只读字段，提供 Getter 和 Notifier，未定义 Setter |
| 事件组（Eventgroup） | 将一个或多个事件或字段通知器归入同一订阅单元 | `Speed` 事件组只包含车速通知器 |

车辆状态服务的服务标识（Service ID）为 `0x4210`。Getter 的方法标识（Method ID）为 `0x0011`，Notifier 的事件标识（Event ID）为 `0x8011`。二者共用车速值的编码，但有不同的消息标识。客户端订阅时使用事件组标识（Eventgroup ID）`0x0031`，服务端发送车速时使用事件标识 `0x8011`。事件组与事件的对应关系来自接口部署配置。

## 3. SOME/IP 报文与传输机制

### 3.1 报头与寻址

普通 SOME/IP 消息由 16 字节固定报头（Header）和可变长载荷组成。报头的多字节整数采用网络字节序（Network Byte Order），高位字节在前。[AUTOSAR SOME/IP 协议规范 §5.1](https://www.autosar.org/fileadmin/standards/R25-11/FO/AUTOSAR_FO_PRS_SOMEIPProtocol.pdf#page=19)

![SOME/IP 固定报头的字节偏移、字段宽度与 Length 计数范围](images/someip-header.svg)

| 字节偏移 | 字段 | 含义 |
| --- | --- | --- |
| 0–3 | `Message ID` | 高 16 位为 Service ID，低 16 位为 Method ID 或 Event ID。车速读取为 `0x42100011`，通知为 `0x42108011` |
| 4–7 | `Length` | 从 `Request ID` 起计至消息末尾，共 `8 + 载荷字节数`。消息总长为 `8 + Length` |
| 8–11 | `Request ID` | 高 16 位为客户端标识（Client ID），低 16 位为会话标识（Session ID）。应答沿用请求中的值 |
| 12–13 | `Protocol Version`、`Interface Version` | 各占 1 字节，分别表示协议版本和服务接口主版本 |
| 14–15 | `Message Type`、`Return Code` | 各占 1 字节。消息类型区分请求、通知、应答和错误等，返回码表示处理结果 |

普通业务报头没有实例标识（Instance ID）。客户端从 SD 通告或静态配置取得实例与传输协议、IP 地址、端口的绑定，收发双方结合端点和 Service ID 区分实例。

[AUTOSAR R25-11 §5.2.1.3（`PRS_SOMEIP_00163`）](https://www.autosar.org/fileadmin/standards/R25-11/FO/AUTOSAR_FO_PRS_SOMEIPProtocol.pdf#page=59) 对服务端和客户端的端口分配有不同要求。同一 ECU 提供同一服务的多个实例时，服务端必须为各实例分配不同端口号。客户端访问这些实例时可以共用一个本地端口。不同服务可通过 Service ID 区分，允许共用端口。

### 3.2 车速通知的编码

示例接口用 32 位有符号大端整数（Big-Endian Integer）表示车速，单位为 cm/s，前进为正，倒车为负。以下为一条完整的 SOME/IP 通知，不含外层网络报头、分段和附加保护字段。

```text
42 10 80 11  00 00 00 0C  00 00 00 00  01 01 02 00
00 00 04 E2
```

- `42 10 80 11` 对应车辆状态服务的车速通知器。载荷为 4 字节，`Length` 为 `0x0C`，整条消息共 20 字节。
- 通知的 Client ID 为零。示例的业务通知未启用会话管理（Session Handling），Session ID 也为零。请求应答方法另行分配会话标识。
- `01 01 02 00` 依次表示协议版本 1、接口主版本 1、`NOTIFICATION` 和 `E_OK`。
- 载荷 `00 00 04 E2` 解码为 `1250`，对应 `12.50 m/s`，即 `45 km/h`。

序列化（Serialization）规则由接口及其部署描述共同确定。两端须约定字段顺序、宽度、符号、字节序、数组长度编码、缩放比例和无效值。接口次版本参与服务发现，业务报头只携带主版本。接收端即使匹配了消息标识，也无法从这四个载荷字节推导出车速单位。

### 3.3 UDP、TCP 与分段

示例的车速读取和通知都使用用户数据报协议（User Datagram Protocol，UDP）。车速以固定周期更新，接收端可以在单次丢包后使用下一条有效样本。UDP 不保证送达或顺序，连续丢包需要独立的超时判定。

传输控制协议（Transmission Control Protocol，TCP）提供可靠有序的字节流（Byte Stream）。接收端按 `Length` 还原消息边界，一次读取可能只有半条消息，也可能包含多条消息。丢包重传会延迟后续数据交付。

当一条消息超过约定的 UDP 单包承载能力时，双方可配置 SOME/IP 传输协议（SOME/IP Transport Protocol，SOME/IP-TP）。发送端分段，接收端按偏移重组，并限制重组长度、并发数和等待时间。SOME/IP-TP 用于 UDP，传输方案还需考虑路径最大传输单元（Maximum Transmission Unit，MTU）。[AUTOSAR SOME/IP-TP §5.2.1.4](https://www.autosar.org/fileadmin/standards/R25-11/FO/AUTOSAR_FO_PRS_SOMEIPProtocol.pdf#page=60)

## 4. SOME/IP 服务发现机制

### 4.1 服务通告与事件组订阅

SOME/IP-SD 使用 UDP，示例采用端口 `30490`。SD 报文的 Message ID 为 `0xFFFF8100`，消息类型为 `NOTIFICATION`。载荷依次包含标志与保留位、条目数组长度、条目数组（Entries Array）、选项数组长度和选项数组（Options Array）。每个条目占 16 字节，通过索引和数量引用选项。一条 SD 消息可携带多个服务或订阅条目。

![车辆状态服务发现、车速事件组订阅及接受与拒绝分支](images/someip-deployment-in-smart-cockpit-m03.svg)

| 条目 | 发送方向 | 携带的信息 |
| --- | --- | --- |
| `FindService` | 客户端向组播组（Multicast Group）发送 | 所需服务、实例和版本的匹配条件。已有有效通告时可直接使用 |
| `OfferService` | 服务端周期组播，或按协议规则应答查找 | 服务、实例、主次版本、有效期及服务端业务端点 |
| `SubscribeEventgroup` | 客户端向服务端单播（Unicast） | 目标实例、主版本、事件组、请求的有效期和事件接收端点 |
| `SubscribeEventgroupAck` | 服务端向客户端单播 | 接受订阅并给出有效期。使用服务端组播交付时，提供相应的组播端点 |
| `SubscribeEventgroupNack` | 服务端向客户端单播 | 拒绝订阅，条目类型与确认相同，有效期为零 |

车速字段首次订阅成功后，服务端向客户端单播初始值（Initial Event），随后按接口约定周期发送通知。图中按逻辑顺序排列确认与初始值，两者使用不同的 UDP 端点，实际接收顺序可能变化。订阅确认只能证明对端已接受订阅，车速可用性还取决于有效载荷是否到达。

### 4.2 启动与续订

服务端在初始等待阶段（Initial Wait Phase）引入随机延时，分散多台 ECU 同时上电产生的通告。重复阶段（Repetition Phase）按配置次数重发，发送间隔逐次加倍。进入主阶段（Main Phase）后，启用周期通告的服务端按固定间隔发送 Offer。客户端收到匹配的 Offer 后停止重复查找，进入主阶段后不再周期性发送 Find。

服务通告和订阅各有独立的生存时间（Time to Live，TTL），单位为秒。客户端收到新的有效 Offer 后刷新服务有效期。有限期订阅需在到期前续订，服务端接受续订后更新订阅状态。TTL 为 `0xFFFFFF` 时，通告或订阅可持续到下次重启，期间仍可显式撤销。

| 条目类型 | TTL 大于零 | TTL 等于零 |
| --- | --- | --- |
| `0x01` | 通告服务 | `StopOfferService` 撤销服务 |
| `0x06` | 请求或续订事件组 | `StopSubscribeEventgroup` 取消订阅 |
| `0x07` | 接受订阅 | 拒绝订阅 |

SD 按源地址和目的地址分别记录单播、组播的会话状态。发送端重启后将重启标志（Reboot Flag）置 1，直到 Session ID 首次回绕才清零。接收端结合前后两次标志与 Session ID 判断对端是否重启，不能把每条置位通告都当成一次重启。识别到服务端重启后，客户端废弃该端的旧服务与订阅状态，按新通告重新绑定端点，并恢复仍有本地需求的订阅。[AUTOSAR SOME/IP 服务发现规范 R25-11](https://www.autosar.org/fileadmin/standards/R25-11/FO/AUTOSAR_FO_PRS_SOMEIPServiceDiscoveryProtocol.pdf#page=57)

## 5. 车载以太网与 VLAN

### 5.1 交换机端口与标签

整车交换机的 P1 和 P2 分别接入车辆动态控制器和车身控制器，入口帧均为无标签帧（Untagged Frame）。P3 连接座舱板载交换机，在同一条干线上传输带标签帧（Tagged Frame）。下图只展开车速与车门状态所在的 VLAN 101 和 VLAN 202。

![车辆状态服务通告从接入口 P1 进入 VLAN 101，经干线 P3 送至座舱，车身端口 P2 不接收该通告](images/someip-vlan.svg)

[查看高清 PNG](images/someip-vlan.png) · [下载 VLAN 转发图源（draw.io）](attachments/someip-vlan.drawio)

IEEE 802.1Q 的单个 VLAN 标签占 4 字节。前 16 位为标签协议标识（Tag Protocol Identifier，TPID），普通客户 VLAN 标签使用 `0x8100`。后 16 位为标签控制信息（Tag Control Information，TCI），包含 3 位优先级代码点（Priority Code Point，PCP）、1 位丢弃资格指示（Drop Eligible Indicator，DEI）和 12 位 VLAN 标识（VLAN Identifier，VID）。[IEEE 802.1Q 桥接与 VLAN 标准](https://1.ieee802.org/maintenance/p802-1q-rev/)

整车交换机将接入口（Access Port）P1 的端口 VLAN 标识（Port VLAN ID，PVID）设为 101。车辆状态服务通告从 P1 进入时，交换机将其归入 VLAN 101，按 VLAN 成员关系和组播转发表选择出口，从 P3 发出时附加 VID 101。P2 只属于 VLAN 202，不接收该帧。座舱板载交换机将带标签帧转发至主机端口 A，Linux 按 VID 将报文交给 `net0.101`。反向的订阅请求从 P3 带标签进入，交换机从 P1 发出时移除标签。

### 5.2 组播范围与跨网访问

VLAN 成员关系限定二层转发范围。在同一 VLAN 内，启用互联网组管理协议侦听（Internet Group Management Protocol Snooping，IGMP Snooping）的交换机根据组成员报告学习接收端口。动态成员表依赖查询器（Querier）和接收端持续更新。静态成员配置、未知组播处理策略和表项老化都会影响实际出口。[Linux 网桥组播转发机制](https://www.kernel.org/doc/html/latest/networking/bridge.html#multicast)

示例中，客户端在车辆网络加入 SD 组播组，车速业务通知按订阅端点单播。两条路径的目的地址和端口不同。即使 SD 组播可达，业务单播也可能被端口策略阻断。采用业务组播时，接收端还须加入对应业务组。

座舱在两个 VLAN 上各有本地端点，不在二者之间转发以太网帧。跨 VLAN 的单播访问由三层路由和访问控制列表（Access Control List，ACL）决定。普通单播路由不会自动传播 SD 组播。跨网发布服务可由网关在目标网络重新通告并代理业务，通告内的端点须能从目标网络到达。

### 5.3 优先级与带宽预算

交换机按服务质量（Quality of Service，QoS）策略为帧分配内部优先级，并选择出口队列（Egress Queue）。P1 收到的无标签帧没有 PCP，交换机采用端口默认优先级或入口分类结果，在 P3 添加标签时可按映射写入 PCP。排队时延取决于调度策略、同队列突发流量和链路速率。

以下按 IPv4 无选项、单层 VLAN 标签、每帧一条车速通知计算 P3 的单向链路占用。

| 组成 | 字节或等效字节时间 |
| --- | ---: |
| SOME/IP 报头与车速载荷 | 16 + 4 |
| UDP 与 IPv4 报头 | 8 + 20 |
| 带标签的以太网帧头与帧校验序列（Frame Check Sequence，FCS） | 18 + 4 |
| 前导码、帧起始定界符（Start Frame Delimiter，SFD）与最小帧间隙（Interframe Gap，IFG） | 8 + 12 |

从目的 MAC 地址到 FCS 共 70 字节。计入前导码、SFD 和帧间隙，一次发送占用 90 个字节时间。20 ms 周期对应每秒 50 帧，单路占用为 `90 × 8 × 50 = 36 000 bit/s`。若同一出口承载四份单播副本，占用为 144 kbit/s。组播在该出口只发一份时仍为 36 kbit/s，其他出口的占用按实际转发份数分别计算。以上未计入物理层编码、SD 收发及其他业务，启动期间的集中通告和初始值发送需单独评估。

## 6. SOME/IP 在座舱中的部署架构

### 6.1 服务与网络配置

车辆状态服务和车身控制服务分别部署在独立的 IPv4 子网。下表的单播地址来自 [RFC 5737 文档地址段](https://www.rfc-editor.org/rfc/rfc5737.html)，组播地址来自 [RFC 5771 文档组播地址段](https://datatracker.ietf.org/doc/html/rfc5771#section-9.2)。端口均为 UDP 端口。

| 配置项 | 车辆网络（Vehicle Network） | 车身网络（Body Network） |
| --- | --- | --- |
| 服务与数据 | Vehicle State Service，车速 | Body Control Service，车门状态 |
| Service ID / Instance ID | `0x4210` / `0x0021` | `0x4290` / `0x0032` |
| 接口主次版本 | `1.0` | `1.0` |
| 交换机接入口 / VID | P1 / 101 | P2 / 202 |
| 座舱子接口（Subinterface） | `net0.101` | `net0.202` |
| 座舱地址 | `192.0.2.20/24` | `198.51.100.20/24` |
| SD 组播端点 | `233.252.0.1:30490` | `233.252.0.2:30490` |
| 服务端业务端点 | `192.0.2.10:55110` | `198.51.100.10:55110` |
| 座舱事件接收端点 | `192.0.2.20:55120` | `198.51.100.20:55120` |

两个服务均使用 UDP 端口 `55110`，座舱按子网分别绑定本地套接字（Socket）。车辆状态服务在 Offer 中声明的端点 `192.0.2.10:55110` 接收 Getter 请求，应答返回请求的源地址和源端口。

座舱向 `192.0.2.10:30490` 单播发送 `SubscribeEventgroup`，在端点选项中声明 `192.0.2.20:55120`。服务端按该端点投递车速通知。事件接收端口与 Getter 请求的源端口相互独立。

### 6.2 Linux 通信进程与服务代理

Linux 在 `net0` 上为车辆网络和车身网络分别建立子接口 `net0.101` 与 `net0.202`。SOME/IP 路由进程（SOME/IP Router）在两个子接口上分别加入本域的 SD 组播组，维护服务实例、远端端点、事件组与本地订阅者之间的映射。

车速通知的目的地址 `192.0.2.20` 属于座舱本机。Linux 按 VID 将帧交给 `net0.101`，由 UDP 协议栈将报文交付本地端口 `55120` 上的套接字。路由进程按消息标识与订阅关系把车速载荷分发给本地代理。这条本机接收路径无需启用 [IP 转发（IP Forwarding）](https://www.kernel.org/doc/html/latest/networking/ip-sysctl.html)。

![车辆状态服务向 Linux 发布车速，服务代理经 VSOCK 将车速送入 Android 车辆属性链路](images/someip-deployment-in-smart-cockpit-inline-1.svg)

两个网络共用一个路由进程。该进程重启时，两个网络的服务绑定与事件组订阅都需要恢复。若中间件不支持多接口，或两个网络要求独立重启，可按网络部署多个路由进程，分配独立的监听地址、本地通信路径和资源配额。路由进程数与 VLAN 数量没有协议层的固定对应关系。

构建阶段，代码生成器依据接口描述和部署配置生成客户端代理（Proxy）、服务端骨架（Skeleton）及编解码代码。运行时，车辆服务代理使用生成的客户端接口，通过 Unix 域套接字（Unix Domain Socket，UDS）向路由进程注册，声明所需的服务实例和事件组。中间件分配的本地应用标识用于进程间通信（Interprocess Communication，IPC）寻址。部分实现会将它映射到 Client ID，普通 SOME/IP 报头没有独立的本地应用标识字段。

### 6.3 车速信号的跨虚拟机传输与属性映射

代理在 Linux 侧完成报文校验、车速解码和单位换算，再通过 VSOCK 传输车速值与有效状态。VSOCK 通过上下文标识（Context Identifier，CID）和端口寻址。跨虚拟机消息格式、断线恢复和信号超时由两端约定，VSOCK 地址与车载 IP 端点分开配置。[Linux VSOCK 接口](https://man7.org/linux/man-pages/man7/vsock.7.html)

Android 侧的 VHAL 后端将车速映射为 `PERF_VEHICLE_SPEED`，通过 Android 接口定义语言（Android Interface Definition Language，AIDL）定义的 Binder 接口上报属性事件。在 AOSP 的 AIDL 实现中，`CarService` 内部经 `AidlVehicleStub` 和 `VehicleHal` 转发事件，部署图省略了这两层。`PropertyHalService` 负责属性转换，`CarPropertyService` 按订阅关系分发，应用进程内的 `CarPropertyManager` 调用已注册的回调（Callback）。[AOSP VHAL](https://source.android.com/docs/automotive/vhal) · [CarPropertyService](https://android.googlesource.com/platform/packages/services/Car/+/refs/heads/main/service/src/com/android/car/CarPropertyService.java)

### 6.4 Android 虚拟网卡的单播路径

车载通信终端和动力系统控制器分别使用 `net0` 上另外两个 VLAN 子接口。两个子网的单播端点由示例配置静态指定，不依赖车速和车门状态服务的 SD 组播。

Android 的两块虚拟网卡（Virtual Network Interface）通过 `virtio-net` 与 Linux 侧的 [TAP 接口](https://docs.kernel.org/networking/tuntap.html) 相连。Linux 按路由和访问策略在 TAP 接口与对应的 VLAN 子接口之间转发 IP 报文。

| Android 访问路径 | Linux 侧处理 | 外域目标 |
| --- | --- | --- |
| 数据网卡（Data NIC） | 从 Data TAP 接收报文，经网络地址转换（Network Address Translation，NAT）从数据 VLAN 发出 | 车载通信终端 |
| 控制网卡（Control NIC） | 从 Control TAP 接收报文，按访问控制规则转发至动力系统 VLAN | 获准访问的动力系统单播端点 |

车速和车门状态通过 VSOCK 交付给 VHAL，不经过上述两块虚拟网卡。

## 7. 典型通信流程

### 7.1 读取车速字段

当代理需要主动取得一次车速时，路由进程使用当前实例绑定的端点发送 Getter 请求。该方法没有入参，请求只含 16 字节报头。服务端读取当前样本，将编码后的车速作为应答载荷。

![车速 Getter 请求与应答通过相同的 Request ID 关联](images/someip-deployment-in-smart-cockpit-m01.svg)

| 报文字段 | 请求 | 成功应答 |
| --- | --- | --- |
| 方向 | `192.0.2.20:55121` → `192.0.2.10:55110` | `192.0.2.10:55110` → `192.0.2.20:55121` |
| Message ID | `0x42100011` | `0x42100011` |
| Request ID | `0x002A0007` | `0x002A0007` |
| Message Type | `REQUEST`（`0x00`） | `RESPONSE`（`0x80`） |
| Length / 载荷 | 8 / 空 | 12 / `00 00 04 E2` |

Client ID 为 `0x002A`，Session ID 为 `0x0007`。本次调用中，客户端套接字使用临时端口（Ephemeral Port）`55121`。其他调用的源端口取决于客户端的套接字绑定。客户端按端点、消息标识和请求标识匹配待处理调用，校验消息类型和返回码后交付结果。超时后到达的旧应答不能完成后续调用。对具有写入副作用的方法，超时只能说明客户端未按时取得结果，重试策略取决于操作的幂等性（Idempotency）。

### 7.2 周期通知与 Android 属性订阅

示例中，Linux 代理启动后持续订阅外域车速。图中应用是 Android 侧首个订阅车速的客户端，`CarService` 因而向 VHAL 发起订阅。多个应用共享同一份外域数据，注册和注销监听无需逐一向 ECU 发送 SD 请求。

![已建立外域订阅后，Android 应用注册车辆属性监听并接收新车速](images/someip-deployment-in-smart-cockpit-m02.svg)

在支持可变更新率（Variable Update Rate，VUR）的 AOSP 实现中，`CarService` 按属性和区域合并应用的订阅请求。它取最高采样率（Sample Rate）和最小分辨率步长（Resolution），仅在全部订阅者均启用 VUR 时对底层订阅启用 VUR。合并参数未变化时，新增订阅者复用原有 VHAL 订阅。

一条 `0x42108011` 通知到达座舱事件端口 `55120` 后，路由进程将载荷交给代理。代理将 `1250 cm/s` 换算为 `12.50 m/s`。VHAL 更新车速值、属性状态和时间戳（Timestamp），再向 `CarService` 报告变化。应用收到的 [`PERF_VEHICLE_SPEED`](https://developer.android.com/reference/android/car/VehiclePropertyIds#PERF_VEHICLE_SPEED) 是以 m/s 表示的有符号浮点值，和仪表显示车速 `PERF_VEHICLE_SPEED_DISPLAY` 分属不同属性。

应用读取该属性需要 `Car.PERMISSION_SPEED` 权限。首次订阅时的回调可能报告当前值、不可用或错误状态。应用只在 [`CarPropertyValue`](https://developer.android.com/reference/android/car/hardware/CarPropertyValue) 的状态为 `STATUS_AVAILABLE` 时使用车速值。属性时间戳与 Android 的 `SystemClock.elapsedRealtimeNanos()` 使用相同时基。Linux 侧时间戳跨虚拟机传递时须先换算时基，示例报文本身不含 ECU 采样时间。

外域通知周期与应用的属性采样率独立配置。[`CarPropertyManager`](https://developer.android.com/reference/android/car/hardware/property/CarPropertyManager) 启用 VUR 时，可过滤数值和状态均未变化的重复事件。外域每秒发送 50 条通知，单个应用的回调次数可能更少。

对于可缓存属性，[`IVehicle.getValues`](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/main/automotive/vehicle/aidl/android/hardware/automotive/vehicle/IVehicle.aidl) 允许直接返回缓存（Cache）中的值。一次 Android 属性读取成功，不能据此推断车辆网络上发生过 Getter 调用。

## 8. 可靠性与安全边界

### 8.1 服务、订阅与信号有效性

| 状态 | 成立条件 | 失效与恢复 |
| --- | --- | --- |
| 服务可用 | 已匹配目标实例和版本，通告仍有效 | 撤销、过期或检测到重启后清理旧绑定，等待新通告 |
| 订阅有效 | 事件组已获确认，订阅仍在有效期内 | 拒绝或到期后停止依赖原订阅。按本地需求与退避策略重新申请 |
| 车速有效 | 已收到通过校验的样本，且未超过业务时限 | 样本超时后报告不可用。新样本通过校验后恢复 |
| 应用取得有效车速 | 跨虚拟机通道正常，VHAL 已有有效值，调用方具备读取权限 | 通道重连后重新同步当前状态。权限不足时拒绝访问 |

首次订阅获得确认时，如果尚未收到有效样本，车速仍为不可用。代理收到首条有效车速后才开始计算接收超时。此后每条有效样本重置计时。示例的发送周期为 20 ms，若连续 100 ms 未收到有效样本，代理将车速标为不可用。此时服务通告与订阅可能仍然有效。`0 m/s` 表示车辆静止，不能代替无效状态。

代理用本地单调时钟（Monotonic Clock）计算接收间隔。4 字节载荷未携带采样时间或业务序号，接收间隔只能反映本端多久未收到有效报文，无法判断源端是否一直重复旧值。业务序号可用于识别重复样本。若还需判定从采样到显示的时间是否超限，源端须提供采样时间，接收端须能将其换算到本地时基。

### 8.2 资源与访问控制

路由进程限制每个端点的并发请求数、订阅数、接收队列长度和分段重组开销。对于只关心当前值的车速消费者，队列积压时可以保留最新有效样本，同时保留失效与恢复状态变化。逐条审计的操作结果则需独立排队，记录拒绝、超时和丢弃次数。

交换机和主机按接口、源地址、目的地址、协议及端口限制访问。Getter 应答按请求的实际源端点放行。若客户端动态分配端口，主机可通过[连接跟踪（Connection Tracking）](https://netfilter.org/projects/nftables/manpage.html)识别应答报文。多个服务共用端口时，中间件还需按服务、实例、方法和事件组授权。Linux 本地代理校验 IPC 对端身份和订阅范围，Android 侧由车辆属性服务检查应用权限。

端到端保护（End-to-End Protection，E2E）按配置采用循环冗余校验（Cyclic Redundancy Check，CRC）、计数器和数据标识等检测传输错误、重复或丢失。对发送方真实性和消息新鲜度（Freshness）有要求时，可按系统设计部署安全车载通信（Secure Onboard Communication，SecOC）。这些机制各有独立的配置和报文开销，前述 4 字节车速示例未包含保护字段。[AUTOSAR E2E](https://www.autosar.org/fileadmin/standards/R25-11/FO/AUTOSAR_FO_PRS_E2EProtocol.pdf) · [AUTOSAR SecOC](https://www.autosar.org/fileadmin/standards/R25-11/FO/AUTOSAR_FO_PRS_SecOCProtocol.pdf)

## 9. 部署验证

### 9.1 正常通信路径

从 Linux 代理启动前开始记录整车交换机 P3 镜像口（Mirror Port）和 Linux 子接口的报文，保留干线的原始 VLAN 标签。车辆状态服务上线后，应用订阅车速。待应用收到有效的 `10.00 m/s` 后，台架将车速切换至 `12.50 m/s`，按 20 ms 周期持续发送，覆盖至少一个应用采样周期。下表为验收预期，未使用实车采集数据。

| 观测位置 | 预期结果 | 异常时的检查范围 |
| --- | --- | --- |
| 整车交换机 P3、座舱板载交换机与 Linux 子接口 | P3 镜像中车速帧带 VID 101、车身帧带 VID 202。Linux 在对应子接口收到数据 | 整车交换机入口 PVID、两级交换机的 VLAN 成员及出口标签、主机子接口 |
| SD 服务通告 | 车辆网络可见实例 `0x4210 / 0x0021`，版本 `1.0`，端点 `192.0.2.10:55110` | 组播成员表、收包接口、版本匹配和通告有效期 |
| SD 订阅 | 对 `0x0031` 的订阅声明 `192.0.2.20:55120`，确认条目的 TTL 大于零 | 目标实例、事件组、端点选项、订阅授权 |
| UDP 业务端口 | `55120` 收到 `0x42108011` 通知。Getter 应答返回请求的实际源地址和源端口，Message ID 与 Request ID 均匹配原请求 | 业务端口策略、回程路由、消息类型与长度 |
| Linux 路由进程和代理 | 本地订阅者收到 `00 00 04 E2`，代理输出 `12.50 m/s` 且状态有效 | 本地注册、接口版本、字节序和单位 |
| VSOCK 与 VHAL | 两端对同一车速样本的数值、单位和状态一致，VHAL 更新对应属性 | 通道连接、消息边界、属性映射和时间戳 |
| Android 应用 | 获得车速读取权限的订阅者收到有效的 `12.50 m/s` | 订阅参数、属性状态、权限和回调分发 |

Linux 可通过以下只读命令核对接口、组播成员、出接口选择和本地套接字。最后一条命令要求 `ss` 支持 VSOCK 地址族。VLAN 子接口收到的报文通常已完成解封装（Decapsulation）。即使在物理接口抓包，网卡硬件卸载（Hardware Offload）也可能影响标签的可见性。线上 VID 以保留原标签的干线镜像为准。

```bash
ip -d link show dev net0.101
ip -d link show dev net0.202
ip -4 addr show dev net0.101
ip route get 192.0.2.10 from 192.0.2.20
ip maddr show dev net0.101
ss -uan
ss -xan
ss -a -f vsock
```

### 9.2 失效与恢复

| 台架场景 | 预期行为 | 恢复条件 |
| --- | --- | --- |
| SD 正常，仅中断车速通知 | 服务与订阅仍有效。最后一次有效接收后满 100 ms，车速转为不可用 | 收到通过校验的新样本，恢复有效状态 |
| 服务端撤销服务后重新上线，业务端口变化 | 客户端清理旧端点，停止向旧端口发起调用 | 按新 Offer 更新端点，订阅成功并取得有效值 |
| Linux 路由进程重启 | 本地注册丢失，代理重新连接。恢复期间不将旧缓存标成新样本 | 重建本地注册、实例绑定和外域订阅 |
| VSOCK 中断，Linux 仍正常接收车速 | Linux 端订阅保持有效，Android 端按通道状态与本地超时标记属性不可用 | 重连并同步最新有效样本，应用收到恢复事件 |
| 车身服务使用有限 TTL，有效期内座舱未再收到该服务的 Offer | 车身服务通告过期，车辆网络的车速通知继续到达 | 车身服务重新通告并恢复对应订阅 |

座舱内的端到端时延（End-to-End Latency）从 Linux 收到车速报文起算，到应用收到对应的属性回调为止，不含外域采样和网络传输时间。测量时，台架依次发送互不重复的车速值，分别记录报文到达、代理输出、VHAL 更新和应用回调时刻。只有能关联到同一样本、且时间戳已换算到统一时基时，才可计算跨虚拟机时延。两个时钟域未同步时，分别报告各自的处理时长。
