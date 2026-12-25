# 电源、复位、STR 与 VM

## 1. 分开控制意图、执行和结果

按本机协议重建，不预设每步必有日志：

`车辆输入/CAN → MCU/PVM 电源仲裁 → guest 电源请求 → ACK/超时/取消 → guest suspend → PVM suspend → 固件/PMIC 状态 → 唤醒 → PVM/guest 服务恢复 → 各屏实际出图`

逐步核对输入、状态迁移、对象、事务序号及执行结果。`SOC OFF`、`POWER_OFF`、屏幕 ON 可能只是命令/软件状态，必须查打印点和反馈语义；命令发出不能单独证明电源轨变化或实际下电。

数值枚举必须查当前源码、IDL、DBC 或协议。在一个历史案例中，`Outside lock:0` 与 `DoorlockNotify lockStatus=0` 属于不同枚举，不能凭同为 0 合并解释。新版本仍需重新核对。

## 2. MCU 与 SoC 供电

定位词：`accon`、`Hacc`、`nmMode`、`nmState`、`Wakeup source`、`SOC ON`、`SOC OFF`、`Open SOC pwr CMD`、`SOC Pwr ON Over`、`ResetReason`、`watchdog`、`brownout`、`PMIC`、`Vol`。

回答四个问题：谁请求状态变化，谁执行，谁反馈，反馈测量的实际是什么。把 SoC 电源、显示电源、背光控制和 MCU 自身电源分开；MCU 持续运行不能区分 SoC 单独掉电、复位、挂死和日志链失效。

复位原因要确认寄存器所属芯片/域、复位级别、粘滞与清除语义、采样时间及历史容量。新 boot 的状态可支持恢复方式，未必保存旧系统停止原因。MCU tick 归零应结合初始化判断是否重启，并核对与 SoC 的先后关系。

怀疑实际供电异常时优先寻找：独立 MCU/PMIC 持久记录、power-good、欠/过压锁存、reset/enable 线和关键电源轨波形。设计图和 GPIO 设定值说明连接或控制意图，不等于现场电压测量。

## 3. PVM/GVM STR 事务

定位词：`Power/EFSM/mode`、`UsageMode`、`STANDBY_ALARM`、`GUARDMODE`、`NORMALMODE`、`ENTER_STR`、`WAIT_GVM`、`SLEEP_RDY`、`PRE_SUSPEND`、`POST_SUSPEND_ENTER`、`PM: suspend entry/exit`、`SHUTDOWN_CANCELLED`、`CANCEL_STR`、`vmm_request_gvm_pwr_key`。

为每轮建立阶段表：请求/前置业务→GVM listener/ACK→GVM kernel→PVM/MCU 握手→PVM kernel/固件→wake→PVM 服务→GVM→显示。记录最后成功阶段、首个失败阶段、取消条件、超时所有者和运行配置；不要把不同轮 STR 的进入与退出配对。

重点验证返车/开门/CAN NM 是否在入睡收尾到来，取消是否仍可执行，是否出现“MCU 要唤醒而 PVM 继续睡”的方向冲突。用户态冻结后的可取消能力取决于实现，不能泛化为所有平台均能或均不能取消。

Garage Mode、dexopt 等可能延长 guest 准备时间。比较实际耗时与各层超时/下限，区分前置延迟、方向竞态和最终复位；旧案例中的 3 s、270 s、900 s 是版本参数，不是通用规则。

设备回调用相同实例、设备、阶段和线程配对 start/end；检查缺失配对、err、并行关系与关键路径。并行设备耗时不能直接相加成 suspend 总耗时；插桩负载与未插桩轮次不能无条件比较。

## 4. SAIL/PMIC 与低功耗模式

先确定平台、固件版本和实际模式。GVM 打印 `deep` 不足以证明物理 SoC 进入 S2R-DS；PVM 的模式及固件路径需要单独确认。

按目标版本的电源管理文档核对 S2R-RBSC 与 DS 下 SAIL 的 warm boot、cold boot 和 BIST 行为。分别核实硬件能力、标准软件栈支持范围和产品启用状态。参见[调查资料](local-sources.md)。

读取 dump 时：

1. 从 SAIL 环形日志恢复域内时间和 reset epoch，区分运行输出、静态格式字符串、pass1/pass2 转储阶段。
2. 找到睡眠准备、唤醒、PMIC 操作、返回值、fatal、reset 标志之间的关系。寄存器采集顺序不自动等于故障发生顺序。
3. 对 PMIC 错误追溯具体接口/操作、寄存器、bus/地址、预期状态、实际返回及错误分支。没有匹配符号或错误码定义，停在该边界并列补证项。
4. 将 SAIL PMIC 与 MD PMIC 区分；PMON/PON 历史核对结构版本、endianness、有效位和历史条目归属。DDR 调试缓存的全 0/全 FF 不自动表示硬件正常或全部故障。

历史 dump 的 `PMIC Wakeup Config Failed ret (0x12)` 后紧随 `err_fatal`、`Module_ID:10 Error_ID:18`，能支持 PMIC 唤醒配置阶段报告失败并进入 fatal；不能把 `0x12` 当 Linux errno 或据此认定 PMIC 物理损坏/上游掉压。

同一 dump 的 `Pwrseqwdog_exp=1` 是电源序列 watchdog 诊断线索；它与上述失败谁先发生仍需时序证据。`R52wdog_exp=0`、`MDpmicflt=0`、`Sailpmic_AbnrmResin=0` 各自只描述对应字段，不能排除所有供电问题。

## 5. VM、启动与恢复范围

检查 qcrosvm/Gunyah/RM 的 create/start/pause/resume/stop、exit reason、vCPU 活动、IPC/HAB/virtio 断连及重新创建。qcrosvm 进程存在不证明 vCPU 正在运行；单条 IPC 超时也不证明整个 guest 已停。

重启范围按证据确认：

| 证据组合 | 支持范围 |
| --- | --- |
| 某进程实例更换，内核/VM 实例持续 | 该进程重建 |
| guest 退出后创建新 guest，PVM boot ID 持续 | GVM 重建 |
| PVM 新内核实例＋guest 新建 | PVM/GVM 重新启动；SoC 电源是否循环另证 |
| MCU 独立串口初始化/计数重置＋SoC 上电序列 | MCU 重启及其后续流程，仍需判断初始原因 |
| 原内核实例完成 suspend exit，相关服务恢复 | 本实例恢复，不能仅凭屏幕开机动画判断 |

VM fatal 经 Hypervisor/RM/固件是否升级整机复位受配置影响。`pvm-minidump.zip`、`sbldump.bin` 名称不能确定首发域；需要内容、boot 链和 reset 路径。

开机卡黑/反复启动时沿 bootloader→验证/挂载→内核→init→关键服务→显示首帧定位。dm-verity 错误、BCB/recovery 命令和槽位状态要分别验证。OTA 写入校验成功不等于切槽激活成功；恢复后的 recovery 界面也不能直接归因显示驱动。

## 6. 热保护路径

温度告警、降频、critical trip、主动关机和热硬件复位是不同阶段。核对 sensor/thermal-zone、单位、有效性、采样时刻、设备树及运行阈值，再追到关机/复位调用或持久状态。平台配置中的温度阈值不可跨版本照搬。

持续高温可作为候选触发条件；只有窗口内温度与控制路径相连才能归因。正常低频采样只覆盖采样点，不能排除点间瞬态；聚合统计也不能代替某核/某传感器瞬态状态。
