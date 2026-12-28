---
title: Android 悬浮窗抢占焦点与输入法连接断开
type: platform-mechanism
status: reviewed
publish: true
description: 以 AOSP android-16.0.0_r4 为主基线，梳理五进程窗口焦点与输入法架构、WMS 经 SurfaceFlinger 到 InputDispatcher 的焦点下发、IMMS 客户端切换与异步回调、ServedView 双路径清零汇合以及触摸穿透后的两条软键盘拒绝路径，并给出标志位治理、版本差异与观测方法。
date: '2025-09-29'
updated: '2026-12-28'
scope:
  software: AOSP Android 16（android-16.0.0_r4 / QPR2）；正文调用链、AIDL 签名与转储口径以该标签源码静态核对为准，文末单独列出与 android-16.0.0_r1 及 Android 13 的差异
tags:
- Android
- 悬浮窗
- 窗口焦点
- 输入法
- Insets
url: /android-dev/windowmanager/android窗口焦点抢占与输入法连接断开技术时序分析/
---

# Android 悬浮窗抢占焦点与输入法连接断开

在 Android 窗口与输入子系统中，配置为 `TYPE_APPLICATION_OVERLAY` 且未设置 `FLAG_NOT_FOCUSABLE` 的系统悬浮窗会参与当前显示屏的窗口焦点仲裁。窗口管理服务（Window Manager Service，WMS）将该显示屏的焦点迁移至悬浮窗后，焦点状态经 `SurfaceFlinger` 同步到 `InputDispatcher` 并派发至双端应用，同时触发输入法管理服务（Input Method Manager Service，IMMS）切换活跃客户端并向原应用发起停用与解绑回调。当该悬浮窗允许外部触摸穿透时，底层应用仍可接收点击事件，但其服务视图与输入连接已失效，无法拉起输入法编辑器（Input Method Editor，IME）软键盘。

本文依据 AOSP `android-16.0.0_r4`（Android 16 QPR2）源码进行静态核对，以 Overlay（示例悬浮窗进程）覆盖 Browser（示例底层应用进程）为分析对象，涉及 `frameworks/base/core/java/android/view/`、`frameworks/base/core/java/android/widget/TextView.java`、`frameworks/base/services/core/java/com/android/server/wm/`、`frameworks/base/services/core/java/com/android/server/inputmethod/` 以及 `frameworks/native/services/` 下的 `surfaceflinger/` 与 `inputflinger/`。底层套接字与 FD 移交、命中测试（hit-testing）及 IMMS 多屏架构分别参见 [Android InputChannel 原理与生命周期详解](input-channel.md)、[Android InputFlinger 输入采集与事件分发](inputflinger.md) 与 [Android 输入法管理服务与多屏输入](input-method-manager-service.md)。

## 五进程架构与核心状态边界

悬浮窗抢占焦点并切断底层输入法连接涉及五个独立进程以及四类跨进程通信通道。仅将应用抽象为单一进程，或省略 `SurfaceFlinger` 与 IME 进程，都无法解释“窗口触摸通道仍然正常、原有文本输入连接却已失效”的结构性割裂。

![Android 16 窗口焦点与输入法分层软件架构](images/android-window-focus-and-ime-disconnect-architecture.svg)

| 进程 | 关键组件 | 核心职责与参与通道 |
| --- | --- | --- |
| `Overlay Process`（示例） | `ViewRootImpl`、`InputMethodManager`（IMM）、`IInputMethodClient` | 添加系统悬浮窗，经自有窗口 `InputChannel` 接收 `FocusEvent(true)`，通过 Binder 向 IMMS 发起 `startInputOrWindowGainedFocus()` 并接收异步 `onStartInputResult()` |
| `Browser Process`（示例） | `ViewRootImpl`、`IMM`、`IInputMethodClient`、`InputConnection` | 经自有窗口 `InputChannel` 接收 `FocusEvent(false)` 与穿透的 `MotionEvent`；经 `IInputMethodClient` 接收 `setActive(false)` 与 `onUnbindMethod()`；原有 `IRemoteInputConnection` 文本回调通道在切换后失效 |
| `system_server` | `WindowManagerService`、`InputMonitor`、`InputDispatcher`、`IMMS` | WMS 在 `DisplayContent` 上执行焦点仲裁与 IME 目标管理；`InputDispatcher` 通过 `FocusResolver` 维护当前焦点窗口并经 `InputChannel` 投递事件；IMMS 在 `UserData` 中维护客户端绑定与会话切换 |
| `SurfaceFlinger` | `Transaction`、`FocusRequest` | 接收 WMS 提交的 `SurfaceControl.Transaction.setFocusedWindow()`，在提交事务后通过 `IInputFlinger.setFocusedWindow()` 将焦点请求转发至 `InputDispatcher` |
| `IME Process` | `InputMethodService`、`InputMethodSession` | 与当前活跃客户端建立输入法会话通道，通过 `IRemoteInputConnection` 读写文本，并在关闭目标更新优化标志时异步回调 `reportStartInputAsync()` 通知 IMMS 更新目标窗口 |

