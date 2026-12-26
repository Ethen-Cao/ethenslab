---
title: SA8397 双虚拟机 AI 推理架构
type: platform-realization
status: reviewed
publish: true
description: 在 SA8397 上，Linux 和 Android 应用可分别调用 HTP。Hybrid FastRPC 将通道配置、调用消息和张量读写分开处理。
date: '2026-08-18'
updated: '2026-12-26'
scope:
  hardware: SA8397 · Hexagon HTP V81
  software: Android GVM · Linux 6.6 PVM · Gunyah · Hybrid FastRPC · QNN HTP
tags:
- 端侧推理
- 跨虚拟机
- SA8397
- ONNX Runtime
- QNN EP
- QNN
- Hybrid FastRPC
- FastRPC
- GLink
- HTP
- NPU
- qcrosvm
- GVM
- PVM
- Qualcomm
- 虚拟化
url: /gunyah/aistack-architecture/
---

# SA8397 双虚拟机 AI 推理架构

SA8397 的 Android 客户虚拟机（Guest Virtual Machine，GVM）和 Linux 主虚拟机（Primary Virtual Machine，PVM）都能独立发起推理。两侧应用各自管理模型。分配给 Hexagon 张量处理器（Hexagon Tensor Processor，HTP）的计算任务由数字信号处理器（Digital Signal Processor，DSP）侧的运行时调度。

除了运行本地应用，PVM 还负责为 GVM 建立访问 DSP 所需的通道和内存映射（memory mapping）。在 Hybrid FastRPC 配置下，**GVM 通过 virtio 向 PVM 申请资源，通过 GLink 与 DSP 交换调用消息**。后续推理可以复用已建立的通道和映射。

## 1. 软件架构总图

图 1 以 Linux 应用直接调用 Qualcomm AI Engine Direct（QNN）、Android 语音应用通过 ONNX Runtime（ORT）接入 QNN 为例。两侧都使用 HTP 后端（backend）和 FastRPC 客户端。图中的 `«OSProcess»` 表示进程边界，高通平台进程按可执行文件名标注。

![SA8397 双虚拟机推理架构与 DSP 侧的 GLink 透传配置、FastRPC 会话控制和 HTP 调用分派](images/aistack-architecture-inline-1.svg)

