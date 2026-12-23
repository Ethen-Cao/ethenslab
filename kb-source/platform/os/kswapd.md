---
title: SA8397 Android 内存分区、水位与 kswapd 后台回收
type: platform-mechanism
status: reviewed
publish: true
date: '2026-12-23'
updated: '2026-12-23'
tags:
- SA8397
- Android
- Linux
- kswapd
- 内存回收
- MGLRU
- lmkd
---

# SA8397 Android 内存分区、水位与 kswapd 后台回收

Linux 为每个有内存的节点（memory node）创建一个 `kswapd` 线程，负责后台回收（background reclaim）。它从近期很少访问的冷页（cold page）中选择回收对象，把释放的物理页交还给页分配器（page allocator），减少分配线程在同步回收（synchronous reclaim）上花费的时间。

在 SA8397 的 Android 虚拟机上，即使 `MemAvailable` 还有十几 GiB，内核也可能唤醒 `kswapd0`。`MemAvailable` 是对用户空间（user space）可用内存的估计，其中一部分要经过回收才能重新分配。页分配器此刻需要的是地址符合要求、可以立即分配的空闲页（free page）。

内核按本次请求允许使用的内存分区（zone）逐区检查水位（watermark）。Android 的低内存管理守护进程（Low Memory Killer Daemon，lmkd）则汇总各区水位，结合内存压力决定是否终止进程。

## 1. 8397 Android 虚拟机的物理内存布局

8397 的 Android 16 虚拟机（Guest）运行 arm64 Linux 6.12.38，页大小为 4 KiB。`autogvm-perf` 内核配置关闭了非统一内存访问（Non-Uniform Memory Access，NUMA）和 `ZONE_DMA`，开启了 `ZONE_DMA32`。节点 0 上的 DMA32 和 Normal 两个分区共用一个回收线程 `kswapd0`。主机（Host）内核独立管理自己的内存。

### 1.1 DMA32 和 Normal 的地址范围

Android `22.1.1.357` 的启动日志用 `Zone ranges` 标出各区的虚拟机物理地址（guest physical address，GPA）范围，用 `Early memory node ranges` 列出实际映射的内存。将相邻的内存段合并后，两个分区的布局如下。

| 分区 | GPA 范围 | 实际映射的 RAM 区间 | RAM 容量 |
| --- | --- | --- | ---: |
| DMA32 | `0xa4000000–0xffffffff` | `0xa4000000–0xb9ffffff` | 352 MiB |
| Normal | `0x100000000–0x8fffffffff` | `0xb1d000000–0xfffffffff` 和 `0x89e0000000–0x8fffffffff` | 20,016 + 25,088 MiB |

这台 Guest 以 4 GiB 为界。普通内核页优先从 Normal 分配，必要时可回退（fallback）到 DMA32。要求物理地址低于 4 GiB 的请求只能从 DMA32 分配，即使 Normal 还有大量空闲页，也无法满足这类请求。

### 1.2 从地址范围到可分配页数

Normal 的两段 RAM 之间有很大的地址空洞（memory hole）。按起止地址计算会高估内存容量。启动日志中实际可见的 RAM 为 `352 + 20,016 + 25,088 = 45,456 MiB`，其中还有一部分保留给内核或设备。

`/proc/zoneinfo` 按页记录各区的容量和空闲量。

| 字段 | 统计范围 | 用途 |
| --- | --- | --- |
| `spanned` | 分区起止地址之间的全部页框，包含空洞 | 确定分区跨度 |
| `present` | 扣除空洞后实际存在的物理页 | 判断分区是否有内存 |
| `managed` | 交给页分配器管理的物理页 | 计算该区的水位 |
| `pages free` | 当前空闲的页，含该区空闲的 CMA 页 | 计算本次分配能使用的空闲量 |

连续内存分配器（Contiguous Memory Allocator，CMA）在 DMA32 内有 32、20 和 16 MiB 三个可复用的内存池，共 68 MiB。这些页仍计入 DMA32。`/proc/meminfo` 中的 `CmaTotal` 表示池容量，`CmaFree` 表示其中的空闲量，后者已计入 `MemFree`。可迁移页（movable page）可以使用部分 CMA 空间。分配普通不可迁移页（unmovable page）时，内核会扣除空闲的 CMA 页。

## 2. 一次分配怎样唤醒 kswapd

以普通内核单页请求（`GFP_KERNEL`，`order=0`）为例。分配器先尝试 Normal，必要时再尝试 DMA32。分配器与回收线程分别在以下环节使用三条水位。

| 水位 | 判断者 | 通过检查后可以做什么 |
| --- | --- | --- |
| 低水位（low watermark） | 页分配器 | 在快路径（fast path）上尝试从该区取页 |
| 最低水位（min watermark） | 页分配器 | 在慢路径（slow path）上重试分配，无需等后台回收结束 |
| 高水位（high watermark） | `kswapd` | 判断节点是否已恢复平衡，能否结束本轮回收 |