上述五进程之间存在四类相互独立的跨进程通道，故障发生时它们的存续状态并不一致：

1. **Binder 窗口管理与输入法控制通道**：`IWindowSession`、`IInputMethodManager`、`IInputMethodClient` 以及 `IInputFlinger` 负责窗口注册、焦点同步与会话控制。
2. **双应用各自独立的窗口 `InputChannel`**：Overlay 与 Browser 各自持有独立的窗口级 `InputChannel`。Browser 失去焦点后，其窗口 `InputChannel` 依然保持打开并继续接收穿透的触摸事件。
3. **应用与 IME 之间的输入法会话通道**：绑定成功后由 IME 进程分配并在客户端持有；Browser 收到 `MSG_UNBIND` 时在 `clearBindingLocked()` 中调用 `updateInputChannelLocked(null)` 清理该会话通道。
4. **`IRemoteInputConnection` 文本编辑回调通道**：供 IME 向当前活跃编辑器提交文本与查询选区；IMMS 切换客户端或触发 `finishInputLocked()` 后，Browser 原有文本输入连接失效。

### 应用进程接入 IMMS 控制面

IMMS 在切换客户端时能够反向回调 Browser，前提是每个应用进程在添加首个窗口时已经向 IMMS 注册了 `IInputMethodClient` 存根：

1. **窗口添加汇聚**：Activity 在 `ActivityThread.handleResumeActivity()` 中调用 `makeVisible()`，或 Dialog、悬浮窗调用 `WindowManager.addView()`，请求均经 `WindowManagerImpl` 进入进程级单例 `WindowManagerGlobal.addView()` 并创建 `ViewRootImpl`。
2. **会话获取触发 IMM 懒加载**：`ViewRootImpl` 构造时调用 `WindowManagerGlobal.getWindowSession()`，该方法在打开 `IWindowSession` 前先调用 `InputMethodManager.ensureDefaultInstanceForDefaultDisplayIfNecessary()` 初始化默认显示屏幕的主线程 IMM 实例。
3. **注册反向回调句柄**：`InputMethodManager.createRealInstance()` 实例化本地 `IInputMethodClient.Stub`（`mClient`），经 `IInputMethodManagerGlobalInvoker.addClient(imm.mClient, imm.mFallbackInputConnection, displayId)` 通过 Binder 注册到 IMMS。

IMMS 持有该代理后，可在其 `oneway interface IInputMethodClient` 上反向触发 `setActive`、`onBindMethod`、`onUnbindMethod` 与 `onStartInputResult`。客户端在 Binder 线程收到回调后，通过主线程 `Handler` 投递 `MSG_SET_ACTIVE`、`MSG_BIND`、`MSG_UNBIND`、`MSG_START_INPUT_RESULT` 等消息，保证视图树与本地状态的线程安全。

### 核心状态归属与非同步关系

窗口焦点、输入分发焦点、输入法客户端与 IME 控制目标由不同组件分别维护，彼此之间**并非原子同步变化**。排查焦点与软键盘异常时，必须逐项核对以下九个状态，而不能用单一状态替代其余状态：

| 状态 | 维护组件 | 含义 | 是否必然同步变化 |
| --- | --- | --- | :---: |
| `mCurrentFocus` | `DisplayContent` | 当前显示屏经 WMS 仲裁选出的窗口焦点 | 否 |
| Focused Window | `InputDispatcher`（`FocusResolver`） | 当前显示屏实际接收焦点输入事件的目标窗口 | 否 |
| View Focus | `ViewRootImpl` / `View` | 应用视图树内部获得焦点的具体控件 | 否 |
| `mCurClient` | `IMMS`（`UserData`） | 当前用户下与输入法关联的客户端进程状态 | 否 |
| `mServedView` | `IMM` | 应用进程内当前受输入法服务的目标视图 | 否 |
| `mCurInputConnection` | `IMMS`（`UserData`） | 服务端当前持有的文本输入连接代理 | 否 |
| `mImeLayeringTarget` | `WMS`（`DisplayContent`） | 决定 IME 窗口 Z-Order 挂载位置的参考窗口 | 否 |
| `mImeInputTarget` | `WMS`（`DisplayContent`） | 当前接收 IME 文本输入的目标窗口 | 否 |
| `mImeControlTarget` | `WMS`（`DisplayContent`） | 持有 IME `InsetsSourceControl`、有权控制软键盘显隐的目标 | 否 |