| 图中组件名称 | 运行位置 | 职责与交互 |
| --- | --- | --- |
| QNN API | PVM · Linux 推理应用 | Linux 应用通过这组接口创建或加载计算图（computation graph），指定 HTP 后端并提交执行请求。 |
| QNN HTP Backend | PVM · Linux 推理应用 | 为应用指定的计算图准备 HTP 执行资源，通过代理库（Stub）把远端操作和参数交给 FastRPC 客户端。 |
| FastRPC Client | PVM · Linux 推理应用 | `libcdsprpc.so` 通过本地进程间通信（Inter-Process Communication，IPC）向 `fastrpc-rm` 申请通道和内存映射。 |
| FastRPC RM | PVM · `fastrpc-rm` | 资源管理器（Resource Manager，RM）为本地客户端和 `vhost-user-frpc` 打开或关闭 DSP 通道，建立或撤销设备地址映射。需要 DSP 参与的会话（session）控制消息经 GLink 发送。 |
| GLink Service | PVM · `glink_service_lrm` | 为 PVM 进程提供 GLink 通信接口，使用不同的逻辑通道传输 FastRPC 消息和 GLink 透传配置。 |
| VMM | PVM · `qcrosvm` | 虚拟机管理器（Virtual Machine Monitor，VMM）为 GVM 配置虚拟设备，通过 vhost-user 与两个设备后端协商队列和共享内存（shared memory）。 |
| FastRPC Backend | PVM · `vhost-user-frpc` | 从虚拟队列（virtqueue）接收 GVM 的通道和映射请求，交给 `fastrpc-rm` 处理，再将应答写回队列。 |
| GLink Backend | PVM · `vhost-user-glinkpassthrough` | 向 GVM 桥接驱动提供通信区的地址和长度，并将同一份配置交给 GLink 透传服务。 |
| GLink Passthrough | PVM · `glink-passthrough-service` | 通过 `glink_service_lrm` 打开透传控制通道，向 DSP 发送通信区配置消息 `CMA_INFO`。 |
| ORT / QNN EP | GVM · Android 语音应用 | ORT 负责划分和调度计算图。QNN 执行提供程序（QNN Execution Provider，QNN EP）把支持的子图（subgraph）提交给 QNN，执行完成后将结果交回 ORT。 |
| QNN HTP Backend | GVM · Android 语音应用 | 为 QNN EP 提交的子图准备 HTP 执行资源，通过 Stub 调用本进程的 FastRPC 客户端。 |
| FastRPC Client | GVM · Android 语音应用 | `libcdsprpc.so` 打开目标 DSP 对应的设备节点（device node），通过 `ioctl` 向 GVM 内核提交资源请求和远程过程调用（Remote Procedure Call，RPC）。 |
| FastRPC Driver | GVM · Android 内核 | 通过 virtio 向 PVM 申请资源，通过远程处理器消息传递（Remote Processor Messaging，RPMsg）接口和 GLink 向 DSP 发送常规 RPC。收到应答后，按调用标识匹配请求并唤醒等待线程。 |
| Virtio GLink Bridge | GVM · Android 内核 | 向 GLink 后端请求通信区配置，映射通信区并注册 GLink 通道，将初始化结果返回后端。 |
| RPMsg / GLink | GVM · Android 内核 | RPMsg 将 FastRPC 驱动接入 GLink。GLink 通过共享队列传递调用消息和应答。 |
| Gunyah Hypervisor | SA8397 虚拟化层 | 隔离两台虚拟机的运行环境，控制它们对共享内存的访问。 |
| GLink Transport | Hexagon DSP · PVM 通信端 | 按 GLink 逻辑通道将透传配置交给 GLink 控制端，将 FastRPC 消息交给 FastRPC 服务。 |
| GLink Control | Hexagon DSP · 透传控制端 | 处理 `CMA_INFO`，根据通信区地址和长度配置与 GVM 共享的收发队列。 |
| FastRPC Service | Hexagon DSP · FastRPC 服务端 | 处理来自 PVM 的会话控制消息。收到 HTP 调用时，根据目标对象将请求交给相应的服务端库（Skeleton，Skel），并经原通道返回应答。 |
| `pvm : HTP Skel` | Hexagon DSP · PVM 请求 | 解析 Linux 应用发起的 HTP 调用，将方法和参数分派给 HTP 运行时。 |
| `gvm : HTP Skel` | Hexagon DSP · GVM 请求 | 解析 Android 应用发起的 HTP 调用，将方法和参数分派给 HTP 运行时。 |
| HTP Runtime | Hexagon DSP · 目标域 | 根据调用参数定位输入和输出缓冲区（buffer），调度 HTP 执行计算，将结果写入输出缓冲区并返回执行状态。 |

图 1 中的 DSP 侧组件表示消息处理职责，不对应特定的固件进程名。`pvm : HTP Skel` 和 `gvm : HTP Skel` 按调用来源区分角色。两侧实际使用的 DSP 域和计算资源取决于设备选择与会话配置。

### 1.1 PVM 本地推理

Linux 应用在 PVM 内通过本地 IPC 申请 DSP 资源，无需访问 GVM 的虚拟设备。`fastrpc-rm` 通过 `glink_service_lrm` 与目标 DSP 域通信。Linux 内核负责设备访问、中断处理和内存映射。

图 1 的 PVM 路径表示组件之间的逻辑调用关系。特定后端是否逐次通过 RM 转发执行请求，仍需运行时跟踪确认。

### 1.2 GVM 推理与 PVM 资源服务

Android 进程通过 FastRPC 设备节点申请资源和发起调用。GVM 驱动根据操作类型选择通信对端。

| 操作 | GVM 侧接口 | 对端 | 返回内容 |
| --- | --- | --- | --- |
| 查询能力、打开或关闭通道 | FastRPC 虚拟队列 | PVM 的 FastRPC 后端及资源管理器 | 能力信息、通道标识或操作状态 |
| 建立或撤销设备地址映射 | FastRPC 虚拟队列 | PVM 的 FastRPC 后端及资源管理器 | 映射成功时返回设备地址，撤销时返回操作状态 |
| 提交常规 RPC | RPMsg 和 GLink | DSP 侧的 FastRPC 服务 | 普通应答携带调用标识和返回状态 |

## 2. 数据流总览

在 Android [车载语音推理](language-inference-architecture.md)中，语音服务将连续的特征帧分块，每块组成一个输入张量（tensor），交给声学模型（acoustic model）计算。虚拟机启动时建立通信基础，语音服务加载模型时建立会话，随后每块输入复用同一会话。

