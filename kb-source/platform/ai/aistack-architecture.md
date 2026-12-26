---
title: SA8397 双虚拟机 AI 推理架构
type: platform-realization
status: unreviewed
publish: true
description: 以 ONNX Runtime 调用 QNN 为例，追踪请求如何跨虚拟机送到 HTP 以及结果如何返回，并给出分层调试入口。
date: '2026-08-18'
updated: '2026-12-26'
tags:
- 端侧推理
- 跨虚拟机
- SA8397
- ONNX Runtime
- QNN EP
- QNN
- FastRPC
- HTP
- NPU
- qcrosvm
- GVM
- PVM
- debug
- Qualcomm
- AI
- 虚拟化
url: /gunyah/aistack-architecture/
---

# SA8397 双虚拟机 AI 推理架构

## 1. 软件架构总图

图中实线箭头为**请求数据流**（自上而下），虚线箭头为**应答/控制流**（自下而上）。


![SA8397 双虚拟机 AI 推理架构](images/aistack-architecture-inline-1.svg)


## 2. 数据流总览

**一次 NPU 推理的完整往返**：

```text
[请求] GVM 应用 → libQnnHtp.so → libQnnHtpV81Stub.so → libcdsprpc.so
       → ioctl(/dev/fastrpc-nsp100X) → hfastrpc 驱动 → virtio9
       → qcrosvm（vhost-user-frpc 设备，label 45）
       → PVM vhost-user-frpc 守护 → fastrpc-rm → glink_service_lrm
       → umd_glink 驱动 → GLink/SMEM → NSP（HTP）执行
[应答] NSP 结果经 GLink 原路返回，GVM 侧由 callback 线程收包
       （dspsignal_wait / notif_fastrpc_thread）
```

**PVM 本地推理路径**（不经过 GVM）：`qcxserver 等 → libQnnHtp/libcdsprpc → LRM 消息队列（/dev/shm/lrmc_*）→ glink_service_lrm → umd_glink → DSP`。

**资源释放路径**：应用释放 QNN graph/context → `libcdsprpc.so` 销毁 FastRPC context/domain → GVM `hfastrpc` 经 virtio 通知 PVM `vhost-user-frpc` → `fastrpc-rm` 反注册 PD 和上下文 → `glink_service_lrm` 通知 DSP 回收远端资源。释放路径与请求路径方向相反，并需要两侧共同确认完成。

## 3. 组件工作原理

### 3.1 qnnx · QNN 执行引擎（GVM）

- **作用**：模型的加载、编译与执行调度。应用层把 ONNX/自研模型交给 QNN，QNN 把图编译为 HTP 可执行二进制并调度到 NPU。
- **工作原理**：
  - 应用通过 QNN API 或上层模型封装创建 backend、device、context 和 graph，并提交输入/输出 tensor；
  - `libQnnHtp.so` 负责 HTP 后端管理（图编译、上下文、profiling），`libQnnHtpV81Stub.so` 是与 DSP 通信的桩，最终所有 RPC 经 `libcdsprpc.so` 发出；
  - 设备选择最终落到 FastRPC domain：一个进程可以同时连接 `/dev/fastrpc-nsp1000~1003`，但 graph 如何分配到四颗 NSP 由应用配置、QNN backend 策略和平台资源策略共同决定；
  - 另有 `libQnnHtpPrepare.so`（离线编译）、`libQnnHtpProfilingReader.so`（性能采集），以及备用的 CPU/GPU/DSP/HTA 后端库。

### 3.2 libcdsprpc.so（GVM/PVM 两侧均有）

- **作用**：FastRPC 客户端库，应用与 DSP 之间所有 RPC 的统一入口。
- **工作原理**：QNN stub 将远端函数调用编码为 FastRPC invoke，`libcdsprpc.so` 负责句柄、参数封送、设备 ioctl、应答和异步事件分发。一个 domain 中常见三类运行时线程：
  - **Listener/reverse-RPC 线程**：处理 DSP 主动发回的服务请求；
  - **Notification 线程**：接收 PD 状态等异步通知；
  - **Signal/callback 线程**：等待 DSP signal，并唤醒上层队列或回调。
