---
title: Android InputChannel 原理与生命周期详解
type: platform-mechanism
status: unreviewed
publish: true
description: 基于 AOSP android17-release 源码梳理 Android InputChannel 的双端分层架构、传输协议、FD 单所有权移交、正常事件分发与双事件背压恢复、三类事件标识符与 FINISHED/TIMELINE 独立性、输入 ANR 机制以及主动注销与三类异常断连入口。
date: '2025-09-29'
updated: '2026-12-28'
scope:
  software: AOSP Android 17（android17-release）；核心 socketpair 与 InputPublisher/InputConsumer 传输机制适用于 Android 11+，文中类成员、异常入口与延迟统计条件以 android17-release 静态源码核对为准
tags:
- Android
- InputChannel
- InputDispatcher
- InputTransport
- 输入事件
- ANR
url: /android-dev/windowmanager/inputchannel/
---

# Android InputChannel 原理与生命周期详解

`InputChannel` 是 Android 输入子系统连接 `system_server` 与应用进程窗口的跨进程输入传输通道。它在底层封装一对 UNIX 域套接字（UNIX Domain Socket），由 `InputDispatcher` 向应用进程单向或批量投递按键、触摸、焦点、拖拽等输入事件，并反向回传事件消费确认（Acknowledgement，ACK）与图形渲染送显时间戳（Timeline），同时支撑输入背压（backpressure）流控与应用程序无响应（Application Not Responding，ANR）检测。

本文依据 AOSP `android17-release` 源码进行静态代码核对（不代表实机实测数据），主要涉及 `frameworks/native/include/input/`、`frameworks/native/libs/input/`、`frameworks/native/services/inputflinger/dispatcher/`、`frameworks/base/core/java/android/view/`、`frameworks/base/core/jni/` 与 `frameworks/base/services/core/`。协议结构、所有权语义、异常入口及延迟上报条件均以该版本为准，与早期 Android 版本的显著差异在对应章节注明。

## 软件架构与跨进程通信模型

`InputChannel` 采用“控制面走 Binder、数据面走内核 `socketpair`、异步读写靠 `Looper`（底层 `epoll`）驱动”的三机制分层架构。窗口添加与移除时，应用进程通过 Binder 调用窗口管理服务（Window Manager Service，WMS）建立或注销通道，并将客户端文件描述符（File Descriptor，FD）连同共享令牌（token）移交至应用进程；通道建立后，所有高频输入事件、消费确认与图形延迟报文均直接经由内核套接字和双端 `epoll` 循环双向收发，不再经过 Binder 线程池。

![Android InputChannel 双端分层软件架构与三类通信机制](images/input-channel-architecture.svg)

| 组件 / 层级 | 所在进程 | 路径与核心职责 |
| --- | --- | --- |
| `WindowManagerService` / `WindowState` | `system_server`（Java） | `frameworks/base/services/core/java/com/android/server/wm/`。在 `addWindow()` 阶段打开输入通道，记录 `mInputChannelToken` 与 `mInputToWindowMap` 映射，将 `clientFd` 传回应用后立即释放本端副本；窗口销毁时调用 `disposeInputChannel()` 注销服务端连接 |
| `InputManagerService` / `NativeInputManager` | `system_server`（Java / JNI） | `frameworks/base/services/core/java/com/android/server/input/` 与对应 JNI。桥接 Java 层与 Native 层通道创建（`createInputChannel`）及移除（`removeInputChannel`）请求 |
| `InputDispatcher` / `ConnectionManager` | `system_server`（Native C++） | `frameworks/native/services/inputflinger/dispatcher/InputDispatcher.cpp`。管理全局连接表 `mConnectionsByToken`、焦点监控表 `mFocusInputMonitorsByDisplay`、`Connection` 双队列流控、`mAnrTracker` 超时监控、端到端延迟统计 `mLatencyTracker` 以及服务端 `mLooper` 的 `epoll` 监听 |
| `InputPublisher` | `system_server`（Native C++） | `frameworks/native/libs/input/InputTransport.cpp`。由 `Connection` 持有，成员 `mChannel` 为 `std::unique_ptr<InputChannel>`（编译期严格独占服务端通道），负责将分发事件打包为 `InputMessage` 写入套接字并回读客户端响应 |
| `ViewRootImpl` / `WindowInputEventReceiver` | 应用进程（Java，示例） | `frameworks/base/core/java/android/view/ViewRootImpl.java`。在 `setView()` 中接收跨进程传回的 `InputChannel`，构造 `WindowInputEventReceiver` 驱动视图树输入阶段（`InputStage`）处理，并向 `HardwareRenderer` 注册帧耗时观察器 |
| `InputEventReceiver` / `NativeInputEventReceiver` | 应用进程（Java / Native C++，示例） | `frameworks/base/core/java/android/view/InputEventReceiver.java` 与 `frameworks/base/core/jni/android_view_InputEventReceiver.cpp`。维护 Java 事件序号映射 `mSeqMap`，将 `clientFd` 注册至主线程 `MessageQueue` 关联的 `Looper`，通过基于互斥锁和条件变量的线程安全队列 `BlockingQueue<OutboundEvent> mOutboundQueue` 调度 `FINISHED` 与 `TIMELINE` 出站回写 |
| `InputConsumer` | 应用进程（Native C++，示例） | `frameworks/native/include/input/InputConsumer.h` 与 `InputConsumer.cpp`。成员 `mChannel` 类型为 `std::shared_ptr<InputChannel>`；在 `NativeInputEventReceiver` 运行时场景下作为唯一持有者读取 `InputMessage`，完成高频触摸事件批处理（batching）、重采样（resampling），记录读取时刻 `mConsumeTimes` 并沿 `mSeqChains` 回传完成信号 |
| `server / client : InputChannel` | 双端各自持有 | `frameworks/native/libs/input/InputTransport.cpp`。同一类在双端的对等实例，分别持有 `serverFd` 或 `clientFd` 以及共享的 `BBinder` token，封装非阻塞 `::send()` / `::recv()` 与报文边界校验 |
| `AF_UNIX SOCK_SEQPACKET` | Linux 内核 | `socketpair(AF_UNIX, SOCK_SEQPACKET, 0, sockets)` 创建的双向定界数据包通道，保留单条 `InputMessage` 报文边界，避免流式拆包与粘包；用户态通过 `setsockopt()` 向内核请求 32 KiB 的 `SO_SNDBUF` 与 `SO_RCVBUF` 缓冲配置 |

