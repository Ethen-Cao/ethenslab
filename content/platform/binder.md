+++
date = '2025-08-28T14:30:02+08:00'
lastmod = '2026-12-09T09:30:00+08:00'
draft = false
title = 'Android 16 Binder 架构、通信模型与内存管理机制详解'
description = '基于 Android 16（API 36）QSSI 源码与 Linux 6.12 Binder 驱动，系统剖析 Binder 分层架构、ServiceManager 服务发现与缓存、同步/异步通信与两级队列调度、一次拷贝与 LRU 内存管理、冻结与稳定性机制及工程排障方法。'
url = "/android-dev/basic-communication-mechanism/binder/"
categories = ["通信与接口"]
tags = ["Android 16", "Binder", "IPC", "libbinder", "ServiceManager", "内存管理", "稳定性"]
ShowToc = true
+++

Binder 是 Android 系统中最核心的进程间通信（IPC）机制。相较于传统 Linux 管道、Unix Domain Socket 或原始共享内存，Binder 以面向对象的 C/S 模型统一了**跨进程方法调用、Binder 对象引用传递、文件描述符传递、身份鉴权（PID/UID/SELinux SID）与单次拷贝传输**。

本文基于 **Android 16（API 36）QSSI 用户态源码**（`frameworks/native/libs/binder`、`frameworks/native/cmds/servicemanager`、`frameworks/base/core/{java/android/os,jni}`、`bionic/libc/kernel/uapi/linux/android/binder.h`），并对照配套 **Linux 6.12 Binder 内核驱动**（`drivers/android/{binder.c,binder_alloc.c,binderfs.c}`）完成全链路核验，系统拆解 Binder 的分层架构、运行时协议状态机、服务发现与缓存、同步/异步调度模型、内存管理机制、Android 16 现代演进特性以及高频故障排障路径。

---

## 一、整体分层架构与 Binder 域

Android Binder 在纵向上跨越 **Java 框架层、JNI 桥接层、Native `libbinder` 层与 Linux 内核驱动层**，在横向上依托独立守护进程 `servicemanager`（Handle `0`）作为全局服务注册中心，实现 Client 与 Server 的解耦发现与通信。

### 1.1 全栈分层架构

```mermaid
flowchart TB
    classDef java fill:#e8f4fd,stroke:#3b82f6,stroke-width:1px,color:#1e3a8a;
    classDef jni fill:#ede9fe,stroke:#7c3aed,stroke-width:1px,color:#4c1d95;
    classDef native fill:#fef3c7,stroke:#d97706,stroke-width:1px,color:#78350f;
    classDef kernel fill:#dcfce7,stroke:#16a34a,stroke-width:1px,color:#14532d;
    classDef sm fill:#fee2e2,stroke:#dc2626,stroke-width:1px,color:#7f1d1d;

    subgraph ClientProc ["Client 进程（App / Native 客户端）"]
        C_Java["Java 层<br/>ServiceManager / BinderProxy / Parcel"]:::java
        C_JNI["JNI 桥接层 (android_util_Binder.cpp)<br/>BinderProxyNativeData / signalExceptionForError"]:::jni
        C_Native["Native libbinder<br/>BpBinder / BackendUnifiedServiceManager<br/>ProcessState / IPCThreadState / Parcel"]:::native
        C_Java --> C_JNI --> C_Native
    end

    subgraph ServerProc ["Server 进程（system_server / 系统服务）"]
        S_Java["Java 层<br/>Binder / Stub.onTransact / Parcel"]:::java
        S_JNI["JNI 桥接层 (android_util_Binder.cpp)<br/>JavaBBinderHolder / JavaBBinder"]:::jni
        S_Native["Native libbinder<br/>BBinder / PoolThread<br/>ProcessState / IPCThreadState / Parcel"]:::native
        S_Native --> S_JNI --> S_Java
    end

    subgraph SMProc ["servicemanager 进程 (Handle 0)"]
        SM["ServiceManager (C++ 单线程 Looper)<br/>mNameToService / Access SELinux / IClientCallback"]:::sm
    end

    subgraph Kernel ["Linux 6.12 内核空间 (drivers/android/)"]
        K_FS["binderfs (/dev/binderfs/*)<br/>binder / hwbinder / vndbinder / features / binder_logs"]:::kernel
        K_CORE["binder.c<br/>binder_proc / binder_node / binder_ref<br/>transaction_stack / proc->todo / node->async_todo"]:::kernel
        K_ALLOC["binder_alloc.c<br/>按需物理页映射 / kmap_local 一次拷贝<br/>free_async_space 配额 / LRU Shrinker"]:::kernel
        K_FS --> K_CORE --> K_ALLOC
    end

    C_Native <-->|"ioctl(BINDER_WRITE_READ)<br/>BC_TRANSACTION / BR_REPLY"| K_CORE
    K_CORE <-->|"ioctl(BINDER_WRITE_READ)<br/>BR_TRANSACTION / BC_REPLY / BC_FREE_BUFFER"| S_Native
    SM <-->|"BINDER_SET_CONTEXT_MGR_EXT<br/>setupPolling + epoll"| K_CORE
```

### 1.2 各层核心组件与源码职责

| 架构层级 | 核心源码路径（QSSI / 内核） | 关键类与结构 | 核心职责 |
| :--- | :--- | :--- | :--- |
| **Java 框架层** | `frameworks/base/core/java/android/os/` | `IBinder`、`Binder`、`BinderProxy`、`Parcel`、`ServiceManager` | 向上层应用与系统服务提供跨进程接口、`ProxyMap` 代理复用、`sCache` 服务缓存、`Observer` 监控与大包检查 |
| **JNI 桥接层** | `frameworks/base/core/jni/android_util_Binder.cpp`<br/>`frameworks/base/core/jni/android_os_Parcel.cpp` | `JavaBBinder`、`JavaBBinderHolder`、`BinderProxyNativeData`、`signalExceptionForError()` | 完成 Java `Binder`/`BinderProxy` 与 Native `BBinder`/`BpBinder` 的双向映射、死亡/冻结回调桥接及底层错误码到 Java 异常的转换 |
| **Native `libbinder`** | `frameworks/native/libs/binder/` | `ProcessState`、`IPCThreadState`、`BBinder`、`BpBinder`、`Parcel`、`BackendUnifiedServiceManager`、`Stability`、`BinderObserver`、`RpcSession` | 管理 `/dev/binder` 打开与 `mmap`、线程池生命周期、`BC_*`/`BR_*` 命令编解码、对象扁平化、客户端服务缓存、稳定性分级校验与 RPC 传输扩展 |
| **服务管理守护进程** | `frameworks/native/cmds/servicemanager/` | `main.cpp`、`ServiceManager`、`Access` | 通过 `BINDER_SET_CONTEXT_MGR_EXT` 成为 Handle `0` 上下文管理者，提供服务注册/查询、SELinux 与 VINTF 准入校验及懒加载服务生命周期管理 |
| **内核 UAPI 契约** | `bionic/libc/kernel/uapi/linux/android/binder.h` | `binder_write_read`、`binder_transaction_data`、`flat_binder_object`、`BC_*` / `BR_*` | 定义用户态与内核驱动交互的稳定二进制协议（64 位下 `BINDER_CURRENT_PROTOCOL_VERSION = 8`） |
| **内核驱动层** | `drivers/android/{binder.c,binder_alloc.c,binderfs.c}` | `binder_proc`、`binder_thread`、`binder_node`、`binder_ref`、`binder_alloc`、`binder_buffer` | 路由跨进程事务、维护线程栈与优先级继承、执行异步两级队列调度、管理 VMA 物理页按需映射与一次拷贝 |

### 1.3 BinderFS 与三域隔离

在 Android 16 的启动脚本 `system/core/rootdir/init.rc` 中，系统通过挂载 `binderfs` 动态创建三个逻辑隔离的 Binder 设备节点，并建立 `/dev/` 下的兼容符号链接：

```text
mkdir /dev/binderfs
mount binder binder /dev/binderfs stats=global
symlink /dev/binderfs/binder    /dev/binder
symlink /dev/binderfs/hwbinder  /dev/hwbinder
symlink /dev/binderfs/vndbinder /dev/vndbinder
```

三个 Binder 域各自拥有独立的内核上下文（`struct binder_context`）与句柄命名空间：

| 设备节点 | 对应服务管理器 | 典型使用者 | 说明 |
| :--- | :--- | :--- | :--- |
| `/dev/binder` | `/system/bin/servicemanager` | Framework、App、AIDL HAL（System ↔ Vendor） | `libbinder` 默认驱动（非 VNDK）；现代 Stable AIDL HAL 已全面迁移至 `/dev/binder` 并通过 `Stability` 区分边界 |
| `/dev/vndbinder` | `/vendor/bin/vndservicemanager` | Vendor 内部原生进程 | `libbinder` 在 `__ANDROID_VNDK__` 宏下默认打开 `/dev/vndbinder`；仅限 Vendor 分区内部通信 |
| `/dev/hwbinder` | `hwservicemanager`（遗留 HIDL） | 传统 HIDL HAL 与 Framework | `system/libhwbinder` 使用，随 Treble 向 AIDL HAL 演进逐步退场 |

此外，`binderfs` 在 `/dev/binderfs/features/` 暴露驱动能力开关文件，`ProcessState::isDriverFeatureEnabled()` 在运行时按需探测以下特性：
- `oneway_spam_detection`：内核级异步洪泛检测；
- `extended_error`：通过 `BINDER_GET_EXTENDED_ERROR` 获取底层真实 errno；
- `freeze_notification`：远程进程冻结/解冻状态变化订阅。