### 2.1 虚拟设备与通信通道

启动 GVM 时，`qcrosvm` 通过 [vhost-user 协议](https://www.qemu.org/docs/master/interop/vhost-user.html)分别与 `vhost-user-frpc` 和 `vhost-user-glinkpassthrough` 协商虚拟队列和共享内存。GVM 内核随后初始化两个设备。

- **FastRPC 设备。** 启用设备发现（device discovery）后，GVM 的 FastRPC 前端读取 PVM 提供的域表，按设备类型和实例号识别可用的 DSP 域。
- **GLink 设备。** GVM 内核的桥接驱动（Virtio GLink Bridge）发送初始化请求 `MSG_SETUP`。`vhost-user-glinkpassthrough` 返回通信区的地址和长度。桥接驱动映射通信区、注册 GLink 通道，再向后端返回处理状态。FastRPC 驱动绑定相应的 [RPMsg 端点](https://docs.kernel.org/staging/rpmsg.html)。

DSP 端需要定位同一块通信区。`vhost-user-glinkpassthrough` 通过命名管道（named pipe，也称 FIFO）将通信区信息交给 `glink-passthrough-service`。后者通过 `glink_service_lrm` 打开专用透传控制通道，发送包含通信区地址和长度的 `CMA_INFO`。DSP 侧的 GLink 控制端接收配置，HTP Skel 不参与这一过程。

通道建立后，GVM 和 DSP 通过共享队列交换消息。GVM 的 GLink 驱动写入消息并更新发送队列的写指针，随后通过处理器间通信控制器（Inter-Processor Communication Controller，IPCC）的邮箱（mailbox）通知对端。反向接收时，GVM 的中断处理程序触发接收队列处理，RPMsg 再将消息交给 FastRPC。邮箱负责通知，消息内容保存在共享队列中。

### 2.2 模型加载与会话建立

语音服务加载声学模型并创建 ORT 会话。ORT 根据 QNN EP 支持的算子（operator）划分计算图。QNN EP 为分配到 HTP 的子图准备执行资源。

HTP 后端选定计算设备后，FastRPC 客户端打开对应的设备节点。初始化远端会话时，GVM 驱动通过 virtio 向 PVM 请求打开该域的通道。`vhost-user-frpc` 将请求交给 `fastrpc-rm`。涉及 DSP 的会话控制消息经 `glink_service_lrm` 的 FastRPC 通道送达 DSP 侧的 FastRPC 服务。DSP 加载器将 Skel 装入保护域（Protection Domain，PD）。

当 Skel 随 Android 应用交付且会话启用了反向文件服务时，DSP 加载器可发起反向调用（upcall），由 GVM 推理进程内的 FastRPC 客户端读取库文件。具体会话采用的库来源和读取路径需结合两端的加载记录确认。

通道打开、Skel 加载和子图准备都完成后，后端可以反复使用同一组远端对象。具体流程见 [ONNX Runtime 调用 QNN HTP 的推理流程](onnx-runtime.md)。

### 2.3 一块语音输入的执行与返回

语音服务调用 `Run()`，ORT 执行到 HTP 子图时，QNN EP 通过 `QnnGraph_execute` 提交计算。图 2 以同步调用（synchronous call）成功为例，展开后端使用常规 FastRPC 请求和普通应答的过程。图中的 HTP Client 合并表示 HTP 后端、Stub 和 FastRPC 客户端。

![GVM 提交一次常规 RPC 时的可选映射、DSP 执行和同步返回](images/aistack-architecture-inline-2.svg)

1. **准备参数。** 客户端通过 `ioctl` 提交调用。驱动创建调用上下文（invocation context），检查参数引用的缓冲区。需要新映射时，驱动通过 virtio 发送映射请求，按 `msgid` 匹配应答，检查 `result` 并取得设备地址 `da`。已有映射仍有效时可跳过这一步。
2. **提交调用。** 驱动构造 FastRPC 消息。`ctx` 标识本次调用，`handle` 标识远端对象，`sc` 编码方法和参数数量。`addr` 和 `size` 给出调用缓冲区的设备地址和按页取整的长度。输入数据对设备可见后，驱动通过 RPMsg 和 GLink 发送请求。
3. **执行计算。** DSP 侧的 FastRPC 服务根据 `handle` 定位远端对象，Skel 分派 HTP 方法。HTP 运行时根据参数描述访问输入，调度计算并写入输出缓冲区。普通应答通过 GLink 返回调用标识 `ctx` 和执行状态 `retval`。
4. **交付结果。** 驱动按 `ctx` 找到对应的在途调用，保存状态并唤醒等待线程。后端确认执行成功且输出对 CPU 可见后，QNN EP 将子图结果交回 ORT。整张图执行完成后，语音服务取得当前语音块的模型输出并继续解码。

`msgid` 关联一次资源操作，`ctx` 关联一次远程调用。后续语音块复用映射时，可以持续观察到 RPC 请求和应答，而没有新的映射请求。一次 `Run()` 也可能包含多个 HTP 子图和 CPU 算子，后端还可能使用专用队列。图执行次数、RPC 次数与语音块数之间没有固定比例。

## 3. 调用消息与张量存储

图 2 中的 `QNN_SUCCESS` 表示图执行成功。语音服务需要的模型输出存放在输出缓冲区中。图 3 以输入、输出均已映射为例。蓝色箭头标出两级地址引用。请求中的 `addr` 指向调用缓冲区，缓冲区内的参数描述再指向输入和输出张量。

![GLink 消息、FastRPC 调用缓冲区和已映射张量之间的地址引用与读写方向](images/aistack-architecture-tensors.svg)

### 3.1 通信区、调用缓冲区与张量缓冲区

| 内存用途 | 存放内容 | 生效范围 |
| --- | --- | --- |
| GLink 通信区 | 收发队列、读写位置和通信消息 | 同一通道上的多次通信 |
| FastRPC 调用缓冲区 | 参数描述、地址与长度等信息，以及需要复制的普通参数 | 本次远程调用，底层内存可复用 |
| 已映射的张量缓冲区 | 输入特征、模型状态或输出数据 | 内存注册和映射保持有效的期间 |

例如，一块语音输入包含 32 帧、每帧 80 个 `float32` 特征值，连续存储时占 `32 × 80 × 4 = 10,240` 字节。若该输入已经映射，DSP 可按参数描述读取这 10 KiB 特征数据。GLink 发送的是引用调用缓冲区的消息，无需再把这 10 KiB 数据装入消息。帧数和特征维度仅为算例。

### 3.2 跨虚拟机的设备地址映射

GVM 可通过直接内存访问缓冲区（Direct Memory Access Buffer，DMA-BUF）共享张量。应用的虚拟地址（virtual address）由进程页表解释。DSP 发起的设备访问使用系统内存管理单元（System Memory Management Unit，SMMU）建立的地址映射。GVM 拿到 DMA-BUF 后，仍需为目标设备建立相应的访问权限和地址转换关系。

在这套 Hybrid FastRPC 配置中，GVM 驱动将内存段、长度和映射属性通过虚拟队列提交给 PVM。PVM 的 FastRPC 后端通过本地 IPC 请求 RM 协调设备映射，再把操作状态和成功时取得的设备地址返回 GVM。驱动根据 `da`、参数偏移和长度描述本次访问范围。GLink 通信区的建立只解决消息收发，不能代替张量映射。

### 3.3 输入与输出的可见性

- **输入方向。** CPU 写完特征后，运行时在 DSP 读取前完成必要的同步。对于非一致性内存（non-coherent memory），这可能包括把 CPU 缓存中的脏数据写回内存（cache clean）。
- **输出方向。** DSP 完成写入后，运行时在 CPU 读取前保证结果可见。非一致性内存可能需要使 CPU 缓存中的旧副本失效（cache invalidation）。

GVM 驱动在发送前使用 `dma_wmb()`，在确认完成后使用 `dma_rmb()`。这两个内存屏障（memory barrier）约束访问顺序。具体缓存维护由硬件一致性、内存分配器和[缓冲区的访问约定](https://docs.kernel.org/driver-api/dma-buf.html)决定，不能由屏障推断每次调用都执行了缓存清理。

未映射的普通参数还涉及数据复制。驱动将输入复制到调用缓冲区，并在完成后将输出复制回用户空间。一次调用可以同时使用映射参数和普通参数。

[QNN EP 的共享内存分配器](https://onnxruntime.ai/docs/execution-providers/QNN-ExecutionProvider.html)由 `enable_htp_shared_memory_allocator` 控制，默认关闭，启用时需要 `libcdsprpc.so`。判断语音输入能否实现零拷贝（zero-copy），还需确认特征提取模块写入的缓冲区是否就是 ORT 绑定并由 QNN 注册的那一块。

## 4. 双虚拟机的设备选择与隔离

### 4.1 NSP 实例与 FastRPC 设备节点

FastRPC 以神经信号处理器（Neural Signal Processor，NSP）实例标识可承载 HTP 计算的 DSP 域。SA8397 的 GVM 设备树（device tree）在此配置下声明了四个实例。启用设备发现后，驱动从匹配的域表项取得逻辑域标识（logical domain ID），为成功注册的通道创建设备节点。

| NSP 实例 | GVM 设备节点 | 兼容名称 |
| --- | --- | --- |
| 0 | `/dev/fastrpc-nsp1000` | `cdsp` |
| 1 | `/dev/fastrpc-nsp1001` | `cdsp1` |
| 2 | `/dev/fastrpc-nsp1002` | 无 |
| 3 | `/dev/fastrpc-nsp1003` | 无 |

本配置的 NSP 类型为 `type=1`，节点后缀由 `type × 1000 + instance_id` 生成。实例 0 和 1 还可分别注册 `/dev/fastrpc-cdsp` 和 `/dev/fastrpc-cdsp1`，对应的安全入口以 `-secure` 结尾。这些兼容入口不会增加可用实例数。

PVM 和 GVM 的原生 QNN 应用都可以通过 `QnnDevice_getPlatformInfo` 枚举设备。Qualcomm AI Runtime（QAIRT）2.41 SDK 随附的 HTP 选域示例按 `deviceId` 选取设备信息，在 `QnnDevice_Config_t` 中设置 `QNN_DEVICE_CONFIG_OPTION_PLATFORM_INFO`，再将配置传给 `QnnDevice_create`。

使用 ORT 时还需核对 QNN EP 的实际设备配置。QNN 的 `deviceId`、GVM 节点后缀和 FastRPC 的 `domain_id` 属于不同编号体系，不能直接按数字配对。

### 4.2 两侧会话与计算资源

Android 语音服务和 Linux 本地应用分别持有 QNN 上下文（QNN context）。每个上下文管理本进程创建或从二进制文件恢复的计算图及其资源。某一侧关闭模型时，另一侧的应用仍按自己的会话管理模型和缓冲区。

进程地址空间相互隔离，计算资源仍可能发生争用。若语音推理耗时在 Linux 任务启动后上升，首先需要关联两侧选定的 DSP 域和实际执行时间窗。两侧任务使用同一目标且执行请求重叠时，可分别比较单侧运行与双侧并发时的排队时间和 HTP 执行时间。若排队时间增加而 HTP 执行时间稳定，额外时延主要发生在计算开始前。

即使两侧选择不同的 NSP 域，也可能共享内存带宽、功耗预算和温控策略。若排队时间稳定而 HTP 执行时间变长，可对照同一时间窗的内存带宽、计算频率和温控记录。若延迟集中在新建通道或映射阶段，则需同时检查 PVM 资源服务的响应时间。

### 4.3 组件部署与运行位置 {#43-组件物理隔离}

GVM 源码树的预编译目录和 PVM 构建产物的根文件系统（root filesystem）中，`libQnnHtp.so`、`libQnnHtpV81Stub.so`、`libQnnHtpV81Skel.so` 和 `libQnnHtpV81.so` 的内嵌版本标识均为 `AISW_VERSION: 2.46.300`。第 4.1 节的 2.41 仅指选域示例所属的 SDK 版本。

Stub 和 Skel 可以随同一系统镜像交付，分别在 CPU 和 DSP 上执行。两台虚拟机中名称相同的 FastRPC 客户端库对接各自的操作系统接口。

| 执行位置 | 组件 | 职责 |
| --- | --- | --- |
| GVM 或 PVM 的 AArch64 进程 | `libQnnHtp.so`、`libQnnHtpV81Stub.so` | 管理 HTP 后端，封装远端操作 |
| GVM 的 AArch64 进程 | `libcdsprpc.so` | 经设备节点和 `ioctl` 访问 Hybrid FastRPC 驱动 |
| PVM 的 AArch64 进程 | `libcdsprpc.so` | 经本地 IPC 访问资源管理服务 |
| Hexagon DSP 的保护域 | `libQnnHtpV81Skel.so`、`libQnnHtpV81.so` | 分派远端调用，执行 HTP 后端逻辑 |

## 5. 运行观察与调试

### 5.1 确认实际使用的通道

#### Android GVM

在具备读取权限的 Android 调试环境中，`/dev` 显示已注册的设备入口，`/sys/kernel/fastrpc` 提供启用设备发现后注册的域属性。

```sh
ls -l /dev/fastrpc*
for d in /sys/kernel/fastrpc/*; do
    [ -r "$d/domain_id" ] || continue
    printf '%s' "$d"
    for key in name type instance_id domain_id status legacy_name; do
        [ -r "$d/$key" ] && printf ' %s=%s' "$key" "$(cat "$d/$key")"
    done
    printf '\n'
done
```

启用设备发现时，`status=1` 表示通道在线，`status=0` 表示离线。通道移除时，驱动还会删除域目录和设备节点，故障期间可能已无法读取 `status`。目标进程的 `/proc/<pid>/fd` 可确认打开的 FastRPC 设备。核对实机库版本时，CPU 侧以 `/proc/<pid>/maps` 中映射的库文件为准，DSP 侧需结合保护域的加载记录确认实际使用的 Skel 及其来源。模型空闲时，进程也可以持有这些资源。实际执行过的子图需要从 ORT 分配记录和 QNN 后端执行事件中确认。

#### Linux PVM

Linux 本地推理进程从 QNN 设备枚举结果、创建时的设备配置和后端执行记录确认目标域。与 GVM 对照时，按各侧的设备标识关联到实际 DSP 域，再比较同一时间窗内的执行事件。

PVM 通过 systemd 管理图 1 中的高通平台进程。`glink_service_lrm` 对应的服务单元名为 `glink-service-lrm.service`。其余五个单元的名称由可执行文件名加 `.service` 构成。

```sh
systemctl show -p Id -p ActiveState -p SubState -p MainPID -p NRestarts \
    qcrosvm.service fastrpc-rm.service vhost-user-frpc.service \
    glink-service-lrm.service vhost-user-glinkpassthrough.service \
    glink-passthrough-service.service
```

`journalctl -b -u <服务单元名> -o short-monotonic` 可显示该服务本次启动后的日志。映射异常涉及 `vhost-user-frpc` 和 `fastrpc-rm`。GLink 通信区注册异常时，GVM 侧配置对应 `vhost-user-glinkpassthrough`，DSP 侧配置涉及 `glink-passthrough-service` 和 `glink_service_lrm`。服务状态无法证明某次请求已完成。如果日志未记录单次映射的标识或结果，可从 GVM 驱动的请求和应答记录核对 `msgid`、`result` 和 `da`。

### 5.2 区分资源等待与计算等待

| 现象 | 核对的记录 | 判断依据 |
| --- | --- | --- |
| 首次运行慢，后续稳定 | 创建会话、加载 Skel、准备子图、首次映射和图执行的分段耗时 | 首次初始化与后续每块语音的处理成本分开统计 |
| 更换缓冲区后一直等待 | GVM 发出的映射请求、PVM 后端应答及设备地址 | 新映射未建立时，依赖它的 RPC 还无法发送 |
| 映射已成功，调用迟迟未返回 | 同一通道和 `ctx` 下的发送结果、应答状态与轮询记录 | 发送成功仅表示传输层接受了消息 |
| RPC 已完成，语音服务仍未取得结果 | 同一 `Run()` 中后续子图、CPU 算子、输出同步及解码开始时间 | 单次 RPC 完成时，整次模型执行可能仍在进行 |

驱动支持提前唤醒（early wake-up）和轮询（polling）。提前通知后，CPU 仍需检查完成状态。轮询模式可从共享内存确认完成。中断次数和通知线程的唤醒次数都不能代替图执行记录。跨虚拟机比较时间戳（timestamp）时，需要校准时钟并统一时间单位。

### 5.3 超时与 DSP 重启

同步调用在上层等待超时后，远端计算可能仍在进行。异步执行（asynchronous execution）也存在相同的资源约束。只有在执行完成或后端确认访问已经终止后，应用才能注销和释放关联缓冲区。

DSP 发生子系统重启（Subsystem Restart，SSR）时，GVM 驱动移除受影响域的通道，并以 `EPIPE` 唤醒仍在等待的调用。该域旧会话的远端句柄、计算图和缓冲区注册不能继续使用。GLink 重新注册且通道上线后，应用仍需重建会话、恢复计算图并重新注册内存。

远端会话失效与主机缓冲区的释放是两个事件。CPU 侧仍持有的 DMA-BUF 可能继续存在，重新使用前需要确认它在新会话中的映射。其他 DSP 域的状态按各自的通道和会话记录判断。