输入数据面不复用 Binder 的根本原因在于触摸采样与显示刷新的高频并发特征：触摸控制器常以 120–480 Hz 甚至更高频率上报原始采样点，而显示屏按 60–120+ Hz 的垂直同步（Vertical Synchronization，VSync）刷新率驱动应用消费批处理事件与渲染帧，单帧周期内常出现多条待投递的 `MotionEvent`。Binder 同步事务涉及线程池调度竞争与多轮 `Parcel` 编解码，尾延迟波动较大；非阻塞 `SOCK_SEQPACKET` 配合双端 `epoll` 循环可直接收发定界二进制结构体，并在对端滞后时自然触发套接字级背压。

## 核心数据结构与传输协议

### `InputChannel` 与单所有权移交语义

Native 层 `InputChannel` 定义在 `frameworks/native/include/input/InputTransport.h`，私有继承自 AIDL 生成结构 `android::os::InputChannelCore`（`frameworks/native/libs/input/android/os/InputChannelCore.aidl`），包含三个核心字段：

- `name`：调试用通道名称（通常为窗口名）。在 `android17-release` 的 `InputChannel::openInputChannelPair()` 中，服务端与客户端通道使用相同 `name`，不再拼接历史版本的 `" (server)"` / `" (client)"` 后缀。
- `fd`：`ParcelFileDescriptor` / `android::base::unique_fd`，析构时自动关闭底层套接字句柄。
- `token`：`sp<IBinder>`，由 `openInputChannelPair()` 创建的同一个 `BBinder` 对象，服务端与客户端共享该 token，`WMS` 与 `InputDispatcher` 均以其为键关联窗口与 `Connection`。

`InputChannel::openInputChannelPair()` 创建套接字对后，会以 `SOCKET_BUFFER_SIZE = 32 * 1024`（32 KiB）调用 `setsockopt()` 请求设置两端的 `SO_SNDBUF` 和 `SO_RCVBUF`，并在 `InputChannel::create()` 中通过 `fcntl(fd, F_SETFL, O_NONBLOCK)` 将两端设为非阻塞模式：

```cpp
// frameworks/native/libs/input/InputTransport.cpp
constexpr size_t SOCKET_BUFFER_SIZE = 32 * 1024;

status_t InputChannel::openInputChannelPair(const std::string& name,
                                            std::unique_ptr<InputChannel>& outServerChannel,
                                            std::unique_ptr<InputChannel>& outClientChannel) {
    int sockets[2];
    if (socketpair(AF_UNIX, SOCK_SEQPACKET, 0, sockets)) {
        // ...
    }
    int bufferSize = SOCKET_BUFFER_SIZE;
    setsockopt(sockets[0], SOL_SOCKET, SO_SNDBUF, &bufferSize, sizeof(bufferSize));
    setsockopt(sockets[0], SOL_SOCKET, SO_RCVBUF, &bufferSize, sizeof(bufferSize));
    setsockopt(sockets[1], SOL_SOCKET, SO_SNDBUF, &bufferSize, sizeof(bufferSize));
    setsockopt(sockets[1], SOL_SOCKET, SO_RCVBUF, &bufferSize, sizeof(bufferSize));

    sp<IBinder> token = sp<BBinder>::make();
    outServerChannel = InputChannel::create(name, android::base::unique_fd(sockets[0]), token);
    outClientChannel = InputChannel::create(name, android::base::unique_fd(sockets[1]), token);
    return OK;
}
```

依据 Linux `socket(7)` 与 `unix(7)` 规范，`setsockopt(SO_SNDBUF / SO_RCVBUF)` 传入的 32 KiB 仅为**用户态请求值**而非精确可用字节容量：Linux 内核会在内部将该数值翻倍以计入 `sk_buff` 等内核元数据开销，同时受 `net.core.rmem_max` / `net.core.wmem_max` 上限约束，且每个 `SOCK_SEQPACKET` 数据报本身携带额外内核记账开销。因此不能按 32 KiB 除以结构体字节数直接反推固定报文容量；AOSP 将请求值从默认量级收紧至 32 KiB，设计意图是在应用处理滞后时提供有限缓冲并及早通过 `WOULD_BLOCK` 触发背压，避免过度积压。

在 FD 生命周期管理上，AOSP 对常规窗口通道推行**单所有权移交（move semantics）**约束，同时在双端 C++ 类型约束上存在差异：

1. **服务端编译期独占**：`InputPublisher::mChannel` 类型为 `std::unique_ptr<InputChannel>`，在类型层面强制独占 `serverFd`。
2. **跨 Binder 写入即移交**：`android_view_InputChannel_nativeWriteToParcel()` 调用 `InputChannel::moveChannel(nativeInputChannel->releaseNativeChannel(), parcelableChannel)`，将原生对象所有权移入 `Parcel` 并使发送侧 `InputChannel` 失效；当 `PARCELABLE_WRITE_RETURN_VALUE` 置位时，`InputChannel.writeToParcel()` 进一步调用 `dispose()`。
3. **客户端运行时唯一持有与类型区分**：`NativeInputEventReceiver` 的 `nativeInit()` 通过 `android_view_InputChannel_extractInputChannel()` 抽走 Java `InputChannel` 内部的 `std::unique_ptr<InputChannel>` 并交给 `InputConsumer`。需区分**类型约束与实际持有关系**：`InputConsumer::mChannel` 的成员类型为 `std::shared_ptr<InputChannel>`（`InputConsumer.h:125`）且通过 `getChannel()` 允许共享访问，类型本身并不禁止共享；但在标准 `WindowInputEventReceiver` 运行路径中，外部不额外保留拷贝，因而运行时仍由该 `InputConsumer` 唯一持有 `clientFd`。
4. **避免长期保留 `dup()` / `copyTo()` 副本**：`InputChannel.java` 明确提示应尽量避免 `copyTo()` 与 `dup()`。若某个进程额外持有未关闭的 `clientFd` 副本，即便应用关闭了自身接收器或退出，内核仍判定客户端侧存在打开的 FD，从而不会向服务端 `serverFd` 递送 `EPOLLHUP`，延误服务端对断连的感知。

### `InputMessage` 协议格式与安全边界

套接字上传输的基本报文单元为 `InputMessage`（`frameworks/native/include/input/InputTransport.h`），由固定 8 字节头部 `Header { Type type; uint32_t seq; }` 与 8 字节对齐的联合体 `Body` 组成，确保 32 位与 64 位进程之间内存布局一致。

