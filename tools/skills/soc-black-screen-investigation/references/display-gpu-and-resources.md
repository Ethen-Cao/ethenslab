# 显示、GPU 与资源生命周期

## 1. 沿屏幕实际数据路径定位

分别绘制每块受影响屏的链路，核对当前部署：

- 内容：应用/ClusterLVGL/Tuanjie/视频等生产者。
- 窗口与合成：WindowManager/SurfaceFlinger/HWC，或 Wayland/Weston/SDM。
- 跨域及输出：实际 virtio/HAB/显示后端→OpenWFD/显示控制器→DP/SerDes→面板/背光。
- 控制：车辆输入→屏幕策略→亮度/电源请求→MCU/屏端执行与反馈。

这是一组调查层次，不能假定每个平台都包含全部组件或 GPU 合成。用服务配置、进程 maps/FD、显示配置和源码核对 owner 与 display ID。用户态 OpenWFD 平台未必提供标准 `/dev/dri` 或 DRM CRC 接口。

## 2. 证据能够证明到哪一层

| 观测 | 可支持 | 仍需另外证明 |
| --- | --- | --- |
| 应用心跳、数据回调 | 对应线程/路径在活动 | 绘制与提交是否推进 |
| draw/eglSwapBuffers/Wayland commit | 相应生产/提交路径经过 | buffer 消费、扫描及实体出图 |
| frame callback | 合成器给出的绘制节奏信号 | buffer 已释放、正确上屏 |
| 已映射对象的 fence signal 及状态 | 该同步点满足当前实现定义的结束条件，成功/错误需分开 | 该 fence 的准确角色；屏端可见内容 |
| 软件 Screen ON、亮度反馈 | 对应软件状态/协议反馈 | 反馈新鲜度、物理电压/背光发光 |
| LINK/VP/status 正常 | 被测链路或状态机条件满足 | 像素正确、面板供电和背光正常 |
| 软件截图有内容 | 指定采样位置具有内容 | 未覆盖的 overlay、后级链路与实体屏 |

fence 的创建、FD 存在、等待开始或 timeout 不证明它已 signal；signal 后仍需核对错误状态，不能自动判为绘制成功。

背光反馈核对发送目标、OFF 门控、比例换算、valid/timeout 和新鲜度。按变化发布的主题静默不等于 CAN 断流；缓存的旧反馈不能作为本次执行确认。硬件引脚/显示编号需匹配当前图纸与接线，不能把 DisplayEn 或串行器供电当成面板主电源。

## 3. 截图和黑屏检测先验证采集能力

采样失败、超时、全零未初始化 buffer、目标映射错误和真正黑内容必须分开。先在已知正常画面验证目标 display/surface、采样阶段、格式/stride、同步完成及工具返回，再解释故障样本。

核对 overlay/direct-display/受保护内容是否在采样覆盖范围内；direct-display 占位 buffer 不得当有效图像。采样工具超时后生成的图片不自动有效；无效样本不能计入正常/异常连续次数。

源采样 fence 完成不等于被 DPU 扫描；LINK 正常也不证明面板像素。将内容检测、硬件链路和外部屏幕观测组合，分别报告覆盖盲区。

瞬态黑屏按目标持续时长选择采样周期、判定窗口和开销，不能照搬旧方案的 5/10 Hz。连续有效样本用单调时间判定；探针依附的合成器可能一起卡住，需外部时效监控识别“采集不可用”。

## 4. GPU fence、队列和跨 STR 故障

定位词：`waitForBufferRelease`、`dequeueBuffer`、`nSyncAndDrawFrame`、`GPU completion`、`fence unsignaled`、`Invalid hfiId`、`corruption in context queue`、`context_create`、`context_destroy`、`reset`。

追踪 `应用/线程 → surface/layer/buffer → fence → submit/job → GPU 实例/context → host 代理 → 驱动/固件`。缺少任一对象映射时明确断点，不能以时间相近补成确定关系。

同号 context 在 GPU0/GPU1、RGS0/RGS1、不同 boot 或复用代次中是不同对象。PVM GPU 代理 PID 不等于 GVM PID；通过连接/注册记录建立映射。队列所有者是某应用，不足以证明该应用制造了非法 HFI 消息。

单个 fence 不返回时检查其他对象同期 submit/retire 或可用的 GPU completion 区间。其他 context 创建销毁说明管理路径活动，不证明 GPU job 完成；Perfetto 配置列出事件不代表 trace 实际采到了它们。

跨 STR 先找休眠前对象与队列状态、唤醒重注册、首次错误、首次复用及最终 UI 影响。错误可能在后台产生，前台再使用时才暴露；将调查窗口向前扩到相关 STR。

历史 `Invalid hfiId` 指向队列协议解析异常，不能直接翻译成“context ID 无效”或“DDR 数据丢失”。要区分读写指针/包边界、队列地址/映射、发布时序、数据覆盖和协议版本等候选，需要原始包头与提交序号。公开 KGSL 实现只能作结构参考，不能等同预编译 RGS 实装。

