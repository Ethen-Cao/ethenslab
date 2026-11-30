+++
date = '2026-11-13T18:00:00+08:00'
draft = false
title = 'dumpsys procstats 实现机制与使用技巧'
url = "/android-dev/perf-stab/procstats/"
categories = ["Android 系统框架"]
+++

`dumpsys procstats` 是 system_server 里 `ProcessStatsService` 的调试入口（binder 服务名就是 `procstats`）。它不抓 trace、也不做瞬时快照，而是把每个应用进程在“进程状态 × 内存档位 × 屏幕状态”下的运行时长，以及 PSS/USS/RSS 采样，累计成一组固定大小的“时间账本”，周期性落盘到 `/data/system/procstats/`。

本文基于 8397 QSSI 源码（`qssi/frameworks/base`，Android 16 / SDK 36）走读；文中的输出样例仅用于展示格式，字段定义和行为以 8397 源码为准。结论先行：

1. **事件驱动记时长**：进程状态时长由 AMS 的 OOM adj 计算流程驱动，状态一变就结算上一段时长，不记录逐次事件。
2. **固定桶模型**：16 个进程状态 × 8 个“内存档位+屏幕状态” = 128 个桶，每个桶只存累计时长和 PSS 统计量，存储量与运行时长无关。
3. **分级采样 PSS**：按进程状态决定采样间隔（Top 1 分钟、Cached 10 分钟、最长 1 小时），不是持续采集。
4. **3 小时一个周期**：约 30 分钟增量写盘，约 3 小时提交一次并开新周期，最多保留 8 个历史文件，因此默认能回看的历史约 24 小时。
5. **百分比不是 CPU**：`TOTAL: 100%` 表示该进程在该状态上占了整个统计窗口的墙钟时间，不是 CPU 占用率；多个进程可以同时 100%。

---

## 1. procstats 在系统中的位置

### 1.1 服务注册与调用链

AMS 启动时会创建 `ProcessStatsService`，并把它注册为 binder 服务 `procstats`：

- `ActivityManagerService.setSystemProcess()`：
  `ServiceManager.addService(ProcessStats.SERVICE_NAME, mProcessStats)`（`ActivityManagerService.java:1972`）
- 服务名常量：`ProcessStats.SERVICE_NAME = "procstats"`（`ProcessStats.java:70`）
- 数据目录：`new ProcessStatsService(this, new File(systemDir, "procstats"))`，`systemDir` 来自 `SystemServiceManager.ensureSystemDir()`，实际为 `/data/system/procstats`（`ActivityManagerService.java:2524-2531`）

`dumpsys procstats` 走的是 `Binder.dump()`，最终进入 `ProcessStatsService.dump()`（`ProcessStatsService.java:930`）。除此之外，还有几条消费通道：

| 消费方 | 入口 | 用途 |
| --- | --- | --- |
| `dumpsys procstats` | `ProcessStatsService.dump()` | 文本 / CSV / checkin / proto |
| 设置 → 开发者选项 → 内存使用情况 | `IProcessStats.getStatsOverTime()`（`packages/apps/Settings/.../ProcStatsData.java`） | 3h/6h/12h/24h 内存视图 |
| statsd | `IProcessStats.getCommittedStatsMerged()`（`StatsPullAtomService.java:3251-3290`） | 周期拉取已提交数据，产出 `PROC_STATS` 等 atom |
| system_server 内部 | `ProcessStatsInternal.getUidProcStateStatsOverTime()` | 按 UID 汇总状态时长 |

`IProcessStats.aidl` 暴露的接口不多，核心是 `getCurrentStats()`、`getStatsOverTime(minTime)`、`getCommittedStatsMerged()`、`getCurrentMemoryState()` 和 `getMinAssociationDumpDuration()`。数据读写接口要求 `PACKAGE_USAGE_STATS` 权限；`getCurrentMemoryState()` 和 `getMinAssociationDumpDuration()` 不设该限制。

### 1.2 它解决什么问题

Android 里常见的几个问题：

- 某个应用是不是长期赖在后台？
- 它大部分时间处在 Top、Service 还是 Cached？
- 同一版本在 3 小时和 24 小时窗口里的 PSS 是否持续上涨？
- 是谁把它拉起来的（谁 bind 了它的 Service/Provider）？
- 系统内存紧张时，各类进程分别占了多少内存？

这些问题都需要“跨小时、按状态、按进程”的账本，而不是某一刻的 `meminfo`。procstats 就是这本账。它的代价是精度粗：只有累计时长和采样统计，没有时间线顺序。

### 1.3 与其它工具的分工

| 工具 | 回答的问题 | 时间尺度 |
| --- | --- | --- |
| `dumpsys procstats` | 谁在什么状态待了多久、PSS 趋势如何 | 小时～天 |
| `dumpsys meminfo` | 此刻内存具体花在哪 | 瞬时 |
| `dumpsys cpuinfo` / `top` | 此刻谁在耗 CPU | 秒～分钟 |
| `dumpsys batterystats` | UID 的功耗、CPU、唤醒账 | 小时 |
| Perfetto / trace | 精确的调度、锁、唤醒时序 | 毫秒～秒 |
| lmkd 日志 | 内存压力与杀进程事件 | 事件级 |

procstats 擅长“定位嫌疑对象”，不擅长“解释某一刻为什么卡”。定位到嫌疑进程后，再上 meminfo、Perfetto 或 lmkd。

---

## 2. 数据模型：一本 128 个桶的时间账本

### 2.1 三个维度与桶的编码

procstats 把“进程在什么状态下运行”拆成三个维度：

- **进程状态**：`STATE_*`，16 档（`ProcessStats.java:81-98`）
- **内存档位**：`ADJ_MEM_FACTOR_NORMAL/MODERATE/LOW/CRITICAL`，4 档（`ProcessStats.java:131-135`）
- **屏幕状态**：`ADJ_SCREEN_OFF/ADJ_SCREEN_ON`（`ProcessStats.java:137-139`）

编码方式是相加后乘状态数：

```
bucket = (screenState + memFactor) * STATE_COUNT + procState
```