| 消息类型（`InputMessage::Type`） | 传输方向 | `seq` 用途 | 核心载荷与用途 |
| --- | --- | --- | --- |
| `KEY` | Server → Client | 非零分发序号 | 按键事件（`eventId`、`keyCode`、`scanCode`、`action`、`downTime`、`eventTime` 与 32 字节 HMAC 签名） |
| `MOTION` | Server → Client | 非零分发序号 | 触摸与指针事件（`eventId`、窗口变换矩阵、原始变换矩阵、按 `pointerCount` 变长截断的 `pointers[]` 与 `DOWN`/`UP` HMAC 签名） |
| `FOCUS` | Server → Client | 非零分发序号 | 窗口输入焦点变更（`eventId`、`hasFocus`） |
| `CAPTURE` | Server → Client | 非零分发序号 | 指针捕获状态变更（`eventId`、`pointerCaptureEnabled`） |
| `DRAG` | Server → Client | 非零分发序号 | 拖拽坐标与离开状态（`eventId`、`x`、`y`、`isExiting`） |
| `TOUCH_MODE` | Server → Client | 非零分发序号 | 显示屏触摸模式状态变更（`eventId`、`isInTouchMode`） |
| `FINISHED` | Client → Server | 对应事件 `seq` | 消费完成确认（`handled`、`consumeTime`） |
| `TIMELINE` | Client → Server | 固定为 `0` | 图形渲染延迟统计（`eventId`、`GPU_COMPLETED_TIME`、`PRESENT_TIME`） |

`InputChannel::sendMessage()` 在调用 `::send(getFd(), &cleanMsg, msgLength, MSG_DONTWAIT | MSG_NOSIGNAL)` 前，先执行 `msg->getSanitizedCopy(&cleanMsg)` 将目标结构体 `memset` 清零后再逐字段拷贝有效数据，避免结构体对齐填充位中的未初始化栈内存跨进程泄露。对于 `MOTION` 报文，`InputMessage::size()` 仅按实际 `pointerCount` 计算发送长度，避免每次发送完整的 `MAX_POINTERS` 数组。

### `Connection`、`ConnectionManager` 与出站队列

`InputChannel` 本身是无状态传输管道；服务端会话状态、双队列流控与 ANR 关联由 `Connection`（`frameworks/native/services/inputflinger/dispatcher/Connection.h`）承载，并由 `InputDispatcher::ConnectionManager` 统一维护：

```cpp
// frameworks/native/services/inputflinger/dispatcher/Connection.h
class Connection {
public:
    enum class Status {
        NORMAL,  // 正常工作
        BROKEN,  // 出现不可恢复的通信错误
        ZOMBIE,  // 已从分发器注销，等待剩余 shared_ptr 引用释放
    };

    Status status;
    bool isFocusMonitor;                                   // 是否为焦点输入监控通道
    InputPublisher inputPublisher;                         // 独占服务端 unique_ptr<InputChannel>
    InputState inputState;                                 // 跟踪按键/指针按下与抬起配对状态
    bool responsive = true;                                // 通道当前是否正常响应

    std::deque<std::unique_ptr<DispatchEntry>> outboundQueue; // 待写入套接字的事件队列
    std::deque<std::unique_ptr<DispatchEntry>> waitQueue;     // 已写入但尚未收到 FINISHED 的事件队列
};
```

与早期 Android 版本相比，`android17-release` 在服务端与客户端数据结构上有三处关键实现特征：

- `Connection` 不再继承 `RefBase`，改为由 `std::shared_ptr<Connection>` 管理生命周期，也不再单独保留 `inputChannel` 成员，而是由 `inputPublisher` 独占服务端 `InputChannel`；
- 连接映射表 `mConnectionsByToken`、焦点监控表 `mFocusInputMonitorsByDisplay` 与 `mLooper` 的 FD 注册/注销操作均内聚至 `InputDispatcher::ConnectionManager`（受 `InputDispatcher::mLock` 保护）；
- 应用侧 `NativeInputEventReceiver::mOutboundQueue` 使用 `BlockingQueue<OutboundEvent>`（`frameworks/native/include/input/BlockingQueue.h`），底层为受 `std::mutex mLock` 与 `std::condition_variable mHasElements` 保护的线程安全链表 FIFO 队列，而非无锁队列；主线程与 `RenderThread` 均通过 `emplace()` 入队，主线程在 `processOutboundEvents()` 中通过 `popWithTimeout(0ms)` 非阻塞出队发送。

## 完整生命周期

### 创建与 FD 单所有权移交

应用窗口的 `InputChannel` 伴随 `ViewRootImpl.setView()` 向 `WMS` 添加窗口的过程创建，核心调用链为：

```text
ViewRootImpl.setView()
  -> IWindowSession.addToDisplayAsUser(..., outInputChannel, ...)
    -> Session.addToDisplayAsUser(...)
      -> WindowManagerService.addWindow(...)
        -> WindowState.openInputChannel()
          -> InputManagerService.createInputChannel(name)
            -> [JNI] NativeInputManager::createInputChannel(name)
              -> InputDispatcher::createInputChannel(name)
```

![应用窗口创建 InputChannel 与注册时序（Android 17）](images/input-channel-creation.svg)

在 `system_server` 的 Java 层，`WindowState.openInputChannel()` 创建通道并建立 `mInputChannelToken` 到 `WindowState` 的索引映射；`WindowManagerService.addWindow()` 将客户端通道复制到 Binder 出参 `outInputChannel` 后**立即销毁临时对象 `channel`**，不在 `WindowState` 中长期保留 `InputChannel` 副本：

```java
// frameworks/base/services/core/java/com/android/server/wm/WindowState.java
InputChannel openInputChannel() {
    if (mInputChannelToken != null) {
        throw new IllegalStateException("Window already has an input channel token.");
    }
    String name = getName();
    final InputChannel channel = mWmService.mInputManager.createInputChannel(name);
    mInputChannelToken = channel.getToken();
    mInputWindowHandle.setToken(mInputChannelToken);
    mWmService.mInputToWindowMap.put(mInputChannelToken, this);
    return channel;
}

// frameworks/base/services/core/java/com/android/server/wm/WindowManagerService.java
final boolean openInputChannels = (outInputChannel != null
        && (attrs.inputFeatures & INPUT_FEATURE_NO_INPUT_CHANNEL) == 0);
if (openInputChannels) {
    final InputChannel channel = win.openInputChannel();
    channel.copyTo(outInputChannel);
    channel.dispose();
}
```

