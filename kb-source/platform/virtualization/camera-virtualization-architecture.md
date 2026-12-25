---
title: 环视摄像头虚拟化架构与图像交付
type: platform-realization
status: reviewed
publish: true
description: SA8397 四路环视的图像布局、HAB 共享池、V4L2 队列与 Android EVS 帧交付。
date: '2026-08-26'
updated: '2026-12-24'
tags:
- 环视摄像头
- 图像缓冲区
- Camera
- PVM
- GVM
- Gunyah
- HAB
- QCarCam
- EVS
- V4L2
- DMA-BUF
url: /gunyah/camera-virtualization-architecture/
---

# 环视摄像头虚拟化架构与图像交付

在 SA8397 上，Android 应用通过一个虚拟摄像头（virtual camera）取得全景环视（Around View Monitor，AVM）的四路画面。前、后、左、右四路图像由 Linux 主虚拟机（Primary Virtual Machine，PVM）采集，按 2×2 排列写入同一块共享内存（shared memory）。Android 客户虚拟机（Guest Virtual Machine，GVM）中的扩展视野系统（Extended View System，EVS）从 `/dev/video61` 读取整帧，转换格式后交给应用。

**一帧图像可以包含四个不同采集时刻的画面。** 例如左路短时缺帧时，其他三路仍可更新，应用也能持续收到新帧。PVM 只按矩形区域复制图像。生成鸟瞰图还需要畸变校正（distortion correction）、投影（projection）和融合（blending）。

## 1. 系统架构

![四路环视的组件分层与跨虚拟机接口](images/avm-components.svg)

虚线箭头由调用方指向所依赖的组件。两侧内核之间的实线表示 HAB 通道。本图将环视应用及其配套定制组件统一归入 OEM（浅蓝色），其中 `EvsV4lCamera` 基于 Android 开源项目（Android Open Source Project，AOSP）的 V4L2 实现。[下载高清组件图（PNG）](../../assets/legacy/camera-virtualization-architecture.png)

| 部署位置 | 主要组件 | 职责 |
| --- | --- | --- |
| PVM 相机服务 | `qcxserver` | 管理物理相机流，向加载了 `libqcxclient.so` 的采集进程提供 QCarCam 服务 |
| PVM 环视后端 | `v4q_be_server` | `cV4qCamera` 管理相机会话，`v4q_QcarcamOneframe` 聚合图像，`cHabConnect` 负责跨域通信 |
| GVM 相机代理 | `ais_v4l2_proxy_qcc6` | 分配并导出共享缓冲区（shared buffer），将帧通知转换为 Video4Linux2（V4L2）队列操作 |
| GVM 内核 | `ais-v4l2loopback` | 在同一个虚拟视频节点上衔接代理的输出端（OUTPUT）和 EVS 的采集端（CAPTURE） |
| GVM 的 EVS 服务 | `android.hardware.automotive.evs-v4q`、`evsmanagerd_v4q` | 硬件抽象层（Hardware Abstraction Layer，HAL）读取并转换图像，管理服务在客户端之间分发帧、回收引用 |

控制面（control plane）通过[虚拟化通信接口（Hypervisor Abstraction，HAB）](sa8397-hab-service-development.md)传递开关流命令、缓冲区标识和帧通知。数据面（data plane）使用已经映射到两侧的共享页。给一帧图像发通知时，PVM 只需告诉代理该读哪个槽位。

## 2. PVM 四路采集与聚合

### 2.1 图像布局

`avm4OneFrame.xml` 将 `/dev/v4q/hyp_camera/4avm` 配置为 `oneframe_type=4`。聚合器通过 `qcarcam_wrap_*` 为每一路打开独立的 QCarCam 输入流。单路分辨率为 1920 × 1536，采用 UYVY 4:2:2 打包格式，每两个像素依次占用 `U0 Y0 V0 Y1` 四个字节。

![四路输入在 UYVY 共享帧中的位置和行内字节偏移](images/avm-layout.svg)