同时，挂载参数 `stats=global` 会创建 `/dev/binderfs/binder_logs/`（含 `state`、`stats`、`transactions`、`transaction_log`、`failed_transaction_log` 与 `proc/<pid>`），为线上故障现场提供内核态观测入口。

---

## 二、核心运行时组件与协议状态机

### 2.1 `ProcessState`：进程级驱动初始化与线程池管控

`ProcessState`（`frameworks/native/libs/binder/ProcessState.cpp`）以每进程唯一单例（`std::call_once`）管理本进程与 Binder 驱动的全局连接状态。

#### 1. 驱动打开、协议协商与 `mmap` 精确配置

进程首次调用 `ProcessState::self()` 时执行 `open_driver()` 与 `mmap()`：

```cpp
// frameworks/native/libs/binder/ProcessState.cpp
#define BINDER_VM_SIZE ((1 * 1024 * 1024) - sysconf(_SC_PAGE_SIZE) * 2)
#define DEFAULT_MAX_BINDER_THREADS 15
#define DEFAULT_ENABLE_ONEWAY_SPAM_DETECTION 1

// open_driver() 核心步骤：
// 1. open(driver, O_RDWR | O_CLOEXEC)
// 2. ioctl(fd, BINDER_VERSION, &vers) -> 严格校验 vers == BINDER_CURRENT_PROTOCOL_VERSION (8)
// 3. ioctl(fd, BINDER_SET_MAX_THREADS, &maxThreads) -> 默认 15
// 4. ioctl(fd, BINDER_ENABLE_ONEWAY_SPAM_DETECTION, &enable) -> 默认开启 (1)

// ProcessState 构造函数中建立只读接收映射区：
mVMStart = mmap(nullptr, BINDER_VM_SIZE, PROT_READ, MAP_PRIVATE | MAP_NORESERVE,
                opened.get(), 0);
```

> [!IMPORTANT]
> **两个常被误记的关键事实**：
> 1. **映射大小精确值**：`libbinder` 申请的接收缓冲区大小是 `1 MB - 2 * PAGE_SIZE`（4 KB 页系统上为 **1016 KB**，16 KB 页系统上为 **992 KB**），并非泛泛的“1MB–8MB”；内核 `binder_alloc_mmap_handler()` 对单进程映射上限的硬帽为 `SZ_4M`（4 MB）。
> 2. **只读权限与 `fork` 禁止**：`mmap` 权限为 **`PROT_READ`**，用户态只允许读取由内核写入的事务数据；`ProcessState::init()` 注册了 `pthread_atfork`，子进程 `childPostFork()` 会立刻 `close(mDriverFD)` 并置 `mForked = true`，任何在 `fork()` 后复用父进程 `ProcessState` 的调用都会触发 `LOG_ALWAYS_FATAL`（这正是 Zygote 必须在 `fork` 之后才在 `AppRuntime::onZygoteInit()` 中初始化 `ProcessState` 与线程池的原因）。

#### 2. 线程池上限、动态扩容与饥饿监控

Binder 线程池采用“**1 个主动启动主池线程 + 按需派生至多 `mMaxThreads` 个内核请求线程**”的弹性模型：

1. **初始启动**：应用进程在 `frameworks/base/cmds/app_process/app_main.cpp` 的 `onZygoteInit()` / `onStarted()` 中调用 `ProcessState::self()->startThreadPool()`，派生首个 `PoolThread(isMain = true)`，线程命名格式为 `<driver>:<pid>_<seq>`（如 `binder:1234_1`），向驱动发送 `BC_ENTER_LOOPER`。
2. **按需动态扩容**：当内核 `binder_thread_read()` 准备返回用户态时，若同时满足：
   - `proc->requested_threads == 0`（当前没有已在途的扩容请求）；
   - `list_empty(&proc->waiting_threads)`（已无空闲等待线程）；
   - `proc->requested_threads_started < proc->max_threads`（未达最大派生上限）；
   - 当前线程已处于 `ENTERED` 或 `REGISTERED` 状态；

   内核会在读缓冲头部写入 `BR_SPAWN_LOOPER`。用户态 `IPCThreadState::executeCommand()` 收到后调用 `ProcessState::spawnPooledThread(false)` 创建新 `PoolThread(isMain = false)`，后者向驱动发送 `BC_REGISTER_LOOPER` 加入池中。
3. **线程总数核算**：
   - 普通进程：`mMaxThreads = 15`，加上 `startThreadPool()` 主动创建的 1 个主池线程，总上限为 **`1 + 15 = 16`** 个（若业务主动调用 `joinThreadPool()` 还会额外增加）。
   - `system_server`：`frameworks/base/services/java/com/android/server/SystemServer.java` 显式设置了 `sMaxBinderThreads = 31`（`BinderInternal.setMaxThreads(31)`），故其标准池上限为 **`1 + 31 = 32`** 个，并同步调用 `BinderInternal.disableBackgroundScheduling(true)` 确保系统服务线程默认运行在前台优先级。
4. **线程池饥饿告警**：`IPCThreadState::getAndExecuteCommand()` 在执行每条命令前后原子增减 `mProcess->mExecutingThreadsCount`。一旦活跃执行线程数 `>= mMaxThreads` 并持续超过 **100 ms**，会在退出满载状态时打印错误日志：
   ```text
   binder thread pool (31 threads) starved for 185 ms
   ```

### 2.2 `IPCThreadState`：线程级通信引擎与协议命令

每个参与 Binder 通信的线程通过 `pthread_getspecific(gTLS)` 持有独立的 `IPCThreadState` 实例（`frameworks/native/libs/binder/IPCThreadState.cpp`），内部维护：
- `mOut`（初始容量 256 B）：暂存发往内核的 `BC_*` 命令流；
- `mIn`（初始容量 256 B）：接收内核返回的 `BR_*` 命令流；
- 线程退出清理：通过 `pthread_key_create(&gTLS, threadDestructor)` 在线程销毁时刷新残留命令并执行 `ioctl(mDriverFD, BINDER_THREAD_EXIT, 0)` 释放内核 `struct binder_thread`。

所有用户态与驱动的交互都收敛到 `talkWithDriver(bool doReceive)` 中的单次 `ioctl(mDriverFD, BINDER_WRITE_READ, &bwr)`：当 `mIn` 仍有未消费字节时仅先本地消化，不贸然发起写操作；收到 `-EINTR` 时自动重试；写入完成后执行 `processPostWriteDerefs()` 清理在写缓冲期间临时持有的代理引用。

#### 核心 `BC_*` / `BR_*` 协议命令速查

| 类别 | 用户态 → 内核（`BC_*`） | 内核 → 用户态（`BR_*`） | 核心语义 |
| :--- | :--- | :--- | :--- |
| **事务收发** | `BC_TRANSACTION`、`BC_REPLY`<br/>`BC_TRANSACTION_SG`、`BC_REPLY_SG` | `BR_TRANSACTION`、`BR_TRANSACTION_SEC_CTX`<br/>`BR_REPLY`、`BR_TRANSACTION_COMPLETE` | 发起同步/异步请求与回复；`_SG` 支持分散-聚集缓冲区；`_SEC_CTX` 附带调用方 SELinux 上下文 |
| **缓冲与线程池** | `BC_FREE_BUFFER`<br/>`BC_ENTER_LOOPER`、`BC_REGISTER_LOOPER`、`BC_EXIT_LOOPER` | `BR_SPAWN_LOOPER`、`BR_FINISHED`、`BR_NOOP` | 归还内核映射缓冲区；声明主池/动态派生线程入池与退池；通知扩容新线程 |
| **对象引用计数** | `BC_INCREFS`、`BC_ACQUIRE`、`BC_RELEASE`、`BC_DECREFS`<br/>`BC_INCREFS_DONE`、`BC_ACQUIRE_DONE` | `BR_INCREFS`、`BR_ACQUIRE`、`BR_RELEASE`、`BR_DECREFS` | 维护跨进程 `BpBinder` → `binder_ref` → `binder_node` → `BBinder` 的弱/强引用计数闭环 |
| **死亡与冻结通知** | `BC_REQUEST_DEATH_NOTIFICATION`、`BC_CLEAR_DEATH_NOTIFICATION`、`BC_DEAD_BINDER_DONE`<br/>`BC_REQUEST_FREEZE_NOTIFICATION`、`BC_CLEAR_FREEZE_NOTIFICATION`、`BC_FREEZE_NOTIFICATION_DONE` | `BR_DEAD_BINDER`、`BR_CLEAR_DEATH_NOTIFICATION_DONE`<br/>`BR_FROZEN_BINDER`、`BR_CLEAR_FREEZE_NOTIFICATION_DONE` | 订阅远端 Binder 宿主进程死亡或冻结/解冻状态变更 |
| **异常与流控反馈** | — | `BR_DEAD_REPLY`、`BR_FAILED_REPLY`、`BR_FROZEN_REPLY`<br/>`BR_ONEWAY_SPAM_SUSPECT`、`BR_TRANSACTION_PENDING_FROZEN` | 反馈目标死亡、事务失败（含缓冲满）、目标已冻结、异步洪泛嫌疑或异步包已暂存等待解冻 |

#### 调用者身份栈与缓冲区早释放优化