Native 层 `InputDispatcher::createInputChannel()` 在锁外调用 `openInputChannelPair()` 创建套接字对，随后在 `mLock` 保护下委托 `mConnectionManager.createConnection()` 接管 `serverChannel`、登记 `mConnectionsByToken` 并向 `mLooper` 注册 `ALOOPER_EVENT_INPUT` 监听，最后唤醒 `mLooper` 并返回 `clientChannel`：

```cpp
// frameworks/native/services/inputflinger/dispatcher/InputDispatcher.cpp
Result<std::unique_ptr<InputChannel>> InputDispatcher::createInputChannel(const std::string& name) {
    std::unique_ptr<InputChannel> serverChannel;
    std::unique_ptr<InputChannel> clientChannel;
    status_t result = InputChannel::openInputChannelPair(name, serverChannel, clientChannel);
    if (result) {
        return base::Error(result) << "Failed to open input channel pair with name " << name;
    }

    {
        std::scoped_lock _l(mLock);
        const sp<IBinder>& token = serverChannel->getConnectionToken();
        std::function<int(int events)> callback = std::bind(&InputDispatcher::handleReceiveCallback,
                                                            this, std::placeholders::_1, token);
        mConnectionManager.createConnection(std::move(serverChannel), mIdGenerator, callback);
    }

    mLooper->wake();
    return clientChannel;
}
```

整个创建过程中，`serverFd` 留驻服务端、`clientFd` 跨进程移交并逐级释放中间副本，两条 FD 生命周期清晰分流：

![InputChannel 创建阶段双端 FD 所有权分裂与跨进程移交（Android 17）](images/input-channel-fd-ownership.svg)

`WMS.addWindow()` 中的 `channel.copyTo(outInputChannel)` 内部通过 `nativeDup()`（`::dup(fd)`）复制出参句柄，紧随其后的 `channel.dispose()` 立即关闭临时原副本；Binder 事务返回时，`outInputChannel.writeToParcel()`（置位 `PARCELABLE_WRITE_RETURN_VALUE`）执行 `InputChannel::moveChannel()` 与 `dispose()`，将 `clientFd` 移入内核 Binder 事务并清空服务端句柄，确保 `system_server` 不残留任何 `clientFd` 副本。应用进程在 `ViewRootImpl.setView()` 经 `readFromParcel()` 取得 `inputChannel` 后构造 `WindowInputEventReceiver`：`InputEventReceiver` 构造函数调用 `nativeInit()`，经 `android_view_InputChannel_extractInputChannel()` 抽走原生对象交由 `InputConsumer` 持有，随后将 `clientFd` 注册到主线程 `MessageQueue` 的 `Looper`（监听 `ALOOPER_EVENT_INPUT`），并向 `HardwareRenderer` 注册 `InputFrameMetricsObserver`。通道建连完毕后，`system_server` 仅由 `Connection::inputPublisher` 持有 `serverFd`，应用进程运行时仅由 `NativeInputEventReceiver::mInputConsumer` 持有 `clientFd`，`WindowState` 仅保留轻量级 `mInputChannelToken`。

### 正常事件分发与 `FINISHED` 确认

通道建立后，正常路径下的输入事件分发与完成确认在服务端 `InputDispatcher`、内核 `socketpair`、应用侧 `InputConsumer` / `NativeInputEventReceiver` 与 `ViewRootImpl` 之间形成闭环：

![InputChannel 正常事件分发与 FINISHED 确认时序（Android 17）](images/input-channel-dispatch.svg)

1. **服务端发布并登记等待状态**：`InputDispatcher::startDispatchCycleLocked()` 从 `connection->outboundQueue` 队首取出 `DispatchEntry`，记录 `deliveryTime = currentTime` 与 `timeoutTime = currentTime + getDispatchingTimeoutLocked(connection)`，调用 `InputPublisher::publishKeyEvent()`、`publishMotionEvent()`、`publishFocusEvent()` 等写入 `serverFd`（`KEY` 与 `MOTION` 的 `DOWN`/`UP` 事件附加 32 字节 HMAC 签名；开启校验时 `InputPublisher` 通过 `mInputVerifier` 检查事件流一致性）。返回 `OK` 后，将条目从 `outboundQueue` 移入 `waitQueue`；若 `connection->responsive` 为真，则调用 `mAnrTracker.insert(timeoutTime, connection->getToken())`。
2. **客户端读取、批处理与同步/延后处理**：`clientFd` 可读时，应用主线程 `Looper` 触发 `NativeInputEventReceiver::handleEvent()`，循环调用 `InputConsumer::consume()` 经 `::recv(MSG_DONTWAIT)` 读取 `InputMessage`。读出消息的瞬间，`InputConsumer` 立即以 `systemTime(SYSTEM_TIME_MONOTONIC)` 记录 `mConsumeTimes[seq]`。连续高频 `MotionEvent`（如 `ACTION_MOVE`）可暂存在 `Batch` 中并记录批内序号链 `mSeqChains`；若 `consumeBatches` 为 `false`，回调 Java 层 `onBatchedInputEventPending()` 调度至下一次 VSync 的 `ConsumeBatchedInputCallback` 消费与重采样（开启无缓冲分发时立即消费）。
   - **`KEY` / `MOTION` 事件**：经 JNI 回调 `InputEventReceiver.dispatchInputEvent(seq, event)`，先在 `mSeqMap` 中建立 `event.getSequenceNumber() -> seq` 映射，再调用 `ViewRootImpl.processRawInputEvent(event)`。`processRawInputEvent()` 默认以 `processImmediately = true` 调用 `enqueueInputEvent()`，在当前调用栈同步进入 `doProcessInputEvents()` 与 `InputStage` 责任链执行；仅当事件命中 `AsyncInputStage`（如 `ImeInputStage` 调用 `defer()`）或外部以 `processImmediately = false` 投递 `MSG_PROCESS_INPUT_EVENTS` 时，才会延后至后续消息循环再调用 `finishInputEvent(event, handled)`。
   - **`FOCUS` / `CAPTURE` / `DRAG` / `TOUCH_MODE` 事件**：在 `NativeInputEventReceiver::consumeEvents()` 中回调 `onFocusEvent()` / `onDragEvent()` 等方法后，立即同步调用 `finishInputEvent(seq, /*handled=*/true)`。
