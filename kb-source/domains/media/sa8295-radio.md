---
title: SA8295 车载广播架构与实现（Android 13）
type: platform-realization
status: unreviewed
publish: true
description: 从 TDA7708、TDA7707 两颗调谐芯片出发，说明 Android 13 如何控制选台，SA8295 如何接收 FM 双声道音频、处理 DAB 基带采样并将声音送往功放。
date: '2026-12-14'
updated: '2026-12-28'
scope:
  software: Android 13
  hardware: Qualcomm SA8295
weight: 41
series: Android Radio
source_verified: '2026-12-28'
tags:
- 车载广播
- Android 13
- SA8295
- TDA7708
- TDA7707
- Radio
- BroadcastRadio
- HIDL
- FM
- DAB
- AGM
- Perfetto
attachments:
- images/radio/sa8295-fm.json
---

# SA8295 车载广播架构与实现（Android 13）

这套车载收音机由天线、两颗调谐芯片、Qualcomm SA8295 片上系统（System on Chip，SoC）、功率放大器（power amplifier，功放）和扬声器组成。天线接收多个电台的射频（Radio Frequency，RF）信号，调谐器（tuner）选出目标频道。驾驶员在屏幕上选择 87.5 MHz，控制命令从 Android 应用向下传到调谐器。声音则从接收前端进入 SA8295 的音频子系统，再送往功放和扬声器。

平台采用两种接收方式。调频广播（Frequency Modulation，FM）进入 SA8295 采集端时已经是左右声道的音频样本。数字音频广播（Digital Audio Broadcasting，DAB）送入处理器的则是带有幅度和相位信息的基带采样，软件还要从中恢复数字节目。这个分工决定了广播服务为什么既要控制芯片，又要管理音频设备和数字解调任务。

## 从应用到天线和扬声器

![Android 车载广播分层架构，收音机应用经 RadioManager、RadioTuner、系统广播服务及 HAL 控制 TDA7708 和 TDA7707，天线信号经接收前端与音频处理送往扬声器](../../assets/legacy/android-radio-architecture.png)

*图 1　车载广播的控制路径与信号路径。蓝色实线表示调用，蓝色虚线表示通知，绿色表示硬件接口和信号。图中的应用采用 Android 参考应用名称。本平台使用 HIDL 2.0，底层的 `ITunerSession` 属于这一路径。图中并列的 AIDL 方案将会话操作合并到 `IBroadcastRadio`。底部合并画出了音频与数字基带，两种数据的处理位置见图 2。*

1. **从屏幕向下看选台。** 应用通过 `RadioManager` 找到模块，用 `RadioTuner` 发送频率。系统进程 `system_server` 中的 `BroadcastRadioService` 管理模块和客户端会话。广播硬件抽象层（Hardware Abstraction Layer，HAL）把通用调谐请求转换为芯片操作。控制总线传输设定值和状态。
2. **从天线向右看声音。** 调谐芯片从混合信号中选出频道。FM 接收链路恢复音频，采集端把样本送入音频系统，播放端将节目送往数字信号处理器（Digital Signal Processor，DSP）和功放。应用进程只持有控制接口，无须逐帧读写声音。
3. **从调谐器向上看显示。** 接收状态、频率和电台信息经广播 HAL 回调系统服务，再送到应用。即使播放端已关闭，接收机仍可以保持当前频率，应用也可以继续显示电台。

### 两颗调谐芯片的分工

本平台在同一条集成电路间总线（Inter-Integrated Circuit，I²C）上识别到 `TDA7708LX52` 和 `TDA7707EB`。两颗器件使用不同的从设备地址，控制软件可以分别选择目标。芯片初始化涉及器件识别、引导代码加载与校验，以及音频或基带接口配置。这些操作在服务启动阶段完成，日常换台只需更新目标频率和相应的接收参数。

