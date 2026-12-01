+++
date = '2026-11-11T17:40:00+08:00'
draft = false
title = 'Android 16 网络流量计量：eBPF 计费机制与平台落地'
description = '基于 Android 16（25Q4）源码，解析 cgroup v2 + eBPF 逐包归属、A/B 双缓冲换图、NetworkStatsService 分桶持久化、统计口径边界及 8397 座舱平台落地路径。'
weight = 10
url = "/android-dev/network/android16-network-traffic-accounting/"
categories = ["通信与接口"]
tags = ["Android 16", "eBPF", "netd", "NetworkStatsService", "TrafficStats", "8397"]
ShowToc = true
+++

Android 16 的网络流量计量已完全脱离早期的 iptables 规则计数与 `/proc/net/xt_qtaguid`，改由 **cgroup v2 + eBPF** 在内核 socket/IP 层完成逐包归属：内核在根 cgroup 的 IP 出入口挂载两个 `BPF_PROG_TYPE_CGROUP_SKB` 程序，按每个数据包所属 socket 的 UID 将收发字节与包数累加至 BPF Hash Map；用户态由 `netbpfload`、`netd` 与 `NetworkStatsService` 通过 **A/B 双缓冲换图 + `synchronize_rcu`** 无损读取明细并按 2 小时时间桶持久化，最终通过 `TrafficStats`、`NetworkStatsManager` 与 `dumpsys netstats` 对外暴露。

整套机制的统计维度覆盖 **UID + 网络接口 + Socket Tag + 前后台状态（`counterSet`）+ 收发方向**，但内核统计键不包含 `PID`，因此原生只能精确到应用/UID 级，无法直接拆分共享同一 UID 的多个进程。下文基于 Android 16（25Q4，API 36）源码树（`packages/modules/Connectivity`、`system/netd`、`system/bpf`、`frameworks/base`）展开内核与用户态实现细节，并结合 8397 座舱平台（GVM / PVM）给出采集选型与实机核验方法。

## 演进背景与端到端架构

应用层自报无法作为系统级流量计量的可信依据：进程可能异常退出、直接使用 Native socket、跨进程传递 socket 文件描述符，或经由代理服务转发流量。只有在**内核 socket / IP 协议栈**对每个 `sk_buff`（`skb`）做归属判定，才能无遗漏地覆盖 Java 应用、Native 守护进程与系统服务，支撑流量看板、套餐限额和后台网络限制。

从 Android 8 到 Android 16，内核计费实现经历了从内核模块向 Mainline 可独立更新 eBPF 架构的演进：

| Android 代际 | 核心机制 | 内核/文件位置 | 架构特征与局限 |
| :--- | :--- | :--- | :--- |
| Android 8 及以前 | `xt_qtaguid` 内核模块 | `/proc/net/xt_qtaguid/stats` | 依赖 netfilter 规则匹配与按 UID 打标，规则链遍历开销高，上游内核维护困难 |
| Android 9 | `xt_qtaguid` + eBPF 过渡 | 内核模块与早期 BPF 并存 | 兼容不同内核版本的双轨过渡方案 |
| Android 10+ | eBPF `cgroup_skb` | `BPF_CGROUP_INET_INGRESS` / `EGRESS` | 要求内核开启 BPF 与 cgroup v2，Hash Map 查找复杂度 `O(1)`，原生支持 Socket Tag |
| Android 16 | eBPF + Mainline Connectivity APEX | `com.android.tethering` APEX 内 `netd.o` 与 `service-connectivity.jar` | 计费 BPF 程序与框架服务随 Mainline 模块独立升级，由 APEX 内 `netbpfload` 负责加载 |

在 Android 16 中，eBPF 目标文件 `netd.o` 打包于 `com.android.tethering` APEX 的 `etc/bpf/mainline/` 目录，开机时由 APEX 内的 `netbpfload` 加载并将 BPF Maps 固定（pin）到 `/sys/fs/bpf/netd_shared/`；`netd` 通过 `libnetd_updatable.so` 将 cgroup 程序挂载到 `/sys/fs/cgroup`；`SystemServer` 则从 `service-connectivity.jar` 启动 `NetworkStatsService` 接管轮询与查询。

```mermaid
flowchart TB
    classDef proc fill:#e8f4fd,stroke:#3b82f6,stroke-width:1px,color:#1e3a8a;
    classDef kern fill:#dcfce7,stroke:#16a34a,stroke-width:1px,color:#14532d;
    classDef bpf fill:#fef3c7,stroke:#d97706,stroke-width:1px,color:#78350f;
    classDef fw fill:#ede9fe,stroke:#7c3aed,stroke-width:1px,color:#4c1d95;

    subgraph AppLayer ["用户态业务进程 (无感收发)"]
        A1["Java App"]:::proc
        A2["Native Daemon"]:::proc
        A3["System Service"]:::proc
    end

    subgraph KernelLayer ["Linux 内核协议栈"]
        S["Socket / IP 协议栈"]:::kern
        EG["cgroup_skb egress 钩子"]:::kern
        IG["cgroup_skb ingress 钩子"]:::kern
    end

    subgraph MapLayer ["BPF Maps (/sys/fs/bpf/netd_shared/)"]
        M1["app_uid_stats_map (UID 自开机累计)"]:::bpf
        M2["stats_map_A / stats_map_B (双缓冲明细)"]:::bpf
        M3["uid_counterset_map (前后台状态)"]:::bpf
        M4["cookie_tag_map (Socket Tag 映射)"]:::bpf
        M5["iface_stats_map (网卡接口累计)"]:::bpf
    end

    subgraph FrameworkLayer ["Android 管控与服务层"]
        B1["netbpfload"]:::fw
        B2["netd / libnetd_updatable"]:::fw
        B3["NetworkStatsService"]:::fw
        B4["TrafficStats / NetworkStatsManager / dumpsys"]:::fw
    end

    A1 & A2 & A3 --> S
    S --> EG & IG
    EG & IG -->|"bpf_traffic_account()"| MapLayer
    B1 -->|"加载 netd.o 并 pin maps"| MapLayer
    B2 -->|"attach 到 /sys/fs/cgroup"| KernelLayer
    B3 -->|"A/B 换图 / 读取清空 / 分桶落盘"| MapLayer
    B3 --> B4
```

