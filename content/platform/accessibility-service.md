+++
date = '2025-05-15T10:00:00+08:00'
draft = false
title = 'Android AccessibilityService 架构与源码原理深度剖析'
url = "/android-dev/windowmanager/accessibility_service/"
aliases = ["/android-dev/windowmanager/accessibilityservice/"]
categories = ["Android 系统框架"]
tags = ["Android", "AccessibilityService", "InputFilter", "InputDispatcher", "Binder", "AAOS"]
+++

`AccessibilityService`（无障碍服务）是 Android 系统中权限最高、能力最强的系统级辅助框架之一。它最初是为视障、听障或肢体障碍用户设计的辅助交互基础设施（例如屏幕阅读器 TalkBack、开关控制 Switch Access），但在系统级工程研发（尤其是智能座舱 AAOS、UI 自动化测试 `UiAutomation`、无障碍辅助工具）中，它同样承担着* *全局手势监听**、 **方向盘/实体按键强制重映射** 以及 **“可见即可说”屏幕语义抓取** 等核心能力。

本文将结合 AOSP 源码（`frameworks/base/core/java/android/accessibilityservice/` 与 `frameworks/base/services/accessibility/`），从全局拓扑结构出发，完整剖析 `AccessibilityService` 的启动握手、视图树跨进程检索、`onAccessibilityEvent` 上报下发、`AccessibilityInputFilter` 动态挂载与多用户热切换，以及底层 `InputEvent` 责任链加工与 `onKeyEvent` / `onMotionEvent` / `onGesture` 的闭环机制。

---

## 1. 系统架构与核心类模型

### 1.1 三大核心域与 Hub-and-Spoke 拓扑

Android 无障碍系统的横向跨进程架构采用了典型的 **Hub-and-Spoke（星型/中介）** 拓扑结构。无论是被操作的目标应用还是无障碍服务，**彼此之间绝不建立点对点（P2P）的直接连接**；所有的跨进程交互（IPC）都必须经由 `system_server` 进程中的系统服务完成安全审计、权限校验与路由转发。

整个横向拓扑可清晰划分为三个核心进程域：

```mermaid
graph TD
    classDef app fill:#e1f5fe,stroke:#4fc3f7,stroke-width:2px,color:#01579b;
    classDef system fill:#fff3e0,stroke:#ffb74d,stroke-width:2px,color:#e65100;
    classDef service fill:#e8f5e9,stroke:#81c784,stroke-width:2px,color:#1b5e20;

    subgraph TargetApp ["1. Target 应用进程 (Client Process)"]
        direction TB
        ViewTree["View Tree / UI 层次结构"]
        VRI["ViewRootImpl<br/>(窗口根视图)"]
        AIC_App["AccessibilityInteractionConnection<br/>(响应系统转发的节点查询与 Action)"]

        ViewTree --- VRI
        VRI -->|"挂载时按需注册"| AIC_App
    end

    subgraph SystemServer ["2. SystemServer (System Process)"]
        direction TB
        ID["InputDispatcher<br/>(Native: 拦截底层物理输入事件)"]
        AIF["AccessibilityInputFilter<br/>(事件加工责任链与手势识别)"]
        AMS["AccessibilityManagerService<br/>(中枢路由、生命周期与权限校验)"]
        AWM["AccessibilityWindowManager<br/>(全系统 Window 映射与连接管理)"]

        ID -->|"filterInputEvent"| AIF
        AIF -->|"上报按键 / 运动 / 手势事件"| AMS
        AMS --- AWM
    end

    subgraph AccService ["3. AccessibilityService 进程 (Service Process)"]
        direction TB
        AS_Dev["开发者自定义的<br/>AccessibilityService"]
        AIC_Client["AccessibilityInteractionClient<br/>(节点缓存池与上行查询代理)"]
        ASC_Wrapper["IAccessibilityServiceClientWrapper<br/>(接收系统下行推送)"]

        AIC_Client <-- "主动调用查询 / Action API" --> AS_Dev
        ASC_Wrapper -->|"主线程回调 onAccessibilityEvent / onKeyEvent 等"| AS_Dev
    end

    AIC_App <==>|"IPC: 注册窗口连接 / 异步回传节点快照"| AWM
    AMS ==>|"IPC 下行通道: 推送 UI 事件 / 按键 / 手势"| ASC_Wrapper
    AIC_Client ==>|"IPC 上行通道: 拉取节点树 / 执行 Action / 回报按键消费"| AMS

    class TargetApp app;
    class SystemServer system;
    class AccService service;
```

1. **Target 应用进程（被操作的目标 App）**
   - 目标应用在窗口视图挂载（`ViewRootImpl.setView`）或无障碍开关动态开启时，向系统注册一个 `AccessibilityInteractionConnection`（`IAccessibilityInteractionConnection.Stub` 本地 Binder 对象），并在 UI 交互发生时通过 `AccessibilityManager` 上报 `AccessibilityEvent`。
   - 节点检索侧它是被动响应者：仅当收到 `system_server` 转发来的检索或动作指令时，才会在 UI 线程遍历 `View Tree`，将真实的 `View` 裁剪、序列化为跨进程安全的扁平快照 `AccessibilityNodeInfo` 并异步回传。
2. **SystemServer（安全与路由中枢）**
   - **底层输入拦截**：Native 层的 `InputDispatcher` 拦截硬件输入事件，经 JNI 交由 `AccessibilityInputFilter` 组成的责任链分析（如区分普通点击、放大镜三击与触摸探索手势）。
   - **`AccessibilityManagerService` (AMS)**：整个无障碍子系统的大脑，负责管理多用户状态（`AccessibilityUserState`）、绑定无障碍服务、维护 `AccessibilityServiceConnection`，并联合 `AccessibilitySecurityPolicy` 执行权限校验。
   - **`AccessibilityWindowManager` (AWM)**：维护全系统所有可见与活动窗口的映射表及 `RemoteAccessibilityConnection` 连接池，实现将无障碍服务的请求精准路由到目标窗口的“隔山打牛”机制。
3. **AccessibilityService 进程（无障碍服务提供方）**
   - **下行接收通道 (`IAccessibilityServiceClientWrapper`)**：继承自 `IAccessibilityServiceClient.Stub`（`oneway` 接口），被动接收 AMS 推送的 UI 变动、窗口状态、物理按键、原始运动事件与语义手势，并切回主线程回调 `AccessibilityService`。
   - **上行查询代理 (`AccessibilityInteractionClient`)**：进程内单例，当开发者调用 `getRootInActiveWindow()`、`findAccessibilityNodeInfosByText()` 或 `performAction()` 时，负责先查询进程内的节点缓存池（`AccessibilityCache`），未命中时通过上行通道 `IAccessibilityServiceConnection` 向 AMS 发起跨进程请求。

### 1.2 全栈分层与 Binder IPC 架构全景

如果从纵向系统分层的视角展开，无障碍框架横跨了 **Native C++ 层（InputFlinger / SurfaceFlinger）**、**System Server Java 框架层**、**四大核心 Binder IPC 接口** 以及 **双端应用进程**：

```plantuml
@startuml
!theme plain
skinparam componentStyle rectangle
top to bottom direction

frame "Accessibility App Process (辅助服务进程)" {
    [AccessibilityService\n(无障碍服务基类)] as A11yService #e1d5e7
    [AccessibilityInteractionClient\n(上行代理与 AccessibilityCache)] as A11yClientProxy #e1d5e7
}

frame "Target App Process (目标应用进程)" {
    [ViewRootImpl\n(目标应用视图根节点)] as ViewRoot #d5e8d4
    [AccessibilityNodeInfo\n(Parcelable 扁平节点快照)] as A11yNode #d5e8d4
}

frame "Binder IPC 接口层" {
    interface "IAccessibilityServiceClient\n(oneway 下行回调接口)" as IA11yClient #fff2cc
    interface "IAccessibilityServiceConnection\n(上行控制与查询接口)" as IA11yConn #fff2cc
    interface "IAccessibilityManager\n(系统服务总入口)" as IA11yManager #fff2cc
    interface "IAccessibilityInteractionConnection\n(目标窗口视图树检索接口)" as IA11yInteract #fff2cc
}

frame "System Server (Java Framework)" {
    [AccessibilityManagerService\n(AMS 核心中枢)] as AMS #ffe6cc
    [AccessibilityWindowManager\n(全局窗口连接路由)] as AWM #ffe6cc
    [AccessibilityServiceConnection\n(Per-Service 连接管理)] as Conn #ffe6cc
    [UiAutomationManager\n(自动化测试代理)] as UiTest #ffe6cc
    [AccessibilityInputFilter\n(输入事件过滤与责任链)] as InputFilter #ffe6cc
    [WindowManagerService\n(WMS 窗口管理)] as WMS #ffe6cc
    [InputManagerService\n(IMS 输入管理)] as InputManagerService #ffe6cc
}

frame "Native C++ 层" {
    [InputDispatcher\n(输入分发器)] as InputDispatcher #dae8fc
    [NativeInputManager\n(JNI Bridge)] as NativeInputManager #dae8fc
    [SurfaceFlinger\n(图层合成)] as SurfaceFlinger #dae8fc
}

' 1. App <--> Binder 接口
IA11yClient -up-> A11yService : 回调事件/按键/手势\n(via ClientWrapper)
A11yService -right-> A11yClientProxy : 调用查询/动作 API
A11yClientProxy -down-> IA11yConn : 主动查询节点树 / 执行动作 /\nsetOnKeyEventResult
IA11yInteract -up-> ViewRoot : 跨进程检索节点树
ViewRoot -down-> IA11yManager : 注册窗口连接 /\nsendAccessibilityEvent

' 2. 节点快照跨进程回传
ViewRoot .right.> A11yNode : 遍历生成快照
A11yNode .up.> A11yClientProxy : 经 Callback 跨进程回传并缓存

' 3. Binder 接口 <--> System Server
Conn -up-> IA11yClient : 持有下行代理
IA11yConn -down-> Conn
IA11yManager -down-> AMS
AWM -up-> IA11yInteract : RemoteAccessibilityConnection

' 4. System Server 内部交互
AMS -right-> Conn : 管理与绑定
AMS -up-> AWM : 委托管理窗口路由
AMS -left-> UiTest : 测试服务托管
InputFilter -up-> AMS : 上报按键/手势/运动事件
InputFilter -left-> InputManagerService : sendInputEvent\n(via InputFilterHost)
WMS -up-> AMS : 同步窗口焦点与可见区域\n(via WindowManagerInternal)
AMS -down-> WMS : setInputFilter /\n窗口放大矩阵变换

' 5. System Server <--> Native
InputDispatcher -up-> NativeInputManager : filterInputEvent
NativeInputManager -up-> InputManagerService : filterInputEvent (JNI)
InputManagerService -up-> InputFilter : filterInputEvent\n(Handler 异步入队)

InputManagerService --> NativeInputManager : injectInputEvent\n(FLAG_FILTERED)
NativeInputManager --> InputDispatcher : injectInputEvent
WMS -down-> SurfaceFlinger : SurfaceControl 图层缩放/变换
@enduml
```

