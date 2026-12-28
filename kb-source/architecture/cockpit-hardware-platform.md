---
title: 智能座舱域控制器的硬件平台化设计与接口解耦
type: architecture
status: reviewed
publish: true
description: 平台 A 和平台 B 沿用部分外设插座。两代计算模块的焊球排列不同，平台 B 重新设计了计算主板和板间供电接口。
date: '2026-12-28'
updated: '2026-12-28'
scope:
  hardware: 双板座舱域控制器，平台 A 与平台 B
tags: [座舱域控制器, 硬件平台化, 接口解耦, SoC, SiP, SoM, GMSL2, FPD-Link, USB, 车载以太网]
attachments:
- attachments/platform-io-camera.drawio
- attachments/platform-io-display.drawio
- attachments/platform-io-usb.drawio
- attachments/platform-io-ethernet.drawio
- attachments/platform-io-vehicle.drawio
---

# 智能座舱域控制器的硬件平台化设计与接口解耦

平台 A 和平台 B 的座舱域控制器（Cockpit Domain Controller）采用不同的片上系统（System on Chip，SoC）。两代主板都通过绿色四联同轴插座的第 2 通道（`CH2`）连接仪表屏。

板内的串行器（serializer）将 SoC 输出的视频转换为屏端接收的平板显示链路（Flat Panel Display Link，FPD-Link）信号。平台 A 使用 DS90UB981 接收 MIPI DSI 视频，平台 B 改用 DS90UB983 接收 DisplayPort 视频。

## 1. 整车外设与接口面板

![平台 B 接口面板的插接面视图，上排为供电、车辆信号、USB、调试和天线，下排为网络、视频与数据接口](images/platform-panel.png)\
**图 1**　平台 B 的域控制器接口面板

从插接面看，电源与接口板的连接器（connector）位于上排（P1～P6），计算主板的连接器位于下排（M1～M8）。编号按图中位置从左至右排列。白色 M5 的位置按连接器色码推定。侧面两个接头连接冷却回路。

| 接口组 | 车辆或外设侧 | 整车侧接口参数 |
| --- | --- | --- |
| P1、P2 | 整车供电、车身通信、功放、麦克风及屏幕控制 | 端子定义、电流容量、唤醒电平和上电顺序 |
| P3、P4、M8 | 通用串行总线（Universal Serial Bus，USB）外设与刷写 | 数据速率、主机和设备角色、供电方向 |
| P5 | 串口调试 | 调试信号定义、电平 |
| P6 | 收音天线 | 射频通道、天线供电和诊断方式 |
| M1 | 车载以太网（Automotive Ethernet） | 对端类型、物理端口数量、链路速率和线束规格 |
| M2～M4 | 摄像头、环视图像和外部视频输入，含预留位置 | 通道分配、视频制式、同轴供电及同步方式 |
| M5～M7 | M5 接收视频，M6、M7 驱动座舱显示屏 | 传输方向、接收端协议、显示时序与控制信号 |