## 内核侧 eBPF 逐包计费机制

### cgroup v2 挂载点与启动强约束

`netd` 启动时通过 `libnetd_updatable` 将两个 `BPF_PROG_TYPE_CGROUP_SKB` 程序挂载到 cgroup v2 根目录 `/sys/fs/cgroup`：
- **`BPF_CGROUP_INET_EGRESS`**：拦截本机协议栈发出的所有 IP 数据包；
- **`BPF_CGROUP_INET_INGRESS`**：拦截进入本机协议栈的所有 IP 数据包。

| 关键启动步骤 | 源码位置 |
| :--- | :--- |
| `netd` 启动初始化 BPF 环境 | `system/netd/server/main.cpp:143-147` |
| 加载 `libnetd_updatable`，失败打印 `ALOGE` 并直接退出进程 | `Connectivity/bpf/netd/NetdUpdatable.cpp:25-32`、`main.cpp:143-147` |
| 将 ingress / egress 程序 attach 到根 cgroup | `Connectivity/bpf/netd/BpfHandler.cpp:116-117` |
| Ingress BPF 程序入口定义（25Q2+ / 5.10+） | `Connectivity/bpf/progs/netd.c:611-614` |
| Egress BPF 程序入口定义（25Q2+ / 5.10+） | `Connectivity/bpf/progs/netd.c:652-655` |

> [!NOTE]
> 由于程序直接挂载在**根 cgroup** 上，系统中所有 Java 应用、Native 守护进程与系统服务的 socket 均自动纳入计量范围，无需按进程动态迁移 cgroup。同时 `netd` 对 BPF 初始化采取 fail-fast 策略（失败即退出触发重启），因此只要 Android 系统能够正常完成开机，即代表 cgroup eBPF 计费钩子已成功生效。

### Socket UID 提取与特殊流量归属

内核在创建每个 `struct sock` 时都会记录创建者的有效 UID（`sk_uid`）。数据包流经 cgroup 钩子时，BPF 程序先通过辅助函数读取 `sock_uid`，再查询该 socket 是否在 `cookie_tag_map` 中注册过业务标签（Tag）：

```c
// Connectivity/bpf/progs/netd.c:524, 534-541
uint32_t sock_uid = bpf_get_socket_uid(skb);

uint64_t cookie = bpf_get_socket_cookie(skb);   // skb->sk 为空时返回 0
UidTagValue* utag = bpf_cookie_tag_map_lookup_elem(&cookie);
uint32_t uid, tag;
if (utag) {
    uid = utag->uid;
    tag = utag->tag;
} else {
    uid = sock_uid;
    tag = 0;
}
```

这里决定了计费归属的一条核心语义：**流量归属的是数据包关联 `sock` 的拥有者（或显式绑定的 Tag UID），而非当前调用 `send()` / `write()` 的进程 UID**。若进程 A 创建 socket 后将 fd 通过 Binder 或 UNIX 域套接字传给进程 B 收发数据，且未重新调用 `tagSocket` 改绑，流量仍记在进程 A 名下。

在此基础上，`netd.c` 对三类特殊包做了修正处理：

| 特殊流量场景 | 源码位置 | 归属修正逻辑 |
| :--- | :--- | :--- |
| `skb->sk == NULL`（常见于入向未连接 UDP 包早期阶段或组播入包） | `netd.c:524-531` | `bpf_get_socket_uid` 返回 overflow UID `65534`（`nobody`），代码将其统一归入 UID `0`（`root`） |
| 系统代发的 DNS 查询流量 | `netd.c:554-559` | 当命中 `tag == TAG_SYSTEM_DNS && uid == AID_DNS` 时，将 `uid` 替换回 `sock_uid`，使 DNS 流量记在发起解析的真实应用名下 |
| CLAT（464xlat）IPv4/IPv6 转换出包 | `netd.c:549` | Egress 路径直接 `return PASS` 跳过计数，仅在堆叠虚拟接口上统计一次 IPv4 流量，避免双倍重复记账 |

### 统计键值结构与 BPF Maps 布局

单个 `skb` 进入 `bpf_traffic_account()` 后的判定与写表路径如下：

```mermaid
flowchart TD
    P["skb 进入 cgroup_skb 钩子"] --> UID["bpf_get_socket_uid(skb)"]
    UID --> TAG{"命中 cookie_tag_map?"}
    TAG -- "是" --> TK["取 utag->uid 与 utag->tag"]
    TAG -- "否" --> SU["uid = sock_uid, tag = 0"]
    TK & SU --> SPEC["修正无主 skb / DNS 代发归属"]
    SPEC --> DIR{"传输方向"}
    DIR -- "egress" --> CLAT{"命中 CLAT 或策略 DROP?"}
    CLAT -- "是" --> SKIP["直接返回，不计入流量"]
    CLAT -- "否" --> GSO["按 MTU 1500 折算 GSO/TSO 分段"]
    GSO --> ACC["原子累加 txPackets / txBytes"]
    DIR -- "ingress (先计后判)" --> GSO2["按 MTU 1500 折算 GSO/GRO 分段"]
    GSO2 --> ACC2["原子累加 rxPackets / rxBytes"]
    ACC & ACC2 --> MAP["更新当前活跃 stats_map_A/B 与 app_uid_stats_map"]
```

