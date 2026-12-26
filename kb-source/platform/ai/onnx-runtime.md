---
title: ONNX Runtime 调用 QNN HTP 的推理流程
type: platform-realization
status: reviewed
publish: true
description: 以量化 Sigmoid 为例，追踪 8 个浮点数从 C++ 应用进入计算图、经 CPU 和 HTP 处理后返回应用的过程。
date: '2025-08-27'
updated: '2026-12-26'
scope:
  hardware: Qualcomm Hexagon HTP · SA8397 V81 部署示例
  software: Android · ONNX Runtime 1.24.0（517e06c680）· QNN EP
attachments:
- attachments/onnx-runtime-system.drawio
- attachments/onnx-runtime-sigmoid.zip
tags:
- ONNX Runtime
- QNN EP
- QNN
- HTP
- FastRPC
- 端侧推理
- 模型量化
url: /explore-ai/onnx-runtime/
---

# ONNX Runtime 调用 QNN HTP 的推理流程

ONNX Runtime（ORT）是执行 ONNX 模型的推理引擎。例如，车载语音服务可以在启动时加载声学模型，创建推理会话（inference session）。每收到一组新的语音特征，服务就用同一个会话调用 `Run()`，取得各候选音素的得分。

在高通平台上，ORT 可以通过 Qualcomm AI Engine Direct（QNN）调用 Hexagon 张量处理器（Hexagon Tensor Processor，HTP）。**创建会话时**，ORT 确定哪些运算交给 CPU，哪些交给 HTP，QNN 为 HTP 编译相应的计算图。**调用 `Run()` 时**，ORT 按数据依赖调度这些运算，直到应用请求的输出全部就绪。

## 1. 模型与推理

### 1.1 模型文件描述的计算

推理（inference）是用已有模型处理新输入的过程。以声学模型为例，每次输入的语音特征都可能变化，计算步骤和训练得到的权重（weights）保持不变。

