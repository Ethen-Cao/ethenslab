+++
title = "Android 显示系统架构：DisplayManagerService 与 SurfaceFlinger 双层显示管理机制"
date = 2026-10-12
draft = false
description = "围绕物理显示生命周期与逻辑合成路由两层职责，梳理 DMS、WMS、SurfaceFlinger、CompositionEngine、高通 SDM HWC 及 Linux DRM/KMS 的端到端显示管理机制。"
url = "/android-dev/display/android_display_subsystem_wiki/"
categories = ["图形与显示机制"]
tags = ["Android", "DisplayManagerService", "SurfaceFlinger", "CompositionEngine", "HWC", "Qualcomm SDM", "AAOS"]
ShowToc = true
+++

在 Android 显示子系统中，显示管理连接着上层窗口布局与底层硬件扫描输出：上层 [WindowManagerService](windowmanagerservice.md)（WMS）决定窗口归属哪块逻辑屏幕，下层 Hardware Composer（HWC）调度哪条硬件扫描管线（Pipeline）向物理面板输出像素，中间的抽象映射、策略仲裁与状态同步全部由 **`DisplayManagerService`（DMS）** 与 **[`SurfaceFlinger`](surfaceflinger-composition.md)（SF）** 协同完成。

本文覆盖 Android 10 至 Android 14+ 架构演进，适用于通用手机/平板、折叠屏（Foldable）、Android Automotive OS（AAOS）车载多屏，以及搭载高通 Snapdragon Display Manager（SDM）的座舱芯片平台。

## 端到端架构与双层职责

从应用窗口挂载到底层显示控制器（DPU）扫描输出，整个显示管理栈跨越五个技术层级：

```mermaid
flowchart TD
    classDef java fill:#e8f4fd,stroke:#3b82f6,stroke-width:1px,color:#1e3a8a;
    classDef dms fill:#fef3c7,stroke:#d97706,stroke-width:1px,color:#78350f;
    classDef native fill:#e0f2fe,stroke:#0284c7,stroke-width:1px,color:#0c4a6e;
    classDef hal fill:#ede9fe,stroke:#7c3aed,stroke-width:1px,color:#4c1d95;
    classDef kernel fill:#dcfce7,stroke:#16a34a,stroke-width:1px,color:#14532d;

    subgraph AppWMS ["应用与窗口管理层 (Java)"]
        direction TB
        App["Application / ViewRootImpl"]:::java -->|"请求挂载窗口"| WMS["WindowManagerService (WMS)"]:::java
        WMS --> RWC["RootWindowContainer → DisplayContent<br/>(每个逻辑屏独立的窗口树)"]:::java
        WMS --> SetLS["SurfaceControl.setLayerStack(windowLayerStack)"]:::java
    end

    subgraph DMSLayer ["显示策略中枢：DisplayManagerService (Java)"]
        direction TB
        DMS["DisplayManagerService"]:::dms
        DMS --> LDM["LogicalDisplayMapper<br/>DisplayGroup 0 (Driver): LogicalDisplay 0 (中控) / 2 (仪表)<br/>DisplayGroup 1 (Passenger): LogicalDisplay 1 (副驾)"]:::dms
        DMS --> Repo["DisplayDeviceRepository & DisplayAdapters<br/>LocalDisplayAdapter / VirtualDisplayAdapter / WifiDisplayAdapter"]:::dms
        DMS --> DMD["DisplayModeDirector<br/>(60/120Hz 刷新率与分辨率投票仲裁)"]:::dms
        DMS --> DPC["DisplayPowerController<br/>(DisplayPowerState / PhotonicModulator / ColorFade)"]:::dms
    end

    subgraph SFLayer ["合成核心：SurfaceFlinger & CompositionEngine (Native)"]
        direction TB
        SF["SurfaceFlinger<br/>mDisplays: map&lt;IBinder, sp&lt;DisplayDevice&gt;&gt;"]:::native
        DD["DisplayDevice (Native 端点)<br/>持有 displayToken / DisplayId / PowerMode / ActiveMode<br/>聚合 shared_ptr&lt;compositionengine::Display&gt;"]:::native
        Out["compositionengine::Output (合成输出基类)<br/>Output::State.layerStack / Viewport &amp; Projection 矩阵 / RenderSurface"]:::native
        Layer["Layer (窗口缓冲图层)"]:::native
        OL["OutputLayer<br/>(Layer 在目标 Output 上的投影实例)"]:::native

        SF --> DD
        DD -->|"is-a (Display 继承 Output)"| Out
        Out -->|"Layer.layerStack == Output.layerStack"| OL
        Layer --> OL
    end

    subgraph HALLayer ["硬件合成器与高通 SDM HAL 层"]
        direction TB
        HWC["HWComposer (SF 侧管理类)"]:::hal -->|"AIDL / HIDL IComposerClient"| Aidl["AidlComposer (BnComposer)"]:::hal
        Aidl --> CM["ConcurrencyMgr (SDM 单例中枢)"]:::hal
        CM --> Builder["SDMDisplayBuilder → DisplayBuiltIn → DPUMultiCore (Mux)"]:::hal
        CM --> Core["CoreImpl → HWInfoInterface (/dev/dri/card0)"]:::hal
        Builder --> HWDRM["HWPeripheralDRM → HWDeviceDRM::Init()"]:::hal
    end

    subgraph KernelLayer ["内核驱动与显示硬件"]
        direction TB
        DRM["Linux DRM/KMS 驱动 (msm_drm / DPU Driver)<br/>DPU 硬件扫描引擎 → 物理面板 (DSI-0 仪表 / DP-0 中控 / DP-1 副驾)"]:::kernel
    end

    SetLS --> Layer
    DMSLayer -->|"SurfaceControl.Transaction<br/>setDisplayLayerStack / setDisplayProjection / setDisplayPowerMode"| SFLayer
    OL -->|"提交合成计划与显示模式"| HWC
    HWDRM -->|"DRM/KMS IOCTL"| DRM
    Core -->|"探测 DRM Caps"| DRM
```

