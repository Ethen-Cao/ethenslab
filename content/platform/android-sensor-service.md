+++
title = 'Android SensorService 架构与全链路实现机制'
date = '2026-12-09T08:20:00+08:00'
draft = false
description = '从 SPI IMU 硬件、Linux IIO 驱动、Sensors Multi-HAL 2.1 到 system_server SensorService 与应用 Looper 的完整控制面与数据面实现机制。'
categories = ['Android 系统框架']
tags = ['Android 13', 'SensorService', 'Sensors HAL', 'FMQ', 'BitTube', 'Linux IIO', 'IAM-20680', 'SPI']
ShowToc = true
+++

Android 传感器子系统在运行时天然分裂为两条方向相反的链路：**控制面**自应用进程向下，经 Binder、HIDL 2.1 与 `sysfs` 完成使能、采样率仲裁并最终写入芯片寄存器；**数据面**自硬件中断向上，经 SPI 总线、Linux IIO `kfifo`、共享内存 `Event FMQ` 与每客户端独立的 `BitTube` socket 投递到应用 `Looper` 回调。本文基于 Android 13 与典型 SPI 6 轴 IMU（InvenSense IAM-20680，`inv-mpu-iio` 驱动 + Sensors Multi-HAL 2.1）源码，完整拆解从硬件到应用的实现细节，并结合脱敏工程案例剖析高频唤醒与融合仲裁的典型陷阱。

## 一、整体软件架构与分层边界

下图展示 Android 13 传感器子系统从客户端应用到 SPI IMU 硬件的各软件层次、进程边界、IPC/共享内存通道以及控制流与数据流走向。本文聚焦标准非唤醒连续型 IMU 路径，Direct Channel、Dynamic Sensor 热插拔与 Wake-up 传感器的 WakeLock ACK 回路未展开。

<figure style="margin:1rem 0;">
  <figcaption style="margin-bottom:.5rem;"><a href="../../diagrams/android-sensor-service-architecture.html" target="_blank" rel="noopener">Android SensorService 完整架构图（新标签页）</a></figcaption>
  <iframe data-architecture-diagram="android-sensor-service-arch" src="../../diagrams/android-sensor-service-architecture-article.html" title="Android SensorService Architecture" loading="lazy" height="640" style="display:block;box-sizing:border-box;width:100%;border:1px solid var(--border,#dadce0);border-radius:8px;"></iframe>
</figure>
<script src="../../diagrams/embed.js" defer></script>

| 架构层级 | 运行载体（进程 / 上下文） | 核心组件与接口 | 主要职责 |
| --- | --- | --- | --- |
| 应用层 | 客户端应用进程（如导航、媒体、记录仪、诊断） | `SensorEventListener`、自定义 `HandlerThread` 或主线程 `Looper` | 调用 `registerListener()` 注册监听，并在指定 `Looper` 线程消费 `onSensorChanged()` 回调 |
| Java API 框架层 | 客户端应用进程（`framework.jar`、`libandroid_runtime.so`） | `SystemSensorManager`、`SensorEventQueue`、JNI `Receiver` | 维护本地监听映射，经 Binder 直连原生 `ISensorServer`；将 `BitTube` fd 挂入目标 `Looper` 的 `epoll` 并派发事件 |
| 系统进程（Java + Native `.so`） | `system_server`（`services.jar`、`libandroid_servers.so`、`libsensorservice.so`） | Java `SensorService.java`；JNI `libandroid_servers.so`；Native `libsensorservice.so`（`android::SensorService`、`SensorDevice`、`SensorFusion`、`SensorEventConnection`） | Java `SensorService` 随 `SystemServer` 启动并经 `libandroid_servers.so` 实例化且发布原生 `"sensorservice"`；`libsensorservice.so` 负责 `threadLoop` 读 FMQ、软件融合、周期仲裁与 `BitTube` 广播 |
| 硬件抽象层 | `android.hardware.sensors@2.1-service.multihal` | `HalProxy`、`SensorsSubHalV2_1`、`sensors.invensense.so` (`MPLSensor`) | 暴露 HIDL 2.1 `ISensors`；`pollThread` 阻塞读 `/dev/iio:device0` 24 字节包并换算物理量，经 `Event FMQ` + `EventFlag` 通知服务层 |
| Linux 内核层 | `inv-mpu-iio`、`spi-geni-qcom`、硬中断 `inv_mpu`、IIO 线程 `irq/<N>-iam20680_consumer0` | `/dev/iio:device0`、`sysfs`、`iio_kfifo`、`spi_sync()` | 响应 `sysfs` 写入配置分频/FIFO/中断；DRDY 上升沿触发线程化中断，通过 SPI 读取原始数据、校准时间戳并压入 IIO `kfifo` |
| 硬件层 | 6 轴 IMU 芯片 `IAM-20680` | SPI 从设备接口、GPIO DRDY 中断线、512 B 硬件 FIFO | 按内部采样分频器以固定 ODR 采集三轴加速度与陀螺仪，数据就绪后拉高 DRDY 引脚 |

## 二、端到端时序：控制面与数据面

### 2.1 控制面：注册、频率仲裁与寄存器配置

当应用调用 `SensorManager.registerListener()` 时，请求并不会直接修改硬件频率，而是在 `SensorDevice` 与内核驱动中经历两次“取最快”仲裁。如果应用订阅了线性加速度（`Linear Acceleration`）等虚拟传感器，`SensorFusion` 会沿用该虚拟传感器订阅者的 `ident` 向 `SensorDevice` 强制提交 200 Hz 陀螺仪请求。

```mermaid
sequenceDiagram
    autonumber
    participant App as App / SensorManager
    participant SS as SensorService / Fusion
    participant SD as SensorDevice
    participant HAL as Multi-HAL 2.1 (MPLSensor)
    participant DRV as inv-mpu-iio (SPI)
    participant HW as IAM-20680

    App->>SS: Binder: registerListener / enableSensor(handle, periodNs, batchNs)
    alt 订阅融合类虚拟传感器（如 Linear Acceleration）
        SS->>SD: SensorFusion::setDelay(mode, ident, ns)<br/>batch(ident, gyro, 5ms [200Hz], 0) & batch(ident, accel, <=50ms, 0)
    else 订阅物理传感器（Accel / Gyro）
        SS->>SD: batch(ident, handle, periodNs, batchNs)
    end
    SD->>SD: selectBatchParams()<br/>跨客户端取 min(mTSample) 与 min(mTBatch)
    SD->>HAL: HIDL 2.1: ISensors::batch() & activate()
    HAL->>DRV: sysfs: 写 in_anglvel_rate / in_accel_rate (Hz) & *_enable
    DRV->>DRV: inv_rate_convert() & inv_check_sensor_on()<br/>仲裁 max_rate 与软抽稀 div
    DRV->>HW: spi_sync(): 写 REG_SAMPLE_RATE_DIV (0x19)<br/>REG_INT_ENABLE (0x38) / REG_USER_CTRL (0x6A)
```