[开放神经网络交换格式（Open Neural Network Exchange，ONNX）](https://onnx.ai/onnx/intro/concepts.html)用计算图（computational graph）描述模型中的运算。图中包含输入输出的名称、类型和形状，节点之间的数据依赖，以及计算所需的常量。权重通常作为常量随模型交付。

算子（operator）定义一种运算，例如矩阵乘法或逐元素求值。图中的一个节点（node）表示对某个算子的一次使用。一个节点输出的张量（tensor）可以作为下一个节点的输入。

### 1.2 张量的形状、数据类型与内存布局

张量是具有统一元素类型的多维数组。示例模型的输入 `X` 写作 **`FP32 [1, 2, 2, 2]`**。`FP32` 表示元素的数据类型（data type）为 32 位浮点数，每个元素占 4 字节。方括号中的数字依次给出各维度（dimension）的长度，合在一起构成张量的形状（shape）。

用 C++ 四维数组表示这组输入，声明中的 `float` 对应 FP32，变量名后的四组方括号对应张量的四个维度。

```cpp
float X[1][2][2][2] = {
    {
        {
            {-2.0f, -1.0f},
            { 0.0f,  1.02f}
        },
        {
            { 2.0f, -0.5f},
            { 0.5f,  1.5f}
        }
    }
};
```

张量的维数（rank）是形状中数字的个数，这里是 **4**。第一维的长度为 1，访问元素时仍需写出这一维的下标。元素总数是各维长度的乘积，即 `1 × 2 × 2 × 2 = 8`。

各维度的含义由模型约定。借用[二维卷积常用的 NCHW 布局](https://onnx.ai/onnx/operators/onnx__Conv.html)，可以把 `X[n][c][h][w]` 的四个下标依次理解为样本、通道、行和列。此时，`[1, 2, 2, 2]` 表示 1 个样本、2 个通道，每个通道是一个 2 行 2 列的矩阵。示例模型只对各元素分别运算，输入无需具有图像含义。

C++ 多维数组按行优先顺序（row-major order）连续存储，最右侧的下标变化最快。步长（stride）表示沿某一维移动一个位置时，在内存中跨过的元素数。

| 维度 | 长度 | 步长（元素） |
| --- | ---: | ---: |
| N，批大小（batch size） | 1 | 8 |
| C，通道数（channels） | 2 | 4 |
| H，高度（height） | 2 | 2 |
| W，宽度（width） | 2 | 1 |

按地址从低到高，内存中先存放第一个矩阵的两行，再存放第二个矩阵的两行。

```text
X[0][0]
一维下标      0      1      2      3
元素数值   -2.0   -1.0    0.0   1.02
字节偏移      0      4      8     12

X[0][1]
一维下标      4      5      6      7
元素数值    2.0   -0.5    0.5    1.5
字节偏移     16     20     24     28
```

下标从 0 开始。将四个下标分别乘以对应的步长再相加，就得到一维下标 `n × 8 + c × 4 + h × 2 + w`。第一个矩阵右下角的 `X[0][0][1][1]` 对应一维数组的 `x[3]`，值为 `1.02`，相对数组起始地址的字节偏移（byte offset）为 `3 × 4 = 12`。

同样的形状可以搭配不同的元素类型。按连续存储计算，8 个元素所占的数据空间如下。

| 数据类型 | 每个元素 | 8 个元素 |
| --- | ---: | ---: |
| FP32，32 位浮点数 | 4 字节 | 32 字节 |
| FP16，16 位浮点数 | 2 字节 | 16 字节 |
| `uint8`，8 位无符号整数 | 1 字节 | 8 字节 |

### 1.3 一个 Sigmoid 节点 {#12-一个-sigmoid-节点}

[Sigmoid](https://onnx.ai/onnx/operators/onnx__Sigmoid.html) 是一种激活函数（activation function）。对于输入张量中的每个元素 `x`，它分别计算 `1 / (1 + exp(−x))`，将结果写到输出张量的相同位置。输入和输出的形状一致。

![Sigmoid 逐元素计算的浮点参考结果，蓝色标出第 4 个元素](images/onnx-runtime-sigmoid.svg)

图 1 中，一个 Sigmoid 节点处理全部 8 个元素。第一个矩阵右下角的输入为 `1.02`，输出矩阵相同位置的值约为 `0.7350`。

配套模型在 Sigmoid 两侧增加了量化（quantization）和反量化（dequantization）节点，明确哪些数据用 8 位无符号整数（`uint8`）表示。每个量化值只占 1 字节，HTP 可以使用支持这种数据类型的运算实现。应用仍然传入和接收 8 个浮点数，取整则会影响输出精度。

## 2. 推理系统架构 {#1-推理架构}

### 2.1 CPU 与 HTP 的分工

ONNX 描述每个节点要完成的运算，具体实现由运行时选择。ORT 通过执行提供程序（Execution Provider，EP）接入不同的计算设备。每个 EP 向 ORT 报告支持的节点，并提供相应的执行方法。

![ORT 将计算任务分配给 CPU EP 和 QNN EP 的两条执行路径](images/onnx-runtime-system.svg)

[下载系统原理图源（draw.io）](attachments/onnx-runtime-system.drawio)

CPU EP 在 CPU 上直接执行算子。QNN 执行提供程序（QNN Execution Provider，QNN EP）把分配给它的子图（subgraph）转换为 QNN 图。QNN 的后端（backend）负责让这张图在指定硬件上运行。

图 2 右侧的 HTP 后端由 `libQnnHtp.so` 提供。它负责为 HTP 编译计算图，并在推理时提交计算。[QNN EP](https://onnxruntime.ai/docs/execution-providers/QNN-ExecutionProvider.html) 也支持 CPU 后端 `libQnnCpu.so`，与 ORT 自带的 CPU EP 是两套独立的实现。

HTP 适合并行处理大量张量元素。一次推理中，CPU 可以先量化输入，HTP 使用量化结果执行子图，CPU 再将子图输出转换为浮点数。若子图很小，数据转换和跨处理器调用的开销可能超过节省的计算时间。8 个元素的 Sigmoid 示例只用于说明分工。

### 2.2 软件组件与运行位置 {#3-组件的存储与运行位置}

在 Android 上，ORT、CPU EP、QNN EP 和 HTP 后端都位于应用进程中。图 3 展开了图 2 右侧从软件到硬件的调用路径。HTP 后端通过 FastRPC 向数字信号处理器（Digital Signal Processor，DSP）一侧提交远程过程调用（Remote Procedure Call，RPC）。DSP 侧的服务端库和运行时位于保护域（Protection Domain，PD）内。

![Android 应用进程、FastRPC 驱动与 DSP 侧 HTP 运行时的调用关系](images/onnx-runtime-p01.svg)

| 图中组件 | 运行位置 | 职责与交互 |
| --- | --- | --- |
| ONNX Runtime | 应用进程 | 解析模型、优化计算图、划分任务，按数据依赖调度节点并交付模型输出。 |
| CPU EP | 应用进程 | 执行分配给 CPU 的算子，例如在模型两端转换数据类型。 |
| QNN EP | 应用进程 | 向 ORT 报告支持的分区（partition），为各分区准备 QNN 图，将 ORT 张量绑定到 QNN 图的输入和输出。 |
| QNN HTP Backend | 应用进程 | `libQnnHtp.so` 管理设备（device）、上下文（context）和图，通过代理库（Stub）调用 DSP 侧实现。 |
| HTP Stub | 应用进程 | `libQnnHtpV81Stub.so` 封装远端方法和参数，调用 FastRPC 客户端。 |
| FastRPC Client | 应用进程 | `libcdsprpc.so` 通过设备节点和 `ioctl` 提交 RPC 请求。 |
| FastRPC Driver | Linux 内核 | 管理缓冲区映射（buffer mapping），发送调用消息，按调用标识匹配应答。 |
| FastRPC Service | DSP 侧 | 根据远端对象句柄（handle）分派请求，返回调用状态。 |
| HTP Skel | DSP 侧 | 服务端库（Skeleton，Skel）`libQnnHtpV81Skel.so` 解析方法和参数，调用 HTP 运行时。 |
| HTP Runtime | DSP 侧 | `libQnnHtpV81.so` 在 DSP 保护域内调度计算，向指定的输出缓冲区写入结果。 |

图 3 中的 `Inference App` 为示例应用。SA8397 部署样例中的 HTP 后端、V81 Stub、Skel 和运行库均标有 `AISW_VERSION: 2.46.300`。跨虚拟机的通道建立和地址映射见 [SA8397 双虚拟机 AI 推理架构](aistack-architecture.md)。

## 3. 应用如何执行推理 {#2-从创建会话到执行推理}

### 3.1 创建会话、提交输入与读取输出 {#21-创建会话与划分子图open}

[下载量化 Sigmoid 示例（模型、C++ 源码、模型生成脚本和 CPU 参考输出）](attachments/onnx-runtime-sigmoid.zip)

示例模型 `sigmoid.onnx` 有一个输入 `X` 和一个输出 `Y`，均为形状 `[1, 2, 2, 2]` 的 FP32 张量。程序在创建会话时选择执行设备。`Run()` 使用模型中的名称关联输入数据与所需的输出。

```cpp
#include <array>
#include <iostream>
#include <string_view>
#include <onnxruntime_cxx_api.h>

int main(int argc, char** argv) {
    const bool cpu_only = argc == 3 && std::string_view(argv[2]) == "--cpu";
    if (argc != 2 && !cpu_only) {
        std::cerr << "Usage: sigmoid sigmoid.onnx [--cpu]\n";
        return 1;
    }
    Ort::Env env(ORT_LOGGING_LEVEL_WARNING, "sigmoid");
    Ort::SessionOptions options;
    if (!cpu_only) {
        options.AppendExecutionProvider("QNN", {
            {"backend_path", "libQnnHtp.so"},
            {"offload_graph_io_quantization", "1"}
        });
    }
    Ort::Session session(env, argv[1], options);

    const char* inputs[] = {"X"};
    const char* outputs[] = {"Y"};
    std::array<int64_t, 4> shape{1, 2, 2, 2};
    std::array<float, 8> x{-2, -1, 0, 1.02f, 2, -0.5f, 0.5f, 1.5f};
    auto memory = Ort::MemoryInfo::CreateCpu(OrtArenaAllocator, OrtMemTypeDefault);
    auto input = Ort::Value::CreateTensor<float>(
        memory, x.data(), x.size(), shape.data(), shape.size());

    auto result = session.Run(Ort::RunOptions{nullptr}, inputs, &input, 1, outputs, 1);
    auto info = result[0].GetTensorTypeAndShapeInfo();
    if (info.GetElementType() != ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT ||
        info.GetElementCount() != x.size()) return 2;
    const float* y = result[0].GetTensorData<float>();
    for (size_t i = 0; i < x.size(); ++i) {
        std::cout << x[i] << " -> " << y[i] << '\n';
    }
}
```

`Ort::Session` 构造期间，ORT 解析模型，确定各节点由谁执行，生成执行计划（execution plan）。

程序将第 1.2 节的四维数组按存储顺序写成一维数组 `x`，用 `shape` 单独保存各维长度。`CreateTensor<float>` 直接使用 `x.data()` 指向的缓冲区（buffer）。传入的 `x.size()` 是元素个数 8，`shape.size()` 是维数 4，ORT 据此将这 32 字节解释为形状 `[1, 2, 2, 2]` 的 FP32 张量。

同步调用 `Run()` 时，两个 `1` 分别表示一个输入张量、一个输出张量。程序从 `result[0]` 取得指针 `y`，在输出张量释放前读完数据。连续推理时可以保留 `env`、`session` 和输入张量，在上一次同步调用返回后更新 `x`，再次调用 `Run()`。

### 3.2 同一模型的两种运行方式

在有 ONNX Runtime C++ 开发包的 Linux 主机上，按示例包中的说明编译后，可直接使用 CPU 运行。

```bash
./sigmoid sigmoid.onnx --cpu
```

使用 ORT 1.24.2 的 CPU EP 运行示例，8 个输出与 ONNX 参考实现一致。第 4 行打印 `1.02 -> 0.730469`。图 1 的纯浮点计算得到约 `0.7350`。两者的差异来自模型中增加的量化和反量化节点，在 CPU 上也能复现。

目标设备需要包含 QNN EP 的 ORT 构建、匹配的 HTP 后端库和 DSP 运行环境。使用为该设备编译的程序，省略 `--cpu` 后执行同一模型。

```bash
./sigmoid sigmoid.onnx
```

程序注册 QNN EP，通过 `backend_path` 指定后端库。`offload_graph_io_quantization=1` 允许 CPU EP 处理模型两端的数据转换。若改用 `backend_type=htp` 选择后端，需移除 `backend_path`。

后续的实现分析对应 [ORT 1.24.0 构建提交 517e06c680](https://github.com/microsoft/onnxruntime/tree/517e06c6807f946d6a8589f876db94bde2a49f21)。示例的实测数据来自主机 CPU。SA8397 部分说明 HTP 的调用路径，未做该模型的板端实测。

## 4. 计算图划分与硬件加速

### 4.1 量化与反量化对数值的影响

示例在 Sigmoid 的输入端和输出端各放置一对节点，先用 [`QuantizeLinear`（Q）](https://onnx.ai/onnx/operators/onnx__QuantizeLinear.html#quantizelinear-21) 将浮点值编码为整数，再用 [`DequantizeLinear`（DQ）](https://onnx.ai/onnx/operators/onnx__DequantizeLinear.html#dequantizelinear-21) 将整数转换为浮点值。这种表示方式称为 QDQ。

每对节点共享一组参数。缩放因子（scale）表示相邻两个整数编码之间的实数间隔，零点（zero point）是实数 0 对应的整数编码。量化将 `x / scale` 舍入到最近的整数，恰好居中时取偶数，再加上零点，并将结果限制在 `[0, 255]`。反量化按 `(q − zero_point) × scale` 计算对应的浮点值。

输入端的 `(scale, zero_point)` 为 `(1/16, 128)`，输出端为 `(1/256, 0)`。以 `x[3] = 1.02` 为例，五个节点依次产生下列结果。

| 第 4 个元素经过的节点 | 计算过程 | 输出 |
| --- | --- | --- |
| 输入量化 Q | `1.02 × 16 = 16.32`，取整后加 128 | `144` |
| 输入反量化 DQ | `(144 − 128) / 16` | `1.0` |
| Sigmoid | `1 / (1 + exp(−1))` | 约 `0.731059` |
| 输出量化 Q | `0.731059 × 256` 取整，零点为 0 | `187` |
| 输出反量化 DQ | `187 / 256` | `0.73046875` |

**反量化无法恢复取整时丢失的精度。** `1.02` 和 `1.00` 都编码为 `144`，所以 Sigmoid 实际接收到 `1.00`。输出端再次量化后，结果从约 `0.731059` 变为 `0.73046875`。程序按默认精度打印为 `0.730469`。

### 4.2 同一张图的两种分区

ORT 把交给同一个 EP 一起处理的一组节点称为分区。图 4 上排是原始模型，下两排均注册了 QNN EP 并选择 HTP 后端。两种配置只改变模型两端的 Q 和 DQ 由谁执行。`--cpu` 则完全不注册 QNN EP。

![量化 Sigmoid 的五个节点、参考值与两种 CPU 和 HTP 分区方案](images/onnx-runtime-partition.svg)

- **`offload_graph_io_quantization=1`（默认）**　CPU EP 执行最外侧的 Q 和 DQ。中间的 `DQ → Sigmoid → Q` 组成一个 QNN 分区，输入和输出都是 `uint8`。按照表中的参考计算，第 4 个元素进入分区时为 `144`，离开时为 `187`。
- **`offload_graph_io_quantization=0`**　在图示模型全部节点都能由 QNN 处理时，五个节点组成一个分区。分区直接接收和输出 FP32 张量，图内的量化约束依然有效。

两种分区方案取自 ORT 的 [EPOffloadsGraphIOQuantDequant 测试](https://github.com/microsoft/onnxruntime/blob/517e06c6807f946d6a8589f876db94bde2a49f21/onnxruntime/test/providers/qnn/qnn_basic_test.cc#L1318-L1389)。配套模型沿用测试中的 Sigmoid 拓扑、形状和算子集（opset）21，另选输入值和量化参数。图中数字用于追踪参考计算，硬件实现可以把量化参数合入算子，五个 ONNX 节点并不对应固定的硬件调度次数。

### 4.3 ORT 如何确定分区边界

加载普通 ONNX 模型后，ORT 先做通用图优化，例如通过常量折叠（constant folding）预先计算只依赖常量的节点。随后，[图分区器](https://github.com/microsoft/onnxruntime/blob/517e06c6807f946d6a8589f876db94bde2a49f21/onnxruntime/core/framework/graph_partitioner.cc#L145-L166)按 EP 优先级查询支持范围。

[QNNExecutionProvider::GetCapability](https://github.com/microsoft/onnxruntime/blob/517e06c6807f946d6a8589f876db94bde2a49f21/onnxruntime/core/providers/qnn/qnn_execution_provider.cc#L893-L1075) 在需要时初始化后端。QNN EP 将算子及相关的 Q、DQ 节点组合成算子单元（NodeUnit），检查后端是否支持其属性、数据类型、形状和量化参数。因此，算子名称相同，支持结果也可能不同。

QNN EP 把支持的节点按数据依赖组合成候选分区。分配确定后，ORT 用一个融合节点（fused node）代表一个 QNN 分区。图 4 的默认配置最终有三个调度单元，分别是 CPU 量化节点、QNN 融合节点和 CPU 反量化节点。即使将配置改为 `0`，其他模型中 HTP 不支持的算子仍可能留在 CPU 上。

## 5. QNN 计算图的构建与编译

### 5.1 从 ONNX 分区到可执行图

ONNX 规定了 Sigmoid 的数学含义、张量类型和量化规则。HTP 后端执行一张图时，需要知道目标设备支持哪些运算、各运算如何连接，以及输入输出采用什么格式。QNN EP 用 QNN 接口描述分区，后端据此检查并编译计算图。

以图 4 中间一行的分区为例，输入 `Xq` 与输出 `Yq` 的形状都是 `[1, 2, 2, 2]`，类型都是 `uint8`，两者的量化参数却不同。同一个整数 `144` 在 `Xq` 中表示 `(144 − 128) / 16 = 1.0`，在 `Yq` 中则表示 `144 / 256 = 0.5625`。建图时，QNN EP 将各自的量化参数写入张量描述。

![从三个 ONNX 节点构建 QNN 图并为 ORT 融合节点注册计算回调](images/onnx-runtime-compile.svg)

对于普通 ONNX 模型，QNN EP 在能力查询阶段通过 `SetupBackend` 加载后端、创建设备并准备上下文。设备指定计算目标，上下文管理图及相关资源。分区确定后，[CompileFromOrtGraph](https://github.com/microsoft/onnxruntime/blob/517e06c6807f946d6a8589f876db94bde2a49f21/onnxruntime/core/providers/qnn/qnn_execution_provider.cc#L1157-L1219) 为每个分区创建一个 `QnnModel`。同一会话可以包含多张 QNN 图。

| 阶段 | 处理结果 |
| --- | --- |
| [`ComposeGraph`](https://github.com/microsoft/onnxruntime/blob/517e06c6807f946d6a8589f876db94bde2a49f21/onnxruntime/core/providers/qnn/builder/qnn_model.cc#L93-L177) | 根据算子单元生成 QNN 运算，创建输入、输出和常量的张量描述，用张量连接各运算。 |
| `FinalizeGraphs` | 调用 `graphFinalize`。后端检查运算和连接关系，完成图编译，准备后续执行。 |
| `SetupQnnInputOutput` | 将 QNN 图的输入和输出与 ORT 融合节点的参数索引关联，记录每个张量需要的字节数。 |
| [`CreateComputeFunc`](https://github.com/microsoft/onnxruntime/blob/517e06c6807f946d6a8589f876db94bde2a49f21/onnxruntime/core/providers/qnn/qnn_execution_provider.cc#L1096-L1120) | 为融合节点注册计算回调（compute callback）。每次调度该节点，回调都使用对应的 `QnnModel` 执行图。 |

这条路径要求分区输入输出的形状在建图时确定。对于示例模型，编译完成时已知 `Xq` 和 `Yq` 各占 8 字节。到 `Run()` 执行时，QNN EP 才绑定本次调用的输入和输出地址。

### 5.2 HTP 远端运行环境 {#22-加载-dsp-侧的-skelload}

图 3 中的 Stub 和 Skel 分别运行在 Android 应用进程和 DSP 保护域中。Stub 封装方法与参数，FastRPC 负责传递请求，Skel 在 DSP 侧解析请求并调用运行时。设备可以要求使用签名保护域（Signed PD），具体取决于平台配置和镜像的签名要求。

当 Skel 随应用交付且启用反向文件服务时，DSP 加载器可通过反向调用（upcall）请求 Android 侧读取 Skel 文件。装入目标保护域后，后续调用可以复用这份库。具体加载时机由后端和平台决定。

### 5.3 会话复用与上下文缓存

同一会话连续处理多组输入时，ORT 复用内存中的执行计划和已编译图。进程重启后，原来的会话已不存在。QNN EP 可以在首次建图时将上下文序列化为二进制数据（QNN context binary），缩短下一次创建会话的时间。

![新会话从原始 ONNX 模型建图与从 EPContext 模型恢复图的两条路径](images/onnx-runtime-context.svg)

设置会话选项 `ep.context_enable=1` 可以生成[上下文缓存](https://onnxruntime.ai/docs/execution-providers/QNN-ExecutionProvider.html#qnn-context-binary-cache-feature)。默认生成的模型名以 `_ctx.onnx` 结尾，其中的 `EPContext` 节点引用外置二进制文件。部署时要保留引用关系，也可用 `ep.context_embed_mode=1` 将二进制数据嵌入模型。

加载含 `EPContext` 节点的模型时，QNN EP 通过 `contextCreateFromBinary` 恢复兼容的上下文，用 `graphRetrieve` 按名称取回图，再建立输入输出映射和计算回调。若程序仍将原始 `sigmoid.onnx` 传给 `Ort::Session`，在同一目录存放缓存文件不会切换到恢复路径。

## 6. 一次 Run() 的执行过程 {#23-执行子图与读取结果execute}

图 7 采用图 4 中 CPU EP 负责两端转换的配置。CPU 先将 32 字节的 `X` 量化为 8 字节的 `Xq`。QNN 分区接收 `Xq`，产出同为 8 字节的 `Yq`，再由 CPU 反量化为 32 字节的 `Y`。

![从应用调用 Run() 到 DSP 写入分区结果、CPU 反量化并交付模型输出](images/onnx-runtime-run.svg)

### 6.1 CPU 生成分区输入

ORT 根据执行计划调度 `QuantizeLinear`。CPU EP 读取应用提供的 `X`，生成量化张量 `Xq`。前四个浮点数 `[-2, -1, 0, 1.02]` 编码为 `[96, 112, 128, 144]`。整个 `Xq` 包含 8 个编码值。

### 6.2 HTP 执行 QNN 分区

融合节点的回调进入 [QnnModel::ExecuteGraph](https://github.com/microsoft/onnxruntime/blob/517e06c6807f946d6a8589f876db94bde2a49f21/onnxruntime/core/providers/qnn/builder/qnn_model.cc#L268-L389)。QNN EP 按参数索引取得 `Xq`，向 ORT 申请或复用 `Yq` 的输出缓冲区，核对字节数，再将两端的内存绑定到 QNN 张量描述符（tensor descriptor）。

QNN EP 通过函数表调用同步接口 `graphExecute`，对应 QNN API 的 `QnnGraph_execute`。HTP 后端接收图句柄和输入输出张量数组，经 FastRPC 调用 DSP 侧的运行时。一次图执行涉及多少次远程调用由后端决定。

**执行状态和计算结果通过不同的方式交付。** `graphExecute` 的返回值表示执行是否成功。成功返回时，分区输出缓冲区中已有 8 个 `uint8` 结果。按 ONNX 参考计算，`Yq` 的第 4 个编码为 `187`。HTP 的实际输出需要在目标设备上读取。

### 6.3 CPU 生成模型输出

ORT 继续调度 `DequantizeLinear`。CPU EP 按输出端的量化参数把 `Yq` 转换成 FP32 张量 `Y`。若第 4 个编码为 `187`，应用读到的 `y[3]` 就是 `187 / 256 = 0.73046875`。

`graphExecute` 成功返回只表示当前 QNN 分区执行完毕。`Run()` 成功返回时，应用请求的模型输出才全部就绪。对于含多个 QNN 分区的模型，一次 `Run()` 可以执行多张 QNN 图。

## 7. 张量内存与数据传输

### 7.1 模型边界与分区边界

图 7 中，应用为输入 `X` 提供缓冲区，运行时为两个中间张量和模型输出分配或复用存储。

| 张量 | 写入方 | 读取方 | 类型与有效数据量 |
| --- | --- | --- | --- |
| `X` | 应用 | CPU 输入量化节点 | FP32，32 字节 |
| `Xq` | CPU 输入量化节点 | QNN 分区 | `uint8`，8 字节 |
| `Yq` | QNN 分区 | CPU 输出反量化节点 | `uint8`，8 字节 |
| `Y` | CPU 输出反量化节点 | 应用 | FP32，32 字节 |

表中只统计张量元素的字节数。运行时可以复用内存，实际分配量还受到对齐、缓冲区复用和设备要求的影响。FastRPC 的传输量也不能由这些数字直接推算。

### 7.2 普通内存与 HTP 共享内存

ORT 张量持有内存信息（`OrtMemoryInfo`）。[QNN EP 的内存绑定函数](https://github.com/microsoft/onnxruntime/blob/517e06c6807f946d6a8589f876db94bde2a49f21/onnxruntime/core/providers/qnn/builder/qnn_model.cc#L241-L266)逐个检查输入和输出张量的设备类型与内存类型，决定如何填写 `Qnn_Tensor_t`。同一个图的不同张量可以使用不同路径。

![QNN EP 将普通内存绑定为 clientBuf，将已注册的共享内存绑定为 memHandle](images/onnx-runtime-memory.svg)

- **普通内存（`RAW`）**　`clientBuf` 记录 ORT 张量的数据指针和字节数。QNN EP 在此处传递指针，后端如何把数据提供给 DSP 取决于其内存实现。
- **共享内存（`MEMHANDLE`）**　对匹配 HTP 共享内存分配器（shared memory allocator）的张量，QNN EP 在当前 QNN 上下文中查找已注册的内存。首次使用时申请注册，后续可复用 `memHandle`。这个句柄与操作系统的文件描述符（file descriptor，FD）、DSP 设备地址分属不同接口。

这个版本的 QNN EP 默认关闭 `enable_htp_shared_memory_allocator`。设为 `1` 后，QNN EP 可以提供 HTP 共享内存分配器。已有的普通 CPU 张量仍按其实际内存属性绑定。

### 7.3 I/O 绑定与零拷贝

[输入输出绑定（I/O Binding）](https://onnxruntime.ai/docs/performance/tune-performance/iobinding.html)允许应用指定模型输入和输出使用的缓冲区。零拷贝（zero-copy）是否成立，取决于生产者与消费者能否直接使用同一块存储，还要考虑数据类型、布局转换和缓存同步。

图 7 的示例若改用 I/O 绑定，应用可以指定 `X` 和 `Y` 的 FP32 缓冲区。QNN 分区使用的是 `Xq` 和 `Yq` 两个 `uint8` 中间张量。该版本 QNN EP 的 [GetOrtDeviceByMemType](https://github.com/microsoft/onnxruntime/blob/517e06c6807f946d6a8589f876db94bde2a49f21/onnxruntime/core/providers/qnn/qnn_execution_provider.cc#L1463-L1491) 对中间值返回默认 CPU 设备。即使启用了 HTP 共享内存分配器，这两个中间张量也不会自动改用 `MEMHANDLE`。

量化和反量化改变了数据表示，不能把它们的耗时都算作内存复制。判断额外复制发生在哪里，需要分别核对边界张量的分配器、实际绑定方式和后端传输记录。

### 7.4 内存与会话的生存期

应用提供的缓冲区必须保持有效，直到所有引用它的调用结束。HTP 共享内存的注册记录属于特定的 QNN 上下文。释放共享缓冲区时，若对应上下文仍然有效，QNN EP 会注销相应句柄。会话销毁时，未被其他会话共享的图和上下文随所属对象释放。

## 8. 推理性能与运行验证 {#4-集成与调试}

### 8.1 会话创建、首次推理与稳态推理

| 测量区间 | 计时边界 | 主要影响因素 |
| --- | --- | --- |
| 会话创建 | 构造 `Ort::Session` 前至构造完成 | 模型读取、图优化、分区、后端初始化、在线建图或缓存恢复 |
| 首次推理 | 同一会话第一次 `Run()` 的入口至返回 | 首次分配、按需注册、后端首次执行开销 |
| 稳态推理 | 预热后每次 `Run()` 的入口至返回 | CPU 节点、分区间的数据转换、HTP 排队与计算、同步等待 |

比较原模型与缓存模型时，分别记录会话创建和首次推理耗时。比较分区方案时，固定输入、线程配置、设备性能模式和温度条件，记录预热次数、样本数及稳态耗时的中位数和第 95 百分位数（P95）。在[车载语音推理](language-inference-architecture.md)中，如果特征提取和解码由模型外的模块完成，端到端时延还包括这两部分。

### 8.2 区分 CPU 执行与 HTP 执行

第 3 节的程序默认打印输入和输出。诊断时，在构造 `Ort::Session` 之前加入以下两行。第一行将会话日志级别设为 `INFO`，以便查看 QNN EP 的分区统计。第二行启用 ORT 性能分析（profiling），将各节点的执行事件写入 JSON 文件。

```cpp
options.SetLogSeverityLevel(ORT_LOGGING_LEVEL_INFO);
options.EnableProfiling("ort-sigmoid");
```

程序正常退出后，可在工作目录中查看以 `ort-sigmoid` 开头的记录文件。若目录不可写，需将文件名前缀改为可写路径。筛选 `cat` 为 `Node` 的执行事件，读取 `args.op_name` 和 `args.provider`。

以 ORT 1.24.2 在 Linux 主机上运行 `--cpu` 为例，优化后的图只有三个节点。中间的三个运算合并成了 `QLinearSigmoid`。

| 执行顺序 | 算子 `op_name` | 执行方 `provider` |
| --- | --- | --- |
| 1 | `QuantizeLinear` | `CPUExecutionProvider` |
| 2 | `QLinearSigmoid` | `CPUExecutionProvider` |
| 3 | `DequantizeLinear` | `CPUExecutionProvider` |

图 7 的方案同样有三个调度单元，但中间的融合节点应由 `QNNExecutionProvider` 执行。节点数量相同，执行设备可能不同。确认 HTP 参与计算还需核对本次会话加载的后端。

| 核对项 | 观测依据 | 能够确认的事实 |
| --- | --- | --- |
| 后端选择 | QNN EP 配置、后端初始化日志与库版本 | 当前会话使用的后端及初始化结果 |
| 分区覆盖 | `GetCapability` 记录的分区数和支持节点数 | 普通 ONNX 图中 QNN EP 支持的范围 |
| 实际调度 | [ORT 性能分析](https://onnxruntime.ai/docs/performance/tune-performance/profiling-tools.html)中的节点事件与 EP 归属 | 本次运行执行了哪些 CPU 节点和 QNN 融合节点 |
| 后端执行 | QNN EP 配置 `profiling_level=basic` 或 `detailed`，通过 `profiling_file_path` 指定输出文件 | QNN 图耗时，详细级别下还可查看后端提供的逐层记录 |

`qnn-net-run` 直接调用 QNN，验证的是原生 QNN 通路。它的执行记录无法说明 ORT 如何分配节点。

分区日志中的 `Number of partitions supported by QNN EP` 反映能力查询结果。对缓存模型，QNN EP 统计的是匹配的 `EPContext` 节点，无法直接与原模型的算子覆盖率比较。

### 8.3 融合节点的耗时与 CPU 回退

如果 `Run()` 变慢而后端耗时稳定，可以比较 CPU 节点和 QNN 融合节点各自的耗时。多个线程并发执行同一个 `QnnModel` 时，`graph_exec_mutex_` 将该图的 `graphExecute` 调用串行化。等待互斥锁（mutex）、设置功耗参数和提取性能记录都可能延长融合节点的执行时间。**融合节点的耗时已包含同步后端调用，两层耗时不能相加。**

在只注册 QNN EP、由 ORT 隐式加入 CPU EP 的会话中，可用 `session.disable_cpu_ep_fallback=1` 禁用 CPU 回退（CPU fallback）。该配置还会将 `offload_graph_io_quantization` 置为 `0`。若仍有节点需要 CPU EP，会话初始化失败。这项检查会改变分区条件，不能替代原配置的执行记录。

### 8.4 Skel 文件定位与加载 {#41-skel-文件定位失败}

Android 动态链接器（dynamic linker）负责加载主机侧的后端与 Stub。DSP 加载器通过反向文件服务读取 Skel 时，Android 侧必须能打开实际的库文件。若 Skel 随安装包交付且未解压到原生库目录，按该目录拼接的文件路径可能不存在。

远端库搜索路径取决于 FastRPC 客户端实现和部署方式。`ADSP_LIBRARY_PATH` 与 `DSP_LIBRARY_PATH` 的支持情况随版本而异，实际搜索目录可从客户端的文件打开记录中确认。若文件打开成功但无法装载，可能的原因包括 HTP 架构版本不匹配、Stub 与 Skel 接口不兼容或签名校验失败。

### 8.5 建图错误与执行异常 {#42-skel-加载或建图失败}

对于 QNN EP 不支持的算子，若 CPU EP 提供相应实现且会话允许 CPU 回退，ORT 可在分区时将该节点分配给 CPU。已经分配给 QNN 的图若在 `graphFinalize` 阶段失败，错误会沿编译路径返回，可能导致会话创建失败。

执行期间发生 DSP 子系统重启（Subsystem Restart，SSR）时，远端会话和句柄可能失效。该版本的 QNN EP 在 `graphExecute` 返回 `QNN_COMMON_ERROR_SYSTEM_COMMUNICATION` 时上报 `ENGINE_ERROR`。应用需要丢弃本次无效输出，在设备恢复后重新创建受影响的会话。执行失败不会使当前融合节点自动在 CPU 上重算。