在车载多屏、分屏或多窗口场景下，`DisplayContent.computeImeControlTarget()` 在 `!isImeControlledByApp()` 或宿主机路由命中远程控制目标时，会返回 `mRemoteInsetsControlTarget` 而非应用窗口本身。因此，`mImeInputTarget` 与 `mImeControlTarget` 可能分属不同对象，不能默认两者总是指向同一窗口。

## 窗口焦点仲裁与跨进程派发

缺失 `FLAG_NOT_FOCUSABLE` 的悬浮窗进入屏幕后，焦点变更并非由 WMS 直接回调应用，而是经由 `SurfaceFlinger` 事务提交到 `InputDispatcher` 再按确定顺序入队派发。

![WMS 焦点仲裁经 SurfaceFlinger 与 InputDispatcher 下发时序（Android 16 r4）](images/android-window-focus-and-ime-disconnect-focus-dispatch.svg)

1. **WMS 焦点资格判定与仲裁**：Overlay 调用 `WindowManager.addView()` 添加 `TYPE_APPLICATION_OVERLAY` 窗口后，请求经 `IWindowSession` 进入 `WindowManagerService.addWindow()` 与 `addWindowInner()`。`addWindowInner()` 首先调用 `win.canReceiveKeys()` 判定窗口是否可接收按键；在 `WindowState.canReceiveKeys()` 中，关键条件包括窗口处于可见或添加中、未标记退出、`(mAttrs.flags & FLAG_NOT_FOCUSABLE) == 0`，以及宿主任务和当前显示屏允许接收输入。由于 Overlay 未设置 `FLAG_NOT_FOCUSABLE`，`canReceiveKeys()` 返回 `true`。随后 `updateFocusedWindowLocked()` 调用 `DisplayContent.findFocusedWindowIfNeeded()` → `findFocusedWindow()` 按 Z-Order 自顶向下遍历窗口列表，命中高层级的 Overlay，将该显示屏的 `DisplayContent.mCurrentFocus` 更新为 Overlay。
2. **经 `SurfaceFlinger` 跨进程同步至 `InputDispatcher`**：WMS 选定新焦点后，由 `InputMonitor.setInputFocusLw()` 标记更新输入窗口，并在更新阶段调用 `InputMonitor.requestFocus()`，通过 `SurfaceControl.Transaction.setFocusedWindow(mInputFocus, windowName, mDisplayId)` 将焦点请求随图形事务提交给 `SurfaceFlinger`。`SurfaceFlinger` 提交输入窗口命令后，通过 Binder 调用 `inputFlinger->setFocusedWindow(focusRequest)` 送达 `InputDispatcher.setFocusedWindow()`。在这一步中，即便 WMS 已将 `mCurrentFocus` 设为 Overlay，`InputDispatcher` 的 `FocusResolver` 仍会检查目标窗口句柄是否已就绪且具备接收输入的条件，必要时保持等待，因此 WMS 焦点与 `InputDispatcher` 实际焦点存在时间窗口差。
3. **先旧失焦、后新获焦的入队顺序**：`FocusResolver` 确认焦点变更后进入 `InputDispatcher::onFocusChangedLocked()`。源码明确按顺序执行两个步骤：先对旧焦点窗口（Browser）调用 `synthesizeCancellationEventsForWindowLocked()` 合成非指针取消事件并调用 `enqueueFocusEventLocked(changes.oldFocus, /*hasFocus=*/false, ...)`；再重置无焦点超时并调用 `enqueueFocusEventLocked(changes.newFocus, /*hasFocus=*/true, ...)`。两个 `FocusEvent` 分别经各自窗口的 `InputChannel` 投递至应用侧 `ViewRootImpl.WindowInputEventReceiver.onFocusEvent()`，但两个独立进程何时消费套接字并完成主线程 `handleWindowFocusChanged()` 回调无法保证先后顺序。

```java
// frameworks/base/services/core/java/com/android/server/wm/WindowState.java (android-16.0.0_r4)
public boolean canReceiveKeys(boolean fromUserTouch) {
    if (mActivityRecord != null && mTransitionController.shouldKeepFocus(mActivityRecord)) {
        return true;
    }
    final boolean canReceiveKeys = isVisibleRequestedOrAdding()
            && (mViewVisibility == View.VISIBLE) && !mRemoveOnExit
            && ((mAttrs.flags & WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE) == 0)
            && (mActivityRecord == null || mActivityRecord.windowsAreFocusable(fromUserTouch))
            && (mActivityRecord == null || mActivityRecord.getTask() == null
                    || !mActivityRecord.getTask().getRootTask().shouldIgnoreInput());
    if (!canReceiveKeys) {
        return false;
    }
    return fromUserTouch || getDisplayContent().isOnTop()
            || getDisplayContent().isTrusted();
}
```