### 2.2 数据面：中断采集、FMQ 传输与客户端回调

硬件进入工作状态后，每产生一帧有效采样（或达到批量条件），整条数据链路涉及 **4 次跨上下文切换与 3 种跨边界缓冲机制**（IIO `kfifo`、HIDL `Event FMQ`、Unix Socket `BitTube`）：

```mermaid
sequenceDiagram
    autonumber
    participant HW as IAM-20680
    participant IRQ as 硬中断 inv_mpu & iam20680_consumer0
    participant HAL as Multi-HAL pollThread & HalProxy
    participant FMQ as Event FMQ
    participant SS as SensorService::threadLoop
    participant APP as BitTube & App Looper

    HW-->>IRQ: GPIO DRDY 上升沿硬中断 (inv_mpu)
    Note over IRQ: Top Half 唤醒线程化中断<br/>irq/N-iam20680_consumer0
    IRQ->>HW: Bottom Half: inv_read_fifo() -> spi_sync()
    HW-->>IRQ: 返回 RAW / FIFO 大端原始字节
    IRQ->>IRQ: inv_get_dmp_ts() 校准 + counter>=div 软抽稀<br/>写 24B 数据包入 /dev/iio:device0 kfifo
    IRQ-->>HAL: poll() 返回 POLLIN -> read() 读出 24B 包
    HAL->>HAL: readMpuEvents() 解包、矩阵旋转、LSB 换算
    HAL->>FMQ: write() + wake(READ_AND_PROCESS)<br/>（队列满时退化为后台线程 writeBlocking()）
    FMQ-->>SS: pollFmq() 唤醒 -> read() + wake(EVENTS_READ)
    SS->>SS: SensorFusion::process() + 虚拟合成 + 排序
    loop 遍历所有活跃 SensorEventConnection
        SS->>APP: sendEvents() 按 handle 过滤（无降频抽稀）<br/>写入 BitTube socketpair
    end
    APP->>APP: Looper epoll 唤醒 -> JNI Receiver::handleEvent()<br/>-> listener.onSensorChanged()
```

## 三、硬件与内核驱动交互（结合源码解析）

在典型车载 Android 13 平台上，6 轴 IMU `IAM-20680` 通过 SPI 挂载在主控 SoC 的 SPI 控制器（`spi-geni-qcom`）下，由内核驱动 `inv-mpu-iio` 纳入 Linux IIO（Industrial I/O）框架管理。驱动核心代码位于 `drivers/iio/imu/inv_mpu/`。

### 3.1 SPI 寄存器读写机制

IAM-20680 的 SPI 协议约定：首字节为 7 位寄存器地址，最高位（bit 7）为读写方向标志——写操作置 `0`，读操作置 `1`（`INV_SPI_READ = 0x80`）。驱动在 `inv_mpu_spi.c` 中通过同步接口 `spi_sync()` 封装单字节写与突发读：

```c
// drivers/iio/imu/inv_mpu/inv_mpu_spi.c
#define INV_SPI_READ 0x80

static int inv_spi_single_write(struct inv_mpu_state *st, u8 reg, u8 data)
{
    struct spi_message msg;
    u8 d[2] = { reg, data };
    struct spi_transfer xfers = {
        .tx_buf = d,
        .bits_per_word = 8,
        .len = 2,
    };

    spi_message_init(&msg);
    spi_message_add_tail(&xfers, &msg);
    return spi_sync(to_spi_device(st->dev), &msg);
}

static int inv_spi_read(struct inv_mpu_state *st, u8 reg, int len, u8 *data)
{
    struct spi_message msg;
    u8 d[1] = { reg | INV_SPI_READ };
    struct spi_transfer xfers[] = {
        { .tx_buf = d,    .bits_per_word = 8, .len = 1   },
        { .rx_buf = data, .bits_per_word = 8, .len = len },
    };

    spi_message_init(&msg);
    spi_message_add_tail(&xfers[0], &msg);
    spi_message_add_tail(&xfers[1], &msg);
    return spi_sync(to_spi_device(st->dev), &msg);
}
```

需要注意两个工程要点：
1. `inv_spi_read()` 把“发地址字节”和“收 `len` 字节数据”组织在同一个 `spi_message` 中，在一次片选（CS 拉低）周期内连续完成寄存器突发读（Burst Read），利用芯片内部地址自动递增，一次性取出连续的加速度/温度/陀螺仪寄存器，避免同一帧数据高低字节撕裂。
2. `spi_sync()` 会睡眠等待 SPI 控制器 DMA/FIFO 完成回调，因此**不能在硬中断上下文直接调用**，必须放入 IIO 线程化中断（Bottom Half）或工作队列中执行。

### 3.2 IIO 触发器、中断注册与 kfifo 绑定

驱动 `probe` 阶段在 `inv_mpu_ring.c` 的 `inv_mpu_configure_ring()` 中完成触发式缓冲区（Triggered Buffer）与 GPIO DRDY 中断线的装配：

```c
// drivers/iio/imu/inv_mpu/inv_mpu_ring.c（关键路径节选，省略错误处理与条件编译分支）
int inv_mpu_configure_ring(struct iio_dev *indio_dev)
{
    struct inv_mpu_state *st = iio_priv(indio_dev);
    ...
    /* 注册 IIO 触发式缓冲区：Bottom Half 回调指向 inv_read_fifo */
    ret = iio_triggered_buffer_setup(indio_dev, NULL, inv_read_fifo, NULL);

    /* Linux 5.13+ 额外挂接 kfifo 缓冲区，支持并发读取 */
    buffer = iio_kfifo_allocate();
    iio_device_attach_buffer(indio_dev, buffer);

    /* 分配 IIO trigger 并挂载 GPIO DRDY 上升沿硬中断 */
    st->trig = iio_trigger_alloc(st->dev, "%s-dev%d", indio_dev->name, iio_device_id(indio_dev));
    st->trig->dev.parent = st->dev;
    st->trig->ops = &inv_mpu_trigger_ops;
    iio_trigger_set_drvdata(st->trig, indio_dev);

    ret = request_irq(st->irq, &iio_trigger_generic_data_rdy_poll,
                      IRQF_TRIGGER_RISING, "inv_mpu", st->trig);
    iio_trigger_register(st->trig);
    iio_trigger_get(st->trig);
    indio_dev->trig = st->trig;
    return 0;
}
```

