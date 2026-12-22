---
title: ONNX Runtime 调用 QNN HTP 的推理流程
type: platform-realization
status: unreviewed
publish: true
description: 追踪 Android 应用从加载 ONNX 模型到读取推理结果的过程，区分 FastRPC 的控制调用与共享内存中的张量读写。
date: '2025-08-27'
updated: '2026-12-22'
tags:
- ONNX Runtime
- QNN
- HTP
- FastRPC
url: /explore-ai/onnx-runtime/
---

# ONNX Runtime 调用 QNN HTP 的推理流程

## 1. 推理架构

在 Android 应用中，ONNX Runtime（ORT）负责解析模型和划分计算图。当应用为 QNN 执行提供程序（QNN Execution Provider，QNN EP）选择 HTP 后端时，ORT 将受支持的子图交给 QNN。DSP 侧的服务端库 Skel 负责调度 Hexagon Tensor Processor（HTP）执行计算。

图 1 以 Skel 运行在 DSP 签名保护域（Signed PD）中的部署为例。应用创建会话并完成 Skel 加载后，就可以反复提交推理请求。每次推理都涉及两条路径。

- **控制路径**　蓝色实线表示调用，蓝色虚线表示完成通知。推理时，CPU 侧通过 FastRPC 提交执行请求，DSP 侧在计算结束后返回完成状态。
- **数据路径**　绿色箭头表示张量的传递方向。CPU 侧将输入写入已注册的 DMA-BUF 共享缓冲区，DSP 侧读取输入并写回输出，CPU 侧再读取结果。

![Qualcomm SoC 上 QNN 与 HTP 的推理架构及生命周期](images/onnx-runtime-p01.svg)

## 2. 从创建会话到执行推理

### 2.1 创建会话与划分子图（Open）

应用调用 `CreateSession` 创建推理会话。ORT 在 CPU 上读取 `model.onnx`，根据 QNN EP 报告的算子支持情况划分计算图。DSP 无需直接解析原始 ONNX 文件。

QNN EP 初始化 HTP 后端 `libQnnHtp.so`。后端加载 CPU 侧的代理库 Stub，由 Stub 调用 FastRPC 客户端。客户端通过 `ioctl` 与内核驱动通信，建立通往 DSP 的会话。在图示部署中，DSP 侧的 QuRT 为 Skel 提供受保护的运行环境。

### 2.2 加载 DSP 侧的 Skel（Load）

Skel 库保存在 Android 侧，加载后在 DSP 侧运行。加载时的文件读取请求与建立会话时的请求方向相反。

1. DSP 加载器通过 FastRPC 向 CPU 侧发起反向调用（Upcall），请求读取 `libQnnHtpVxxSkel.so`。
2. FastRPC 客户端按平台默认搜索路径或 `ADSP_LIBRARY_PATH` 定位并读取文件，通过共享内存向 DSP 提供 Skel 镜像。
3. DSP 加载器将镜像装入保护域。Skel 就绪后，QNN 后端完成计算图的准备工作。

### 2.3 执行子图与读取结果（Execute）

应用可以在同一会话中多次调用 `Run()`，复用已准备好的图和已加载的 Skel。

1. 应用提供输入张量，ORT 将对应子图的执行请求交给 QNN EP。使用共享缓冲区时，CPU 侧将输入写入已注册的内存。
2. Stub 通过 FastRPC 提交执行请求和缓冲区句柄。Skel 接收请求，调度 HTP 读取输入并执行计算。
3. DSP 侧将结果写入输出缓冲区，再通过 FastRPC 返回完成状态。CPU 侧收到通知后，从输出缓冲区读取结果。

能否实现**零拷贝**取决于缓冲区的分配和绑定方式。如果应用提供的是普通 CPU 张量，运行时仍可能先将数据复制到共享缓冲区。使用 QNN EP 分配器和 I/O 绑定时，应分别核对每个输入、输出张量绑定的内存与后端注册的缓冲区是否一致。

## 3. 组件的存储与运行位置

模型文件 `model.onnx` 可以保存在 APK 的 `assets` 或应用私有目录中。

代理库 `libQnnHtpVxxStub.so` 和服务端库 `libQnnHtpVxxSkel.so` 可以存放在同一个原生库目录中，但两者在不同的处理器上运行。文件名中的 `xx` 表示目标 HTP 架构的版本号。

| 组件 | 运行位置 | 职责 |
| --- | --- | --- |
| ORT | Android 应用进程 | 解析模型，划分计算图 |
| QNN EP | Android 应用进程 | 将支持的子图交给 QNN |
| HTP 后端 | Android 应用进程 | 管理计算图和执行上下文 |
| Stub | Android 应用进程 | 编组参数，发起远程调用 |
| FastRPC 客户端 | Android 用户空间 | 提交调用，处理文件读取请求 |
| FastRPC 驱动 | Linux 内核 | 传递跨处理器的请求和应答 |
| Skel | DSP 保护域 | 接收请求，调度 HTP 计算 |

部分旧平台使用 ION 分配共享缓冲区。排查 FastRPC 调用时，应以应用进程实际加载的客户端库为准。部分平台使用 `libadsprpc.so`，而 [SA8397 双虚拟机 AI 推理架构](aistack-architecture.md)中的 HTP 通路使用 `libcdsprpc.so`。

## 4. 集成与调试

### 4.1 Skel 文件定位失败

先确认 Skel 的部署方式。如果系统镜像已提供匹配的 Skel，检查平台默认搜索路径。如果 Skel 随 APK 分发，检查对应 ABI 的 `jniLibs` 目录和安装后的实际文件，确认 FastRPC 客户端能读取该文件。

若平台通过 `ADSP_LIBRARY_PATH` 搜索 Skel，且文件已解压到应用的原生库目录，可在初始化 ORT 和 QNN 之前设置搜索路径。以下示例假定 `nativeLibraryDir` 指向该目录，并允许覆盖原有配置。

```c
setenv("ADSP_LIBRARY_PATH",
       nativeLibraryDir, 1);
```

如果还需搜索其他目录，应保留原有路径。排查反向文件请求时，可在提供 `apps_std_fopen_with_env` 的 FastRPC 实现中核对请求的文件名和打开结果。

### 4.2 Skel 加载或建图失败

优先使用同一套 QNN SDK 中与目标 HTP 架构匹配的 Stub 和 Skel。若文件已找到但加载失败，检查保护域的签名校验结果。若 Skel 已成功加载而建图失败，再检查后端、Stub 和 Skel 的接口版本，以及子图中的算子和张量类型是否受支持。