### 1.3 核心类关系详解

以下类图精准刻画了三大进程域内部核心类的组合、继承、AIDL Stub/Proxy 实现以及跨进程回调闭环：

```mermaid
classDiagram
    class ViewRootImpl {
        -IBinder mLeashToken
        -AccessibilityInteractionConnectionManager mAccessibilityInteractionConnectionManager
    }
    class AccessibilityInteractionConnection {
        +findAccessibilityNodeInfoByAccessibilityId()
        +findAccessibilityNodeInfosByText()
        +findFocus()
        +performAccessibilityAction()
    }
    class IAccessibilityInteractionConnection {
        <<interface>>
    }

    ViewRootImpl *-- AccessibilityInteractionConnection : 内部实例化与持有
    AccessibilityInteractionConnection ..|> IAccessibilityInteractionConnection : 实现 (Stub)

    class AccessibilityManager {
        <<proxy>>
        +addAccessibilityInteractionConnection()
        +sendAccessibilityEvent()
    }
    class AccessibilityManagerService {
        +switchUser()
        +unlockUser()
        +onUserStateChangedLocked()
        +updateInputFilter()
    }
    class AccessibilityWindowManager {
        +addAccessibilityInteractionConnection()
        +getConnectionLocked()
    }
    class RemoteAccessibilityConnection {
        -int mWindowId
        -int mUid
        -IAccessibilityInteractionConnection mConnection
    }
    class AccessibilityServiceConnection {
        +bindLocked()
        +notifyAccessibilityEvent()
        +notifyMotionEvent()
        +notifyGesture()
    }
    class IAccessibilityServiceConnection {
        <<interface>>
        +findAccessibilityNodeInfoByAccessibilityId()
        +setOnKeyEventResult()
    }

    ViewRootImpl ..> AccessibilityManager : 跨进程注册窗口与上报事件
    AccessibilityManager ..> AccessibilityManagerService : IPC (IAccessibilityManager)
    AccessibilityManagerService --> AccessibilityWindowManager : 委托管理窗口连接
    AccessibilityWindowManager *-- RemoteAccessibilityConnection : 包装并分配 windowId
    RemoteAccessibilityConnection --> IAccessibilityInteractionConnection : 持有 TargetApp 查询代理
    AccessibilityManagerService *-- AccessibilityServiceConnection : 绑定服务时创建并持有
    AccessibilityServiceConnection ..|> IAccessibilityServiceConnection : 继承 Abstract 基类实现 (Stub)

    class AccessibilityService {
        +onBind() final
        +onServiceConnected()
        +onAccessibilityEvent()
        +onKeyEvent()
        +onMotionEvent()
        +onGesture()
    }
    class AccessibilityInteractionClient {
        <<Singleton>>
        -SparseArray sConnectionCache
        -SparseArray mAccessibilityCacheMap
        +getInstance()
        +addConnection()
        +getRootInActiveWindow()
    }
    class IAccessibilityServiceClientWrapper {
        +init()
        +onAccessibilityEvent()
        +onKeyEvent()
        +onMotionEvent()
        +onGesture()
    }
    class IAccessibilityServiceClient {
        <<interface>>
    }
    class IAccessibilityInteractionConnectionCallback {
        <<interface>>
        +setFindAccessibilityNodeInfosResult()
        +setPerformAccessibilityActionResult()
    }

    AccessibilityService *-- IAccessibilityServiceClientWrapper : onBind 时创建
    IAccessibilityServiceClientWrapper ..|> IAccessibilityServiceClient : 实现 (oneway Stub)
    AccessibilityServiceConnection --> IAccessibilityServiceClient : 持有服务的下行回调代理

    AccessibilityService ..> AccessibilityInteractionClient : 主动调用节点 API
    AccessibilityInteractionClient --> IAccessibilityServiceConnection : 从 sConnectionCache 提取并上行调用

    AccessibilityInteractionClient ..|> IAccessibilityInteractionConnectionCallback : 查询时附带 Callback 实体
    AccessibilityInteractionConnection ..> IAccessibilityInteractionConnectionCallback : 遍历完成后跨进程异步回传结果
```

---

## 2. 服务生命周期管理、双向握手与多用户状态同步

### 2.1 服务启动与双向 IPC 握手

`AccessibilityService` 本质上是一个受系统强管控的标准 Android `Service`。它的拉起与连接建立遵循 **“状态监听/API 触发 -> 绑定服务 -> 下行句柄返回 -> 上行句柄注入（双向握手） -> 业务连接回调”** 的严格时序。

#### 1. 启动触发时机

`AccessibilityManagerService` 触发 `AccessibilityServiceConnection.bindLocked()` 的入口主要有四类：
- **用户手动开启**：用户在系统“设置”中打开无障碍服务开关，修改 `Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES`，触发 AMS 注册的 `AccessibilityContentObserver` 回调。
- **特权 API 动态开启**：系统级或预装受信组件调用 `AccessibilityManager.enableTrustedAccessibilityService(ComponentName)` 直接启用目标服务。
- **开机与用户切换/解锁**：系统启动完成、多用户切换（`switchUser`）或用户凭据存储解锁（`unlockUser`）后，AMS 读取当前活动用户的启用白名单并批量拉起服务。
- **异常恢复与覆盖安装**：已启用的无障碍应用发生进程崩溃或 APK 覆盖更新后，PackageMonitor 通知 AMS 重新执行绑定（Rebind）。

#### 2. 启动与双向握手时序图

```mermaid
sequenceDiagram
    autonumber
    participant Trigger as Settings / System API
    participant Setting as Settings.Secure
    participant AMS as AccessibilityManagerService
    participant ASC as AccessibilityServiceConnection
    participant ActMS as ActivityManagerService
    participant AS as AccessibilityService<br/>(Service 进程)
    participant AIC as AccessibilityInteractionClient

    rect rgb(240, 248, 255)
    Note over Trigger, AMS: 1. 开启服务与用户状态变更
    Trigger->>Setting: 写入 ENABLED_ACCESSIBILITY_SERVICES
    Setting-->>AMS: ContentObserver 监听到配置变更
    AMS->>AMS: readEnabledAccessibilityServicesLocked()<br/>& onUserStateChangedLocked()
    end

    rect rgb(255, 250, 240)
    Note over AMS, ActMS: 2. 实例化连接并发起跨进程绑定
    AMS->>ASC: updateServicesLocked() -> 创建 ASC 并调用 bindLocked()
    ASC->>ActMS: Context.bindServiceAsUser(intent, flags, userHandle)
    ActMS->>AS: 跨进程拉起目标进程并创建 Service 实例
    end

    rect rgb(245, 255, 245)
    Note over ActMS, AS: 3. 建立下行通道 (System -> Service)
    AS->>AS: 执行 final onBind(Intent)
    AS->>AS: 实例化 IAccessibilityServiceClientWrapper
    AS-->>ActMS: 返回 IBinder (IAccessibilityServiceClient)
    ActMS-->>ASC: onServiceConnected(componentName, service)
    end

    rect rgb(255, 245, 245)
    Note over ASC, AIC: 4. 双向握手：注入上行通道与主线程初始化
    ASC->>AS: oneway init(IAccessibilityServiceConnection, connectionId, windowToken)
    Note right of ASC: 将 AMS 侧的上行通道句柄与 connectionId 传给 App
    AS->>AIC: MainExecutor 切主线程:<br/>addConnection(connectionId, connection, initializeCache=true)
    AS->>AS: 保存 mConnectionId 与 mWindowToken
    AS->>AS: dispatchServiceConnected() -> 回调开发者 onServiceConnected()
    end
```

#### 3. 强管控的 `final onBind` 与双向通道设计

在 `AccessibilityService.java` 源码中，`onBind(Intent)` 被声明为 **`public final IBinder onBind(Intent intent)`**，开发者无法重写它。框架在此处强制植入了双向 IPC 握手协议：