这里构建了标准的 Linux IIO 中断上下半部模型：
- **Top Half（硬中断 `inv_mpu`）**：GPIO DRDY 拉高触发注册名为 `"inv_mpu"` 的硬中断处理函数 `iio_trigger_generic_data_rdy_poll()`，该函数不做任何总线读写，仅调用 `iio_trigger_poll()` 派发虚拟子中断唤醒绑定的 IIO `pollfunc` 线程；
- **Bottom Half（线程化中断 `irq/<N>-iam20680_consumer0`）**：`iio_triggered_buffer_setup_ext()` 以 `"%s_consumer%d"` 命名 `pollfunc`（`drivers/iio/buffer/industrialio-triggered-buffer.c:63-69`），其中 `indio_dev->name` 由 `inv_mpu_spi.c:205,403` 赋值为 `"iam20680"`，经 `iio_trigger_attach_poll_func()` 调用 `request_threaded_irq(..., pf->name, ...)`（`drivers/iio/industrialio-trigger.c:297-299`）生成内核线程 **`irq/<N>-iam20680_consumer0`**（受 Linux `TASK_COMM_LEN = 16` 限制，trace / `ps` 中通常截断显示为 `irq/<N>-iam2068`）。该线程运行 `inv_read_fifo()` → `_inv_read_fifo()` → `inv_process_20680_data()`，安全地调用 `spi_sync()` 采集数据并推入 `/dev/iio:device0` 背后的 `iio_kfifo`。

### 3.3 硬件 ODR、采样率仲裁与软抽稀分频

**硬件 ODR（Output Data Rate，输出数据速率）** 指 IMU 芯片内部 ADC 与数字低通滤波器完成采样并更新输出寄存器的物理频率。在 IAM-20680 常规模式（`BASE_SAMPLE_RATE = 1000 Hz`）下，硬件 ODR 由分频寄存器 `REG_SAMPLE_RATE_DIV (0x19)` 决定：

```text
ODR = 1000 Hz / (1 + SMPLRT_DIV)
```

当上层通过 `sysfs`（如 `in_anglvel_rate`、`in_accel_rate`）写入期望频率（Hz）时，驱动依次执行三步：
1. **离散档位规整 (`inv_rate_convert`)**：按基准频率（`<= 200 Hz` 用 `MPU_DEFAULT_DMP_FREQ = 200`，否则用 `1000`）将任意请求值规整为合法整除档位（例如请求 `60 Hz` 时，`t = 200 / 60 = 3`，`out1 = 50 Hz`、`out2 = 66 Hz`，最终向上取 `66 Hz` 或按容差择优）。
2. **多传感器共享 ODR 仲裁 (`inv_check_sensor_on`)**：IAM-20680 的加速度计与陀螺仪共享同一个 `REG_SAMPLE_RATE_DIV` 分频器，因此物理硬件必须按所有开启传感器中的最大频率 `max_rate` 运行；对要求更低频率的逻辑传感器，驱动计算软件抽稀因子 `st->sensor_l[i].div = max_rate / sensor_l[i].rate`。
3. **写分频与低通滤波器 (`inv_determine_engine` & `inv_set_rate`)**：计算 `divider = 1000 / running_rate`，将 `div = divider - 1` 写入 `REG_SAMPLE_RATE_DIV (0x19)`，并按奈奎斯特准则同步调整 `REG_CONFIG` 中的数字低通滤波器（DLPF）截止频率。

```c
// drivers/iio/imu/inv_mpu/inv_mpu_common.c
for (i = 0; i < SENSOR_NUM_MAX; i++) {
    if (st->sensor[i].on)
        max_rate = max(max_rate, st->sensor[i].rate);
}
for (i = 0; i < SENSOR_NUM_MAX; i++) {
    if (st->sensor[i].on)
        st->sensor[i].rate = max_rate;
}
/* 为每个逻辑传感器计算软件抽稀比例：物理 ODR / 逻辑期望频率 */
for (i = 0; i < SENSOR_L_NUM_MAX; i++) {
    if (st->sensor_l[i].on && st->sensor_l[i].rate)
        st->sensor_l[i].div = st->sensor[st->sensor_l[i].base].rate / st->sensor_l[i].rate;
}
```

```c
// drivers/iio/imu/inv_mpu/iam20680/inv_mpu_setup_20680.c
static int inv_set_div(struct inv_mpu_state *st, int a_d, int g_d)
{
    int div = st->chip_config.gyro_enable ? g_d : a_d;
    if (st->chip_config.eis_enable)
        div = 0;
    st->smplrt_div = div;
    return inv_plat_single_write(st, REG_SAMPLE_RATE_DIV, div);
}
```

> [!NOTE]
> 驱动初始化 `inv_mpu_init()` 阶段通常会给 `REG_SAMPLE_RATE_DIV` 写入默认值 `9`（对应 `1000 / (1 + 9) = 100 Hz`）。但这只是上电静态初值；一旦 `SensorService` 下发 `batch()` 并由 HAL 写入 `sysfs`，`set_inv_enable()` 会立刻以运行时仲裁出的 `max_rate` 覆盖该寄存器。

### 3.4 寄存器直读模式 vs 硬件 FIFO Batching 模式

IAM-20680 芯片内置 **512 字节硬件 FIFO**，但在驱动头文件 `iam20680/inv_mpu_iio_reg_20680.h` 中，是否启用硬件 FIFO 与批量定时读取由编译宏严格控制：

```c
// drivers/iio/imu/inv_mpu/iam20680/inv_mpu_iio_reg_20680.h
#define TIMER_BASED_BATCHING
#define SENSOR_DATA_FROM_REGISTERS

#ifdef SENSOR_DATA_FROM_REGISTERS
#undef TIMER_BASED_BATCHING   /* 直读寄存器模式强制关闭定时批量模式 */
#endif
```

这个宏开关在硬件配置（`inv_turn_on_fifo`）与数据读取（`inv_process_20680_data`）两处产生决定性分叉：