## IMMS 客户端切换与原客户端解绑

Overlay 收到 `FocusEvent(true)` 并执行 `handleWindowFocusChanged()`（或布局遍历触发 `ImeFocusController.onTraversal()`）后，应用侧和系统服务侧并非沿着单一“必然绑定成功”的路径推进，而是根据窗口标志位、是否存在文本编辑器、已有会话状态以及特性开关进入不同分支。

![IMMS 客户端切换、异步结果回调与 IME 目标更新时序（Android 16 r4）](images/android-window-focus-and-ime-disconnect-ime-switch.svg)

1. **Overlay 客户端自检与异步请求发起**：`ImeFocusController.onPreWindowFocus()` 与 `onTraversal()` 调用 `WindowManager.LayoutParams.mayUseInputMethod(windowAttribute.flags)`，只有当 `FLAG_NOT_FOCUSABLE` 与 `FLAG_ALT_FOCUSABLE_IM` 均未设置时才返回 `true`。确认可交互后，`onPostWindowFocus()` 调用 `IMM.DelegateImpl.onPostWindowGainedFocus()`；当 `checkFocusInternalLocked()` 返回 `true` 时进入 `startInputOnWindowFocusGainInternal()` → `startInputInner()`（`createInputConnection()` 即使对非文本编辑视图也会构造 `EditorInfo`），经 `IInputMethodManagerGlobalInvoker.startInputOrWindowGainedFocus()` 发起请求；否则回退为 `WINDOW_FOCUS_GAIN_REPORT_ONLY`。在 `android-16.0.0_r4` 中，`IInputMethodManager.startInputOrWindowGainedFocus()` 的 AIDL 返回类型为 `void`，服务端处理结果统一通过 `IInputMethodClient.onStartInputResult(res, startInputSeq)` 异步回调交付，不再由该 IPC 同步返回 `InputBindResult`。
2. **无编辑器悬浮窗的提前断连分支（`NO_EDITOR`）**：IMMS 在 `startInputOrWindowGainedFocusInternalLocked()` 中更新 `userData.mImeBindingState`，若 `editorInfo != null` 则进入 `startInputUncheckedLocked()`。当系统配置命中 `shouldPreventImeStartupLocked()`（例如纯装饰或提示型悬浮窗内部没有文本编辑器）时，IMMS 直接调用 `bindingController.unbindIme()` 与 `unbindCurrentClientLocked(UnbindReason.DISCONNECT_IME, userId)` 解绑 Browser，随后经 `onStartInputResult()` 向 Overlay 回调 `InputBindResult.NO_EDITOR`。此时悬浮窗自身并未建立有效输入连接，但底层 Browser 的既有输入连接已经被切断。
3. **常规客户端切换与多结果态**：若未命中上述提前返回分支且 `userData.mCurClient != cs`，IMMS 调用 `prepareClientSwitchLocked(cs, userId)` → `unbindCurrentClientLocked(UnbindReason.SWITCH_CLIENT, userId)`，依次解除当前 IME 输入绑定、向 Browser 异步发送 `setActive(false, false)` 与 `onUnbindMethod(sequence, SWITCH_CLIENT)` 并置空 `userData.mCurClient`。随后将 `userData.mCurClient` 切换为 Overlay，根据会话现状经 `onStartInputResult()` 回调不同结果码：
   - `SUCCESS_WITH_IME_SESSION`：Overlay 已缓存有效 `cs.mCurSession`，`attachNewInputLocked()` 立即建立连接。
   - `SUCCESS_WAITING_IME_SESSION`：IME 服务已连接但 Overlay 尚无会话，IMMS 在发送 `onStartInputResult()` 后再调用 `requestClientSessionLocked()`，等待会话建好后由 `MSG_BIND` 下发。
   - `SUCCESS_WAITING_IME_BINDING`：尚未完成目标 IME 服务绑定，需等待绑定建立后再完成会话初始化。
4. **IME 目标窗口更新的两条路径**：将 WMS 侧 `mImeInputTarget` 与 `mImeControlTarget` 切换至 Overlay（进而经 `InsetsStateController.onImeControlTargetChanged()` 回收 Browser 的 IME `InsetsSourceControl`）受特性开关 `Flags.optimizeImeInputTargetUpdate()` 控制：
   - **开关开启**：IMMS 在 `attachNewInputLocked()` 中直接调用 `mWindowManagerInternal.updateImeTargetWindow(focusedWindow)` 同步通知 WMS。
   - **开关关闭**：IMMS 先向 IME 进程下发携带 `startInputToken` 的 `startInput`，待 IME 进程异步回调 `reportStartInputAsync(startInputToken)` 后，再由 `IMMS.reportStartInputLocked()` 调用 `mWindowManagerInternal.updateImeTargetWindow(targetWindowToken)`。