1. **调用者身份保存与还原**：处理 `BR_TRANSACTION` / `BR_TRANSACTION_SEC_CTX` 时，`IPCThreadState::executeCommand()` 在栈上保存先前的 `mCallingPid`、`mCallingUid`、`mCallingSid`、`mWorkSource`、`mStrictModePolicy`、`mServingStackPointer` 等上下文，写入新事务的 `tr.sender_pid` / `tr.sender_euid` / `tr_secctx.secctx`，执行完毕后原样恢复，从而天然支持跨进程重入与嵌套调用。
   - `clearCallingIdentity()` 将旧身份打包进一个 64 位 `token`（高 32 位为 `callingUid`，bit 31 为 `callingPid` 符号位，bit 30 为 `hasExplicitIdentity` 标志，低 30 位为 `callingPid` 其余位），并将当前调用者重置为本进程 PID/UID；但注意 `mCallingSid` 不会随 `restoreCallingIdentity()` 还原（设为 `nullptr`）。
   - `mServingStackPointerGuard` 用于防御在非 Binder 事务上下文中误调 `getCallingUid()` / `getCallingPid()`。
2. **先释缓冲再发回复（`b/238777741`）**：在 `IPCThreadState::executeCommand()` 处理完同步 `BR_TRANSACTION` 后、调用 `sendReply()` 之前，代码显式执行：
   ```cpp
   // frameworks/native/libs/binder/IPCThreadState.cpp
   buffer.setDataSize(0); // 触发 freeBuffer -> 写入 BC_FREE_BUFFER
   status_t error2 = sendReply(reply, (tr.flags & kForwardReplyFlags));
   ```
   这样 `BC_FREE_BUFFER` 与 `BC_REPLY` 会在同一次 `ioctl` 中按顺序提交给内核，避免客户端被 `BR_REPLY` 唤醒后立刻发起下一笔请求时，服务端旧请求的接收缓冲尚未释放导致的瞬时空间竞争。

### 2.3 Java / JNI 桥接机制

Java 层 `android.os.Binder`（服务端实体）与 `android.os.BinderProxy`（客户端代理）均实现 `IBinder` 接口，通过 `frameworks/base/core/jni/android_util_Binder.cpp` 与 Native `libbinder` 无缝衔接：

- **Java 服务端实体（`Binder` ↔ `JavaBBinder`）**：
  - Java `Binder` 构造时在 Native 创建 `JavaBBinderHolder`（指针保存在 `Binder.mObject`），此时并不立即构造 `JavaBBinder`。
  - 仅当该 `Binder` 首次需要跨进程传递、经 `ibinderForJavaObject()` 转换时，`JavaBBinderHolder::get()` 才懒创建 `JavaBBinder`（继承 `BBinder`，通过 `NewGlobalRef` 强持有 Java `Binder` 对象，`JavaBBinderHolder` 仅以 `wp<JavaBBinder>` 弱指向它，避免循环引用）。
  - 收到事务后，调用链为：`IPCThreadState::doTransactBinder()` → `JavaBBinder::onTransact()` → `Binder.execTransact()` → `Binder.execTransactInternal()` → 业务重写 `onTransact()`。在 `execTransactInternal()` 中统一接入了 `Trace.TRACE_TAG_AIDL` 追踪、`BinderInternal.Observer`（支撑 `BinderCallsStats`）、`BinderCallHeavyHitterWatcher`、`AppOpsManager` 采集、同步调用未捕获异常写回 `reply.writeException(e)`，以及超 800 KB 响应包的 `checkParcel()` 检查。
- **Java 客户端代理（`BpBinder` ↔ `BinderProxy`）**：
  - `javaObjectForIBinder()` 收到 Native `sp<IBinder>` 时，首先通过 `val->checkSubclass(&gBinderOffsets)` 判断：若是本进程的 `JavaBBinder`，直接返回其持有的原 Java `Binder` 实例（**同进程调用零代理短路**）；否则封装 `BinderProxyNativeData`（含 `sp<IBinder>`、`DeathRecipientList`、`FrozenStateChangeCallbackList`），调用 `BinderProxy.getInstance()`。
  - `BinderProxy` 内部维护静态哈希表 `ProxyMap`（256 桶，存 `WeakReference<BinderProxy>`），以 Native `IBinder*` 地址为键保证同一远程句柄在 Java 层复用唯一 `BinderProxy`；原生内存释放交由 `NativeAllocationRegistry`（估算对象权重 `1000 B`）托管，且当 `ProxyMap` 条目数超过 `CRASH_AT_SIZE = 25_000` 时直接抛出 `BinderProxyMapSizeException` 防止内存失控。

---

## 三、服务发现、对象传递与生命周期管理

### 3.1 `ServiceManager` 与 Handle 0 引导机制

现代 Android（Android 11 起直至 Android 16）已彻底废弃早期 C 语言版 `service_manager.c`，改由基于 `libbinder` 的 C++ 实现 `frameworks/native/cmds/servicemanager/` 承载：

```cpp
// frameworks/native/cmds/servicemanager/main.cpp（关键路径节选）
sp<ProcessState> ps = ProcessState::initWithDriver(driver);
ps->setThreadPoolMaxThreadCount(0);
ps->setCallRestriction(ProcessState::CallRestriction::FATAL_IF_NOT_ONEWAY);
IPCThreadState::self()->disableBackgroundScheduling(true);

sp<ServiceManager> manager = sp<ServiceManager>::make(std::make_unique<Access>());
manager->setRequestingSid(true);
IPCThreadState::self()->setTheContextObject(manager);
if (!ps->becomeContextManager()) {
    LOG(FATAL) << "Could not become context manager";
}

sp<Looper> looper = Looper::prepare(false);
sp<BinderCallback> binderCallback = BinderCallback::setupTo(looper);
ClientCallbackCallback::setupTo(looper, manager, binderCallback);
SetProperty("servicemanager.ready", "true");
```

这一实现有五个关键工程特征：
1. **标准 `mmap` 大小**：直接复用 `ProcessState::initWithDriver()`，同样映射 **`BINDER_VM_SIZE`（1016 KB / 4 KB 页）**，不再是历史资料中流传的 128 KB。
2. **单线程事件驱动 + 禁止同步外呼**：`setThreadPoolMaxThreadCount(0)` 不派生工作线程池，通过 `IPCThreadState::setupPolling()` 将 Binder FD 接入 `Looper` `epoll` 主循环，同时配合 5 秒周期 `timerfd`（`ClientCallbackCallback`）轮询内核引用计数（`BINDER_GET_NODE_INFO_FOR_REF`），驱动懒加载服务（`LazyServiceRegistrar` / `IClientCallback`）在无客户端时自动下线；`FATAL_IF_NOT_ONEWAY` 强制禁止 `servicemanager` 发起阻塞同步调用，从根源避免环形死锁。
3. **带安全上下文的 Context Manager 注册**：`becomeContextManager()` 优先调用 `BINDER_SET_CONTEXT_MGR_EXT` 并携带 `FLAT_BINDER_FLAG_TXN_SECURITY_CTX`，使每次发往 Handle `0` 的请求都附带调用方 SELinux 安全上下文（`BR_TRANSACTION_SEC_CTX`）。
4. **严格的注册与查找校验**：`ServiceManager::addService()` 拒绝普通应用 UID（`multiuser_get_app_id(ctx.uid) >= AID_APP`）、执行 SELinux `canAddService` 与 VINTF 声明检查（`meetsDeclarationRequirements`），并对远程服务自动调用 `linkToDeath()` 以便服务端崩溃时清理路由表；`tryGetBinder()` 执行 `allowIsolated` 与 SELinux `canFind` 校验，若服务未启动且 `startIfNotFound == true` 则触发 `tryStartService()` 拉起懒加载服务。
5. **Handle 0 客户端引导**：任意进程首次调用 `ProcessState::getContextObject()` → `getStrongProxyForHandle(0)` 时，会先向 Handle `0` 发送一次 `PING_TRANSACTION` 探活，确认 `servicemanager` 就绪后才创建 Handle `0` 对应的 `BpBinder`。

### 3.2 Android 16 客户端服务缓存（`BackendUnifiedServiceManager`）

在 Android 16 的 `libbinder` 中，`defaultServiceManager()` 不再直接暴露裸 Handle `0` 代理，而是通过 `CppBackendShim` 封装了 **`BackendUnifiedServiceManager`**（`frameworks/native/libs/binder/BackendUnifiedServiceManager.cpp`）：

```mermaid
flowchart LR
    classDef call fill:#e8f4fd,stroke:#3b82f6,stroke-width:1px,color:#1e3a8a;
    classDef cache fill:#fef3c7,stroke:#d97706,stroke-width:1px,color:#78350f;
    classDef ipc fill:#dcfce7,stroke:#16a34a,stroke-width:1px,color:#14532d;
    classDef rpc fill:#ede9fe,stroke:#7c3aed,stroke-width:1px,color:#4c1d95;

    App["defaultServiceManager()->getService(name)"]:::call
    USM["BackendUnifiedServiceManager::getService2()"]:::call
    Cache{"BinderCacheWithInvalidation<br/>命中且 isBinderAlive()?"}:::cache
    SM["Handle 0: servicemanager<br/>getService2(name)"]:::ipc
    Tag{"返回 Service Tag 类型"}:::cache
    Direct["ServiceWithMetadata<br/>写入缓存并 linkToDeath"]:::cache
    Acc["IAccessor<br/>建立 RpcSession 预连接"]:::rpc
    Ret["返回 sp&lt;IBinder&gt;"]:::call

    App --> USM --> Cache
    Cache -->|"命中（零 IPC）"| Ret
    Cache -->|"未命中"| SM --> Tag
    Tag -->|"serviceWithMetadata"| Direct --> Ret
    Tag -->|"accessor (跨 VM / UDS)"| Acc --> Ret
```