- graph execute、context 管理和 listener 循环都可能经过通用 invoke 入口。基础设施线程负责通信控制面，不代表对应 NSP 正在执行多少个 graph，也不能用线程数量衡量 NPU 负载。

#### 3.2.1 四颗 NSP 与 FastRPC 通道的映射

SA8397 提供四个 HTP/NSP 计算实例。GVM 将它们暴露为四个独立的 FastRPC 设备节点，PVM 则通过对应的 SCMI 节点管理每颗 NSP 的电源、时钟和配置：

| 计算实例 | GVM FastRPC 节点 | PVM 控制节点 | 运行时含义 |
|---|---|---|---|
| NSP0 | `/dev/fastrpc-nsp1000` | `/dev/scmi_nsp0` | 独立的 FastRPC domain、QNN context 和执行资源 |
| NSP1 | `/dev/fastrpc-nsp1001` | `/dev/scmi_nsp1` | 独立的 FastRPC domain、QNN context 和执行资源 |
| NSP2 | `/dev/fastrpc-nsp1002` | `/dev/scmi_nsp2` | 独立的 FastRPC domain、QNN context 和执行资源 |
| NSP3 | `/dev/fastrpc-nsp1003` | `/dev/scmi_nsp3` | 独立的 FastRPC domain、QNN context 和执行资源 |

四颗 NSP 提供的是四条可独立建立 context、提交 graph 和回收资源的执行通道，并不等于系统会自动做全局负载均衡。应用或平台需要明确模型放置、并发上限、优先级和失败隔离策略；QNN/FastRPC 的 listener、notification、signal 线程只是每条通道的通信配套线程。

### 3.3 hfastrpc 驱动（GVM 内核）

- **作用**：GVM 内的 FastRPC 虚拟设备驱动。应用打开的 `/dev/fastrpc-*` 节点由它实现，RPC 请求打包后经 virtio（virtio9）送出 GVM。
- **工作原理**：GVM 看不到真实 DSP——context 创建/销毁、PD 注册、invoke 和 signal 等 FastRPC 语义都被编码为 virtio 消息交给 Hypervisor。context 销毁或 fd 关闭时，驱动还要与 PVM 后端协同完成 domain 释放，因此这里也是 GVM 与 PVM 生命周期同步的边界。

### 3.4 vhost-user-frpc（PVM）

- **作用**：GVM FastRPC 虚拟设备在 PVM 侧的后端，在虚拟机边界两侧转换 virtio 请求与 PVM FastRPC 操作。
- **工作原理**：上游监听 `/tmp/sock_file_frpc`，由 qcrosvm 以 `label=45` 接入；下游把 invoke、context 和 domain 生命周期请求交给 `fastrpc-rm`，并将处理结果沿 vhost-user socket 返回 GVM。它不直接执行模型，也不直接访问 NSP。

### 3.5 fastrpc-rm（PVM）

- **作用**：FastRPC 资源管理器。管理 Protection Domain（PD）、元数据上下文（mdctx）、在途 RPC 应答。
- **工作原理**：日志前缀 `[FRPC_RM]`。关键动作：`frpc_deregister`（PD 反注册）、`reset_pd_info`（等待在途 RPC 应答后重置）、`frpc_mdctx_remove`（移除元数据上下文并回执 err 码）。

### 3.6 glink_service_lrm（PVM）

- **作用**：GLink 传输服务，PVM 与 7 个 DSP 子系统（adsp0/1/2、cdsp0/1/2/3）之间的唯一通信管道。
- **工作原理**：启动参数 `-s adsp0_0_0_0 -s cdsp0_0_0_0 -s cdsp1_0_0_0 ...` 逐个子系统建立 GLink 通道；向下通过 `umd_glink` 设备与 SMEM 硬件邮箱收发数据；向上同时服务两类客户端——PVM 本地（经 `/dev/shm/lrmc_rq_*` 消息队列）与 GVM（经 vhost-user-frpc）。向 DSP 发信通过 `glink_os_send_interrupt intr(N)` 触发中断。