纵观上述链路，Android 对“Display”的管理明确划分为两个不可混用的语义层级：

| 语义层级 | 核心关注点 | 核心实体 | 职责边界 |
| :--- | :--- | :--- | :--- |
| **物理设备管理**<br>*(Physical Management)* | 硬件存在性与物理生命周期 | `HWComposer::Display`<br>`PhysicalDisplayId`<br>`DisplayDevice` (Native)<br>`DisplayAdapter` | 感知屏幕热插拔、解析 EDID 与物理端口号、建立 Composer HAL 会话、控制物理通断电与背光、调度硬件 VSync 节拍。 |
| **逻辑映射与合成路由**<br>*(Logical & Composition)* | 窗口内容到输出通道的路由 | `LogicalDisplay`<br>`DisplayGroup`<br>`LayerStack`<br>`compositionengine::Output`<br>`OutputLayer` | 分配全局 `displayId`、划定多用户 `DisplayGroup` 边界、维护 `layerStack` 路由标记、过滤参与合成的图层，并执行视口投影（Projection）以支撑多屏、镜像与折叠屏切换。 |

## 物理显示设备与生命周期

### 硬件端口感知与 `PhysicalDisplayId` 编码

在硬件电路上，多块物理屏幕分别接入 SoC 的不同显示接口（如 DSI-0、DP-0、HDMI）。自 Android 10 起，系统不再使用简单的递增整数标识物理屏幕，而是采用 64 位的 `PhysicalDisplayId` 作为物理显示设备的稳定身份凭证。

`PhysicalDisplayId` 的二进制位段编码了两部分硬件特征：
- **Port ID（端口号，8 bit）**：由底层 DRM Connector ID 决定，直接对应硬件物理插槽。在车载多屏场景下，Port ID 决定了线束接往仪表屏、中控屏还是副驾娱乐屏。
- **EDID Model / Serial Hash**：基于显示器固件 EDID 计算的模型与序列号哈希，用于区分显示器厂商与面板批次。

### 热插拔与设备注册全链路

当物理屏幕插入或系统启动扫描硬件端口时，连接事件从 Linux DRM/KMS 驱动自底向上穿透 HAL、SurfaceFlinger 与 DMS，最终在 WMS 中建立窗口容器：

```mermaid
sequenceDiagram
    autonumber
    participant DPU as Linux DRM/KMS
    participant HWC as Composer HAL
    participant SF as SurfaceFlinger
    participant LDA as LocalDisplayAdapter
    participant DMS as DisplayManagerService
    participant LDM as LogicalDisplayMapper
    participant WMS as WindowManagerService

    DPU->>HWC: 硬件中断 / uevent
    HWC->>SF: IComposerCallback::onHotplug(hwDisplayId, Connected)
    Note over SF: HWComposer 创建 HWC2::Display<br/>构建 Native DisplayDevice 并写入 mDisplays
    SF->>LDA: DisplayEventReceiver.onHotplug(physicalDisplayId, connected)
    LDA->>LDA: 创建 LocalDisplayDevice (持有 displayToken)
    LDA->>DMS: sendDisplayDeviceEventLocked(device, ADDED)
    DMS->>LDM: onDisplayDeviceAdded(device)
    Note over LDM: 匹配布局策略，分配逻辑 displayId 与专属 layerStack
    LDM->>DMS: 创建 LogicalDisplay 实例并触发 ADDED 事件
    DMS->>SF: SurfaceControl.Transaction<br/>setDisplayLayerStack(token, layerStack)<br/>setDisplayProjection(token, orient, rect...)
    DMS->>WMS: DisplayManagerInternal.DisplayListener.onDisplayAdded(displayId)
    WMS->>WMS: 创建 DisplayContent(displayId) 构建独立窗口树
    DMS->>DMS: 广播 ACTION_DISPLAY_ADDED
```

### DMS 内部流转与 `LogicalDisplay` 创建

聚焦 Java 框架内部，`DisplayManagerService` 从服务启动探测硬件到通知 WMS 建立窗口树，通过两级 Handler 消息完成锁隔离与异步通知：