- **自动失效机制（`BinderCacheWithInvalidation`）**：缓存写入（`setItem()`）时会对远程 `IBinder` 注册 `BinderInvalidation` 死亡回调（`linkToDeath`）；一旦目标服务崩溃，`binderDied()` 自动将其从 `mCache` 中移除，下次查询回退至 `servicemanager` 重新获取。
- **缓存前置条件**：仅当本进程已启动 Binder 线程池（`getThreadPoolMaxTotalThreadCount() > 0`，确保能接收 `BR_DEAD_BINDER` 失效通知）且目标服务**不是懒加载服务**（`!isServiceLazy`，否则长期持有强引用会阻止懒服务按需退出）时才允许缓存。
- **Java 层并行缓存**：`android.os.ServiceManager` 另在进程启动阶段通过静态只读表 `sCache` 缓存高频系统服务（如 `activity`、`window`），实现无锁快速查询。
- **统一 RPC 接入**：若 `servicemanager` 返回 `os::Service::Tag::accessor`（或本地注入的 `AccessorProvider`），`toBinderService()` 自动经 `IAccessor::addConnection()` 获取 socket FD 并构造 `RpcSession`，对调用方屏蔽内核 Binder 与跨 VM RPC Binder 的底层差异。

### 3.3 跨进程对象扁平化与转换

Binder 能够跨越进程地址空间传递对象引用与文件描述符，核心依赖用户态 `Parcel`（`Parcel.cpp`）与内核 `binder_transaction()` 协同完成的 **Flatten → 内核翻译 → Unflatten** 流水线：

1. **发送端扁平化（`Parcel::flattenBinder()`）**：
   - 写入 `flat_binder_object` 结构体并把其在数据缓冲区中的偏移量记入 `mObjects[]`（即 `binder_transaction_data.data.ptr.offsets`）：
     - 若为**本地 `BBinder`**：`type = BINDER_TYPE_BINDER`，`binder = local->getWeakRefs()`，`cookie = local`；`flags` 携带 `FLAT_BINDER_FLAG_ACCEPTS_FDS`、按需附加 `FLAT_BINDER_FLAG_TXN_SECURITY_CTX`、`FLAT_BINDER_FLAG_INHERIT_RT` 以及最低调度优先级位 `schedBits`（若未调用 `disableBackgroundScheduling(true)`，默认编码为 `SCHED_NORMAL, nice = 19`）。
     - 若为**远端 `BpBinder`**：`type = BINDER_TYPE_HANDLE`，`handle = proxy->binderHandle()`（若该 `BpBinder` 属于 RPC Binder，禁止经内核 Binder 转发，直接返回 `INVALID_OPERATION`）。
   - 紧随其后，`finishFlattenBinder()` 追加写入一个 4 字节整数表示该 Binder 的 `Stability::Level`。
2. **内核翻译（`binder.c:binder_transaction()`）**：
   遍历 `offsets` 数组，逐一处理对象头类型：
   - `BINDER_TYPE_BINDER` → 在发送进程创建/查找 `binder_node`，在目标进程创建/查找对应 `binder_ref`（分配新句柄 `desc`），并将目标缓冲区中的对象改写为 `BINDER_TYPE_HANDLE`（填入 `ref->data.desc`）；
   - `BINDER_TYPE_HANDLE` → 若 `ref->node->proc == target_proc`（**代理被传回原宿主进程**），内核直接将其还原为 `BINDER_TYPE_BINDER`（填入原始 `node->ptr` 与 `node->cookie`）；否则在目标进程创建指向同一 `binder_node` 的新 `binder_ref` 并改写句柄；
   - `BINDER_TYPE_FD` / `BINDER_TYPE_FDA` → 发送阶段仅递增 `struct file` 引用并挂载到事务的 `t->fd_fixups` 链表；等到目标线程在 `binder_thread_read()` 中读取该事务时，才由 **`binder_apply_fd_fixups()` 在目标进程自身上下文**中调用 `get_unused_fd_flags(O_CLOEXEC)` 与 `fd_install()` 安全安装 FD，避免跨进程操作对方文件描述符表引发竞态。
3. **接收端反扁平化（`Parcel::unflattenBinder()`）**：
   - `BINDER_TYPE_BINDER` → 直接还原本地 `BBinder*`（`reinterpret_cast<IBinder*>(flat->cookie)`）；
   - `BINDER_TYPE_HANDLE` → 调用 `ProcessState::getStrongProxyForHandle(flat->handle)` 查找或创建唯一 `BpBinder`；
   - 随后 `finishUnflattenBinder()` 读出 4 字节稳定性级别并绑定到对象。

### 3.4 引用计数、死亡通知与 BinderProxy 泄漏治理

#### 1. `BpBinder` 跨进程生命周期与引用计数

`BpBinder` 在构造时声明 `extendObjectLifetime(OBJECT_LIFETIME_WEAK)`，其生命周期与内核 `binder_ref`、`binder_node` 严格联动：
- **构造**：调用 `IPCThreadState::incWeakHandle()` 发送 `BC_INCREFS`；
- **首次获得强引用（`onFirstRef()`）**：发送 `BC_ACQUIRE`，驱动递增 `binder_ref` 强引用并按需向服务端发送 `BR_ACQUIRE`（服务端执行 `BBinder::incStrong()` 后回 `BC_ACQUIRE_DONE`）；
- **最后一个强引用释放（`onLastStrongRef()`）**：发送 `BC_RELEASE`，并自动清理尚未注销的死亡通知（`BC_CLEAR_DEATH_NOTIFICATION`）与冻结回调（`BC_CLEAR_FREEZE_NOTIFICATION`）；
- **析构（`~BpBinder()`）**：从 `ProcessState::mHandleToObject` 摘除句柄表项（`expungeHandle()`），并发送 `BC_DECREFS` 释放内核弱引用。

#### 2. 死亡通知（`linkToDeath`）

1. 客户端调用 `BpBinder::linkToDeath(recipient)` → 增加自身弱引用防回调前析构，向驱动发送 `BC_REQUEST_DEATH_NOTIFICATION(handle, cookie = BpBinder*)` 并立即 `flushCommands()`；
2. 服务端进程异常终止或关闭 Binder FD 时，内核清理其所有 `binder_node`，向所有已注册监听的客户端进程 `proc->todo` 投递 `BINDER_WORK_DEAD_BINDER`；
3. 客户端工作线程收到 `BR_DEAD_BINDER(cookie)` → 调用 `proxy->sendObituary()` 将 `mAlive = 0`、逐一触发 `DeathRecipient::binderDied()` → 回发 `BC_DEAD_BINDER_DONE` 通知内核释放死亡记录对象。

> [!NOTE]
> `BpBinder::linkToDeath()` 会检查本进程 `getThreadPoolMaxTotalThreadCount()`，若为 `0` 将输出告警——因为 `BR_DEAD_BINDER` 依赖线程池中的监听线程接收派发，没有工作线程就无法及时收到死亡通知。

#### 3. BinderProxy 数量水位线与泄漏监控

`BpBinder`（`frameworks/native/libs/binder/BpBinder.cpp`）内置了按调用方 UID 统计的 BinderProxy 泄漏防线：
- **三级水位线**：低水位 `sBinderProxyCountLowWatermark = 2000`、告警水位 `sBinderProxyCountWarningWatermark = 2250`、上限水位 `sBinderProxyCountHighWatermark = 2500`（进程全局总代理数另每逢 `5000` 的倍数打印 `Unexpectedly many live BinderProxies` 告警）。
- **处置动作**：当某一来源 UID 发送到当前进程（典型如 `system_server`）的存活 `BpBinder` 超过 2500 时，触发 AMS 注册的 `sLimitCallback(uid)` 查杀泄漏进程并请求 GC；若开启节流（`sBinderProxyThrottleCreate`），在数量回落到 2000 以下前直接拒绝新建代理。
- **精细化归因**：在多进程共享同一 UID（如 `system` UID）的复杂场景下，仅靠 per-UID 计数无法直接区分具体泄漏进程；本平台在 `BpBinder` 构造/析构路径扩展了基于 `(callingPid, trackedUid)` 复合键的 `sProxyOriginMap`（`BpBinder::getCountByPid()`），可将代理增长精准归因至来源 PID。关于 AMS 侧 BinderProxy 监控与查杀的完整机制，可参见同站专题：[Android Binder Proxy 限制机制](../performance-stability/android-binderproxy-detection.md)。

---

## 四、同步与异步通信模型及线程调度

Binder 驱动通过 `ioctl(BINDER_WRITE_READ)` 与用户空间交互，依据事务标志位 `TF_ONE_WAY` 将通信分为**同步（Synchronous）**与**异步（Asynchronous / Oneway）**两种模式。两者在线程阻塞、优先级继承、队列路径与内存配额上存在本质差异。

### 4.1 同步通信（Synchronous）全流程与优先级继承

同步调用是 Binder 的默认模式：Client 线程发出请求后在内核挂起等待 `BR_REPLY`，驱动基于 `thread->transaction_stack` 追踪任意深度的嵌套调用链（如 A → B → C → A），并实施**优先级继承（Priority Inheritance）**以防止优先级反转。

#### 同步通信端到端时序