### 3.7 PVM 本地 AI 服务

- **qcxserver（相机服务）**：进程 fd 实测持有 `/dev/shm/lrmc_rq_*`/`lrmc_sq_*` 消息队列与 `/dev/kiumd`， 加载相机管线中的 AI 推理（如人脸/场景识别）走 PVM 本地的 QNN→FastRPC→GLink 路径，不经 GVM。
- **oms_main**：乘员监控服务
- **AIService**：PVM 侧 AI 服务进程。
- **nspconfig_service / nsp_drv**：NPU 配置服务与驱动工具（`nsp_drv` 是唯一持有 `/dev/umd_nsp_drv` 的进程）。

### 3.8 NPU 的电源与配置管理（PVM 内核）

- 4 颗 NPU 通过 SCMI 管理：设备树节点 `scmi_nsp0~scmi_nsp3`，用户态设备 `/dev/scmi_nsp0~3`——电源/时钟/频率控制走 SCMI 通道；
- `nsp_sysmon` 负责 NPU 子系统健康监控（subsystem monitor）；
- `umd_nsp_drv`（10,111）为 NSP 用户态驱动接口。

### 3.9 qcrosvm（Hypervisor）

- **作用**：承载 GVM（`--vm=autoghgvm`）的虚拟机管理器，为 GVM 提供全部虚拟设备。
- **工作原理**：AI 栈相关的是 `--vhost-user-frpc`（FastRPC 虚拟化，label 45）与 `--vhost-user-glinkpassthrough`（GLink 直通）；其余 `--vhost-user-hab`（显示/音频/视频/相机等外设）、`--vhost-user-scmi`（电源管理）、`--vhost-user-ssr`（子系统重启事件）与 AI 栈共同构成完整座舱虚拟化环境。

## 4. 应用内调用链：ONNX Runtime × QNN EP

本章描述单个应用进程中，ONNX Runtime 如何通过 QNN Execution Provider 驱动 HTP。这是 §1 总图中 GVM“应用层 → QNN 执行引擎”一段的放大视图。

这条链路的关键是**控制面与数据面分离**：

- **控制面**：模型分区、backend/context/graph 生命周期和 Execute 指令通过 QNN Stub 与 FastRPC 跨处理器传递；
- **数据面**：输入输出 tensor 通过注册的 DMA-BUF/共享内存交换，是否达到零拷贝取决于 allocator、I/O Binding 和 buffer 注册方式。

### 4.1 进程内全链路图

图的上半部分说明组件物理落点，下半部分按时间顺序展示初始化、Skel 侧载和高频推理三条路径。


![SA8397 双虚拟机 AI 推理架构](images/aistack-architecture-inline-2.svg)


### 4.2 三阶段生命周期

**第一阶段：初始化与建图（红色，一次性）**

1. 应用调用 `CreateSession`，ORT 在 CPU 侧读取并解析 `model.onnx`，完成图优化和能力分区；受 QNN EP 支持的子图才会交给 QNN，模型文件本体不会整体发送到 DSP。
2. QNN EP 初始化 Backend Manager（`libQnnHtp.so`）和 Stub（`libQnnHtpV81Stub.so`），通过 FastRPC 建立 context/domain 通道。
3. 远端 QuRT 环境被唤醒并创建 Signed PD，为加载 Skel、创建 graph 和执行推理准备隔离的运行环境。

**第二阶段：Skel 侧载回环（蓝色，反向请求）**

1. Signed PD 请求加载 HTP 的 DSP 侧服务实现（步骤 4）。
2. 请求通过 reverse-RPC/Upcall 返回 CPU 侧；在本平台上逻辑链路跨越 GLink、PVM FastRPC 后端、virtio 和 GVM hfastrpc（步骤 5）。
3. FastRPC 按 `ADSP_LIBRARY_PATH` 或平台默认搜索路径定位 `libQnnHtpV81Skel.so`，读取文件并映射到 DMA-BUF；DSP 随后映射该共享内存并把 Skel 装载到 Signed PD（步骤 6-9）。

