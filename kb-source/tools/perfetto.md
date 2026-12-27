---
title: Android Perfetto 循环追踪与异常现场保存
type: tool-guide
status: reviewed
publish: true
description: 在 Android 上用 Perfetto 保留异常前后的调度与功耗事件，对照停录和克隆快照的采集窗口，配置自动重启与文件轮转，并用 SQL 验证轨迹覆盖范围。
date: '2025-09-29'
updated: '2026-12-27'
scope:
  software: AOSP Android 10–16 分版本说明，常驻脚本以 Android 15、16 调试镜像为例
attachments:
- attachments/perfetto-ring-runner.txt
tags:
- Android
- Perfetto
- 环形缓冲区
- 系统追踪
- ftrace
url: /android-dev/perf-stab/perfetto/
---

# Android Perfetto 循环追踪与异常现场保存

Android 上的 Perfetto 可以持续采集线程调度、处理器频率和空闲状态，把最近一段时间的事件保存在内存环形缓冲区（ring buffer）中。监控进程检测到卡顿后发送命名触发器（named trigger），Perfetto 再将窗口内的数据写入轨迹文件（trace file）。这样，即使检测发生在卡顿之后，也有机会还原故障前的线程运行状态。

**选择触发模式的关键是保存期间能否接受采集空窗。** 单次复现可用 `STOP_TRACING`。手动录制结束后需要再次启动，常驻方案可由 `init` 重启录制脚本。连续卡顿需要保留两次异常之间的调度事件时，支持克隆快照（clone snapshot）的系统可用 `CLONE_SNAPSHOT`。

![同一触发时刻下停录与克隆快照的采集窗口](images/perfetto-window.svg)

图中第 4 秒触发，两个会话都继续采集 2 秒。第 6 秒开始保存时，停录模式留下空窗，克隆模式的主会话仍在写入。第 7 秒的异常**不会出现在第 6 秒取得的快照里**。要保存它，仍需在数据被覆盖前再次触发并取得下一份快照。图中的保存耗时和恢复时刻均为假设。