```mermaid
sequenceDiagram
    autonumber
    participant CT as Client 线程<br/>(IPCThreadState)
    participant BD as Kernel Binder 驱动<br/>(binder.c)
    participant Q as Server 队列<br/>(ST->todo / proc->todo)
    participant ST as Server 线程<br/>(PoolThread)

    Note over ST,BD: Phase 0: Server 线程入池等待（挂入 proc->waiting_threads 头部，LIFO）
    ST->>BD: ioctl(BINDER_WRITE_READ, read)
    BD->>BD: binder_thread_read() -> binder_wait_for_work()<br/>prepare_to_wait(&ST->wait, INTERRUPTIBLE|FREEZABLE) + schedule()

    Note over CT,BD: Phase 1: Client 发起同步事务 (BC_TRANSACTION)
    CT->>BD: IPCThreadState::transact()<br/>ioctl(BC_TRANSACTION, handle, flags=TF_ACCEPT_FDS)
    BD->>BD: binder_transaction():<br/>1. 定位 target_node & target_proc<br/>2. binder_alloc_new_buf() 分配缓冲并一次拷贝<br/>3. 延迟投递 BR_TRANSACTION_COMPLETE<br/>4. 压栈 thread->transaction_stack = t
    BD->>BD: binder_proc_transaction():<br/>尝试 binder_select_thread_ilocked(proc) 从 waiting_threads 弹出 ST
    alt 存在空闲线程 ST（常规快路径）
        BD->>ST: binder_transaction_priority(ST, t, node)<br/>提升 ST 优先级并保存 saved_priority
        BD->>Q: binder_enqueue_thread_work_ilocked(ST->todo, t)
        BD-->>ST: wake_up_interruptible_sync(&ST->wait)
    else 全部线程忙碌（排队路径）
        BD->>Q: binder_enqueue_work_ilocked(proc->todo, t)
    end
    Note over CT,BD: Client 进入 binder_thread_read()<br/>在 &CT->wait 上阻塞等待 BR_REPLY

    Note over ST,BD: Phase 2: Server 唤醒并执行业务逻辑
    ST->>BD: 从 schedule() 唤醒，继续 binder_thread_read()
    BD->>Q: 优先从 ST->todo（若空则从 proc->todo）出队 t
    BD->>BD: 若此前未提权则执行 binder_transaction_priority()<br/>执行 binder_apply_fd_fixups()，压栈 ST->transaction_stack
    BD-->>ST: 返回 BR_TRANSACTION (或 BR_TRANSACTION_SEC_CTX)
    Note over ST: 以继承后的高优先级执行<br/>BBinder::transact() / Java onTransact()

    Note over ST,BD: Phase 3: 先释放接收缓冲，再发送回复
    ST->>ST: buffer.setDataSize(0) 写入 BC_FREE_BUFFER<br/>sendReply() 写入 BC_REPLY
    ST->>BD: ioctl(BC_FREE_BUFFER + BC_REPLY)
    BD->>BD: binder_free_buf() 回收请求缓冲<br/>binder_transaction(reply=true):<br/>1. 分配 Client 缓冲并拷贝回复<br/>2. binder_pop_transaction_ilocked() 弹栈<br/>3. 投递回复到 CT->todo 并 wake_up_interruptible_sync(&CT->wait)<br/>4. binder_restore_priority(ST, saved_priority) 恢复原优先级
    BD-->>ST: 返回 BR_TRANSACTION_COMPLETE，继续循环等待

    Note over CT,BD: Phase 4: Client 唤醒接收结果
    BD-->>CT: 返回 BR_TRANSACTION_COMPLETE + BR_REPLY
    CT->>CT: 读取 reply Parcel，回收后发送 BC_FREE_BUFFER
```

#### 内核调度与优先级继承核心细节

结合 `drivers/android/binder.c` 源码，以下四个调度细节在分析卡顿与优先级反转时尤为关键：

1. **空闲线程快路径直达 `thread->todo` + LIFO 唤醒**：
   - `binder_wait_for_work()` 使用 `list_add()` 将空闲线程头插至 `proc->waiting_threads`，而 `binder_select_thread_ilocked()` 弹出链表首元素（**LIFO 后进先出**），确保优先唤醒最近刚休眠、L1/L2 Cache 最热的线程。
   - 一旦命中空闲线程 `thread`，`binder_proc_transaction()` 会**直接把事务挂入 `thread->todo`** 并立即执行 `binder_transaction_priority()`，而**不会经过 `proc->todo`**；仅当所有池线程均在忙碌时，事务才落入 `proc->todo`，由后续第一个空闲出来的线程在 `binder_thread_read()` 中领取并提权。
   - 同步唤醒采用 `wake_up_interruptible_sync(&thread->wait)`，向调度器暗示当前发送线程即将休眠，鼓励目标线程在同核快速接棒以降低迁移延迟。
2. **延迟 `BR_TRANSACTION_COMPLETE`（降低上下文切换）**：
   - 对于同步 `BC_TRANSACTION`，驱动使用 `binder_enqueue_deferred_thread_work_ilocked()` 将 `BR_TRANSACTION_COMPLETE` 延迟投递，避免 Client 线程刚写完请求就立刻切回用户态空转一次，而是直接留在内核进入读等待，让出 CPU 给 Server 尽快处理。
3. **优先级继承的完整仲裁规则（`binder_transaction_priority()`）**：
   - 同步事务初始化 `t->priority` 为调用方的 `(current->policy, current->normal_prio)`；异步事务初始化为 `target_proc->default_priority`。
   - **实时线程（RT）继承受控**：若调用方是 `SCHED_FIFO` 或 `SCHED_RR`，**仅当目标节点标记了 `node->inherit_rt`（`FLAT_BINDER_FLAG_INHERIT_RT`）**时才允许服务端继承 RT 优先级；否则强制降级为 `SCHED_NORMAL`（`nice = 0`），防止普通服务被滥用为实时任务抢占系统 CPU。
   - **节点最低优先级兜底**：无论同步还是异步，最终优先级还会与目标节点的 `(node->sched_policy, node->min_priority)` 比较并取**更高优先级**（内核 `prio` 数值更小者；数值相等时优先 `SCHED_FIFO`）。实际调优通过 `binder_do_set_priority()` 调用 `sched_setscheduler_nocheck()` 与 `set_user_nice()` 完成。
4. **嵌套调用的优先级恢复防踩踏**：
   - 设想 `A → B → A` 嵌套同步回调场景：当 `B` 回复 `A` 准备恢复优先级时，若恰有另一笔嵌套事务再次给 `B` 设置了新优先级，驱动利用 `thread->prio_lock` 与状态机 `BINDER_PRIO_PENDING` / `BINDER_PRIO_ABORT` 中止过期的优先级回退，保证正在执行的嵌套事务不会意外掉优先级。

### 4.2 异步通信（Oneway）与两级队列串行化机制

在 AIDL 中使用 `oneway` 关键字或在 `transact()` 传入 `TF_ONE_WAY` 即触发异步通信：Client 写入驱动后收到 `BR_TRANSACTION_COMPLETE`（或 `BR_ONEWAY_SPAM_SUSPECT` / `BR_TRANSACTION_PENDING_FROZEN`）即刻返回，不等待服务端执行，也无返回值。

许多开发者误以为异步调用会被服务端线程池完全并发消费。实际上，从 `binder_proc_transaction()` 与 `binder_free_buf()` 源码可知，驱动对异步消息实施**按目标 `binder_node` 隔离的两级队列串行化策略**：

- **不同 Binder 实体 → 并发执行**：发往同一进程内不同 `binder_node`（如 `Node_A` 与 `Node_B`）的异步事务互不阻塞，只要线程池有空闲线程就会并行派发。
- **同一 Binder 实体 → 严格串行**：每个 `binder_node` 维护 `has_async_transaction` 标志与私有队列 `node->async_todo`。同一时刻，一个 `binder_node` **至多只允许 1 条异步事务**处于“已入 `thread->todo` / `proc->todo` 或正在服务端执行”的状态；后续到达该节点的异步事务全部暂存于 `node->async_todo`，**不唤醒任何新线程**，直到前一条事务执行完毕并发送 `BC_FREE_BUFFER`，内核才在 `binder_free_buf()` 中从 `node->async_todo` 弹出下一条移入 `proc->todo` 并唤醒线程。

#### 场景演示：同节点串行（`Node_A`）vs 跨节点并发（`Node_B`）

设 Server 进程内有 `Node_A` 和 `Node_B` 两个服务实体，以及两个空闲线程 `ST1`、`ST2`。Client 连续发送三条 `oneway` 事务：
1. `Txn_1 → Node_A`：立即选中 `ST1` 并发执行；
2. `Txn_2 → Node_A`：`Node_A` 忙碌，被扣留在 `Node_A->async_todo` 排队；
3. `Txn_3 → Node_B`：`Node_B` 空闲，立即选中 `ST2` 并发执行；
4. `ST1` 处理完 `Txn_1` 并发送 `BC_FREE_BUFFER`：驱动顺势将 `Txn_2` 从 `Node_A->async_todo` 推入 `proc->todo` 接续执行。