> 本平台已确认虚拟化 FastRPC 和 DMA-BUF 参与链路；Skel reverse-RPC 的每个内部跳点仍需结合 FastRPC trace 或 DSP 侧日志验证，图中按 QNN/FastRPC 逻辑语义表达。

**第三阶段：推理执行（绿色，高频路径）**

1. 应用调用 `Run()`，ORT 将已分区的 QNN 子图及输入输出提交给 QNN EP（步骤 10）。
2. Stub 通过 FastRPC 发送轻量的 Execute 控制指令，Skel 接收后调度 HTP 执行，completion 沿原控制路径返回（步骤 11-12）。
3. 大块 tensor 通过已注册的 DMA-BUF 在 CPU 与 DSP 间共享。使用 QNN EP allocator、I/O Binding 并正确注册 buffer 时可以避免或减少拷贝；普通 CPU tensor 仍可能先复制到共享 buffer，因此不能把所有 `Run()` 路径都概括为“全程零拷贝”。

#### 4.2.1 调用消息与张量存储

图 3 以 Hybrid FastRPC 的一次常规调用为例，语音模型的输入和输出张量均已映射。蓝色箭头表示两级地址引用。请求中的 `addr` 指向调用缓冲区，`size` 给出该缓冲区按页取整的长度。缓冲区内的参数描述分别指向输入和输出张量。

![GLink 消息、FastRPC 调用缓冲区和已映射张量之间的地址引用与读写方向](images/aistack-architecture-tensors.svg)

普通应答中的 `ctx` 标识本次调用，`retval` 表示执行状态。调用成功且输出对 CPU 可见后，应用从输出缓冲区读取模型结果。

### 4.3 组件物理隔离

| 组件 | 存储位置 | 运行位置 |
|---|---|---|
| `model.onnx` | 应用 Assets 或私有目录 | 仅在 CPU 侧解析，不传 DSP |
| `libQnnHtpV81Stub.so` | 应用 Native 库目录 | CPU 侧（参数编组、FastRPC 客户端） |
| `libQnnHtpV81Skel.so` | 应用 Native 库目录（磁盘产物） | 经 FastRPC 侧载到 DSP 内存后运行 |
| `libQnnHtp.so`（Backend Manager） | 系统库目录 | CPU 侧 |
| `libcdsprpc.so` | 系统库目录 | CPU 侧 |
| Signed PD / Skel Instance | —— | DSP 域（QuRT 下） |

### 4.4 在本平台的物理落点映射

ONNX/QNN 逻辑组件在本平台的真实位置（对照 §1 总图）：

| 逻辑组件 | 本平台落点 |
|---|---|
| 应用进程 / ORT / QNN EP | GVM 用户态（Android 应用进程） |
| Backend Manager / Stub | GVM `/vendor/lib64/libQnnHtp*.so` |
| FastRPC 客户端（原文称 libadsprpc，为旧命名） | `libcdsprpc.so`（GVM/PVM 两侧均有） |
| FastRPC 驱动（原文"唤醒 DSP/创建 PD"） | GVM `hfastrpc` → virtio → Hypervisor → PVM `vhost-user-frpc`；PD/context 由 PVM `fastrpc-rm` 管理 |
| 共享内存（原文 ION/DMA-BUF） | DMA-BUF（PVM FRPC 日志实证参与传输）；ION 为旧命名 |
| QuRT / Signed PD / HTP | SoC 硬件 DSP 域（待本平台侧载路径逐跳验证） |

### 4.5 应用侧集成要点

