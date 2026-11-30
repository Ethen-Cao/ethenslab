+++
title = '8397 A2DP 架构与实现'
date = '2026-11-30T10:00:00+08:00'
draft = false
description = '8397 副驾与后排 A2DP 的端口配置与发现、播放中切换、PCM 软件编码及 HCI UART 传输。'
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

## A2DP 输出端口如何配置和发现 {#音区与输出端口}

### 配置声明与音区映射

8397 的 AWE 配置由 `audio_vendor.mk` 打包到 `/vendor/etc/audio_awe/`。`ro.boot.audio=awe` 将该目录加入查找路径，ODM、SKU 配置和特定的 offload 配置可能优先命中。AWE 的主 `audio_policy_configuration.xml` 通过 XInclude 加载 `bluetooth_audio_policy_configuration.xml`，由后者声明 `bluetooth` 模块。该配置中的独立 `a2dp_audio_policy_configuration.xml` 和吸顶屏蓝牙模块的 include 都处于注释状态。下文对应这套 AWE 配置，其他镜像需按实际加载的 XML 核对。

| 用途 | Mix port（输出流能力） | Device port（输出目标） | 设备类型与地址 | 双路软件编码会话索引 |
| --- | --- | --- | --- | --- |
| 标准 A2DP | `a2dp output` | `BT A2DP Out`、`BT A2DP Headphones`、`BT A2DP Speaker` | `AUDIO_DEVICE_OUT_BLUETOOTH_A2DP` 及耳机、扬声器变体 | — |
| 副驾，zone 1 | `bt_headset_1` | `Front Passenger A2DP Headphones` | `AUDIO_DEVICE_OUT_BUS` · `BUS18_BT_HEADPHONE_1` | 0 |
| 后排，zone 2 | `bt_headset_2` | `Rear A2DP Headphones` | `AUDIO_DEVICE_OUT_BUS` · `BUS19_BT_HEADPHONE_2` | 1 |

`route type="mix"` 把每个 `bt_headset_*` 源端口接到对应的 BUS 设备端口。BUS18 和 BUS19 的 mix port 与 device port 均声明 48 kHz、立体声、16 bit PCM，两者也列入 `attachedDevices`。这些声明给出了模块支持的路径。蓝牙耳机的 MAC 由蓝牙栈管理，AudioPolicy 用设备类型和 BUS 地址区分副驾与后排。XML 还声明了 BUS17，本文仅追踪 `DevicePortProxy.cpp` 中明确映射到会话 0、1 的 BUS18 和 BUS19。

选用 XML 音区配置时，`car_audio_configuration.xml` 把 zone 1 和 zone 2 的 `music` context 分别映射到 BUS18 和 BUS19，主音区的 `music` 则配置在 `BUS00_MEDIA`。`CarAudioService` 可先从 AudioControl HAL 取得音区配置，取不到时用配置文件。启用动态路由时，`CarAudioDynamicRouting` 按设备地址和 context 的 usages 建立 `ROUTE_FLAG_RENDER` 的 `AudioMix`。这里的 `AudioMix` 是给播放器匹配设备的策略，HAL 的 mix port 是实际打开输出流时所用的端口，两者通过设备地址关联。

### 从 HAL 端口发现到打开输出流

1. **Vendor HAL 发布端口。** `audiohalservice.qti` 的 `DefaultServices.cpp` 使用 `audio_get_audio_policy_config_file()` 解析所选 XML。`AudioPolicyConfigXmlConverter` 将 mix port、device port 和 route 转成带 port ID 的 AIDL 对象，`registerServices()` 据此注册 `android.hardware.audio.core.IModule/bluetooth`。Bluetooth Audio 的 `IBluetoothAudioProviderFactory` 负责后续软件编码会话。
2. **AudioPolicy 建立输出能力。** `AudioPolicyService` 初始化时优先向 AudioFlinger 请求 `getAudioPolicyConfig()`。AudioFlinger 通过 `DevicesFactoryHalAidl` 枚举已声明的 `IModule` 实例，从 `bluetooth` 取得 `getAudioPorts()` 和 `getAudioRoutes()`。`AudioPolicyConfig::loadFromAidl()` 将 mix port 转为 `IOProfile`，将 device port 转为 `DeviceDescriptor`，`HwModule` 再按 route 建立支持的设备列表。HAL 配置查询失败时，AudioPolicyService 走框架 XML 配置分支。
3. **AudioPolicy 打开或复用可用输出。** `onNewAudioModulesAvailableInt()` 会尝试打开能到达附接设备的 profile。成功后将相应设备加入可用列表，并保留普通混音输出。CarAudioService 通过 `AudioManager.getDevices(GET_DEVICES_OUTPUTS)` 获取可用的输出设备，再按 BUS 地址关联音区。`registerPolicyMixes()` 为 `RENDER` mix 优先关联已经打开且支持目标设备的输出。因此接耳机前就可能看到 `bt_headset_1` 或 `bt_headset_2`，具体取决于端口配置和开流结果。出现输出描述符仍需另查对应蓝牙会话是否就绪。
4. **实际开流建立运行时连接。** `SwAudioOutputDescriptor::open()` 把设备类型、BUS 地址和 `mixPortHalId` 传给 AudioFlinger。`DeviceHalAidl::openOutputStream()` 通过 `Hal2AidlMapper::prepareToOpenStream()` 获取或创建两侧 `AudioPortConfig`，建立或复用 mix 到 device 的 `AudioPatch`，然后用 mix port 的 **配置 ID** 调 `IModule::openOutputStream()`。AudioFlinger 为打开的输出分配 **I/O handle**，普通 PCM 输出由该 handle 对应的 `MixerThread` 承载。端口 ID、端口配置 ID、I/O handle 和蓝牙会话索引各有独立用途。