1. **建立下行通道（`System -> App`）**：`onBind` 内部实例化 `IAccessibilityServiceClientWrapper`（继承 `IAccessibilityServiceClient.Stub`，这是一个全方法 `oneway` 的非阻塞 AIDL 接口），并将其 Binder 句柄返回给 AMS 侧的 `AccessibilityServiceConnection`。
2. **注入上行通道（`App -> System`）**：`AccessibilityServiceConnection.onServiceConnected()` 拿到下行句柄后，立即调用 `mServiceInterface.init(this, mId, mOverlayWindowToken)`，将自身（实现了 `IAccessibilityServiceConnection.Stub`）连同分配的 `connectionId` 和悬浮窗专属 `windowToken`（用于创建 `TYPE_ACCESSIBILITY_OVERLAY` 窗口）反向注入给服务进程。
3. **注册路由缓存与回调通知**：`IAccessibilityServiceClientWrapper.init()` 通过 `MainExecutor` 切换到服务主线程，调用 `AccessibilityInteractionClient.getInstance(mContext).addConnection(mConnectionId, connection, true)` 将上行句柄存入 `sConnectionCache` 并初始化 `AccessibilityCache`。一切就绪后，才调用 `dispatchServiceConnected()` 触发开发者重写的 **`onServiceConnected()`**。因此，无障碍服务动态配置（如 `setServiceInfo`）和业务初始化的正确入口永远是 `onServiceConnected()`。

---

### 2.2 InputFilter 的动态评估与底层挂载机制

无障碍服务拉起后，系统并非无条件拦截底层物理输入事件（否则未开启手势或按键过滤时也会平白增加一次 JNI + Handler 调度开销）。下面以系统调用 `AccessibilityManager.enableTrustedAccessibilityService` 为例，自上而下推演 AMS 是如何动态评估特性标志位并将 `AccessibilityInputFilter` 挂载至 `InputDispatcher` 的：

```mermaid
sequenceDiagram
    autonumber
    box LightCyan App / System Process
    participant AM as AccessibilityManager
    end

    box LightYellow System Server (Accessibility)
    participant AMS as AccessibilityManagerService
    participant Handler as AMS.mMainHandler
    end

    box LightGreen System Server (Window & Input)
    participant WMS as WindowManagerInternal (WMS)
    participant IMS as InputManagerService
    end

    AM->>AMS: IPC: enableTrustedAccessibilityService(ComponentName, userId)

    Note right of AMS: 1. 特性开关与包名/UID/预装信任链鉴权
    AMS->>AMS: enableAccessibilityServiceLocked()
    Note right of AMS: 持久化至 Settings.Secure 并更新 AccessibilityUserState
    AMS->>AMS: onUserStateChangedLocked(userState)
    AMS->>Handler: scheduleUpdateInputFilter(userState)

    Note right of Handler: 2. 异步切 system_server 主线程，规避跨服务死锁
    Handler-->>AMS: updateInputFilter(userState)

    Note right of AMS: 3. 按位汇总 Feature Flags，<br/>实例化或更新 AccessibilityInputFilter
    AMS->>WMS: setInputFilter(AccessibilityInputFilter / null)

    Note right of WMS: 4. 跨服务委托挂载
    WMS->>IMS: setInputFilter(IInputFilter)
    Note right of IMS: 绑定 InputFilterHost 并调用 JNI:<br/>mNative.setInputFilterEnabled(filter != null)
```

#### 核心源码执行流解析

1. **触发与严格鉴权 (`enableTrustedAccessibilityService`)**
   请求通过 Binder 进入 AMS 后，首先检查 Flag 开关 `Flags.enableTrustedAccessibilityServiceApi()`，随后通过 `mSecurityPolicy.isValidPackageForUid()` 校验调用方 UID 与包名归属，并调用 `isAccessibilityServicePreinstalledAndTrusted(info)` 确认目标服务为系统预装且声明为受信服务。校验通过后进入 `enableAccessibilityServiceLocked()`，将组件名持久化写入 `Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES`，并更新内存中的用户状态树 `AccessibilityUserState`。
2. **状态联动与异步解耦调度 (`onUserStateChangedLocked` -> `scheduleUpdateInputFilter`)**
   服务启用状态变化触发 `onUserStateChangedLocked(userState)`，依次更新服务绑定、按键过滤标志、触摸浏览标志、手势注入标志与放大镜状态。由于底层挂载 `InputFilter` 需要跨模块调用 `WMS` 与 `IMS`（各自持有独立内部锁 `mGlobalLock` / `mInputFilterLock`），AMS 不会在持有自身 `mLock` 的临界区内直接阻塞调用外部锁，而是通过 `scheduleUpdateInputFilter()` 向 `mMainHandler` 投递异步消息执行 `updateInputFilter(userState)`，彻底杜绝 `AMS.mLock` 与 `WMS`/`IMS` 之间的AB-BA死锁风险。
3. **拦截器特征掩码评估 (`updateInputFilter`)**
   在 `updateInputFilter(AccessibilityUserState)` 中（若 `UiAutomation` 未声明压制无障碍服务），AMS 会巡检当前 `userState` 开启的所有输入相关能力，按位或（`|`）汇总出 `flags` 掩码，主要包括：
   - 屏幕放大特性：`FLAG_FEATURE_MAGNIFICATION_SINGLE_FINGER_TRIPLE_TAP`、`FLAG_FEATURE_MAGNIFICATION_TWO_FINGER_TRIPLE_TAP`、`FLAG_FEATURE_TRIGGERED_SCREEN_MAGNIFIER`、`FLAG_FEATURE_CONTROL_SCREEN_MAGNIFIER`
   - 触摸浏览及其子特性：`FLAG_FEATURE_TOUCH_EXPLORATION`（附加 `FLAG_SERVICE_HANDLES_DOUBLE_TAP`、`FLAG_REQUEST_MULTI_FINGER_GESTURES`、`FLAG_REQUEST_2_FINGER_PASSTHROUGH`）
   - 物理按键拦截：`FLAG_FEATURE_FILTER_KEY_EVENTS`
   - 运动事件派发与注入：`FLAG_SEND_MOTION_EVENTS`、`FLAG_FEATURE_INJECT_MOTION_EVENTS`、`FLAG_FEATURE_INTERCEPT_GENERIC_MOTION_EVENTS`（当任意绑定服务配置了 `mGenericMotionEventSources != 0` 时置位）
   - 辅助指针特性：`FLAG_FEATURE_AUTOCLICK`、`FLAG_FEATURE_MOUSE_KEYS`
   只要 `flags != 0`，AMS 便会懒加载创建单例 `AccessibilityInputFilter`（若尚未安装则标记 `setInputFilter = true`），并调用 `mInputFilter.setUserAndEnabledFeatures(userState.mUserId, flags)` 动态组装内部处理器；反之若 `flags == 0` 且此前已挂载过过滤器，则将 `inputFilter` 置为 `null`，卸载底层拦截。
4. **跨服务委托与 Native 挂载 (`WMS` -> `IMS` -> `InputDispatcher`)**
   在释放 `AMS.mLock` 锁后，AMS 调用 `mWindowManagerService.setInputFilter(inputFilter)`（`WindowManagerInternal` 本地接口），由 WMS 透传给 `InputManagerService.setInputFilter(IInputFilter)`。IMS 在 `mInputFilterLock` 保护下断开旧过滤器，若新 `filter != null` 则创建 `InputFilterHost` 并调用 `filter.install(mInputFilterHost)`，最后通过 JNI 调用 `mNative.setInputFilterEnabled(filter != null)` 修改 C++ 层 `InputDispatcher` 的 `mInputFilterEnabled` 开关，正式闭合物理事件拦截链路。

---

### 2.3 多用户切换与解锁场景下的 InputFilter 重构时序

在智能座舱（AAOS，如主驾账号切换、访客模式切换）或多用户 Android 设备中，无障碍服务的生命周期严格绑定于当前活动的前台用户（`mCurrentUserId`）。当系统发生**用户切换（`switchUser`）**或**用户解锁（`unlockUser`）**时，`InputDispatcher` 中的拦截规则必须完成平滑的“热切换”。

```mermaid
sequenceDiagram
    autonumber
    box LightCyan System Lifecycle
    participant Lifecycle as SystemServer / ActivityManager
    end

    box LightYellow System Server (Accessibility)
    participant AMS as AccessibilityManagerService
    participant OldState as OldUserState
    participant NewState as NewUserState
    participant Handler as AMS.mMainHandler
    end

    box LightPink App Process (Accessibility Service)
    participant OldSvc as 旧用户 AccessibilityService
    participant NewSvc as 新用户 AccessibilityService
    end

    box LightGreen System Server (Window & Input)
    participant WMS as WindowManagerInternal (WMS)
    participant IMS as InputManagerService
    end

    Lifecycle->>AMS: switchUser(newUserId) / unlockUser(userId)

    rect rgb(255, 240, 240)
    Note right of AMS: 1. 破：剥离旧用户状态与强制解绑 (仅 switchUser)
    AMS->>OldState: onSwitchToAnotherUserLocked()
    OldState->>OldState: unbindAllServicesLocked()
    OldState-->>OldSvc: Context.unbindService()
    Note right of OldSvc: 旧用户的无障碍服务断开 IPC 并销毁
    end

    rect rgb(240, 240, 255)
    Note right of AMS: 2. 立：读取新用户配置与按需拉起服务
    AMS->>AMS: parseAccessibilityServiceInfos() &<br/>readConfigurationForUserStateLocked(NewUserState)
    AMS->>AMS: onUserStateChangedLocked(NewUserState)
    AMS-->>NewSvc: Context.bindServiceAsUser()
    Note right of NewSvc: 跨进程拉起新用户启用的无障碍服务
    end

    rect rgb(230, 255, 230)
    Note right of AMS: 3. 融：异步重算特征掩码并刷新底层挂载
    AMS->>Handler: scheduleUpdateInputFilter(NewUserState)
    Handler-->>AMS: updateInputFilter(NewUserState)
    Note right of AMS: 依据新用户活跃服务的 Feature Flags<br/>更新或置空 AccessibilityInputFilter
    end

    AMS->>WMS: setInputFilter(AccessibilityInputFilter / null)
    WMS->>IMS: setInputFilter(IInputFilter)
    Note right of IMS: Native 层卸载旧状态，应用新用户拦截规则
```

在这套生命周期切换中，AMS 扮演了“破、立、融”的枢纽角色：