```mermaid
sequenceDiagram
    autonumber
    participant CT as Client 线程
    participant BD as Kernel Binder 驱动
    participant PQ as Server 进程队列<br/>(ST->todo / proc->todo)
    participant NA as Node_A 私有队列<br/>(async_todo)
    participant ST1 as Server 线程 1 (ST1)
    participant ST2 as Server 线程 2 (ST2)

    Note over ST1,ST2: Phase 0: ST1、ST2 休眠于各自 &thread->wait，挂载在 proc->waiting_threads

    Note over CT,ST1: Phase 1: Txn_1 -> Node_A（Node_A 空闲，立即唤醒 ST1）
    CT->>BD: ioctl(BC_TRANSACTION | TF_ONE_WAY, target=Node_A)
    BD->>BD: Node_A->has_async_transaction == false<br/>置为 true；binder_alloc_new_buf(is_async=1)
    BD->>BD: binder_select_thread_ilocked() 弹出 ST1
    BD->>PQ: binder_enqueue_thread_work_ilocked(ST1->todo, Txn_1)
    BD-->>ST1: wake_up_interruptible(&ST1->wait)
    BD-->>CT: 返回 BR_TRANSACTION_COMPLETE（Client 立即返回）
    ST1->>BD: 唤醒读取 ST1->todo
    BD-->>ST1: 返回 BR_TRANSACTION (Txn_1)
    Note over ST1: ST1 正在处理 Txn_1 (Node_A)

    Note over CT,NA: Phase 2: Txn_2 -> Node_A（Node_A 忙碌，串行排队）
    CT->>BD: ioctl(BC_TRANSACTION | TF_ONE_WAY, target=Node_A)
    BD->>BD: Node_A->has_async_transaction == true<br/>pending_async = true；分配异步缓冲
    BD->>NA: binder_enqueue_work_ilocked(Node_A->async_todo, Txn_2)<br/>不唤醒任何线程！
    BD-->>CT: 返回 BR_TRANSACTION_COMPLETE

    Note over CT,ST2: Phase 3: Txn_3 -> Node_B（Node_B 独立，并发唤醒 ST2）
    CT->>BD: ioctl(BC_TRANSACTION | TF_ONE_WAY, target=Node_B)
    BD->>BD: Node_B->has_async_transaction == false -> 置为 true<br/>binder_select_thread_ilocked() 弹出 ST2
    BD->>PQ: binder_enqueue_thread_work_ilocked(ST2->todo, Txn_3)
    BD-->>ST2: wake_up_interruptible(&ST2->wait)
    BD-->>CT: 返回 BR_TRANSACTION_COMPLETE
    ST2->>BD: 唤醒读取 ST2->todo
    BD-->>ST2: 返回 BR_TRANSACTION (Txn_3)
    Note over ST2: ST2 并发处理 Txn_3 (Node_B)

    Note over ST1,NA: Phase 4: ST1 完成 Txn_1 并释放缓冲，触发 Txn_2 接力
    ST1->>BD: ioctl(BC_FREE_BUFFER, Txn_1_buf)
    BD->>BD: binder_free_buf(): buffer->async_transaction && target_node
    BD->>NA: binder_dequeue_work_head_ilocked(Node_A->async_todo) 取出 Txn_2
    alt async_todo 非空（命中 Txn_2）
        BD->>PQ: binder_enqueue_work_ilocked(proc->todo, Txn_2)
        BD->>BD: binder_wakeup_proc_ilocked(proc)
    else async_todo 为空
        BD->>BD: Node_A->has_async_transaction = false
    end
    BD->>BD: binder_alloc_free_buf() 归还 free_async_space
    ST1->>BD: 下一轮 ioctl(BINDER_WRITE_READ, read)
    BD->>PQ: 从 proc->todo 出队 Txn_2
    BD-->>ST1: 返回 BR_TRANSACTION (Txn_2)
    Note over ST1: ST1 顺序执行 Txn_2 (Node_A)
```

#### 两级队列的核心设计价值

引入“进程/线程工作队列（`proc->todo` / `thread->todo`） + 节点私有队列（`node->async_todo`）”的两级结构，本质是在平衡**跨服务并发吞吐**与**单对象严格有序**：

1. **保证同一 Binder 实体的因果顺序**：例如先发送 `show()` 再发送 `updateContent()`，若无 `node->async_todo`，两条消息可能被两个线程同时取出并乱序完成，引发状态机错乱或崩溃；两级队列从驱动层物理保证了单 `binder_node` 的 FIFO 顺序性。
2. **隔离“邻居噪声”与防止队头阻塞**：若某客户端短时间向 `Node_A` 倾泻数百条异步消息，仅有第 1 条进入进程派发队列，其余均被收拢在 `Node_A->async_todo` 中，最多只占用 1 个工作线程，不会挤占整个线程池，从而保障发往 `Node_B`（如音频控制、电话事件）的关键消息仍可被其他空闲线程并发响应。

可将 `system_server` 类比为**银行大厅**、Binder 线程池类比为**柜员**：`proc->todo` 是大厅叫号屏，`node->async_todo` 是某位客户手里未办完的一叠单据——银行规定“同一位客户一次只能取一个号、办完一张才能再取下一张号”，因此大客户不会把所有柜台占满，同时自己的一叠单据也严格按顺序办理。

| 维度 | 同步通信（Sync） | 异步通信（Oneway / `TF_ONE_WAY`） |
| :--- | :--- | :--- |
| **调用方阻塞** | 阻塞等待 `BR_REPLY` | 写入内核收到 `BR_TRANSACTION_COMPLETE` 即返回 |
| **并发模型** | 同一 `binder_node` 可被多线程并发进入 | 不同 `binder_node` 并发；**同一 `binder_node` 严格串行**（退化为单线程吞吐） |
| **优先级继承** | 继承调用方优先级（RT 需 `FLAT_BINDER_FLAG_INHERIT_RT`）并与 `node->min_priority` 取高 | 不继承调用方优先级，使用 `target_proc->default_priority` 与 `node->min_priority` 取高 |
| **缓冲区配额** | 可用整个接收 VMA（默认 **1016 KB**），依赖阻塞形成天然背压 | 严格受限于 `free_async_space`（VMA 的 **50% = 508 KB**），超限报 `-ENOSPC` |
| **目标进程冻结时** | 立即失败，返回 `BR_FROZEN_REPLY` → `FAILED_TRANSACTION` | 暂存目标队列，返回 `BR_TRANSACTION_PENDING_FROZEN`（支持 `TF_UPDATE_TXN` 覆盖旧包） |
| **异常处理** | Java 侧 `RuntimeException` / `RemoteException` 写回 `reply` 抛给调用方 | 服务端异常无法回传，仅在服务端记录日志后丢弃 |

---

## 五、内核内存管理与“一次拷贝”机制

传统 Linux IPC（如管道、Socket）需要经历“发送方用户态 → 内核缓冲区 → 接收方用户态”**两次数据拷贝**。Binder 借助目标进程只读 `mmap` 映射与按需物理页安装，将数据搬运缩减为**一次拷贝**。

### 5.1 虚拟地址映射与按需物理页安装

在 Linux 6.12 `drivers/android/binder_alloc.c` 中，内存生命周期分为三个阶段：

1. **映射建区（`binder_mmap()` → `binder_alloc_mmap_handler()`）**：
   - 进程调用 `mmap(nullptr, BINDER_VM_SIZE, PROT_READ, MAP_PRIVATE | MAP_NORESERVE, fd, 0)` 时，驱动将有效容量截断至 `min(vma_size, SZ_4M)`（通常为 **1016 KB**），并在内核分配 `pages[]` 指针数组（`kvcalloc(buffer_size / PAGE_SIZE, ...)`）。
   - 初始化 1 个覆盖整块 VMA 的空闲 `struct binder_buffer`，插入以块大小排序的红黑树 `alloc->free_buffers`，并设置 `alloc->free_async_space = alloc->buffer_size / 2`。
   - **此时不分配任何物理页，也不建立长期 `vmalloc` 内核虚拟映射**，避免系统内数百个空闲进程白白消耗内核地址空间与物理 RAM。
2. **缓冲分配与按需装页（`binder_alloc_new_buf()`）**：
   - 将 `data_size`、`offsets_size`、`extra_buffers_size`（如 SELinux 安全上下文、SG 扩展缓冲）各自按 `sizeof(void *)`（64 位下 8 字节）向上对齐求和，记为 `size`。
   - 持有 `alloc->mutex` 时执行 `binder_alloc_new_buf_locked()`：
     - 若为异步事务，先检查 `alloc->free_async_space < size`，不足直接返回 `-ENOSPC`；
     - 在 `alloc->free_buffers` 红黑树中按 **Best-Fit（最佳适配）** 查找最小满足需求的空闲块，过大则切分余量插回空闲树；
     - 若该区间物理页此前位于全局回收链表 `binder_freelist`，将其移出 LRU 防止被并发回收；
     - 将分配块移入 `alloc->allocated_buffers` 红黑树；若是异步事务则扣减 `alloc->free_async_space -= size` 并执行 Oneway Spam 检测。
   - 释放 `alloc->mutex` 后执行 `binder_install_buffer_pages()`：遍历该段虚拟地址覆盖的每个页槽，若 `pages[index]` 尚未安装物理页，则调用 `alloc_page(GFP_KERNEL | __GFP_HIGHMEM | __GFP_ZERO)` 分配物理页，并经 `vm_insert_page()` 映射入**目标进程的用户态只读 VMA**。

### 5.2 “一次拷贝”数据搬运与 LRU 延迟回收

```mermaid
flowchart LR
    classDef user fill:#e8f4fd,stroke:#3b82f6,stroke-width:1px,color:#1e3a8a;
    classDef kern fill:#dcfce7,stroke:#16a34a,stroke-width:1px,color:#14532d;
    classDef phys fill:#fef3c7,stroke:#d97706,stroke-width:1px,color:#78350f;

    subgraph Client ["Client 进程用户空间"]
        C_Buf["Parcel 发送缓冲<br/>(data + offsets)"]:::user
    end

    subgraph Kernel ["Linux 内核空间 (binder_alloc_copy_user_to_buffer)"]
        K_Map["逐页临时映射 kmap_local_page(page)<br/>copy_from_user() 写入后 kunmap_local()"]:::kern
    end

    subgraph PhysRAM ["物理内存页 (alloc_page)"]
        P_Page["共享物理页<br/>alloc->pages[index]"]:::phys
    end

    subgraph Server ["Server 进程用户空间"]
        S_VMA["mmap 只读接收区 (PROT_READ, 1016 KB)<br/>已通过 vm_insert_page() 映射页表"]:::user
    end

    C_Buf -->|"唯一 1 次数据拷贝<br/>copy_from_user()"| K_Map
    K_Map -.->|"临时内核映射写入"| P_Page
    P_Page ==>|"零拷贝直接读取<br/>(页表直映用户态)"| S_VMA
```