`StitchingThread` 按行复制。每路每行占 3840 字节，聚合后的行跨度（stride）为 7680 字节。前、左两路分别从首行的字节偏移 0 和 3840 开始，右、后两路从第 1536 行的相同偏移开始。行号从 0 计。

| 方向 | QCarCam 输入 ID | 就绪位 | 在 3840 × 3072 画面中的起点 (x, y) |
| --- | ---: | --- | --- |
| 前 | 8 | bit 0 | (0, 0) |
| 后 | 9 | bit 1 | (1920, 1536) |
| 左 | 10 | bit 2 | (1920, 0) |
| 右 | 11 | bit 3 | (0, 1536) |

### 2.2 哪些输入能组成一帧

每一路收到新帧回调（callback）后，事件线程更新该路的缓冲区索引（buffer index），并在就绪位图（ready bitmap）中置位。四位全为 1 表示四路都提供了新帧。代码没有按四个时间戳（timestamp）配对，因此 `0x0F` 只能说明四路齐备，不能证明曝光同步。

1. **触发聚合。** 允许回调后，四路齐备即可唤醒聚合线程。缺帧时，事件线程在收到新输入时检查时间间隔，达到 45 ms 或计时基准为 0 时也可唤醒。计时基准在开流时初始化，每次成功聚合后更新。若四路都没有新输入，45 ms 到期本身不会触发聚合。
2. **启动检查。** 聚合线程醒来后先等待约 10 ms，再检查输出空闲队列。有空闲槽时才增加检查计数。前 5 次检查要求位图等于 `0x0F`，缺一路就跳过本次输出。跳过也计数。
3. **稳态聚合。** 通过启动检查后，聚合线程取出一个输出槽，保存各路当前索引和位图，再按图中的位置复制像素。缺帧方向沿用已有索引。若某一路从启动起就没有成功交帧，索引初值为 0，该位置的内容不能视为有效历史画面。聚合回调完成后，就绪位图清零。

例如，`snapshotBitmap=0x0B` 表示前、后、右三路有新帧，左路未更新。位图保留在 PVM 的聚合事件中，跨域帧通知没有携带这四个就绪位。通知中的 `timestamp` 在聚合完成后生成，不能还原四路各自的曝光时刻。

## 3. HAB 通道与共享内存

### 3.1 通道编号

两端程序为环视流选择的 HAB 主号是 **`MM_VID_2 = 502`**。配置文件里的 `91`、`92`、`93` 是子号。完整通道标识（MMID）由 `HAB_MMID_CREATE(major, minor)` 生成，低 16 位存主号，第 16 至 23 位存子号。

| 子号 | 完整 MMID | 方向 | 消息 |
| ---: | --- | --- | --- |
| 91 | `0x005B01F6` | GVM 请求，PVM 应答 | `OPEN`、`ALLOCBUFS`、`START`、`STOP`、`CLOSE` |
| 92 | `0x005C01F6` | PVM → GVM | `WORK_GET_FRAME`，通知可读槽位，携带 `idx`、`frameId`、`timestamp` |
| 93 | `0x005D01F6` | GVM → PVM | `WORK_RELEASE_FRAME`，归还处理使用 `idx` |

GVM 的 `libuhab.so` 按主号选择视频组节点 `/dev/hab-vid`。初次探测分组节点遇到 `ENOENT` 或 `EACCES` 时，可以回退到 `/dev/hab`。PVM 的业务进程通过 `/dev/hab` 接入，`vhost-user-qti` 通过 `/dev/vhost-vid` 配置视频组后端。虚拟设备 ID 为 95，设备配置中的 6 个虚拟队列（virtqueue）由视频组使用，不能据此推算环视业务的通道数。

### 3.2 缓冲区的建立

共享池由 GVM 分配，PVM 写入。建立映射时，同一块内存先后有三种标识。

| 标识 | 使用范围 | 作用 |
| --- | --- | --- |
| 文件描述符（file descriptor，fd） | 持有它的进程 | 代理将 DMA 缓冲区（DMA Buffer，DMA-BUF）的本地 fd 交给环回驱动，HAL 再取得自己的 fd |
| `exportId` | HAB 导出与导入 | 代理在 `ALLOCBUFS` 中传递导出标识，后端用 `habImport` 建立映射 |
| `idx` | 当前共享池 | 两端按相同的槽位次序查找缓冲区，每帧通知和归还都可重复使用该索引 |