1. **破：旧服务的强制退场 (`onSwitchToAnotherUserLocked`)**
   Android 安全模型严禁后台用户的无障碍服务继续监听前台屏幕或截获物理按键。当 `switchUser(userId)` 触发时，AMS 先在锁外解析新用户已安装的服务元数据，随后持锁获取 `oldUserState` 并调用 `onSwitchToAnotherUserLocked()`。该方法内部执行 `unbindAllServicesLocked()`，对旧用户所有已绑定的 `AccessibilityServiceConnection` 强制调用 `unbindService()`，旧服务随即走完 `onUnbind` -> `onDestroy`，彻底切断 IPC 通道。
2. **立：新用户配置加载与服务重绑 (`readConfigurationForUserStateLocked`)**
   切换 `mCurrentUserId = userId` 后，AMS 调用 `readConfigurationForUserStateLocked()` 读取新用户 `Settings.Secure` 中的启用列表。而在设备刚开机进入锁屏、随后触发 `unlockUser(userId)` 的场景下，凭据加密存储（CE Storage）刚刚解密就绪——不支持 Direct Boot（未声明 `android:directBootAware="true"`）的无障碍服务在此时才具备启动条件，因此 `unlockUser` 也会再次调用 `onUserStateChangedLocked(userState)` 补齐服务绑定。
3. **融：`InputFilter` 的重算与热替换 (`updateInputFilter`)**
   `switchUser` 与 `unlockUser` 最终均汇入 `onUserStateChangedLocked` -> `scheduleUpdateInputFilter`。
   - 若新用户未开启任何需要拦截输入事件的特性（例如仅开启了窗口内容读取而未启用按键过滤或触摸浏览），计算出的 `flags == 0`，AMS 会向 `WMS.setInputFilter(null)` 传入空引用，彻底释放 `InputDispatcher` 的拦截钩子。
   - 若新用户的无障碍服务刚发起异步 `bindServiceAsUser` 尚未完成 `onServiceConnected` 握手，在绑定完成瞬间会再次触发 `onUserStateChangedLocked` 将最新 `flags` 下发至 `AccessibilityInputFilter`。

> [!NOTE]
> **工程实践启示（AAOS 切账号短暂失效问题）**：在车机多用户切换瞬间，AMS 必须先解绑旧用户服务、跨进程冷启动新用户的无障碍服务进程并等待双向 Binder 握手完成后，对应的 `FLAG_FEATURE_FILTER_KEY_EVENTS` 等掩码才能重新生效下发。这正是切换车机账号时，基于无障碍实现的“方向盘按键重映射”或“全局手势”会出现短暂空窗期的根本原因。

---

## 3. 视图树跨进程交互与 UI 事件上报闭环

除了物理输入流外，无障碍服务的另一核心能力是**感知目标应用的 UI 变化**并**主动检索/操控视图节点树**。这两条链路分别对应“被动接收上报（Push）”与“主动跨进程查询（Pull）”。

### 3.1 目标应用窗口连接注册与 `mLeashToken` 嵌入式层级缝合

为了让系统能够检索应用窗口内的控件树，目标应用在创建窗口时必须向系统注册 `AccessibilityInteractionConnection`。为避免无障碍未开启时给所有普通应用带来无意义的 Binder 开销，Android 在 `ViewRootImpl` 中设计了**按需懒加载与状态动态监听**机制。

#### 1. 注册的触发时机与动态解绑

核心管理类是 `ViewRootImpl` 的内部类 `AccessibilityInteractionConnectionManager`（实现了 `AccessibilityStateChangeListener`），注册入口有两处：

1. **Window 首次挂载时检查**：在 `ActivityThread.handleResumeActivity` 通过 `WindowManagerGlobal.addView` 创建 `ViewRootImpl` 并执行 `setView()` 时，系统注册无障碍状态监听器，并检查当前无障碍开关状态：
   ```java
   mAccessibilityManager.addAccessibilityStateChangeListener(
           mAccessibilityInteractionConnectionManager, mHandler);
   if (mAccessibilityManager.isEnabled()) {
       mAccessibilityInteractionConnectionManager.ensureConnection();
   }
   ```
2. **全局无障碍开关动态变更时响应**：若应用启动时无障碍处于关闭状态，运行期间用户开启或关闭了无障碍服务，`onAccessibilityStateChanged(boolean enabled)` 会被回调：
   ```java
   @Override
   public void onAccessibilityStateChanged(boolean enabled) {
       if (enabled) {
           ensureConnection();
           // 若存在嵌入式父级 Token，立即关联跨窗口层级
           if (mAttachInfo.mLeashedParentToken != null) {
               mAccessibilityManager.associateEmbeddedHierarchy(
                       mAttachInfo.mLeashedParentToken, mLeashToken);
           }
       } else {
           ensureNoConnection(); // 动态解绑 removeAccessibilityInteractionConnection，防止泄漏
       }
   }
   ```

#### 2. 跨进程注册参数与 `mLeashToken` 视图树缝合机制

在 `ensureConnection()` 中，若尚未分配有效 `mAccessibilityWindowId`，`ViewRootImpl` 会实例化 `AccessibilityInteractionConnection` 并发起 IPC 注册：

```java
mAttachInfo.mAccessibilityWindowId =
        mAccessibilityManager.addAccessibilityInteractionConnection(
                mWindow,
                mLeashToken,
                mContext.getPackageName(),
                new AccessibilityInteractionConnection(ViewRootImpl.this));
```

此处传入了三个关键身份凭证：
- `mWindow`（`IWindow`）：当前窗口向 WMS 注册的窗口 Token。
- `connection`（`IAccessibilityInteractionConnection`）：接收节点查询与动作指令的本地 Binder Stub 句柄。
- **`mLeashToken`（`IBinder`）**：`ViewRootImpl` 构造时创建的匿名 `new Binder()` 凭证，专门用于**缝合跨窗口嵌入式视图层级（Embedded View Hierarchy）**。
  - 从 Android 11 开始，车载 HMI（如地图卡片、多进程组件化 Launcher）常使用 `SurfaceControlViewHost` 将独立进程渲染的 View 树挂载到独立的 `SurfaceControl` 上，再嵌入宿主（Host）窗口的 `SurfaceView` 中显示。
  - 在 SurfaceFlinger 合成视角下二者画面无缝拼接，但在逻辑窗口视角下，宿主与嵌入视图分属两个独立的 `ViewRootImpl`，视图树是断裂的。
  - **缝合原理**：宿主将挂载点的父 Token 传递给嵌入方 `ViewRootImpl`（存入 `mAttachInfo.mLeashedParentToken`）。嵌入方调用 `associateEmbeddedHierarchy(hostToken, mLeashToken)`，在 `AccessibilityWindowManager` 的 `mHostEmbeddedMap` 中建立映射。当读屏或“可见即可说”服务遍历到宿主的占位节点请求子节点时，底层通过 `mHostEmbeddedMap` 与 `mLeashToken` 定位到嵌入方连接，将两棵跨进程视图树无缝拼接为一棵完整的无障碍节点树。

#### 3. `AccessibilityWindowManager` 的集中路由管理

注册请求抵达 `system_server` 后，由 `AccessibilityWindowManager` 统一纳管：
- **连接包装与死亡监听（DeathRecipient）**：将客户端传入的 `IAccessibilityInteractionConnection` 封装为 `RemoteAccessibilityConnection`，调用 `linkToDeath()` 注册死亡回调。一旦目标 App 崩溃退出，`binderDied()` 会立即清理残留映射与窗口状态，避免死连接泄漏。
- **全局递增 `windowId` 分配**：每次注册分配全局唯一的 `windowId`（`sNextWindowId++`），记录在 `mWindowIdMap` 中。无障碍服务后续只需携带 `windowId`，无需感知目标应用真实的 `IWindow` 或进程信息。
- **系统窗口与多用户窗口隔离**：跨用户的全局系统窗口（如 `SystemUI` 状态栏/导航栏）存放在 `mGlobalInteractionConnections` 中；普通应用窗口则按 `userId` 分桶隔离在二维稀疏数组 `mInteractionConnections` 中。

```mermaid
classDiagram
    class AccessibilityWindowManager {
        -int sNextWindowId
        -SparseArray~IBinder~ mWindowIdMap
        -SparseArray~RemoteAccessibilityConnection~ mGlobalInteractionConnections
        -SparseArray~SparseArray~RemoteAccessibilityConnection~~ mInteractionConnections
        -ArrayMap~IBinder, IBinder~ mHostEmbeddedMap
        +addAccessibilityInteractionConnection()
        +getConnectionLocked(userId, windowId)
        +registerIdLocked(leashToken, windowId)
        +associateEmbeddedHierarchyLocked(host, embedded)
    }

    class RemoteAccessibilityConnection {
        -int mWindowId
        -int mUid
        -String mPackageName
        -IAccessibilityInteractionConnection mConnection
        +linkToDeath()
        +binderDied()
    }

    class IAccessibilityInteractionConnection {
        <<interface>>
        +findAccessibilityNodeInfoByAccessibilityId()
        +findAccessibilityNodeInfosByViewId()
        +findAccessibilityNodeInfosByText()
        +performAccessibilityAction()
    }

    AccessibilityWindowManager --> "0..*" RemoteAccessibilityConnection : 按全局/用户隔离管理并路由
    RemoteAccessibilityConnection *-- IAccessibilityInteractionConnection : 封装 App 端通信代理与死亡监听
```

---

### 3.2 主动查询节点树与执行动作（Hub-and-Spoke 上行查询闭环）

当无障碍服务主动调用 `getRootInActiveWindow()`、`findAccessibilityNodeInfosByText()` 或 `node.performAction()` 时，跨进程检索流程严格遵循四阶段路由闭环：