```mermaid
sequenceDiagram
    autonumber
    participant SS as SystemServer
    participant DMS as DisplayManagerService
    participant Handler as DMS Handler
    participant LDA as LocalDisplayAdapter
    participant SC as SurfaceControl
    participant Repo as DisplayDeviceRepository
    participant LDM as LogicalDisplayMapper
    participant WMS as WindowManagerService
    participant Root as RootWindowContainer

    SS->>DMS: onStart()
    DMS->>Handler: sendEmptyMessage(MSG_REGISTER_DEFAULT_DISPLAY_ADAPTERS)
    Handler->>DMS: registerDefaultDisplayAdapters()
    DMS->>LDA: new LocalDisplayAdapter() & register()
    activate LDA
    LDA->>SC: SurfaceControl.getPhysicalDisplayIds()
    SC-->>LDA: physicalDisplayIds[]
    loop 遍历每个物理屏幕
        LDA->>LDA: new LocalDisplayDevice(physicalDisplayId)
        LDA->>DMS: sendDisplayDeviceEventLocked(device, DISPLAY_DEVICE_EVENT_ADDED)
    end
    deactivate LDA
    DMS->>Repo: onDisplayDeviceEvent(device, ADDED)
    activate Repo
    Repo->>Repo: addDisplayDeviceLocked(device)
    Repo->>LDM: onDisplayDeviceAdded(device)
    deactivate Repo
    activate LDM
    LDM->>LDM: createNewLogicalDisplayLocked(device, displayId)
    LDM->>LDM: applyLayoutLocked() & updateLogicalDisplaysLocked()
    LDM->>DMS: onLogicalDisplayEventLocked(display, LOGICAL_DISPLAY_EVENT_ADDED)
    deactivate LDM
    DMS->>DMS: handleLogicalDisplayAddedLocked(display)
    DMS->>Handler: sendEmptyMessage(MSG_DELIVER_DISPLAY_EVENT)
    Handler->>DMS: deliverDisplayEvent(displayId, EVENT_DISPLAY_ADDED)
    DMS->>WMS: DisplayListener.onDisplayAdded(displayId)
    activate WMS
    WMS->>Root: mRoot.getDisplayContentOrCreate(displayId)
    Root-->>WMS: new DisplayContent(displayId, ...)
    deactivate WMS
```

`SystemServer` 调用 `DMS.onStart()` 后，DMS 先向内部 Handler 投递 `MSG_REGISTER_DEFAULT_DISPLAY_ADAPTERS`，异步执行 `registerDefaultDisplayAdapters()` 注册 `LocalDisplayAdapter`。适配器初始化时通过 `SurfaceControl.getPhysicalDisplayIds()` 枚举底层已就绪的物理屏，为每块屏幕获取 SurfaceFlinger 侧的 `displayToken` 并封装为 `LocalDisplayDevice`，随后发出 `DISPLAY_DEVICE_EVENT_ADDED`。

该事件先进入设备仓储 `DisplayDeviceRepository`（`addDisplayDeviceLocked`）统一登记活跃的物理/虚拟显示设备，再经监听器转发至 `LogicalDisplayMapper`。映射器调用 `createNewLogicalDisplayLocked()` 创建 `LogicalDisplay`，结合当前设备形态（DeviceState）执行 `applyLayoutLocked()` 与 `updateLogicalDisplaysLocked()`，并向 DMS 回调 `LOGICAL_DISPLAY_EVENT_ADDED`。

为避免在持有 DMS 内部同步锁 `mSyncRoot` 的情况下直接跨服务调用 WMS 引发死锁，DMS 在 `handleLogicalDisplayAddedLocked()` 更新完底层 `SurfaceControl` 事务后，再次向 Handler 发送 `MSG_DELIVER_DISPLAY_EVENT` 异步消息。切出锁作用域后，`deliverDisplayEvent()` 通知所有注册的 `DisplayListener`；WMS 收到 `onDisplayAdded(displayId)` 回调，通过 `mRoot.getDisplayContentOrCreate(displayId)` 为该逻辑屏创建独立的窗口树根节点 `DisplayContent`（详见 [WindowManagerService 解析](windowmanagerservice.md)）。

### SurfaceFlinger Native 显示实体

在 Native 层，`SurfaceFlinger` 不直接读写底层驱动节点，而是通过三层对象隔离协议、状态与硬件调用：

- **`HWComposer`**：内部维护 `mDisplayData`（`std::map<hal::HWDisplayId, HWC2::Display>`），负责将合成计划转化为 Composer HAL 的 `validateDisplay` 与 `presentDisplay` 调用。
- **`DisplayDevice`（Native）**：代表 SurfaceFlinger 视角下的一个完整显示端点。它持有一个匿名 Binder 令牌 `displayToken`，记录当前端点的电源模式（`PowerMode`）、活动显示模式（`DisplayMode`，如 `3840x2160@60Hz`）与色彩空间，并在内部持有合成引擎实例 `std::shared_ptr<compositionengine::Display>`。
- **`SurfaceFlinger::mDisplays`**：全局映射表 `std::map<IBinder, sp<DisplayDevice>>`。DMS 通过 `SurfaceControl.Transaction` 下发的 `LayerStack`、投影矩形和电源指令，均以 `displayToken` 为键在此表中定位目标 `DisplayDevice`。

## 逻辑映射与合成路由：LayerStack、Output 与 OutputLayer

物理设备就绪后，窗口画面如何准确投递到目标输出端，取决于 `LogicalDisplay`、`LayerStack`、`compositionengine::Output` 与 `OutputLayer` 之间的绑定与过滤关系。

### 核心实体拓扑与 `Output` 抽象

