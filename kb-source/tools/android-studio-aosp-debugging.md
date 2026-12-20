---
title: 使用 Android Studio 调试 AOSP Java 进程
type: tool-guide
status: unreviewed
publish: true
description: 以 system_server 为例，说明如何借助 adb 和 JDWP 附加到 AOSP Java 进程并开展断点调试。
date: '2025-08-08'
updated: '2025-08-08'
tags:
- Android Studio
- AOSP
- JDWP
- adb
url: /android-dev/debug/using-androidstudio-to-debug-aosp/
---

# 使用 Android Studio 调试 AOSP Java 进程

## 调试Java进程

本文介绍如何在 Android Studio 中调试 AOSP (Android Open Source Project) 进程，尤其是像 system_server 这样的系统进程。调试 AOSP 与普通应用调试有所不同，需要借助 JDWP 协议和 adb 端口转发。

### 前置条件

环境准备：

* 一台可以刷入 AOSP 的设备或模拟器
* 已编译好的 AOSP（推荐 userdebug 或 eng 构建）
* PC 上安装 Android Studio（最新版）

权限要求：

* 设备必须支持 adb root
* 设备需要打开调试属性，例如：
    ```shell
    adb root
    adb shell setprop persist.system_server.debuggable 1
    adb shell stop
    adb shell start
    ```
    上述命令让 system_server 在启动时支持调试。

### 调试原理

Android 使用 JDWP (Java Debug Wire Protocol) 进行 Java 进程调试：

* system_server 内部：包含一个 JDWP Listener 线程，负责接收调试命令并执行（挂起线程、返回堆栈、单步执行等）。
* adb：提供 adb forward 功能，将 PC 本地端口与设备进程的 JDWP 通道连接起来。
* Android Studio：作为调试器，通过 JDWP 协议与 system_server 通信。

数据流示意：
```txt
[Android Studio Debugger]
        |
        | JDWP 命令 (localhost:8700)
        v
[adb forward tcp:8700 jdwp:<PID>]
        |
        v
[system_server JDWP Listener 线程]
        |
        | 执行调试操作
        v
[调试响应返回到 IDE]
```

原理图：

![Android Studio 经 adb 和 JDWP 连接目标进程](../assets/diagrams/android-jdwp.svg)

操作步骤
1. 确认 system_server 进程
    ```shell
    adb shell ps -A | grep system_server
    ```
    记下 system_server 的 PID，例如 1234。

2. 查看可调试进程
    ```shell
    adb jdwp
    ```
    输出的列表包含所有支持 JDWP 的进程 PID，确认其中有 system_server 的 PID。

3. 建立端口转发
    ```shell
    adb forward tcp:8700 jdwp:1234
    ```
    此命令会将 PC 本地的 localhost:8700 绑定到 system_server 的 JDWP 通道。

4. 在 Android Studio Attach

    打开 Run → Attach debugger to Android process。
    如果列表中显示了 system_server，直接选择。

    如果未显示，可以手动配置：
    Run → Edit Configurations → Remote JVM Debug

    地址填写 localhost，端口填写 8700

    点击 OK 并启动调试。

5. 进行调试

    可以在 framework 层源码中打断点，例如 ActivityManagerService.java。
    IDE 会在对应断点暂停，允许查看堆栈、变量、线程等信息。