```c
// drivers/iio/imu/inv_mpu/iam20680/inv_mpu_setup_20680.c（关键路径节选）
static int inv_turn_on_fifo(struct inv_mpu_state *st)
{
    ...
#ifdef TIMER_BASED_BATCHING
    if (st->chip_config.eis_enable)
        int_en |= BIT_FSYNC_INT_EN;
    if (!st->batch_timeout)
        int_en |= BIT_DATA_RDY_EN;     /* 仅无批量时开 DRDY；批量时由 hrtimer 定期读 FIFO */
#else
    if (st->batch.timeout) {
        if (!st->batch.fifo_wm_th)     /* inv_set_batch() 将 fifo_wm_th 置 0，故仍开启 DRDY */
            int_en = BIT_DATA_RDY_EN;
    } else {
        int_en = BIT_DATA_RDY_EN;
        if (st->chip_config.eis_enable)
            int_en |= BIT_FSYNC_INT_EN;
    }
#endif
    inv_plat_single_write(st, REG_FIFO_EN, fifo_en);
    inv_plat_single_write(st, REG_INT_ENABLE, int_en);

#ifdef SENSOR_DATA_FROM_REGISTERS
    user = 0;                          /* 仅清零 FIFO 使能位；下方仍会按位或上 st->i2c_dis */
#else
    user = BIT_FIFO_EN;                /* 置位 BIT_FIFO_EN (0x40) 开启硬件 FIFO */
#endif
    /* SPI 模式下 inv_mpu_spi.c 将 st->i2c_dis 设为 BIT_I2C_IF_DIS (0x10) */
    inv_plat_single_write(st, REG_USER_CTRL, user | st->i2c_dis);
}
```

而在中断下半部读取数据时：

```c
// drivers/iio/imu/inv_mpu/iam20680/inv_mpu_parsing_20680.c（关键路径节选）
#ifdef SENSOR_DATA_FROM_REGISTERS
    /* 按已开启的传感器确定起始数据寄存器与连续读取长度（Accel+Temp+Gyro 共 14B） */
    if (st->sensor[SENSOR_ACCEL].on) { reg = REG_RAW_ACCEL; len += 6; }
    ...
    res = inv_plat_read(st, reg, len, data);
    /* 跳过不需要的 Temp 2B，重排成与 FIFO 相同的紧凑字节流写入 dptr */
#else
    /* 硬件 FIFO 模式：先读 REG_FIFO_COUNT_H (0x72) 取累计包数，再循环突发读 REG_FIFO_R_W (0x74) */
    while (total_bytes > 0) {
        tmp = min(total_bytes, pk_size * MAX_FIFO_PACKET_READ);
        res = inv_plat_read(st, REG_FIFO_R_W, tmp, dptr);
        dptr += tmp;
        total_bytes -= tmp;
    }
#endif
```

两种工作模式的对比如下（SPI 模式下 `inv_mpu_spi.c:200` 对 IAM-20680 置 `st->i2c_dis = BIT_I2C_IF_DIS = 0x10`）：

| 维度 | `SENSOR_DATA_FROM_REGISTERS`（寄存器直读） | 硬件 FIFO + `TIMER_BASED_BATCHING` |
| --- | --- | --- |
| `REG_USER_CTRL (0x6A)` | `user = 0`，实际写入 `user \| st->i2c_dis = 0x10`（保持禁用 I2C，关闭片内 FIFO） | `user = BIT_FIFO_EN (0x40)`，实际写入 `0x40 \| 0x10 = 0x50`（启用 512 B FIFO 且禁用 I2C） |
| 触发机制 | 每帧触发一次 GPIO DRDY 中断（200 Hz = 每 5 ms 一次中断） | 当 `batch_timeout > 采样周期` 时关闭 DRDY，由内核 `hrtimer` 定时唤醒批量排空 FIFO |
| 读取寄存器 | 直接突发读 `REG_RAW_ACCEL (0x3B)`..`REG_RAW_GYRO (0x43)` | 先读 `REG_FIFO_COUNT_H (0x72)`，再批量读 `REG_FIFO_R_W (0x74)` |
| 延迟与功耗特征 | 单帧延迟最低，但高 ODR 下无法合并 SPI 事务，CPU 唤醒频率 = 硬件 ODR | 显著降低中断与 SPI 事务频次，但需在片内 512 B 容量内控制超时避免溢出 |

IAM-20680 关键交互寄存器速查：

| 寄存器名 | 地址 | 方向 | 作用 |
| --- | --- | --- | --- |
| `REG_SAMPLE_RATE_DIV` | `0x19` | W | 采样分频器 `SMPLRT_DIV`，决定硬件 ODR（`1000 / (1 + div)`） |
| `REG_FIFO_EN` | `0x23` | W | 选择哪些通道（Gyro / Accel）写入片内 FIFO |
| `REG_INT_ENABLE` | `0x38` | W | 控制 `BIT_DATA_RDY_EN`（数据就绪中断）与 WOM 中断使能 |
| `REG_RAW_ACCEL` | `0x3B` | R | 加速度计 X/Y/Z 原始数据（6 字节，16 位大端补码） |
| `REG_RAW_TEMP` | `0x41` | R | 片内温度原始数据（2 字节） |
| `REG_RAW_GYRO` | `0x43` | R | 陀螺仪 X/Y/Z 原始数据（6 字节，16 位大端补码） |
| `REG_USER_CTRL` | `0x6A` | W | `BIT_FIFO_EN (0x40)` 启停片内 FIFO、`BIT_I2C_IF_DIS (0x10)` 禁用 I2C、`BIT_FIFO_RST (0x04)` 复位 FIFO |
| `REG_FIFO_COUNT_H` | `0x72` | R | 当前硬件 FIFO 中已缓存字节数（2 字节大端） |
| `REG_FIFO_R_W` | `0x74` | R | 片内 FIFO 读写数据口 |

### 3.5 数据解包、24 字节 kfifo 封装与时间戳漂移校准

SPI 读回的原始数据是 16 位有符号大端整数。`inv_push_20680_data()` 按传感器逐一调用 `inv_get_dmp_ts()` 计算单调平滑时间戳，随后经 `inv_push_sensor()` 完成字节序转换并分派软抽稀：**加速度计**经 `inv_push_16bytes_buffer()`、**陀螺仪**经 `inv_push_gyro_data()` → `inv_s32_gyro_push()`（`inv_mpu_ring.c:333-366`）分别执行 `counter >= div` 抽稀，最终共同调用 `inv_push_16bytes_final()` 写入 IIO `kfifo`：

```c
// drivers/iio/imu/inv_mpu/iam20680/inv_mpu_parsing_20680.c（关键路径节选）
static int inv_push_sensor(struct iio_dev *indio_dev, int ind, u64 t, u8 *d)
{
    s32 raw[3];
    s32 calib[3] = { 0, 0, 0 };
    for (int i = 0; i < 3; i++)
        raw[i] = (s16)be16_to_cpup((__be16 *)(d + i * 2));

    if (ind == SENSOR_ACCEL)
        inv_push_16bytes_buffer(indio_dev, ind, t, raw, 0);
    else if (ind == SENSOR_GYRO)
        inv_push_gyro_data(indio_dev, raw, calib, t); // 内部经 inv_s32_gyro_push() 软抽稀
    return 0;
}
```