```mermaid
sequenceDiagram
    autonumber
    participant AS as AccessibilityService<br/>(Service 进程)
    participant AIC as AccessibilityInteractionClient<br/>(Service 进程)
    participant ASC as AccessibilityServiceConnection<br/>(System Server)
    participant AWM as AccessibilityWindowManager<br/>(System Server)
    participant App as ViewRootImpl<br/>(Target App)
    participant AppConn as AccessibilityInteractionConnection<br/>(Target App)

    rect rgb(240, 248, 255)
    Note over App, AWM: 1. 前置阶段：目标窗口注册连接
    App->>App: ensureConnection()
    App->>AppConn: 实例化 AccessibilityInteractionConnection
    App->>AWM: IPC (经 AMS): addAccessibilityInteractionConnection()
    AWM->>AWM: 分配 windowId，包装 RemoteAccessibilityConnection
    end

    rect rgb(255, 250, 240)
    Note over AS, ASC: 2. 查询发起阶段：缓存检索与上行请求
    AS->>AIC: getRootInActiveWindow()
    AIC->>AIC: 优先检索进程内 AccessibilityCache
    Note right of AIC: 缓存未命中，生成递增 interactionId，<br/>附带 Callback (Stub) 发起上行调用
    AIC->>ASC: IPC: findAccessibilityNodeInfoByAccessibilityId(ACTIVE_WINDOW_ID, ..., interactionId, Callback)
    end

    rect rgb(255, 245, 245)
    Note over ASC, AppConn: 3. 安全审计与路由转发阶段
    ASC->>ASC: AccessibilitySecurityPolicy 校验权限<br/>(canRetrieveWindowContent / 窗口可见性)
    ASC->>AWM: 解析真实 windowId 并调用 getConnectionLocked(userId, windowId)
    AWM-->>ASC: 返回 RemoteAccessibilityConnection
    ASC->>AppConn: oneway IPC: findAccessibilityNodeInfoByAccessibilityId(..., Callback)
    Note left of ASC: 调用后立即返回，不阻塞 system_server 线程
    end

    rect rgb(245, 255, 245)
    Note over AppConn, AS: 4. 视图树遍历与跨进程回调阶段
    AppConn->>App: 切 UI 线程遍历 View 树，生成扁平 AccessibilityNodeInfo 列表
    AppConn->>AIC: oneway IPC: callback.setFindAccessibilityNodeInfosResult(infos, interactionId)
    AIC->>AIC: 校验 interactionId 唤醒等待锁，写入 AccessibilityCache
    AIC-->>AS: 返回根 AccessibilityNodeInfo
    end
```

> [!TIP]
> **为什么采用异步 `oneway` 转发 + `Callback` 回调而非同步直返？**
> 在第 3 步中，`system_server` 向目标应用发起的 `IAccessibilityInteractionConnection` 调用全部声明为 `oneway`：这是因为目标应用必须在自己的 UI 主线程遍历 `View` 树。若目标应用主线程正处于卡顿或死锁（ANR）状态，同步调用会直接拖死 `system_server` 的 Binder 线程！采用 `oneway` 转发配合服务进程自带超时的 `waitForResultTimedLocked(interactionId)`（超时阈值通常为 5000ms），将超时阻塞完全限制在发起请求的 `AccessibilityService` 进程内部，保障了系统服务的高可用性。

---

### 3.3 `onAccessibilityEvent` 的生成、过滤与下行推送

与主动拉取节点树相反，当目标应用发生点击、焦点转移、文本更新或滚动时，会通过 **“应用主动上报 -> AMS 过滤与节流 -> 下行通道推送”** 的链路驱动 `onAccessibilityEvent`：

```mermaid
sequenceDiagram
    autonumber
    participant View as View / ViewRootImpl<br/>(Target App)
    participant AM as AccessibilityManager<br/>(Target App)
    participant AMS as AccessibilityManagerService<br/>(System Server)
    participant ASC as AbstractAccessibilityServiceConnection<br/>(System Server)
    participant Wrapper as IAccessibilityServiceClientWrapper<br/>(Service Process)
    participant AS as AccessibilityService<br/>(主线程)

    rect rgb(240, 248, 255)
    Note over View, AMS: 1. 目标应用主动构建并上报事件
    View->>View: 状态变更 (如 performClick / scroll / focus)
    View->>View: sendAccessibilityEvent(eventType)
    View->>AM: 填充包名、类名、sourceNodeId 等快照字段
    AM->>AMS: IPC: sendAccessibilityEvent(event, userId)
    end

    rect rgb(255, 250, 240)
    Note over AMS, ASC: 2. AMS 过滤、缓存一致性判定与节流排队
    AMS->>AMS: 补充 windowId，通知内部模块并遍历当前用户 mBoundServices
    AMS->>ASC: notifyAccessibilityEvent(event)
    ASC->>ASC: clientWantsEventLocked(event) &<br/>requiredForCacheConsistency 校验
    ASC->>ASC: 按 mNotificationTimeout 进行同类事件合并与延迟投递
    end

    rect rgb(245, 255, 245)
    Note over ASC, AS: 3. 下行推送、节点缓存刷新与业务回调
    ASC->>Wrapper: oneway IPC: onAccessibilityEvent(event, serviceWantsEvent)
    Wrapper->>Wrapper: MainExecutor 切回主线程
    Wrapper->>Wrapper: AccessibilityInteractionClient.onAccessibilityEvent()<br/>刷新/失效本地 AccessibilityCache
    opt serviceWantsEvent == true
        Wrapper->>AS: 回调开发者覆写的 onAccessibilityEvent(event)
    end
    end
```

#### 核心源码细节解析

1. **事件源头（`View` -> `AccessibilityManager` -> `AMS`）**
   Android 原生控件（`View`、`TextView`、`RecyclerView` 等）在交互状态变化时调用 `sendAccessibilityEvent()`，构造 `AccessibilityEvent` 并填入包名、类名、文本、窗口与源节点虚拟 ID，随后通过进程内单例 `AccessibilityManager` 跨进程调用 `AMS.sendAccessibilityEvent()`。
2. **AMS 精细过滤、缓存一致性与节流合并（`notifyAccessibilityEvent`）**
   在 `AbstractAccessibilityServiceConnection.notifyAccessibilityEvent()` 中，系统并非盲目广播，而是执行三层精细控制：
   - **订阅条件与敏感数据过滤（`clientWantsEventLocked`）**：严格核对服务在 `accessibility-service.xml`（或 `AccessibilityServiceInfo`）中声明的 `accessibilityEventTypes` 位掩码、`packageNames` 白名单（未配置则监听全局）、`FLAG_INCLUDE_NOT_IMPORTANT_VIEWS`（是否包含非重要视图），以及 Android 14+ 引入的 `accessibilityDataSensitive` 属性（敏感控件仅向声明了 `isAccessibilityTool="true"` 的无障碍工具开放）。
   - **客户端缓存一致性保活（`requiredForCacheConsistency`）**：源码中有一个极易被忽略的设计——即便当前服务没有订阅某类事件（`clientWantsEvent == false`），只要该服务启用了节点缓存且事件属于 `AccessibilityCache.CACHE_CRITICAL_EVENTS_MASK`（如窗口状态切换、子树变化、滚动等会导致缓存脏读的事件），AMS **依然会跨进程下发该事件**，只是将参数 `serviceWantsEvent` 置为 `false`。`IAccessibilityServiceClientWrapper` 收到后仅用它刷新/失效 `AccessibilityCache`，而不触发开发者的 `onAccessibilityEvent()` 回调。
   - **通知节流与消抖（`mNotificationTimeout`）**：对应 XML 配置中的 `android:notificationTimeout`。当 `mNotificationTimeout > 0` 时，对于除 `TYPE_WINDOW_CONTENT_CHANGED` 以外的事件，`mPendingEvents` 只保留同一 `eventType` 的最新一条事件并延迟投递，自动丢弃间隔期内的冗余旧事件；而 `TYPE_WINDOW_CONTENT_CHANGED` 因包含不同 `contentChangeTypes` 子类型，在客户端 `ViewRootImpl` 侧已按 `ViewConfiguration.getSendRecurringAccessibilityEventsInterval()`（默认约 100ms）做过节流合并，服务端不再覆盖 `mPendingEvents` 以免丢失子类型标记。

#### 常见 `AccessibilityEvent` 类型与业务场景

| 常用 Event Type | 触发时机与座舱 / 系统级研发典型用途 |
| :--- | :--- |
| **`TYPE_WINDOW_STATE_CHANGED`** | **最常用于感知前台界面切换或弹窗出现**。当 Activity 切换、Dialog 弹出、PopupWindow 显示时触发，代表宏观焦点窗口的转移。 |
| **`TYPE_WINDOWS_CHANGED`** | 全局交互窗口集合发生增删、位置或层级变动时触发（需配置 `FLAG_RETRIEVE_INTERACTIVE_WINDOWS`），比 `WINDOW_STATE_CHANGED` 更底层，常用于监控分屏、悬浮窗或系统级 UI 变化。 |
| **`TYPE_VIEW_CLICKED` / `TYPE_VIEW_LONG_CLICKED`** | 用户点击或长按了任意应用的某个具体 `View` 时触发，常用于无侵入交互埋点或辅助操作跟随。 |
| **`TYPE_VIEW_FOCUSED`** | 某个控件获取输入或无障碍焦点时触发，对于车机旋钮（Rotary Controller）、方控按键或外接键盘的焦点态适配尤为关键。 |
| **`TYPE_WINDOW_CONTENT_CHANGED`** | **高频事件**。窗口内视图树发生节点增删、文本变更、可见性变化时触发。工程实践中务必限定包名或结合 `android:notificationTimeout` 与业务层防抖（Debounce），切勿在回调内无节制全量遍历整棵控件树。 |
| **`TYPE_VIEW_SCROLLED`** | `RecyclerView`、`ScrollView`、`ViewPager` 等可滚动容器滚动时触发，常用于车载“可见即可说”判断列表翻页后重新抓取屏幕可见热词。 |