3. **客户端出站确认与写背压处理**：`finishInputEvent()` 将 `Finish{seq, handled}` 经 `emplace()` 投入 `mOutboundQueue`，由 `processOutboundEvents()` 调用 `InputConsumer::sendFinishedSignal()` 回写 `FINISHED`（若为批处理合并事件，先沿 `mSeqChains` 逐条补发前置 `seq` 的 `FINISHED`）。若此时 `clientFd` 发送缓冲满返回 `WOULD_BLOCK`，`InputConsumer::sendFinishedSignal()` 会重建尚未发出的 `mSeqChains` 前缀并保留对应 `mConsumeTimes[seq]`（仅在 `sendMessage() == OK` 时才 `popConsumeTime(seq)`），随后 `NativeInputEventReceiver` 调用 `mOutboundQueue.emplace(*outbound)` 将该条目重新追加回队列尾部，并把主线程 `Looper` 的监听掩码切换为 `ALOOPER_EVENT_INPUT | ALOOPER_EVENT_OUTPUT`，待套接字可写时自动补发，队列清空后恢复为仅监听 `ALOOPER_EVENT_INPUT`。
4. **服务端回收与触发下一轮分发**：`serverFd` 收到客户端报文后，`InputDispatcher` 的 `mLooper` 唤醒 `handleReceiveCallback()`，在 `mLock` 内循环调用 `connection->inputPublisher.receiveConsumerResponse()` 读取 `std::variant<Finished, Timeline>` 直至返回 `WOULD_BLOCK`。收到 `Finished` 后，经 `finishDispatchCycleLocked()` 投递并在回调内执行 `doDispatchCycleFinishedCommand()`：先在 `waitQueue` 中按 `seq` 查找匹配条目，记录慢处理日志、在满足条件时调用 `mLatencyTracker.trackFinishedEvent()` 及按键 fallback 逻辑；再从 `waitQueue` 摘除该条目，并按 `(dispatchEntry->timeoutTime, connectionToken)` 调用 `mAnrTracker.erase()` 移除超时记录；若连接此前处于无响应状态则重新评估 `responsive` 标志；最后调用 `startDispatchCycleLocked(now(), connection)` 驱动下一轮分发。

### 队列背压与恢复机制

当应用主线程消费滞后导致套接字内核缓冲区写满时，`InputPublisher::publish*()` 返回 `WOULD_BLOCK`。此时**发送失败的报文并未进入内核套接字，也不会被应用接收**。背压与恢复过程必须通过两个独立事件序号（记为 `seq A` 与 `seq B`）区分“内核缓冲释放”与“服务端重试触发”两个独立机制：

![双事件序号（seq A / B）队列背压、恢复与空队列中止时序（Android 17）](images/input-channel-backpressure.svg)

| 顺序 | 发生事件 | 服务端队列与状态变化 | 关键机制说明 |
| --- | --- | --- | --- |
| 1 | 服务端成功发布事件 `A` | `A` 从 `outboundQueue` 移入 `waitQueue`，`mAnrTracker` 登记 `(timeoutTime_A, token)` | `::send()` 返回 `OK`，`A` 进入内核套接字等待应用读取 |
| 2 | 服务端发布事件 `B` 返回 `WOULD_BLOCK` | `waitQueue` 非空：`B` **保留在 `outboundQueue`**，`startDispatchCycleLocked()` 直接返回暂停发送 | `B` 未进入内核缓冲，不登记 `mAnrTracker`；服务端不注册 `EPOLLOUT` |
| 3 | 应用调用 `::recv()` 读取事件 `A` | 服务端队列不变 | **内核释放套接字缓冲空间**，但仅凭缓冲腾空不会唤醒 `InputDispatcher` 重试发送 `B` |
| 4 | 应用消费完 `A` 并回传 `FINISHED(A)` | `doDispatchCycleFinishedCommand()` 按 `seq A` 移出 `waitQueue`，按 `(timeoutTime_A, token)` 移出 `mAnrTracker` | `serverFd` 触发 `ALOOPER_EVENT_INPUT` 唤醒服务端 |
| 5 | 服务端重新尝试发送事件 `B` | `doDispatchCycleFinishedCommand()` 末尾调用 `startDispatchCycleLocked(now(), connection)`，`B` 发送成功并移入 `waitQueue` | **由收到 `FINISHED` 驱动重新分发**，而非由套接字可写事件驱动 |
| 6 | 应用读取、消费并回传 `FINISHED(B)` | 服务端回收 `B`，清空等待记录 | 完成本轮背压恢复 |

在 `startDispatchCycleLocked()` 中还存在一条独立的异常中止分支（`InputDispatcher.cpp:3996`）：当 `publish*()` 返回 `WOULD_BLOCK` 且 `connection->waitQueue.empty()` 为真时，说明当前没有任何在途事件等待确认、套接字理应为空，却依然无法写入，属于不可预期的管道异常，服务端直接记录错误日志并调用 `abortBrokenDispatchCycleLocked(connection, /*notify=*/true)` 中止分发、将连接置为 `BROKEN` 并通知策略层。

### 三类事件标识符与 `FINISHED` / `TIMELINE` 的独立性

跨进程分发、触摸批处理与图形延迟统计涉及三类作用域不同的事件标识符，工程排障时不能混用：

| 标识符 | 作用域与生成方式 | 核心用途 |
| --- | --- | --- |
| `InputEvent.id`（`getId()`） | 事件级；由 `IdGenerator` 通过 CSPRNG 生成并随事件跨进程透传（修改副本时变更） | 关联日志、Perfetto 追踪及端到端图形延迟统计（`FINISHED` 与 `TIMELINE` 在 `mLatencyTracker` 中的公共键） |
| `InputMessage.header.seq` | 单次分发传输级；由 `InputDispatcher` 为每条待发 `DispatchEntry` 分配的非零序号（`TIMELINE` 固定为 `0`） | 匹配 `waitQueue` 记录、`mConsumeTimes`、`mSeqChains` 与 `FINISHED` 确认报文 |
| `InputEvent.getSequenceNumber()`（`mSeq`） | 进程内 Java 对象级；`InputEvent` 实例创建或回收复用时递增，不随 `Parcel` 跨进程保留 | 作为 `InputEventReceiver.mSeqMap` 的键，在 `finishInputEvent(event, handled)` 时反查对应的底层传输 `seq` |

在高频触摸批处理场景下，`InputConsumer` 会将多个连续 `MOTION` 报文（例如 `seq 101`、`102`、`103`）合并为一个 Java `MotionEvent` 对象交付给视图树，同时在 `mSeqChains` 中串联 `103 -> 102 -> 101`。Java 层 `mSeqMap` 仅记录该对象 `mSeq` 与末位传输序号 `103` 的映射；视图树调用 `finishInputEvent()` 时，`InputConsumer::sendFinishedSignal(103, handled)` 会先逆向展开 `mSeqChains`，按原始顺序逐条发送 `FINISHED(101)`、`FINISHED(102)`，最后发送 `FINISHED(103)`，确保服务端 `waitQueue` 中的每条 `DispatchEntry` 均得到独立确认。与此同时，该事件触发的图形渲染送显延迟按 `InputEvent.id` 走独立路径上报：