```c
// drivers/iio/imu/inv_mpu/inv_mpu_ring.c
/* Accel 抽稀入口（Gyro 对应走 inv_push_gyro_data() -> inv_s32_gyro_push()，计数抽稀逻辑相同） */
int inv_push_16bytes_buffer(struct iio_dev *indio_dev, u16 sensor,
                            u64 t, int *q, s16 accur)
{
    struct inv_mpu_state *st = iio_priv(indio_dev);
    for (int j = 0; j < SENSOR_L_NUM_MAX; j++) {
        if (st->sensor_l[j].on && (st->sensor_l[j].base == sensor)) {
            st->sensor_l[j].counter++;
            /* 仅当累计样本数达到软抽稀分频比 div 时，才推入 kfifo */
            if (st->sensor_l[j].div != 0xffff &&
                st->sensor_l[j].counter >= st->sensor_l[j].div) {
                inv_push_16bytes_final(indio_dev, j, q, t, accur);
            }
        }
    }
    return 0;
}

static int inv_push_16bytes_final(struct iio_dev *indio_dev, int j,
                                  s32 *q, u64 t, s16 accur)
{
    struct inv_mpu_state *st = iio_priv(indio_dev);
    u8 buf[IIO_BUFFER_BYTES]; /* 8 字节切片，连续写 3 次组成 24 字节事件包 */

    memcpy(buf,     &st->sensor_l[j].header, 2);
    memcpy(buf + 2, &accur,                  2);
    memcpy(buf + 4, &q[0],                   4);
    iio_push_to_buffers(indio_dev, buf);         /* Slice 0: [hdr(2B), acc(2B), x(4B)] */

    memcpy(buf,     &q[1],                   4);
    memcpy(buf + 4, &q[2],                   4);
    iio_push_to_buffers(indio_dev, buf);         /* Slice 1: [y(4B), z(4B)] */

    inv_push_timestamp(indio_dev, t);            /* Slice 2: [timestamp(8B)] */
    st->sensor_l[j].counter = 0;
    return 0;
}
```

由此在内核与用户态 HAL 之间形成了固定 **24 字节** 的二进制流协议：

| 字节偏移 | 长度 | 字段 | 说明 |
| --- | --- | --- | --- |
| `0 .. 1` | 2 B | `header` | 传感器类型标识（如 `DATA_FORMAT_ACCEL`、`DATA_FORMAT_RAW_GYRO`、Flush Marker） |
| `2 .. 3` | 2 B | `accuracy` | 校准精度等级（`s16`） |
| `4 .. 15` | 12 B | `x, y, z` | 符号扩展后的 3 轴原始计数值（3 × `s32`） |
| `16 .. 23` | 8 B | `timestamp` | 宿主机 `CLOCK_BOOTTIME` 纳秒时间戳（`u64`） |

**时间戳漂移校准 (`inv_mpu_timestamp.c`)**：由于 IMU 片内振荡器与 SoC 时钟存在频偏，且中断调度存在抖动，驱动并不直接拿 `get_time_ns()` 作为每帧时间戳，而是采用“启动期对齐 + 每帧递增与上下限钳制 + 固定周期窗口平均”的三段机制：
- **启动期批量对齐 (`inv_bound_timestamp`, `inv_mpu_timestamp.c:240-259`)**：仅在 `calib_counter < 2`（`INV_TIME_CALIB_THRESHOLD_1 = 2`）的前两次中断中，由 `inv_process_20680_data()`（`inv_mpu_parsing_20680.c:294-295`）调用，按 `last_run_time - dur * count` 回推各传感器的初始时间戳基准，不是每帧上限；
- **每帧递增与上下限钳制 (`inv_get_dmp_ts`, `inv_mpu_timestamp.c:176-214`)**：每次消费一帧就给上一次时间戳累加当前周期 `dur`，并由 `inv_get_dmp_ts()` 自身完成双向钳制——下限以 `thresh = last_run_time - dur * (count + 10)` 兜底，上限以实时读取的 `current_time = get_time_ns()` 封顶；
- **周期窗口平均 (`inv_update_dmp_ts`, `inv_mpu_timestamp.c:37-118`)**：每满 `2 s`（1 kHz 模式下为 `0.25 s`），用实际流逝的宿主机时间除以累计样本数 `div_u64(ts, counter)` 计算窗口平均周期，反推出芯片晶振相对宿主机时钟的真实基准 `base_time` 并刷新 `dur`，动态消除晶振温漂与批量读取时的时间戳聚集失真。

## 四、Sensors Multi-HAL 2.1：从 `/dev/iio:device0` 到 Event FMQ

Android 10 引入的 Sensors HAL 2.0/2.1 用 **HIDL Fast Message Queue（FMQ）** 取代了 HAL 1.0 中跨进程的 `poll()` Binder/HIDL 调用，大幅降低了高频传感器事件穿越进程边界的序列化与上下文切换开销。在 Multi-HAL 2.1 架构中，守护进程 `android.hardware.sensors@2.1-service.multihal` 加载厂商 sub-HAL 动态库（IAM-20680 实现位于厂商目录 `vendor/<vendor>/hardware/invensense/`，与 AOSP 旧版 `hardware/invensense/` 区分，由 `SensorsSubHalV2_1` 封装 `sensors.invensense.so`）。

### 4.1 控制面：sysfs 频率与使能写入

当 `SensorDevice` 通过 HIDL 2.1 调用 `HalProxy::batch()` → `SensorsSubHalV2_1::batch()` → `MPLSensor::batch()` 时，HAL 将纳秒级采样周期换算为整型频率（Hz），直接写入 IIO 设备的 `sysfs` 属性节点：

```cpp
// vendor/<vendor>/hardware/invensense/sensors/MPLSensor.cpp（脱敏厂商路径）
void MPLSensor::inv_write_sysfs(uint32_t delay, char *sysfs_rate)
{
    write_sysfs_int(sysfs_rate, NS_PER_SECOND_FLOAT / delay);
}

void MPLSensor::setGyroRate(uint64_t delay)
{
    inv_write_sysfs(delay, mpu.gyro_rate);  // 写入 in_anglvel_rate
}

void MPLSensor::setAccelRate(uint64_t delay)
{
    inv_write_sysfs(delay, mpu.accel_rate); // 写入 in_accel_rate
}
```

### 4.2 数据面：IIO 读取、物理量换算与 FMQ 写入

数据面由 `SensorsSubHalV2_1::pollThread()` 独立线程持续驱动：
1. 调用 `sensors_poll_context_t::pollEvents()` 对 `/dev/iio:device0` 执行 `poll()` 阻塞等待内核 `kfifo` 可读；
2. 唤醒后进入 `MPLSensor::readMpuEvents()`，通过 `read(iio_fd, ...)` 批量拉取字节流并按前述 **24 字节格式** 拆包还原原始三轴与时间戳：