---

## 4. 物理输入事件拦截与 `AccessibilityInputFilter` 责任链

当任意需要处理底层输入事件的无障碍特性被激活时，所有物理按键（`KeyEvent`）与触摸/指针运动事件（`MotionEvent`）在分发给前台应用窗口前，都会先进入 `AccessibilityInputFilter` 流水线。

### 4.1 Native 到 Java 的拦截、异步化与重注入闭环

物理输入事件从 Native `InputDispatcher` 拦截到最终消费或重新注入回系统的完整跨层路径分为四个阶段：

1. **底层钩子拦截（Interception）**：`InputDispatcher` 在正常派发前发现 `mInputFilterEnabled == true`，通过 `mPolicy->filterInputEvent()`（即 `NativeInputManager`）回调 Java 层 `InputManagerService.filterInputEvent(InputEvent, policyFlags)`。
2. **主线程异步入队（Asynchronous Handoff）**：`IMS.filterInputEvent()` 调用 `mInputFilter.filterInputEvent(event, policyFlags)`（父类 `android.view.InputFilter` 的 `final` 方法），将事件封装为 `MSG_INPUT_EVENT` 投递到运行在 `system_server` 主线程 Looper 上的 `InputFilter.H` 消息队列，随后 **`IMS.filterInputEvent()` 立即向 Native 返回 `false`**，指示 `InputDispatcher` 终止本次原生派发，从而避免 Java 层复杂手势状态机阻塞底层高优先级的 `InputDispatcher` 线程。
3. **准入过滤与责任链加工（Feature Processing）**：Handler 处理 `MSG_INPUT_EVENT` 触发 `AccessibilityInputFilter.onInputEvent()`，通过准入检查后送入 `EventStreamTransformation` 责任链识别手势、转换坐标或派发给无障碍服务。
4. **事件重注入（Re-injection）**：未被无障碍吞没的放行事件（或由双击等手势合成的普通点击事件）到达责任链末端，调用 `InputFilter.sendInputEvent()` -> `InputFilterHost.sendInputEvent()` -> JNI `injectInputEvent()`（附带 `WindowManagerPolicy.FLAG_FILTERED` 标记防止死循环二次拦截），重返 `InputDispatcher` 投递给目标应用窗口。

```mermaid
sequenceDiagram
    autonumber
    participant ID as InputDispatcher<br/>(Native)
    participant NIM as NativeInputManager<br/>(JNI)
    participant IMS as InputManagerService<br/>(Java)
    participant AIF as AccessibilityInputFilter<br/>(Java / InputFilter.H)
    participant Chain as EventStreamTransformation<br/>(TouchExplorer / Magnification 等)
    participant AMS as AccessibilityManagerService<br/>(Java)

    rect rgb(240, 248, 255)
    Note over ID, AIF: 1. Native 拦截与异步解耦入队
    ID->>NIM: filterInputEvent(event, policyFlags)
    NIM->>IMS: JNI: filterInputEvent(event, policyFlags)
    IMS->>AIF: oneway filterInputEvent() -> 投递 MSG_INPUT_EVENT
    IMS-->>NIM: 立即返回 false
    NIM-->>ID: 返回 false (InputDispatcher 放弃本次常规分发)
    end

    rect rgb(245, 255, 245)
    Note over AIF, Chain: 2. Handler 异步准入检查与责任链分发
    AIF->>AIF: handleMessage(MSG_INPUT_EVENT) -> onInputEvent()
    AIF->>AIF: 多设备互斥校验 & onInputEventInternal()
    AIF->>Chain: handleMotionEvent() / processKeyEvent()
    end

    rect rgb(255, 250, 240)
    Note over ID, AMS: 3 & 4. 责任链处理决策分支
    alt 路径 A：命中无障碍手势 / 被拦截监听消费 (Swallow)
        Chain->>AMS: onGesture() / notifyKeyEvent() / sendMotionEventToListeningServices()
        AMS->>AMS: 跨进程通知对应的 AccessibilityService
    else 路径 B：放行、坐标矩阵变换或动作转化后注回系统 (Pass-through / Transform)
        Chain->>AIF: 末端节点回调 AccessibilityInputFilter.onMotionEvent/onKeyEvent
        AIF->>IMS: super.sendInputEvent() -> InputFilterHost.sendInputEvent()
        IMS->>NIM: injectInputEvent(event, ..., policyFlags | FLAG_FILTERED)
        NIM->>ID: JNI 重新注入 InputDispatcher
        Note right of ID: 携带 FLAG_FILTERED 跳过二次过滤，<br/>正常派发至前台 App Window
    end
    end
```

---

### 4.2 事件准入判断逻辑 (`onInputEvent` -> `onInputEventInternal`)

当事件进入 `AccessibilityInputFilter.onInputEvent(InputEvent event, int policyFlags)` 时，系统会依次执行四道严密的**准入关卡**，避免无关事件污染手势状态机：

1. **多设备输入互斥校验（`Flags.handleMultiDeviceInput()` -> `shouldProcessMultiDeviceEvent`）**
   在车载多屏多触控设备或外接鼠标场景下，系统通过 `mLastActiveDeviceMotionEvent` 保证同一时刻仅跟踪一个活跃指针设备的连续手势流：
   - 若设备 A 正在进行滑动手势，设备 B 中途插队的 `ACTION_MOVE` / `ACTION_POINTER_DOWN` / `ACTION_UP` 会被直接拦截丢弃（返回 `false`）。
   - 若设备 B 发起全新的起始事件（`ACTION_DOWN` 或 `ACTION_HOVER_ENTER`），系统会先调用 `cancelMotion()` 为设备 A 合成一条 `ACTION_CANCEL`（或 `ACTION_HOVER_EXIT`）送入内部管线清理旧状态机，再正式切换跟踪设备 B。
2. **责任链空载与运动特性掩码检查**
   若当前没有任何显示器的处理器链（`mEventHandler.size() == 0`），或者当前收到的是 `MotionEvent` 但 `(mEnabledFeatures & FEATURES_AFFECTING_MOTION_EVENTS) == 0`（例如仅开启了实体按键过滤而未开启任何触控特性），则无需进入责任链，直接调用 `super.onInputEvent(event, policyFlags)` 原样重注入放行。
3. **事件流状态机获取与校验（`getEventStreamState`）**
   系统针对不同输入源维护了独立的状态机（`EventStreamState`）：通用运动事件状态机 `GenericMotionEventStreamState`、按 `displayId` 隔离的 `TouchScreenEventStreamState` 与 `MouseEventStreamState`，以及全局共享的 `KeyboardEventStreamState`。若事件源不在受管辖范围内（返回 `null`），或序列完整性校验未通过（如未收到 `ACTION_DOWN` 前孤立到达的后续事件），直接放行或忽略。
4. **`FLAG_PASS_TO_USER` 策略标记校验**
   检查 `(policyFlags & WindowManagerPolicy.FLAG_PASS_TO_USER) == 0`：若该事件在底层策略层已被判定为不传递给用户空间（例如息屏期间的系统底层事件），则直接调用 `super.onInputEvent` 放行，不做无障碍语义加工。

通过全部准入校验后，`MotionEvent` 会通过 `MotionEvent.obtain(event)` 克隆并送入目标 `displayId` 对应的责任链（`handleMotionEvent`）；而由于 `KeyEvent` 的 `displayId` 通常为 `-1`，所有按键统一交由 `DEFAULT_DISPLAY` 链头处理（`processKeyEvent`）。

---

### 4.3 `EventStreamTransformation` 责任链的动态组装与三大决策

#### 1. 头插法构建与真实执行顺序

在 `AccessibilityInputFilter.enableFeatures()` 中，系统通过 **`addFirstEventHandler(displayId, handler)`** 将启用的处理器逐个插入单向链表头部，而链表最末端固定指向 `AccessibilityInputFilter` 自身（`handler.setNext(this)`，其 `onMotionEvent`/`onKeyEvent` 直接调用 `sendInputEvent` 重注入回 `IMS`）。

由于采用**头插法（后添加的节点位于链头最先执行）**：
- **Per-Display 触摸/运动事件链**（在 `enableFeaturesForDisplay` 中按 `Autoclick` -> `TouchExplorer` -> `GenericMotionInterceptor` -> `Magnification` -> `MotionEventInjector` 顺序调用头插），运行时的**实际从前到后执行顺序**为：
  `MotionEventInjector` -> `MagnificationGestureHandler` -> `GenericMotionEventInterceptor` -> `TouchExplorer` -> `AutoclickController` -> `AccessibilityInputFilter (末端重注入)`
- **全局按键事件链**（在 `enableDisplayIndependentFeatures` 中挂载于 `DEFAULT_DISPLAY`），运行时的**实际从前到后执行顺序**为：
  `MagnificationKeyHandler` -> `MouseKeysInterceptor` -> `KeyboardInterceptor`（注：这些按键处理器继承自 `BaseEventStreamTransformation`，对 `MotionEvent` 默认直接透传给 `mNext`）。

#### 2. 核心责任链节点职责剖析

1. **`MotionEventInjector`（手势注入器）**
   - **装载条件**：`FLAG_FEATURE_INJECT_MOTION_EVENTS`（存在服务声明了 `android:canPerformGestures="true"`）。
   - **核心逻辑**：位于运动链最前端，用于执行 `AccessibilityService.dispatchGesture(GestureDescription, ...)` 下发的模拟手势指令，将笔画轨迹拆解为定时序列的 `MotionEvent` 注入下游链表。