HAL 配置 BUS 设备端口时，`ModuleBluetooth::setAudioPortConfig()` 会查找或创建 `BluetoothAudioPortAidlOut` 代理。创建 patch 时，模块记录 mix handle 和 device port ID 的对应关系，创建 `StreamOutBluetooth` 时据此取得代理。`BluetoothAudioSession::GetAudioConfig(true)` 为双 A2DP 提供固定的 48 kHz、立体声、16 bit 配置，让 AudioPolicy 能在耳机尚未连接时尝试开流。开始向耳机传输时，代理仍会检查对应会话是否就绪。

## 扬声器正在播放时如何切换到 A2DP {#播放器路由}

以普通 `USAGE_MEDIA` PCM 播放为例：连接耳机后，播放器 UID 成功绑定到耳机音区，AudioPolicy 才能为这个播放器选择耳机 BUS。若原来在扬声器输出上播放，旧 Track 会失效，客户端在新的输出线程上恢复 Track，后续 PCM 从新的 Track 缓冲区进入 A2DP 输出链。

### 连接事件与播放器绑定

- `CarAudioService.mBluetoothReceiver` 将主栈、第二栈的 A2DP 连接广播分别映射到副驾、后排蓝牙音区。`setCarAudioZonesChange()` 更新音区可用性和区域首选音区，通知监听者。这一步没有给正在播放的 UID 设置 affinity。产品配置启用 `ro.vendor.audio.dual_a2dp` 时，`AudioService.handleBluetoothActiveDeviceChanged()` 对标准 A2DP active-device 通知提前返回，双耳机使用车载 BUS 路由。
- `A2dpService.setMediaPlayer(device, packageName)` 根据蓝牙设备取得对应的 zone index，并把绑定请求投递给 `A2dpStateMachine` 的 `Connected` 状态处理。`A2dpAudioZone` 先通过 `getOutputDeviceForUsage(zoneId, USAGE_MEDIA)` 识别地址包含 `BT_HEADPHONE` 的音区，再把播放器包名解析为 UID，调用 `CarAudioManager.setZoneIdForUid(zoneId, uid)`。第二栈可从蓝牙详情页手动选择播放器，也支持在设备激活或 AVRCP 播放器更新时自动发起绑定。自动分支取决于 `QuecConfig.isAutoBindMediaPlayerEnabled()` 和是否找到有效播放器。`setMediaPlayer()` 返回成功可能只表示请求已投递，绑定结果以 UID 映射为准。
- `CarAudioService.setZoneIdForUid()` 校验音区状态和 UID，临时移走该 UID 在旧区的音频焦点并移除旧映射。接着 `AudioPolicy.setUidDeviceAffinity()` 经 `AudioService` 和 native `AudioPolicyService` 到达 `AudioPolicyManager::setUidDeviceAffinities()`。`AudioPolicyMixCollection` 按设备类型和地址，把该 UID 从不匹配目标设备的兼容 mix 中排除，使其 `USAGE_MEDIA` 按规则匹配 BUS18 或 BUS19。绑定成功后，CarAudioService 将之前移走的焦点恢复到新音区。

### 旧 Track 失效，新输出接续 PCM

```mermaid
flowchart TD
    A["耳机连接，音区可用"] --> B{"播放器 UID 已绑定耳机音区？"}
    B -->|"未绑定"| C["沿用当前路由"]
    B -->|"绑定成功"| D["重算 MEDIA 的输出和 AudioMix"]
    D -->|"扬声器输出上的 Track 需要迁移"| E["旧 Track 设置 CBLK_INVALID"]
    E --> F["AudioTrack 恢复并重新选择 output"]
    F --> G["耳机输出线程写 BUS18 或 BUS19"]
```