`cV4qCamera::processCmdAllocBufs` 按 `nExport` 导入缓冲区，再调用 `SetOutputBuffers` 登记输出池。开流时，后端将索引 `0` 到 `nExport - 1` 放入空闲队列。稳态传递一帧只需要读写已映射的像素和发送短消息，PVM 聚合时的逐行复制、GVM 的格式转换仍然消耗内存带宽。

## 4. Android EVS 如何取得一帧

### 4.1 从应用请求到视频节点

应用通过 `CarEvsManager` 请求 `SERVICE_TYPE_SURROUNDVIEW` 视频流。当前 CarService 的资源覆盖配置（Runtime Resource Overlay，RRO）将该类型映射到 `/dev/video61`。`CarEvsService` 选中对应的状态机（state machine），通过 Java 本地接口（Java Native Interface，JNI）调用原生代码打开摄像头。

`EvsServiceContext` 根据 `/dev/video` 前缀选择 `IEvsEnumerator/v4q`。该实例由 `evsmanagerd_v4q` 提供，向下连接 EVS HAL 的 `IEvsEnumerator/hw/0`。最终由 HAL 中的 `VideoCapture` 打开视频节点。其他摄像头的设备号和服务实例可能不同。

### 4.2 同一个节点上的两条队列

`/dev/video61` 是环回设备（loopback device）。代理从 OUTPUT 端提交新帧，HAL 在 CAPTURE 端取帧。两个端点都使用入队（queue buffer，`QBUF`）和出队（dequeue buffer，`DQBUF`）操作，含义取决于队列类型。

| 顺序 | 发起方与操作 | 环回驱动的处理 | 计数器 |
| ---: | --- | --- | --- |
| 1 | 代理 `OUTPUT QBUF(i)` | 将槽 i 加入 `capbufs_list`，唤醒等待新帧的 HAL | `outQ` |
| 2 | HAL `CAPTURE DQBUF` | 从 `capbufs_list` 取出槽 i，交给 HAL 读取 | `capDQ` |
| 3 | HAL `CAPTURE QBUF(i)` | 流运行期间将槽 i 加入 `outbufs_list`，发出 `AIS_V4L2_OUTPUT_BUF_READY` 事件 | `capQ` |
| 4 | 代理 `OUTPUT DQBUF` | 从 `outbufs_list` 取回槽 i，代理据此发送跨域归还消息 | `outDQ` |

开流前，HAL 也会执行初始 `CAPTURE QBUF`。此时驱动的 `is_streaming` 为假，不会通知代理归还缓冲区。表中的四步描述开流后一次成功的交付。

## 5. 缓冲区生命周期

### 5.1 三个缓冲池的容量

`avm4OneFrame.xml` 中的 `buffer_num=5` 决定**每路物理输入的采集深度**。跨虚拟机输出池另有一条分配路径。当前 HAL 的 `VideoCapture::open` 调用 `createCaptureBuffers(4)`，驱动将请求数传给代理。正常分配成功后，代理向 PVM 导出 4 个缓冲区。

| 缓冲池 | 分配与使用 | 当前路径的有效像素容量 |
| --- | --- | ---: |
| PVM 采集输入池 | 4 路独立采集，每路 5 个 1920 × 1536 UYVY 缓冲区 | 4 × 5 × 5.625 = 112.5 MiB |
| PVM/GVM 共享池 | GVM 分配，PVM 写入，HAL 读取。当前 `nExport=4` | 4 × 22.5 = 90 MiB |
| EVS 客户端输出池 | HAL 按在途帧（frames in flight）配额管理，当前目标格式为 `YCRCB_420_SP` | 3840 × 3072 的 NV21 每帧 16.875 MiB |

容量按有效像素计算，不含行对齐、分配器开销和元数据。共享池映射到两侧，计算物理内存占用时只计一次。其他版本应以实际导入的 `nExport` 和后端登记的 `num_fd` 为准。