```mermaid
flowchart TD
    classDef logical fill:#fef3c7,stroke:#d97706,stroke-width:1px,color:#78350f;
    classDef comp fill:#e0f2fe,stroke:#0284c7,stroke-width:1px,color:#0c4a6e;
    classDef hal fill:#ede9fe,stroke:#7c3aed,stroke-width:1px,color:#4c1d95;

    LD["LogicalDisplay<br/>(窗口逻辑参考系，持有 displayId)"]:::logical -->|"分配"| LS["LayerStack<br/>(32 位路由标签)"]:::logical
    LS -->|"WMS 标记窗口图层"| Layer["Layer<br/>(应用窗口图形缓冲)"]:::comp
    LS -->|"DMS 绑定输出端"| Output["compositionengine::Output<br/>(抽象合成目标)"]:::comp
    Layer -->|"Layer.layerStack == Output.layerStack"| OL["OutputLayer<br/>(图层在该 Output 上的投影实例)"]:::comp
    Output --> OL
    OL -->|"提交硬件叠加或 GPU 合成"| HWC["HWComposer / HWC Layer"]:::hal
```

Android 10 引入 `libcompositionengine` 后，将“显示设备属性”与“图像合成管线”拆分为继承与组合关系：
- **`compositionengine::Output`** 是纯粹的合成输出抽象，维护像素边界（`displayBounds`）、逻辑坐标裁剪区（`layerStackSpaceRect`）、旋转缩放变换矩阵（`transform`）以及当前监听的 `layerStack`，自身并不关心后端接的是物理面板还是虚拟录屏 Buffer。
- **`compositionengine::Display`** 继承自 `Output`（`class Display : public Output`），在其基础上补充了物理屏专属的 `HWComposer` 引用、硬件 `DisplayId` 与色彩变换矩阵。
- **`DisplayDevice`** 通过组合持有 `std::shared_ptr<compositionengine::Display>`：外层 `DisplayDevice` 管理设备状态，内核 `Output` 承载实际的图层筛选与帧缓冲输出。

### `LayerStack` 与 `displayId` 的解耦

在单屏或常规独立多屏下，很容易认为 `layerStack` 就是 `displayId`。查看 `LogicalDisplayMapper.java` 的默认分配逻辑，两者数值上确实常常相等：

```java
// frameworks/base/services/core/java/com/android/server/display/LogicalDisplayMapper.java
private LogicalDisplay createNewLogicalDisplayLocked(DisplayDevice device, int displayId) {
    final int layerStack = assignLayerStackLocked(displayId);
    final LogicalDisplay display = new LogicalDisplay(displayId, layerStack, device);
    // ...
    return display;
}

private int assignLayerStackLocked(int displayId) {
    // "Layer stacks are just unique integers. We assign them to match
    //  the logical display id since that's easy and convenient."
    return displayId;
}
```

对于普通主屏（`displayId = 0`）、独立外接屏（`displayId = 1`）或副驾屏（`displayId = 2`），DMS 直接复用了 `displayId` 作为 `layerStack` 编号。但在架构语义与生命周期上，二者分属不同子系统，必须严格解耦：

| 对比维度 | `displayId`（逻辑显示 ID） | `layerStack`（图层栈 ID） |
| :--- | :--- | :--- |
| **所属子系统** | Java Framework / WMS / 应用运行环境 | Native C++ / SurfaceFlinger / `CompositionEngine` |
| **职责类比** | “房间号”（决定 Activity 与窗口挂载在哪里） | “信号频道号”（决定输出端采集哪路窗口画面） |
| **关联状态** | 窗口层级树、输入焦点、屏幕尺寸与 DPI、多用户 `UserId` 隔离 | 图层 Buffer 筛选、可见区域裁剪、HWC Overlay 叠加 |
| **变更开销** | 与 WMS `DisplayContent` 生命周期强绑定，创建与销毁成本高 | 仅是 32 位无符号整型标记，可在不同 `Output` 间低开销动态改绑 |

这种解耦使上层应用与 WMS 窗口树能够锚定稳定的 `displayId`，而底层 SurfaceFlinger 无需感知复杂的窗口策略或多用户状态，仅凭整型比对即可路由画面。在以下三类典型场景中，`displayId` 与 `layerStack` 会明确分离：

1. **屏幕镜像与系统录屏（`VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR`）**
   调用 `DisplayManager.createVirtualDisplay()` 录屏或投屏时，系统为虚拟屏分配新的逻辑 ID（如 `displayId = 3`）。若携带 `VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR` 标志，DMS 会将该虚拟屏 `Output` 绑定的图层栈设为 **`layerStack = 0`** 而非 `3`。此时 `displayId (3) != layerStack (0)`，物理主屏与虚拟录屏 `Output` 同时监听 `layerStack 0`，主屏窗口画面无需拷贝窗口树即可同步输出至录屏 Surface。
2. **折叠屏内外屏无缝切换（Foldable Redirection）**
   折叠屏在内大屏与外小屏之间切换时，逻辑主屏始终维持 `displayId = 0` 与 `layerStack = 0` 不变，DMS 仅将 `layerStack 0` 从外屏 `displayToken` 解绑并重绑至内屏 `displayToken`。因此 `layerStack` 本质上是一条可跨物理端点迁移的数据总线。
3. **灭屏与瞬态切换防闪保护（`BLANKED_LAYER_STACK`）**