| 选择依据 | `STOP_TRACING` | `CLONE_SNAPSHOT` |
| --- | --- | --- |
| 延时结束后的采集 | 当前会话停采，等待下一轮 | 主会话持续写入 |
| 回读对象 | 已停止会话的中央缓冲区 | 独立的只读副本 |
| [文件写入方](#录制进程与触发进程的生命周期) | 原 `perfetto` 进程的主线程 | 原 `perfetto` 进程的快照线程 |
| 输出与成本 | 每轮一个文件，保存和重启期间可能漏采 | 每次快照一个编号文件，需额外内存和写盘带宽 |
| 验证重点 | [触发后能重新录制](#常驻方案验收) | [连续取样时主会话保持不变](#4-在支持克隆的系统上连续取样) |

首次部署可先完成[手动录制与触发验证](#手动录制与触发验证)，再配置[常驻录制与产品集成](#常驻录制与产品集成)。

## 适用范围与前置条件

下表按 Android 开源项目（Android Open Source Project，AOSP）各版本首发标签归纳。产品可能单独升级 Perfetto 或回移补丁，部署时需同时核对命令行客户端 `perfetto` 和追踪服务 `traced`。示例基于源码和协议定义，实际回溯时长、权限及并发行为需在目标镜像上验证。

| Android 版本 | 文本配置与模式选择 | 触发会话超时上限 | 会话核查 |
| --- | --- | --- | --- |
| 10、11 | 使用下文的最小 STOP 配置，省略限流和克隆字段 | 24 小时 | 10 无 `--query`，11 可查会话计数 |
| 12、13 | STOP 可增加 `max_per_24_h` 限流 | 24 小时 | 12 可查计数，13 起可查逐会话状态 |
| 14 | 优先使用 STOP，早期克隆实现有已知缺陷 | 默认 7 天，开启额外保护后 24 小时 | 可按会话检查 |
| 15、16 | 支持时优先用 CLONE 采集连续异常 | 默认 7 天，开启额外保护后 24 小时 | 可比较主会话标识和快照序号 |

- **文本配置兼容性**　`--txt` 由设备上的客户端解析。旧版遇到未知字段会在请求到达服务前报错。Android 10、11 也不能假定系统已建好 `/data/misc/perfetto-configs/`。首次验证从标准输入传配置，避开配置目录差异。参见 [Android 11 文本解析器](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-11.0.0_r1/src/perfetto_cmd/pbtxt_to_pb.cc#416) 和 [Android 12 触发器定义](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-12.0.0_r1/protos/perfetto/config/trace_config.proto#294)。
- **克隆基线**　Android 15 / Perfetto v38+ 是上游建议的部署基线。早期 Android 14 使用过不同的枚举值和字段号。跨版本分发可分别提供文本配置，或用修复后的协议定义生成二进制配置，设置 `trigger_mode: STOP_TRACING` 和 `use_clone_snapshot_if_available: true`，去掉 `--txt`。使用后一方案仍需确认客户端能处理克隆通知及输出文件，旧系统能按 STOP 工作。参见 [TriggerConfig 的兼容说明](https://github.com/google/perfetto/blob/main/protos/perfetto/config/trace_config.proto#L388-L423)。
- **超时边界**　`trigger_timeout_ms` 须为正数。`86400000` 表示 24 小时。Android 14 起根据 `enable_extra_guardrails` 选择上限。比较 [Android 13 的校验](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-13.0.0_r1/src/tracing/core/tracing_service_impl.cc#605) 和 [Android 14 的校验](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-14.0.0_r1/src/tracing/core/tracing_service_impl.cc#594)。

## 软件架构与组件职责

![AOSP 手动录制与 OEM 常驻录制的启动入口、触发通道和轨迹数据流](images/perfetto-architecture.svg)

**`perfetto` 是按需启动的命令行客户端。** 用 Android 调试桥（Android Debug Bridge，ADB）手动录制时，设备端 Shell 执行 `perfetto`。本文的常驻方案中，`init` 启动录制脚本，脚本再执行同一个 `perfetto`。按照 [Perfetto 服务模型](https://perfetto.dev/docs/concepts/service-model)，这个客户端是消费者（consumer），`traced` 管理会话，`traced_probes` 是采集内核事件的生产者（producer）。

AOSP 同时提供 `perfetto` 和 `trigger_perfetto`。整车厂（Original Equipment Manufacturer，OEM）在示例中提供服务定义、录制脚本、采集配置及可选的异常检测逻辑。手动验证可直接使用两条原生命令，无需部署常驻服务。

| 组件与来源 | 职责 | 运行原理 | 实现机制 |
| --- | --- | --- | --- |
| `init`（AOSP） | 管理系统服务 | 根据属性和服务定义启动进程，按服务策略处理退出 | 原生 `perfetto.rc` 管理追踪守护进程（daemon）。额外安装的 `ring_trace.rc` 声明 `ring_trace_recorder` 服务 |
| `adbd`（AOSP） | 接收调试命令 | 在设备上为主机的 Shell 请求创建子进程 | 对 `adb shell <命令>`，子进程执行 `/system/bin/sh -c <命令>` |
| `sh`（AOSP） | 运行程序或脚本 | 手动路径执行调试命令，常驻路径解释 OEM 脚本 | 手动录制从标准输入传入配置，脚本录制通过文件路径传入配置 |
| 录制脚本（OEM） | 启动录制，清理轨迹 | 每轮分配唯一文件名，等待子进程退出，期间清理已关闭的文件 | `ring_trace_runner.sh` 通过 `-c` 指定 `ring_trace.pbtxt`，通过 `-o` 指定输出路径 |
| `perfetto`（AOSP） | 发起会话，回读并保存 | STOP 由主线程写入基础文件，CLONE 由同进程的快照线程写入编号文件 | `PerfettoCmd` 解析配置，通过 `EnableTracing` 启用会话，通过 `ReadBuffers` 分批取回轨迹包 |
| `traced`（AOSP） | 管理缓冲和触发策略 | 将生产者提交的数据复制到会话缓冲区，按配置匹配触发器 | `TracingServiceImpl` 维护 `RING_BUFFER`，命中后按 `stop_delay_ms` 安排停录或通知消费者请求克隆 |
| `traced_probes`（AOSP） | 采集内核事件 | 读取各 CPU 的事件，将轨迹包写入共享内存缓冲区（Shared Memory Buffer，SMB） | `FtraceDataSource` 配合采集控制器读取 `tracefs`，通过 `CommitData` 通知服务接收数据块 |
| `ftrace`（Linux 内核） | 记录调度和电源事件 | 跟踪点（tracepoint）启用后，在事件发生时记录时间和上下文 | 每个 CPU 独立维护内核环形缓冲区，供用户态探针通过 `tracefs` 读取 |
| 异常检测模块（OEM，可选） | 判断何时保存 | 根据业务阈值识别异常，选择预先约定的触发器名称 | 调用 `trigger_perfetto` 或使用进程内接口。手动调试由操作人员判断时机 |
| `trigger_perfetto`（AOSP） | 提交触发器名称 | 作为短连接生产者发送请求后退出，无需注册采集源 | `TriggerProducer` 连接生产者端口，调用 `ActivateTriggers` 提交 `anomaly_dump` |
| 轨迹文件（输出） | 保存可离线分析的现场 | 文件内容来自已停录的会话或只读快照 | `perfetto` 写入轨迹包。STOP 使用基础文件，CLONE 在基础路径后追加 `.0`、`.1` 等序号 |

### AOSP 原生启动入口与 OEM 常驻录制

在 [Android 15 的 `perfetto.rc`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/perfetto.rc#50) 中，`persist.traced.enable=1` 对应的常规动作是启动 `traced` 和 `traced_probes`。**仅启用追踪服务不会自动创建本文的环形录制会话。** 没有录制请求或其他启动条件时，系统中可以只有这两个守护进程。

| 录制入口 | 启动方式 | 退出后 |
| --- | --- | --- |
| AOSP 手动录制 | `adbd` 启动设备端 Shell 执行 [`/system/bin/perfetto`](https://perfetto.dev/docs/learning-more/android) | 前台录制结束，下次手动启动 |
| AOSP 系统跟踪 | Android 15 的 Traceur 应用通过 [`TraceUtils.exec`](https://android.googlesource.com/platform/packages/apps/Traceur/+/refs/tags/android-15.0.0_r1/src_common/com/android/traceur/TraceUtils.java#200) 执行 [`perfetto --detach=traceur`](https://android.googlesource.com/platform/packages/apps/Traceur/+/refs/tags/android-15.0.0_r1/src_common/com/android/traceur/PerfettoUtils.java#315) | 客户端分离，`traced` 继续管理会话 |
| AOSP 开机追踪 | 开机条件满足时，`init` 通过 [`perfetto_trace_on_boot`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/perfetto.rc#111) 直接执行客户端 | `oneshot` 服务退出后不自动重启 |
| OEM 常驻录制 | `init` 按 `ring_trace.rc` 启动脚本，脚本执行 `perfetto` | 脚本清理并退出，`init` 重启脚本 |

原生开机追踪需要提前准备 `boottrace.pbtxt` 并设置 `persist.debug.perfetto.boottrace=1`，在下次开机时生效。Android 15 的可调试构建还可显式开启 [SystemUI 问题报告追踪](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/perfetto.rc#165)，由 `init` 托管专用客户端。

**进程与会话的生命周期可以分离。** Traceur 启动录制的客户端退出后，会话仍可继续采集。停止录制时，应用另起客户端执行 [`perfetto --stop --attach=traceur`](https://android.googlesource.com/platform/packages/apps/Traceur/+/refs/tags/android-15.0.0_r1/src_common/com/android/traceur/PerfettoUtils.java#199)。排查时，`ps` 只能显示当前进程，支持查询的版本可用 `perfetto --query` 核对服务端会话。

### 生产者与消费者的通信通道

在标准 Android 部署中，`init` 为 `traced` 提供两个 UNIX 域套接字（Unix domain socket）。`traced` 监听两端，通过进程间通信（Inter-Process Communication，IPC）分别处理生产者提交和消费者请求。

| 通道 | 客户端与方向 | 主要职责 |
| --- | --- | --- |
| `/dev/socket/traced_producer` | `traced_probes` 与 `traced` 双向通信 | 服务下发数据源启动、刷出和停止命令。探针通过 `CommitData` 提交共享内存中的数据块 |
| 同一生产者端口 | `trigger_perfetto` 与 `traced` 双向初始化 | 初始化成功后，触发工具向服务发送 `ActivateTriggers`，无需注册采集源 |
| `/dev/socket/traced_consumer` | `perfetto` 与 `traced` 双向通信 | 提交配置、订阅事件、请求克隆和回读轨迹包 |

### 录制服务启动与数据流

图中先启动追踪服务，再注册 `linux.ftrace` 数据源（data source）。手动录制和 OEM 常驻录制分别由不同的 Shell 实例执行，两条路径从 `EnableTracing` 开始共用采集流程。

![原生追踪服务启动、两种录制入口与首批事件提交](images/perfetto-m01.svg)

1. **内核事件**　`traced` 接受 `EnableTracing` 后，通知已连接的 `traced_probes` 启动 `linux.ftrace` 数据源。内核为每个 CPU 维护独立的 `ftrace` 环形缓冲区，探针通过 `tracefs` 读取事件。
2. **跨进程提交**　探针将事件编码为轨迹包，写入 SMB，再通知服务读取已提交的数据块。
3. **历史窗口**　`traced` 将数据复制到该会话的中央环形缓冲区。写满后覆盖最旧数据。`perfetto` 启动时会先打开 `-o` 指定的文件，等待触发期间该文件可以为空。

三处缓冲的作用和丢失条件不同。增大中央环形缓冲区能延长回溯窗口，但无法找回尚未被探针读取就已被内核覆盖的事件。参见 [Perfetto 缓冲区与数据流](https://perfetto.dev/docs/concepts/buffers) 和 [AOSP 服务定义](https://github.com/google/perfetto/blob/main/perfetto.rc)。

## 录制、触发落盘与复位流程

### 录制进程与触发进程的生命周期

**执行 `adb shell trigger_perfetto anomaly_dump` 不会再启动一个 `perfetto` 进程来写文件。** 在本文的前台录制方案中，终端 A 已启动 `perfetto`，指定了 `-o` 输出路径，并保持与 `traced` 的消费者连接。终端 B 启动的 `trigger_perfetto` 只提交触发器名称，发送后自行退出。若没有匹配的会话，这条命令不会创建录制会话或生成轨迹。

下图以 Android 15 命令行客户端、`write_into_file` 未启用、首次成功触发为例。`trace` 代表 `-o` 指定的基础文件名。

![STOP 与 CLONE 模式下的进程生命周期和文件写入线程](images/perfetto-lifecycle.svg)

- **停录保存（STOP）**　`traced` 停止当前会话的采集后，原 `perfetto` 进程的主线程回读轨迹，写入并关闭 `trace`，随后进程退出。手动录制到此结束。OEM 常驻方案由 `init` 重启脚本，脚本再启动新的 `perfetto` 进程录制下一轮。
- **克隆快照（CLONE）**　原 `perfetto` 进程首次收到克隆通知时创建 `snapshot` 线程。该线程另建消费者连接，回读只读副本并写入 `trace.0`。写入期间主会话持续采集。下次触发可复用该线程写入 `trace.1`。

### trigger_perfetto 的实现与调用链

`trigger_perfetto` 是 AOSP 的 C++ 命令行工具。[Android 15 构建定义](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/Android.bp#17088) 将它编译成独立的 `cc_binary`，并列入 [`perfetto-extras`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/Android.bp#17481)。

`anomaly_dump` 是示例约定的名称。录制客户端在创建会话时已用 `trigger_config` 声明触发条件和动作。触发命令无需提供会话编号、输出路径或保存策略。同名触发器可以匹配多个会话。

![STOP 与 CLONE 的共同触发路径，从 trigger_perfetto 初始化连接到 traced 匹配会话](images/perfetto-m04.svg)

1. **解析命令**　[`main()`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/perfetto_cmd/trigger_perfetto_main.cc#21) 调用 [`TriggerPerfettoMain()`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/perfetto_cmd/trigger_perfetto.cc#41)，收集一个或多个名称，创建 `TriggerProducer` 并运行事件循环。
2. **初始化连接**　[`TriggerProducer`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/perfetto_cmd/trigger_producer.cc#28) 调用 `ProducerIPCClient::Connect`，连接 `/dev/socket/traced_producer`。[客户端](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/tracing/ipc/producer/producer_ipc_client_impl.cc#170) 通过 `InitializeConnection` 上报生产者名 `perfetto_cmd_producer`，初始化成功后回调 `TriggerProducer::OnConnect()`。配置 `producer_name_regex` 时，应匹配这个生产者名。
3. **提交名称**　`OnConnect()` 调用 `ActivateTriggers`。[`ProducerIPCClientImpl`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/tracing/ipc/producer/producer_ipc_client_impl.cc#548) 将名称填入 [`ActivateTriggersRequest.trigger_names`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/protos/perfetto/ipc/producer_port.proto#273)，通过 Perfetto IPC 发送协议缓冲区（Protocol Buffers，Protobuf）消息。请求只携带名称列表，不经过轨迹数据的 SMB。
4. **服务端匹配**　[`ProducerIPCService::ActivateTriggers`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/tracing/ipc/service/producer_ipc_service.cc#346) 从连接取得发送方，经 [`ProducerEndpointImpl`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/tracing/service/tracing_service_impl.cc#4671) 将生产者标识和名称列表传给 [`TracingServiceImpl::ActivateTriggers`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/tracing/service/tracing_service_impl.cc#1605)。服务逐一匹配各会话配置中的触发器名称，排除只读副本，再检查生产者约束、跳过概率与限流条件。
5. **执行触发动作**　通过检查后，`traced` 记录触发时刻，按会话配置执行对应的动作。本文的 STOP 和 CLONE 路径最终都由录制客户端调用 `ReadBuffers` 回读，随后在 `OnTraceData` 中写入轨迹包。

| [触发模式](https://perfetto.dev/docs/reference/trace-config-proto) | 命中前 | 命中后的动作 |
| --- | --- | --- |
| `START_TRACING` | 会话已配置，尚未采集 | `traced` 启动已配置的会话，采集 `stop_delay_ms` 后结束。无法补录触发前的历史 |
| `STOP_TRACING` | 持续采集 | 首次命中后延迟停录，后续命中不会重置倒计时。消费者回读原会话 |
| `CLONE_SNAPSHOT` | 持续采集 | 延时后通知消费者请求快照，消费者另建连接回读副本，主会话继续采集 |

**退出码 0 只表示触发工具完成本地发送流程。** Android 15 的 `TriggerProducer` 为连接和发送设置 10 秒本地超时。调用 `ActivateTriggers` 后，工具就投递本地成功回调，不等待服务端的匹配结果。协议中的 `ActivateTriggersResponse` 没有命中数或文件名字段。没有匹配会话、触发被限流或后续写盘失败时，工具仍可能正常退出。

### STOP_TRACING 与 init 自动复位流程

![STOP 模式下触发进程退出、录制主线程写入基础文件与下一轮启动条件](images/perfetto-m03.svg)

`traced` 匹配到 `anomaly_dump` 后等待 `stop_delay_ms`，期间继续采集。延时任务调用 [`FlushAndDisableTracing`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/tracing/service/tracing_service_impl.cc#1708) 发起刷出（flush），等待生产者提交剩余数据并确认，或等到刷出超时，再停止数据源。刷出超时可能导致尾部事件缺失。

- **命中触发器**　`EnableTracingResponse` 携带停录状态，录制主线程在 [`OnTracingDisabled`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/perfetto_cmd/perfetto_cmd.cc#1188) 中调用 `ReadbackTraceDataAndQuit`，发出 `ReadBuffers`。每批数据由 `OnTraceData` 调用 `packet_writer_->WritePackets` 写入文件。收到最后一批后，[`FinalizeTraceAndExit`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/perfetto_cmd/perfetto_cmd.cc#1237) 关闭文件流并退出事件循环。
- **到期仍未命中**　服务停止会话，回读不返回轨迹载荷，基础文件通常为 0 字节。部分服务错误也可能返回退出码 0，并删除预建文件。应分别记录空文件、输出缺失和命令失败，结合日志判断原因。

OEM 常驻方案的录制空窗从旧会话停止采集算到新会话实际开始采集，包括回读、保存、脚本清理、可能的等待和重新启用数据源。正常退出时，`restart_period 5` 的起点是服务**上次启动时刻**。若服务已运行 60 秒，退出后即可重启，无需再固定等待 5 秒。参见 [init 重启调度](https://android.googlesource.com/platform/system/core/+/refs/heads/main/init/README.md#190) 和 [消费者协议](https://github.com/google/perfetto/blob/main/protos/perfetto/ipc/consumer_port.proto)。

### CLONE_SNAPSHOT 快照流程

![CLONE 模式下触发进程退出、同一录制进程的快照线程回读副本并写入编号文件](images/perfetto-m02.svg)

主消费者通过 `ObserveEvents` 订阅克隆触发事件。延时到期后，`traced` 通过 `NotifyCloneSnapshotTrigger` 组装事件。`ObserveEventsResponse` 中的 `CloneTriggerHit` 携带原会话标识（tracing session ID，TSID）。客户端在 [`OnObservableEvents`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/perfetto_cmd/perfetto_cmd.cc#1518) 中接收事件，经 `OnCloneSnapshotTriggerReceived` 将任务排入同一进程的快照线程。

[`CloneSessionOnThread`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/perfetto_cmd/perfetto_cmd.cc#1551) 按需创建并复用 `snapshot` 线程。源码中构造的 `perfetto --clone` 参数供线程内新建的 [`PerfettoCmd` 实例](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/perfetto_cmd/perfetto_cmd.cc#1591) 解析。**每次快照新增的是消费者实例和连接，进程标识符（Process ID，PID）保持不变。**

快照消费者发出 `CloneSession`。图中展示刷出成功的路径。默认配置下，服务通过 [`FlushAndCloneSession`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/tracing/service/tracing_service_impl.cc#3781) 发起刷出，再由 `DoCloneBuffers` 创建只读副本。快照线程在 [`OnSessionCloned`](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/perfetto_cmd/perfetto_cmd.cc#1374) 中进入与 STOP 相同的回读流程。`FinalizeTraceAndExit` 结束本次快照任务，主线程仍在运行，快照线程继续等待任务。

**一次快照不会延长主会话寿命。** 接近 `trigger_timeout_ms` 时，延迟触发任务可能来不及执行。会话到期重建仍可能产生空窗。连续触发还需考虑限流、快照排队、刷出、内存复制和磁盘写入开销。参见 [客户端快照线程](https://github.com/google/perfetto/blob/main/src/perfetto_cmd/perfetto_cmd.cc#L1637-L1727) 和 [服务端克隆实现](https://github.com/google/perfetto/blob/main/src/tracing/service/tracing_service_impl.cc#L4720-L4750)。

## 手动录制与触发验证

先在可调试镜像上验证一次完整的录制与回读，两个终端通过 ADB 连接同一台设备。要求系统包含 `perfetto` 和 `trigger_perfetto`，且当前用户可使用系统追踪服务。

### 1. 确认服务和输出目录

```shell
adb shell 'id -Z; getprop persist.traced.enable'
adb shell 'getprop init.svc.traced; getprop init.svc.traced_probes'
adb shell 'command -v perfetto; command -v trigger_perfetto'
adb shell ls -ldZ /data/misc/perfetto-traces
```

标准部署中，`persist.traced.enable` 应为 `1`，两个守护进程均应为 `running`。若追踪被禁用且调试策略允许启用，执行 `adb shell setprop persist.traced.enable 1` 后复查。目录创建、所有者及标签由系统初始化规则管理。

### 2. 最小 STOP 配置

将下列内容保存为主机上的 `ring_trace.pbtxt`。示例给出 120 秒的触发等待上限，命中后继续采集 2 秒，便于同时观察故障和恢复过程。

```protobuf
buffers {
  size_kb: 61440
  fill_policy: RING_BUFFER
}
data_sources {
  config {
    name: "linux.ftrace"
    ftrace_config {
      ftrace_events: "sched/sched_switch"
      ftrace_events: "sched/sched_waking"
      ftrace_events: "power/cpu_frequency"
      ftrace_events: "power/cpu_idle"
      buffer_size_kb: 2048
      drain_period_ms: 250
    }
  }
}
trigger_config {
  trigger_mode: STOP_TRACING
  trigger_timeout_ms: 120000
  triggers {
    name: "anomaly_dump"
    stop_delay_ms: 2000
  }
}
```

本文两种模式均省略 `duration_ms`、`write_into_file` 和 `file_write_period_ms`，使用内存缓冲和客户端回读。较新服务会拒绝将这两种触发模式与 `write_into_file: true` 组合。若设 `stop_delay_ms: 0`，服务收到触发后立即安排停录或克隆，不额外预留事后观察时间。

### 3. 启动、触发与导出

**终端 A** 启动前台会话，记下第一行打印的设备端路径。每次生成新的文件名，避免重新打开已有文件时截断数据。

```shell
adb shell 'id=$(cat /proc/sys/kernel/random/uuid) || exit 1
out=/data/misc/perfetto-traces/manual_$id.perfetto-trace
echo "$out"
perfetto -c - --txt -o "$out"' < ring_trace.pbtxt
```

**终端 B** 在支持查询的系统上执行 `adb shell perfetto --query`，核对新增会话。支持逐会话查询时，可在配置顶层加入 `unique_session_name: "ring_debug"`，按名称匹配 `STARTED` 状态。全局列表中的 `linux.ftrace` 仅说明该数据源已注册。待预期的历史窗口积累完成，在超时前触发。

```shell
adb shell 'trigger_perfetto anomaly_dump; rc=$?; echo "trigger_perfetto exit=$rc"; exit "$rc"'
adb shell logcat -d -s perfetto traced traced_probes ring_trace
```

STOP 模式下等待终端 A 返回，确认输出路径和字节数。在主机终端执行以下命令，粘贴已生成的完整文件路径。手动会话退出后需要重新启动。

```shell
printf '设备端轨迹文件路径 > '
IFS= read -r trace_path
adb shell ls -l "$trace_path"
adb pull "$trace_path" ./
```

触发前和写完文件后，可分别执行 `adb shell pidof perfetto` 比较录制进程的 PID。手动 STOP 完成后，原 PID 应消失。CLONE 每次写完快照后，原 PID 应保留到主会话结束。若有多个客户端，用 `adb shell ps -A -o PID,PPID,ARGS` 按输出路径识别目标进程。`perfetto --query` 本身也会短暂启动一个查询客户端，核对时应排除它。

验证时分开记录三个结果。终端 B 的退出码反映本地发送流程，终端 A 的停录或快照日志反映会话动作，最后用[轨迹验收查询](#触发时刻与调度覆盖)确认文件可解析且覆盖目标时段。若命令成功但未保存，先核对会话是否已启动、触发器名称、生产者约束与限流条件，再查回读和写盘错误。

### 4. 在支持克隆的系统上连续取样

在 Android 15、16 上，保留前面的 `buffers` 和 `data_sources`，用下列内容**替换整个** `trigger_config`，另存为 `ring_clone.pbtxt`。

```protobuf
trigger_config {
  trigger_mode: CLONE_SNAPSHOT
  trigger_timeout_ms: 120000
  triggers {
    name: "anomaly_dump"
    stop_delay_ms: 2000
    max_per_24_h: 20
  }
}
```

将终端 A 的输入文件换为 `ring_clone.pbtxt`。终端 B 触发一次，待日志报告第一份快照写入完成后再触发一次。主会话应仍在运行，输出路径依次为终端 A 所打印路径后追加 `.0`、`.1`。导出这两个文件分别检查，基础文件可以一直为空。重新启动会话后序号从零开始，前缀必须改变。

`max_per_24_h` 限制滚动 24 小时内的触发次数。多次调试时，要把此前同名触发器的使用情况计入排查。

若调试会话和常驻会话可能同时运行，应为两者指定不同的触发器名称，并同步修改触发命令和验收查询。仅区分会话名无法隔离同名触发器。参见 [ProducerPort 的 ActivateTriggers 定义](https://github.com/google/perfetto/blob/main/protos/perfetto/ipc/producer_port.proto#L75-L80)。

## 常驻录制与产品集成

### 录制服务与文件保留

下列示例面向 Android 15、16 的 `userdebug` 或 `eng` 调试镜像。选用已通过手动验证的配置，将 `trigger_timeout_ms` 改为 `86400000`，以 `ring_trace.pbtxt` 为统一部署文件名。STOP 配置也可在 `triggers` 中加入 `max_per_24_h: 20`。为常驻会话单独设置顶层 `unique_session_name: "ring_recorder"`，避免与临时调试会话混淆。

将[录制与轮转脚本](attachments/perfetto-ring-runner.txt)保存为 `ring_trace_runner.sh`。脚本约定单个服务独占 `pf_ring_` 文件前缀。每次启动都会生成新的通用唯一标识符（Universally Unique Identifier，UUID），并把最终路径直接传给 `perfetto -o`。

| 文件或条件 | 处理方式 |
| --- | --- |
| STOP 命中 | 直接写入 `pf_ring_<UUID>.perfetto-trace`，进程退出后记录文件大小和返回码 |
| CLONE 命中 | 逐次写入同一基础路径加 `.0`、`.1` 等后缀的文件，无需等主会话退出即可导出已完成的快照 |
| 未命中或错误 | 区分空文件、基础文件缺失和命令失败。清理已关闭的空文件，非空输出仍须验证 |
| 已关闭的历史轨迹 | 每 60 秒及会话结束时按修改时间从新到旧清理，目标为最多 10 份、合计不超过 640 MiB |

[Android 15](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/perfetto_cmd/perfetto_cmd.cc#1547) 和 [Android 16](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-16.0.0_r1/src/perfetto_cmd/perfetto_cmd.cc#1513) 的命令行客户端用单个快照线程顺序处理普通克隆请求。脚本先读取本轮最高数字序号，清理时跳过基础文件、该序号及扫描期间出现的更高序号。退出后再检查全部文件。若产品改为并行写入，应以明确的文件关闭通知管理生命周期。

这是**软上限**。清理周期内的新文件、保护中的文件和单份就超过预算的最新轨迹均可能使占用超标。生产部署还需预留可用空间并限制并发转储。仅在确认该前缀专用时启用清理。

服务定义保存为 `ring_trace.rc`。

```rc
service ring_trace_recorder /system/bin/sh /system/bin/ring_trace_runner.sh
    class late_start
    user shell
    group shell
    seclabel u:r:shell:s0
    restart_period 5
    disabled

on property:sys.boot_completed=1 && property:persist.traced.enable=1 && property:sys.trace.traced_started=1
    start ring_trace_recorder

on property:persist.traced.enable=0
    stop ring_trace_recorder
```

`disabled` 使服务等待显式启动。省略 `oneshot` 后，服务自行退出会进入重启流程，显式 `stop` 则停止托管。支持该属性的构建由 `traced` 在套接字开始监听后设置 `sys.trace.traced_started=1`。该信号只说明服务已开始监听。未提供该属性的镜像需要调整启动条件，另行检查数据源和会话状态。参见 [traced 初始化](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/src/traced/service/service.cc#222)。

### 调试镜像部署

优先将脚本和服务定义集成到调试镜像。以下临时部署要求设备允许 `adb root` 和 `adb remount`。若重挂载提示需要重启，按提示完成重启后重新确认挂载状态。确认 `persist.traced.enable=1` 且配置和输出目录已经由平台创建，再推送文件。

```shell
adb root
adb wait-for-device
adb remount
adb shell getprop sys.trace.traced_started
adb shell ls -ldZ /data/misc/perfetto-configs /data/misc/perfetto-traces
```

```shell
adb push ring_trace.pbtxt /data/misc/perfetto-configs/ring_trace.pbtxt
adb push ring_trace_runner.sh /system/bin/ring_trace_runner.sh
adb push ring_trace.rc /system/etc/init/ring_trace.rc
adb shell chmod 0644 /data/misc/perfetto-configs/ring_trace.pbtxt /system/etc/init/ring_trace.rc
adb shell chmod 0755 /system/bin/ring_trace_runner.sh
adb shell restorecon /data/misc/perfetto-configs/ring_trace.pbtxt /system/bin/ring_trace_runner.sh /system/etc/init/ring_trace.rc
adb reboot
adb wait-for-device
```

等待 `adb shell getprop sys.boot_completed` 返回 `1`，复查部署结果。触发前后分别保存会话信息和文件清单，以免把旧文件当作本次输出。

```shell
adb shell ls -lZ /system/bin/ring_trace_runner.sh /system/etc/init/ring_trace.rc /data/misc/perfetto-configs/ring_trace.pbtxt
adb shell getprop init.svc.ring_trace_recorder
adb shell perfetto --query
adb shell ls -lt /data/misc/perfetto-traces/
adb shell logcat -d -s init ring_trace perfetto traced traced_probes
```

### 触发入口与权限边界

- **调试命令**　`adb shell trigger_perfetto anomaly_dump` 直接走生产者通道。工具缺失且客户端支持配置触发时，可用 `printf 'activate_triggers: "anomaly_dump"\n' | adb shell perfetto -c - --txt`。此配置只负责发送触发器。
- **OEM 监控进程**　初始化 Perfetto 软件开发工具包（Software Development Kit，SDK）的系统后端后，可直接调用 `perfetto::Tracing::ActivateTriggers({"anomaly_dump"}, 1000)`，无需启动 `trigger_perfetto`。调用立即返回。已连接的后端以及随后 1000 毫秒内建立连接的后端均可收到请求。这个时间与 `stop_delay_ms` 独立。若限制了生产者名称，须核对该进程实际注册的名称。参见 [SDK 接口声明](https://android.googlesource.com/platform/external/perfetto/+/refs/tags/android-15.0.0_r1/include/perfetto/tracing/tracing.h#310)。
- **自定义属性**　产品需要由 `init` 分发时，须定义属性类型、授权写入方和对应的可执行文件域转换。可参考 [AOSP 开机追踪的停止动作](https://github.com/google/perfetto/blob/main/perfetto.rc)，调用 `perfetto -c` 读取仅含 `activate_triggers` 的配置。普通 `shell` 默认无权写 `sys.trace.*`。`exec_background - shell shell` 只指定用户和组，属性复位也不能证明触发成功。

安全增强型 Linux（Security-Enhanced Linux，SELinux）对脚本和子进程分别授权。[AOSP 的 shell 策略](https://android.googlesource.com/platform/system/sepolicy/+/refs/tags/android-15.0.0_r1/private/shell.te#48) 允许其执行 `perfetto` 并转入专用域，脚本对轨迹文件有读取和删除权限，不能据此假设可以重命名。直接写唯一文件名可以避免依赖 `mv`。量产服务应使用独立的最小权限域，按实际读写路径配置文件标签、域转换及套接字访问权限。

量产集成还应将配置按目标协议定义编译为二进制，启动参数改用 `perfetto -c ring_trace.pb -o ...`，同步修改脚本路径。文本解析接口和枚举兼容性见 [Perfetto 配置格式说明](https://perfetto.dev/docs/concepts/config)。

## 环形缓冲区容量与可回溯时长估算

`trigger_timeout_ms` 决定这一轮最多等待多久。故障发生前能保留多少历史，取决于触发、保存时机和中央缓冲区在负载下的写入速度。若希望保存故障前 20 秒，从故障发生到检测器发出触发又用了 1 秒，还要在触发后采集 2 秒，则至少要为这 23 秒的数据留出空间。

**中央容量（MiB）≈ 高负载写入速率（MiB/s）×（故障前窗口 + 检测与传递延迟 + 触发后窗口）× 余量系数**。各时间量用秒表示。余量还需考虑写入突发、调度和刷出延迟。

| 估算条件 | 所需容量 |
| --- | ---: |
| 假设持续写入 2 MiB/s，保留 20 秒 | 40 MiB |
| 只计 20 秒历史并加 30% 余量 | 52 MiB |
| 再计 1 秒检测延迟和 2 秒触发后窗口 | 59.8 MiB，示例取 60 MiB，即 61440 KiB |

`buffers.size_kb` 为中央缓冲区容量。`ftrace_config.buffer_size_kb` 为每 CPU 请求的内核容量。8 核各 2048 KiB 合计约 16 MiB，另有共享内存及克隆副本开销。多会话共享内核追踪时，实际容量和拉取周期可能不同，参见 [FtraceConfig](https://github.com/google/perfetto/blob/main/protos/perfetto/config/ftrace/ftrace_config.proto)。

**标定时避免用已回卷的文件体积除以会话总时长。** 40 MiB 缓冲按 2 MiB/s 写入，约 20 秒即回卷。第 30 秒保存时，用约 40 MiB 除以 30 秒只得到 1.33 MiB/s。可另开确保不回卷的短会话，或读取该缓冲区的累计写入字节数，除以同一统计周期的实际采集秒数及 1048576。应在目标负载下重复测量，并核对最终可用窗口。参见 [TraceStats 字段定义](https://github.com/google/perfetto/blob/main/protos/perfetto/common/trace_stats.proto)。

## 轨迹验收与故障定位

将轨迹导入 [Perfetto UI](https://ui.perfetto.dev/) 或使用本机 Trace Processor。以下查询适用于能解析触发事件的版本，分别检查触发时间、调度记录范围和丢失统计。

### 触发时刻与调度覆盖

```sql
WITH hits AS (
  SELECT DISTINCT s.ts
  FROM slice AS s JOIN track AS t ON s.track_id = t.id
  WHERE t.name = 'Trace Triggers' AND s.name = 'anomaly_dump'
), bounds AS (
  SELECT MIN(ts) AS first_ts, MAX(ts) AS last_ts FROM sched
)
SELECT hits.ts AS trigger_ns,
       ROUND((hits.ts - first_ts) / 1e9, 3) AS before_s,
       ROUND((last_ts - hits.ts) / 1e9, 3) AS after_s
FROM hits CROSS JOIN bounds
ORDER BY trigger_ns;
```

`before_s` 和 `after_s` 以触发标记为基准，度量到最早、最晚调度切片起点的距离。示例希望覆盖故障前 20 秒，检测用时 1 秒，因此触发前至少要看到约 21 秒的调度历史。首尾范围只能粗估，必须结合目标线程的 `thread_state`、各 CPU 的调度事件密度和缺失计数检查中间是否有断档。查询无行时检查触发器名、文件和解析器版本。时间列为空时检查是否采到了调度事件。

### 覆盖旧数据与事件丢失

```sql
SELECT name, idx, value
FROM stats
WHERE name IN (
  'traced_buf_bytes_written', 'traced_buf_chunks_overwritten',
  'traced_buf_chunks_discarded', 'ftrace_cpu_overrun_begin',
  'ftrace_cpu_overrun_end', 'ftrace_cpu_overrun_delta'
)
ORDER BY name, idx;
```

- **中央环形缓冲区**　`idx` 表示缓冲区编号。`traced_buf_chunks_overwritten` 在长时间循环录制时可以增长。若目标窗口不足，应减少事件量或扩大容量。使用丢弃策略时另看 `traced_buf_chunks_discarded`。
- **内核缓冲区**　`idx` 表示 CPU 编号。`ftrace_cpu_overrun_delta` 大于零说明该核采集期间发生了覆盖。若缺少增量，检查同一 CPU 的起止值是否齐全。缺失统计不能当作零。优先核对热点 CPU 的事件量、拉取间隔及内核缓冲容量。

`perfetto --query` 用于检查服务和会话状态。以上计数来自轨迹内的 `stats` 表，两者用途不同。参见 [Perfetto 数据丢失诊断](https://perfetto.dev/docs/concepts/buffers)。

### 常驻方案验收

| 场景 | 验收条件 | 异常时优先核对 |
| --- | --- | --- |
| STOP 命中 | 新文件可解析，目标事件在窗口内，重建的会话能再次触发 | 新旧会话标识、停采至下次采集的间隔、脚本返回码 |
| 无触发超时 | 短超时下空文件得到清理，服务重建，无虚假保存成功记录 | 区分正常到期、配置解析失败、服务拒绝与目录权限错误 |
| CLONE 连续触发 | 主会话标识保持不变，两份不同后缀的快照均能解析 | 限流、剩余会话时间、快照队列、可用内存和磁盘空间 |
| 跨会话重启 | 新前缀从 `.0` 开始，保留范围内的旧快照内容不变 | 前缀冲突、重复录制实例、清理时机 |
| 触发风暴或高负载 | 回溯窗口满足目标，超量文件可回收，内核丢失有记录 | 限流与磁盘配额分开核查，同时观察保存操作对业务的影响 |

## 参考资料

- [Perfetto 在 Android 上录制轨迹](https://perfetto.dev/docs/quickstart/android-tracing)
- [追踪服务与触发器匹配实现](https://github.com/google/perfetto/blob/main/src/tracing/service/tracing_service_impl.cc)
- [消费端命令行与轨迹输出](https://github.com/google/perfetto/blob/main/src/perfetto_cmd/perfetto_cmd.cc)
- [触发命令入口](https://github.com/google/perfetto/blob/main/src/perfetto_cmd/trigger_perfetto.cc)和[触发生产者](https://github.com/google/perfetto/blob/main/src/perfetto_cmd/trigger_producer.cc)