```cpp
// vendor/<vendor>/hardware/invensense/sensors/MPLSensor.cpp（脱敏厂商路径）
case DATA_FORMAT_RAW_GYRO:
    if ((mIIOReadSize - ptr) < DATA_FORMAT_RAW_GYRO_SZ) {
        left_over = mIIOReadSize - ptr;
        break;
    }
    mCachedGyroData[0]   = *((int *)(rdata + 4));
    mCachedGyroData[1]   = *((int *)(rdata + 8));
    mCachedGyroData[2]   = *((int *)(rdata + 12));
    mGyroSensorTimestamp = *((long long *)(rdata + 16));
    ptr += DATA_FORMAT_RAW_GYRO_SZ;
    break;
```

3. `accelHandler()` / `gyroHandler()` 依据芯片安装方向矩阵做坐标系映射，并乘以量程缩放系数（LSB → m/s² 或 rad/s），生成标准 `sensors_event_t`；
4. `SensorsSubHalV2_1` 将其转换为 HIDL `V2_1::Event`，回调 `HalProxyCallback::postEvents()`，进入 `HalProxy::postEventsToMessageQueue()`（`HalProxy.cpp:658-687`）：常规热路径下（`mPendingWriteEventsQueue` 为空），优先调用非阻塞 **`mEventQueue->write()`** 写入跨进程共享内存环形队列（FMQ），并触发 `mEventQueueFlag->wake(EventQueueFlagBits::READ_AND_PROCESS)`（底层基于 futex，无 Binder 事务开销）唤醒 `system_server`；仅当待写队列非空或 FMQ 写满存在剩余事件时，才压入 `mPendingWriteEventsQueue` 并交由后台写线程调用 `mEventQueue->writeBlocking()`（`HalProxy.cpp:582`）阻塞补写。

## 五、`system_server` 内部架构：Java `SensorService` 与原生 `.so` 分工

在 `system_server` 进程内部，传感器服务由 **Java 启动壳** 与 **两个核心原生 `.so`** 协同构成，二者边界清晰：

1. **Java 层 `com.android.server.sensors.SensorService`（`services.jar`）**：继承自 `SystemService`，由 `SystemServer` 通过 `mSystemServiceManager.startService(SensorService.class)` 拉起。它在构造函数中向 `SystemServerInitThreadPool` 提交异步任务调用 `startSensorServiceNative()`，在 `onStart()` 中向 `LocalServices` 注册 `SensorManagerInternal`（供同进程服务如显示电源管理监听接近光状态），并在 `PHASE_WAIT_FOR_SENSOR_SERVICE` 启动阶段等待原生服务就绪；
2. **JNI 桥接层 `libandroid_servers.so`（`com_android_server_sensor_SensorService.cpp`）**：实现 `startSensorServiceNative()`，在 `NativeSensorService` 构造时实例化 `new android::SensorService()` 并向 `ServiceManager` 发布 `"sensorservice"` Binder 服务；
3. **原生核心层 `libsensorservice.so`（`frameworks/native/services/sensorservice/`）**：承载 `android::SensorService`（实现 `ISensorServer`）、`SensorDevice`、`SensorFusion` 与 `SensorEventConnection`。主事件线程启动时通过 `run("SensorService", PRIORITY_URGENT_DISPLAY)` 并调用 `enableSchedFifoMode()` 以实时调度策略运行。**应用进程侧的 `SystemSensorManager` 经 JNI 查找到 `"sensorservice"` 后，直接通过 Binder（`ISensorServer`）与 `libsensorservice.so` 通信，Java `SensorService` 并不位于高频事件热路径上。**

```cpp
// frameworks/base/services/core/jni/com_android_server_sensor_SensorService.cpp (libandroid_servers.so)
NativeSensorService::NativeSensorService(JNIEnv* env, jobject listener) {
    if (base::GetBoolProperty("system_init.startsensorservice", true)) {
        sp<IServiceManager> sm(defaultServiceManager());
        mService = new SensorService(); // 实例化 libsensorservice.so 中的 android::SensorService
        sm->addService(String16(SensorService::getServiceName()), mService,
                       false /* allowIsolated */, IServiceManager::DUMP_FLAG_PRIORITY_CRITICAL);
    }
}
```

### 5.1 多客户端频率仲裁：`SensorDevice::selectBatchParams()`

物理硬件只有一个采样率，但系统内可能同时存在多个客户端以不同频率订阅同一个传感器。`SensorDevice` 为每个传感器维护一张 `batchParams` 映射表（键为客户端连接指针 `ident`），每次有客户端新增、变更或取消订阅，都会遍历所有活跃客户端执行 `selectBatchParams()`：

```cpp
// frameworks/native/services/sensorservice/SensorDevice.cpp
void SensorDevice::Info::selectBatchParams() {
    BatchParams bestParams; // 默认初始化为最大 Tsample 与最大 Tbatch
    SensorDevice& device(SensorDevice::getInstance());

    for (size_t i = 0; i < batchParams.size(); ++i) {
        if (device.isClientDisabledLocked(batchParams.keyAt(i))) {
            continue;
        }
        bestParams.merge(batchParams[i]); // 逐项取 min(mTSample) 与 min(mTBatch)
    }
    // 当最大上报延迟不大于采样周期时，退化为流式模式（batch = 0）
    if (bestParams.mTBatch <= bestParams.mTSample) {
        bestParams.mTBatch = 0;
    }
    bestBatchParams = bestParams;
}
```

规则非常直接：**采样周期 `mTSample` 取全局最小值（最高频率胜出），批量延迟 `mTBatch` 同样取全局最小值（只要任一客户端要求实时流式 `0`，全局即禁用批处理）**。仲裁结果随后通过 `mHalWrapper->batch()` 下发至 HAL。

### 5.2 FMQ 读取、虚拟传感器与 `SensorFusion` 200 Hz 机制

`SensorService::threadLoop()` 阻塞在 `SensorDevice::poll()` → `HidlSensorHalWrapper::pollFmq()` 上：

```cpp
// frameworks/native/services/sensorservice/HidlSensorHalWrapper.cpp（关键路径节选）
size_t availableEvents = mSensors->getEventQueue()->availableToRead();
if (availableEvents == 0) {
    uint32_t eventFlagState = 0;
    if (mEventQueueFlag != nullptr) {
        mEventQueueFlag->wait(asBaseType(EventQueueFlagBits::READ_AND_PROCESS) |
                              asBaseType(INTERNAL_WAKE), &eventFlagState);
    }
    availableEvents = mSensors->getEventQueue()->availableToRead();
}
size_t eventsToRead = std::min({availableEvents, maxNumEventsToRead, mEventBuffer.size()});
if (eventsToRead > 0 && mSensors->getEventQueue()->read(mEventBuffer.data(), eventsToRead)) {
    if (mEventQueueFlag != nullptr) {
        mEventQueueFlag->wake(asBaseType(EventQueueFlagBits::EVENTS_READ));
    }
    for (size_t i = 0; i < eventsToRead; i++) {
        convertToSensorEvent(mEventBuffer[i], &buffer[i]);
    }
}
```