屏幕打开时 `screenState = ADJ_SCREEN_ON = 4`，所以“屏幕 + 内存”共有 `ADJ_COUNT = 8` 种组合；再乘 16 个进程状态，共 **128 个桶**。`ProcessState.dumpProcessState()` 里就是按这个公式取桶的（`ProcessState.java:987`）。

```mermaid
flowchart TD
    A["进程状态 16 档<br/>STATE_PERSISTENT … STATE_FROZEN"] --> D["桶编号<br/>(screen + memFactor) × 16 + procState"]
    B["内存档位 4 档<br/>Normal / Moderate / Low / Critical"] --> D
    C["屏幕状态 2 档<br/>Off / On（On 加 4）"] --> D
    D --> E["128 个累计桶<br/>每桶：时长 + PSS 统计"]
```

### 2.2 16 个进程状态

`STATE_*` 不是直接照搬 `ActivityManager.PROCESS_STATE_*`，而是做了归并。映射表在 `ProcessState.java:84-105`（`PROCESS_STATE_TO_STATE`）。

| 值 | 常量 | dump 标签 | CSV 名 | 含义 |
| --- | --- | --- | --- | --- |
| 0 | `STATE_PERSISTENT` | `Persistent` | `pers` | 常驻进程（含 PERSISTENT_UI） |
| 1 | `STATE_TOP` | `Top` | `top` | 前台顶层（含 TOP_SLEEPING） |
| 2 | `STATE_BOUND_TOP` | `Bnd Top` | `btop` | 被 Top 进程绑定 |
| 3 | `STATE_FGS` | `Fgs` | `fgs` | 前台服务 |
| 4 | `STATE_BOUND_FGS` | `Bnd Fgs` | `bfgs` | 被前台服务绑定 |
| 5 | `STATE_IMPORTANT_FOREGROUND` | `Imp Fg` | `impfg` | 重要前台 |
| 6 | `STATE_IMPORTANT_BACKGROUND` | `Imp Bg` | `impbg` | 重要后台（含 TRANSIENT_BACKGROUND） |
| 7 | `STATE_BACKUP` | `Backup` | `backup` | 备份 |
| 8 | `STATE_SERVICE` | `Service` | `service` | 后台服务 |
| 9 | `STATE_SERVICE_RESTARTING` | `Service Rs` | `service-rs` | 有启动服务但进程当前不在运行 |
| 10 | `STATE_RECEIVER` | `Receiver` | `receiver` | 广播接收 |
| 11 | `STATE_HEAVY_WEIGHT` | `Heavy Wgt` | `heavy` | 重量级后台 |
| 12 | `STATE_HOME` | `(Home)` | `home` | Home 进程 |
| 13 | `STATE_LAST_ACTIVITY` | `(Last Act)` | `lastact` | 上一个 Activity |
| 14 | `STATE_CACHED` | `(Cached)` | `cached` | 缓存（含 CACHED_ACTIVITY/CLIENT/RECENT/EMPTY） |
| 15 | `STATE_FROZEN` | `Frozen` | `frzn` | 被 Cached App Freezer 冻结 |

两个容易误读的点：

- `PROCESS_STATE_TOP_SLEEPING` 被并入 `Top`，所以“Top 100%”不一定代表屏幕亮着一直在前台。
- `CACHED_*` 四种状态全部并入 `Cached`，无法从 procstats 区分“缓存 Activity”与“空进程”。

### 2.3 对象关系

`ProcessStats` 是根对象，挂了三张主表（`ProcessStats.java:202-253`）：

```mermaid
flowchart LR
    PS["ProcessStats"] --> PKG["mPackages<br/>package → uid → version → PackageState"]
    PS --> PROC["mProcesses<br/>processName → uid → ProcessState"]
    PS --> UID["mUidStates<br/>uid → UidState"]
    PS --> MEM["mMemFactorDurations[8]<br/>mSysMemUsage"]
    PKG --> P1["PackageState<br/>mProcesses / mServices / mAssociations"]
    P1 --> PS1["ProcessState<br/>mDurations + mPssTable"]
    PROC --> PS1
    UID --> U1["UidState<br/>该 UID 所有进程中的最好状态"]
```

几个关键设计：

- **`ProcessState` 按 (processName, uid) 建**，不按包名。一个进程宿主多个包时，会有一个“common process”加若干“per-package clone”；dump 里显示为 `(multi, N entries)`，单包进程显示 `(unique, N entries)`。
- **`PackageState` 按 (package, uid, versionCode) 建**。应用升级后版本号变化，历史会分成不同条目，不会混在一起。所以 dump 行尾的 `/ v34` 不是装饰，是统计分组键。
- **`UidState` 取该 UID 下所有进程里“最好”的状态**（数值最小），用于 `--section uid` 和 `getUidProcStateStatsOverTime()`（`UidState.java:89-107`）。
- **`ServiceState` / `AssociationState`** 分别记服务组件的 started/bound/executing 次数与时长，以及“谁把谁拉起来/保活”的关联来源。

### 2.4 稀疏表怎么存

每个 `ProcessState` 有两张逻辑表：

- `DurationsTable`：每个桶 1 个 long，累计运行时长
- `PssTable`：每个桶 10 个 long，依次是采样次数、PSS min/avg/max、USS min/avg/max、RSS min/avg/max（`ProcessStats.java:100-110`）

底层都放在 `SparseMappingTable` 里：按 4096 个 long 一块申请数组，key 里同时编码“第几块 + 块内偏移”（`SparseMappingTable.java:50`）。这样空桶不占空间，128 个桶也不会为每个进程都开满数组。

### 2.5 PSS/USS/RSS 怎么合并

`PssTable.mergeStats()` 不是简单算术平均，而是维护 `count / min / avg / max`：

- `min = min(oldMin, newPss)`
- `max = max(oldMax, newPss)`
- `avg = (oldAvg × oldCount + newPss × newCount) / (oldCount + newCount)`

因此 dump 里的 `min-avg-max` 是**采样统计**，不是瞬时峰值，也不是时间加权峰值。`over N` 是这个状态桶累计的采样次数。

`ProcessState.addPss()` 还有一个 30 秒去重：同一 combined state 下，`always=false` 的重复查询会被丢弃（`ProcessState.java:626-633`）。AMS 内部采样通常传 `always=true`，所以这条主要影响外部主动查询。