明细统计键 `StatsKey` 与统计值 `StatsValue` 定义在 `Connectivity/bpf/progs/netd.h:43-57` 中：

```c
typedef struct {
    uint32_t uid;
    uint32_t tag;
    uint32_t counterSet;   // 0 = default (后台), 1 = foreground (前台)
    uint32_t ifaceIndex;   // skb->ifindex
} StatsKey;

typedef struct {
    uint64_t rxPackets;
    uint64_t rxBytes;
    uint64_t txPackets;
    uint64_t txBytes;
} StatsValue;
```

组装 `StatsKey` 时（`netd.c:571-576`），程序会以 `uid` 查询 `uid_counterset_map` 填充前后台标志位：

```c
StatsKey key = {.uid = uid, .tag = tag, .counterSet = 0, .ifaceIndex = skb->ifindex};
uint8_t* counterSet = bpf_uid_counterset_map_lookup_elem(&uid);
if (counterSet) key.counterSet = (uint32_t)*counterSet;
```

内核与用户态围绕以下五张核心 BPF Hash Map 共享状态（定义见 `netd.c:70-76`、`netd.h:98`）：

| BPF Map 名称 | Key → Value 类型 | 容量上限 | 核心职责与生命周期 |
| :--- | :--- | :--- | :--- |
| `app_uid_stats_map` | `uint32_t uid` → `StatsValue` | 10,000 | **UID 级总累计表**，不分网卡与 Tag，自开机起只增不清，供 `TrafficStats` 低开销实时读取 |
| `stats_map_A` / `stats_map_B` | `StatsKey` → `StatsValue` | 各 5,000 | **多维明细双缓冲表**，交替承载活跃写入与用户态读取清零，供 `NetworkStatsService` 生成历史时间桶 |
| `uid_counterset_map` | `uint32_t uid` → `uint8_t` | 4,000 | 记录活跃 UID 当前处于前台（`1`）还是后台（`0`） |
| `cookie_tag_map` | `uint64_t cookie` → `UidTagValue` | 10,000 | 维护 socket cookie 到业务自定义 `{uid, tag}` 的映射，socket 释放时自动清理 |
| `iface_stats_map` | `uint32_t ifindex` → `StatsValue` | 1,000 | 网卡接口级收发累计，支撑整机总流量查询 |

### 逐包累加、GSO 分段折算与丢包语义

通过过滤检查后，`netd.c:582-583` 依次调用 `update_stats_with_config()`（依据当前配置写入 `stats_map_A` 或 `stats_map_B`）与 `update_app_uid_stats_map()`（当 `tag == 0` 时更新 UID 总表）。底层累加逻辑由宏 `DEFINE_UPDATE_STATS`（`netd.c:174-218`）展开，使用 `__sync_fetch_and_add` 原子累加 `txPackets`/`txBytes` 或 `rxPackets`/`rxBytes`。

计费字节数并非简单读取 `skb->len`。开启 TCP 分段卸载（TSO/GSO）时，内核协议栈下传的单个超大 `skb` 在网卡硬件或驱动层才会被切分为多个标准以太网帧。为了避免把数十 KB 的聚合包漏记为 1 个包并少算分段协议头，BPF 程序对 GSO 大包（5.4+ 内核 `skb->gso_segs > 1`，或旧内核 `bytes > 1500`）按标准 MTU 1500 进行近似折算（`netd.c:189-214`）：

```text
overhead = IP 头长度 + (TCP 头 + 12 字节 TCP 时间戳选项，或 UDP 头长度)
mss      = 1500 - overhead
payload  = skb->len - overhead
packets  = skb->gso_segs (Linux 5.4+) 或 ceil(payload / mss)
bytes    = overhead * packets + payload
```

此外，出入向在遇到防火墙或策略拦截（`DROP`）时的记账行为并不对称：
- **Ingress 先计后丢**（`netd.c:568-583`）：入向数据包已经实际占用了外部无线蜂窝或以太网链路带宽，因此先累加进统计 Map，再向内核返回 `DROP` 或 `PASS`。
- **Egress 丢包不计**（`netd.c:568-569`）：出向数据包若命中防火墙或本地网络保护（LNP）策略返回 `DROP`，实际上并未发出本机网卡，因此在写 Map 前直接返回，不计入发送流量。

### A/B 双缓冲换图与 RCU 同步

由于 BPF Hash Map 不支持原子的“整表快照并清零”，若用户态在遍历读取 `stats_map` 的同时直接删除条目，会与多核软中断并发写入产生竞态导致丢账。Android 为此设计了 **A/B 双缓冲换图 + RCU 宽限期等待**机制：

```mermaid
sequenceDiagram
    autonumber
    participant NSS as NetworkStatsService
    participant NSF as NetworkStatsFactory
    participant BNM as BpfNetMaps
    participant Kernel as 内核 BPF / configuration_map

    NSS->>NSF: readNetworkStatsDetail()
    NSF->>BNM: swapActiveStatsMap()
    BNM->>Kernel: 修改 configuration_map 切换活跃表 (A → B)
    BNM->>Kernel: synchronize_rcu() 等待所有 CPU 核退出旧 BPF 读临界区
    Note over Kernel: 所有后续新数据包全部写入新活跃表 B
    NSF->>Kernel: 安全遍历读取旧表 A 全部条目并逐项删除清空
```