### 5.2 共享槽 i 与应用缓冲区 j

![共享槽 i 和 EVS 输出缓冲区 j 的转换与归还](images/avm-pools.svg)

`EvsV4lCamera::forwardFrame` 从共享槽 i 读取 UYVY，写入独立的 EVS 输出缓冲区 j。红色箭头表示像素转换，虚线表示对缓冲区的访问、通知和归还。当前 HAL 包含 C2D 加速路径和 CPU 转换函数 `fillNV21FromUYVY`，配置文件只能确认目标格式。

转换完成后，HAL 调用 `VideoCapture::returnFrame(i)`，然后通过 `deliverFrame` 交付 j。此后有两条独立的归还路径。

- **共享槽 i** 由代理取回并经子通道 93 归还。正常路径上，PVM 收到消息、检查槽位仍在使用并成功将其放回空闲队列后，才能再次选择该槽写入。
- **应用缓冲区 j** 由应用调用 `CarEvsManager.returnFrameBuffer` 归还。CarService 根据成功分发的回调数维护引用计数（reference count）。最后一个应用引用释放后，归还请求才向下传递。`VirtualCamera` 按 `deviceId` 和 `bufferId` 匹配记录，异步交给 `HalCamera`。所有接收该帧的虚拟客户端都释放引用后，硬件 HAL 才收到 `doneWithFrame`。

因此，即使应用还在显示 j，PVM 也可能已经用 i 写入了下一帧。应用持有 j 过久会占用 EVS 输出配额。诊断时要分别检查两个池，不能用应用的 `bufferId` 查找同号的 PVM 共享槽。

![共享槽从 PVM 出队、GVM 读取到 PVM 再次入队的正常状态迁移](images/avm-slot.svg)

## 6. 开流、交付与停流时序

### 6.1 首个客户端开流

![环视流首次打开、建立共享缓冲区和启动采集的时序](images/avm-start.svg)

在当前 DMA-BUF 路径上，`VIDIOC_REQBUFS` 记录请求数量。首次对有效索引执行 `VIDIOC_EXPBUF` 时，若驱动尚未取得缓冲区，才发出 `AIS_V4L2_ALLOC_BUFS`。索引为 `-1U` 的探测调用只用于检查支持情况。

代理将共享池的导出标识发给 PVM，收到 `ALLOCBUFS` 成功应答后，再通过 `AIS_V4L2_OUTPUT_PRIV_SET_BUFS` 把本机 fd 数组交给环回驱动。驱动调用 `dma_buf_get()` 获取引用，HAL 通过 `EXPBUF` 取得各槽的 fd。图中省略了重复的逐槽操作。

`STREAMON` 触发代理处理 `START_INPUT`。代理启动工作通道的连接线程，再发送 `START`。PVM 后端连接两条工作通道，注册归还回调并启动采集。已有客户端在用同一路流时，EVS 管理服务可复用已运行的硬件流。

### 6.2 一帧的交付与归还

![一帧进入 V4L2 后，底层归还和应用交付可并行推进](images/avm-frame.svg)

图中 HAL 的采集线程已在 `poll` 中等待。代理提交槽 i 后，驱动唤醒等待者。`VideoCapture::collectFrames` 确认可读，再通过 `CAPTURE DQBUF` 取得该槽。HAL 对 i 的归还调用先于 j 的交付，但代理接收驱动事件、取回 i、跨域发送消息都需要调度。应用已收到 j 时，槽 i 的归还消息可能仍在途中。

### 6.3 最后一个客户端停止

EVS 管理服务确认没有其他虚拟客户端继续播放后，才停止硬件流。停流与关闭设备分两个阶段。

1. **停止采集。** `VideoCapture::stopStream` 等待采集线程退出，再执行 `STREAMOFF`。驱动向代理发送 `STOP_INPUT`。PVM 处理 `STOP`，停止采集、回收线程并清理输出队列，然后断开工作通道。驱动收到停流应答后清理两条 V4L2 队列。
2. **解除映射。** HAL 关闭缓冲区 fd，通过 `REQBUFS(0)` 释放采集缓冲区，随后关闭视频节点。代理处理 `CLOSE_INPUT`，执行 `CLOSE` 和取消导出。PVM 的 `processCmdClose` 关闭设备，解除地址映射并调用 `habUnImport`。