1. **检测路由差异。** 设置 affinity 后，`checkForDeviceAndOutputChanges()` 调用 `checkOutputForAttributes()`。如果重新匹配得到的主 `AudioMix` 与旧 Track 不同，或者旧输出已无法到达新设备，AudioPolicy 会使对应策略的流失效。`invalidateStreams()` 按流类型收集客户端的 Track port ID，并经 `AudioFlinger::invalidateTracks()` 找到旧 Track。`Track::invalidate()` 在共享控制块设置 `CBLK_INVALID` 并唤醒客户端。
2. **重建 Track 并选择新 handle。** 普通 PCM `AudioTrack` 下次取写入缓冲区时，代理发现失效并返回 `DEAD_OBJECT`，客户端在 `restoreTrack_l()` 中重新调用 `createTrack_l()`。回调播放线程也会检查失效标志。AudioFlinger 在创建时重新调用 `AudioSystem::getOutputForAttr()`。当策略按 UID affinity 和 usage 选中耳机 BUS 的 `RENDER` mix 时，AudioPolicy 返回兼容输出的 `mIoHandle`。AudioFlinger 在该 handle 对应的线程创建服务端 Track。客户端若仍为 `STATE_ACTIVE`，则启动新 Track。
3. **从新 Track 继续写入。** 新 Track 使用新的共享缓冲区，后续 PCM 由 A2DP 对应输出的 `MixerThread` 混音，写进 `bt_headset_1` 或 `bt_headset_2` 对应的 HAL 输出流。其 `StreamBluetooth` 按设备 BUS 地址使用会话 0 或 1，把样本写进该会话的 FMQ。旧扬声器输出中已排队的 PCM 不会搬到耳机流，重建期间旧 Track 中未消费的帧可能丢失。

如果新旧路由可以共用同一 output handle，策略可通过 `setOutputDevices()` 更新该输出的 mix 到 device 的 patch。扬声器与耳机分别落在不同输出线程的场景则使用上述 Track 失效与恢复机制。直通、压缩 offload 或禁止重连的 Track 可能走 `DEAD_OBJECT` 返回分支，不能套用普通 PCM 的自动恢复过程。

副驾选用主栈、provider factory `/default` 和 `/dev/ttyHS0`，对应 QUPv3 SE17。后排选用第二套栈、`/new` 和 `/dev/ttyHS1`，对应 QUPv3 SE16。手机向车机播放时，手机是 Source，车机以 A2DP Sink 接收并解码，PCM 进入车机本地播放链。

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

应用的 native `AudioTrack` 通过 `obtainBuffer()`、`memcpy()`、`releaseBuffer()` 向服务端 Track 的共享环形缓冲区提交帧。AudioFlinger 的 `MixerThread` 通过 Track 的 buffer provider 取帧，混音后经 `AudioStreamOutSink::write()` 进入选定输出的 `StreamOutHalAidl::write()`。已打开的副驾、后排输出流各使用自己的 DataMQ。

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

在同一播放器连续播放普通 PCM 时，分别在扬声器播放中、耳机连接后、播放器绑定后取样。若镜像启用了自动绑定，用日志时间戳区分「连接」「UID 映射变更」和「Track 恢复」，它们可能发生得很接近。以下是源码推导出的核验方法，尚未在实车上采集这组切换记录。

```shell
adb shell getprop ro.boot.audio
adb shell getprop ro.vendor.audio.dual_a2dp
adb shell dumpsys car_service --services CarAudioService
adb shell dumpsys media.audio_policy
adb shell dumpsys media.audio_flinger
adb logcat -d -v threadtime | grep -E 'BluetoothReceiver zoneId|setZoneIdForUid|setUidDeviceAffinities|getOutputForAttr\(\) returns output|restoreTrack_l'
```

| 服务 | 检查字段 |
| --- | --- |
| CarAudioService | 用 `Car audio configuration path` 核对音区配置。用连接日志核对 zone 1 或 2 的连接事件，再查 `UID to Zone Mapping` 中该播放器的 UID 是否已映射到该音区。 |
| AudioPolicy | 在 `Outputs` 中分别记录原扬声器和耳机输出的 I/O handle，核对耳机的 `IOProfile` 为 `bt_headset_1` 或 `bt_headset_2`，设备地址为 BUS18 或 BUS19。然后比较切换前后该 UID 的活跃 client 所在的 handle。 |
| AudioFlinger | 在切换后的 I/O handle 对应线程核对 `Output devices address`，通过 `Client(pid/uid)` 和 `Session` 对齐播放器，并与 AudioPolicy 的客户端 `Port ID` 交叉核对活跃 Track。恢复 Track 后客户端 `Port ID` 可能发生变化。 |