```java
// frameworks/base/core/java/android/view/WindowManager.java (android-16.0.0_r4)
public static boolean mayUseInputMethod(int flags) {
    return (flags & FLAG_NOT_FOCUSABLE) != FLAG_NOT_FOCUSABLE
            && (flags & FLAG_ALT_FOCUSABLE_IM) != FLAG_ALT_FOCUSABLE_IM;
}
```

### Browser 清空 `mServedView` 的双路径汇合机制

Browser 收到 `setActive(false)` 与 `onUnbindMethod()` 之后，并不会仅因 `MSG_UNBIND` 就立刻清空 `mServedView`。在 `InputMethodManager` 中，`clearBindingLocked()` 负责清理本地绑定记录、`InputConnection` 绑定引用以及 IME 会话通道（`updateInputChannelLocked(null)`），但其本身**不直接清空 `mServedView`**，更不会销毁 `ViewRootImpl` 持有的窗口 `InputChannel`。

真正使 `hasServedByInputMethodLocked(view)` 返回 `false` 的，是**窗口失焦路径**与**IMMS 停用路径**在 `clearCurRootViewIfNeeded()` 中的双条件汇合：

![窗口失焦与客户端停用双路径汇合清空 ServedView](images/android-window-focus-served-view-clear.svg)

1. **窗口失焦路径**：`InputDispatcher` 投递的 `FocusEvent(false)` 进入 Browser 的 `ViewRootImpl.handleWindowFocusChanged()`，依次执行 `mInsetsController.onWindowFocusLost()` 与 `mImeFocusController.onPreWindowFocus(false, mWindowAttributes)` → `IMM.DelegateImpl.onWindowLostFocus()`，将 `mCurRootViewWindowFocused` 置为 `false` 后调用 `clearCurRootViewIfNeeded()`。
2. **客户端停用路径**：IMMS 在 `unbindCurrentClientLocked()` 中向 Browser 发送的 `setActive(false, false)` 经主线程 `MSG_SET_ACTIVE` 将 `mActive` 置为 `false`（并置 `mRestartOnNextWindowFocus = true`、结束组合文本），随后同样调用 `clearCurRootViewIfNeeded()`。
3. **汇合触发清理**：只有当 `!mActive && !mCurRootViewWindowFocused` 两个条件同时成立时，`clearCurRootViewIfNeeded()` 才调用 `finishInputLocked()` 清空 `mServedView`、`mNextServedView` 与当前 `InputConnection`，并经 `mDelegate.setCurrentRootViewLocked(null)` 清空当前根视图。由此，两条跨进程异步路径无论哪条先到达，最终汇合后都会使 Browser 彻底失去当前服务视图。

```java
// frameworks/base/core/java/android/view/inputmethod/InputMethodManager.java (android-16.0.0_r4)
private boolean clearCurRootViewIfNeeded() {
    if (!mActive && !mCurRootViewWindowFocused) {
        finishInputLocked();
        mDelegate.setCurrentRootViewLocked(null);
        return true;
    }
    return false;
}
```

## 触摸穿透与软键盘请求失败分支

焦点迁移与客户端停用完成后，用户再次点击底层浏览器中的输入框，触摸事件仍可能穿透悬浮窗命中 Browser，但随后发起的软键盘显示请求会根据调用入口不同，分别落在两条相互独立的失败分支中。

![触摸穿透与底层浏览器拉起软键盘的两条失败分支（Android 16 r4）](images/android-window-focus-and-ime-disconnect-touch-reject.svg)

### 触摸穿透条件与不可信触摸限制

- **普通可触摸悬浮窗的穿透条件**：当悬浮窗本身可接收触摸（未设置 `FLAG_NOT_TOUCHABLE`）时，必须同时满足**设置了 `FLAG_NOT_TOUCH_MODAL` 且触摸落点位于悬浮窗可触区域之外**，`InputDispatcher` 的命中测试才会跳过悬浮窗并将 `MotionEvent` 经由 Browser 完好保留的窗口 `InputChannel` 投递下去。若未设置 `FLAG_NOT_TOUCH_MODAL`，窗口外点击不会向下穿透；若落点位于悬浮窗内部，事件则由悬浮窗自身消费。
- **Android 12 起的不可信触摸（Untrusted Touch）限制**：即便悬浮窗设置了 `FLAG_NOT_TOUCHABLE` 企图让整个区域透传，跨 UID 遮挡底层应用时，若悬浮窗不透明度超过系统安全阈值或其他不可信触摸校验不通过，系统仍会出于防点击劫持策略拦截透传触摸，不能假定设置 `FLAG_NOT_TOUCHABLE` 后触摸必然穿透。