停流会重置队列和计数。若要追查在途帧，应在 `STREAMOFF` 前保存现场。停流成功不能证明每个槽都走完了正常的归还流程。

## 7. 异常处理与恢复

### 7.1 单路缺帧与缓冲池耗尽

| 现象 | 发生位置 | 实现行为 |
| --- | --- | --- |
| 一个象限冻结，其他象限更新 | PVM 单路输入 | 稳态聚合可以沿用缺帧方向原有的输入索引。检查该方向的 `MISSING` 记录和位图 |
| 四路输入仍有回调，整帧停止更新 | PVM 共享输出池 | 没有空闲槽时，聚合线程无法写下一帧。结合 `outputBufferQueue is empty` 排查槽位归还 |
| V4L2 计数持续增长，应用间歇丢帧 | HAL 或 EVS 管理服务 | HAL 缺少可用输出缓冲区时可跳过本帧并归还底层槽。虚拟客户端达到配额也可能收到 `FRAME_DROPPED` |

### 7.2 超时回收与迟到归还

后端从**聚合线程取出输出槽时**开始计时，写入图像、等待调度和 GVM 处理都计入持有时间。看门狗（watchdog）的默认阈值为 300 ms，监控线程按约 200 ms 的等待周期检查占用状态。达到阈值后，线程尝试把槽重新放回空闲队列。实际回收时刻取决于扫描和调度，日志中的 `heldMs` 才是该次检查观察到的持有时长。

强制回收只说明 PVM 重新取得了槽位，无法证明 GVM 已完成读取。考虑同一个槽先后承载帧 A 和帧 B 的情况。

| 帧 A 的归还到达时 | `DeliveryOut` 看到的状态 | 处理边界 |
| --- | --- | --- |
| A 已超时回收，槽尚未再次出队 | 未占用 | 忽略迟到归还，相关日志关键词为 `ignore stale DeliveryOut` |
| 同一槽已出队用于 B | 已占用 | 该分支按 `idx` 和占用位检查，无法据此区分 A 的迟到归还与 B 的正常归还 |

第二种情况是实现上的判别限制。确认某次异常是否命中该条件，需要在同一会话内对齐 A 的超时回收、B 的出队和归还到达三个时刻。单条超时日志不足以证明画面已经被覆盖。

### 7.3 控制超时与跨域连接中断

开流超时和单帧超时由不同组件处理。GVM 代理在 `sendThenReceive` 中等待 HAB 命令应答的超时参数为 5000 ms。环回驱动对打开、分配、开流、停流和关闭事件各自设置 6000 ms 的等待上限。两个等待区间会重叠，不能将它们相加作为启动耗时，也不能用 300 ms 的输出槽回收阈值解释开流超时。

代理检测到后端断开时，可通过 `triggerRecovery` 进入 `recoverLink`。恢复过程重建控制通道、重新打开设备，重新导出缓冲区并发送 `ALLOCBUFS`，再恢复工作通道、开流和帧回调。当前代理最多尝试 8 次，客户端停流或关闭可中止恢复。

日志中的 `recoverLink succeed` 说明连接恢复流程已完成。是否恢复出图，还要检查 V4L2 计数是否继续增长、应用是否收到更新的画面。

## 8. 运行状态核验与故障定位

### 8.1 检查环回驱动

将 `GVM_SERIAL` 设为 Android 虚拟机的 ADB 序列号。保持环视流开启，多次读取同一视频节点的状态。以下命令只读取驱动计数，不会另开视频流。

```bash
adb -s "$GVM_SERIAL" shell 'cat /sys/class/video4linux/video61/stream_status'
```

驱动同时输出 `op_status`、`stream` 和四个累计计数。示例用同一次开流期间两次采样的增量说明判断方法。