![三类事件标识符、批处理序号链与图形送显延迟关联](images/input-channel-id-and-timeline.svg)

`FINISHED` 与 `TIMELINE` 虽然共用同一个 `socketpair` 与客户端 `mOutboundQueue`，但两者在职责、触发条件与服务端语义上完全独立，不能将每次输入确认视为必然伴随图形送显：

| 对比项 | `FINISHED` | `TIMELINE` |
| --- | --- | --- |
| 核心目的 | 确认输入事件处理完成，维持分发流控与 ANR 回收 | 补齐硬件输入到屏幕呈现（Present）的图形渲染延迟 |
| 关联标识 | `InputMessage.header.seq`（非零） | `InputEvent.id`（报文头部 `seq = 0`） |
| 是否影响 `waitQueue` | 是（按 `seq` 匹配并移除） | 否 |
| 是否参与 `mAnrTracker` 超时回收 | 是（按 `(timeoutTime, token)` 移除） | 否 |
| 是否要求有效图形帧 | 否 | 是（需产生有效 `DisplayPresentTime` 且 `gpuCompletedTime < presentTime`） |
| 是否每个输入事件都有 | 正常分发的每个输入事件均需确认（批处理展开逐条确认） | 仅硬件输入（`IdGenerator::Source::INPUT_READER`）触发成帧且连接满足指标上报条件时上报 |

其中两项时间语义在性能分析中尤为关键：

- **`consumeTime` 的采样时机**：`InputConsumer::consume()` 在调用 `mChannel->receiveMessage()` 刚从套接字读出报文时，即写入 `mConsumeTimes.emplace(mMsg.header.seq, systemTime(SYSTEM_TIME_MONOTONIC))`（`InputConsumer.cpp:256`）。因此 `FINISHED` 携带的 `consumeTime` 记录的是**客户端从套接字读取事件的时刻**，而非视图树处理结束时刻；服务端在 `doDispatchCycleFinishedCommand()` 中收到的 `finishTime` 才对应应用完成处理并回传确认的末端时间。
- **`TIMELINE` 的过滤条件**：渲染线程（`RenderThread`）回调 `InputFrameMetricsObserver::notify()`（`android_view_InputEventReceiver.cpp:699`）时，仅当 `inputEventId != INVALID_INPUT_EVENT_ID`、事件源自硬件采集（`IdGenerator::getSource(inputEventId) == INPUT_READER`）、`presentTime > 0` 且 `gpuCompletedTime < presentTime` 时，才调用 `enqueueTimeline()` 推入 `mOutboundQueue` 并通知主线程 Looper 发送 `TIMELINE`；服务端仅在 `shouldReportMetricsForConnection(*connection)` 为真（非焦点监控通道且 `responsive == true`）时将其提交给 `mLatencyTracker.trackGraphicsLatency()`。

### 连接状态迁移、主动注销与三类异常断连

`Connection::Status` 包含 `NORMAL`、`BROKEN` 与 `ZOMBIE` 三种状态。服务端对连接状态的迁移与 `mConnectionsByToken` 映射表的删除顺序，直接决定了故障现场的可观测性：

![InputDispatcher Connection 状态迁移与映射表可见性（Android 17）](images/input-channel-connection-state.svg)

`InputChannel` 销毁包含“正常窗口移除”与“三类服务端异常断连入口”。不同入口的通知条件、状态停驻点与清理行为各不相同：

![InputChannel 主动注销与三类异常断连时序（Android 17）](images/input-channel-teardown.svg)

#### 路径 A：正常窗口移除（先 Server 后 Client）

在 `ViewRootImpl.doDie()` 中，应用先同步调用 `mWindowSession.remove(mWindow.asBinder())`，待返回后再执行 `mInputEventReceiver.dispose()`：

1. **先注销服务端连接**：`Session.remove()` 经 `WMS.removeClientToken()` → `WindowState.removeIfPossible()`（或 `removeImmediately()`）→ `WindowState.disposeInputChannel()`，调用 `InputManagerService.removeInputChannel(mInputChannelToken)`，并清理 `mKeyInterceptionInfoForToken`、`mInputToWindowMap` 与 `mInputWindowHandle` 的 token。
2. **服务端在同一把 `mLock` 内完成清理与状态迁移**：`InputDispatcher::removeInputChannel()` 获取 `mLock` 后调用 `removeInputChannelLocked(connection, /*notify=*/false)`：
   - 调用 `abortBrokenDispatchCycleLocked(connection, /*notify=*/false)` 清空 `outboundQueue` 与 `waitQueue`（将 `NORMAL` 暂置为 `BROKEN`，但因 `notify = false`，不输出断连告警也不投递策略回调）；
   - 调用 `mAnrTracker.eraseToken(token)` 清理该连接全部未超时记录；
   - 调用 `mConnectionManager.removeConnection(connection)`，**先执行 `mConnectionsByToken.erase(token)`（及监控表移除）与 `mLooper->removeFd(serverFd)`，最后才将 `connection->status` 置为 `ZOMBIE`**；
   - 释放 `mLock` 后调用 `mLooper->wake()` 刷新同步状态。当队列命令与栈上局部变量不再持有 `std::shared_ptr<Connection>` 时，`Connection` 与 `InputPublisher` 析构，`unique_fd` 关闭 `serverFd`。
3. **后关闭客户端接收器**：`remove()` 返回后，`ViewRootImpl` 调用 `mInputEventReceiver.dispose()`。`WindowInputEventReceiver` 注销 `HardwareRenderer` 观察器；`NativeInputEventReceiver::dispose()` 尝试刷出 `mOutboundQueue` 中的残余响应，移除主线程 `Looper` 监听，并执行 `mInputConsumer.reset()` 关闭唯一的 `clientFd`。

采用“先注销服务端、再关闭客户端”的顺序旨在避免客户端关闭套接字时服务端仍在监听 `serverFd`。但客户端提前关闭 `clientFd` 并不会必然产生异常告警或断连回调，实际结果取决于触发的异常入口、窗口句柄是否仍存在于 `mWindowInfos`、连接是否为焦点监控通道、当前状态是否仍为 `NORMAL` 以及与 `WMS` 注销的竞态时序。