### 软键盘请求的两条独立失败分支

触摸事件送达 Browser 后，输入框响应并非由 `View.performClick()` 直接拉起软键盘，而是由 `TextView.onTouchEvent()` 在满足 `touchIsFinished`、`isTextEditable()`、`mEditor.mShowSoftInputOnFocus` 且未触发自动填充弹窗等条件后调用 `imm.showSoftInput(this, 0)`。在 `android-16.0.0_r4` 中，`IMM.showSoftInput()` 失败与直接调用 `WindowInsetsController.show(WindowInsets.Type.ime())` 属于**两条独立的失败路径**，前者在客户端返回 `false` 后即终止，不会继续进入后者：

1. **分支 A（`TextView` → `IMM.showSoftInput()` 客户端拦截）**：`IMM.showSoftInput()` 先调用 `checkFocus()`，再检查 `hasServedByInputMethodLocked(view)`。由于前文双路径汇合已经通过 `finishInputLocked()` 清空 `mServedView`，校验返回 `false`。IMM 直接打印警告日志 `Ignoring showSoftInput() as view=... is not served.`，向 `ImeTracker` 记录失败阶段 `PHASE_CLIENT_VIEW_SERVED` 并向调用方返回 `false`，不发起后续 Insets 显示调用。
2. **分支 B（直接调用 `WindowInsetsController.show(WindowInsets.Type.ime())` 控制面拒绝）**：若应用绕过 IMM，直接通过 `WindowInsetsController.show(WindowInsets.Type.ime())` 发起显示请求：
   - 客户端 `InsetsController.controlAnimationUncheckedInner()` 调用 `collectSourceControls()` 收集控制权时，因 Browser 已不再持有有效的 IME `InsetsSourceControl`，`typesReady` 为 `0`，本地动画控制取消。
   - 同时客户端经 `mHost.updateRequestedVisibleTypes()` 调用 `IWindowSession` 的 **`oneway void updateRequestedVisibleTypes()`** 异步单向上报请求。请求经 `Session.updateRequestedVisibleTypes()` → `InsetsPolicy.onRequestedVisibleTypesChanged()` → `InsetsStateController.onRequestedVisibleTypesChanged()` 进入 `ImeInsetsSourceProvider.updateClientVisibility()`。该方法检查 `caller != controlTarget` 且 `caller != mDisplayContent.getImeInputTarget()`，在服务端内部返回 `false`（该 IPC 为 `oneway void`，**不会向 Browser 回传返回值**），输出 `WM_DEBUG_IME` 日志 `Tried to update client visibility for non-IME input target`，并将失败阶段 `PHASE_SERVER_UPDATE_CLIENT_VISIBILITY` 记录至 `ImeTracker`。

## 窗口标志位语义与治理方案

### 标志位组合判定矩阵

在 `android-16.0.0_r4` 源码中，`FLAG_NOT_FOCUSABLE` 与 `FLAG_ALT_FOCUSABLE_IM` 的四种组合在三处独立判定函数中的真值不同，治理时需同时核对窗口焦点、客户端 IME 能力与 WMS IME 分层目标：

| `FLAG_NOT_FOCUSABLE` | `FLAG_ALT_FOCUSABLE_IM` | `canReceiveKeys()`（WMS 窗口焦点） | `mayUseInputMethod()`（客户端 IME 请求） | `canBeImeLayeringTarget()`（WMS IME Z-Order 分层） | 行为说明 |
| :---: | :---: | :---: | :---: | :---: | :--- |
| 未设置 | 未设置 | `true` | `true` | `true` | 悬浮窗抢占显示屏焦点并触发 IMMS 切换或 `NO_EDITOR` 解绑，切断底层输入连接 |
| **已设置** | **未设置** | **`false`** | **`false`** | **`false`** | **无输入悬浮窗标准配置**：不参与焦点仲裁、不发起 IME 请求、不干扰底层输入法 |
| 未设置 | 已设置 | `true` | `false` | `false` | 悬浮窗自身不发 `startInputOrWindowGainedFocus`，但仍抢占显示屏焦点导致底层失焦，底层同样无法正常拉起软键盘 |
| 已设置 | 已设置 | `false` | `false` | `true` | 不抢占窗口焦点，但 WMS 将其纳入 `ImeLayeringTarget` 候选，使 IME 窗口可排布在悬浮窗之上，用于需被软键盘遮挡的不可聚焦浮层 |