拿到一批硬件事件后，`threadLoop()` 依次完成以下处理：
1. 若存在活跃虚拟传感器，先将数据喂给 `SensorFusion::process(event[i])` 更新四元数姿态 `q` 与零偏估计 `b`；
2. 遍历 `mActiveVirtualSensors`，调用各虚拟传感器（如 `LinearAccelerationSensor`、`GravitySensor`、`GameRotationVectorSensor`）的 `si->process(&out, event[i])` 合成衍生事件并追加到 `mSensorEventBuffer`；
3. 调用 `sortEventBuffer()` 按时间戳重新排序；
4. 遍历全部 `activeConnections`，逐一调用 `connection->sendEvents()`。

这里隐藏着一个极易引发性能问题的 AOSP 设计细节：当硬件 HAL 未直接实现融合虚拟传感器时，`SensorService` 会使用软件 `SensorFusion` 引擎。在 `SensorFusion` 构造与 `setDelay()` 中：

```cpp
// frameworks/native/services/sensorservice/SensorFusion.cpp（关键路径节选）
SensorFusion::SensorFusion() {
    ...
    // 为保证积分精度，软件融合默认将陀螺仪目标频率写死为 200 Hz（5 ms）
    mEstimatedGyroRate = 200;
    mTargetDelayNs = 1000000000LL / mEstimatedGyroRate; // 5,000,000 ns
}

status_t SensorFusion::setDelay(int mode, void* ident, int64_t ns) {
    if (ns > (int64_t)5e7) {
        ns = (int64_t)(5e7); // 加速度计采样周期上限被钳制在 50 ms（>= 20 Hz）
    }
    mSensorDevice.batch(ident, mAcc.getHandle(), 0, ns, 0);
    if (mode != FUSION_NOMAG) {
        mSensorDevice.batch(ident, mMag.getHandle(), 0, ms2ns(10), 0);
    }
    if (mode != FUSION_NOGYRO) {
        // 无论上层请求虚拟传感器多少 Hz，陀螺仪一律沿用订阅者 ident 以 5 ms (200 Hz)、batch = 0 请求
        mSensorDevice.batch(ident, mGyro.getHandle(), 0, mTargetDelayNs, 0);
    }
    return NO_ERROR;
}
```

只要系统中**任意一个客户端**激活了依赖 6 轴软件融合（`FUSION_NOMAG`）或 9 轴软件融合（`FUSION_9AXIS`）的虚拟传感器，无论它只申请了 20 Hz 还是 60 Hz，`SensorService` 都会把该订阅者的 `connection.get()` 作为 `ident` 透传给虚拟传感器及 `SensorFusion::setDelay()`（`SensorService.cpp:1832` → `GravitySensor.cpp:82-84` → `SensorFusion.cpp:162-174`），直接向 `SensorDevice` 提交 **`Gyro = 5 ms (200 Hz), maxBatchLatency = 0`** 的请求（并无独立的 fusion `ident`；若同一应用为物理与虚拟传感器分别创建了不同监听连接，`dumpsys` 中就会呈现出对应的多条激活记录）。

### 5.3 `SensorEventConnection::sendEvents()` 无抽稀广播与 BitTube

事件生成完毕后，`SensorService` 通过每客户端持有的 `SensorEventConnection` 将事件写入对应的 `BitTube`（底层为一对非阻塞 `AF_UNIX` `SOCK_SEQPACKET` socketpair）：

```cpp
// frameworks/native/services/sensorservice/SensorEventConnection.cpp（关键路径节选，省略 flush/wakelock 与缓存分支）
status_t SensorService::SensorEventConnection::sendEvents(
        sensors_event_t const* buffer, size_t numEvents,
        sensors_event_t* scratch,
        wp<const SensorEventConnection> const * mapFlushEventsToConnections) {
    int count = 0;
    Mutex::Autolock _l(mConnectionLock);
    for (size_t i = 0; i < numEvents; ) {
        int32_t sensor_handle = buffer[i].sensor;
        /* 仅检查该连接是否注册了此 handle，不做任何基于请求周期的软件抽稀 */
        if (mSensorInfo.count(sensor_handle) == 0) {
            ++i;
            continue;
        }
        ...
        if (hasSensorAccess() && noteOpIfRequired(buffer[i])) {
            scratch[count++] = buffer[i];
        }
        ++i;
    }
    if (count == 0) return status_t(NO_ERROR);

    /* 直接通过 BitTube socketpair 写入客户端接收端 */
    ssize_t size = SensorEventQueue::write(
            mChannel, reinterpret_cast<ASensorEvent const*>(scratch), count);
    if (size < 0) {
        /* 写满（EAGAIN）时暂存本地 mEventCache，并注册到 SensorService::mLooper 等待可写补发 */
        appendEventsToCacheLocked(scratch, count);
        updateLooperRegistrationLocked(mService->getLooper());
        return size;
    }
    return status_t(NO_ERROR);
}
```

这段逻辑揭示了 Android 传感器机制中一个常被误解的核心契约：
- `SensorEventConnection::sendEvents()` **只按 `sensor_handle` 过滤，不按客户端各自注册的 `samplingPeriodUs` 做软件降频抽稀**；
- 这与 `SensorManager.java` 的官方文档契约完全一致——`samplingPeriodUs` 只是建议值（hint），当其他客户端或系统融合引擎拉高物理传感器频率时，所有订阅同一传感器的低频客户端都会按实际高速率收到全部事件。

## 六、应用层接收机制：`SystemSensorManager` 与线程归属

应用进程侧的接收路径位于 `SystemSensorManager.java` 与 `android_hardware_SensorManager.cpp`。很多开发者容易误以为 `SensorManager` 内部会自建一条专用后台线程来分发传感器数据，但查看源码即可明确：

```java
// frameworks/base/core/java/android/hardware/SystemSensorManager.java
synchronized (mSensorListeners) {
    SensorEventQueue queue = mSensorListeners.get(listener);
    if (queue == null) {
        Looper looper = (handler != null) ? handler.getLooper() : mMainLooper;
        queue = new SensorEventQueue(listener, looper, this, fullClassName);
        if (!queue.addSensor(sensor, delayUs, maxBatchReportLatencyUs)) {
            queue.dispose();
            return false;
        }
        mSensorListeners.put(listener, queue);
    }
}
```