每次触发轮询采集时，`NetworkStatsFactory.readNetworkStatsDetail()`（`NetworkStatsFactory.java:229-260`）先调用 `BpfNetMaps.swapActiveStatsMap()`（`BpfNetMaps.java:838-865`）翻转 `configuration_map` 中的当前活跃槽位，紧接着执行一次 `synchronize_rcu()` 系统调用，确保所有 CPU 核正在执行的上一轮 `bpf_traffic_account()` 全部退出。此后内核只会往新表写入，用户态的 `BpfNetworkStats.cpp:254-285` 即可无锁、无损地读空旧表；下一轮轮询再将槽位从 B 切回 A。

### 前后台状态、Socket Tag 配额与接口拆分

- **前后台切换（`counterSet`）**：当应用进程生命周期进出前台时，框架通过 `NetworkStatsService.noteUidForeground()`（`NetworkStatsService.java:1976-2009`）实时更新 `uid_counterset_map`，以 `0` 表示后台默认态（`SET_DEFAULT`）、`1` 表示前台态（`SET_FOREGROUND`，见 `NetworkStats.java:96-98`）。
- **Socket Tag 与防耗尽配额**：应用通过 `TrafficStats.setThreadStatsTag()` / `tagSocket()` 标记细分业务流量，或由特权代理将流量记到调用方 UID 名下时，`BpfHandler::tagSocket()`（`BpfHandler.cpp:347-448`）通过 `getsockopt(..., SO_COOKIE)` 取得内核全局唯一的 socket cookie 并写入 `cookie_tag_map`（5.10+ 内核在 socket 销毁时由 `BPF_CGROUP_INET_SOCK_RELEASE` 钩子自动回收）。为防止恶意应用无限创建带 Tag 的 socket 填满 `stats_map_A/B` 从而逃避计费，`BpfHandler.cpp:48-55` 设定了两道硬限额：**单 UID 最多同时持有 500 条 tagged 记录，全局 tagged 总量不超过 stats map 容量的 90%**，超限时直接返回 `EMFILE` 拒绝打标。
- **网卡接口维度（`ifaceIndex`）**：`StatsKey` 记录了 `skb->ifindex`，用户态通过接口索引映射表还原为 `wlan0`、`rmnet_data0` 或 `eth0` 等名称；而 `app_uid_stats_map` 仅以 `uid` 为键，汇总了该 UID 在所有接口上的无 Tag 流量。

## 用户态服务、权限与查询接口

### BPF 程序加载与 Map 持久化路径

开机阶段，`init.rc` 严格按顺序先拉起 `bpfloader`（`system/core/rootdir/init.rc:1095`，内部委托 APEX 中的 `netbpfload`），再启动 `netd`（`init.rc:1101`）。`netbpfload` 完成 `netd.o` 校验加载后，将统计相关的 BPF Maps 固定在虚拟文件系统 `/sys/fs/bpf/netd_shared/` 下（常量定义见 `NetworkStatsService.java:271-282`）：

```text
/sys/fs/bpf/netd_shared/map_netd_app_uid_stats_map
/sys/fs/bpf/netd_shared/map_netd_stats_map_A
/sys/fs/bpf/netd_shared/map_netd_stats_map_B
/sys/fs/bpf/netd_shared/map_netd_iface_stats_map
/sys/fs/bpf/netd_shared/map_netd_uid_counterset_map
```

### `NetworkStatsService` 轮询与时间桶持久化

`NetworkStatsService` 位于 `com.android.tethering` APEX 的 `service-connectivity.jar` 中，由 `SystemServer` 通过 `NetworkStatsServiceInitializer`（`SystemServer.java:2196-2200`、`NetworkStatsServiceInitializer.java:48-53`）注册启动，承担实时桥接与历史落盘两类工作：

| 核心机制 | 运行行为与参数 | 源码位置 |
| :--- | :--- | :--- |
| 周期性后台轮询 | 通过 `AlarmManager` 每 **30 分钟**触发一次 `ACTION_NETWORK_STATS_POLL` 执行换图落盘 | `NetworkStatsService.java:1094-1101`、`:3570-3576` |
| 会话按需轮询 | 客户端打开查询会话时默认带 `FLAG_POLL_ON_OPEN`；非 `SYSTEM_UID` 调用受 **15 秒**最小间隔限流，`SYSTEM_UID` 不限速 | `NetworkStatsService.java:473`、`:1581-1587`、`:1602-1613` |
| 明细增量采集 | 调用 `NetworkStatsFactory.readNetworkStatsDetail()` 执行 A/B 换图、RCU 同步并清空旧表 | `NetworkStatsFactory.java:229-260` |
| 单 UID 实时直读 | `getUidStats(uid)` 直接查询 `app_uid_stats_map`（经 `BpfNetworkStats.cpp:116-118`），不触发换图与清零 | `NetworkStatsService.java:2136-2142` |
| 全量 UID 明细聚合 | `getNetworkStatsUidDetail(UID_ALL, ...)` 汇总所有 UID 的接口与前后台记录 | `NetworkStatsService.java:3292-3294` |
| 历史时间桶与老化 | 接口级（`xt`）桶宽 **1 小时**；UID 明细与 Tag 明细桶宽均为 **2 小时**。UID 历史保留 15 天（最大 90 天老化删除），Tag 历史保留 5 天（15 天删除） | `NetworkStatsService.java:3594-3604` |

> [!IMPORTANT]
> `NetworkStatsManager` 落盘的 UID 历史最小时间粒度固定为 **2 小时桶**，官方实现定位是天/月维度的套餐统计与账单核对，无法直接支撑分钟级流量曲线。若业务需要分钟级或秒级趋势图，应在具有 `SYSTEM_UID` 权限的守护服务中按固定周期采样 `TrafficStats`（读取 `app_uid_stats_map` 快照求差）并自行持久化。

### 访问控制与权限分级

为防止普通应用探测设备上其他应用的通信行为，`NetworkStatsAccess.checkAccessLevel()`（`NetworkStatsAccess.java:56-118`）定义了四级访问控制模型：

