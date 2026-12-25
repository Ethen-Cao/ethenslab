# 卡死、watchdog、abort 与 I/O

## 1. 先识别检测器和故障域

| 检测/退出类型 | 最小取证 | 不能直接推出 |
| --- | --- | --- |
| App/SystemUI ANR | 主线程、输入/服务超时、Binder 双端及锁关系、进程生命周期 | 整个 GPU 或内核卡死 |
| system_server Watchdog | blocked checker、锁持有者、Binder 目标、连续栈/trace、kill/restart | PVM/SoC watchdog 复位 |
| native `SIGABRT` | abort message、完整崩溃线程、符号/build ID、fatal 前的返回值 | 随机 CPU 崩溃或硬件 watchdog |
| GVM Apps Watchdog bark/bite | 绑定设备/配置、喂狗线程、pet/expiry、CPU ping/response、dump | 一定由 CPU 满载引起；一定仅重启 guest |
| PVM panic/watchdog | panic/bark 原文、CPU/任务栈、锁/调度/IRQ、pstore/dump | 所有名为 PVM 的 dump 都由 PVM 首发 |
| SAIL/电源序列/MCU watchdog | 对应固件状态机、计数/超时条件、reset 锁存和实例 | 与 Android Watchdog 是同一机制 |

“看门狗复位”须写清：谁监视谁，期待什么进展，超时阈值来自哪里，哪个环节没完成，谁执行了何种恢复。没有足够材料时列出未知项。

## 2. 等待链与首发/继发

将等待关系展开：等待线程→锁/Binder/fence/队列→持有者或生产者→它依赖的下一对象。线程处于 D 状态、一次栈停在 JBD2、多个线程等待同一全局锁，只是定位入口。确认持有者、持续时间、能否调度以及解除等待的条件。

典型 system_server 路径：Activity 启动线程持 `WindowManagerGlobalLock` 同步调用远端 `IActivityController.activityStarting`，远端不返回时其他线程被同一锁阻塞。要同时取得锁所有者与远端调用证据，不能把所有 waiting 线程逐个当根因。

典型显示传播路径：应用绘制等待 fence→查询该应用的关键 UI 主线程同步 Binder 阻塞→SystemUI ANR/死亡→Keyguard/窗口可见性变化→Launcher 内容被隐藏。每一步需本次栈、事务、生命周期或代码/日志证据；应用慢本身不自动等于屏幕黑。

native abort 沿断言/LOG_ALWAYS_FATAL 的调用者回查失败输入。`vkCreateDevice` 失败可能触发 HWUI fatal，继续检查驱动/资源返回；`abort` 是退出方式，不解释资源为何失败。初始化线程可能是 RenderThread，也可能是 GrallocUploadThread，以本次栈为准。

## 3. 硬件 watchdog 的时间预算

确认实际绑定、启用状态、bark/bite 配置、上次成功 pet、heartbeat 发起和响应、期限与回调执行时刻。不能把某次 1 s 等待直接与“watchdog 总超时 10 s”比较；它可能开始时只剩很短的余量。

核对当前实现是否顺序检查 CPU。后续 CPU 的 ping start 为 0 或 alive mask 缺位可能表示尚未检查，不一定是多个 CPU 同时卡死；bark 后 last_pet 更新也不能否定此前已超时。当前任务名和负责打印的 CPU 不能直接指认为阻塞源。

拆开迟响应的可能位置：vCPU 未获调度、IRQ-off/中断投递延迟、抢占/锁阻塞、回调执行延迟、喂狗线程未运行。CPU 平均利用率、iowait 或单核繁忙不能独自区分这些路径。

dump 是某时刻快照。采到的栈可能在迟响应之后；任务区截断、丢 CPU 或缺符号时，未见某栈不能作为排除。超过 uptime 的累计时间要先检查结构解析、字段单位和时钟基准。

## 4. PVM I/O 到 GVM console 的跨域背压

既有平台的代码和实验提供一条调查方向：guest console 等 used-buffer，PVM qcrosvm console 后端先写日志文件再归还队列；若后端被 ext4/JBD2/I/O 卡住，guest 可能在敏感上下文长时间等待。

要证明本次走过此链，采集或核对：

1. guest 的具体 console 调用、CPU/TID、起止、锁及 IRQ 状态。
2. 对应 host 队列/后端线程、文件 FD、write 起止、调度和阻塞原因。
3. 请求/完成关联、跨 VM 对齐及 used-buffer 返回。
4. 同一 CPU 的 heartbeat 延迟与 bark 期限重叠。

函数耗时不自动等于全程 IRQ-off。高 I/O、JBD2 栈和 console 代码只证明候选机制；受控注入能够触发 watchdog 证明机制有能力造成故障，但不能代替原故障窗口的证据。

存储延迟区分日志锁等待、请求派发前排队、设备服务及完成唤醒；不能只看平均磁盘吞吐或总写入量。旧案例的原 OTA 精确阻塞位置仍有缺口，应保留候选状态。

## 5. 实验有效性与防护边界

未复现前先检查实验是否真的运行、负载是否达到、watchdog 是否绑定、故障版本/DT/超时是否一致，以及 trace 是否丢事件。已禁用 watchdog 的“不重启”不能作为原 watchdog 路径阴性证据。

延长超时、降低日志量、重启进程或扩大额度可能缓解症状。整改需要说明修复哪条关系、是否仍保留无界等待。对 console 加超时必须同时处理迟完成、buffer 所有权和回收，不能将简单 break 当成安全修复。

若需新增 trace，定义目标事件、时钟、缓冲、丢失计数、采集开销、停止条件和回收动作。压力和故障注入在获授权的测试环境执行；不要照搬历史写分区脚本、设备 serial、PID 或地址。