| 器件 | 本平台承担的工作 | 向后级提供的数据 |
| --- | --- | --- |
| TDA7708 系列，识别型号 `TDA7708LX52` | 调幅广播（Amplitude Modulation，AM）和 FM 接收，FM 选频、解调及立体声处理 | FM 音频进入双声道采集端。广播数据系统（Radio Data System，RDS）信息可经控制路径上报 |
| TDA7707 系列，识别型号 `TDA7707EB` | 为数字接收链路选择射频频道，提供基带信号 | 同相与正交（In-phase and Quadrature，I/Q）采样进入 SA8295，由软件执行数字解调 |
| SA8295 | 运行 Android 应用、广播服务和厂商 HAL，管理采集与播放，执行数字接收任务 | 将可播放音频送往功放方向的硬件后端，向应用返回节目信息 |

TDA7707 本身也支持 AM/FM。表中列的是这套系统的任务分配。芯片可支持的制式、板上接入的信号、Android 对应用公开的模块是三个不同层次。器件能力可对照 ST 的 [TDA7708 系列说明](https://www.st.com/en/automotive-infotainment-and-telematics/tda7708.html)、[TDA7707 产品说明](https://www.st.com/en/automotive-infotainment-and-telematics/tda7707.html)和[调谐器系列对照表](https://www.st.com/content/dam/ces23/pdf/audio-amp-tuners-presentation-ces-2023.pdf#page=4)。

![SA8295 的两种接收方式，TDA7708 输出左、右声道 PCM，TDA7707 提供需要软件解调的 I/Q 基带采样](images/radio/sa8295-reception.svg)

*图 2　蓝色实线突出 FM 音频路径，灰色点线表示 DAB 接收路径。右列给出生成数字音频的条件。两列按数据处理阶段对照，不表示同时播放两套节目。*

### 控制总线、音频总线和采样数据

I²C 总线传递调谐参数和芯片状态。持续到达的音频和基带采样使用单独的数据接口。图 1 中 `i2c-dev` 提供用户空间访问 I²C 设备的入口，`snd-pcm` 表示内核声音子系统中的音频流接口。高速基带采样另有设备驱动。

| 接口或数据 | 传输内容 | 数据在接收端的意义 |
| --- | --- | --- |
| I²C | 器件配置、调谐控制、状态 | 设备地址选择芯片，频率参数选择频道 |
| 集成电路间音频总线（Inter-IC Sound，I²S）与时分复用（Time Division Multiplexing，TDM）接口 | 按时钟连续传送的数字样本 | 接收端依据接口用途、帧同步和时隙配置解释样本 |
| 脉冲编码调制（Pulse Code Modulation，PCM） | 此处是每个采样时刻的左右声道幅值 | 可进入音量、混音和功放处理 |
| I/Q 采样 | 同一接收信号的两个正交分量 | 两个分量合在一起描述一个复数样本，供同步和解调使用 |

即使一条接口每次都交付两个数，含义也可能完全不同。FM 采集端的 `(L, R)` 对应两个声道。DAB 输入端的 `(I, Q)` 表示 `I + jQ`，其中 j 为虚数单位。将 I 和 Q 分别送到左、右扬声器无法得到广播节目。

## 开机与广播模块建立

软件分为应用进程、`system_server` 和厂商广播 HAL 进程。应用与系统服务之间使用 Binder 进程间通信（Inter-Process Communication，IPC）。系统服务和广播 HAL 之间使用 HAL 接口定义语言（HAL Interface Definition Language，HIDL）2.0。Android 接口定义语言（Android Interface Definition Language，AIDL）版本的广播 HAL 则把控制操作直接放在模块接口上，详见 [Android 16 两种 HAL 的资源边界](../../platform/audio/android-radio-architecture.md#两种-hal-的资源边界)。

### 服务实例与硬件初始化

系统镜像声明 `android.hardware.broadcastradio` 特性。启动配置按广播使能条件启动 `android.hardware.broadcastradio@2.0-service`。这个进程包含厂商调谐控制、音频后端和数字接收组件。框架通过 HIDL 服务注册通知认识它，内部如何组织芯片则由厂商实现决定。

| 对象 | 创建或选择它的一方 | 在这套系统中的含义 |
| --- | --- | --- |
| 调谐器件 | 硬件设计和初始化程序 | I²C 上可分别寻址的两颗芯片 |
| 接收任务 | 厂商广播 HAL | FM 与 DAB 可以分别保存中心频率、采集和解调状态 |
| `IBroadcastRadio` 实例 | HAL 向服务管理器注册 | 厂商接口（Vendor Interface，VINTF）清单及启动配置声明 `amfm`、`dab`。已有运行记录能确认 `amfm` 注册，独立 `dab` 实例的可用性取决于实际启动配置 |
| 广播模块 ID | `system_server` 中的广播服务 | 服务按实例名建立 `RadioModule`，向应用提供可枚举的模块 ID |
| 客户端会话 | 应用调用 `openTuner()` | 每个客户端获得自己的控制入口和回调，同一模块可以共享底层调谐资源 |

例如，广播进程可以同时维护 87.5 MHz 的 FM 状态和 208.064 MHz 的 DAB 接收任务。这解释了为什么系统只有一个已确认的 `amfm` 注册实例，也能观察到数字采样线程运行。要向两名乘客分别播放两个节目，还需要可独立控制的接收资源、两条可用音频通路以及各自的音区路由。

### 应用建立会话

收音机应用调用 `RadioManager.listModules()`，取返回列表首项的 `getId()`，再用 `openTuner(moduleId, null, true, callback, handler)` 打开会话。这里的选择策略依赖当前模块排列。移植到多模块设备时，应按标识类型、频段和音频输入的对应关系选择模块。

`system_server` 为客户端创建 Java `TunerSession`。第一次打开某个 HIDL 2.0 模块时，`RadioModule` 调用 `IBroadcastRadio.openSession()`，将返回的 `ITunerSession` 缓存起来。后续客户端可复用该会话。应用侧看到的 `RadioTuner` 包装的是自己的 Binder 接口，只有 HAL 知道该操作最终落到哪颗芯片。

## FM 选台与节目信息

### 频率如何传到调谐器

驾驶员在频率刻度上选择 87.5 MHz。应用把它转换为以 kHz 为单位的 `87500`，放进节目选择器（program selector，`ProgramSelector`）的主标识。

1. 应用通过 `RadioTuner.tune()` 提交选择器。客户端代理把它发给 `system_server` 中的 `ITuner`。
2. HIDL 适配层将 Java 的 `IDENTIFIER_TYPE_AMFM_FREQUENCY` 转为 HAL 的 `AMFM_FREQUENCY_KHZ`，保留数值 `87500`，调用 `ITunerSession.tune()`。
3. 厂商 HAL 控制接收前端选择该频率。调谐器选出目标频道，恢复 FM 复合基带并解出左右声道。若电台提供 RDS，还可以分别解出台名、节目类型和备用频率。详见[立体声与台名的分离过程](../../platform/audio/android-radio-architecture.md#一路-fm-信号中的立体声与台名)。
4. HAL 通过 `onCurrentProgramInfoChanged()` 报告当前节目。系统服务更新模块状态，应用通过 `RadioTuner.Callback.onProgramInfoChanged()` 收到频率和节目对象。台名等信息可以稍后更新。

### 手动步进、自动搜台与电台列表

本平台的 FM 频段为 87.5–108.0 MHz。一组启动配置先使用 100 kHz 步进，随后 HAL 收到新的厂商参数，将步进改为 50 kHz 并重新设置频段。AM 配置示例为 522–1 710 kHz，步进 9 kHz。

| 用户操作 | Android 13 控制入口 | 从 87.5 MHz 出发的含义 |
| --- | --- | --- |
| 拖动到指定频率 | `tune(selector)` | 直接指定目标频率，不要求先取得电台列表 |
| 向上微调一次 | `step()` | 100 kHz 配置下到 87.6 MHz，50 kHz 配置下到 87.55 MHz。落点可能没有节目 |
| 搜索下一个台 | `scan()` | 接收机搜索符合停台条件的候选频率，可能跨过多个步进 |
| 打开电台列表 | `getDynamicProgramList()` | 订阅可用节目集合。列表增删和当前收听节目分别更新 |

步进改变时，界面的频率精度也要随之变化。50 kHz 间隔对应 0.05 MHz，若始终只显示一位小数，87.55 MHz 和相邻频点就可能显示成同一个值。内部保存整数 kHz，显示时按区域配置格式化，可以避免这种歧义。

## 从 FM 采集到扬声器

### 焦点、调谐与静音分别控制什么

应用向 Android 音频服务申请音频焦点（audio focus），用它协调广播与导航、电话和其他媒体的播放。调谐会话负责选择节目。实际是否把声音送往扬声器，还取决于播放端是否启动。

Android 的硬件音源（hardware audio source，`HwAudioSource`）方案要求音频系统提供可枚举的调谐器输入。本平台的主音频策略配置中没有 `AUDIO_DEVICE_IN_FM_TUNER`，应用在这次播放时也没有可用的 `HwAudioSource`。平台采用广播 HAL 内部的音频后端。

应用把静音要求作为厂商参数交给 `RadioTuner.setParameters()`。`system_server` 将键值对转换为 HIDL 参数，通过 `ITunerSession.setParameters()` 送到广播 HAL。HAL 中的音频库 `libradiotinyalsa.so` 负责打开和关闭播放设备。标准 `RadioTuner.setMute()` 在这套 HIDL 适配层里只修改 Java 会话的静音标志。两个接口的作用范围不同。

### 采集流、播放流与硬件后端

高通音频图管理器（Audio Graph Manager，AGM）负责连接音频流和硬件接口。广播进程内的音频库分别为采集端和播放端保存 PCM 句柄以及混音器（mixer）控制句柄。前者读写样本，后者配置数据格式、处理模块和路由。

| 接口 | 采样率 | 通道数 | 每样本位数 | 作用 |
| --- | ---: | ---: | ---: | --- |
| FM 采集用例 `radio_fm_capture` | 48 kHz | 2 | 16 bit | 从 `TDM-LPAIF_SDR-TX-TERTIARY` 方向采集解调后的左右声道 |
| 播放端 PCM 流 | 48 kHz | 2 | 16 bit | 接收需要播放的双声道样本 |
| 功放方向的 `radio_amp` 后端 | 48 kHz | 16 | 32 bit | 通过 `TDM-LPAIF_RXTX-RX-PRIMARY` 连接功放方向的硬件接口 |

**采集端**配置设备格式、采集流和接口元数据，将流连到相应的 TDM 接口，以 `PCM_IN` 打开设备并启动采集。音频库提供 `pcm_read()` 读取入口。只要采集保持打开，接收端就可以继续工作。

**播放端**独立配置输出设备和播放流，建立 AGM 连接，设置 PCM 格式转换器，再以 `PCM_OUT` 打开并启动设备，设置音量。播放端通过 `pcm_write()` 接收样本。关闭时先停止播放，再断开流与设备的连接，释放 PCM 和混音器句柄。采集端有独立的关闭操作。

这里的两通道和十六通道描述不同接口。双声道节目只包含左、右两个声道。硬件后端可以把多个通道组织在一条 TDM 链路上，实际使用的时隙、DSP 通道映射和功放输出共同决定哪个扬声器发声。仅靠格式表不能推出通道复制方式、实际扬声器数或采集缓冲区与播放缓冲区的交接算法。

### 采样参数与缓冲时间

每个 16 bit 样本占 2 字节。双声道的一帧（audio frame）包含同一采样时刻的左右样本，共 4 字节。48 kHz 时每秒产生 `48 000 × 4 = 192 000` 字节。用这个速率可以把设备侧的字节数还原成音频时长。

| 参数 | 计算 | 物理含义 |
| --- | --- | --- |
| 采集周期（period）7 680 字节 | 7 680 ÷ 4 = 1 920 帧，1 920 ÷ 48 000 = 40 ms | 一次采集周期对应的音频量 |
| 播放缓冲区（buffer）15 360 字节 | 15 360 ÷ 4 = 3 840 帧，3 840 ÷ 48 000 = 80 ms | 播放缓冲区全部填满时可容纳的音频量 |

采集端按 `period_size` 换算字节数，播放端按 `pcm_get_buffer_size()` 换算整个缓冲区容量。采集与播放可以重叠，启动时也未必填满整个缓冲区，因此这两个数不能相加得到首声时延（time to first audible sound）。

## 一次 FM 播放的事件顺序

### 恢复收听 87.5 MHz

用户通过语音选择 FM 87.5 MHz。在请求到来前，广播 HAL 已经在报告 `87500` kHz 的接收状态，FM 采集端也已打开。这是一次在原频率上恢复播放的过程。下图以应用获得媒体焦点为零点，标注来自同一次播放的实测事件。

![应用获得焦点后静音选台，收到 87.5 MHz 节目回调后解除静音，HAL 内的音频库启动播放，切换媒体后关闭播放端](images/radio/sa8295-fm.svg)

*图 3　FM 87.5 MHz 恢复播放与切换媒体的时序。中间列是广播 HAL，右列是同进程的音频库。箭头省略系统服务的转发，图例中的“待核实”仅指组件供应方归属。*

- **保持静音并确认当前台。** 应用获得焦点后先要求静音，再发出 87.5 MHz 调谐请求。HAL 在约 5.3 ms 时收到请求，约 15.9 ms 时报告 `TUNED`，应用约 19.1 ms 时收到节目回调。逻辑频率和物理频率都为 `87500` kHz。
- **接通播放端。** 约 20.9 ms 时 HAL 收到解除静音参数，随后音频库配置功放方向的播放设备。约 44.7 ms 时音量设置完成。这个时间点描述控制操作的进度。测量首声时延还需在目标扬声器同步采集可识别的声音。
- **切换到蓝牙音乐。** 约 22.9 s 后，媒体源切换与音频焦点丢失先后到达，应用两次提出静音要求。音频库关闭播放端后，广播进程仍能上报接收状态。播放端应允许重复静音请求，避免重复关闭已经释放的设备。

### 选中节目与允许播放

这次交互中有三个相互独立的状态。接收机知道当前频率，应用知道用户选择了哪种媒体，音频库知道播放设备是否打开。把三者分开，才能解释同一个频率如何经历播放、临时打断和恢复。

| 场景 | 接收机与调谐会话 | 应用与播放端 |
| --- | --- | --- |
| 原频率恢复播放 | 接收机可能已在工作，应用重新确认目标节目 | 取得焦点，确认当前节目后解除静音 |
| 收听中切台 | 同一会话提交新目标，等待对应的节目状态 | 在切换期间保持静音，避免旧台残音或过渡噪声 |
| 导航或电话临时打断 | 可以保留当前节目和会话 | 按音频策略降低音量或暂停，恢复前确认广播仍是当前媒体 |
| 用户改选其他媒体 | 接收任务可按后台业务需求继续运行 | 关闭广播播放端，迟到的调谐回调不得自行恢复声音 |

首行和末行对应图 3 的运行过程。中间两行是基于上述职责划分的交互设计，具体衰减、暂停与保持时间由产品策略决定。

## 数字广播的接收与软件解调

### 高速 I²S 与 I/Q 缓冲区

TDA7707 在数字接收链路中输出基带采样。高速 I²S 接口传送这些样本，驱动通过直接内存访问（Direct Memory Access，DMA）写入接收缓冲区。广播 HAL 进程通过内存映射（memory mapping，`mmap`）读取这块数据。与应用收到的节目回调相比，这条路径传输的数据更连续，处理节奏由采样时钟和缓冲周期决定。

1. 设备持续写入样本。每完成一个数据周期，驱动设置可读状态并唤醒等待队列。
2. 用户空间的输入线程通过 `poll()` 等待数据。驱动同步 DMA 缓存并更新共享写入位置，读取方据此取得新到达的 I/Q 样本。
3. 软件定义无线电（Software-Defined Radio，SDR）处理数字基带。接收机需要完成同步、解调和纠错，取得复用信号内的业务目录，再按用户选择提取并解码相应的音频分量。

因此，采样线程可以在还没有有效节目时持续工作。以本平台 208.064 MHz 的接收任务为例，能读到采样、能报告输入电平、能解出数字帧、能播放所选节目是四个不同阶段。已有记录能说明输入和 SDR 任务在运行，尚未展示该频率下完整的 DAB 音频播放过程。

### 广播进程中的工作分配

广播 HAL 同时承担调谐控制、I/Q 输入和软件解调。一次同版本的 Perfetto 系统追踪（system trace）覆盖 8 个处理器核心、21.326 s。按线程累加实际占用处理器的时间，广播 HAL 合计运行 3 452.9 ms，应用进程合计运行 13.2 ms。下表以 HAL 自身的累计运行时间为分母。追踪中有跳过性能采样和缓冲区补写失败提示，数据仅用于说明这个窗口中的工作分配。

| 工作 | 线程 | 运行时间 | 占广播 HAL 运行时间 |
| --- | --- | ---: | ---: |
| 数字解调 | `sdrMainTask` | 1 069.1 ms | 31.0% |
| I/Q 输入 | `thrHSI2s(0)` | 865.3 ms | 25.1% |
| 调谐控制 | 3 个 `radiomai` 线程 | 878.5 ms | 25.4% |
| 其他处理 | 主循环、PCM、Binder 等线程 | 640.0 ms | 18.5% |

按未取整数据计算，数字解调与输入两项合计约占 HAL 运行时间的 **56.0%**。这个比例说明，是否保持后台数字接收任务，会影响处理器负载。后台搜台、公告接收或业务跟随需要持续接收时，关闭播放设备仍要保留相应任务。没有这类需求时，可以在最后一个使用者退出后停止采样和解调。该追踪与图 3 的播放记录分属不同时段，不能把这些开销全部归给一次 FM 播放。

## 会话与硬件资源的释放

广播模块、客户端会话、音频设备和后台接收任务各有释放条件。应用离开列表时可以只撤销列表订阅。用户切换媒体时可以关闭播放端，同时保留当前频率。最后一个客户端关闭后，框架才释放共享的 HIDL 会话，厂商实现再按后台业务需要决定哪些接收资源继续工作。

接收线程可能在会话退出期间送回状态。安全的关闭顺序是先停止向该会话派发新任务，注销监听器，再等已经开始的回调退出，最后释放回调引用、同步对象和会话资源。等待时应释放回调退出所需的锁。重新打开后，应用按新会话处理事件，防止上一次选台的结果改变当前播放状态。

如果广播 HAL 进程重启，系统服务会重新发现注册实例。模块 ID 可能沿用原值，旧会话却已失效。应用需要重新枚举并打开会话，从当前媒体选择和焦点状态判断是否恢复播放。接收机能重新报告频率与用户仍希望收听广播是两个独立条件。

## 实现与资料

本文对应一套 Android 13 的 SA8295 集成。器件分工、启动条件和音频格式依据平台配置、音频库实现及 2026 年 12 月的运行记录。这里的厂商静音方式和音频后端配置只适用于这套集成。

- [Android 13 广播服务的 HIDL 2.0 适配层](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/android13-release/services/core/java/com/android/server/broadcastradio/hal2/)和[广播 HAL 接口](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/android13-release/broadcastradio/2.0/)分别说明会话共享及调谐、厂商参数的接口约定。
- [Android 16 车载广播框架与参考设计](../../platform/audio/android-radio-architecture.md)介绍标准音源接入、节目列表和软件桥接，可与本平台的 HAL 内部播放方式对照。
- [Linux I²C 用户空间接口](https://docs.kernel.org/i2c/dev-interface.html)与 [ALSA PCM 接口](https://www.alsa-project.org/alsa-doc/alsa-lib/pcm.html)说明控制总线访问、音频帧、周期和缓冲区。
- [图 3 的可编辑时序模型](images/radio/sa8295-fm.json)保留了各事件的相对时间。[Perfetto 系统追踪](../../tools/perfetto.md)介绍采集与查看方法。