---

## 3. 采集机制

### 3.1 状态时长：事件驱动

进程状态不是定时轮询的，而是挂在 AMS 的 OOM adj 计算流程上。一次状态变化的主路径：

```mermaid
sequenceDiagram
    participant OOM as OomAdjuster
    participant AMS as ActivityManagerService
    participant PPR as ProcessProfileRecord
    participant PS as ProcessState
    participant T as DurationsTable

    OOM->>OOM: applyOomAdjLSP()<br/>发现 curProcState 变化
    OOM->>AMS: setProcessTrackerStateLOSP(proc, memFactor)
    AMS->>PPR: setProcessTrackerState(reportedProcState, memFactor)
    PPR->>PS: setState(procState, memFactor, now, pkgList)
    PS->>PS: PROCESS_STATE_TO_STATE[procState] + memFactor×16
    PS->>T: commitStateTime(now)<br/>addDuration(旧桶, now - mStartTime)
    PS->>PS: mCurCombinedState = 新桶；通知 UidState
```

关键代码：

- OOM adj 中状态变化后调用 `setProcessTrackerStateLOSP()`（`OomAdjuster.java:2243-2249`，`ActivityManagerService.java:15491-15494`）
- `ProcessProfileRecord.setProcessTrackerState()` 过滤 `PROCESS_STATE_NONEXISTENT` 后转给 `ProcessState.setState()`（`ProcessProfileRecord.java:540-554`）
- `ProcessState.setState()` 做 20 档到 16 档的映射，并加上内存档位偏移（`ProcessState.java:456-465`）
- `setCombinedStateIdv()` 结算旧状态时长、更新 `UidState`（`ProcessState.java:490-514`）
- `commitStateTime()` 把 `now - mStartTime` 累加进 `DurationsTable`（`ProcessState.java:520-536`）

这条路径决定了 procstats 的粒度：状态切换只在 OOM adj 流程里被捕获，累计时长则在下一次状态切换、写盘或 dump 时按 `now` 结算。因此它适合小时级统计，不适合毫秒级时序分析。设备完全空闲时，写盘/commit 可能推迟，但已经发生的状态切换不会丢失。

时间基准是 `SystemClock.uptimeMillis()`，即**深度睡眠/STR 期间不计时**。统计周期同时还记录了 `elapsedRealtime` 的起止（`ProcessStatsService.java:289-290`），两者之差就是挂起时间。`--details` 输出里的 `Total uptime` 与 `Total elapsed time` 就是这两个口径。

### 3.2 内存档位与屏幕状态

内存档位由 `AppProfiler.updateLowMemStateLSP()` 计算（`AppProfiler.java:1343-1370`）：

- 如果内核支持 PSI 且 `LowMemDetector` 可用，直接用 `/proc/pressure/memory` 的压力等级；
- 否则退化为按 cached/empty 进程数对照 `TRIM_CRITICAL_THRESHOLD` / `TRIM_LOW_THRESHOLD` 分档；
- 允许档位“变好”，但变差要满足 `mAllowLowerMemLevel` 且进程总数下降，避免抖动（`AppProfiler.java:1384-1390`）。

算出的 `memFactor` 会传给 `ProcessStatsService.setMemFactorLocked()`（`ProcessStatsService.java:184-220`）：

- 屏幕亮着时 `memFactor += ADJ_SCREEN_ON`（即 +4）；
- 结算上一段 `mMemFactorDurations`，切换当前档位；
- 同步更新所有 `ServiceState` 的内存档位。

屏幕状态来自 `mAtmInternal.isSleeping()` 的反面。CTS/调试可以用 `--pretend-screen-on/off` 注入，但它只影响下一次 `setMemFactorLocked()` 之后的记账，不会改写历史数据。

`mMemFactorDurations` 是所有百分比的分母。`Run time Stats:` 里打印的就是这 8 个档位的累计时长。

### 3.3 PSS 采样节拍

PSS 由 `AppProfiler` 在后台线程按需采集，不是每秒轮询。采样间隔由 `ProcessList.computeNextPssTime()` 决定（`ProcessList.java:1511-1544`），核心逻辑：

1. 把 `ActivityManager.PROCESS_STATE_*` 归并成 5 类内存状态：persistent / top / important / service / cached（`ProcessList.java:1381-1402`）。
2. 区分“首次进入该状态”和“同状态保持”，选不同的间隔表。
3. 同状态重复采样时，间隔按 1.5 倍递增，最长 60 分钟（`PSS_MAX_INTERVAL`）。
4. 还要满足距状态变化的最小安全时间（`PSS_MIN_TIME_FROM_STATE_CHANGE = 15s`，测试模式 10s）。

关键的间隔值（`ProcessList.java:1320-1362`）：

| 状态类 | 首次（亮屏） | 同状态（亮屏） | 首次（息屏） |
| --- | --- | --- | --- |
| Persistent | 30s | 10min | 1min |
| Top | 10s | 1min | 20s |
| Important / Background | 20s | 10min | 30s |
| Service | 20s | 5min | 30s |
| Cached | 20s | 10min | 1min |

另外还有两条兜底：

- `PSS_ALL_INTERVAL = 20min` 是常规全量扫描的最小间隔；commit、开机完成后和测试模式会以 `always=true` 强制触发，不受此限制（`AppProfiler.java:1258-1298`）。
- 每次 commit 后调用 `scheduleRequestPssAllProcs(true, false)`，让新周期一开始就有全量 PSS 基线（`ProcessStatsService.java:298-326`）。

单次采样通过 `Debug.getPss(pid, ...)` 读取 smaps，拿到 PSS/USS/RSS（部分平台还有 swapPss）。采样成本不低，所以：

- 冻结进程只采一次 PSS，之后跳过（`ProcessCachedOptimizerRecord.skipPSSCollectionBecauseFrozen()`）；
- `APP_PROFILER_PSS_PROFILING_DISABLED` 打开时会关闭 PSS 采集；
- `PSS collection stats:` 段会打印各类采样次数和累计耗时，可用来判断数据质量和开销。