四联高速微型同轴连接器（[High-Speed FAKRA-Mini，HFM](https://osi.rosenberger.com/product/hfm-high-speed-fakra-mini/)）在一个外壳内集成四个同轴接点，每个接点都有独立的中心导体和屏蔽导体。平台 B 的整车线束（wiring harness）用 M3 的两个接点传输四路环视图像。

## 2. 主板功能分区与复用范围

![平台 B 计算主板俯视示意。绿色为可复用的插座选型，橙色为接口适配电路，蓝色为需重新设计的计算区，灰色标注板间互连与装配约束](images/platform-board-zones.png)\
**图 2**　平台 B 的计算主板与换代范围

平台 B 的计算主板沿板边布置 M1～M8，接口适配电路位于插座与计算模块之间。图中器件位置和走线均为示意。

### 2.1 计算子系统

SoC B 与动态随机存取存储器（Dynamic Random Access Memory，DRAM）集成在同一个系统级封装（System in Package，SiP）内。通用闪存存储器（Universal Flash Storage，UFS）、电源管理芯片（Power Management Integrated Circuit，PMIC）、参考时钟和复位电路位于封装外。

在印制电路板（Printed Circuit Board，PCB）上，供电焊球的位置影响电源平面（power plane）与去耦电容（decoupling capacitor）的布局，高速信号焊球的位置影响差分线对（differential pair）从封装下方引出的路径。

### 2.2 外设接口子系统

解串器（deserializer）从 M2～M4 接收同轴视频，经板内相机接口向 SoC 输出图像数据。串行器通过 M6、M7 向各屏幕输出视频。串行器与解串器合称 SerDes，线缆侧匹配外设的协议和速率，板内侧匹配 SoC 的端口类型和带宽。

### 2.3 车辆控制子系统

平台 B 的微控制器（Microcontroller Unit，MCU）位于上层电源与接口板，连接车辆总线收发器，控制计算主板的供电、唤醒和复位。MCU 与 SoC 通过板间信号交换运行状态。

### 2.4 上下板互连

平台 A 的两组板对板连接器（Board-to-Board Connector，B2B）同时承载信号和供电。平台 B 将信号分配给两组连接器，电源和地改用第三组连接器上的并联端子。平台 A 的接口板缺少这组供电连接器，无法直接为平台 B 的主板供电。

## 3. 计算平台的替换方式

### 3.1 SoC、SiP 与计算核心板

两个平台的[系统级封装](https://ase.aseglobal.com/system-in-package/)均采用球栅阵列（Ball Grid Array，BGA）。回流焊（reflow soldering）将封装底部的焊球与计算主板上的焊盘连接。

系统模块（System on Module，SoM）把处理器、内存及配套电路集成在一块核心板上。[插接式核心板](https://docs.amd.com/r/en-US/ds987-k26-som/Module-Description)通过连接器与载板（carrier board）配合。图 3 右侧的 SiP 焊在核心板上，拆装时随整块核心板一起更换。

![左侧为 SiP 通过 BGA 焊装到主板，右侧为搭载 SiP 的计算核心板通过板间连接器与载板配合](images/platform-package.png)\
**图 3**　焊装式 SiP 与插接式 SoM 的装配关系

### 3.2 两代计算模块的硬件差异

SiP B 的焊球数量和排列与 SiP A 不同，原主板的焊盘无法沿用。平台 B 按新封装重新设计计算主板，保留了部分外围电路和插座选型。

| 设计对象 | 主板改版涉及的参数 |
| --- | --- |
| 封装与内存 | 封装外形、焊球分布、内存配置与布线约束 |
| 电源、时钟与复位 | 各路电压与峰值电流、上电顺序、时钟稳定时间、复位释放条件 |
| 高速端口 | 摄像头、显示、存储与网络的控制器分配、引脚复用、通道带宽 |
| 机械与散热 | 封装高度、发热位置、导热垫压缩量、散热器接触面、上层板净空 |

### 3.3 三种换代路径

![兼容器件可沿用原板，平台 A 到 B 需要新版主板，插接式核心板可在板间接口兼容时保留载板](images/platform-change.svg)\
**图 4**　兼容换料、主板改版与核心板替换

在插接式 SoM 方案中，串行器位于载板时，板间连接器传输 SoC 原生的视频信号。串行器位于核心板时，板间连接器和载板走线传输车用串行信号，其插入损耗（insertion loss）计入车用链路的损耗预算。

## 4. 外设接口的解耦机制

### 4.1 摄像头输入与图像通道分配

平台 B 的四路环视图像经两条第二代千兆多媒体串行链路（Gigabit Multimedia Serial Link 2，GMSL2）进入黑色四联插座 M3，每条链路承载两个视角。解串器 [MAX96792A](https://www.analog.com/en/products/max96792a.html) 通过同一个相机串行接口（Camera Serial Interface 2，CSI-2）向 SoC B 输出四路图像流，每路分配一个虚拟通道（Virtual Channel，VC）。

![平台 B 的两条环视输入经 M3 和双路解串器汇入 SoC B 的 CSI-2 接收端口](images/platform-io-camera.svg)\
**图 5**　两条同轴链路承载四路环视图像　[可编辑图源](attachments/platform-io-camera.drawio)

| 位置 | 编号依据 | 左、右视角 | 前、后视角 |
| --- | --- | --- | --- |
| M3 插座 | 平台 B 系统框图的通道分配 | `CH1` | `CH2` |
| MAX96792A 输入 | 解串器驱动的接收链路 | Link B | Link A |
| SoC B 的 CSI-2 接收端 | [环视采集配置](camera-system-architecture.md#2-座舱硬件接入拓扑与通道映射) | `VC2`、`VC3` | `VC0`、`VC1` |

按视角分组推断，`CH1` 接 Link B，`CH2` 接 Link A。该接线关系尚无同版主板网表（netlist）或通断测量结果佐证。

平台 A 的同型号插座将四条通道全部接入一颗 MAX96712。平台 B 将 `CH3`、`CH4` 接入另一颗解串器 MAX96756，使用独立的 CSI-2 端口。系统框图中，`CH3` 的外设端空置，`CH4` 分配给外部视频。环视采集配置未启用这颗 MAX96756。

采用[同轴供电](https://www.analog.com/en/resources/design-notes/how-to-use-gmsl-linefault-detection-for-power-over-coax.html)（Power over Coax，PoC）的直连摄像头从同轴线取电，沿同一条线回传视频。域控制器侧的供电电路负责注入直流电、限流和故障检测。

### 4.2 显示输出与串行器选型

[DS90UB981-Q1](https://www.ti.com/product/DS90UB981-Q1) 的输入为 MIPI 显示串行接口（Display Serial Interface，DSI），[DS90UB983-Q1](https://www.ti.com/product/DS90UB983-Q1) 的输入为显示端口（DisplayPort，DP）。两者均支持 FPD-Link III 和 IV。绿色插座的 `CH1` 连接抬头显示器（Head-Up Display，HUD），`CH2` 连接仪表屏。

![平台 A 的主板原理图与平台 B 的系统框图分别标出 HUD 及仪表屏的串行链路，上游接口由 DSI 变为 DP](images/platform-io-display.svg)\
**图 6**　两份硬件设计图中的显示接口与串行器　[可编辑图源](attachments/platform-io-display.drawio)

平台 A 的原理图采用 1920 × 720 仪表屏，HUD 和仪表两路输出均标为 FPD-Link III。平台 B 的系统框图将 HUD 标为 IV，仪表标为 III。

两套 1920 × 480 仪表方案的驱动均将 HUD 配置为 III、仪表配置为 IV，串行器的发送端口分配相反。

| 1920 × 480 仪表方案 | HUD（III） | 仪表（IV） | 映射依据 |
| --- | --- | --- | --- |
| 平台 A | `TX0` | `TX1` | 串行器的端口模式、视频时序与映射配置 |
| 平台 B | `TX1` | `TX0` | 串行器的端口模式与各屏链路诊断选用的端口 |

中控屏、副驾屏和扶手屏接在 M6。平台 B 系统框图将两颗 MAX96855A 的四路同轴输出标为 GMSL2，各路实际工作模式尚未确认。

### 4.3 USB 数据通道、供电与端口模式

平台 B 的 [PTN3222](https://www.nxp.com/products/PTN3222) 将 SoC B 的嵌入式 USB 2.0（embedded USB 2.0，eUSB2）信号转换为 USB 2.0 的 D+、D− 差分信号。差分线对经板间连接器和 [TPS25846-Q1](https://www.ti.com/product/TPS25846-Q1) 的数据开关接至 P3。TPS25846-Q1 同时为外设提供 USB 总线电源（VBUS）。

![平台 B 的 P3 接口，USB 数据经过电平转换和数据开关，接口板单独提供 VBUS](images/platform-io-usb.svg)\
**图 7**　P3 在主机模式下的数据和供电路径　[可编辑图源](attachments/platform-io-usb.drawio)

P3 电路将 TPS25846-Q1 的 `CTRL1` 上拉至 3.3 V，MCU 通过晶体管切换 `CTRL2`，可选择[两种下行端口模式](https://www.ti.com/lit/ds/symlink/tps25846-q1.pdf#page=35)。

| 器件使能时的端口模式 | `CTRL1` | `CTRL2` | 器件行为与板级限制 |
| --- | --- | --- | --- |
| 标准下行端口（Standard Downstream Port，SDP） | 高 | 低 | SoC 为主机，向外设供电 |
| 充电下行端口（Charging Downstream Port，CDP） | 高 | 高 | SoC 为主机，支持充电识别 |
| [客户端模式（Client Mode）](https://www.ti.com/lit/ds/symlink/tps25846-q1.pdf#page=36) | 低 | 任意 | 内部降压转换器（buck converter）关闭，数据开关导通。P3 无法单独通过 `CTRL2` 进入此模式 |

P4 使用独立的供电开关，数据线绕过 P3 的充电控制器。P5、M5 和 M8 均采用 Type-C 外形，分别用于串口调试、DP 视频输入和 USB 数据传输。

两代主板的黑色 Type-C 数据口均独立布设 USB 2.0 和超高速（SuperSpeed，SS）线对。平台 A 的 USB 2.0 信号经 RTQ2117C 接到该口，平台 B 的 M8 则由 PTN3222 转换 eUSB2 信号。平台 A 系统框图中的 RTQ2117A 连接独立的 Type-A 口。

### 4.4 车载以太网与交换拓扑

平台 A 的以太网媒体访问控制器（Media Access Controller，MAC）通过精简千兆媒体独立接口（Reduced Gigabit Media Independent Interface，RGMII）连接 RTL9010ARG。该物理层收发器（physical layer transceiver，PHY）通过一对差分线连接外部设备。

平台 B 在 SoC 与 M1 之间增加了 RTL9071CP 交换芯片。[电子后视镜的视频报文](camera-system-architecture.md#43-后视镜的网络带宽)从 M1 的一条单对双绞线千兆以太网链路（1000BASE-T1）进入交换芯片，再经板内的 `5GBASE-R` 链路到达 SoC B 的以太网控制器 0。

![平台 B 的以太网控制器 0 经 5GBASE-R 连接交换芯片，M1 的一条 1000BASE-T1 链路接入整车网络](images/platform-io-ethernet.svg)\
**图 8**　以太网控制器 0 的数据路径与交换芯片管理接口　[可编辑图源](attachments/platform-io-ethernet.drawio)

系统框图将两路板内接口标为 USXGMII（Universal Serial 10GE Media Independent Interface）。板级设备树（Device Tree）将控制器 0 的 `phy-mode` 设为 `5gbase-r`，固定链路（fixed link）为 5 Gbit/s 全双工。控制器 1 仅在部分配置中启用，链路模式与控制器 0 相同。

M1 对外提供两条 1000BASE-T1 链路。交换芯片根据转发表和端口配置选择报文出口。SoC 另经串行外设接口（Serial Peripheral Interface，SPI）管理交换芯片。逻辑网络划分见[智能座舱中的 SOME/IP：协议、VLAN 与部署实践](someip-deployment-in-smart-cockpit.md)。

### 4.5 车辆总线与 MCU

平台 B 的控制器局域网（Controller Area Network，CAN）和本地互连网络（Local Interconnect Network，LIN）分别通过收发器接入 MCU。MCU 处理车辆侧的总线通信，通过 SPI 与 SoC B 交换数据。复位、唤醒等控制信号另有独立线路。

![平台 B 的 CAN 和 LIN 分别经收发器连接 MCU，MCU 再通过板间接口与 SoC B 通信](images/platform-io-vehicle.svg)\
**图 9**　车辆总线与 MCU 的板间通信　[可编辑图源](attachments/platform-io-vehicle.drawio)

MCU 检测到唤醒信号后为计算主板上电。电源和时钟稳定后，SoC 启动并向 MCU 发送就绪信号。若启动耗时超过 MCU 的监控窗口，MCU 可能提前复位 SoC。

## 5. 平台 A 与平台 B 的硬件设计对比

![平台 A 的绿色插座采用 1920 × 720 仪表方案。蓝色插座由投屏布线和收音预留改为摄像头预留](images/platform-channels.svg)\
**图 10**　平台 A 主板原理图与平台 B 系统框图中的通道分配

平台 A 蓝色插座的 `CH1`、`CH2` 分别布线到同一颗 MAX96756 的 A、B 输入端。该方案的采集配置只定义了一路投屏视频，驱动通过 Link A 检查投屏链路状态。

原理图将 `CH3`、`CH4` 分别预留给调幅与调频广播（Amplitude Modulation / Frequency Modulation，AM/FM）和数字音频广播（Digital Audio Broadcasting，DAB）。平台 A 的系统框图包含两路收音电路，该版主板的实装情况尚未确认。

平台 B 将蓝色插座 M4 的四个通道预留给摄像头，收音天线改接上排 P6。

| 对象 | 平台 A | 平台 B | 设计变化 |
| --- | --- | --- | --- |
| 计算模块 | 焊装 SiP A | 焊装 SiP B | 重新设计焊盘、供电和高速布线 |
| 存储 | 主 UFS 启动，第二组 UFS 不装配 | 主 UFS 连接 SoC B，另设串行闪存 | 保留 UFS 接口，增加串行闪存通路 |
| 黑色四联输入 | 四条通道接入一颗 MAX96712 | MAX96792A 与 MAX96756 各接两条通道 | 保留插座，分配两个 CSI-2 端口 |
| 仪表输出 | DSI 接 DS90UB981 | DP 接 DS90UB983 | 保留仪表通道，更换串行器 |
| 黑色 Type-C 数据口 | USB 2.0 经 RTQ2117C | eUSB2 经 PTN3222 转换 | USB 2.0 通路变化，SS 线对仍独立布线 |
| 以太网 | 单 PHY 直连 | 交换芯片接两条整车链路 | 增加交换与管理接口 |
| 板间供电 | 两组连接器均含电源端子和信号端子 | 两组信号连接器，另设供电连接器 | 上下板按代际配套 |

## 6. 硬件平台化的设计边界

### 6.1 外部接口标准化

整车接口按插座和通道定义对端、信号方向、协议、速率、屏蔽及供电方式。通道的装配状态包括空腔、已布线但器件未装配、器件已装配。软件启用状态单独记录。

### 6.2 内部接口标准化

板间接口的机械参数包括安装位置、配合高度和引脚排列。电源端子按电压和载流能力分组。高速线对的电气参数包括参考地、差分阻抗和损耗上限。跨板传输 CSI-2 时，接口定义还包括物理层类型、数据通道数、单通道速率、虚拟通道分配和同步信号。

### 6.3 平台换代的工程验证

信号完整性（Signal Integrity，SI）分析覆盖发射端封装、PCB、连接器、线束和接收端。电源完整性（Power Integrity，PI）分析覆盖负载跃变时的电压偏差、回流路径与去耦网络。板层、走线或接地方式变更后的电磁兼容性（Electromagnetic Compatibility，EMC）以新版整机测试结果为准。

### 6.4 硬件复用评估矩阵

| 拟复用对象 | 兼容条件 | 验证项目与判定依据 |
| --- | --- | --- |
| 插座与壳体开孔 | 配对件、防错结构和安装基准一致 | 插头完全锁止，线束弯折不干涉相邻接口 |
| 同轴线束与摄像头 | 链路模式、屏蔽和供电条件匹配 | 各路电压、电流与误码率符合规格。逐路遮挡镜头时，画面位置与虚拟通道映射一致 |
| 仪表与 HUD | 屏端解串器支持输出模式，分辨率、刷新率、像素格式与上电时序匹配 | 冷启动首帧时间满足系统要求，休眠唤醒和断链重连后画面恢复 |
| USB 线束与外设 | 数据角色、供电方向和布线符合端口定义 | USB 2.0 与 SS 设备分别按目标速率枚举，带载压降和故障断电时间符合设计值 |
| 以太网 | 物理层模式和对端配置一致 | 逐端口记录链路速率，报文转发范围符合交换配置 |
| 车辆控制 | 唤醒电平、报文定义和板间握手时序匹配 | 冷启动与唤醒后，SoC 就绪信号均在 MCU 监控窗口内到达 |
| 计算主板或载板 | 焊盘或板间定义兼容，供电余量满足新负载 | 上电波形、峰值负载压降和高速链路裕量符合器件规格 |
| 散热器与安装结构 | 接触高度、受力及散热能力满足要求 | 导热材料压缩量符合装配公差，持续负载下的结温与降频幅度满足热设计要求 |