2. **`MagnificationGestureHandler`（屏幕放大镜处理器）**
   - **装载条件**：启用了任意屏幕放大特性（如 `FLAG_FEATURE_CONTROL_SCREEN_MAGNIFIER`、`FLAG_FEATURE_MAGNIFICATION_SINGLE_FINGER_TRIPLE_TAP` 等），按模式实例化为 `FullScreenMagnificationGestureHandler` 或 `WindowMagnificationGestureHandler`。
   - **核心逻辑**：内部维护 `DetectingState`、`PanningScalingState` 等状态机。若识别到单指三击或放大态下的双指捏合拖拽，直接**吞没（Swallow）**物理事件并通过 `SurfaceControl` 缩放画面；若判定为普通触控操作且当前屏幕处于放大状态，则根据缩放倍率与偏移对物理坐标执行**逆向矩阵换算**（将屏幕物理坐标还原为放大前的应用逻辑坐标——**这也是调试日志中原本整数的触控坐标在重注入后变为浮点数的根源**），再调用 `super.onMotionEvent` 传给下一节点。
3. **通用运动事件拦截节点（`GenericMotionEventInterceptor`）**
   - **装载条件**：`FLAG_FEATURE_INTERCEPT_GENERIC_MOTION_EVENTS`（服务调用了 `AccessibilityServiceInfo.setMotionEventSources()`）。
   - **核心逻辑**：匹配指定输入源（如旋钮、游戏手柄、触控板等）的 `MotionEvent`，通过 `mAms.sendMotionEventToListeningServices(event)` 转发给监听服务；默认消费拦截该事件，除非有服务将其声明为仅观察模式（`mObservedMotionEventSources`）。
4. **`TouchExplorer`（触摸浏览 / 读屏核心引擎）**
   - **装载条件**：`FLAG_FEATURE_TOUCH_EXPLORATION`（服务声明并获批 `flagRequestTouchExplorationMode`）。
   - **核心逻辑**：盲人读屏模式的核心状态机。单指在屏幕上滑动时，拦截原始 `ACTION_MOVE`，将其转化为 `ACTION_HOVER_ENTER` / `HOVER_MOVE` / `HOVER_EXIT` 悬停探索事件以定位无障碍焦点并触发语音播报，同时通知 AMS 发送 `TYPE_TOUCH_EXPLORATION_GESTURE_START`；内置 `AccessibilityGestureDetector` 识别数十种单指折角与多指语义手势；当检测到单指快速双击时，执行**动作转化（Action Translation）**，在当前无障碍焦点控件中心合成点击动作或普通 `DOWN`/`UP` 序列注入下游。
5. **`AutoclickController`（自动悬停点击器）**
   - **装载条件**：`FLAG_FEATURE_AUTOCLICK`。
   - **核心逻辑**：服务于使用外接鼠标/头控设备但难以按下按键的用户，当 `ACTION_HOVER_MOVE` 光标在同一区域静止超过设定驻留阈值后，自动合成点击事件下发。
6. **`KeyboardInterceptor` 与 `MouseKeysInterceptor`（物理按键拦截与鼠标键）**
   - **装载条件**：分别为 `FLAG_FEATURE_FILTER_KEY_EVENTS` 与 `FLAG_FEATURE_MOUSE_KEYS`。
   - **核心逻辑**：`MouseKeysInterceptor` 支持将小键盘按键映射为鼠标指针移动与点击；`KeyboardInterceptor` 拦截所有 `KeyEvent`（对音量上下键会先调用 `InputManagerInternal.interceptKeyCombinationBeforeAccessibility` 留出系统组合键如“音量上+下切换无障碍快捷键”的判定延迟），随后调用 `mAms.notifyKeyEvent(event, policyFlags)` 交由 `KeyEventDispatcher` 跨进程分发，不再向链表下游透传原始按键。

#### 3. 责任链三种决策与工作流图解

综上所述，链上任意节点对流经的输入事件都会做出以下三种决策之一：**吞没/消费（Swallow）**、**修改/转化（Transform）** 或 **原样放行（Pass-through）**：

```mermaid
flowchart TD
    classDef sysjava fill:#ffe6cc,stroke:#333,stroke-width:1px;
    classDef ams fill:#d5e8d4,stroke:#333,stroke-width:1px;
    classDef handler fill:#dae8fc,stroke:#333,stroke-width:1px;
    classDef inject fill:#ffcccc,stroke:#333,stroke-width:2px,stroke-dasharray: 5 5;
    classDef check fill:#f9f2f4,stroke:#666,stroke-width:1px,stroke-dasharray: 5 5;

    subgraph FilterBase ["AccessibilityInputFilter 准入判断阶段"]
        direction TB
        Input["JNI: filterInputEvent -> MSG_INPUT_EVENT"]:::sysjava --> Check1{"多设备互斥校验<br/>shouldProcessMultiDeviceEvent"}:::check
        Check1 -- "非活跃设备插队 MOVE/UP" --> Drop(("直接丢弃"))
        Check1 -- "通过 (或合成 CANCEL 切换设备)" --> Check2{"处理链、FLAG_PASS_TO_USER<br/>与 EventStreamState 校验"}:::check
        Check2 -- "无需处理" --> Super["super.onInputEvent<br/>直接放行重注入"]:::sysjava
        Check2 -- "需处理 MotionEvent" --> Clone["MotionEvent.obtain<br/>克隆事件进入 Display 责任链"]:::ams
    end

    subgraph FilterChain ["EventStreamTransformation 运动事件责任链"]
        direction TB
        Clone --> InjectorNode["MotionEventInjector<br/>(模拟手势注入器)"]:::handler
        InjectorNode --> MagNode["MagnificationGestureHandler<br/>(屏幕放大镜)"]:::handler
        MagNode -- "命中三击/缩放手势" --> SwallowMag(("吞没并缩放画布"))
        MagNode -- "普通触摸 (若放大则逆矩阵换算坐标)" --> GenMotion["GenericMotionEventInterceptor<br/>(按需拦截指定输入源)"]:::handler
        GenMotion -- "放行" --> ExpNode["TouchExplorer<br/>(触摸浏览 / 手势识别)"]:::handler
        ExpNode -- "命中语义手势 / 悬停探索" --> SwallowExp(("消费并上报 AMS"))
        ExpNode -- "双击转化 / 双指透传 / 普通放行" --> AutoNode["AutoclickController<br/>(鼠标驻留自动点击)"]:::handler
        AutoNode -- "到达链尾 AccessibilityInputFilter" --> Sink["InputFilterHost.sendInputEvent"]:::inject
    end

    Sink -- "JNI: injectInputEvent(..., FLAG_FILTERED)" --> Dispatcher["InputDispatcher<br/>正常分发给前台 App Window"]:::sysjava
```

---

## 5. 全局按键、原始运动事件与语义手势的派发闭环

在智能座舱与系统定制场景中，开发者最关心的莫过于物理输入事件是如何在 `AccessibilityService` 中通过 `onKeyEvent`、`onMotionEvent` 与 `onGesture` 三个回调落地的。

### 5.1 全局按键监听与 500ms 异步超时机制 (`onKeyEvent` & `KeyEventDispatcher`)

许多车机应用通过继承 `AccessibilityService` 重写 `onKeyEvent(KeyEvent)` 来接管方向盘自定义实体按键或中控物理按键。结合 `IAccessibilityServiceClient.aidl` 与 `KeyEventDispatcher.java` 源码，其真实跨进程闭环如下：

```mermaid
sequenceDiagram
    autonumber
    box LightCyan System Server (Native)
    participant Disp as InputDispatcher
    end

    box LightYellow System Server (Java)
    participant IMS as InputManagerService
    participant Filter as AccessibilityInputFilter
    participant KeyInt as KeyboardInterceptor
    participant KED as KeyEventDispatcher (AMS)
    participant Conn as AccessibilityServiceConnection
    end

    box LightPink App Process (Accessibility Service)
    participant Wrapper as IAccessibilityServiceClientWrapper<br/>(Binder 线程)
    participant Main as MainExecutor<br/>(App 主线程)
    participant Service as MyAccessibilityService
    end

    Disp->>IMS: JNI: filterInputEvent(KeyEvent) -> 返回 false 中断原生分发
    IMS->>Filter: MSG_INPUT_EVENT -> processKeyEvent()
    Filter->>KeyInt: onKeyEvent(event, policyFlags)
    KeyInt->>KED: AMS.notifyKeyEvent() -> notifyKeyEventLocked()

    rect rgb(240, 248, 255)
    Note over KED, Conn: 1. 引用计数登记与 500ms 超时兜底保护
    KED->>KED: 创建 PendingKeyEvent (referenceCount = 目标服务数)
    KED->>KED: sendMessageDelayed(MSG_ON_KEY_EVENT_TIMEOUT, 500ms)
    KED->>Conn: onKeyEvent(cloneEvent, sequenceNumber)
    Conn->>Wrapper: oneway IPC: onKeyEvent(event, sequence)
    end

    rect rgb(255, 245, 245)
    Note over Wrapper, Service: 2. 切回主线程执行业务消费并异步回传结果
    Wrapper->>Main: mExecutor.execute()
    Main->>Service: boolean handled = onKeyEvent(event)
    Main->>Conn: oneway IPC: setOnKeyEventResult(handled, sequence)
    Conn->>KED: setOnKeyEventResult(this, handled, sequence)
    end

    rect rgb(235, 255, 235)
    Note over Filter, KED: 3. 汇总裁决：消费吞没 vs 超时/未消费重注入
    alt 任一服务在 500ms 内返回 handled == true
        KED->>KED: 标记 pendingEvent.handled = true，唤醒 PowerManager.userActivity
        Note right of KED: 引用归零后直接 recycle 丢弃事件，<br/>前台焦点 App 彻底收不到该按键
    else 所有服务均返回 false 或触发 500ms 超时
        KED->>Filter: 投递未消费按键 (附带 FLAG_PASS_TO_USER)
        Filter->>IMS: sendInputEvent() -> injectInputEvent(FLAG_FILTERED)
        IMS->>Disp: 重新注入 InputDispatcher 正常派发给焦点窗口
    end
    end
```