1. **逐页临时映射写入（无长期内核虚址占用）**：
   `binder_alloc_copy_user_to_buffer()` 无需常驻 `vmalloc` 内核地址，而是通过 `binder_alloc_get_page()` 查出目标 `struct page *`，调用 `kmap_local_page(page)` 拿到临时内核映射指针，直接执行 `copy_from_user()` 将 Client 用户态数据一次拷入物理页，随后 `kunmap_local()` 解除临时映射。因为同一物理页已由 `vm_insert_page()` 映射在 Server 的 `PROT_READ` VMA 中，Server 被唤醒后即可直接读取，无需第二次拷贝。
2. **释放缓冲 ≠ 立刻归还物理页（LRU Shrinker 缓存复用）**：
   Server 发送 `BC_FREE_BUFFER` 触发 `binder_alloc_free_buf()` 时：
   - 若事务设置了 `TF_CLEAR_BUF`（敏感凭证清理标记），先调用 `binder_alloc_clear_buf()` 将缓冲内容清零；
   - 归还异步配额（`alloc->free_async_space += buffer_size`），将块放回 `free_buffers` 红黑树并与前后相邻空闲块合并；
   - **关键优化**：驱动**不会立刻解除目标进程页表映射或归还物理页**，而是通过 `binder_lru_freelist_add()` 将已完全空闲的物理页挂入全局 `list_lru`（`binder_freelist`）。后续事务复用同一虚拟页区间时，直接命中已有页表映射，省去高频页分配与 TLB 刷新开销。
   - 仅当系统出现内存压力、内核内存回收触发名为 **`android-binder`** 的 shrinker（`binder_shrink_scan()` → `binder_alloc_free_page()`）时，才调用 `zap_page_range_single()` 解除目标进程页表映射并 `__free_page()` 真正释放物理内存。

### 5.3 异步内存配额与 Oneway Spam 精准检测

由于异步调用不阻塞发送端，缺少同步调用天然的背压约束，若不加以限制极易耗尽目标进程整个 1016 KB 缓冲区、连带饿死所有关键同步调用。为此驱动在 `binder_alloc.c` 中实施了**50% 配额隔离 + Oneway Spam 实时抓捕**：

1. **50% 异步硬配额**：`alloc->free_async_space` 初始值为 `buffer_size / 2`（4 KB 页下为 **508 KB**），所有在途及排队于 `node->async_todo` 的异步事务均从该配额扣减，直至目标消费完毕发送 `BC_FREE_BUFFER` 才归还。剩余 50% 始终保底留给同步事务。
2. **Oneway Spam 实时检测（`debug_low_async_space_locked()`）**：
   Android 16 的 `ProcessState::open_driver()` 默认通过 `BINDER_ENABLE_ONEWAY_SPAM_DETECTION` 开启该功能，其精确判定阈值如下：
   - **进入检测水位**：当目标进程剩余异步空间不足异步总配额的 **20%**（即 `alloc->free_async_space < alloc->buffer_size / 10`，约 101.6 KB）时触发扫描；
   - **抓捕肇事者**：遍历 `alloc->allocated_buffers` 统计当前发送进程 `current->tgid` 占用的异步事务数与总字节数。若满足以下任一条件即判定为 Spam：
     - 单个发送进程占用的未释放异步事务数 **`> 50`** 个；
     - 或其占用的异步缓冲总大小 **`> alloc->buffer_size / 4`**（即超过异步总空间的 50%，约 254 KB）。
   - **双向告警反馈**：
     - 内核态打印 `binder_alloc` 诊断日志：`"<target_pid>: pid <sender_pid> spamming oneway? <N> buffers allocated for a total size of <bytes>"`；
     - 驱动将返回给发送方的完成命令由 `BR_TRANSACTION_COMPLETE` 替换为 **`BR_ONEWAY_SPAM_SUSPECT`**（同时可通过 Generic Netlink 上报）；
     - 发送方用户态 `IPCThreadState::waitForResponse()` 捕获 `BR_ONEWAY_SPAM_SUSPECT` 后，立即打印 `"Process seems to be sending too many oneway calls."` 并通过 `CallStack::logStack()` **直接打出发送方的 Native 调用栈**，极大缩短了跨进程洪泛源头的定位时间。

---

## 六、Android 16 现代演进机制

除经典的内核 IPC 核心外，Android 16（API 36）的 `libbinder` 与 Linux 6.12 驱动引入了多项面向省电、分区解耦、可观测性与虚拟化的关键能力。

### 6.1 进程冻结感知与异步事务合并

配合 Android Cached App Freezer，内核驱动原生支持目标进程冻结管控（`BINDER_FREEZE` / `BINDER_GET_FROZEN_INFO`）：

1. **同步拦截与异步暂存**：
   - `ActivityManagerService` / `CachedAppOptimizer` 通过 `IPCThreadState::freeze(pid, true, timeout_ms)` 下发 `BINDER_FREEZE`：内核置位 `target_proc->is_frozen = true`，等待现有 `outstanding_txns` 排空（若超时仍有待处理事务则返回 `-EAGAIN` 并回滚解冻）。
   - 冻结期间，发往该进程的**同步事务**被直接拒绝，返回 **`BR_FROZEN_REPLY`**（用户态映射为 `FAILED_TRANSACTION`，并记录 `proc->sync_recv = true` 供系统判定是否需要解冻或查杀）；**异步事务**则允许进入 `node->async_todo` 暂存，返回 **`BR_TRANSACTION_PENDING_FROZEN`**。
2. **冻结态异步去重覆盖（`TF_UPDATE_TXN`）**：
   对于周期性状态广播（如网络状态、屏幕亮度），进程被冻结期间若不断累积旧包，不仅浪费 `free_async_space`，解冻瞬间还会引发处理风暴。若异步事务携带 `TF_UPDATE_TXN` 且目标已冻结，`binder_proc_transaction()` 会调用 `binder_find_outdated_transaction_ilocked()` 在 `node->async_todo` 中找到同类型旧事务，**直接销毁旧包并释放其缓冲区，仅保留最新一帧**。
3. **冻结状态变更主动订阅（`FREEZE_NOTIFICATION`）**：
   客户端可调用 `IBinder::addFrozenStateChangeCallback()` → 发送 `BC_REQUEST_FREEZE_NOTIFICATION`。当远端宿主进程进入或退出冻结态时，内核主动投递 `BR_FROZEN_BINDER`（`struct binder_frozen_state_info { cookie, is_frozen }`），`BpBinder::onFrozenStateChanged()` 回调业务层暂停推送高频事件，避免无谓积压异步缓冲，处理后回发 `BC_FREEZE_NOTIFICATION_DONE`。

### 6.2 接口稳定性分级校验（`Stability`）

为在 Treble 架构下将 System 与 Vendor 分区之间的 AIDL HAL 契约收敛至同一 `/dev/binder` 设备，`libbinder` 实现了编译期标记 + 运行时校验的 `Stability` 机制（`frameworks/native/libs/binder/Stability.cpp`）：

```cpp
// frameworks/native/libs/binder/include/binder/Stability.h
enum Level : int16_t {
    UNDECLARED = 0,
    VENDOR     = 0b000011,
    SYSTEM     = 0b001100,
    VINTF      = 0b111111, // VINTF 同时包含 SYSTEM 与 VENDOR 位，可跨分区互通
};
```

- 每个 `BBinder` 在 `Parcel::finishFlattenBinder()` 序列化时都会附带 4 字节稳定性级别；
- 客户端在 `BpBinder::transact()` 发起任何用户级事务（`FIRST_CALL_TRANSACTION .. LAST_CALL_TRANSACTION`）前，都会执行位掩码检查 `(provided & required) == required`：
  - System 进程要求至少 `SYSTEM` 级，Vendor 进程要求至少 `VENDOR` 级；
  - 只有声明了 `@VintfStability`（`VINTF = 0b111111`）的 Stable AIDL 接口才能合法跨越 System ↔ Vendor 边界；
  - 若试图在 System 上下文调用未声明 `VINTF` 的 `VENDOR` 接口（或反之），`BpBinder::transact()` 直接在用户态拦截并返回 `BAD_TYPE`（`"Cannot do a user transaction on a vendor stability binder in a system stability context"`）。

### 6.3 原生可观测性与 RPC Binder 扩展

1. **Native 侧全链路统计（`BinderObserver`）**：
   Android 16 在 `libbinder` 中新增了 `BinderObserver`（`BinderObserver.h/.cpp`），与 `ProcessState` 绑定。每条入站事务在 `IPCThreadState::doTransactBinder()` 入口与出口分别回调 `onBeginTransaction()` / `onEndTransaction()`，通过每线程无锁单生产者单消费者队列（`BinderStatsSpscQueue`）记录接口描述符、事务码、调用方 UID 与耗时，每隔 **5 秒**（`kSendIntervalSec = 5`）或队列满时汇总并经 `BinderStatsPusher` 上报，填补了以往仅有 Java 层 `BinderCallsStats` 的监控盲区。