| 访问级别 | 授予条件 | 允许查询的数据范围 |
| :--- | :--- | :--- |
| `DEFAULT` | 普通第三方应用默认级别 | 仅限调用方自身 UID |
| `USER` | 当前用户的 Profile Owner | 同一 Android 用户下的全部 UID |
| `DEVICESUMMARY` | 获授 `PACKAGE_USAGE_STATS`（AppOps `GET_USAGE_STATS` 允许）或持有签名特权 `READ_NETWORK_USAGE_HISTORY` | 同用户全部 UID 明细及整机汇总 |
| `DEVICE` | `SYSTEM_UID`、Device Owner、运营商特权应用或 `NetworkStack` | 跨所有用户的全部 UID 与底层原始统计 |

其中，`PACKAGE_USAGE_STATS` 的 `protectionLevel` 为 `signature|privileged|development|appop|retailDemo`（特权应用在 `privapp-permissions` 白名单中声明后，当 AppOps 处于 `MODE_DEFAULT` 时会自动回退到签名/特权校验放行）；`READ_NETWORK_USAGE_HISTORY` 为 `signature|privileged`；命令行执行 `dumpsys netstats` 则要求 `DUMP` 权限（`signature|privileged|development`）。

### 查询接口与采集方式对比

平台对外提供三类标准读取入口，辅以特权轮询模式：

| 入口方式 | 数据源与粒度 | 典型适用场景 | 权限与限制说明 |
| :--- | :--- | :--- | :--- |
| `TrafficStats.getUidRxBytes` / `TxBytes` | 直读 `app_uid_stats_map`，自开机实时累计 | 应用自查实时速率，或 `SYSTEM_UID` 看板高频采样 | 非 `SYSTEM_UID` 查询其他 UID 直接返回 `UNSUPPORTED`（`-1`）；Android 15+ 默认开启 1 秒客户端缓存 |
| `TrafficStats.getTotalRxBytes` / `TxBytes` | 直读 `iface_stats_map`，整机接口累计 | 监控整机总吞吐速率 | 无需特殊权限，重启动归零 |
| `NetworkStatsManager.queryDetailsForUid` / `querySummary` | 读取持久化历史库，2 小时时间桶 | 按接口/前后台统计历史用量 | 需 `PACKAGE_USAGE_STATS` 或 `READ_NETWORK_USAGE_HISTORY`；公开的 `networkType` 重载不支持以太网 |
| `dumpsys netstats` | 转储内存原始 BPF Map 与历史桶 | 台架调试、线束对账与故障定位 | 需 `DUMP` 权限（`adb shell` / `system`） |

#### 1. `TrafficStats` 实时快照采样

```java
long rxBytes = TrafficStats.getUidRxBytes(Process.myUid());
long txBytes = TrafficStats.getUidTxBytes(Process.myUid());
long rxPkts  = TrafficStats.getUidRxPackets(Process.myUid());
long txPkts  = TrafficStats.getUidTxPackets(Process.myUid());
```

该路径不触发 A/B 换图，单次调用开销极低。需要注意两点：一是服务端在 `NetworkStatsService.java:2136-2142` 严格限制仅放行调用方自身 UID 或 `SYSTEM_UID`（越权调用返回 `-1`）；二是自 Android 15（V）起默认启用了客户端限流缓存（`ENABLE_TRAFFICSTATS_RATE_LIMIT_CACHE`，TTL 为 1 秒、容量 400 条 LRU），因此采样周期应设为 **1 秒及以上**（推荐 2～5 秒）。

#### 2. `NetworkStatsManager` 历史分桶查询与以太网限制

```java
NetworkStatsManager mgr = context.getSystemService(NetworkStatsManager.class);
NetworkTemplate tpl = NetworkTemplate.buildTemplateEthernet(); // 车载以太网模板
try (NetworkStats stats = mgr.queryDetailsForUid(tpl, startTime, endTime, uid)) {
    NetworkStats.Bucket bucket = new NetworkStats.Bucket();
    while (stats.hasNextBucket()) {
        stats.getNextBucket(bucket);
        // 读取 bucket.getRxBytes() / bucket.getTxBytes() / bucket.getState() ...
    }
}
```

> [!WARNING]
> **车载以太网查询避坑**：`NetworkStatsManager` 面向公开 SDK 暴露的 `queryDetailsForUid(int networkType, ...)` 重载在 `NetworkStatsManager.java:1043-1068` 中仅放行 `TYPE_MOBILE` 与 `TYPE_WIFI`，传入 `TYPE_ETHERNET` 会直接抛出 **`IllegalArgumentException`**。车载以太网场景必须使用平台编译环境调用 `@SystemApi` / 隐藏的 `NetworkTemplate.buildTemplateEthernet()`（`NetworkTemplate.java:299`）重载。此外，过短的 `[startTime, endTime]` 窗口若未完整覆盖一个 2 小时桶，查询结果可能为空。

#### 3. `dumpsys netstats` 诊断命令

```bash
# 查看所有 UID 自开机累计流量（列格式：uid rxBytes rxPackets txBytes txPackets）
adb shell dumpsys netstats | sed -n '/mAppUidStatsMap/,/mStatsMapA/p'

# 查看活跃明细表（列格式：ifaceIndex ifaceName tag_hex uid_int cnt_set rxBytes rxPackets txBytes txPackets）
adb shell dumpsys netstats | sed -n '/mStatsMapA/,/mIfaceStatsMap/p'

# 强制触发一次立即换图与持久化（注意：会清空当前活跃明细表）
adb shell dumpsys netstats --poll

# 直接转储底层 socket cookie 与业务 Tag 映射表
adb shell dumpsys netstats --bpfRawMap --cookieTagMap
```