1. **先确定 Skel 的部署方式**：若 `libQnnHtpV81Skel.so` 随 APK 分发，应放入匹配 ABI 的 `jniLibs`，并在初始化 ORT/QNN 前让 `ADSP_LIBRARY_PATH` 包含应用 Native 库目录；若由系统镜像统一提供，则使用平台约定的搜索路径。
2. **Stub/Skel 版本必须匹配**：CPU 侧 Stub 与 DSP 侧 Skel 应来自兼容的 QNN SDK/HTP 版本；错配可能导致接口解析、签名校验或 graph 创建失败。
3. **不要默认获得零拷贝**：要结合 QNN EP allocator、I/O Binding、tensor 类型和 DMA-BUF 注册方式验证实际拷贝次数，并用 profiling 数据确认收益。
4. **显式规划 graph 放置**：四颗 NSP 不等于自动全局负载均衡。应用和平台需要共同定义模型放置、并发上限、优先级及失败隔离策略。
5. **生命周期必须成对**：backend、device、context、graph、注册 buffer 和 FastRPC domain 的创建/释放顺序应明确，并为跨处理器操作设置有界等待和可观测状态。

## 5. 运行观察与调试

### 5.1 分层观察模型

一次推理跨越多个进程、虚拟机和处理器，排查时应沿固定层次定位：

```text
① 应用/模型层（GVM）      model、graph、tensor
② QNN 引擎层（GVM）       backend、context、graph 生命周期
③ FastRPC 用户态（GVM）   remote handle、invoke、signal/notif
④ hfastrpc 驱动（GVM）    设备节点、virtio queue、completion
⑤ Hypervisor（qcrosvm）   vhost-user-frpc 虚拟设备
⑥ FastRPC 后端（PVM）     vhost-user-frpc、fastrpc-rm、PD/domain
⑦ GLink 传输（PVM）       glink_service_lrm、umd_glink
⑧ DSP/NPU（硬件）         HTP 执行、NSP 状态、电源与时钟
```

### 5.2 一次请求如何跨层关联

排查的关键不是先搜索某个错误字符串，而是确认同一次 graph execute 走到了哪一层、在哪个边界失去应答：

| 层次 | 主要关联对象 | 观察内容 |
|---|---|---|
| 应用/QNN | model、graph、context、backend | graph 创建是否成功，execute 是否提交，输入输出 tensor 是否匹配 |
| FastRPC 用户态 | remote handle、domain、设备 fd | 请求落到哪个 `/dev/fastrpc-nsp100X`，invoke 是否发出并收到应答 |
| GVM 驱动 | context、invoke id、virtio queue | ioctl 是否进入 hfastrpc，virtio 请求与 completion 是否配对 |
| Hypervisor/PVM 后端 | vhost-user 连接、context/domain | `/tmp/sock_file_frpc` 是否连通，请求是否到达 `vhost-user-frpc` 和 `fastrpc-rm` |
| GLink/DSP | 子系统名、PD、远端消息 | GLink 通道是否在线，DSP 是否接收请求并返回 completion |
| 电源管理 | `scmi_nsp0~3`、频率和电源状态 | 目标 NSP 是否上电，时钟与性能档位是否符合预期 |

关联时优先使用 context/domain、目标 NSP 和时间窗口。用户态 fd 号与线程号只在单次采样中有效，不应作为跨进程或跨启动的长期标识。

### 5.3 常见问题的分层定位

1. **graph 创建或执行失败**：先检查模型格式、backend 配置和 tensor，再确认 QNN 是否成功创建 context/graph；只有请求已进入 `libcdsprpc.so` 才继续向 FastRPC 层排查。
2. **invoke 延迟异常或无应答**：依次核对 GVM ioctl、virtio queue、`vhost-user-frpc`、`fastrpc-rm` 和 GLink 的请求/完成事件，找出最后一个“请求已到达”的边界。
3. **某颗 NSP 不可用**：确认 graph 实际绑定的 `/dev/fastrpc-nsp100X`，再检查对应 `scmi_nspX` 的电源状态、PD 状态和远端 completion；不要用线程数量推断 NPU 负载。
4. **初始化或释放耗时过长**：分别观察 QNN context、FastRPC domain、PD 和 GLink endpoint 的生命周期，确认创建/销毁操作在 GVM 与 PVM 两侧是否成对完成。
5. **PVM 本地 AI 与 GVM AI 相互影响**：两条路径在 PVM 的 GLink/NSP 资源层汇合，需要同时观察本地 `/dev/shm/lrmc_*` 客户端与 GVM vhost-user 客户端的并发和优先级。