> [!NOTE]
> 在 `LogicalDisplay.configureDisplayLocked()` 中，当物理屏幕进入休眠灭屏或处于切换过渡态时，DMS 会执行：
> ```java
> device.setLayerStackLocked(t, isBlanked ? BLANKED_LAYER_STACK : mLayerStack);
> ```
> 其中 `BLANKED_LAYER_STACK` 为 `0xFFFFFFFF`（`-1`）。此时逻辑屏的 `displayId` 仍为 `0`，但底层 `Output` 监听的 `layerStack` 被临时切到无效值 `-1`，确保 SurfaceFlinger 在灭屏期间不会将任何窗口图层误合成上屏，规避唤醒/休眠瞬间的残影闪烁。

### 空间路由与 `OutputLayer` 具象化

窗口画面不串屏依赖上下游的双向配对：WMS 在将窗口放入某块逻辑屏时调用 `SurfaceControl.setLayerStack(windowLayerStack)` 为 `Layer` 打标；DMS 在配置屏幕时调用 `SurfaceControl.setDisplayLayerStack(displayToken, layerStack)` 更新目标 `Output::State.layerStack`。

在每一帧合成准备阶段（`calculateOutputLayerState`），`CompositionEngine` 遍历所有可见 `Layer` 与已注册的 `Output`，只要满足 `Layer.layerStack == Output.layerStack`，就会为这对组合创建或复用一个 **`OutputLayer`** 实例。`OutputLayer` 保存了该 `Layer` 在当前 `Output` 坐标系下的绝对显示矩形、可见裁剪区、局部透明度与 Z 序，并据此决策走 **Device Composition（HWC 硬件图层叠加）** 还是回退至 **Client Composition**（交由 [RenderEngine](renderengine.md) 执行 GPU 合成回写，完整帧流转参见 [Android SurfaceFlinger 深度解析](surfaceflinger-composition.md)）。

## 多屏拓扑映射模式

### 车载独立多屏与 `DisplayGroup`

智能座舱通常由单颗 SoC 同时驱动液晶仪表（Cluster）、中控主屏（Center Console）与副驾娱乐屏（Passenger Screen）。仅靠独立的 `LogicalDisplay` 仍不足以解决两个车载核心诉求：
- **跨屏弹窗与业务安全隔离**：防止副驾音视频应用的弹窗或新启动 Activity 越界跳到中控屏，遮挡主驾导航或 ADAS 告警。WMS 以 `DisplayGroup` 为边界约束 Activity 路由，默认禁止跨组跳转。
- **多乘员多用户并发（Concurrent Multi-User）**：主驾（如 `User 0`）与副驾（如 `User 10`）需要同时独立登录不同账号。系统将 `DisplayGroup` 与乘员区 `UserId` 绑定，每个显示组拥有独立的 SystemUI、Launcher 与应用运行空间。

```mermaid
flowchart BT
    classDef hw fill:#dcfce7,stroke:#16a34a,stroke-width:1px,color:#14532d;
    classDef sf fill:#e0f2fe,stroke:#0284c7,stroke-width:1px,color:#0c4a6e;
    classDef dms fill:#fef3c7,stroke:#d97706,stroke-width:1px,color:#78350f;
    classDef wms fill:#e8f4fd,stroke:#3b82f6,stroke-width:1px,color:#1e3a8a;

    P0["Port 0 (DSI-0 仪表)"]:::hw --> DD2["DisplayDevice 2 → Output 2"]:::sf
    P1["Port 1 (DP-0 中控)"]:::hw --> DD0["DisplayDevice 0 → Output 0"]:::sf
    P2["Port 2 (DP-1 副驾)"]:::hw --> DD1["DisplayDevice 1 → Output 1"]:::sf

    DD2 -->|"LayerStack 2"| LD2["LogicalDisplay 2 (displayId=2)"]:::dms
    DD0 -->|"LayerStack 0"| LD0["LogicalDisplay 0 (displayId=0)"]:::dms
    DD1 -->|"LayerStack 1"| LD1["LogicalDisplay 1 (displayId=1)"]:::dms

    LD0 & LD2 --> DG0["DisplayGroup 0 (Primary / User 0 主驾)"]:::dms
    LD1 --> DG1["DisplayGroup 1 (Secondary / User 10 副驾)"]:::dms

    DG0 --> DC0["WMS DisplayContent (0) / (2)<br/>中控与仪表窗口树"]:::wms
    DG1 --> DC1["WMS DisplayContent (1)<br/>副驾娱乐窗口树"]:::wms
```

在 AAOS 工程实践中，物理端口与座舱乘员区的映射声明在 `packages/services/Car/service/res/values/config.xml` 中：

```xml
<string-array name="config_occupant_display_mapping">
    <item>displayPort=129:type=DRIVER:seat=0</item>
    <item>displayPort=130:type=PASSENGER:seat=1</item>
    <item>displayPort=131:type=PASSENGER:seat=2</item>
</string-array>
```

`CarOccupantZoneService` 启动后解析上述数组，为副驾乘员区（`seat=1`）拉起对应后台可见用户（如 `User 10`），并调用 `WindowManager` 接口将指定物理端口的屏幕分配给该用户，触发 DMS/WMS 自动建立独立的 `DisplayGroup` 完成空间隔离。

### 显示镜像模式（Display Mirroring）

在外接 HDMI/DP 投屏或副驾同步中控导航画面时，系统采用单 `LayerStack` 对多 `Output` 的一对多拓扑：

