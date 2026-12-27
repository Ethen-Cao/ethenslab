---
title: 使用 Android Studio 调试 AOSP Java 进程
type: tool-guide
status: reviewed
publish: true
description: 以 system_server 为例，说明如何借助 adb 和 JDWP 附加到 AOSP Java 进程并开展断点调试。
date: '2025-08-08'
updated: '2026-12-27'
tags:
- Android Studio
- AOSP
- JDWP
- adb
url: /android-dev/debug/using-androidstudio-to-debug-aosp/
---

# 使用 Android Studio 调试 AOSP Java 进程

在 Android 开源项目（Android Open Source Project，AOSP）中，`system_server` 承载多项系统服务。将 Android Studio 调试器（debugger）附加到该进程后，可在服务源码中设置断点（breakpoint），查看线程（thread）的调用栈（call stack）和变量。

## 前置条件

- 在**开发主机**上安装 Android Studio 和 Android 调试桥（Android Debug Bridge，ADB），打开与设备镜像匹配的 AOSP 源码。
- 通过 ADB 连接**测试机或模拟器**，推荐使用 `userdebug` 或 `eng` 构建。
- 用 `adb jdwp` [确认目标进程](#确认目标进程)已启用 Java 调试通信协议（Java Debug Wire Protocol，JDWP）。

## 调试原理

手动附加时，Android Studio 连接主机的 `localhost:8700`，ADB 将连接转发到设备上 `system_server` 的 JDWP 通道。图中的 **`8700` 是主机监听端口**，**`1234` 是设备上的进程标识符（Process ID，PID）**，两者均为示例值。

![Android Studio 调试 system_server 时的连接路径、ADB 报文封装与 JDWP 会话](../assets/diagrams/android-jdwp.svg)

### 从主机端口到目标进程

1. **登记进程。** 启用 JDWP 的 `system_server` 启动时，进程内的 Android 运行时（Android Runtime，ART）向设备端 ADB 守护进程（`adbd`）登记 PID。`adb jdwp` 通过这份登记信息列出可调试进程。
2. **配置转发。** `adb forward tcp:8700 jdwp:1234` 让主机上的 ADB 服务端（`adb server`）监听本地端口 `8700`，并将转发目标设为 `jdwp:1234`。此时调试器尚未接入。
3. **打开逻辑流。** Android Studio 通过本机 TCP 回环连接端口 `8700` 后，`adb server` 在已有的 ADB 连接上发送 `OPEN`，目标为 `jdwp:1234`。`adbd` [创建一对 Unix 域套接字](https://android.googlesource.com/platform/packages/modules/adb/+/HEAD/daemon/jdwp_service.cpp#88)，一端接入 ADB，另一端的文件描述符（File Descriptor，FD）经控制连接交给 ART。`adbd` 返回的 `OKAY` 表示该逻辑流已就绪。

### ADB 逻辑流与双向数据传输

`adb server` 和 `adbd` 使用 [ADB 定义的二进制传输协议](https://android.googlesource.com/platform/packages/modules/adb/+/HEAD/docs/dev/protocol.md#28)，在同一条连接上[复用多条逻辑流](https://android.googlesource.com/platform/packages/modules/adb/+/HEAD/docs/dev/internals.md#34)。调试请求和返回数据共用其中一条。发送端把 JDWP 字节封装进 `WRTE` 报文，接收端根据流 ID 将载荷交给对应的本地套接字。每个 ADB 报文有 24 字节的头部，一条 JDWP 消息可以跨多个 `WRTE` 报文。

**两个方向共用同一种底层连接。** 真机可以通过 USB 连接，也可以通过 [Wi-Fi 无线调试](https://android.googlesource.com/platform/packages/modules/adb/+/HEAD/docs/dev/adb_wifi.md#42)在 TCP 上使用 TLS 加密。模拟器通常通过本机 TCP 回环连接。图中蓝色和绿色箭头只表示 JDWP 消息的发送方向。

### 从设置断点到查看变量

调试器发送 `JDWP-Handshake`，ART [回送相同的 14 个字节](https://docs.oracle.com/en/java/javase/21/docs/specs/jdwp/jdwp-spec.html)后，双方开始交换 JDWP 命令和应答。图中采用 **Thread** 挂起策略，仅暂停命中断点的线程，省略了类、方法和变量表查询等辅助消息。

- **注册断点。** 调试器通过 `EventRequest.Set` 指定断点位置。ART 返回请求编号 `requestID`，确认断点已注册，目标线程继续运行。
- **命中断点。** 线程到达指定位置时，ART 在执行该处指令前挂起线程，通过 [`Event.Composite`](https://docs.oracle.com/en/java/javase/21/docs/specs/jdwp/jdwp-protocol.html#JDWP_Event_Composite) 报告请求编号、线程和代码位置。调试器无需回复该事件。
- **查看现场。** 调试器先用 `ThreadReference.Frames` 查询栈帧（stack frame），再向 [`StackFrame.GetValues`](https://docs.oracle.com/en/java/javase/21/docs/specs/jdwp/jdwp-protocol.html#JDWP_StackFrame_GetValues) 提供线程 ID、栈帧 ID、变量槽位和类型标记。对于对象引用，调试器拿到对象 ID 后，还需另行查询才能展开字段。
- **恢复线程。** 调试器发送 [`ThreadReference.Resume`](https://docs.oracle.com/en/java/javase/21/docs/specs/jdwp/jdwp-protocol.html#JDWP_ThreadReference_Resume)。成功时 ART 仍返回 [11 字节的 JDWP 应答头](https://docs.oracle.com/en/java/javase/21/docs/specs/jdwp/jdwp-spec.html)，包 ID 与命令相同，错误码为零，数据体为空。恢复线程后调试连接仍可继续使用。

在 [AOSP Android 15 的 ART 实现](https://android.googlesource.com/platform/art/+/refs/tags/android-15.0.0_r1/adbconnection/adbconnection.cc#819)中，`libadbconnection` 插件负责登记进程和接收 FD。当调试代理尚未加载时，插件可以先完成握手，再按需加载 `libjdwp.so`，通过 `dt_fd_forward` 移交连接。图中将这些组件合称为 **ART 调试端**。

## 调试 Java 进程 {#调试java进程}

### 确认目标进程

查询 `system_server` 的当前 PID，再核对该 PID 是否出现在可调试进程列表中。

```shell
adb shell ps -A | grep system_server
adb jdwp
```

如果列表中已有目标 PID，直接[附加调试器](#附加调试器)。如果未列出，先核对目标版本的调试策略。端口转发本身无法为进程开启 JDWP。

以 AOSP Android 15 为例，[`ZygoteInit` 创建 `system_server`](https://android.googlesource.com/platform/frameworks/base/+/refs/tags/android-15.0.0_r1/core/java/com/android/internal/os/ZygoteInit.java#685) 时会调用 `Zygote.applyDebuggerSystemProperty()`。该版本的 [`userdebug` 全局 JDWP 开关](https://android.googlesource.com/platform/frameworks/base/+/refs/tags/android-15.0.0_r1/core/java/com/android/internal/os/Zygote.java#1036)为 `persist.debug.dalvik.vm.jdwp.enabled`，作用范围超出 `system_server`。

> **仅限定制测试镜像。** AOSP Android 15 的上述逻辑不读取 `persist.system_server.debuggable`。仅当目标镜像明确支持此属性及 `adb root` 时，才执行以下命令。`stop` 和 `start` 会重启 Android 框架并中断当前会话。重启后需重新查询 PID 和 JDWP 列表。

```shell
adb root
adb shell setprop persist.system_server.debuggable 1
adb shell stop
adb shell start
```

### 附加调试器

以下两种方式任选其一。

**方式一 · 从进程列表附加**

在 Android Studio 中选择 **Run → Attach debugger to Android process**，在[进程列表](https://developer.android.com/studio/debug#attach-debugger)中选中目标设备上的 `system_server`，确认附加。

**方式二 · 手动配置端口转发**

如果 `adb jdwp` 已列出目标 PID，但 Android Studio 列表中未显示该进程，可手动建立转发。将命令中的 `1234` 替换为当前 PID。

```shell
adb forward tcp:8700 jdwp:1234
```

选择 **Run → Edit Configurations → + → Remote JVM Debug**，按下表填写连接参数，保存后启动调试。

| 配置项 | 示例值 |
| --- | --- |
| Debugger mode | Attach to remote JVM |
| Host | `localhost` |
| Port | `8700` |

### 设置断点并查看现场

1. 在 `ActivityManagerService.java` 的可执行代码行上设置断点。右键点击断点，在 [Suspend 设置](https://www.jetbrains.com/help/idea/using-breakpoints.html)中选 **Thread**，与图中示例一致。
2. 触发对应的系统服务调用。命中后，在 **Debug** 窗口选择暂停的线程和栈帧，查看调用栈与变量。
3. 检查结束后，点击 **Resume Program** 恢复执行。

Java 行断点的[初始挂起策略](https://github.com/JetBrains/intellij-community/blob/master/platform/xdebugger-api/src/com/intellij/xdebugger/breakpoints/XBreakpointType.java)通常为 **All**。用户可以修改默认值，[恢复操作](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.jdi/com/sun/jdi/event/EventSet.html#resume())取决于本次事件实际使用的挂起策略。

| Suspend 策略 | 挂起范围 | 对应的 JDWP 恢复命令 |
| --- | --- | --- |
| Thread | 命中断点的线程 | `ThreadReference.Resume` |
| All | 目标进程的全部受调试线程 | `VirtualMachine.Resume` |

调试 `system_server` 时应缩短暂停时间。即使只挂起一个线程，若它持有关键锁，其他系统服务也可能阻塞。[AOSP Android 15 的看门狗（Watchdog）](https://android.googlesource.com/platform/frameworks/base/+/refs/tags/android-15.0.0_r1/services/core/java/com/android/server/Watchdog.java#941)检测到调试器仍在线或刚断开连接时，会跳过本次终止进程的操作。定制系统的处理策略可能不同。