2. **RPC Binder（跨 VM / Socket 统一抽象）**：
   `BpBinder` 内部句柄已演进为 `std::variant<BinderHandle, RpcHandle>`，一套 AIDL 接口与 `Parcel` 序列化逻辑同时支持内核 Binder 驱动与无内核驱动的 **RPC Binder**（`RpcSession` / `RpcServer`，底层支持 Unix Domain Socket、`AF_VSOCK`、TLS 加密通道及 Trusty TIPC），广泛应用于 Android 虚拟化（AVF）与跨虚拟机服务互通。由于走 Socket 存在多次拷贝开销，RPC Binder 在 Android 16 中将单笔事务硬上限设为 **`kRpcTransactionLimitBytes = 600 KB`**（`Constants.h`），超过该规模应改用共享内存或 FD 传递。

---

## 七、错误码映射体系与工程排障手册

### 7.1 错误码与大包阈值精确映射

在实际开发中，许多疑难问题源于对“内核返回协议 → `libbinder` 状态码 → Java 异常”映射关系的误判。下面对照 `IPCThreadState.cpp` 与 `android_util_Binder.cpp:signalExceptionForError()` 给出精确链路：

| 内核返回协议 / 底层错误 | `libbinder` 返回值 (`status_t`) | Java 层最终异常 (`signalExceptionForError`) | 真实根因与易错陷阱 |
| :--- | :--- | :--- | :--- |
| `BR_DEAD_REPLY` | `DEAD_OBJECT` (`-EPIPE` / `-32`) | `DeadObjectException` | 目标进程已死、目标线程已死，或 `binder_alloc` 发现目标 VMA 已销毁（`-ESRCH`） |
| `BR_FAILED_REPLY` | `FAILED_TRANSACTION` (`UNKNOWN_ERROR + 2`) | **`parcelSize > 200 KB` → `TransactionTooLargeException`**<br/>**`parcelSize <= 200 KB` → `DeadObjectException`！** | **最大排障陷阱**：Java JNI 并无独立 `TRANSACTION_TOO_LARGE` 错误码，而是以 **200 KB 启发式阈值**拆分 `FAILED_TRANSACTION`！小包遇到目标缓冲区满（`-28 ENOSPC`）、FD 传递失败、SELinux 拒绝或事务格式错误时，**即使目标进程完全存活，Java 侧也会抛出 `DeadObjectException`**（附提示 *"Transaction failed on small parcel; remote process probably died, but this could also be caused by running out of binder buffer space"*） |
| `BR_FROZEN_REPLY` | `FAILED_TRANSACTION` (`UNKNOWN_ERROR + 2`) | 同上（小包同样映射为 `DeadObjectException`！） | 目标进程被 Freezer 冻结期间收到同步调用，logcat 会先打印 `"Transaction failed because process frozen."` |
| `BR_ONEWAY_SPAM_SUSPECT` | `NO_ERROR`（不阻断） | 无异常（打印告警与调用栈） | 触发 Oneway Spam 预警（目标剩余异步空间 `< 10%` 且本进程占 `> 50` 包或 `> 25%` 总空间），发送方日志打印 `"Process seems to be sending too many oneway calls."` |
| `BR_TRANSACTION_PENDING_FROZEN` | `NO_ERROR`（不阻断） | 无异常（打印告警） | 异步调用发往已冻结进程并已入队暂存，日志打印 `"Sending oneway calls to frozen process."` |
| Stability 校验失败 | `BAD_TYPE` | `IllegalArgumentException` | 跨 System/Vendor 分区调用了非 `VINTF` 稳定性的接口 |

> [!TIP]
> **利用 `BINDER_GET_EXTENDED_ERROR` 看清底层真实 errno**：
> 每当 `IPCThreadState::waitForResponse()` 遇到非 `NO_ERROR` 退出，都会自动调用 `logExtendedError()` 向内核查询 `BINDER_GET_EXTENDED_ERROR`，在 logcat 中输出形如：
> ```text
> Binder transaction failure. id: 48291, cmd: BR_FAILED_REPLY (29201), error: -28 (No space left on device)
> ```
> 排查 `FAILED_TRANSACTION` 或疑似误报的 `DeadObjectException` 时，**第一时间检索 `Binder transaction failure`**，可直接区分是 `-28 (ENOSPC)` 缓冲耗尽、`-1 (EPERM)` 权限拒绝、`-12 (ENOMEM)` 内存/FD 不足还是 `-22 (EINVAL)` 参数非法。

#### 全栈事务大小阈值速查

| 阈值 | 定义位置 | 触发行为 |
| :--- | :--- | :--- |
| **200 KB** | `android_util_Binder.cpp` (`signalExceptionForError`) | 仅在 `FAILED_TRANSACTION` 发生时生效：`> 200 KB` 抛 `TransactionTooLargeException`，`<= 200 KB` 抛 `DeadObjectException` |
| **300 KB** | `Constants.h` (`kLogTransactionsOverBytes`) | `BpBinder::transact()` 与 `BBinder::transact()` 均打印 `Large outgoing/data transaction` 警告 |
| **508 KB**（4 KB 页） | `binder_alloc.c` (`buffer_size / 2`) | 单进程所有**在途异步事务总和**硬上限（16 KB 页下为 496 KB） |
| **600 KB** | `Constants.h` (`kRpcTransactionLimitBytes`) | RPC Binder 单笔事务硬上限 |
| **800 KB** | `Binder.java` (`checkParcel`) | Java 侧 `BinderProxy.transact()` 与 `execTransactInternal()` 打印 `Unreasonably large binder (reply) buffer`（当 `CHECK_PARCEL_SIZE` 开启） |
| **1016 KB**（4 KB 页） | `ProcessState.cpp` (`BINDER_VM_SIZE`) | 单进程**全部在途同步 + 异步事务总和**硬上限（16 KB 页下为 992 KB） |

### 7.2 典型故障深度排查路径

#### 场景 A：异步缓冲区满（`-28 ENOSPC` / `spamming oneway?`），但服务端进程未崩溃

**典型日志**：内核 `dmesg` 出现 `binder_alloc: <server_pid>: pid <client_pid> spamming oneway?` 或 `binder_alloc_buf size ... failed, no async space left`，客户端伴随 `Binder transaction failure ... error: -28 (No space left on device)`。

**三维度定位逻辑**：
1. **排查线程池饥饿（Starvation）**：检索服务端日志是否出现 `binder thread pool (N threads) starved for ... ms`，并抓取服务端堆栈（`debuggerd -b <pid>` / ANR trace），确认所有 `binder:<pid>_*` 线程是否都在阻塞等待下游同步 IPC 或重型锁。
2. **排查内部锁竞争（Lock Contention）**：若目标线程已领到 `BR_TRANSACTION` 但卡在业务大锁（如 `WindowManagerGlobalLock`、`ActivityManagerService` 全局锁），导致事务无法完成并返回 `BC_FREE_BUFFER`，接收缓冲区将只进不出。
3. **排查单节点异步串行积压**：结合本文第四章的两级队列机制，即使服务端仍有空闲 Binder 线程，只要发往**同一个 `binder_node`** 的某条异步回调执行缓慢，后续发往该节点的所有异步事务都会滞留在 `node->async_todo` 中持续占用 `free_async_space`，最终压垮整个进程的 508 KB 异步配额。

**治理原则**：拆分大包改用 `SharedMemory` / `Ashmem` / `ParcelFileDescriptor` 传递；客户端对高频状态通知做节流合批（或对冻结感知场景启用 `TF_UPDATE_TXN`）；服务端严禁在 Binder 线程直接持大锁做耗时 I/O，必要时转投异步 `HandlerThread` 尽早完成事务释放缓冲。

#### 场景 B：目标进程明明存活，Java 侧却抛出 `DeadObjectException`

按以下优先级逐项核查：
1. 在客户端 logcat 检索 `Transaction failed because process frozen` 或 `Binder transaction failure`，确认是否属于 **`BR_FROZEN_REPLY`**（对端被 Freezer 冻结期间发起了同步调用）或 **`-28 ENOSPC`**（小包撞上已满缓冲区）；
2. 核查是否伴随 `avc: denied` SELinux 拒绝日志或目标进程 FD 表耗尽（`binder_apply_fd_fixups` 返回 `-ENOMEM` 导致驱动向发送方回复 `BR_FAILED_REPLY`）；
3. 核查目标进程是否在传输窗口内发生了极速崩溃重启（比对目标 PID 变化）。

#### 场景 C：常用现场诊断命令清单

```bash
# 1. 查看指定进程的内核态 Binder 线程、节点、引用、事务栈与缓冲分配（含空闲/已用大小）
adb shell cat /dev/binderfs/binder_logs/proc/<pid>

# 2. 查看内核全局失败事务历史记录（精准保留失败行号、返回命令与底层 errno）
adb shell cat /dev/binderfs/binder_logs/failed_transaction_log

# 3. 查看内核全局 Binder 统计信息（各 BC_*/BR_* 计数与对象存活量）
adb shell cat /dev/binderfs/binder_logs/stats

# 4. 查看 system_server Java 侧 Binder 调用频次、耗时与热点调用方
adb shell dumpsys binder_calls_stats

# 5. 查看当前所有活跃系统服务及所在 PID
adb shell dumpsys -l
adb shell service list

# 6. 排查 BinderProxy 泄漏（检查各 UID/进程持有的代理数量）
adb shell dumpsys activity processes | grep -i -E "proxy|binder"
```