### 3.4 系统内存与碎片

系统级内存通过 `ProcessStatsService.addSysMemUsageLocked()` 写入（`ProcessStatsService.java:228-231`），数据来自 `MemInfoReader`：

- Cached
- Free
- ZRam
- Kernel
- Native（非应用进程的 RSS 总和）

每个内存档位桶维护 min/avg/max 和样本数（`SysMemUsageTable`）。dump 的 `Memory usage:` 段就是按时间加权平均算出来的。

另外，每次 reset 会解析 `/proc/pagetypeinfo`，记录各 node/zone/页类型的可用页数（`ProcessStats.java:685-717`）。这就是 `--details` / `-a` 末尾的 `Available pages by page size:`，用于观察内存碎片，不是进程级数据。

### 3.5 服务与关联

- **Service**：`ServiceState` 按包 + 组件名记录 started / bound / executing 的次数和时长。`--details` 里的 `Svc ...` 段就是它。
- **Association**：`AssociationState` 记录“谁在依赖这个进程/组件”。例如应用 A bind 了应用 B 的 Service，B 的 dump 里会出现 `<- A` 的来源行，包含 total/active 次数和时长。
- 关联统计在每轮 OOM adj 计算结束后统一更新：`updateTrackingAssociationsLocked(mAdjSeq, nowUptime)`（`OomAdjuster.java:930-933`，`ProcessStats.java:1519-1563`）。
- 写入 statsd 时还有最短时长门槛 `MIN_ASSOC_LOG_DURATION`，默认 5 分钟（`ActivityManagerConstants.java:1030`，`ProcessStatsService.java:699-702`）。

这部分对“后台保活/互相拉起”排查很有用，但默认 summary 不显示，需要 `--details` 或 `--full-details`。

### 3.6 Frozen 状态

在 8397 这一版（Android 16）中，Cached App Freezer 冻结的进程会单独记到 `STATE_FROZEN`：

- `ProcessProfileRecord.onProcessFrozen()` / `onProcessUnfrozen()` 转发给 `ProcessState`（`ProcessProfileRecord.java:241-260`）
- `ProcessState.onProcessFrozen()` 保存原状态，改成 `STATE_FROZEN + memFactor × 16`（`ProcessState.java:430-446`）
- dump 的 summary 不打印 Frozen，且 `TOTAL` 只统计非 Cached 状态（`NON_CACHED_PROC_STATES`，`ProcessStats.java:156-161`），所以纯 Frozen/Cached 进程默认不可见。

---

## 4. 持久化与提交

### 4.1 内存快照 → Parcel

落盘不是 protobuf，而是 **Parcel 序列化后的原始字节**：

- `ProcessStats.writeToParcel()` 先写魔数 `0x50535454`、`PARCEL_VERSION = 41`、各维度计数（`ProcessStats.java:862-871`）
- 然后把所有正在运行的进程时长结算到 `now`（`commitStateTime(now)`）
- 再写时间周期、PSS 计数、系统内存、UID、进程、包、服务、关联、碎片信息
- 写入时用 `AtomicFile.startWrite()/finishWrite()`，失败走 `failWrite()`（`ProcessStatsService.java:349-383`）

因此：

- `.bin` 文件不能直接用 `protoc` 解；`--proto` 是 dump 时**现场转换**成 protobuf。
- 跨 `PARCEL_VERSION` 的文件会被判定为 `bad version` 并忽略。OTA 或框架大版本变化后，旧文件读不出来是正常现象。
- `AtomicFile` 通过 `.bak` 做崩溃恢复；正常提交后 `.bak` 会被清理，写入中断不会留下半个文件。

### 4.2 30 分钟写、3 小时提交

两个常量决定节奏（`ProcessStats.java:74-79`）：

- `COMMIT_PERIOD = 3h`
- `COMMIT_UPTIME_PERIOD = 1h`
- 另外 `ProcessStatsService.WRITE_PERIOD = 30min`（`ProcessStatsService.java:75`）

触发点在每轮 OOM adj 计算的收尾（`OomAdjuster.java:924-933`）：

```
if (now > mLastWriteTime + 30min) {
    if (elapsedRealtime > periodStart + 3h &&
        uptimeMillis > periodStartUptime + 1h) {
        mCommitPending = true;
    }
    writeStateAsync();
}
```

`writeStateLocked()` 的行为（`ProcessStatsService.java:283-317`）：

1. 在 `mLock` 内、`mPendingWriteLock` 下把当前状态序列化成一个 `Parcel` 快照；
2. 如果是 commit：置 `FLAG_COMPLETE`、`resetSafely()`、切换到新周期文件、请求全量 PSS；
3. 非同步写交给 `BackgroundThread`，同步写（shutdown / `--write` / `--commit`）直接落盘。

两个实现层面的注意点：

- **序列化在 `mLock` 内完成**。统计对象很大时，commit 会让 AMS 的状态更新短暂等待；真正的文件 I/O 才在后台线程。
- **触发依赖 OOM adj 活动**，没有独立的定时器。设备完全空闲时，写盘和 commit 都可能推迟，周期会超过 3 小时。

### 4.3 文件命名与保留策略

- 目录：`/data/system/procstats/`
- 前缀：`state-v2-`
- 文件名：`state-v2-<yyyy-MM-dd-HH-mm-ss>.bin`，时间是周期开始时刻（`ProcessStatsService.java:72-73, 329-338`）
- 当前周期的文件会被反复重写（每次约 30 分钟）；commit 后新周期用一个新文件
- 已提交文件带 `FLAG_COMPLETE`，dump 里显示 `(complete)`
- 最多保留 `MAX_HISTORIC_STATES = 8` 个历史文件（`ProcessStatsService.java:71, 484-502`）
- `--checkin` 后文件改名为 `.bin.ci`，表示已 checkin；checkin 时默认跳过 `.ci`，但文件不会立即删除，等后续 trim

按 3 小时一个 commit 计算，8 个文件大约覆盖 24 小时。这就是 `AGGREGATED OVER LAST 24 HOURS:` 的由来，也是 Settings 里最长只给 24 小时的原因（`ProcessStatsBase.sDurations` 为 3h/6h/12h/24h）。