#### 路径 B：三类异常断连入口

在 `android17-release` 的 `InputDispatcher.cpp`（`#3996` 与 `#4137`）中，异常断连存在三条相互独立的入口，各自的告警判定条件与清理行为如下：

| 异常入口 | 代码位置 | 告警与 `notifyInputChannelBroken` 触发条件 | 清理与状态迁移行为 |
| --- | --- | --- | --- |
| `EPOLLHUP` / `EPOLLERR` | `handleReceiveCallback()` | `notify = !connection->isFocusMonitor && (mWindowInfos.findWindowHandle(token) != nullptr)` | 立即调用 `removeInputChannelLocked(connection, notify)`：清空双队列与 `mAnrTracker`，移出映射表与 `mLooper` 后置为 `ZOMBIE`，回调返回 `0`（`REMOVE_CALLBACK`） |
| `receiveConsumerResponse()` 读取失败（非 `WOULD_BLOCK` 错误，或可读唤醒却未读到任何报文即返回 `WOULD_BLOCK`） | `handleReceiveCallback()` | `notify = (status != DEAD_OBJECT) || !connection->isFocusMonitor`（不检查窗口句柄是否仍存在；仅 `gotOne == true && status == WOULD_BLOCK` 正常返回 `1`） | 立即调用 `removeInputChannelLocked(connection, notify)`，移除连接并置为 `ZOMBIE`，回调返回 `0` |
| `publish*()` 发送失败（非 `WOULD_BLOCK` 错误，或 `WOULD_BLOCK` 且 `waitQueue` 为空） | `startDispatchCycleLocked()` | 传入 `notify = true`；仅当原状态为 `NORMAL` 时打印 `Channel is unrecoverably broken` 并投递 `mPolicy.notifyInputChannelBroken(token)` | 调用 `abortBrokenDispatchCycleLocked(connection, true)` 清空双队列并置为 `BROKEN`，**此时连接仍留在 `mConnectionsByToken`**；后续由 `WMS` 注销或 `handleReceiveCallback()` 捕获挂断后完成移除与 `ZOMBIE` 迁移 |

## `InputChannel` 与输入 ANR 机制

输入通道流控与 ANR 检测通过 `outboundQueue`、`waitQueue` 和 `mAnrTracker` 三者协同工作：

1. **`outboundQueue` 与 `waitQueue` 的超时边界**：刚路由到目标连接但尚未写入套接字的事件位于 `outboundQueue`，尚未开始计时；仅当 `startDispatchCycleLocked()` 成功写入套接字并将 `DispatchEntry` 移入 `waitQueue` 后，该事件才进入 ANR 监控范围。
2. **`deliveryTime` 与 `timeoutTime` 的计算**：在 `startDispatchCycleLocked()` 取出 `DispatchEntry` 时，设定 `deliveryTime = currentTime` 与 `timeoutTime = currentTime + getDispatchingTimeoutLocked(connection)`。普通窗口的超时时长取自 `WindowInfoHandle::getDispatchingTimeout()`，默认基准为 `UNMULTIPLIED_DEFAULT_DISPATCHING_TIMEOUT_MILLIS * HwTimeoutMultiplier()`（5000 ms 乘以硬件超时倍率）；焦点监控通道使用 `mMonitorDispatchingTimeout`。
3. **`mAnrTracker` 的插入、检查与移除**：`AnrTracker` 内部维护有序多重集合 `std::multiset<std::pair<nsecs_t, sp<IBinder>>> mAnrTimeouts`（不存储 `seq`，允许同一连接同时间戳并存多条记录）：
   - **插入**：发送成功且 `connection->responsive == true` 时，调用 `mAnrTracker.insert(timeoutTime, token)`；
   - **检查与触发**：`InputDispatcher` 主循环在 `processAnrsLocked()` 中将唤醒时间与 `mAnrTracker.firstTimeout()` 取小；一旦 `currentTime >= nextAnrCheck`，取出对应 `connection`，将 `connection->responsive` 置为 `false`，调用 `mAnrTracker.eraseToken(token)` 停止重复唤醒，再调用 `onAnrLocked(connection)` 以 `waitQueue.front()` 作为超时代表条目上报 ANR。连接处于 `responsive == false` 期间，`InputDispatcher` 不再向 `mAnrTracker` 插入新超时项，停止向该窗口派发新的触摸事件流、跳过无响应的焦点监控通道，并在 `shouldReportMetricsForConnection()` 中暂停其延迟指标上报；
   - **移除与恢复**：收到 `FINISHED` 时，`doDispatchCycleFinishedCommand()` 先按 `seq` 定位 `DispatchEntry`，再按 `(dispatchEntry->timeoutTime, connectionToken)` 调用 `mAnrTracker.erase()`；若此时 `connection->responsive` 为 `false`，则通过 `isConnectionResponsive(*connection)` 检查 `waitQueue` 中是否已无 `timeoutTime < currentTime` 的滞留条目，恢复后置 `responsive = true` 并经 `processConnectionResponsiveLocked()` → `sendWindowResponsiveCommandLocked()` 通知策略层。

在工程排障中，应区分三类导致 `WaitQueue` 滞留的瓶颈以及两类本质不同的输入 ANR：

| 故障 / ANR 类型 | 核心表现与队列特征 | 根因定位方向 |
| --- | --- | --- |
| 应用主线程阻塞 | `WaitQueue` 积压且队首停留时间持续增长；客户端未读取 `clientFd` 或视图树未调用 `finishInputEvent()` | 抓取应用主线程堆栈（`Binder` 阻塞、锁竞争、长耗时布局/绘制、死循环） |
| 客户端回写阻塞 | 应用已执行 `finishInputEvent()`，但 `NativeInputEventReceiver::mOutboundQueue` 非空且监听掩码切至 `INPUT \| OUTPUT` | 服务端未及时读出 `serverFd` 导致反向套接字缓冲满，或出站队列被海量延迟报文拥塞 |
| 服务端回收延迟 | 客户端已完成 `::send(FINISHED)`，但 `InputDispatcher` 未及时执行 `handleReceiveCallback()` / `doDispatchCycleFinishedCommand()` | 检查 `InputDispatcher` 线程是否受 `mLock` 竞争、调度饥饿或策略回调阻塞 |
| **通道 ANR**（`onAnrLocked(connection)`） | 依赖 `mAnrTracker`，发生在事件已写入具体 `InputChannel` 进入 `waitQueue` 后超过 `timeoutTime` 未收到 `FINISHED` | 聚焦对应目标窗口的 `InputChannel` 与应用主线程消费链路 |
| **无焦点窗口 ANR**（`processNoFocusedWindowAnrLocked()`） | 依赖 `mNoFocusedWindowAnrState`，发生在存在聚焦应用但显示屏长时间没有可接收焦点输入的窗口（事件尚未投递至任何 `InputChannel`） | 聚焦 `WMS` 窗口添加、焦点仲裁、`SurfaceFlinger` 焦点同步及应用首窗创建 |