#### 4. 平台特权组件采集 vs 直接读取 BPF Map

在座舱平台内构建常驻流量监控看板（例如运行在 `android.uid.system`、具备 platform 签名与 `PACKAGE_USAGE_STATS` / `DUMP` 权限的 `PolarisAgent`）时，推荐直接结合标准接口实现，无需修改框架或 `netd`：通过 `PackageManager.getInstalledPackages()` 与监听广播维护 `UID ↔ 包名列表` 缓存，以 2～5 秒间隔遍历目标 UID 调用 `TrafficStats.getUidRxBytes/TxBytes` 计算实时吞吐速率；需要区分网卡或前后台历史时再辅以 `NetworkStatsManager` + `buildTemplateEthernet()`。

相反，**不建议业务守护进程绕过框架直接打开 `/sys/fs/bpf/netd_shared/*`**：这些虚拟文件权限为 `0660 root:net_bw_acct`，不仅需要额外配置用户组与 [SELinux](selinux-compilation.md) `bpf` 域策略，而且一旦误对 `stats_map_A/B` 执行并发清理，就会直接破坏 `NetworkStatsService` 的历史账本一致性。

## 统计口径、容量边界与常见对账差异

### 统计维度与流量计入边界

| 统计维度 | 原生支持情况 | 实现说明 |
| :--- | :--- | :--- |
| 应用 / 服务 UID | 支持 | `StatsKey.uid` 核心主键字段 |
| 网络接口（`iface`） | 支持 | `StatsKey.ifaceIndex`，`stats_map_A/B` 按接口拆分，`app_uid_stats_map` 不分接口 |
| 业务标签（`tag`） | 支持 | 经 `cookie_tag_map` 关联，用于单应用内部细分模块流量 |
| 前后台状态（`counterSet`） | 支持 | 经 `uid_counterset_map` 标记默认态（`0`）与前台态（`1`） |
| 收发方向与包/字节数 | 支持 | Ingress 记 `rx`，Egress 记 `tx`；IP 层字节口径并经 GSO 折算 |
| 包名（Package Name） | 派生映射 | 需通过 `PackageManager` 由 UID 反查，存在 `sharedUserId` 与多用户映射关系 |
| 进程 PID | 不支持 | 内核 `StatsKey` 无 PID 字段，共享同一 UID 的多个进程无法在原生账本中拆分 |
| 传输层协议 / 端口号 | 不支持 | 除非业务主动按协议打不同 Socket Tag，否则内核不按端口分桶 |

针对车载网络常见的各类通信报文，内核 eBPF 钩子的纳管边界如下：

| 流量类型与通信路径 | 是否计入 UID | 底层原因与归属表现 |
| :--- | :--- | :--- |
| 公网、私网、同网段局域网、VLAN 子接口 | 计入 | cgroup skb 钩子不按目的 IP 网段过滤 |
| IPv6 链路本地（Link-Local）单播与 TCP/UDP 单播 | 计入 | 标准本机 socket IP 报文 |
| 组播发送（mDNS / SSDP / SOME/IP-SD Egress） | 计入 | 发送侧 socket 明确归属创建进程的 `sk_uid` |
| 组播接收与早期未连接 UDP 入包 | 条件计入（常归 `root`） | 入包到达 cgroup 钩子时 `skb->sk` 可能尚未关联具体应用 socket，触发 overflow 归入 UID `0` |
| 本机回环通信（`127.0.0.1` / `::1`） | 条件计入 | `app_uid_stats_map` 通常包含 `lo` 流量；历史桶与接口汇总是否过滤 `lo` 取决于上层模板筛选 |
| 二层帧（ARP / LLDP / 802.1Q Tag / PAUSE 帧） | 不计入 | 非 IP 层报文，不触发 `BPF_CGROUP_INET_*`（但会计入网卡硬件计数器） |
| UNIX 域套接字、Binder IPC、VirtIO VSOCK | 不计入 | 不经过 `AF_INET` / `AF_INET6` IP 协议栈 |
| 路由转发 / NAT / 热点共享（Tethering） | 不计入源进程 | 转发包无本机发起 socket，由 `NetworkStatsService` 通过 Tethering Provider 单独合入总账 |
| 硬件交换机端口直通 / 网卡硬件 Offload | 不计入 | 报文未上送本机 Linux 内核 IP 协议栈 |
| 被防火墙或 LNP 拦截的出向包（Egress DROP） | 不计入 | `netd.c:568-569` 在累加前提前返回 |
| 被防火墙或 LNP 拦截的入向包（Ingress DROP） | 计入 | `netd.c:568-583` 先累加统计再返回 `DROP` |

### Android 16 本地网络保护（LNP）对计费的影响

Android 16 在 `netd.c` 的计费主路径（`netd.c:565`）中集成了本地网络访问控制函数 `should_block_local_network_packets()`（`netd.c:262-305`）：系统 UID（满足 `uid % AID_USER_OFFSET < AID_APP_START`，即单用户内 UID `< 10000`）天然豁免；普通应用若被判定为无权访问局域网地址，`match` 会被置为 `DROP`。按照前文出向先判后计规则，**被 LNP 拦截的局域网发送包不会计入 `netstats`**，而入向包仍会计入。

在 AOSP 默认配置下，兼容性开关 `RESTRICT_LOCAL_NETWORK` 处于 `@Disabled` 状态（`ConnectivityCompatChanges.java:151-152`），`PermissionMonitor.shouldEnforceLocalNetRestrictions()`（`PermissionMonitor.java:250-253`）要求同时满足 `BpfNetMaps.isAtLeast25Q2()` 且对应 UID 显式开启了该 compat change 才会生效。因此默认固件下局域网流量正常放行并计费；定制 ROM 需在实机上核对开关状态。