| outQ | capDQ | capQ | outDQ | 下一步核对 |
| ---: | ---: | ---: | ---: | --- |
| +0 | +0 | +0 | +0 | 查看上一个时间窗口。检查是否已开流、PVM 是否仍有空闲输出槽、代理是否收到帧通知 |
| +3 | +0 | +0 | +0 | 代理已经提交新帧。检查 HAL 的采集线程与 `CAPTURE DQBUF` |
| +3 | +1 | +0 | +0 | HAL 取到一帧后未归还。检查格式转换、异常返回和 `returnFrame` |
| +3 | +3 | +3 | +0 | HAL 已归还。检查代理是否处理 `OUTPUT_BUF_READY` 并执行 `OUTPUT DQBUF` |
| +3 | +3 | +3 | +3 | 环回队列在推进。若 PVM 仍缺槽，查子通道 93 和 `DeliveryOut`。若只有应用画面不更新，查 EVS 交付和客户端归还 |

一次采样可能正好跨过在途帧。连续几个窗口观察计数差是否持续扩大，比要求四个计数在某一刻相等更可靠。`outDQ` 增长只证明代理已从驱动取回索引。

### 8.2 对齐两侧日志

在 Linux 侧检查同一时段的后端日志，确认共享池数量、聚合缺帧方向和槽位回收情况。

```bash
journalctl -u v4qbeserver.service -b --no-pager |
  grep -E 'oneframe num_fd|compose .* MISSING|outputBufferQueue is empty|watchdog .*output|ignore stale DeliveryOut'
```

在 Android 侧检查代理断链恢复、V4L2 操作失败和 EVS 丢帧记录。

```bash
adb -s "$GVM_SERIAL" logcat -d -b all -v threadtime |
  grep -E 'BE disconnect|recoverLink|VIDIOC_(QBUF|DQBUF)|EvsV4lCamera|FRAME_DROPPED'
```

跨域关联需要区分会话、方向和槽位的复用次数。先核对两侧时钟偏差，再用同一段开流期间的事件顺序、`idx` 和时间戳匹配。代理提交 V4L2 时使用索引和时间戳，不应假定 PVM 的 `frameId`、V4L2 的 `sequence`、应用的 `bufferId` 三者相等。

### 8.3 源码与版本依据

本文对应 SA8397 上的 Linux PVM 与 Android 16 GVM。CarService、EVS 管理服务、V4L2 和 HAB 驱动可直接核对源码。相机后端、代理和 EVS HAL 在当前代码树中以预编译程序交付，内部行为依据对应二进制的符号、调试信息和调用指令核对。上表的计数增量是示例，未做实车采样。

| 核对项 | 文件与入口 |
| --- | --- |
| 物理输入、视频节点、流格式 | `avm4OneFrame.xml`、`v4q_be_server.xml`、`v4q_v4l2_proxy.xml`、`evs_hal_configuration_override.xml` |
| 通道编码与视频组后端 | `habmmid.h` 的 `HAB_MMID_CREATE`、`hab_ioctl.h` 的 `HAB_MMID_MAP_NODE`、`hab_virtio.c`、`vhost-user-vid.service` |
| 虚拟设备队列和状态计数 | `drivers/ais-v4l2loopback/v4l2loopback.c` 中的 `vidioc_expbuf`、`vidioc_qbuf`、`vidioc_dqbuf`、`stream_status_show` |
| 应用分发与归还 | `packages/services/Car` 修订 `ce9bfe69` 下的 `StateMachine.java`、`EvsServiceContext.cpp`、`StreamHandler.cpp` 以及 `aidl_v4q/src/{VirtualCamera,HalCamera}.cpp` |
| PVM 聚合与回收 | `v4q_be_server`（Build ID 前缀 `00c41e70`）中的 `StitchingThread`、`MonitorThread`、`DeliveryOut` |
| GVM 代理与格式转换 | `ais_v4l2_proxy_qcc6`（Build ID 前缀 `e8a9e6b3`）和 `android.hardware.automotive.evs-v4q`（Build ID 前缀 `a59bc09f`）的缓冲区分配、工作通道回调和 `forwardFrame` |