### 2.1 快路径逐区检查 low

`get_page_from_freelist()` 按候选分区列表（zonelist）逐区查找。在这版内核中，分配器有时会先检查 `high`，以便调整每个 CPU 本地缓存的空闲页（per-CPU pages，PCP）。未通过 `high` 检查时，仍可按 `low` 尝试分配。

对上述请求，忽略计数偏差和厂商对检查结果的覆写，每个区的低水位检查可简化为

```text
可用空闲页 = pages free − 为高优先级原子分配保留的空闲页 − 空闲 CMA 页
通过条件   = 可用空闲页 > low + protection[本次请求允许的最高 zone]
```

`protection` 记录低端内存保护量（lowmem reserve），对应内核的 `lowmem_reserve[]`。**同一个 DMA32 区，对两类请求的门槛不同。**

- 普通请求从 Normal 回退到 DMA32 时，要为只能使用低地址的设备留出空间。在这两个非空区的布局下，若 DMA32 的 `lowmem_reserve_ratio` 为默认值 256，就要额外保留 `floor(Normal.managed / 256)` 页。
- 只能使用 DMA32 的请求按 DMA32 自己的下标查表，额外保护量为 0。

### 2.2 慢路径上的后台回收与直接回收

快路径未取得页时，分配器进入 `__alloc_pages_slowpath()`。此后，后台回收和当前线程的分配重试可以并行。

1. **请求后台回收。** 分配器通过 `wake_all_kswapds()` 调用 `wakeup_kswapd()`，传入分配阶数（allocation order）和最高可用分区。若 `kswapd0` 已在运行，或节点已恢复平衡且无额外回收要求，就无需再唤醒线程。
2. **按 `min` 重试。** 分配线程不必等待 `kswapd0` 完成回收。只要某个候选区通过较低的 `min` 检查且能取到页，分配就可以返回。
3. **由分配线程回收。** 若重试仍失败，且请求带有 `__GFP_DIRECT_RECLAIM` 标志，分配线程可能亲自扫描并回收页面。Linux 将这种同步回收称为直接回收（direct reclaim）。若分配发生在处理缺页异常（page fault）期间，回收耗时就会计入该线程的缺页处理时间。

空闲页跌破 `min` 后，内核仍会根据请求标志、分配阶数和回收进展决定是否重试。单凭一次水位检查失败，无法断定内核将启动内存耗尽（out of memory，OOM）处理。

### 2.3 高阶分配还需要连续空间

`order=n` 的请求需要 `2ⁿ` 个物理地址连续的页。在这台 Guest 上，`order=9` 就需要连续的 512 页，即 2 MiB。

检查高阶分配（high-order allocation）时，内核还会从可用空闲页数中扣除 `2ⁿ−1`，并检查伙伴系统（buddy allocator）中是否有阶数足够、类型匹配的空闲块。若空闲页充足但分布零散，内核可先通过内存规整（memory compaction）迁移页面，腾出连续空间。规整可由 `kcompactd` 在后台执行，也可由分配线程同步完成。

## 3. kswapd 如何选页、回收和休眠

`kswapd0` 由 `kswapd_run()` 创建，平时在等待队列（wait queue）上休眠。唤醒后，它在 `balance_pgdat()` 中检查节点是否已经恢复平衡。如果其他线程刚好释放了足够多的页，`kswapd0` 可以不扫描任何页面就重新休眠。

### 3.1 高水位与节点平衡

在 8397 的常规回收路径上，`pgdat_balanced()` 从低地址区开始，逐区检查 `high`。检查范围取决于本轮请求允许的最高分区，检查条件还包括分配阶数和各区保护量。未启用额外水位提升时，**候选分区中只要有一个通过检查，外层回收循环就可以结束。**

例如，普通单页请求允许使用 Normal 和 DMA32。即使 Normal 仍低于本区的 `high`，只要 DMA32 在计入保护量后能通过高水位检查，节点就已满足这类请求的平衡条件。若请求只能使用 DMA32，Normal 的空闲页就不参与判断。

当节点尚未平衡时，`kswapd_shrink_node()` 为本轮扫描设置回收目标。它将各候选区的 `max(high, 32)` 相加，单位为页。这个目标用于控制扫描规模，与当前空闲页距水位的差额、最终释放的页数都可能不同。

### 3.2 多代 LRU 如何选择回收对象