`FLAG_NOT_TOUCH_MODAL` 仅控制窗口边界外触摸是否穿透，不改变上述三项焦点与 IME 判定。当悬浮窗同时“未设 `FLAG_NOT_FOCUSABLE`”且“已设 `FLAG_NOT_TOUCH_MODAL`”时，就会在点击悬浮窗外区域时复现本文所述的隐蔽故障。

### 无输入需求悬浮窗的阻断路径

对于悬浮球、状态提示条、辅助操作浮层等不需要文本输入的系统悬浮窗，应在 `WindowManager.LayoutParams` 中固定配置 `FLAG_NOT_FOCUSABLE | FLAG_NOT_TOUCH_MODAL`（且不设置 `FLAG_ALT_FOCUSABLE_IM`），从源头阻断焦点迁移与输入法解绑：

![悬浮窗缺失与设置 FLAG_NOT_FOCUSABLE 时的焦点和 IME 归属对照](images/android-window-focus-flag-comparison.svg)

1. **阻断焦点仲裁**：`WindowState.canReceiveKeys()` 返回 `false`，`DisplayContent.findFocusedWindow()` 跳过 Overlay，`mCurrentFocus` 与 `InputDispatcher` 焦点均保留在 Browser。
2. **阻断客户端请求**：Overlay 既不获焦，其 `mayUseInputMethod()` 也为 `false`，`ImeFocusController` 不发送 `startInputOrWindowGainedFocus()`。
3. **保持双端状态一致**：IMMS 维持 `userData.mCurClient` 为 Browser，Browser 既不收到 `FocusEvent(false)` 也不收到 `setActive(false)`，`mServedView`、`mImeInputTarget` 与 `mImeControlTarget` 保持原状。

```kotlin
val params = WindowManager.LayoutParams(
    WindowManager.LayoutParams.WRAP_CONTENT,
    WindowManager.LayoutParams.WRAP_CONTENT,
    WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
    WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
        WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
    PixelFormat.TRANSLUCENT
)
```

### 按需输入悬浮窗的焦点管理原则

若悬浮窗包含输入控件、需要按需拉起软键盘，应避免长期占用可聚焦状态或在业务各处零散修改 `params.flags`：

- **职责分离**：将常驻免焦点浮层与临时输入面板拆分为独立窗口；仅在输入面板展开时移除 `FLAG_NOT_FOCUSABLE`，并保留 `FLAG_NOT_TOUCH_MODAL | FLAG_WATCH_OUTSIDE_TOUCH`，通过捕获 `MotionEvent.ACTION_OUTSIDE` 主动回收焦点。
- **消除异步同步竞态**：`WindowManager.updateViewLayout()` 经 WMS、`SurfaceFlinger` 与 `InputDispatcher` 异步送达窗口焦点变更，不可在移除 `FLAG_NOT_FOCUSABLE` 后立即调用 `showSoftInput()`，应等待 `ViewTreeObserver.OnWindowFocusChangeListener`（或 `onWindowFocusChanged(true)`）确认拿到窗口焦点后再请求显示软键盘。
- **严格保序释放与被动回收**：退出输入态时按“隐藏软键盘 → `clearFocus()` → 恢复 `FLAG_NOT_FOCUSABLE` 并 `updateViewLayout()`”的顺序交还焦点；同时通过 `WindowInsets` 监听 `WindowInsetsCompat.Type.ime()` 可见性变化，当用户点击键盘收起键或通过返回手势关闭软键盘时自动切回免焦点态。
- **隔离位置与标志位更新**：拖拽移动悬浮窗仅更新 `x` 与 `y` 并做变更比对，避免无差别重建 `LayoutParams` 意外覆盖 `FLAG_NOT_FOCUSABLE`。

## 运行时观测与版本演进差异

### 现场排查与系统转储命令

复现“底层应用可点击但无法弹出软键盘”时，可按以下三条命令分别核对显示屏焦点/IME 目标、IMMS 会话归属以及客户端/控制面拦截阶段：

```bash
# 1. 核对当前显示屏的窗口焦点与三个 IME 目标（位于 DisplayContent 转储段）
adb shell dumpsys window displays | grep -E "mCurrentFocus|mImeLayeringTarget|mImeInputTarget|mImeControlTarget"

# 2. 核对 IMMS 当前绑定客户端、焦点窗口（mImeBindingState）与活跃输入法 ID
adb shell dumpsys input_method | grep -E "mCurClient|mFocusedWindow|mCurId|mBoundToMethod"

# 3. 过滤客户端拦截日志与 ImeTracker 失败阶段
adb logcat -d | grep -E "Ignoring showSoftInput|ImeTracker|PHASE_CLIENT_VIEW_SERVED|PHASE_SERVER_UPDATE_CLIENT_VISIBILITY"
```