设备实测的形态（8 个历史文件 + 1 个当前文件，时间戳做抽象）：

```
state-v2-<T-24h>.bin   ← 最旧，索引 0
state-v2-<T-21h>.bin   ← 索引 1
...
state-v2-<T-3h>.bin    ← 最新已提交，索引 7
state-v2-<T>.bin       ← 当前周期（部分数据）
```

### 4.4 重启、关机与属性变化

- **开机不恢复当前周期**：`ProcessStatsService` 构造函数只创建新的 `ProcessStats(true)` 并指向新文件，不读取上次的当前文件（`ProcessStatsService.java:124-143`）。上次的 `.bin` 会作为历史文件参与 `getStatsOverTime()` 聚合。
- **正常关机**：`shutdown()` 置 `FLAG_SHUTDOWN` 并同步写盘（`ProcessStatsService.java:252-259`），dump 里显示 `(shutdown)`。
- **异常重启**：上次的当前文件仍是 partial 状态，下次聚合时会被当作历史文件读入，`period` 行显示 `partial`。
- **运行时库变化**：`persist.sys.dalvik.vm.lib.2` 变化会触发 `FLAG_SYSPROPS` 写盘（`ProcessStatsService.java:132-142`，`ProcessStats.java:661-672`）。

### 4.5 读取与聚合

`getStatsOverTime(minTime)`（`ProcessStatsService.java:726-796`）的逻辑：

1. 先序列化当前周期；
2. 如果当前周期时长 < `minTime`，从最新的历史文件开始，向前逐个读取并 `ProcessStats.add()`；
3. 直到累计时长够 `minTime` 或文件耗尽；
4. 通过 pipe 把合并后的 `Parcel` 返回。

`ProcessStats.add()`（`ProcessStats.java:294-423`）会：

- 按 (package, uid, version) 合并包状态；
- 按 (processName, uid) 合并进程状态；
- 累加 128 个桶的时长；
- 合并 PSS 表（保留 min/avg/max 语义）；
- 合并系统内存表；
- 累加各周期时长到 `mTimePeriodEndRealtime/Uptime`；
- 累加 `mNumAggregated`。

`--hours N` 请求的窗口是 `N × 3600 × 1000 - COMMIT_PERIOD/2`，即扣掉 1.5 小时（`ProcessStatsService.java:862-866`）。这是为了补偿 commit 的批量延迟，避免“要 3 小时却只拿到 2 小时”。

由于只有 8 个历史文件，`--hours 48` 不会报错，只会把现有文件全部聚合后返回，实际窗口仍是约 24～27 小时。看输出时要以 `Run time Stats` 里的实际 `TOTAL` 为准，而不是标题里的小时数。

### 4.6 statsd 通道

statsd 通过 `StatsPullAtomService.getStatsFromProcessStatsService()` 拉取：

- 调用 `getCommittedStatsMerged(lastHighWaterMark, REPORT_ALL, true, null, procStats)`（`StatsPullAtomService.java:3251-3290`）
- 只读取 high-water mark 之后的新 commit 文件，避免重复上报
- 合并结果通过 `ProcessStats.dumpAggregatedProtoForStatsd()` 转成 statsd 的 proto shard
- high-water mark 以文件形式保存在 `StatsPullAtomService` 自己的目录里，文件名带 atom tag

这条通道和 `dumpsys` 无关，但解释了为什么 procstats 的 commit 文件不能随便删：删了会导致 statsd 少一段数据。

---

## 5. dumpsys 输出怎么读

### 5.1 默认输出结构

不带参数时，输出固定三段（`ProcessStatsService.java:1357-1380`）：

```
CURRENT STATS:
  ... 当前周期摘要 ...
Run time Stats:
Memory usage:
PSS collection stats:

AGGREGATED OVER LAST 24 HOURS:
  ... 24 小时聚合摘要 ...
Run time Stats:
Memory usage:
PSS collection stats:

AGGREGATED OVER LAST 3 HOURS:
  ... 3 小时聚合摘要 ...
```

每一段的结构是：

1. 进程摘要行（按非 Cached 状态的总时长排序）；
2. `Run time Stats:` 屏幕/内存档位时长；
3. `Memory usage:` 时间加权内存构成；
4. `PSS collection stats:` 采样次数与耗时。

常用变体：

| 命令 | 输出 |
| --- | --- |
| `--current` | 只输出 CURRENT STATS |
| `--hours N` | 只输出 `AGGREGATED OVER LAST N HOURS`（会覆盖 `--current`） |
| `--last N` | 只输出某个已提交文件 |
| `--details` | 当前 + 24h + 3h，每段带 Per-Package Stats 和 Process summary |
| `--full-details` | 每段带完整按状态/PSS 明细，末尾只留 totals |
| `-a` | 完整明细 + 最近 `--max` 个已提交文件 + internal state + 碎片信息 |

### 5.2 进程摘要行

典型行：

```
* com.android.systemui / u0a221 / v34:
       TOTAL: 100% (168MB-176MB-189MB/127MB-135MB-148MB/266MB-272MB-285MB over 3)
    Persistent: 100% (168MB-176MB-189MB/127MB-135MB-148MB/266MB-272MB-285MB over 3)
```

字段含义：

- `* process / uid / vN`：进程名、UID（`u0a221` 表示用户 0、应用 UID 221）、版本号；
- `TOTAL: 100%`：该进程在**非 Cached/Frozen 状态**下的累计时长 / 整个统计窗口时长；
- 括号内三段：`PSS min-avg-max / USS min-avg-max / RSS min-avg-max`；
- `over 3`：该状态桶累计的 PSS 采样次数，不是小时数。

几个重要口径：

- 百分比是**墙钟时间占比**，不是 CPU 使用率。多个进程可以同时 100%。
- `TOTAL` 只算 `NON_CACHED_PROC_STATES`（`ProcessStats.java:156-161`），所以纯 Home/Cached/Frozen 的进程默认不出现。
- 只有时长占比 ≥ 0.005% 或有过 PSS 采样的状态才会打印（`ProcessState.java:1127`）。
- 如果百分比前出现 `*`，表示该子项时间超过了传入的总时间（聚合边界情况，见 `ProcessStats.java:2700-2703`）。