8397 内核默认启用[多代 LRU（Multi-Gen LRU，MGLRU）](https://docs.kernel.org/6.12/mm/multigen_lru.html)。运行时可读 `/sys/kernel/mm/lru_gen/enabled`，最低位为 1 表示核心功能已开启。启用内存控制组（memory control group，memcg）时，全局回收的主要调用路径为

```text
balance_pgdat
  └─ kswapd_shrink_node
       └─ shrink_node
            └─ lru_gen_shrink_node
                 └─ shrink_many                遍历内存控制组
                      └─ shrink_one             处理一个控制组
                           ├─ try_to_shrink_lruvec    回收文件页和匿名页
                           └─ shrink_slab             回收内核缓存对象
```

MGLRU 按最近访问时间把页划入不同代（generation）。**老化（aging）** 时，内核通过页表项（page table entry，PTE）的访问位（accessed bit）等信息识别近期访问过的页，把它们移入年轻代。**淘汰（eviction）** 时，内核优先从老代选择候选页。

如果刚淘汰的页很快又被访问，就可能再次缺页（refault）。内核根据这类缺页的比例和换出（swap out）代价，调整文件页（file-backed page）与匿名页（anonymous page）的扫描比重。内核对象则由相应的回收器（shrinker）处理。

| 回收对象 | 物理页何时可以重新分配 | 主要代价 |
| --- | --- | --- |
| 干净文件页（clean file page） | 解除必要的映射并从页缓存（page cache）中移除后 | 再次访问可能需要从存储设备读取数据 |
| 脏文件页（dirty file page） | 通常要先完成回写（writeback），再解除映射并移出页缓存 | 回写拥塞时，即使扫描了很多页，能立即释放的也很少 |
| 匿名页 | 内容已保存到交换空间（swap space）并解除映射后 | 使用 zram 时，换出需要压缩，换入（swap in）需要解压 |
| dentry、inode 等内核对象 | 回收器释放闲置对象，整个 slab 页空出后 | 后续路径查找可能要重建对象 |

第 1 节的启动日志还记录了约 4 GiB 的 `zram0` 交换空间。这里的 4 GiB 是逻辑容量。把匿名页换出到 zram 后，压缩数据仍占用 RAM，实际节省的内存取决于压缩率和管理开销。应用锁定的页（mlocked page）和设备长期固定的页（pinned page）通常也无法立即回收。

### 3.3 一轮扫描何时结束

`pgdat_balanced()` 判断节点是否还需要下一轮回收。一次扫描已经开始后，MGLRU 还会在内层调用 `should_abort_scan()`，判断能否提前结束当前扫描。

以普通的 `order=0` 后台回收为例，达到本轮回收目标时，内层可以提前结束。若要根据水位提前结束扫描，**所有候选区**都必须通过 `high + MIN_LRU_BATCH` 的检查，并计入各区保护量。因此，一个区刚越过 `high` 时，当前扫描仍可能继续。等控制权回到外层，`kswapd0` 才会重新判断节点是否平衡。

准备休眠时，`kswapd0` 先短暂等待约 100 ms。若等待提前被打断，`kswapd_low_wmark_hit_quickly` 计数加一。若等待期满且节点仍然平衡，线程就继续休眠，直到下一次唤醒。连续多轮回收没有进展时，线程也可能暂停回收，以免反复空转。

## 4. 8397 的水位从哪里来

### 4.1 内核按分区大小计算水位

在 DMA32 和 Normal 两个分区上，`__setup_per_zone_wmarks()` 先分摊最低水位，再计算相邻水位的间距。设两区管理的总页数为 `M`，当前区管理的页数为 `m`，水位系数 [watermark_scale_factor](https://docs.kernel.org/6.12/admin-guide/sysctl/vm.html#watermark-scale-factor) 为 `S`。下式适用于 4 KiB 页，结果以页为单位，`floor` 表示向下取整。

```text
min   = floor(floor(min_free_kbytes / 4) × m / M)
delta = max(floor(min / 4), floor(m × S / 10000))
low   = min + delta
high  = min + 2 × delta
```

提高 `min_free_kbytes` 会抬高三条水位。提高 `S` 只调节相邻水位的间距，`min` 保持不变。若 `min / 4` 仍大于比例项，小幅提高 `S` 也不会改变间距。

内存碎片（memory fragmentation）可能让内核临时提高水位（watermark boosting）。8397 QSSI 的 `init.rc` 将 `watermark_boost_factor` 设为 0，关闭这项机制。若产品后续重新开启，`/proc/zoneinfo` 显示的 `min/low/high` 已含当时的 `boost`，无需重复相加。

### 4.2 最低水位与透明大页

内核根据低端内存容量的平方根估算 `min_free_kbytes` 的初值。内核注释里的 `11,584 KiB` 是 8 GiB 内存的计算示例。部分高通平台会把这个数值写入系统，8397 的 `gen5/init.kernel.post_boot.sh` 没有这条规则。`init.qti.kernel.rc` 还允许通过 `vendor.memory.min_free_kbytes` 覆写内核值。

启用页中间目录（Page Middle Directory，PMD）级别的透明大页（Transparent Huge Pages，THP）时，`khugepaged` 会为 `min_free_kbytes` 计算建议下限。每区先按 2 个页块（pageblock）估算预防碎片所需的空间，再为 3 种迁移类型之间的回退增加 `3²` 个页块。如果有两个符合条件的分区，每个页块包含 512 页，建议下限就是 `2 × (2 + 3²) × 512 × 4 = 45,056 KiB`。该值还受可用低端内存 5% 的上限约束。

### 4.3 Android 为显示缓冲追加的余量

`ProcessList` 按默认显示尺寸估算三帧 32 位像素缓冲所需的空间，再根据产品资源配置调整。属性 `sys.sysctl.extra_free_kbytes` 变化时，`init.rc` 会调用 `extra_free_kbytes.sh`。第 1 节的 Guest 在启动约 8.25 秒时记录了脚本的入参。

```text
init: starting service 'exec 26 (/system/bin/extra_free_kbytes.sh 135000)'...
```

`135000` 的单位为 KiB。若内核提供旧接口 `/proc/sys/vm/extra_free_kbytes`，脚本直接写入后退出。否则，脚本按区计算水位系数，取各区结果的最大值写入 `watermark_scale_factor`。计算基值来自 `ro.kernel.watermark_scale_factor`。首次运行时，若该属性为空，脚本会读取当前内核值作为基值。

PolarisGUI 采样记录的 `MemTotal` 为 45,521,716 KiB，约 43.41 GiB。用这个容量估算管理页数。若两区的水位间距都由比例项决定，且基值仍为内核默认值 10，脚本的换算结果约为 40。

```text
管理页数 ≈ 45521716 / 4 = 11380429
额外页数 = 135000 / 4 = 33750
系数增量 ≈ round(33750 × 10000 / 11380429) = 30
最终系数 ≈ 10 + 30 = 40
```

启动日志和内存采样来自不同记录。日志只能证实脚本收到了 `135000`，无法确定脚本执行后的 sysctl。当前 QSSI 脚本在换算路径末尾还会写入 `vfs_cache_pressure=200` 和 `swappiness=70`，重跑脚本可能同时改变多个参数。

### 4.4 两个分区的单页分配算例

由于采样缺少同一时刻的 `/proc/zoneinfo`，下表采用**假设的分区大小**。总计 11,380,429 页，其中 DMA32 管理 79,360 页（310 MiB），其余归 Normal。取 `min_free_kbytes=45056`、`S=40`、`boost=0` 和 DMA32 默认保护比例 256，假设高优先级原子分配的空闲保留页数为 0。

| 分区 | managed（页） | min（页） | low（页） | high（页） | 对 Normal 的保护量（页） |
| --- | ---: | ---: | ---: | ---: | ---: |
| DMA32 | 79,360 | 78 | 395 | 712 | 44,144 |
| Normal | 11,301,069 | 11,185 | 56,389 | 101,593 | 0 |

每 256 页为 1 MiB。对第 2 节的普通单页请求，Normal 的非 CMA 空闲量需要超过 `56,389 / 256 ≈ 220.27 MiB` 才能通过低水位检查。回退到 DMA32 时还要加上保护量，门槛为 `(395 + 44,144) / 256 ≈ 173.98 MiB`。

## 5. lmkd 如何使用同一组水位

### 5.1 从压力事件到 LOW_MEM

8397 QSSI 的 lmkd 使用[压力停顿信息（Pressure Stall Information，PSI）](https://docs.kernel.org/6.12/accounting/psi.html)监测内存压力。以下判断适用于 `__mp_event_psi()` 采用的新策略。`dumpsys` 中的 `Tuning: oom 322,560K` 来自 Android 框架下发的 `minfree` 配置，新策略不会用它代替聚合水位。旧策略的适用条件见 [Android lmkd 内存压力检测与进程回收策略](lmkd.md)。

收到 PSI 事件后，lmkd 会检查是否正在直接回收或后台回收。若已启用内核内存事件监听，lmkd 根据回收的起止事件判断。否则，它比较 `pgscan_direct`、`pgscan_kswapd` 和 `pgrefill` 的变化。如果两类回收都未检测到，且 `workingset_refault_file` 计数也没有变化，这次 PSI 评估就会提前结束。

进入水位判断后，`calc_zone_watermarks()` 只统计 `present` 非零的分区。内核分配单页时按请求选择一个 `protection` 下标，lmkd 则取每个区 `protection` 向量中的最大值，分别加到三条水位上，再跨区求和。将 `MemFree` 和 `CmaFree` 从 KiB 换算成 4 KiB 页后，比较量为

```text
F   = (MemFree_KiB − CmaFree_KiB) / 4
T_x = Σ(zone.x + max(zone.protection))     x ∈ {min, low, high}
```

`get_lowest_watermark()` 将比较结果编码成枚举值。源码中的 `wmark < WMARK_HIGH` 比较的是枚举序号。

| 非 CMA 空闲页 F | wmark | `wmark < WMARK_HIGH` |
| --- | --- | --- |
| `F < T_min` | `WMARK_MIN = 0` | 成立 |
| `T_min ≤ F < T_low` | `WMARK_LOW = 1` | 成立 |
| `T_low ≤ F < T_high` | `WMARK_HIGH = 2` | 不成立 |
| `F ≥ T_high` | `WMARK_NONE = 3` | 不成立 |

因此，**`wmark < WMARK_HIGH` 等价于 `F < T_low`**。仅跌破聚合 `high` 时，`wmark` 恰好等于 `WMARK_HIGH`，条件仍不成立。

`LOW_MEM`（`rsn=8`）是[杀进程决策树](lmkd.md#33-杀进程决策树-kill-reason-decision-tree)的兜底分支。只有前面的原因均未命中、`F < T_low` 且 `lowmem_min_oom_score ≤ 1000` 时，才会选择这一原因。该分支默认把候选进程的 `oom_score_adj` 下限定为 701，覆盖范围比从 900 开始的缓存进程（cached process）更宽。发生严重停顿时，lmkd 还可能降低这个下限。只有找到符合条件的进程，lmkd 才会发出终止请求。

### 5.2 同样的 360 MiB，两种分配结果

沿用第 4 节的分区和保护量，lmkd 的聚合低水位为 `(395 + 56,389 + 44,144) / 256 = 394.25 MiB`。假设两次分配前的非 CMA 空闲量都是 360 MiB，只有各区的分布不同。

![两种分布下的单页分配路径与 lmkd 聚合水位判断](images/kswapd-zone-fallback.svg)

- **分布 A** 中，Normal 有 170 MiB，未通过低水位检查。DMA32 有 190 MiB，超过 173.98 MiB，分配器可以在快路径上回退到 DMA32。
- **分布 B** 中，Normal 有 210 MiB，DMA32 有 150 MiB。两区均未通过低水位检查，分配器进入慢路径并请求唤醒 `kswapd0`。但 Normal 的 `min` 只有 `11,185 / 256 ≈ 43.69 MiB`。只要仍能取到页，分配线程按 `min` 重试即可成功，无需直接回收。

对 lmkd 而言，两种分布都满足 `F < T_low`。仅凭一条 `LOW_MEM` 记录，无法判断当时哪个区的空闲页不足，也无法判断应用是否经历了直接回收。

### 5.3 水位系数 235 对两条路径的影响

保持第 4 节的分区大小、最低水位和保护量不变，只改变 `watermark_scale_factor`。逐区按页取整后求和，得到下表。

| 系数 S | 两区 low 之和（MiB） | 两区 high 之和（MiB） | 含保护量的 T_low（MiB） |
| ---: | ---: | ---: | ---: |
| 10 | 88.45 | 132.90 | 260.89 |
| 40 | 221.81 | 399.63 | 394.25 |
| 235 | 1,088.68 | 2,133.36 | 1,261.12 |

在 `S=235` 时，相邻水位的间距约为各区管理页数的 2.35%。DMA32 的 `high` 为 14.87 MiB，Normal 的 `high` 为 2,118.50 MiB。**两区 `high` 之和约为 2.08 GiB，lmkd 的 `LOW_MEM` 水位门槛约为 1.23 GiB。两者都不能保证 `MemFree` 稳定在 2 GiB。**

仍以图 1 的分布 A 为例。将系数改为 235，保持 `boost=0`，忽略空闲的高优先级原子保留页。对允许回退到 DMA32 的单页请求，DMA32 的高水位检查门槛变为 `(3,806 + 44,144) / 256 ≈ 187.30 MiB`。该区的非 CMA 空闲量有 190 MiB，已经通过检查。此时两区非 CMA 空闲量合计只有 360 MiB，`pgdat_balanced()` 却已能判定节点平衡，外层循环无需再发起一轮回收。

运行时写入 `watermark_scale_factor` 会触发内核重算水位。lmkd 在首次准备杀进程时会强制重读 `zoneinfo`，之后通过内核更新事件刷新缓存。若内核不支持该事件，lmkd 在距上次刷新超过 60 秒后的下一次水位评估中重新读取。

还要区分脚本基值和最终生效值。若把 `ro.kernel.watermark_scale_factor` 的基值改成 235，第 4 节算例中的显示余量会使最终值升到约 265。若只写运行时 sysctl，后续的属性变化又可能触发脚本覆盖该值。

## 6. PolarisGUI 采样与现场事件

### 6.1 Normal 空闲页的净变化

PolarisGUI 的 `memory-statistics/gvm` 目录中有 4 组内存采样，共 142 帧。归档名以 `20261211-191413` 结尾的一组每 10 秒采样一次，共 32 帧。`raw/samples.tsv` 的第 0 帧和第 26 帧相隔 260 秒。

| 数据项 | 第 0 帧 | 第 26 帧 |
| --- | ---: | ---: |
| MemFree（KiB） | 9,712,576 | 4,433,636 |
| MemAvailable（KiB） | 32,476,308 | 30,002,508 |
| Cached（KiB） | 19,148,996 | 19,657,164 |
| CmaFree（KiB） | 52,416 | 52,416 |
| DMA32 伙伴系统空闲页 | 74,305 | 74,305 |
| Normal 伙伴系统空闲页 | 2,353,767 | 1,034,095 |

这 260 秒内，`MemFree` 减少 5,278,940 KiB，约 5.03 GiB。DMA32 在两个时点的空闲页数相同，Normal 减少了 1,319,672 页，折合 5,278,688 KiB。**空闲量的净变化几乎全部来自 Normal。**

表中两区的页数来自 `samples.tsv` 的 `S` 记录。每个区有 11 个阶数的空闲块计数，按 `Σ(块数[order] × 2^order)` 换算成页。伙伴系统的空闲链表（free list）不含 PCP 中的页，因此两区相加与 `MemFree` 可以有小幅差异。

同期的 `V` 记录没有报告 `pgscan_kswapd` 或 `pgsteal_kswapd` 的正增量。第 0 至 26 帧共 27 次采样，`kswapd0` 均处于睡眠状态，累计内核态 CPU 时间保持在 20 个时钟节拍（tick）。这些记录未显示后台扫描量增加。仅看每 10 秒采集一次的线程状态，仍可能漏掉短暂的唤醒。

全部 142 帧中，`MemFree − CmaFree` 最低为 `(4,433,636 − 52,416) / 1024 ≈ 4,278.54 MiB`。**这些采样点都高于第 5 节算例的 394.25 MiB，不能用来确认设备实际触发 `LOW_MEM` 的门槛。**

### 6.2 如何区分累计回收量和区间回收量

另一份来自版本 `22.d.393` 的 Perfetto 记录 `polaris_trace_20261201_052638.perfetto-trace` 覆盖 641.97 秒。643 个采样点中，`MemFree` 最低为 574.49 MiB。

| 计数器 | 首个采样值（页） | 末个采样值（页） | 区间增量（页） |
| --- | ---: | ---: | ---: |
| `pgscan_kswapd` | 334,976 | 334,976 | 0 |
| `pgsteal_kswapd` | 306,237 | 306,237 | 0 |
| `pgscan_direct` | 0 | 0 | 0 |
| `pswpout` | 10,529,978 | 10,654,332 | 124,354 |

`pgscan_kswapd` 统计扫描页数，`pgsteal_kswapd` 统计回收页数。306,237 页是启动以来的累计回收量，采样期间的增量为 0。同期 `pswpout` 增加 124,354 页，只能说明系统有换出活动。要确定哪个线程发起了换出，还需查看对应的内核跟踪事件。

### 6.3 用 MemAvailable 交叉核对水位规模

`si_mem_available()` 先从空闲页中扣除保留量，再加上预计可回收的文件页和内核内存。将各项换成同一单位，忽略厂商修正、计数偏差和负值截断，可把计算式整理为

```text
L = Active(file) + Inactive(file)
R = KReclaimable
W = Σ low
P = Σ min(managed, high + max(protection))

MemFree + L + R − MemAvailable = P + min(L / 2, W) + min(R / 2, W)
```

等式左侧可以直接从同一帧的 `/proc/meminfo` 数据计算。回到第 6.1 节的第 0 帧，按 KiB 代入

```text
9,712,576 + 4,593,060 + 14,266,676 + 4,944,316 − 32,476,308
= 1,040,320 KiB ≈ 1,016 MiB
```

4 组采样的 142 帧均得到相同的扣减量。第 0 帧中，文件页和可回收内核内存的一半都大于算例中的 `W`，等式右侧可按 `P + 2W` 计算。在第 4 节假定的分区和保护比例下，`S=10` 时约为 482 MiB，`S=40` 时约为 1,016 MiB。

在这些假设下，`S=40` 的估算与采样吻合。但 `min`、保护比例和分区大小也影响结果，无法凭这一项唯一确定系数。水位变化还会改变 `MemAvailable` 的扣减量。即使调参后只是把一部分文件页释放为空闲页，`MemAvailable` 也未必保持不变。

### 6.4 现场摘要中的 12 条杀进程记录

据现场摘要，2026-11-20 14:08:27 起约 130 ms 内，lmkd 连续记录了 12 条终止请求。目标进程的 `oom_score_adj` 为 905–955，选择下限为 701，原因码均为 8。同期 `MemFree` 约 0.30–0.38 GiB，`Cached` 约 11.9 GiB，`MemAvailable` 约 16.1–17.3 GiB，内存 PSI 的 `full` 显示为 0。上述 PolarisGUI 归档未覆盖这次事件，现场也缺少逐条原始日志和同一时刻的分区快照。

**为什么可用内存仍有十几 GiB？** 若现场版本采用同一套原因编码和新策略，`rsn=8` 表示 lmkd 判定非 CMA 空闲量低于聚合 `low`。`MemAvailable` 包含部分可回收内存，`LOW_MEM` 的水位判断只比较 `MemFree − CmaFree`。按第 5 节算例，即使 `MemFree` 为 0.38 GiB（约 389 MiB），扣除 `CmaFree` 后也低于 394.25 MiB。现场摘要与这种情况相符，实际门槛仍需当时的 `zoneinfo` 确认。

**130 ms 内是否已有 12 个进程退出？** `kill_one_process()` 在终止请求成功提交后就写入 `killinfo`，此时进程可能尚未退出。lmkd 可在发起终止请求后采用 10 ms 的短轮询，等待进程退出通知时也会暂停轮询。仅凭记录条数，无法确定 12 个进程的退出时刻、释放了多少内存，或发生了几次独立的 PSI 触发。

**`full` 显示为 0 能否排除内存停顿？** `some` 统计至少一个任务因内存压力停顿的时间，`full` 统计所有非空闲任务同时停顿的时间。Polaris 的 `psi.mf` 记录 `full avg10`，只保留两位小数。作为独立例证，第 6.1 节的 32 帧中，`full avg10` 始终为 0.00，`full total` 却从 13,709 增到 13,754 µs。显示 0.00 仍可能有短暂停顿，也不能排除 `some` 触发的压力事件。

复核单次事件时，Polaris 的 `LmkKillinfoParser.cpp` 中有三组字段可与原始 `killinfo` 对照。

| 字段 | 含义与用途 |
| --- | --- |
| `oa`、`moa`、`rsn` | 分别表示目标进程的 `oom_score_adj`、本次允许的最低值和终止原因 |
| `mem.fr`、`mem.cm`、`mem.ca` | `MemFree`、`CmaFree`、`Cached`，单位为 KiB。用前两者之差比对水位。`MemAvailable` 需另外对齐内存采样 |
| `ts`、`wk.e`、`wk.p`、`wk.c` | `ts` 只有秒级精度。用原始事件时间戳核对 130 ms 窗口，再按距压力事件的时长、距上次唤醒的时长和事件后的唤醒次数分组 |

## 7. 在目标车上验证回收策略

### 7.1 采集配置与水位快照

在主机上将 `GVM` 设为目标 Android 虚拟机的 ADB 序列号。确认设备允许读取相关内核接口。在同一测试场景开始和结束时各执行一次下面的命令，每次使用独立目录保存快照。对照系统属性和 sysctl 读数，区分脚本基值与当前生效值。

```bash
snapshot=$(mktemp -d "./gvm-memory.XXXXXX")
echo "快照目录 $snapshot"
adb -s "${GVM:?请先设置目标 Android 的 ADB 序列号}" shell '
date
cat /proc/uptime
echo "page_bytes $(getconf PAGESIZE)"
for name in min_free_kbytes watermark_scale_factor watermark_boost_factor \
            lowmem_reserve_ratio swappiness vfs_cache_pressure; do
    echo "$name=$(cat /proc/sys/vm/$name)"
done
getprop | grep -E "extra_free_kbytes|watermark_scale_factor|min_free_kbytes|ro.lmk[.]|lmkd_native"
cat /sys/kernel/mm/lru_gen/enabled
cat /proc/zoneinfo /proc/buddyinfo /proc/meminfo /proc/swaps
cat /proc/pressure/memory /proc/vmstat
cat /proc/uptime
' > "$snapshot/memory.txt"
adb -s "$GVM" logcat -b events -v epoch -d -s killinfo > "$snapshot/killinfo.txt"
```

`zoneinfo` 中的水位和保护量按页计。以下命令在同一终端中读取刚保存的快照，按实际页大小复算 `F` 和三个聚合水位。各文件按顺序读取，`/proc/uptime` 的两次读数标出采集窗口。比对某次终止请求时，优先从该条 `killinfo` 取空闲量和 CMA 空闲量，并注意 lmkd 的水位缓存可能尚未更新。

```bash
awk '
$1=="page_bytes" { page_mib=$2/1048576 }
/^Node [0-9]+, zone/ { zone=$4; present=0 }
$1=="min"     { mn=$2 }
$1=="low"     { lo=$2 }
$1=="high"    { hi=$2 }
$1=="present" { present=$2 }
$1=="protection:" && present {
    gsub(/[(),]/, " ")
    p=0
    for (i=2; i<=NF; i++) if ($i+0>p) p=$i+0
    printf "%s min=%d low=%d high=%d protection_max=%d pages\n", zone,mn,lo,hi,p
    min_sum+=mn+p; low_sum+=lo+p; high_sum+=hi+p; zones++
}
$1=="MemFree:" { free_kb=$2; got_free=1 }
$1=="CmaFree:" { cma_kb=$2; got_cma=1 }
END {
    if (!page_mib || !zones || !got_free || !got_cma) { print "Incomplete GVM snapshot"; exit 1 }
    printf "MiB  F=%.2f  T_min=%.2f  T_low=%.2f  T_high=%.2f\n", \
           (free_kb-cma_kb)/1024,min_sum*page_mib,low_sum*page_mib,high_sum*page_mib
}' "$snapshot/memory.txt"
```

### 7.2 对比后台回收、前台停顿和进程退出

在同一软件版本上，分别用原配置和候选配置重复导航启动、地图缩放和多屏切换。保持启动后的等待时间、后台应用和缓存冷热状态一致。每轮先核对实际生效的水位，再计算同一次启动内各项累计计数的增量（Δ）。

首尾快照能反映一段时间内发生了多少回收。要判断回收是否提前、前台线程等了多久，还需在 Perfetto 中采集内核的 `vmscan` 和调度事件，并将它们与应用操作对齐。

| 要验证的问题 | 观测量 | 判读方法 |
| --- | --- | --- |
| 后台回收是否提前 | `mm_vmscan_wakeup_kswapd`、`mm_vmscan_kswapd_wake`、`mm_vmscan_kswapd_sleep` | 分开标记唤醒请求、开始回收循环和重新休眠的时刻，对比它们相对于同一应用操作的时间 |
| 扫描是否有效 | `Δpgscan_kswapd`、`Δpgsteal_kswapd`、`kswapd0` CPU 时间 | 扫描页数非零时，计算回收页数与扫描页数之比，并比较 CPU 开销 |
| 前台线程停顿是否缩短 | `Δallocstall_*`、`Δpgscan_direct`、`mm_vmscan_direct_reclaim_begin` 和 `mm_vmscan_direct_reclaim_end`、PSI `total` 增量 | 按线程配对直接回收事件，核对回收区间与卡帧、启动延迟的重叠情况 |
| 回收代价是否增加 | `Δworkingset_refault_file`、`Δpswpin`、`Δpswpout`、存储读写量和应用重启次数 | 分别检查页缓存抖动（page cache thrashing）、匿名页换入换出和应用冷启动（cold start） |
| lmkd 是否更早介入 | `killinfo`、进程退出事件及对应的内存采样 | 按原因比较终止请求的次数和时刻。单独标记进程实际退出的时间，避免把退出时释放的内存算给 `kswapd` |

若调参的目标是降低前台延迟，应比较同一场景下直接回收的持续时间、卡帧次数和启动耗时的第 99 百分位数（99th percentile，P99）。若只有空闲量上升，前台停顿没有缩短，反而出现更多文件重读或应用重启，就缺少继续提高水位系数的依据。

## 8. 源码索引

### 8.1 Linux 内核

内核目录为 `vendor/kernel_platform/common/`，提交为 `0dc9bba9e`。Guest 的构建配置保存在 `vendor/kernel_platform/out/msm-kernel-autogvm-perf/dist/.config`。

| 文件 | 关键入口 |
| --- | --- |
| `arch/arm64/mm/init.c` | `zone_sizes_init()` 划分物理内存区间 |
| `mm/page_alloc.c` | `get_page_from_freelist()`、`__zone_watermark_ok()`、`__alloc_pages_slowpath()` 处理分配请求 |
| `mm/page_alloc.c` | `__setup_per_zone_wmarks()`、`setup_per_zone_lowmem_reserve()`、`calculate_totalreserve_pages()` 计算水位和保留量 |
| `mm/vmscan.c` | `wakeup_kswapd()`、`balance_pgdat()`、`pgdat_balanced()` 控制唤醒和节点平衡，`lru_gen_shrink_node()`、`should_abort_scan()` 控制扫描 |
| `mm/khugepaged.c`、`mm/show_mem.c` | `set_recommended_min_free_kbytes()` 计算透明大页所需的建议下限，`si_mem_available()` 估算可用内存 |
| `include/trace/events/vmscan.h` | 定义后台回收和直接回收的跟踪事件 |

### 8.2 Android 与 Polaris

下表路径相对于 8397 工程的 `code/` 目录。lmkd 对应提交 `6591d1e`。

| 目录 | 关键入口 |
| --- | --- |
| `vendor/vendor/qcom/proprietary/kernel-scripts/` | `gen5/init.kernel.post_boot.sh`、`init.qti.kernel.rc` 中的内存参数设置 |
| `qssi/frameworks/base/` | `services/core/java/com/android/server/am/ProcessList.java` 中的 `updateOomLevels()` 计算显示缓冲余量 |
| `qssi/system/core/` | `rootdir/init.rc` 触发 `init/extra_free_kbytes.sh` |
| `qssi/system/memory/lmkd/` | `lmkd.cpp` 中的 `calc_zone_watermarks()`、`get_lowest_watermark()`、`__mp_event_psi()`、`kill_one_process()` 和 `killinfo_log()`，以及 `statslog.h` 中的原因编码 |
| 厂商源码中的 `system/polaris/native/` | `proc_mem_sampler/src/proc_mem_sampler.c` 采集内存数据，`monitor/src/monitors/logevent/parsers/lmk/LmkKillinfoParser.cpp` 解析终止请求 |

PolarisGUI 工程的 `src/domains/process-mem-sampling/parser.ts` 定义了 `samples.tsv` 各列的解析方式。