```mermaid
flowchart TD
    LD0["LogicalDisplay 0 (displayId = 0)"] --> LS0["LayerStack 0"]
    LS0 --> Out0["Output 0 (主屏输出)<br/>独立 Viewport / Projection"]
    LS0 --> Out1["Output 1 (镜像输出)<br/>独立 Viewport / Projection"]
    Out0 --> DD0["DisplayDevice 0 → Port 0 (内建主屏)"]
    Out1 --> DD1["DisplayDevice 1 → Port 1 (HDMI / Type-C DP)"]
```

SurfaceFlinger 在遍历归属 `LayerStack 0` 的窗口图层时，会分别为 `Output 0` 和 `Output 1` 各自生成一份 `OutputLayer`。虽然两块屏幕呈现同一套窗口内容，但每个 `Output` 拥有独立的 `Viewport` 缩放比与 `Projection` 裁剪矩阵，能够自动适配内外屏不同的物理分辨率与长宽比。

### 折叠屏状态切换与 `Layout` 映射表

折叠屏包含外小屏与内大屏两块物理面板，切换过程要求前台应用连续过渡而不重建桌面：

```mermaid
flowchart LR
    subgraph Unfolded ["展开态 (Unfolded)"]
        direction LR
        U_LD["LogicalDisplay 0<br/>LayerStack 0"] --> U_O0["Output 0 → DisplayDevice 0<br/>(内主屏 Active)"]
        U_OFF["DisplayDevice 1<br/>(外副屏 Off / Doze)"]
    end

    subgraph Folded ["折叠态 (Folded)"]
        direction LR
        F_LD["LogicalDisplay 0<br/>LayerStack 0"] --> F_O1["Output 1 → DisplayDevice 1<br/>(外副屏 Active)"]
        F_OFF["DisplayDevice 0<br/>(内主屏 Off / Doze)"]
    end

    Unfolded ==>|"铰链状态变更 → applyLayoutLocked()"| Folded
```

`LogicalDisplayMapper` 使用 **`Layout`** 数据结构描述每种设备形态下的屏幕映射蓝图。每份 `Layout` 包含一组 `Layout.Display` 条目，记录目标物理屏的唯一地址 `mAddress`（`DisplayAddress`）、应映射到的逻辑 ID `mLogicalDisplayId`（主屏固定映射为 `DEFAULT_DISPLAY = 0`）以及在该形态下的开关状态 `mIsEnabled`（ON 或 OFF）。

当霍尔/铰链传感器上报姿态变化至 `DeviceStateManager` 时，`LogicalDisplayMapper` 查表取出目标形态对应的 `Layout` 并执行 `applyLayoutLocked()`，将 `LogicalDisplay 0`（`LayerStack 0`）从旧物理屏解绑并重绑到新激活的物理屏。由于上层应用始终运行在 `displayId = 0` 上，仅会收到分辨率与 DPI 变化的 `onConfigurationChanged`，无需销毁重建 Activity。

## 运行期策略调度

### 刷新率与分辨率仲裁（`DisplayModeDirector`）

针对支持 60Hz/90Hz/120Hz 或 LTPO 可变刷新率的面板，DMS 通过 `DisplayModeDirector` 汇总多方投票（Votes）求交集以平衡流畅度与功耗：
- **应用层投票**：窗口通过 `WindowManager.LayoutParams.preferredDisplayModeId` 或 `preferredRefreshRate` 提交诉求（如游戏请求 120Hz，视频播放请求匹配片源帧率 24Hz/60Hz）。
- **用户设置投票**：系统“平滑显示”开关或省电模式帧率上限。
- **温控投票（Thermal Throttling）**：整机过热时强制锁回 60Hz 降低 DPU 与 GPU 功耗。
- **低亮度防频闪投票**：OLED 面板在低灰阶低亮度区间锁定高刷新率，规避低频 PWM 调光闪烁。

仲裁得出的目标模式范围通过 `SurfaceControl.setDesiredDisplayModeSpecs()` 下发至 SurfaceFlinger，在 VSync 边界安全切换硬件时序。

### 显示电源与异步调光（`DisplayPowerController` & `DisplayPowerState`）

底层面板上下电与驱动复位耗时往往达到百毫秒级，若在 `system_server` 线程同步阻塞执行会直接引发系统看门狗超时或 ANR。为此，`DisplayPowerController` 借助 **`DisplayPowerState`** 构建了异步收敛机制：

- **内存目标状态缓存**：`DisplayPowerState` 在 Java 层维护期望状态 `mScreenState`（ON/OFF/DOZE）、`mScreenBrightness`（背光亮度）与 `mColorFadeLevel`（遮罩透明度）。
- **专用后台调制线程 `PhotonicModulator`**：状态变更调用 `scheduleScreenUpdate()` 后，实际硬件请求被投递给独立的 `PhotonicModulator` 线程。该线程在后台循环调用 `mBlanker.requestDisplayState()`，经 JNI 进入 SurfaceFlinger 与 Composer HAL 完成物理通断电及背光节点写入，不阻塞 DMS 主线程。
- **`ColorFade` 动画与 `waitUntilClean` 收敛栅障**：开关屏过渡遮罩通过 `Choreographer` 对齐 VSync 绘制；`DisplayPowerState.waitUntilClean(Runnable)` 仅在 `PhotonicModulator` 确认硬件状态落盘（`mScreenReady = true`）且渐变动画播放完毕后才触发回调，通知上层电源状态机完成切换。

### 输入视口映射与多屏触控协同