UI 传播另行核验：Binder 双端、SystemUI ANR/死亡、Keyguard 状态、Launcher 可见性及 Surface 销毁。某应用 GPU 异常不能自行解释两屏都黑，尤其在其他进程 completion 仍推进时。

## 5. GPU context ID 耗尽

区分“创建失败”“配额耗尽”“占用为何高”“泄漏为何发生”四个问题。

1. 锁定失败请求的 boot、GPU、FuSa/NonFuSa/租户池、请求者及实际错误。`GVM_default` 回退本身不等于创建失败。
2. 查对应运行版本的池上限和内部保留项。历史 GPU0 非安全池 256 个普通 ID 是单案数据，不可写成所有 Adreno 的固定上限。
3. 从已知基线或完整快照回放成功 create/destroy，区分失败创建、重复打印、重注册、ID 复用、GPU reset 和进程换代。报告重复 create、无匹配 destroy、缺失区间等异常。
4. 以 `(boot, GPU, pool, context ID, generation)` 标识生命周期；从日志映射 PVM 代理、GVM PID/用户、进程名和存活时间。进程名截断需保留不确定性。
5. 用 `当前占用 = 基线占用 + 成功新增 − 有效释放` 核对快照，并分解持续保留、正常并发、内部项与疑似遗失释放。未知基线只能给上下界，不能假定为零。
6. 验证这些资源何时应该释放，是否经过相应生命周期边界，是否仍有合法持有者。占用多、闲置或重启后回收都不足以单独证明泄漏。

RecentTask 数量、进程保活、HWUI/Skia/Vulkan context、VkDevice/VkQueue 和驱动 context 不是天然一一对应。要把 recents 上限变化归因为耗尽，需证明事故版本包含修改、改变了任务/进程保留、对应 context 因而存活，并通过控制其他变量的对照验证。

框架申请两个 Vulkan queue 不能单独证明恰好对应两个驱动 context。共享页表不等于零开销：ID、队列、调度状态等可能仍占资源；“无图片所以第二队列一直闲置”需要实际提交/上传证据。减少 queue 的性能和同步影响属于待验证设计问题。

## 6. FD、DMA-BUF 与媒体资源

文件描述符监控项 `fdleak` 是监控器按其算法触发的告警，先核对进程实例、warmup/窗口、采样间隔、斜率/阈值、触发与上传时间。监控器重启、PID 复用、漏样与重复事件可能影响统计。

分类 FD：文件/socket、sync fence、DMA-BUF、匿名对象等；结合 buffer 标识/inode、exporter、大小、importer、引用和 codec/图形会话的创建释放。相同 DMA-BUF 被 dup、跨进程共享或重复导入时，FD 数量不等于独立 buffer 数，更不等于内存总量。

媒体池、gralloc、硬件位图和跨 VM 导入都可能持有 DMA-BUF。确认生产者、消费者和持有周期，再比较启动/播放/停止/退后台/进程结束后的趋势；合法缓存高水位与未释放增长分开判断。

证明“资源告警导致黑屏”还需建立：资源达到哪个限制→哪个关键分配/import/提交失败→哪个显示/系统进程受影响。只有 fdleak 告警、MEDIA_ERROR_UNKNOWN 或同一时段内存高，不能完成这条链。

验证时优先选择“重复同一生命周期→观测回落/增长→确认持有者与释放点”的对照，并同时观察画面和关键分配失败。不要先以杀进程掩盖资源持有现场。

遇到 `ENOMEM`、allocation/import failure、OOM 或 LMKD kill，同时检查系统内存分支：确认所在 VM/域、实际申请对象和限制、申请失败或被杀进程、退出后的显示传播。区分进程/容器额度、系统压力和特定分配器限制；核对当时的内存、回收/压力与 kill reason。内存占用高、单次 RSS/PSS 快照或某应用被杀不能单独解释黑屏，也不能替代“关键申请失败/关键进程退出→显示影响”的证据。

## 7. 视频区域、AVM 与电子后视镜

若只有视频区域无帧，沿输入源→解码 input/output buffer→共享媒体后端→surface 可见性→最终显示分别确认。RTSP 输入持续不等于解码输出持续；session create 成功不等于 start/decode 成功；部分会话恢复也不证明所有视频恢复。

用 session/stream、buffer 与进程实例关联 input done、output done、buffer 归还、HAB 请求/应答和服务退出。共享 V4Q/Codec 后端可能扩大影响范围，但必须证明受影响流实际共用该后端。`GVM_SSR` 不自动证明整机复位或恢复成功。

等待 `pfOpen` 可能是正常等待客户端请求，要检查对端是否发起以及服务端栈；`double free or corruption` 只定位分配器检测到异常，不能单凭文字区分重复释放与越界写。无帧早于 HWFATAL 时，继续向前找最早的 buffer/命令停滞，不把后续 fatal 当首因。