### 5.3 Run time Stats / Memory usage / PSS collection stats

`Run time Stats:` 是屏幕/内存档位的累计时长，`(running)` 表示当前仍在这个档位：

```
Run time Stats:
   SOn/Norm: +2h38m34s957ms (running)
      TOTAL: +2h38m34s957ms
```

`Memory usage:` 是按状态的时间加权平均 PSS，加上系统内存项：

```
Memory usage:
  Kernel : 512MB (8 samples)
  Native : 618MB (8 samples)
  Persist: 443MB (60 samples)
  Top: 348MB (6 samples)
  ...
  Cached: 268MB (31 samples)
  Cached : 1.0GB (8 samples)
  Free   : 86MB (8 samples)
  Z-Ram  : 605MB (8 samples)
  TOTAL  : 4.8GB
```

注意：

- 这是**时间加权平均**，不是当前占用；
- `Persist/Top/.../Cached:` 是进程 PSS 按状态归集；`Cached :/Free/Z-Ram` 是系统级内存。两者不是严格的加总关系，注意 `Cached` 与 `Cached `（带空格）是两类不同数据；
- `(N samples)` 是该类别的样本数，样本太少时数值只能做趋势参考。

`PSS collection stats:` 暴露采样开销：

```
PSS collection stats:
  Internal Single: 116x over +1s180ms
  Internal All Procs (Memory Change): 0x over 0
  Internal All Procs (Polling): 42x over +416ms
  External: 0x over 0
  External Slow: 0x over 0
```

如果 `Internal Single` 次数异常高、耗时很长，说明系统在频繁做单进程 PSS，可能与频繁状态变化或调试命令有关。

### 5.4 --details / --full-details

`--details` 会多出：

- 段首的 `Start time`、`Total uptime`、`Total elapsed time`、`partial/complete/shutdown/sysprops`、`Aggregated over`
- `System memory usage:`
- `Per-Package Stats:`

典型片段：

```
Per-Package Stats:
  * com.google.android.ext.services / u0a236 / v340818020:
      * Prc com.google.android.ext.services / u0a236 / v340818020:
             TOTAL: 100% (...)
           Bnd Fgs: 100% (...)
      * Svc android.ext.services.storage.CacheQuotaServiceImpl:
        Process: com.google.android.ext.services
            Running count 1 / time 0.00%
            Bound count 1 / time 0.00%
            Executing count 2 / time 0.00%
      * Asc android.ext.services.autofill.InlineSuggestionRenderServiceImpl:
        Process: com.google.android.ext.services
        Total count 1: time 100%
        <- system/1000 (android):
             Total count 1: time 100% (running)
```

读法：

- `Prc`：该包下的进程摘要（`--full-details` 下会展开成完整状态明细）；
- `Svc`：服务组件的 started/bound/executing 次数与时间占比；
- `Asc`：关联来源，`<- source` 表示谁在依赖它；
- `Process ... (multi, N entries)`：多包共享进程；`(unique, N entries)`：单包进程；
- `Total uptime` 与 `Total elapsed time` 的差值就是 STR/深度睡眠时间。

`--full-details` 不再打印全局 `Process summary`，而是在每个包下打印完整的状态明细和 PSS 行，适合精确定位某个状态的内存。输出会很大，建议配合包名过滤。

### 5.5 --proto / --checkin / --csv

**proto（推荐给工具链）**

```bash
adb exec-out dumpsys procstats --proto > procstats.pb
```

输出固定三段（`ProcessStatsService.java:1402-1421`）：

- `procstats_now`
- `procstats_over_3hrs`
- `procstats_over_24hrs`

schema 在 `frameworks/base/core/proto/android/service/procstats.proto`，根消息是 `android.service.procstats.ProcessStatsServiceDumpProto`。每一段是 `ProcessStatsSectionProto`，包含起止 realtime/uptime、runtime、status、可用页、`process_stats`、`package_stats`。

没有 schema 时可以先用 `protoc --decode_raw` 看结构；注意用 `adb exec-out`，不要用 `adb shell ... >`，否则二进制可能被换行转换破坏。

**checkin（给批处理）**

- `-c`：只把当前周期按 checkin 行格式打印，不碰历史文件；
- `--checkin`：打印所有未 checkin 的已提交文件，打印后把文件改名为 `.ci`。

checkin 行格式（`ProcessStats.java:2144-2265`）：

```
vers,5
period,2026-11-13-15-02-55,1542764552,1552398030,partial
config,libart.so
pkgproc,<pkg>,<uid>,<vers>,<proc>,<tag>:<duration>
pkgpss,<pkg>,<uid>,<vers>,<proc>,<tag>:<count>:<pssMin>:<pssAvg>:<pssMax>:<ussMin>:...
pkgrun,...
pkgsvc-run / pkgsvc-bound / pkgsvc-exec
proc,...
total,<adj tag>:<duration>,...
sysmemusage,...
weights,...
```

`--checkin` 有副作用：文件会被改名，后续 checkin 不再输出。生产环境不要随手执行。

**CSV（给表格）**

```bash
adb exec-out dumpsys procstats --csv \
  --csv-mem norm,mod,low,crit \
  --csv-proc top,fgs,service,cached \
  > procstats.csv
```

特点：

- 只统计**当前周期**，不能按 `--hours` 聚合；
- 制表符分隔（`DumpUtils.CSV_SEP = "\t"`）；
- 列名是 `<screen>-<mem>-<procstate>`，例如 `norm-top`、`crit-cached`；
- 值是毫秒；
- `,` 表示拆列，`+` 表示合并求和。例如 `--csv-screen on+off` 会把屏幕开关合并成一列；
- **默认只统计 `crit`（Critical）内存档位**（`ProcessStatsService.java:971`）。如果设备从未进入 Critical，输出只有表头。这是最常见的“CSV 没数据”原因。

`--csv-proc` 的合法名字以 `DumpUtils.STATE_NAMES_CSV` 为准（`DumpUtils.java:110-126`）：`pers,top,btop,bfgs,fgs,impfg,impbg,backup,service,service-rs,receiver,heavy,home,lastact,cached,frzn`。帮助文本里的 `fore/vis/precept/prev` 是旧名字，传进去会报 `invalid word`。