### 运行时开销与对账排障要点

得益于内核 eBPF JIT 编译，单包在协议栈仅增加一次 cgroup 钩子函数调用与两次 Hash Map 原子更新，常态 CPU 开销极低；唯一高开销操作是 `poll` 触发的 `synchronize_rcu()` 与全表遍历清空，因此严禁在业务代码中高频强制触发 `poll`。

在台架测试与实车排障中，常见的四类数据核对疑问可按以下链路定位：
- **`netstats` 字节数与 `ethtool -S` / `/proc/net/dev` 对不上**：二者统计层级不同。`netstats` 统计 **L3 IP 层字节**（IP 头 + TCP/UDP 头 + 载荷），不含以太网帧头（14 字节）、VLAN 标签与尾部 FCS（4 字节）；同时 GSO 按 MTU 1500 近似估算分段头、TCP 重传包按每次实际发送重复累加、464xlat 与 Tethering 存在框架层折算，因此与物理网口 L2 计数器存在固定比例偏差属正常现象。
- **某守护进程有网络收发但看不到独立流量**：先通过 `ps -A -o UID,PID,NAME` 核查该进程是否运行在 `system`（`1000`）或 `root`（`0`）等共享 UID 下导致流量被合并；若 UID 独立，再排查通信是否走了 VSOCK / UNIX socket、车载交换机硬件转发，或出向包被防火墙 `DROP`。
- **设备重启后流量清零**：`TrafficStats` 读取的 `app_uid_stats_map` 驻留在内核内存中，仅记录自本次开机以来的累计值；跨重启保留的账单需通过 `NetworkStatsManager` 查询持久化的 2 小时历史桶。

## 8397 座舱平台落地与实机核验

### GVM 与 PVM 双域网络计量现状

在 8397 Hypervisor 虚拟化架构下，Android 作为 Guest VM（GVM）通过虚拟网卡或 VLAN 接口经由 Linux Primary VM（PVM）访问车内以太网与外部通信模块：

```mermaid
flowchart LR
    classDef gvm fill:#e8f4fd,stroke:#3b82f6,stroke-width:1px,color:#1e3a8a;
    classDef pvm fill:#dcfce7,stroke:#16a34a,stroke-width:1px,color:#14532d;

    subgraph GVM ["Android GVM (UID 级精细计量)"]
        APP["车载应用 / 系统服务"]:::gvm --> NETD["netd + cgroup eBPF"]:::gvm
        NETD --> NSS["NetworkStatsService"]:::gvm
    end

    subgraph PVM ["Linux PVM (仅接口级计数)"]
        IF["物理/虚拟网口统计<br/>ip -s link / ethtool -S"]:::pvm
    end

    GVM -- "虚拟网卡 (eth0 / VETH0_* / eth1.x VLAN)" --> PVM
```

对照 8397 Android 16 基线构建产物与台架实测状态：

| 核查维度 | 8397 平台现状 | 验证依据与路径 |
| :--- | :--- | :--- |
| 系统与 SDK 基线 | Android 16（25Q4，SDK 36.1，安全补丁 `2025-12-05`），Linux 5.10+ 内核开启 cgroup v2 与 BPF | `out/dist/build.prop`、内核 `defconfig` |
| 加载器与守护进程 | 包含 `system/bin/bpfloader`、`system/bin/netd` 及 `com.android.tethering` APEX 内 `bin/netbpfload`、`etc/bpf/mainline/netd.o` | `qssi/out/target/product/qssi_au_64/`、`system/core/rootdir/init.rc:1095,1101` |
| GVM 网络接口 | `eth0`、`VETH0_*`、`eth1.x`（VLAN 子接口，依具体车型网络 overlay 而定） | 车型网络配置 overlay |
| PVM 侧计量能力 | 仅具备网卡接口级计数（`ip -s link`、`ethtool -S`），无现成的进程或 UID 级流量计量组件 | PVM 平台源码检索 |

### 台架 UID 分布与采集方案选型

在 8397 台架实测进程分布中，内核线程约 465 个，用户态进程高度集中在两个共享系统 UID 下：`system`（`1000`）名下约 80 个进程，`root`（`0`）名下约 30 个进程（包括 `netd`、[polarisd](../performance-stability/polarisd-design.md) 及多数 Vendor HAL 服务）。与此同时，核心多媒体与车控守护进程拥有独立系统 UID，例如 `bluetooth`（`1002`）、`wifi`（`1010`）、`media`（`1013`）、`audioserver`（`1041`）、`cameraserver`（`1047`）以及 `vehicle_network`（`1054`）。

这意味着第三方/车载独立 APK 以及上述独立 UID 服务可直接通过原生 eBPF 账本精准观测；而归属 `root` 或 `system` 的后台进程只能看到合并总量。针对不同监控诉求的工程选型如下：

| 业务监控目标 | 推荐落地路径 |
| :--- | :--- |
| `PolarisGUI` 诊断工具按需查看 Top 应用流量 | 新增 `NetStatsProbe` 探针，解析 `dumpsys netstats` 输出的 `mAppUidStatsMap` 与 `stats_map_A/B` 明细 |
| 车机端常驻 2～5 秒高频采样与按 UID 速率看板 | 在 `PolarisAgent`（`android.uid.system`）中周期采样 `TrafficStats` 计算差值，按接口/前后台回溯时配合 `NetworkStatsManager` + `buildTemplateEthernet()` |
| 分钟级细粒度趋势与跨重启长期留存 | 在特权采集中枢内将采样增量写入本地数据库（或上报 VHR），规避原生 2 小时桶精度限制 |
| 拆分 Android 共享 UID 进程或统计 Linux PVM 进程级流量 | 平台无现成能力，需单独立项：部署自定义 socket/kprobe eBPF 程序（基于 `bpf_get_current_pid_tgid()`）或在 PVM 配置 nftables owner 计数 |