#### 核心源码深度剖析

1. **配置准入条件**
   并非所有无障碍服务都能收到 `onKeyEvent`。在 `AccessibilityServiceConnection.onKeyEvent()` 中，只有同时满足以下条件的服务才会进入派发列表：
   - 在 `accessibility-service.xml` 元数据中静态声明了 `android:canRequestFilterKeyEvents="true"`（对应 `CAPABILITY_CAN_REQUEST_FILTER_KEY_EVENTS` 能力位）；
   - 在 XML 的 `accessibilityFlags` 或运行时 `AccessibilityServiceInfo.flags` 中激活了 `FLAG_REQUEST_FILTER_KEY_EVENTS`。
2. **为什么不采用同步阻塞 Binder 获取 `boolean` 返回值？**
   查看 `IAccessibilityServiceClient.aidl` 可知，`void onKeyEvent(in KeyEvent event, int sequence)` 是 **`oneway` 单向异步调用**，并没有直接返回 `boolean`！原因在于：如果 `system_server` 同步阻塞等待第三方 App 返回按键消费结果，一旦该 App 主线程卡死，整个系统的按键管线就会彻底瘫痪。
   因此，AOSP 引入了精巧的 **`KeyEventDispatcher` 异步对账与超时回退机制**：
   - 派发前，`KeyEventDispatcher` 以按键的 `sequenceNumber` 为凭据构造 `PendingKeyEvent`，记录派发给了多少个无障碍服务（`referenceCount`），同时向 `mKeyEventTimeoutHandler` 投递一条 **500ms 延迟消息（`ON_KEY_EVENT_TIMEOUT_MILLIS = 500`）**。
   - App 进程在主线程执行完 `AccessibilityService.onKeyEvent(event)` 拿到布尔结果后，由 `IAccessibilityServiceClientWrapper` 通过上行通道回调 `connection.setOnKeyEventResult(result, sequence)`。
   - 若任一服务在 500ms 内回报 `true`，`pendingEvent.handled` 被置为 `true`，待所有服务回执收齐（或超时到达使 `referenceCount` 归零）后，该按键直接回收销毁——这就是**车机方向盘按键强制重映射**拦截原生按键的底层闭环。
   - 反之，若所有服务均返回 `false`，或者某个无障碍服务发生主线程卡顿超过 **500ms** 仍未回执，`MSG_ON_KEY_EVENT_TIMEOUT` 会强制清零剩余引用，将该按键重新发回 `AccessibilityInputFilter` 调用 `sendInputEvent` 注入 `InputDispatcher`，确保慢服务绝不会卡死系统物理按键。

---

### 5.2 原始运动事件监听闭环 (`onMotionEvent` & `TouchInteractionController`)

对于原始 `MotionEvent`（包含精确物理坐标的按下、移动、抬起或旋钮/触控板滚动），AOSP 提供了两条源码级派发路径，统一汇入 `AMS.sendMotionEventToListeningServices(MotionEvent)` -> `AccessibilityServiceConnection.notifyMotionEvent()` -> `IAccessibilityServiceClientWrapper.onMotionEvent()` -> `AccessibilityService.sendMotionEventToCallback(event)`：

1. **通用运动事件拦截（`AccessibilityService.onMotionEvent(MotionEvent)`，Android 14 / API 34+ 正式公开）**
   - 服务在运行期调用 `AccessibilityServiceInfo.setMotionEventSources(sources)`（例如指定 `InputDevice.SOURCE_MOUSE`、`SOURCE_ROTARY_ENCODER` 或在未开启触摸浏览时指定 `SOURCE_TOUCHSCREEN`）并通过 `setServiceInfo()` 提交。
   - AMS 在 `updateInputFilter` 中检测到 `mGenericMotionEventSources != 0`，自动挂载 `FLAG_FEATURE_INTERCEPT_GENERIC_MOTION_EVENTS` 拦截节点，将匹配输入源的 `MotionEvent` 拦截并通过下行通道回调至 `AccessibilityService.onMotionEvent(@NonNull MotionEvent event)`。
   - **源码限制注意**：若系统中已有任意服务开启了 `FLAG_REQUEST_TOUCH_EXPLORATION_MODE`，触摸屏事件将由 `TouchExplorer` 接管，此时 `onMotionEvent` 不会通过通用拦截分支接收触摸屏事件。
2. **触摸屏手势自研接管（`TouchInteractionController` / `serviceDetectsGestures`）**
   - 对于需要自行用算法解析原始多点触控轨迹的读屏或车载全局手势服务，可通过开启 `FLAG_REQUEST_TOUCH_EXPLORATION_MODE` 并调用 `TouchInteractionController`（底层对应 `setServiceDetectsGesturesEnabled(displayId, true)` 与 `FLAG_SEND_MOTION_EVENTS`）。
   - 此时 `TouchExplorer` 不再使用内置的 `AccessibilityGestureDetector` 越俎代庖，而是直接调用 `mAms.sendMotionEventToListeningServices(rawEvent)` 将原始 `MotionEvent` 转发给服务端的 `TouchInteractionController.Callback.onMotionEvent(MotionEvent)`；服务识别后可反向调用 `requestTouchExploration()`、`requestDragging()` 或 `performClick()` 驱动底层 `TouchExplorer` 执行对应状态转换。

---

### 5.3 语义手势识别与派发闭环 (`onGesture` & 预定义 `GESTURE_*` 体系)

除了直接处理原始坐标点外，无障碍框架在服务端 `frameworks/base/services/accessibility/gestures/` 目录下内置了完整的轨迹识别引擎（`AccessibilityGestureDetector` / `TouchExplorer`），能将复杂滑动与敲击转化为标准语义手势 ID（`AccessibilityGestureEvent`）。

#### 1. 预定义无障碍手势分类清单

根据 `AccessibilityService.java` 中的常量定义，系统原生支持识别的标准手势分为四大类：
- **单指四向基础滑动**：`GESTURE_SWIPE_UP` (1)、`GESTURE_SWIPE_DOWN` (2)、`GESTURE_SWIPE_LEFT` (3)、`GESTURE_SWIPE_RIGHT` (4)。
- **单指双向折角滑动（12 种 L 型/往返手势）**：如 `GESTURE_SWIPE_UP_AND_LEFT` (13，常用于返回桌面)、`GESTURE_SWIPE_DOWN_AND_RIGHT` (16，TalkBack 打开全局菜单) 等 12 种正交折返组合。
- **单指双击与双击长按**：`GESTURE_DOUBLE_TAP` (17)、`GESTURE_DOUBLE_TAP_AND_HOLD` (18，需启用 `flagServiceHandlesDoubleTap` 才会派发给服务而非在底层直接转化为点击）。
- **多指滑动、敲击与长按（Android 11+ 引入，需额外配置 `flagRequestMultiFingerGestures`）**：
  - 多指四向滑动：双指、三指、四指的上/下/左/右滑动（如 `GESTURE_3_FINGER_SWIPE_DOWN` (30)）。
  - 多指多次敲击：双指、三指、四指的单次/双次/三次敲击（如 `GESTURE_3_FINGER_TRIPLE_TAP` (24)）。
  - 多指敲击并长按：如 `GESTURE_2_FINGER_DOUBLE_TAP_AND_HOLD` (40)。

> [!IMPORTANT]
> **为什么没有“单指三击放大”或“双指捏合缩放”的 `GESTURE_*` 常量？**
> 回顾 4.3 节的责任链顺序：`MagnificationGestureHandler` 位于 `TouchExplorer` 的**上游**。当用户触发单指三击或双指捏合时，事件在放大镜节点阶段就已经被系统内部直接吞没并用于缩放 `SurfaceControl` 了，根本不会流转到下游的 `TouchExplorer`，因此也不会作为 `AccessibilityGestureEvent` 暴露给应用层。

#### 2. 手势派发的严苛条件与源码链路

底层识别出上述手势后，要成功回调到开发者的 `AccessibilityService.onGesture()`，必须同时满足三项条件：
1. **必须夺取触控探索权**：服务必须在配置中声明 `flagRequestTouchExplorationMode`（若需多指手势还须声明 `flagRequestMultiFingerGestures`），否则 `TouchExplorer` 根本不会被挂载到 `AccessibilityInputFilter` 责任链中。
2. **满足物理轨迹几何阈值**：滑动距离必须超过 `ViewConfiguration.getScaledTouchSlop()`，且速度、驻留时间与折角角度符合 `GestureMatcher` 状态机阈值。
3. **未被上游节点拦截消费**：未被前置的 `MagnificationGestureHandler` 消费。

当 `AccessibilityGestureDetector` 判定手势匹配完成时，完整的源码调用栈如下：
1. 调用 `TouchExplorer.onGestureCompleted(AccessibilityGestureEvent gestureEvent)`。
2. 上报至核心枢纽 `AMS.onGesture(gestureEvent)` -> `notifyGestureLocked(gestureEvent, isDefault = false)`（优先派发给非默认的最后开启服务，若未处理再尝试 `isDefault = true` 的默认服务）。
3. 匹配到启用了 `mRequestTouchExplorationMode` 的目标连接后，调用 `AccessibilityServiceConnection.notifyGesture(gestureEvent)`。
4. 经由 `oneway` Binder 接口调用服务进程的 `IAccessibilityServiceClientWrapper.onGesture(gestureEvent)`。
5. 通过 `MainExecutor` 切换到主线程，最终回调开发者重写的 **`AccessibilityService.onGesture(@NonNull AccessibilityGestureEvent gestureEvent)`**（内部默认兼容调用旧版 `onGesture(int gestureId)`），开发者即可根据 `gestureEvent.getGestureId()` 与 `gestureEvent.getDisplayId()` 执行针对特定屏幕的切歌、全局返回或语音唤醒等业务逻辑。