### 5.4 排查命令

```bash
# GVM
adb -s <gvm-serial> shell "ls -l /proc/<pid>/fd | grep fastrpc"  # graph 进程连接了哪些 NSP
adb -s <gvm-serial> shell "cat /proc/<pid>/maps | grep QnnHtp"   # QNN HTP backend/stub 是否加载
adb -s <gvm-serial> shell "ps -T -p <pid>"                       # FastRPC listener/notif/signal 线程
adb -s <gvm-serial> shell "cat /proc/interrupts | grep -i frpc"  # GVM FastRPC/virtio 中断活动

# PVM
adb -s <pvm-serial> shell "ps -ef | grep -E 'frpc|glink|nsp'"   # 后端、资源管理和传输服务
adb -s <pvm-serial> shell "ls -l /proc/<pid>/fd | grep lrmc"    # PVM 本地 AI 的 LRM 队列
adb -s <pvm-serial> shell "ls -l /dev/scmi_nsp*"                # 四颗 NSP 的控制节点
adb -s <pvm-serial> shell "journalctl --since 'HH:MM' | grep -E 'FRPC|glink|nsp'"
```

### 5.5 AI Stack 可靠性设计原则

- **明确资源归属**：model、graph、QNN context、FastRPC domain 和 PD 的创建者同时负责销毁；跨线程或跨进程共享时必须定义所有权和释放顺序。
- **有界等待**：graph execute、context teardown、domain deinit 和远端 completion 都应有 deadline、超时状态和上报路径，避免上层只能无限等待。
- **按 NSP 隔离**：为每颗 NSP 维护独立的健康状态、并发配额和熔断状态。某条 FastRPC domain 异常时，停止向其提交新任务，并按业务等级切换到其他 NSP 或 CPU/GPU 后端。
- **统一资源调度**：GVM AI 与 PVM 本地 AI 最终共享 NSP、GLink 和电源预算；模型放置、优先级和带宽不能只由单个应用决定，应由平台资源策略统一协调。
- **分层恢复**：恢复动作从 graph/context 重建、PD/domain reset、GLink endpoint 重建到虚拟机或整机恢复逐级升级，并明确每一级对其他 AI 业务的影响。
- **端到端可观测性**：至少记录 graph/context 标识、目标 NSP、invoke 开始/完成、vhost-user context、PD/domain 和 GLink 子系统，使一次请求能够跨 GVM、PVM 和 DSP 关联。

## 6. 关键组件速查表

| 组件 | 位置 | 角色 |
|---|---|---|
| qnnx（QNN 执行引擎） | GVM `/vendor/bin/qnn` + `/vendor/lib64/libQnnHtp*` | 模型执行、HTP 后端调度 |
| libcdsprpc.so | GVM `/vendor/lib64/`、PVM `/usr/lib/` | FastRPC 客户端（invoke/signal/notif） |
| hfastrpc 驱动 | GVM 内核（platform + misc，virtio9） | FastRPC 虚拟设备驱动 |
| vhost-user-frpc | PVM `/usr/bin/` | FastRPC vhost-user 后端（domain/context 生命周期） |
| fastrpc-rm | PVM `/usr/bin/` | FastRPC 资源管理（PD/上下文） |
| glink_service_lrm | PVM `/usr/bin/` | GLink 传输（7 个 DSP 子系统） |
| umd_glink / sail-mailbox | PVM 内核 | GLink 与 SAIL 邮箱中断 |
| umd_nsp_drv / scmi_nsp0~3 | PVM 内核 + `/dev` | NPU 驱动与 SCMI 电源/配置 |
| qcrosvm | PVM `/usr/bin/` | Hypervisor（vhost-user-frpc / glinkpassthrough / hab / scmi） |