## 特殊通道与工程设计考量

### 监控通道与嵌入式窗口通道

除常规应用窗口通过 `WMS.addWindow()` 建立的通道外，Android 在同一套 `InputChannel` 基础设施之上提供三类扩展形态：

| 通道类型 | 创建入口 | 服务端归属与特性 |
| --- | --- | --- |
| 焦点输入监控通道（Focus Input Monitor） | `InputDispatcher::createFocusInputMonitor()` | 注册在 `ConnectionManager::mFocusInputMonitorsByDisplay`，`Connection::isFocusMonitor = true`，接收对应显示屏焦点窗口的非指针事件副本；不依赖显式注销，对端关闭引发 `EPOLLHUP` 或读取返回 `DEAD_OBJECT` 时静默清理且不触发断连告警 |
| 手势监控通道（Gesture Monitor） | `InputManagerService.monitorGestureInput()` | 底层复用普通 `createInputChannel()` 并配合 `GestureMonitorSpyWindow`（`SPY` 窗口）接收指针事件；服务端通过 `monitorToken.linkToDeath()` 在监控客户端死亡时主动调用 `removeSpyWindowGestureMonitor()` 注销通道 |
| 嵌入式窗口通道（Embedded Window） | `IWindowSession.grantInputChannel()`（参数封装为 `WindowInputChannelParams`） | 由 `EmbeddedWindowController.EmbeddedWindow.openInputChannel()` 创建并绑定宿主窗口的 `InputTransferToken`，供 `SurfaceControlViewHost` 等跨进程嵌入视图独立接收输入事件 |

### `InputDispatcher::mLock` 的锁竞争边界

`createInputChannel()`、`removeInputChannel()`、`handleReceiveCallback()`、窗口拓扑同步以及主分发循环均需要获取 `InputDispatcher::mLock`。虽然 `socketpair` 创建在锁外执行，但将连接登记进 `ConnectionManager` / `mLooper` 与注销清理过程都在锁内完成。短时间内高频批量创建、销毁悬浮窗或子窗口会加剧 `mLock` 竞争，拉长 `InputDispatcher` 线程单次分发与 `FINISHED` 回收延迟。

### 观测与排障手段

定位输入无响应、事件积压或通道断连问题时，可结合系统转储与 `InputTransport` 调试日志核对双端状态：

- **查看服务端连接、队列与 ANR 状态**：

  ```shell
  adb shell dumpsys input
  ```

  在 `Input Dispatcher State` 中重点检查 `Connections` 列表的 `status`、`responsive`、`OutboundQueue` 与 `WaitQueue` 长度及队首等待时长，以及 `InputState`。由于 `ConnectionManager::dump()` 遍历 `mConnectionsByToken`，而 `ConnectionManager::removeConnection()` 会**先从 `mConnectionsByToken` 擦除连接再将其状态置为 `ZOMBIE`**，常规 `dumpsys input` 输出中只能观察到 `NORMAL` 或因 `publish*()` 失败滞留在表中的 `BROKEN` 连接，通常看不到 `ZOMBIE`。若 `WaitQueue` 长期非空且 `responsive=false`，说明目标连接已触发或正面临通道 ANR。

- **开启传输层细粒度日志**（`InputTransport.cpp` 定义的日志标签；`Messages` 与 `Lifecycle` 需重启对应进程生效，`Publisher` 在 `userdebug` 等可调试构建下即时生效）：

  ```shell
  adb shell setprop log.tag.InputTransportLifecycle DEBUG
  adb shell setprop log.tag.InputTransportPublisher DEBUG
  adb shell setprop log.tag.InputTransportMessages DEBUG
  ```

- **关联机制阅读**：关于 `InputReader` 采集、命中测试（hit-testing）与 `SPY` 窗口分发，参见 [Android InputFlinger 输入采集与事件分发](inputflinger.md)；关于悬浮窗焦点仲裁经 `SurfaceFlinger` 到 `InputDispatcher` 的跨进程下发及输入法连接断开，参见 [Android 悬浮窗抢占焦点与输入法连接断开](android-window-focus-and-ime-disconnect.md)。

## 参考资料

- AOSP `android17-release`：`frameworks/native/include/input/InputTransport.h`、`frameworks/native/include/input/BlockingQueue.h`、`frameworks/native/libs/input/InputTransport.cpp`、`frameworks/native/libs/input/android/os/InputChannelCore.aidl`、`frameworks/native/libs/input/android/os/IInputConstants.aidl`
- AOSP `android17-release`：`frameworks/native/include/input/InputConsumer.h`、`frameworks/native/libs/input/InputConsumer.cpp`
- AOSP `android17-release`：`frameworks/native/services/inputflinger/dispatcher/Connection.h`、`frameworks/native/services/inputflinger/dispatcher/AnrTracker.h`、`frameworks/native/services/inputflinger/dispatcher/InputDispatcher.h`、`frameworks/native/services/inputflinger/dispatcher/InputDispatcher.cpp`
- AOSP `android17-release`：`frameworks/base/core/java/android/view/InputChannel.java`、`frameworks/base/core/java/android/view/InputEvent.java`、`frameworks/base/core/java/android/view/InputEventReceiver.java`、`frameworks/base/core/java/android/view/ViewRootImpl.java`、`frameworks/base/core/java/android/view/WindowInputChannelParams.aidl`
- AOSP `android17-release`：`frameworks/base/core/jni/android_view_InputChannel.cpp`、`frameworks/base/core/jni/android_view_InputEventReceiver.cpp`
- AOSP `android17-release`：`frameworks/base/services/core/java/com/android/server/wm/WindowState.java`、`frameworks/base/services/core/java/com/android/server/wm/WindowManagerService.java`、`frameworks/base/services/core/java/com/android/server/wm/Session.java`、`frameworks/base/services/core/java/com/android/server/input/InputManagerService.java`
- Linux man-pages：[unix(7)](https://man7.org/linux/man-pages/man7/unix.7.html)、[socket(7)](https://man7.org/linux/man-pages/man7/socket.7.html)