---

## 6. 使用技巧

### 6.1 快速体检

```bash
adb shell dumpsys procstats --current
```

看三件事：

1. 哪些进程 `TOTAL` 接近 100% 且状态是 `Persistent/Top/Service`——常驻嫌疑；
2. 哪些进程 PSS `max` 远高于 `avg`——可能有峰值或采样噪声；
3. `PSS collection stats` 的采样次数是否正常。

只想看当前还活着的进程：

```bash
adb shell dumpsys procstats --current --active
```

### 6.2 单应用定位

```bash
adb shell dumpsys procstats --details --current com.example.app
```

包名参数会自动打开 details 模式（`ProcessStatsService.java:1169-1177`），所以等价于 `--details` 加包名过滤。重点看：

- `Prc` 行：应用在 Top/Service/Cached 各占多久；
- `Svc` 行：哪个服务在跑、是 started 还是 bound；
- `Asc` 行：谁 bind 了它（`<-` 来源）；
- PSS `min-avg-max`：是否持续爬升。

如果只想看 3 小时窗口：

```bash
adb shell dumpsys procstats --hours 3 --details com.example.app
```

注意 `--hours` 和 `--current` 同时出现时，`--hours` 优先，`--current` 被忽略（`ProcessStatsService.java:1185-1233`）。

### 6.3 趋势对比

```bash
adb shell dumpsys procstats --hours 3
adb shell dumpsys procstats --hours 24
```

对比同一进程在两个窗口的：

- `TOTAL` 百分比：是否长期常驻；
- 状态分布：Top/Service/Cached 的占比变化；
- PSS `avg/max`：是否随时间上涨；
- `over N`：采样数是否足够支撑结论。

`--hours 24` 请求的是 22.5 小时（扣 1.5 小时 commit 余量），实际能拿到约 24 小时。`--hours 48` 不会报错，但最多还是约 24～27 小时。

### 6.4 导出 CSV

默认 CSV 只统计 Critical 内存，车机通常长期处于 Normal，所以经常只有表头。正确姿势：

```bash
adb exec-out dumpsys procstats --csv \
  --csv-mem norm,mod,low,crit \
  --csv-proc top,fgs,service,cached \
  > procstats.csv
```

如果要按屏幕状态拆列：

```bash
adb exec-out dumpsys procstats --csv \
  --csv-screen on,off \
  --csv-mem norm,mod,low,crit \
  --csv-proc top,fgs,service,cached \
  > procstats.csv
```

如果要把屏幕状态合并：

```bash
--csv-screen on+off
```

CSV 只有当前周期。要 24 小时数据，用 `--proto` 或 `--checkin`，或者定时抓取后自己合并。

### 6.5 查看历史提交

```bash
adb shell dumpsys procstats --last 7
```

索引是按时间升序排列的文件下标，**0 是最旧**。但 `--last 0` 不会进入历史分支（代码要求 `lastIndex > 0`），所以 0 实际不可达；`--last 1` 是第二旧的文件，不是最新的。

要按时间顺序看最近几个提交，用：

```bash
adb shell dumpsys procstats -a --max 3
```

`-a` 会打印最近 `--max` 个（默认 2 个）已提交文件，再打印当前周期。这是最实用的“回看最近几个 3 小时周期”的方式。

### 6.6 数据口径与坑

| 坑 | 说明 | 规避 |
| --- | --- | --- |
| 百分比当 CPU | 百分比是墙钟时间占比，不是 CPU | CPU 用 `dumpsys cpuinfo` / `top` |
| `over N` 当小时 | N 是 PSS 采样次数 | 看 `Run time Stats` 的实际时长 |
| 默认摘要看不到 Cached | `TOTAL` 只算非 Cached/Frozen | 用 `--csv --csv-proc cached,frzn` 或 `--full-details` |
| 默认 CSV 为空 | 只统计 Critical 内存 | 显式传 `--csv-mem norm,mod,low,crit` |
| `--csv-proc` 报 invalid word | 帮助文本用了旧状态名 | 用 `DumpUtils.STATE_NAMES_CSV` 里的名字 |
| `--last 1` 不是最新 | 索引从最旧开始，且 0 不可达 | 用 `-a --max 1` 看最新提交 |
| `--hours 48` 没数据 | 只保留 8 个历史文件 | 定期导出，或接受约 24 小时窗口 |
| `--reset` 无效 | 8397 这一版只在帮助里出现，解析器没有该分支 | 用 `--commit`（落盘后重置）或 `--clear`（全删） |
| `--start-testing` 清空统计 | 帮助文本说会清空，实际只开高频采样 | 需要清空时单独执行 `--clear` |
| `--checkin` 会改名 | 文件变成 `.ci`，后续 checkin 不再输出 | 只读场景用 `--last` 或 `--proto` |
| `--proto` 被换行破坏 | `adb shell ... >` 可能做 CRLF 转换 | 用 `adb exec-out` |

### 6.7 让数据立刻落盘

- `--commit`：把当前周期标记为 complete，同步写盘并重置，随后开新周期。适合“现在就要一份完整快照”。
- `--write`：把当前内存数据写盘，不主动重置；如果恰好到了提交点，会顺带完成一次 commit。
- `--clear`：删除当前和历史全部数据。会丢历史，慎用。
- `--read`：用当前周期文件覆盖内存中的统计。一般只在调试/测试时用。

`--commit` 会触发一次全进程 PSS 采样（`scheduleRequestPssAllProcs(true, false)`），在繁忙车机上会有短暂 CPU/IO 开销，不要高频循环执行。

### 6.8 高频采样做短时实验

默认 PSS 间隔是分钟级，抓短时峰值不够。测试模式会把间隔降到 3～15 秒（`ProcessList.java:1338-1365`）：

```bash
adb shell dumpsys procstats --start-testing
# 复现问题
adb shell dumpsys procstats --current --details
adb shell dumpsys procstats --stop-testing
```

注意：