在车载多触控屏场景下，触摸点必须精确命中对应的屏幕窗口。DMS 每当更新屏幕方向、裁剪或投影时，都会构造 `DisplayViewport` 列表同步给 `InputManagerService`（IMS），传递每块屏幕的物理边界、旋转角度与坐标变换矩阵；IMS（及底层 [InputFlinger](input-flinger.md)）再结合 Linux `evdev` 设备端口名或 USB 拓扑路径（`input-port-associations.xml`），将物理触摸控制器与对应的 `LogicalDisplay` 静态绑定，避免中控触摸事件误投递到副驾屏。

## 高通 SDM 硬件合成器实现

在 SA8155、SA8295、SA8775 等高通座舱平台及骁龙移动平台上，Android 标准的 `IComposerClient` HAL 接口由高通自研的 **SDM（Snapdragon Display Manager）** 实现，自上而下分为四层：
1. **Service Process Entry**：进程入口 `service.cpp`，按 VINTF 规范向 Binder 注册 `AidlComposer`（`BnComposer`）服务。
2. **SDM Client Layer**：由单例控制中枢 `ConcurrencyMgr` 与屏幕装配器 `SDMDisplayBuilder` 组成。
3. **SDM Core Layer**：包含核心管理类 `CoreImpl`、内建屏幕实现 `DisplayBuiltIn` 以及多 DPU 硬件管线复用器 `DPUMultiCore (Mux)`。
4. **Device Abstraction Layer (DAL)**：由硬件能力探测接口 `HWInfoInterface` 与 DRM 驱动适配类 `HWPeripheralDRM` 组成。

### HWC 启动与主屏构建时序

```mermaid
sequenceDiagram
    autonumber
    box Service Process Entry
    participant Main as Main (service.cpp)
    participant AC as AidlComposer (BnComposer)
    end
    box SDM Client Layer
    participant Factory as SDMInterfaceFactory
    participant CM as ConcurrencyMgr
    participant Builder as SDMDisplayBuilder
    end
    box SDM Core Layer
    participant CoreStatic as CoreInterface
    participant Core as CoreImpl
    participant DBI as DisplayBuiltIn
    participant Mux as DPUMultiCore (Mux)
    end
    box Device Abstraction Layer (DAL)
    participant HWInfo as HWInfoInterface
    participant HWFactory as HWInterface
    participant HW as HWPeripheralDRM
    end

    Note over Main,AC: 阶段 1：进程启动与单例接口获取
    Main->>Main: setpriority / sched_setscheduler
    Main->>AC: new AidlComposer()
    activate AC
    AC->>Factory: CreateLifeCycleIntf() / CreateSettingsIntf()
    Factory->>CM: ConcurrencyMgr::GetInstance()
    CM-->>Factory: singleton instance
    Factory-->>AC: shared_ptr<ConcurrencyMgr>
    AC->>CM: Init(buffer_allocator, ...)
    activate CM

    Note over CM,Builder: 阶段 2：SDM Core 初始化与 DRM 能力探测
    CM->>CM: InitSubModules()
    CM->>CoreStatic: CreateCore(...)
    CoreStatic->>Core: new CoreImpl(...) & Init()
    activate Core
    Core->>HWInfo: Create(&hw_info_intf)
    activate HWInfo
    HWInfo->>HWInfo: 打开 /dev/dri/card0 读取 DRM 资源与能力
    HWInfo-->>Core: Success
    deactivate HWInfo
    Core-->>CM: core_intf_
    deactivate Core
    CM->>Builder: new SDMDisplayBuilder(core_intf_, ...) & Init()
    activate Builder

    Note over CM,HW: 阶段 3：扫描连接状态并组装主屏实例
    CM->>Builder: CreatePrimaryDisplay()
    Builder->>Core: GetDisplaysStatus()
    Core->>HWInfo: GetDisplaysStatus()
    HWInfo-->>Builder: HWDisplaysInfo (is_connected=true, type=BuiltIn)
    Builder->>DBI: DisplayBuiltIn::Create(...) & Init()
    activate DBI
    DBI->>Mux: DPUCoreFactory::Create(...) & Init()
    activate Mux
    loop 遍历每个 DPU Core
        Mux->>HWFactory: HWInterface::Create(type=kBuiltIn)
        HWFactory->>HW: new HWPeripheralDRM(...) & Init()
        activate HW
        HW->>HW: HWDeviceDRM::Init() 注册 DRM Display
        HW->>HW: PopulateHWPanelInfo() 读取面板参数与最大亮度
        HW-->>Mux: HWInterface*
        deactivate HW
    end
    Mux-->>DBI: Success
    deactivate Mux
    DBI-->>Builder: Display*
    deactivate DBI
    Builder->>CM: SetDisplayByClientId(Primary, DBI*)
    Note right of CM: 存入 sdm_display_[0] = DBI
    deactivate Builder
    CM-->>AC: Success
    deactivate CM
    AC-->>Main: Created
    deactivate AC

    Note over Main: 阶段 4：发布 HAL 服务等待 SurfaceFlinger 连接
    Main->>Main: AServiceManager_addService(AidlComposer)
```

HWC 进程在 `service.cpp` 中调整实时调度优先级后首先构造 `AidlComposer`，作为面向 SurfaceFlinger 的 AIDL 门面。`AidlComposer` 通过 `SDMInterfaceFactory` 获取的 `LifeCycle`、`Settings` 等接口，底层均指向同一个单例 `ConcurrencyMgr`，由它统一仲裁全局并发会话与屏幕生命周期。