典型异常证据如下：

- `dumpsys window displays` 中，当前显示屏的 `mCurrentFocus`、`mImeInputTarget`（及非远程控制场景下的 `mImeControlTarget`）指向悬浮窗窗口，而非被点击的底层 Activity。
- `dumpsys input_method` 中，`mCurClient` 与 `mImeBindingState` 下的 `mFocusedWindow` / `mFocusedWindowClient` 已切换至悬浮窗进程（或因 `NO_EDITOR` 已将原客户端解绑置空）。
- `logcat` 出现 `InputMethodManager: Ignoring showSoftInput() as view=... is not served.`；开启 `WM_DEBUG_FOCUS_LIGHT` 与 `WM_DEBUG_IME` ProtoLog 后，可进一步核对 `Focus requested for window=...` 及 `Tried to update client visibility for non-IME input target`。

### Android 13、Android 16 首发版与 QPR2 关键差异

在维护跨版本座舱或消费端基线时，焦点仲裁与 `FLAG_NOT_FOCUSABLE` 的基本语义一致，但以下关键接口、回调模型和转储位置存在版本差异，排查时需先核对目标镜像标签：

| 机制环节 | Android 13（API 33） | Android 16 首发版（`android-16.0.0_r1`） | Android 16 QPR2（`android-16.0.0_r4`，本文基线） |
| --- | --- | --- | --- |
| WMS 窗口添加入口 | `addWindow()` 内直接调用 `updateFocusedWindowLocked()` | 拆分核心逻辑至 `addWindowInner()` | 沿用 `addWindowInner()` |
| 客户端 IPC 封装 | `IMM` 直接持有 `IInputMethodManager mService` | 经 `IInputMethodManagerGlobalInvoker` 发起 | 沿用 `IInputMethodManagerGlobalInvoker` |
| `startInputOrWindowGainedFocus()` | 同步返回 `InputBindResult` | 存在同步与异步实现 | AIDL 返回 `void`，结果经 `IInputMethodClient.onStartInputResult()` 异步交付 |
| `IMMS.showSoftInput()` | 存在，服务端在 `canInteractWithImeLocked()` 校验 | 仍然存在，客户端路径受 `refactorInsetsController()` 控制 | 已移除，客户端统一通过 `InsetsController` 控制 IME 可见性 |
| IME 分层候选判断 | `canBeImeTarget()` | `canBeImeTarget()` | `canBeImeLayeringTarget()` |
| 更新 IME 目标接口 | `updateInputMethodTargetWindow()` | `updateInputMethodTargetWindow()` | `updateImeTargetWindow()`，支持 `Flags.optimizeImeInputTargetUpdate()` 双分支 |
| IME 目标转储位置 | WMS 窗口转储段 | WMS 窗口转储段 | `DisplayContent` 转储段（`dumpsys window displays`） |

## 参考资料

- AOSP `android-16.0.0_r4`（`frameworks/base`）：`services/core/java/com/android/server/wm/WindowManagerService.java`、`DisplayContent.java`、`WindowState.java`、`InputMonitor.java`、`InsetsPolicy.java`、`ImeInsetsSourceProvider.java`
- AOSP `android-16.0.0_r4`（`frameworks/base`）：`core/java/android/view/WindowManager.java`、`WindowManagerGlobal.java`、`ViewRootImpl.java`、`ImeFocusController.java`、`InsetsController.java`、`IWindowSession.aidl`、`core/java/android/widget/TextView.java`
- AOSP `android-16.0.0_r4`（`frameworks/base`）：`core/java/android/view/inputmethod/InputMethodManager.java`、`IInputMethodManagerGlobalInvoker.java`、`core/java/com/android/internal/view/IInputMethodManager.aidl`、`core/java/com/android/internal/inputmethod/IInputMethodClient.aidl`、`services/core/java/com/android/server/inputmethod/InputMethodManagerService.java`
- AOSP `android-16.0.0_r4`（`frameworks/native`）：`services/surfaceflinger/SurfaceFlinger.cpp`、`services/inputflinger/dispatcher/InputDispatcher.cpp`
- 关联知识库文档：[Android InputChannel 原理与生命周期详解](input-channel.md)、[Android InputFlinger 输入采集与事件分发](inputflinger.md)、[Android 输入法管理服务与多屏输入](input-method-manager-service.md)、[Android InputMethodService 的三条交互路径](input-method-service.md)、[Android WindowManagerService 窗口管理机制](../window/windowmanagerservice.md)
