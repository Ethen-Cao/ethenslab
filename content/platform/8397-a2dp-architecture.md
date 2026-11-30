+++
title = '8397 A2DP 架构与实现'
date = '2026-11-30T10:00:00+08:00'
draft = false
description = '8397 副驾与后排 A2DP 的音区路由、HAL 会话、PCM 软件编码及 HCI UART 传输。'
categories = ['音视频系统']
tags = ['8397', 'Android Automotive', 'A2DP', 'AudioFlinger', 'Audio HAL', 'FMQ']
ShowToc = true
+++

8397 Android 16 双耳机配置中，车机以经典蓝牙 A2DP Source 向耳机发送媒体音频。副驾和后排的 `USAGE_MEDIA` 混音输出分别使用 BUS18 和 BUS19。两路均采用 A2DP 软件编码，各自使用独立的 Host、UART 和控制器。

## 进程与组件

<style>
  .a2dp-overview { container-type: inline-size; margin: 1rem 0; }
  .a2dp-overview > figcaption { margin-bottom: .5rem; }
  .a2dp-overview > iframe {
    display: block;
    box-sizing: border-box;
    width: 100%;
    border: 1px solid var(--border, #dadce0);
    border-radius: 8px;
  }
  /* The article renderer caps the SVG at its logical width and adds 52px around it. */
  .a2dp-overview > .a2dp-overview-wide { display: none; max-width: 664px; }
  .a2dp-overview > .a2dp-overview-narrow { max-width: 344px; }
  @container (min-width: 34rem) {
    .a2dp-overview > .a2dp-overview-wide { display: block; }
    .a2dp-overview > .a2dp-overview-narrow { display: none; }
  }
</style>
<figure class="a2dp-overview">
  <figcaption><a href="../../diagrams/8397-a2dp-architecture.html" target="_blank" rel="noopener">查看副驾与后排 A2DP 完整架构图（新标签页）</a></figcaption>
  <iframe class="a2dp-overview-wide" data-architecture-diagram="a2dp-service-layers" src="../../diagrams/8397-a2dp-architecture-article.html" title="Android guest audio service layers" loading="lazy" height="640"></iframe>
  <iframe class="a2dp-overview-narrow" data-architecture-diagram="a2dp-service-layers-narrow" src="../../diagrams/8397-a2dp-architecture-article-narrow.html" title="Android guest audio service layers" loading="lazy" height="640"></iframe>
</figure>
<script src="../../diagrams/embed.js" defer></script>

| 技术分区 | 进程 | 组件与动态库 |
| --- | --- | --- |
| 播放客户端 | 播放器应用进程 | Java `AudioTrack`、`libandroid_runtime.so`（JNI）、`libaudioclient.so` |
| 车载服务 | `com.android.car` | `CarAudioService`、`CarAudioDynamicRouting` |
| Java 框架服务 | `system_server` | `AudioService`、`AudioPolicyProxy` |
| Native 音频服务 | `audioserver` | 静态链接 `libaudioflinger`、`libaudiopolicyservice`。策略管理器位于 `libaudiopolicymanagerdefault.so`，AIDL HAL 适配层位于 `libaudiohal@aidl.so`。 |
| Vendor 音频 HAL | `audiohalservice.qti` | `libaudiocorehal.default.so` 注册 `IModule/bluetooth`，`libaudioserviceexampleimpl.so` 实现输出流和端口代理。蓝牙 provider 和会话分别位于 `android.hardware.bluetooth.audio-impl.so`、`libbluetooth_audio_session_aidl.so`。 |
| 副驾蓝牙协议栈 | `com.android.bluetooth` | `A2dpService`、`libbluetooth_jni_quec.so`、`libbluetooth_quec.so`、`libQuecBT.so`（HCI H4）、`libbt-vendor-quec.so`（串口初始化） |
| 后排蓝牙协议栈 | `com.android.bluetooth_second` | `A2dpService`、`libbluetooth_jni_quec_second.so`、`libbluetooth_quec_second.so`、`libQuecBT_second.so`（HCI H4）、`libbt-vendor-quec-second.so`（串口初始化） |

## 音区与输出端口

| 用途 | Mix port | Device port | 设备地址 | 软件编码会话索引 |
| --- | --- | --- | --- | --- |
| 标准 A2DP | `a2dp output` | `BT A2DP Out`、`BT A2DP Headphones`、`BT A2DP Speaker` | 标准 A2DP 设备路径 | — |
| 副驾，zone 1 | `bt_headset_1` | `DUAL A2DP Headphones1` | `BUS18_BT_HEADPHONE_1` | 0 |
| 后排，zone 2 | `bt_headset_2` | `DUAL A2DP Headphones2` | `BUS19_BT_HEADPHONE_2` | 1 |

副驾与后排耳机均由车机作为 A2DP Source，使用相同的 HAL PCM 写入和软件编码机制。副驾选用主栈、provider factory `/default` 和 `/dev/ttyHS0`，对应 QUPv3 SE17。后排选用第二套栈、`/new` 和 `/dev/ttyHS1`，对应 QUPv3 SE16。手机向车机播放时，手机是 Source，车机以 A2DP Sink 接收并解码，PCM 进入车机本地播放链。

`car_audio_configuration.xml` 将音区媒体用途映射到设备地址。`bluetooth_audio_policy_configuration.xml` 分别将 `bt_headset_1`、`bt_headset_2`（source）通过 `route type="mix"` 关联到各自的 `AUDIO_DEVICE_OUT_BUS`（sink）。两条 mix port 的 PCM 配置均为 48 kHz、双声道、16 bit。两个耳机 BUS 均列入 `attachedDevices`，可在物理耳机连接前枚举。

Vendor 音频服务按音频策略 XML 注册 `android.hardware.audio.core.IModule/bluetooth`。策略初始化时，AudioFlinger 通过 `getAudioPorts()` 与 `getAudioRoutes()` 取得模块拓扑并提供给 AudioPolicyManager。打开新输出时，AudioFlinger 分配 I/O handle、打开 HAL 输出流，并在 `mPlaybackThreads[handle]` 中登记播放线程。已打开的兼容输出可以复用。

## 播放器路由

`CarAudioService` 按音区设备及音频用途注册带 `ROUTE_FLAG_RENDER` 的 `AudioMix`。主蓝牙和第二套蓝牙服务的连接事件分别更新副驾和后排音区可用状态。播放器的音区绑定操作通过 `CarAudioManager.setZoneIdForUid()` 设置音区归属，由 `CarAudioService` 调用 `setUidDeviceAffinity()` 注册 UID 的设备约束。

```mermaid
flowchart TD
    A["副驾或后排耳机连接"] --> B["对应音区可用"]
    B -->|"绑定播放器"| C["UID 设备归属指向 BUS18 或 BUS19"]
    C --> D["创建或重建 MEDIA Track"]
    D --> E["策略匹配该音区的 AudioMix"]
    E --> F["返回 output I/O handle"]
    F --> G["MixerThread 创建服务端 Track"]
```

`AudioFlinger::createTrack()` 经 `AudioSystem::getOutputForAttr()` 请求选择输出。匹配对应音区的动态 mix 时，AudioPolicyManager 返回 `policyDesc->mIoHandle`，AudioFlinger 在该 handle 对应的线程中调用 `thread->createTrack_l()`。实际输出取决于当次设备归属、音频属性与设备选择。

## A2DP 软件编码会话

两路端口均选择 `A2DP_SOFTWARE_ENCODING_DATAPATH`。AudioFlinger 输出的混音 PCM 经 Audio HAL 进入对应会话的 FMQ，Bluetooth Host 读取后按已协商的 codec 编码。

| 接口 | 提供方 | 用途 |
| --- | --- | --- |
| Audio Core `AudioPort` | `IModule/bluetooth` | 描述 mix port、device port 及其音频能力。 |
| Bluetooth Audio `IBluetoothAudioPort` | 蓝牙栈 | 供 provider 通过 `startStream()`、`suspendStream()` 和 `stopStream()` 控制蓝牙流。 |

`ModuleBluetooth` 在 `audiohalservice.qti` 内注册两套 `IBluetoothAudioProviderFactory` 实例，`/default` 对应索引 0，`/new` 对应索引 1。软件编码 provider 在构造时分配 PCM 队列，在 `startSession(hostIf, …)` 中接收蓝牙回调。会话就绪时，`onSessionReady()` 通过 `dupeDesc()` 把同一队列的描述符分别登记到本地会话并返回给 Bluetooth Host。

```mermaid
%%{init: {"sequence": {"width": 84, "actorMargin": 18, "diagramMarginX": 6, "mirrorActors": false}}}%%
sequenceDiagram
    participant B as 蓝牙栈
    participant H as 音频 HAL
    B->>H: 获取 provider
    B->>H: startSession 传入回调
    H->>H: 登记 FMQ
    H-->>B: 返回 FMQ 描述符
```

`DevicePortProxy.cpp` 按输出设备类型和地址选择会话。BUS18 映射到索引 0，BUS19 映射到索引 1。会话由 `(sessionType, index)` 定位。Binder 承载会话控制与队列描述符，连续 PCM 数据通过对应 FMQ 传输。蓝牙栈维护蓝牙地址与会话索引的关联，Java 接口 `getAudioHalIndexNative()` 按地址查询索引。

## PCM 写入与软件编码

```mermaid
flowchart TD
    A["AudioTrack.write()"] -->|"Track 环形缓冲区"| B["AudioFlinger · MixerThread"]
    B -->|"输出流 DataMQ + burst"| C["Audio Core HAL · 输出流 worker"]
    C --> D["按 BUS 写 A2DP 会话 FMQ"]
    D -->|"PCM"| E["Bluetooth Host · 取数和软件编码"]
    E -->|"AVDTP / L2CAP"| F["封装 HCI ACL"]
    F -->|"H4 / UART"| G["对应蓝牙控制器"]
    G -->|"蓝牙 BR/EDR"| H["耳机"]
```

### AudioFlinger 到 Audio HAL

应用的 native `AudioTrack` 通过 `obtainBuffer()`、`memcpy()`、`releaseBuffer()` 向服务端 Track 的共享环形缓冲区提交帧。AudioFlinger 的 `MixerThread` 通过 Track 的 buffer provider 取帧，混音后经 `AudioStreamOutSink::write()` 进入选定输出的 `StreamOutHalAidl::write()`。两路各有打开的输出流与对应的 DataMQ。

`StreamHalAidl::transfer()` 按 DataMQ 的可写量写入这一批 PCM，经独立的 CommandMQ 发送 `burst(bytes)`，再从 ReplyMQ 读取实际处理字节数。Vendor HAL 的 `StreamOutWorkerLogic::write()` 从 DataMQ 取样本，以完整 PCM 帧调用 `mDriver->transfer()`。`burst` 是传输指令，样本位于 DataMQ。

### Audio HAL 到蓝牙会话

`StreamBluetooth::transfer()` 在代理启动后调用 `BluetoothAudioPortAidlOut::writeData()`。后者通过 `BluetoothAudioSessionControl::OutWritePcmData(type, buffer, bytes, index)` 找到当前会话，由 `BluetoothAudioSession::OutWritePcmData()` 按剩余空间分次写入会话的 `data_mq_`。队列持续满、会话失效或写入失败时，函数可返回短写。蓝牙输出禁用或端口代理启动失败时，`StreamBluetooth::transfer()` 可按帧时长等待并报告已消费，实际 FMQ 写入字节数用于区分这一分支。

| PCM 缓冲区 | 写端 → 读端 | 所属范围 |
| --- | --- | --- |
| Track 环形缓冲区 | 应用 `AudioTrack` → AudioFlinger | 每条 Track |
| Audio Core DataMQ | `StreamHalAidl` → `StreamOutWorkerLogic` | 每个打开的 HAL 输出流 |
| A2DP 会话 FMQ | `BluetoothAudioSession` → 对应的 Bluetooth Host | 每个软件编码会话，副驾索引 0、后排索引 1 |

### Bluetooth Host 取数与封包

两个产品蓝牙库均通过 `btif_a2dp_source_read_callback()` 和 AIDL 客户端 `ReadAudioData()` 从会话 FMQ 读取 PCM。后排预编译库中的 `init_src` 通过 `quec_bt_a2dp_source_data_register()` 注册取数回调。媒体定时器投递待发事件，AV 数据路径调用媒体回调拉取 PCM。以 SBC 分支为例，编码循环检查回调返回的 PCM 字节数，再调用 `quec_a2d_sbc_encode_frames()` 并添加 SBC 媒体负载头。实际 codec 由当次 A2DP 连接协商。[Bluetooth SIG · A2DP](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/a2dp_v1-4-1_1752513648/A2DP_v1.4.1/out/en/index-en.html)

后排库中的编码包经 `quec_avdt_write_req_opt()` 送入 AVDTP。媒体封包分支写入 RTP 序号和时间戳，再经 `avdt_ad_write_req()` 进入 L2CAP。链路层构造 HCI ACL 包并交给 HCI 传输。两个产品栈的 `hci_hal_get_interface()` 均选择 H4 实现。H4 在每个 ACL 包前加上类型字节 `0x02`，后排路径可追到 `osi_serial_write()` 写串口。[Bluetooth Core Specification · HCI UART](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/host-controller-interface/uart-transport-layer.html)

## HCI 与物理接口

| 路径 | 串口配置 | SoC UART | 板载控制器固件标识 |
| --- | --- | --- | --- |
| 副驾 | `QUEC_BT_UART_PORT=/dev/ttyHS0` | `hsuart0` → QUPv3 SE17 | Qualcomm QCA6490 |
| 后排 | `QUEC_BT_UART_PORT2=/dev/ttyHS1` | `hsuart1` → QUPv3 SE16 | 移远 AH20C 模组，英飞凌 CYW89072A1 |

两条设备节点由 Android guest 的 Linux `qcom_geni_serial_msm` 驱动提供。各自的 `libbt-vendor-quec*.so` 初始化对应串口，Bluetooth Host 通过 H4 层发送 HCI ACL 数据。两颗板载控制器分别通过 BR/EDR 空口向耳机发送。

控制器型号来自所打包固件。主蓝牙 `hpbtfw21.tlv` 在偏移 `0x28978` 标识 `PF=QCA6490`，副蓝牙 HCD 在偏移 `0x98` 标识 `Quectel AH20C CYW89072A1`。实车芯片 ID 未读取。[移远 AH20C](https://www.quectel.com.cn/product/ah20c) · [英飞凌 CYW89072](https://www.infineon.com/part/CYW89072)

## 运行时核验

```shell
adb shell dumpsys car_service --services CarAudioService
adb shell dumpsys media.audio_policy
adb shell dumpsys media.audio_flinger
```

| 服务 | 检查字段 |
| --- | --- |
| CarAudioService | `UID to Zone Mapping` 中播放器 UID 对应副驾 zone 1 或后排 zone 2。 |
| AudioPolicy | `Outputs` 中 `IOProfile name:bt_headset_1`、`BUS18_BT_HEADPHONE_1` 或后排对应的 `bt_headset_2`、`BUS19_BT_HEADPHONE_2`，以及 I/O handle。该输出的 client 记录应匹配播放器 UID、`Port ID`、`Session ID` 及 `Active` 状态。 |
| AudioFlinger | 在同一 I/O handle 的播放线程核对 `Output devices address`，并通过 `Client(pid/uid)`、`Session` 和 `Port Id` 对齐活跃 Track。 |

播放轨 `Session ID`、设备 port ID、输出 I/O handle 和蓝牙会话索引属于不同命名空间。已匹配耳机输出的无声问题可进一步检查 `IsSessionReady()` 对应的会话索引、`OutWritePcmData()` 写入字节数和蓝牙侧读取字节数。

## 源码索引

| 范围 | 实现位置 |
| --- | --- |
| 音区及设备拓扑 | `car_audio_configuration.xml`、`bluetooth_audio_policy_configuration.xml` |
| HAL 注册与端口枚举 | `DefaultServices.cpp` 中的 `registerServices()`，`Module.cpp` 中的 `getAudioPorts()`、`getAudioRoutes()`，`AudioFlinger.cpp` 中的 `getAudioPolicyConfig()` |
| 应用与输出绑定 | `A2dpAudioZone.java` 中的 `bindMediaPlayer()`，`CarAudioService.java` 中的 `setZoneIdForUid()`，`AudioPolicyManager.cpp` 中的 `getOutputForAttrInt()` |
| 播放轨及混音 | `AudioTrack.cpp` 中的 `write()`，`AudioFlinger.cpp` 中的 `createTrack()`、`openOutput_l()`，`Threads.cpp` 中的 `MixerThread::threadLoop_mix()` |
| HAL 流传输 | `StreamHalAidl.cpp` 中的 `transfer()`，`Stream.cpp` 中的 `StreamOutWorkerLogic::write()`，`StreamBluetooth.cpp` 中的 `transfer()` |
| 蓝牙会话与数据队列 | `A2dpSoftwareAudioProvider.cpp` 中的 `onSessionReady()`，`DevicePortProxy.cpp` 中的 `initSessionType()` 与 `writeData()`，`BluetoothAudioSession.cpp` 中的 `OutWritePcmData()` |
| Host 取数与编码 | `libbluetooth_quec*.so` 的 `btif_a2dp_source_read_callback()`、`ReadAudioData()`。后排 `libQuecBT_second.so` 的 `quec_bt_a2dp_source_data_register()`、`quec_a2d_sbc_encode_frames()` |
| HCI 与 UART | `libQuecBT*.so` 的 `hci_hal_get_interface()`、`bt_entry_main_hci_send()`，`quec_bt.conf` 的 `QUEC_BT_UART_PORT` 与 `QUEC_BT_UART_PORT2`，Android guest 设备树 `hsuart0`、`hsuart1` 与 `qcom_geni_serial_msm.c` |