进入 `ConcurrencyMgr::Init()` 后，`CoreImpl` 借助 `HWInfoInterface` 打开 `/dev/dri/card0` 主节点，枚举 DRM Connector 并解析 EDID，获取内建屏与外接屏的物理连接状态。随后 `SDMDisplayBuilder` 针对已连接的主屏实例化 `DisplayBuiltIn`：若车载带鱼屏或高分双拼屏横跨多个 DPU 核，`DPUMultiCore (Mux)` 会协调多核并行扫描合成；最底层的 `HWPeripheralDRM` 则通过 `HWDeviceDRM::Init()` 建立 DRM/KMS 会话，并在 `PopulateHWPanelInfo()` 中读取面板时序与背光属性，最终交回 `AServiceManager_addService` 对外暴露服务。

### 车载虚拟化环境下的背光配置排障

在基于 QNX 或 Gunyah Hypervisor 的车载双系统虚拟化架构中（参见 [PVM 图形栈架构](pvm-graphics-stack.md)），Android 通常作为 Guest VM 运行，硬件显示资源由 Host 侧共享或半虚拟化透传。

> [!WARNING]
> **虚拟化背光节点缺失引发的休眠唤醒黑屏问题**
> `HWPeripheralDRM` 初始化执行 `PopulateHWPanelInfo()` 时，会读取 `/sys/class/backlight/...` 下的 sysfs 节点以获取面板 `max_brightness` 与调光曲线。若 Guest VM 未正确透传或虚拟化背光节点，HWC 初始化时可能因路径不存在而将 `max_brightness` 置为 `0`。此后当 DMS 或 SurfaceFlinger 下发亮度更新或切换显示模式时，SDM 会返回 `BadConfig` 或静默丢弃请求，表现为车机休眠唤醒后**系统与触控一切正常、但屏幕背光全黑**。在虚拟化移植阶段需重点核查背光 sysfs 节点映射或 SDM 虚拟背光配置开关。

## 关键源码索引

| 所属模块 | 核心类 / 接口 | 源码路径（AOSP / Qualcomm SDM） | 核心职责 |
| :--- | :--- | :--- | :--- |
| Java 显示管理服务 | `DisplayManagerService` | `frameworks/base/services/core/java/com/android/server/display/DisplayManagerService.java` | 显示管理总入口，统筹适配器注册、事务下发与事件分发 |
| 设备仓储 | `DisplayDeviceRepository` | `frameworks/base/services/core/java/com/android/server/display/DisplayDeviceRepository.java` | 缓存所有在线的物理屏、虚拟屏与无线投屏设备实体 |
| 逻辑映射器 | `LogicalDisplayMapper` | `frameworks/base/services/core/java/com/android/server/display/LogicalDisplayMapper.java` | 绑定 `DisplayDevice` 与 `LogicalDisplay`，管理 `DisplayGroup` 与折叠切换 |
| 状态布局配置 | `Layout` | `frameworks/base/services/core/java/com/android/server/display/layout/Layout.java` | 定义不同设备形态下物理地址与逻辑 `displayId` 的映射表 |
| 电源异步状态层 | `DisplayPowerState` | `frameworks/base/services/core/java/com/android/server/display/DisplayPowerState.java` | 驱动 `PhotonicModulator` 后台调光线程与 `ColorFade` 遮罩同步 |
| Native 合成服务 | `SurfaceFlinger` | `frameworks/native/services/surfaceflinger/SurfaceFlinger.cpp` | 维护 `mDisplays` 字典，协调帧调度与 `Transaction` 应用 |
| Native 显示端点 | `DisplayDevice` | `frameworks/native/services/surfaceflinger/DisplayDevice.cpp` | 封装 `displayToken`、活动模式与 `compositionengine::Display` |
| 合成输出基类 | `compositionengine::Output` | `frameworks/native/services/surfaceflinger/CompositionEngine/src/Output.cpp` | 维护 `layerStack` 过滤规则、视口投影矩阵与输出渲染表面 |
| 输出图层实例 | `compositionengine::OutputLayer` | `frameworks/native/services/surfaceflinger/CompositionEngine/src/OutputLayer.cpp` | 计算单个 `Layer` 在特定 `Output` 上的裁剪坐标与合成方式 |
| 高通 Composer 门面 | `AidlComposer` | `hardware/qcom/display/sdm/libs/hwc2/service.cpp` | 高通 HWC 进程入口与 `IComposer` AIDL 服务实现 |
| SDM 单例中枢 | `ConcurrencyMgr` | `hardware/qcom/display/sdm/libs/hwc2/concurrency_mgr.cpp` | SDM Client 层总控单例，串联初始化、并发锁与屏幕构建 |
| SDM 内建屏实现 | `DisplayBuiltIn` | `hardware/qcom/display/sdm/libs/core/display_builtin.cpp` | 内建物理屏管理逻辑，对接 `DPUMultiCore` 多核管线 |
| SDM DRM 适配层 | `HWPeripheralDRM` | `hardware/qcom/display/sdm/libs/core/drm/hw_peripheral_drm.cpp` | 封装 Linux DRM/KMS IOCTL，读取面板时序与背光配置 |