`SensorEventQueue` 构造时会通过 JNI 创建 `Receiver`（继承自 `LooperCallback`），调用 `mMessageQueue->getLooper()->addFd(bitTubeFd, ..., ALOOPER_EVENT_INPUT, this, ...)`，把 `BitTube` 的读端文件描述符直接挂到该 `Looper` 底层的 `epoll` 实例中：

1. **传入自定义 `Handler`（如业务创建的 `HandlerThread`）**：`BitTube` 读端绑定到业务 `HandlerThread` 的 `Looper`，所有 `Receiver::handleEvent()` 读取与 `onSensorChanged()` 回调均直接运行在业务线程上；
2. **未传 `Handler`（或传 `null`）**：默认回退到 `mMainLooper`，事件回调直接占用应用 UI 主线程；若此时被其他进程拉高至 200 Hz，极易导致 UI 线程丢帧卡顿。

当 `SensorService` 往 `BitTube` 写入数据时，目标线程从 `epoll_wait` 唤醒并进入 JNI 回调：

```cpp
// frameworks/base/core/jni/android_hardware_SensorManager.cpp（关键路径节选，省略 meta/additional_info 及 status 映射分支）
int handleEvent(int fd, int events, void* data) {
    ASensorEvent buffer[16];
    ssize_t n;
    while ((n = mSensorQueue->read(buffer, 16)) > 0) {
        for (int i = 0; i < n; i++) {
            env->SetFloatArrayRegion(mFloatScratch, 0, 16, buffer[i].data);
            env->CallVoidMethod(receiverObj.get(),
                                gBaseEventQueueClassInfo.dispatchSensorEvent,
                                buffer[i].sensor, mFloatScratch, status, buffer[i].timestamp);
        }
        mSensorQueue->sendAck(buffer, n);
    }
    return 1;
}
```

## 七、典型工程案例与排障实践

### 7.1 脱敏案例：10 Hz 业务被集体拉升至 200 Hz 的级联放大

在某车载平台的性能排查中，观察到导航、行车记录等多个业务进程的传感器线程以及内核 IIO 中断线程（该现场运行态 IRQ 号为 237，对应线程 `irq/237-iam20680_consumer0`，在 trace 中截断显示为 `irq/237-iam2068`）均以 **每 5 ms 一次（200 Hz）** 的节奏高频唤醒，带动整机 `sys` CPU 占用显著偏高，但业务侧均确认自己只申请了 5–10 Hz。结合 `dumpsys sensorservice`（以下包名均已脱敏）与上述源码链路，还原出完整的五级级联因果链：

| 客户端（脱敏包名） | 注册的传感器类型 | 业务申请周期 / 频率 | 实际收到回调频率 | 关键影响 |
| --- | --- | --- | --- | --- |
| `com.example.nav`（导航） | `Accelerometer`、`Gyroscope` | 100 ms（10 Hz） | **200 Hz（5 ms）** | 受害者：被无抽稀广播唤醒 |
| `com.example.dvr`（行车记录） | `Accelerometer` | 100 ms（10 Hz） | **200 Hz（5 ms）** | 受害者：共享硬件 ODR + 无抽稀广播 |
| `com.example.diag`（诊断服务） | `Accelerometer`、`Gyroscope` | 200 ms（5 Hz） | **200 Hz（5 ms）** | 受害者：高频唤醒自身线程 |
| `com.example.media`（媒体 WebView） | `Linear Acceleration`（虚拟传感器） | 16.67 ms（60 Hz） | 60–200 Hz | **源头触发者**：激活软件 `SensorFusion` |

根因链路恰好串联了前文分析的全部核心机制：
1. **源头触发**：`com.example.media` 中的 WebView 页面通过浏览器 Sensor API 注册了虚拟传感器 `Linear Acceleration`（60 Hz）；
2. **融合强拉**：平台硬件 HAL 未直接提供该虚拟传感器，`SensorService` 启动 `SensorFusion (game fusion, no mag)`，在 `SensorFusion::setDelay()` 中硬编码向 `SensorDevice` 申请 **`Gyro = 5 ms (200 Hz), batch = 0`**；
3. **驱动共频与无 FIFO 合并**：`SensorDevice::selectBatchParams()` 仲裁出全局最短周期 5 ms；内核驱动 `inv_check_sensor_on()` 将共享分频器的 6 轴硬件 ODR 统一拉到 200 Hz；又因驱动编译开启了 `SENSOR_DATA_FROM_REGISTERS` 关闭硬件 FIFO Batching，导致每 5 ms 产生一次 GPIO DRDY 中断与 `spi_sync()` 事务；
4. **广播放大**：`SensorEventConnection::sendEvents()` 不做客户端降频抽稀，将 200 Hz 物理样本无差别广播给 `com.example.nav`、`com.example.dvr` 与 `com.example.diag`，造成多进程同时高频调度；
5. **衍生日志开销**：若驱动调试阶段的 `sensor_debug_enable` 默认置 `true`（每 30 帧调用一次 `pr_err`），在 200 Hz 下每秒会额外输出近 7 条内核错误日志，进一步放大 `printk` 与 `klogd` CPU 负载。

**优化方向**：
- **应用/框架侧**：检查 WebView 或非核心页面是否在后台/播放期间误注册 `Linear Acceleration` / `Rotation Vector` 等融合传感器；无需高精度姿态解算的场景避免触发 200 Hz 软件 `SensorFusion`；
- **驱动侧**：关闭量产固件中默认开启的 `sensor_debug_enable` 调试打印；对允许一定上报延迟的 6 轴场景，评估关闭 `SENSOR_DATA_FROM_REGISTERS`、启用硬件 FIFO 与 `TIMER_BASED_BATCHING` 以合并 SPI 事务与中断；
- **系统集成侧**：如业务端确实存在 10 Hz 与 200 Hz 长期混跑需求，需在高频敏感的业务接收线程内做好轻量节流，并避免将高频 `SensorEventListener` 注册到应用 UI 主线程。

### 7.2 常用诊断与验证命令

```bash
# 1. 查看活跃传感器、各客户端 requested/actual 周期以及 SensorFusion 状态
adb shell dumpsys sensorservice

# 2. 查看内核 IIO 驱动当前实际生效的硬件采样率与缓冲区状态
adb shell "cat /sys/bus/iio/devices/iio:device0/in_anglvel_rate \
               /sys/bus/iio/devices/iio:device0/in_accel_rate \
               /sys/bus/iio/devices/iio:device0/buffer/enable"

# 3. 间隔 1 秒采样两次 /proc/interrupts，核算 IMU DRDY 实际硬中断频率
adb shell "grep -i inv_mpu /proc/interrupts; sleep 1; grep -i inv_mpu /proc/interrupts"
```