### 实机核验命令清单

在台架或实车接入 `adb` 后，可按以下步骤快速验证 eBPF 计费链路完整性：

```bash
# 1. 确认 SDK 版本、BPF Map 挂载状态与 netd 初始化日志
adb shell getprop ro.build.version.sdk            # 预期输出 36
adb shell ls -l /sys/fs/bpf/netd_shared/          # 预期存在 map_netd_app_uid_stats_map 等文件
adb shell logcat -d -s netd | grep -i libnetd_updatable_init

# 2. 查询目标服务或应用的真实运行 UID
adb shell ps -A -o UID,PID,NAME | grep <进程名>

# 3. 触发业务通信前后，比对目标 UID 在累计表中的字节与包数增量
adb shell dumpsys netstats | sed -n '/mAppUidStatsMap/,/mStatsMapA/p' | grep " <uid> "

# 4. 按网卡接口（如 eth0 / eth1.x）与前后台维度核对当前活跃明细表
adb shell dumpsys netstats | sed -n '/mStatsMapA/,/mIfaceStatsMap/p' | grep " <uid> "

# 5. 检查本地网络保护（LNP）兼容性开关是否在当前机型中被启用
adb shell dumpsys connectivity | grep -i local
```

## 关键源码索引

以下路径默认相对于 `packages/modules/Connectivity/`（跨仓路径已标明完整前缀）：

| 模块与功能点 | 源码位置（Android 16 / 25Q4） |
| :--- | :--- |
| BPF 统计键值结构体 `StatsKey` / `StatsValue` | `bpf/progs/netd.h:43-57` |
| 核心 BPF Maps 定义与容量上限 | `bpf/progs/netd.c:70-76`、`bpf/progs/netd.h:98` |
| GSO/TSO 分段近似折算与原子累加宏 | `bpf/progs/netd.c:174-218` |
| 本地网络保护（LNP）拦截判定逻辑 | `bpf/progs/netd.c:262-305`、`:565`、`:568-569` |
| Socket `sk_uid` 读取与 `cookie_tag_map` 查找 | `bpf/progs/netd.c:524-531`、`:534-541` |
| CLAT 跳过记账与系统 DNS 请求归属还原 | `bpf/progs/netd.c:549`、`:554-559` |
| `StatsKey` 组装与 `counterSet` 前后台填充 | `bpf/progs/netd.c:571-576` |
| 双缓冲明细表与 `app_uid_stats_map` 写入入口 | `bpf/progs/netd.c:582-583` |
| `BPF_CGROUP_INET_INGRESS` / `EGRESS` 程序定义 | `bpf/progs/netd.c:611-614`、`:652-655` |
| 根 cgroup 程序挂载（attach）实现 | `bpf/netd/BpfHandler.cpp:116-117` |
| `tagSocket` 实现与单 UID 500 条 / 总量 90% 配额检查 | `bpf/netd/BpfHandler.cpp:48-55`、`:347-448` |
| `bpfloader` 与 `netd` 开机启动时序 | `system/core/rootdir/init.rc:1095`、`:1101` |
| `netd` 加载 `libnetd_updatable` 与失败退出逻辑 | `system/netd/server/main.cpp:143-147`、`bpf/netd/NetdUpdatable.cpp:25-32` |
| `configuration_map` A/B 翻转与 `synchronize_rcu` | `service/src/com/android/server/BpfNetMaps.java:838-865` |
| 换图触发、遍历读取与旧明细表清空 | `service-t/src/com/android/server/net/NetworkStatsFactory.java:229-260`、`service-t/native/libs/libnetworkstats/BpfNetworkStats.cpp:254-285` |
| `app_uid_stats_map` 单 UID 实时读取（Native） | `service-t/native/libs/libnetworkstats/BpfNetworkStats.cpp:116-118` |
| `SystemServer` 注册启动 `NetworkStatsService` | `frameworks/base/services/java/com/android/server/SystemServer.java:2196-2200`、`service-t/src/com/android/server/NetworkStatsServiceInitializer.java:48-53` |
| Map 路径常量、30 分钟定时轮询与 2 小时分桶保留策略 | `service-t/src/com/android/server/net/NetworkStatsService.java:271-282`、`:1094-1101`、`:3570-3576`、`:3594-3604` |
| 按需 Poll 15 秒限流、`getUidStats` 权限校验与 `dumpsys` 输出 | `service-t/src/com/android/server/net/NetworkStatsService.java:473`、`:1581-1613`、`:2136-2142`、`:3217-3248`、`:3292-3294` |
| 前后台 `counterSet` 状态同步写入 | `service-t/src/com/android/server/net/NetworkStatsService.java:1976-2009`、`framework-t/src/android/net/NetworkStats.java:96-98` |
| 四级数据访问权限判定 `NetworkStatsAccess` | `framework-t/src/android/net/NetworkStatsAccess.java:56-118` |
| `TrafficStats` 客户端接口与 1 秒缓存实现 | `framework-t/src/android/net/TrafficStats.java:1067`、`:1089`、`:1111`、`:1133-1138` |
| `NetworkStatsManager` 查询接口与 `networkType` 以太网校验 | `framework-t/src/android/app/usage/NetworkStatsManager.java:538`、`:682`、`:1043-1068` |
| 本地网络保护兼容性开关 `RESTRICT_LOCAL_NETWORK` | `service/src/com/android/server/ConnectivityCompatChanges.java:151-152`、`service/src/com/android/server/connectivity/PermissionMonitor.java:250-253` |