- `--start-testing` 实际只调用 `AppProfiler.setTestPssMode(true)`，并不会像帮助文本说的那样清空统计（`ProcessStatsService.java:1136-1143`）；
- 测试模式只存在于内存，重启后失效；
- 高频采样有明显开销，只适合短时间实验。

### 6.9 长期监控

procstats 自己只保留约 24 小时，长期监控要靠外部采集：

```bash
# 每 3 小时抓一次 proto（建议用脚本 + 时间戳命名）
adb exec-out dumpsys procstats --proto > procstats_$(date +%Y%m%d_%H%M).pb
```

或者：

```bash
# 定期提交，再抓最新一个已提交周期 + 当前周期
adb shell dumpsys procstats --commit
adb shell dumpsys procstats -a --max 1
```

如果设备有 root，也可以直接拉 `/data/system/procstats/` 下的 `.bin`，但要注意 `PARCEL_VERSION` 必须与解析工具一致。更稳妥的方式是用 `--proto`，它的 schema 是稳定的。

### 6.10 车载 8397 场景建议

- **常电、多天运行**：内存账本每 3 小时滚动一次，最多 8 份。做泄漏复现时，务必定时导出，否则问题发生 24 小时后证据已经被 trim 掉。
- **STR 挂起**：procstats 的时长基于 `uptimeMillis`，STR 期间不计时；`--details` 里 `Total uptime` 与 `Total elapsed time` 的差值就是挂起时长。判断“睡了一夜后内存上涨”时，要区分“运行时长”与“墙钟时间”。
- **内存档位长期 Normal**：默认 CSV 只统计 Critical，车机上大概率没有数据。导出时必须显式指定 `--csv-mem norm,mod,low,crit`。
- **多屏/多用户**：procstats 的屏幕维度只有 on/off，没有具体 display；多用户通过 UID（`u0aXXX` / `u10aXXX`）和包名区分。
- **开机基线**：开机后先抓一次 `--hours 3`，稳定运行后再抓 `--hours 24`，对比同一进程同一版本的 PSS `avg/max` 和状态占比。若 `avg` 持续上涨且状态长期是 Service/Cached，结合 `dumpsys meminfo` 和 lmkd 日志排查泄漏或保活。
- **后台保活**：用 `--details <pkg>` 看 `Svc` 的 started/bound 次数和 `Asc <-` 来源，定位是谁在 bind、谁在发广播。
- **性能影响**：`dumpsys procstats` 的 CURRENT 段在 `mLock` 内格式化并写 pipe，输出很大时会短暂阻塞 AMS 状态更新；生产车机上避免高频、超大输出（如 `-a`）的轮询。

---

## 7. 局限

1. **不是时间线**：只保留累计时长，丢失状态切换顺序和精确时刻。
2. **写盘/提交依赖 OOM adj 活动**：没有独立定时器，设备完全空闲时写盘和 commit 会推迟，历史周期可能超过 3 小时。
3. **PSS 是稀疏采样**：`min/avg/max` 受采样间隔影响，短时峰值可能漏掉。
4. **只覆盖 AMS 管理的进程**：init 启动的原生守护进程、内核线程、部分 HAL 进程不在账本里。
5. **历史窗口短**：8 个 commit 文件，约 24 小时；依赖外部定期导出。
6. **格式不稳定**：`.bin` 是 Parcel，`PARCEL_VERSION` 变化后旧文件不可读。
7. **dump 有开销**：序列化和文本格式化会占用 `mLock`，大输出可能影响 system_server。

---

## 8. 源码索引

| 主题 | 文件 | 关键位置 |
| --- | --- | --- |
| 服务注册 / 数据目录 | `services/core/java/com/android/server/am/ActivityManagerService.java` | 1972、2524-2531 |
| 服务实现 / dump / 写盘 | `services/core/java/com/android/server/am/ProcessStatsService.java` | 62、71-75、124-143、239-250、283-383、484-502、930-1435 |
| 数据模型 / 序列化 / dump | `core/java/com/android/internal/app/procstats/ProcessStats.java` | 70-200、294-423、862-1023、1059-1130、1594-1977、2098-2265、2308-2390 |
| 单进程状态 / PSS | `core/java/com/android/internal/app/procstats/ProcessState.java` | 84-105、430-536、601-656、925-1141 |
| UID 聚合 | `core/java/com/android/internal/app/procstats/UidState.java` | 89-180 |
| 服务 / 关联 | `core/java/com/android/internal/app/procstats/ServiceState.java`、`AssociationState.java` | 全文件 |
| dump 格式化 / CSV 名 | `core/java/com/android/internal/app/procstats/DumpUtils.java` | 62-235、376-497 |
| 稀疏表 | `core/java/com/android/internal/app/procstats/SparseMappingTable.java` | 46-52、113-170 |
| 状态喂入 | `services/core/java/com/android/server/am/OomAdjuster.java` | 924-933、2243-2249 |
| 进程记录 | `services/core/java/com/android/server/am/ProcessProfileRecord.java` | 241-330、515-554 |
| 内存档位 | `services/core/java/com/android/server/am/AppProfiler.java` | 1258-1298、1343-1408 |
| PSS 节拍 | `services/core/java/com/android/server/am/ProcessList.java` | 1308-1450、1511-1544 |
| 关联时长门槛 | `services/core/java/com/android/server/am/ActivityManagerConstants.java` | 1030、2185-2187 |
| proto 定义 | `core/proto/android/service/procstats.proto` | 32-317 |
| statsd 拉取 | `services/core/java/com/android/server/stats/pull/StatsPullAtomService.java` | 3251-3353 |
| Settings 消费 | `packages/apps/Settings/src/com/android/settings/applications/ProcStatsData.java` | 64-83、338-339 |

---

## 9. 一句话总结

procstats 是一本按“进程状态 × 内存档位 × 屏幕状态”记账的低开销时间账本：状态时长来自 AMS 的 OOM adj 事件，PSS 来自按状态分级的稀疏采样，数据每 3 小时提交一次、只保留 8 份；`dumpsys procstats` 则把这本账按当前 / 3 小时 / 24 小时三种口径，翻译成人能读或机器能吃的格式。用它的关键不是背参数，而是记住三个口径：**时间占比、采样次数、保留窗口**。