播放轨 `Session ID`、设备 port ID、输出 I/O handle 和蓝牙会话索引属于不同命名空间。已匹配耳机输出的无声问题可进一步检查 `IsSessionReady()` 对应的会话索引、`OutWritePcmData()` 写入字节数和蓝牙侧读取字节数。

## 源码索引

以下 `qssi/` 和 `vendor/` 相对于 8397 的 `code/` 目录。两份源码树中部分路径同名，前缀用于区分核对位置。

| 范围 | 实现位置 |
| --- | --- |
| AWE 部署与拓扑 | `vendor/device/voyah/himalayas/himalayas.mk:881`；`vendor/vendor/voyah/prebuilts/audio/audio_vendor.mk:3` 和 `:30`、同目录的 `audio_policy_configuration.xml:57`、`bluetooth_audio_policy_configuration.xml:3`、`car_audio_configuration.xml:151`；`vendor/system/media/audio/include/system/audio_config.h:65` |
| HAL 发布与查询 | `vendor/vendor/qcom/opensource/audio-hal-ar/primary-hal/hal/default/DefaultServices.cpp:23` 和 `:64`；`vendor/hardware/interfaces/audio/aidl/default/AudioPolicyConfigXmlConverter.cpp:179`；`qssi/frameworks/av/services/audioflinger/AudioFlinger.cpp:2546` |
| APM 端口与开流 | `qssi/frameworks/av/services/audiopolicy/common/managerdefinitions/src/AudioPolicyConfig.cpp:84`；`qssi/frameworks/av/services/audiopolicy/managerdefault/AudioPolicyManager.cpp:7472`；`qssi/frameworks/av/media/libaudiohal/impl/DeviceHalAidl.cpp:533`、同目录的 `Hal2AidlMapper.cpp:879` |
| 蓝牙输出代理 | `vendor/hardware/interfaces/audio/aidl/default/bluetooth/ModuleBluetooth.cpp:140`、`:175`、`:211`，同目录的 `DevicePortProxy.cpp:134` 和 `:441`；`vendor/hardware/interfaces/bluetooth/audio/utils/aidl_session/BluetoothAudioSession.cpp:296` |
| 连接、应用与音区绑定 | `qssi/packages/services/Car/service/src/com/android/car/audio/CarAudioService.java:3362`、`:5342`、`:5704`，同目录的 `CarAudioDynamicRouting.java:117`；主栈 `qssi/packages/modules/Bluetooth/android/app/src/com/android/bluetooth/a2dp/A2dpAudioZone.java:125`；第二栈 `qssi/vendor/quectel/framework/packages/apps/BluetoothSecond/src/com/android/bluetooth_second/a2dp/A2dpService.java:720` |
| 选路、失效与恢复 | `qssi/frameworks/av/services/audiopolicy/managerdefault/AudioPolicyManager.cpp:1509`、`:4901`、`:8228`；`qssi/frameworks/av/services/audiopolicy/common/managerdefinitions/src/AudioPolicyMix.cpp:563`；`qssi/frameworks/av/services/audioflinger/Tracks.cpp:2124`；`qssi/frameworks/av/media/libaudioclient/AudioTrack.cpp:2186` 和 `:2877` |
| 播放轨及混音 | `AudioTrack.cpp` 中的 `write()`，`AudioFlinger.cpp` 中的 `createTrack()`、`openOutput_l()`，`Threads.cpp` 中的 `MixerThread::threadLoop_mix()` |
| HAL 流传输 | `StreamHalAidl.cpp` 中的 `transfer()`，`Stream.cpp` 中的 `StreamOutWorkerLogic::write()`，`StreamBluetooth.cpp` 中的 `transfer()` |
| 蓝牙会话与数据队列 | `A2dpSoftwareAudioProvider.cpp` 中的 `onSessionReady()`，`DevicePortProxy.cpp` 中的 `initSessionType()` 与 `writeData()`，`BluetoothAudioSession.cpp` 中的 `OutWritePcmData()` |
| Host 取数与编码 | `libbluetooth_quec*.so` 的 `btif_a2dp_source_read_callback()`、`ReadAudioData()`。后排 `libQuecBT_second.so` 的 `quec_bt_a2dp_source_data_register()`、`quec_a2d_sbc_encode_frames()` |
| HCI 与 UART | `libQuecBT*.so` 的 `hci_hal_get_interface()`、`bt_entry_main_hci_send()`，`quec_bt.conf` 的 `QUEC_BT_UART_PORT` 与 `QUEC_BT_UART_PORT2`，Android guest 设备树 `hsuart0`、`hsuart1` 与 `qcom_geni_serial_msm.c` |
