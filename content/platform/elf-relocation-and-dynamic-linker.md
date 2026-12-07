+++
title = 'ELF 重定位机制与动态链接器加载期地址修正（Patching）基础'
date = '2026-12-07T08:35:00+08:00'
draft = false
description = '以结构化表格与交互式动态图系统梳理 ELF 重定位的核心作用、静态/动态重定位种类、ELF 节与段存储位置，以及 Android Bionic linker64 按页映射与地址重算写回（Patching）的完整机制。'
categories = ['构建、启动与安全']
tags = ['ELF', 'Relocation', 'Dynamic Linker', 'Bionic', 'AArch64', 'GOT', 'PLT', 'RELR', 'CoW']
ShowToc = true
+++

在现代 Linux 与 Android（AArch64）系统中，共享库（`.so`）和位置无关可执行文件（PIE）在编译生成静态 ELF 文件时，并不知道自己未来会被加载到进程虚拟地址空间的哪个基址，也不知道所依赖的外部库（如 `libc.so`）位于何处。**重定位（Relocation）** 是连接“编译期静态符号引用”与“运行期真实虚拟地址”的核心桥梁：编译器与静态链接器在 ELF 中留下结构化的“待填账单”（重定位表），由动态链接器（如 Android Bionic `linker64`）在程序加载阶段逐条解析、重算真实地址，并将结果写回（Patch）到对应的内存页槽位中。

---

## 一、交互式动态演示：从静态 ELF 文件到内存页映射与 Linker Patch

下方动态图完整演示了一个共享库 `libdemo.so` 从**磁盘静态 ELF 镜像**经 `mmap` 按 `4 KiB` 页映射到进程虚拟内存，再由 **`linker64` 解析 `PT_DYNAMIC` 重定位表、重算运行期地址、触发写时复制（CoW）修改目标内存页，最终通过 `RELRO` 锁死只读权限**的全过程。你可以逐步点击或自动播放，也可以随时切换 **ASLR 随机加载基址（`load_bias`）** 观察所有内存页地址与 8 字节小端指针如何联动重算。

<figure style="margin:1.25rem 0;">
  <figcaption style="margin-bottom:.55rem;font-size:.9rem;"><a href="../../diagrams/elf-relocation-linker-demo.html" target="_blank" rel="noopener">独立打开交互式动态演示：静态 ELF 页面加载与 Linker 重定位 Patch 全过程（新标签页）↗</a></figcaption>
  <iframe data-architecture-diagram="elf-relocation-linker-demo" src="../../diagrams/elf-relocation-linker-demo.html" title="静态 ELF 文件按页映射到内存及动态链接器执行重定位 Patch 的交互式动态图" loading="lazy" height="780" style="display:block;box-sizing:border-box;width:100%;border:1px solid var(--doc-rule,#dbe4df);border-radius:10px;background:transparent;"></iframe>
</figure>
<script src="../../diagrams/embed.js" defer></script>

---

## 二、为什么需要重定位？（核心作用对照表）

如果把指令和数据全部写成死地址，任何共享库冲突或地址随机化都会导致程序无法运行。重定位机制同时解决了以下四个层面的核心矛盾：

| 核心问题 | 没有重定位时的困境 | 重定位机制如何解决 | 对应的工程收益 |
| --- | --- | --- | --- |
| **1. 编译单元独立编译** | 编译 `a.c` 调用 `b.c` 的函数时，汇编器不知道目标函数最终排在哪个偏移 | 汇编器在 `.o` 中留下静态重定位项（如 `.rela.text`），由静态链接器 `ld.lld` 合并各节后统一回填偏移 | 支持大型工程按源文件独立增量编译，不必全量重编 |
| **2. ASLR 与位置无关加载（PIE / PIC）** | 每次启动时内核随机分配基址（`load_bias`），代码或全局指针表里的内部绝对指针全部失效 | 代码段使用 PC 相对寻址（`ADRP`），数据段中的内部绝对指针生成 `R_AARCH64_RELATIVE`（或压缩为 `RELR`），加载时统一加上 `load_bias` | 支持地址空间布局随机化（ASLR）防御内存利用，同时允许任意多个 `.so` 在同一进程内无冲突共存 |
| **3. 跨共享库外部符号绑定** | `libapp.so` 调用 `libc.so` 的 `malloc` 或读写外部全局变量时，编译期完全不知道运行期 `libc.so` 的加载位置 | 将外部引用收敛到全局偏移表（`.got` / `.got.plt`），生成 `GLOB_DAT` / `JUMP_SLOT` 重定位项；加载时由 `linker64` 查符号表填入真实地址 | 系统库（如 `libc.so`、`libart.so`）升级后无需重新编译上层应用即可二进制兼容 |
| **4. 物理内存页跨进程共享与安全加固** | 若直接修改 `.text` 代码段中的指令地址，会导致所有代码页触发写时复制（CoW）无法跨进程共享，且需要可执行页可写（违反 `W^X`） | 保持 `.text` 100% 纯只读不修改（`R-X` 多进程共享同一份物理页），把所有需要 Patch 的 8 字节指针集中隔离在少量的 `.data.rel.ro` / `.got` / `.data` 页中，Patch 完毕立刻 `mprotect` 锁为只读（`RELRO`） | 显著降低整机物理内存占用（多进程共享代码页），同时兼顾 `W^X` 与防 GOT 劫持安全 |

---

## 三、重定位的种类全景表

重定位既可以按**生命周期阶段**划分（编译链接期 vs 运行加载期），也可以按**记录编码格式**与**具体架构重定位类型（`r_type`）**划分。

### 3.1 按生命周期阶段划分：静态重定位 vs 动态重定位

| 对比维度 | 静态重定位（Compile / Link-time Relocation） | 动态重定位（Load / Runtime Relocation） |
| --- | --- | --- |
| **所在文件形态** | 可重定位目标文件（`.o` / `.a` 静态库，`ET_REL`） | 动态可执行文件（PIE，`ET_DYN`）与共享库（`.so`，`ET_DYN`） |
| **存储节（Section）** | `.rela.text`、`.rela.data`、`.rela.rodata` 等（不进入运行时内存视图） | `.rela.dyn`、`.rela.plt`、`.relr.dyn`（归属 `PT_LOAD` 只读段，随文件映射进内存） |
| **执行主体与时机** | 静态链接器（`ld.lld` / `GNU ld`），在宿主机编译构建阶段执行 | 动态链接器（Android `/system/bin/linker64` 或 GNU `ld-linux-aarch64.so.1`），在目标机进程启动或 `dlopen()` 时执行 |
| **修改对象** | 直接修改指令机器码立即数（如 `BL`、`ADRP`、`ADD` 位域）或静态数据初值 | 绝大多数情况下**不修改指令**，仅修改数据页（`.got`、`.got.plt`、`.data.rel.ro`、`.data`）中的 8 字节指针槽位 |
| **完成后去向** | 能静态消解的条目直接消费并移除；无法静态消解的（如跨 `.so` 符号、受 ASLR 影响的绝对指针）转化为动态重定位项写入产物 | 加载期在进程私有 CoW 物理页中完成 Patch；重定位表本身留在只读映射页中备查 |

### 3.2 按 ELF 记录编码格式划分（从传统 `RELA` 到现代 `RELR`）

64 位架构（如 AArch64、x86_64、RISC-V）传统上使用带显式加数的 `RELA` 格式。由于大型 C++ / 密码学库往往包含上万个内部绝对指针（如虚函数表 `vtable`、函数指针数组），为了缩减 ELF 体积并加速加载，Android 与上游工具链引入了紧凑编码格式：

| 编码格式 | 动态段标签（`PT_DYNAMIC`） | C 结构体 / 编码布局（64-bit） | 单条记录大小 | 特点与适用场景 |
| --- | --- | --- | --- | --- |
| **`REL`**（隐式加数） | `DT_REL` / `DT_RELSZ` | `{ r_offset (8B), r_info (8B) }`，加数直接预存在目标内存槽位 `*r_offset` 中 | `16 B` | 常见于 32 位 ARM（`arm32`，`8 B`）；Patch 前需先从目标槽位读出原值作为隐式加数 |
| **`RELA`**（显式加数） | `DT_RELA` / `DT_RELASZ` / `DT_JMPREL` | `{ r_offset (8B), r_info (8B), r_addend (8B) }` | `24 B` | **AArch64 标准格式**。加数直接存在 `r_addend` 字段中，Patch 时无需先读目标槽位；但每条占 `24 B`，数万条时体积高达数百 KiB |
| **`APS2`**（Android Packed） | `DT_ANDROID_RELA`（`0x60000011`） | `"APS2"` 魔数头 + `SLEB128` 差分分组变长编码 | 约 `2 ~ 6 B`（变长） | Android 早期压缩方案，利用相邻重定位 `r_offset` 与 `r_addend` 的等差规律做差分压缩，解码后仍交由通用重定位分支处理 |
| **`RELR`**（相对重定位位图） | `DT_RELR`（`36`）/ `DT_RELRSZ`（`35`） | 偶数项表示起始地址（并修正 1 槽位），奇数项用 `63-bit` 位图表示后续连续 63 个 `8 B` 槽位是否需要加 `load_bias`；隐式加数预存在目标槽位中 | 平均 `< 0.5 B ~ 2 B` | **Android 11+ / 现代 LLD 默认方案**。专为占比最高的 `R_AARCH64_RELATIVE` 设计，体积可压缩 90% 以上，由独立高速循环 `relocate_relr()` 批量处理 |

> [!TIP]
> 在排查第三方预编译 `.so`（尤其是未启用 `-Wl,--pack-dyn-relocs=relr` 的旧工具链产物）时，常会看到 `.rela.dyn` 中存有数万条原始 `24 B` 的 `R_AARCH64_RELATIVE` 记录，每次进程加载都会触发数万次通用重定位解析与密集写操作。

### 3.3 AArch64（ARM64）核心重定位种类与计算公式速查表

设符号含义如下：
- **`B`（`load_bias`）**：当前模块实际映射基址与 ELF 静态最低 `p_vaddr` 的差值（运行期基址偏移）。
- **`S`（`sym_addr`）**：由 `r_info` 高 32 位符号索引 `r_sym` 在符号表中解析出的目标符号真实运行期虚拟地址。
- **`A`（`r_addend`）**：`Elf64_Rela` 中显式携带的有符号 64 位加数常量。
- **`P`（`place`）**：被重定位指令或槽位自身的地址（用于编译期 PC 相对计算）。

#### 表 A：动态链接器（`linker64`）在加载期处理的动态重定位种类

| 重定位类型名称 | `r_type` 数值 | 地址计算公式 | 是否查符号表（`r_sym`） | Patch 目标区域 | 核心作用与典型 C/C++ 代码触发场景 |
| --- | --- | --- | --- | --- | --- |
| **`R_AARCH64_NONE`** | `0` (`0x0`) | 无操作 | 否 | 无 | 占位符或链接器裁剪废弃后的空记录，`linker64` 直接跳过 |
| **`R_AARCH64_RELATIVE`** | `1027` (`0x403`) | `B + A` | **否**（`r_sym == 0`） | `.data.rel.ro`、`.data`、`.got`、`.init_array` | **占比最高（常占 80%~99%）**。修正指向**本模块内部**函数、字符串常量、全局变量的绝对指针，例如 C++ `vtable` 虚函数表、全局 `struct` 中的函数回调表、`static void (*fn)() = &foo;` |
| **`R_AARCH64_GLOB_DAT`** | `1025` (`0x401`) | `S + A` | **是** | `.got`（属 `RELRO` 区） | 解析跨模块（或可被外部符号介入的）**全局变量地址**及取地址的外部函数指针，将其真实运行期地址填入本模块的 GOT 表项 |
| **`R_AARCH64_JUMP_SLOT`** | `1026` (`0x402`) | `S + A`（通常 `A = 0`） | **是** | `.got.plt`（或合并后的 `.got`） | **外部函数调用绑定**。代码通过 `.plt` 桩间接读取 `.got.plt` 槽位并 `BR X17` 跳转；`linker64` 将目标函数（如 `libc.so` 的 `puts`）入口写入该槽位 |
| **`R_AARCH64_ABS64`** | `257` (`0x101`) | `S + A` | **是** | `.data`、`.data.rel.ro` | 直接在全局数据结构中用**外部符号地址 + 常量偏移**做静态初始化，例如 `extern int ext_arr[]; int *p = &ext_arr[4];`（此时 `A = 16`） |
| **`R_AARCH64_COPY`** | `1024` (`0x400`) | `memcpy(target, S, sym.st_size)` | **是** | 主可执行文件 `.bss` | 仅用于非 PIC 风格引用共享库导出全局变量的兼容场景：把 `.so` 中变量的初始字节拷贝到主程序 `.bss` 副本 |
| **`R_AARCH64_IRELATIVE`** | `1032` (`0x408`) | `(*(fn*)(B + A))(hwcap)` | **否** | `.got.plt` / `.got` | **GNU IFUNC 多版本函数分发**。加载时调用位于 `B + A` 的 `resolver` 解析函数（可根据 CPU 特性选择 `SVE` / `NEON` / 标量实现），将其返回的函数地址写入目标槽位 |
| **`R_AARCH64_TLS_TPREL64`** | `1030` (`0x406`) | `S + A + tls_tp_offset` | 视局部/全局而定 | `.got` | 静态线程局部存储（Static TLS）：计算 `thread_local` / `__thread` 变量相对于硬件线程寄存器 `TPIDR_EL0` 的偏移量填入 GOT |
| **`R_AARCH64_TLSDESC`** | `1031` (`0x407`) | 填入 `{resolver_fn, arg}` 双字描述符（`16 B`） | 视局部/全局而定 | `.got`（连续两个 `8 B` 槽位） | AArch64 默认动态 TLS 描述符机制：支持 `dlopen` 动态加载含 `thread_local` 变量的共享库 |

#### 表 B（对照理解）：为什么 `.text` 代码段不需要运行期重定位？（常见静态编译期重定位）

| 静态重定位类型（仅存在于 `.o`） | 作用指令示例 | 静态链接器 `ld.lld` 计算公式 | 为什么运行期 `.text` 无需修改？ |
| --- | --- | --- | --- |
| **`R_AARCH64_CALL26` / `JUMP26`** | `BL printf@PLT` | `(S + A) - P`（26 位有符号指令字偏移，`±128 MiB`） | 模块内部调用偏移固定；外部调用统一跳向本模块内部的 `.plt` 桩（距离 `.text` 偏移固定），再由 `.plt` 去读可写的 `.got.plt` |
| **`R_AARCH64_ADR_PREL_PG_HI21`** | `ADRP X8, :got:g_var` | `Page(G + A) - Page(P)`（`4 KiB` 页相对偏移，`±4 GiB`） | 无论整个 `.so` 被 ASLR 平移到哪里，**`.text` 页与本模块 `.got` / `.data` 页之间的相对距离恒定不变**，因此指令编码无需改动半个比特 |
| **`R_AARCH64_LD64_GOT_LO12_NC`** | `LDR X8, [X8, #:got_lo12:g_var]` | `(G + A) & 0xFFF`（GOT 槽位页内低 12 位偏移） | 页内低 12 位偏移在按页对齐加载时恒定不变；只有 `.got` 槽位里存放的那 `8 B` 指针值由 `linker64` 在加载期动态填入 |

---

## 四、重定位在 ELF 文件中位于什么位置？（双视图映射表）

理解 ELF 中重定位的位置，必须区分**两个视角**：
1. **链接视图（Section View，`readelf -S`）**：面向编译器、调试器和 `readelf` 人类阅读，按节名（`.rela.dyn`、`.got`）组织。注意：**Section Header Table 在运行时并非必需，甚至可以被 `strip` 抹除**。
2. **执行视图（Segment & Dynamic View，`readelf -l` / `readelf -d`）**：**动态链接器 `linker64` 在运行期唯一依赖的入口**。内核与 `linker64` 只读 Program Header Table（`PT_LOAD`、`PT_DYNAMIC`、`PT_GNU_RELRO`），再通过 `PT_DYNAMIC` 数组中的 `DT_*` 键值对定位所有重定位元数据。

| 角色分类 | Section 名称（链接视图） | `PT_DYNAMIC` 标签（运行期 Linker 查找入口） | 所属 `PT_LOAD` 段与初始映射权限 | 重定位完成后的最终页权限 | 存放内容说明 |
| --- | --- | --- | --- | --- | --- |
| **重定位元数据（只读账单）** | `.relr.dyn` | `DT_RELR`（基址）、`DT_RELRSZ`（总字节数）、`DT_RELRENT`（`8`） | 只读代码/数据段（`PF_R`）→ `PROT_READ` | `PROT_READ`（共享干净文件页） | 压缩存储的高密度 `RELATIVE` 重定位位图 |
| **重定位元数据（只读账单）** | `.rela.dyn` | `DT_RELA`（基址）、`DT_RELASZ`（总字节数）、`DT_RELAENT`（`24`）<br/>（若压缩则为 `DT_ANDROID_RELA` / `SZ`） | 只读段（`PF_R`）→ `PROT_READ` | `PROT_READ`（共享干净文件页） | 除 PLT 延迟绑定外的全部数据/GOT 动态重定位记录（每条 `24 B` `Elf64_Rela`） |
| **重定位元数据（只读账单）** | `.rela.plt` | `DT_JMPREL`（基址）、`DT_PLTRELSZ`（总字节数）、`DT_PLTREL`（`DT_RELA=7`） | 只读段（`PF_R`）→ `PROT_READ` | `PROT_READ`（共享干净文件页） | 专用于函数调用 `.plt` 跳转槽位的 `R_AARCH64_JUMP_SLOT`（及 `IRELATIVE`）记录 |
| **符号查找依赖（只读字典）** | `.dynsym` / `.dynstr` / `.gnu.hash` | `DT_SYMTAB` / `DT_STRTAB` / `DT_GNU_HASH` | 只读段（`PF_R`）→ `PROT_READ` | `PROT_READ`（共享干净文件页） | 当 `r_sym != 0` 时，`linker64` 用 `r_sym` 查 `.dynsym` 取符号名偏移，再去 `.dynstr` 取字符串，借助导出库的 `.gnu.hash` 高速定位外部符号地址 `S` |
| **被 Patch 目标区（RELRO 保护区）** | `.data.rel.ro`、`.got`、`.init_array`、`.fini_array` | 由 Program Header 中的 **`PT_GNU_RELRO`** 段精确圈定 `[p_vaddr, p_vaddr + p_memsz)` | 读写数据段（`PF_R \| PF_W`）→ 加载初 `PROT_READ \| PROT_WRITE`（`MAP_PRIVATE`） | **`PROT_READ`**（Patch 触发 CoW 生成私有页后，由 `mprotect` 锁死为只读） | 存放 C++ 虚表、`const` 指针结构体、全局偏移表 `.got` 等“加载期只写一次、运行期绝不再改”的指针槽位 |
| **被 Patch 目标区（常规读写区）** | `.got.plt`（部分配置并入 RELRO）、`.data` | 位于 `PT_LOAD (PF_R \| PF_W)` 中超出 `PT_GNU_RELRO` 的部分（Android 默认开启 `BIND_NOW` / Full RELRO，通常将 `.got.plt` 也一并纳入 `RELRO` 锁只读） | 读写数据段（`PF_R \| PF_W`）→ `PROT_READ \| PROT_WRITE`（`MAP_PRIVATE`） | `PROT_READ \| PROT_WRITE`（若开启 Full RELRO，则 `.got.plt` 同为 `PROT_READ`；普通可修改全局指针变量留在 `.data` 保持 `RW`） | 存放运行期业务代码仍需读写的全局指针变量（如非 `const` 的全局回调指针 `void (*g_cb)() = default_cb;`） |

### `Elf64_Rela` 单条记录的 24 字节内存结构

`.rela.dyn` 与 `.rela.plt` 中的每一条记录均为如下 24 字节结构体（小端序存储）：

```c
typedef struct {
  Elf64_Addr   r_offset;  // +0x00 (8B): 待修正槽位在模块内的静态相对虚拟地址（运行期目标 VA = load_bias + r_offset）
  Elf64_Xword  r_info;    // +0x08 (8B): 高 32 位 r_sym = (r_info >> 32) 为 .dynsym 符号索引；低 32 位 r_type = (r_info & 0xffffffff) 为重定位类型
  Elf64_Sxword r_addend;  // +0x10 (8B): 显式有符号常量加数 A
} Elf64_Rela;             // 共 24 Bytes
```

---

## 五、动态链接器在加载时如何解析并重算地址？

以 Android Bionic 动态链接器（`/system/bin/linker64`，核心实现在 `bionic/linker/linker_phdr.cpp` 与 `bionic/linker/linker_relocate.cpp`）加载一个共享库为例，完整链路分为 **五个严格阶段**：

```mermaid
flowchart LR
    classDef disk fill:#f4f7f6,stroke:#64748b,stroke-width:1px,color:#1e293b;
    classDef map fill:#e0f2fe,stroke:#0284c7,stroke-width:1px,color:#0c4a6e;
    classDef linker fill:#fef3c7,stroke:#d97706,stroke-width:1px,color:#78350f;
    classDef cow fill:#fce7f3,stroke:#db2777,stroke-width:1px,color:#831843;
    classDef lock fill:#dcfce7,stroke:#087566,stroke-width:1.5px,color:#14532d;

    ELF["1. 磁盘静态 ELF (.so)<br/>读取 ELF Header &amp; Phdr"]:::disk --> RSV["2. ReserveAddressSpace<br/>mmap(PROT_NONE) 预留连续虚拟空间<br/>计算 load_bias = base - min_vaddr"]:::map
    RSV --> LOAD["3. LoadSegments<br/>按 4KiB 页对齐映射各 PT_LOAD<br/>RW 段采用 MAP_PRIVATE (共享文件页)"]:::map
    LOAD --> DYN["4. prelink_image<br/>扫描 PT_DYNAMIC 提取<br/>RELR / RELA / JMPREL / SYMTAB"]:::linker
    DYN --> REL["5. soinfo::relocate()<br/>依次执行 RELR → APS2 → RELA → JMPREL<br/>重算地址并写入 *rel_target = result"]:::cow
    REL --> RELRO["6. ProtectRelro<br/>mprotect(PT_GNU_RELRO, PROT_READ)<br/>锁死 GOT 与只读重定位页，调用 .init_array"]:::lock
```

### 5.1 动态链接器五阶段解析与执行明细表

| 阶段 | Bionic 核心函数 / 系统调用 | 输入数据 | 核心计算与操作细节 | 虚拟内存与物理页状态变化 |
| --- | --- | --- | --- | --- |
| **阶段 1：预留空间并求 `load_bias`** | `ElfReader::ReserveAddressSpace()`<br/>`mmap(nullptr, total_sz, PROT_NONE, MAP_PRIVATE \| MAP_ANONYMOUS, -1, 0)` | 所有 `PT_LOAD` 段的最小 `p_vaddr` 与最大 `p_vaddr + p_memsz` | 计算覆盖全部 `PT_LOAD` 所需的总跨度，向内核申请一块随机起始地址 `start_addr`（ASLR），得出：<br/>$\text{load\_bias} = \text{start\_addr} - \text{page\_start}(\min p\_vaddr)$<br/>（注：大多数 `.so` 的 $\min p\_vaddr = 0$，此时 `load_bias` 即等于模块起始加载地址 `B`） | 仅在内核建立 VMA 虚拟地址区间预订，**分配 `0` 个物理页** |
| **阶段 2：按页映射各 `PT_LOAD` 段** | `ElfReader::LoadSegments()`<br/>`mmap(seg_page_start, file_len, prot, MAP_FIXED \| MAP_PRIVATE, fd, file_off)` | 每个 `PT_LOAD` 的 `p_offset`、`p_vaddr`、`p_filesz`、`p_memsz`、`p_flags` | 将 `p_vaddr` 加上 `load_bias` 后按页向下对齐映射文件区间；若 `p_memsz > p_filesz`（含 `.bss`），对页尾文件外字节 `memset` 清零，超出部分补充匿名页映射 | 所有已映射页均直接关联内核 **Page Cache 中的同一份文件页**（`Shared_Clean`），即使 `RW` 段在未写入前也不消耗私有物理页 |
| **阶段 3：解析 `PT_DYNAMIC` 字典** | `soinfo::prelink_image()` | `PT_DYNAMIC` 段对应的 `Elf64_Dyn[]` 数组 | 遍历 `{d_tag, d_un}` 直至 `DT_NULL`：将 `DT_RELR`、`DT_RELA`、`DT_JMPREL`、`DT_SYMTAB`、`DT_STRTAB` 的静态虚拟地址统一加上 `load_bias`，转化为进程内存可直接解引用的指针存入 `soinfo` 对象 | 只读访问元数据页，不产生任何脏页 |
| **阶段 4：遍历重定位表并写回 Patch** | `soinfo::relocate()` → `relocate_relr()` / `plain_relocate_impl()` | `relr_`、`rela_`、`plt_rela_` 及依赖库符号查找链 `SymbolLookupList` | **按顺序执行**：<br/>① 先跑 `DT_RELR` 位图循环：`*slot += load_bias`；<br/>② 再跑 `DT_ANDROID_RELA`（若有）；<br/>③ 遍历 `DT_RELA` 与 `DT_JMPREL`：先算目标槽位 `rel_target = load_bias + r_offset`；若 `r_sym != 0` 则按宽度优先依赖链做 `.gnu.hash` 符号查找得 `sym_addr`；按 `r_type` 公式算出 `result` 后执行 **`*rel_target = result`**（一条 64 位 `STR` 写指令） | 当某 `4 KiB` 目标页收到**第一笔** `*rel_target = result` 写入时，CPU 触发写权限页异常，内核执行**写时复制（CoW）**：分配一页全新私有物理内存、拷贝原 `4 KiB` 文件页内容、更新页表 PTE 为可写；**同一页后续上百笔重定位写入直接命中该私有页**（`Private_Dirty`） |
| **阶段 5：`RELRO` 权限收紧与初始化** | ` ElfReader::ProtectRelro()` → `mprotect(relro_page_start, relro_page_size, PROT_READ)` | `PT_GNU_RELRO` 的 `[p_vaddr, p_vaddr + p_memsz)` | Android Bionic 默认采用**立即绑定（Eager Binding / `BIND_NOW`）**，在阶段 4 已一次性填完所有 `JUMP_SLOT`（不使用运行期延迟解析器 `_dl_runtime_resolve`），随后立即把整个 `PT_GNU_RELRO` 区间改为纯只读 `PROT_READ`，最后依次调用 `.init_array` 中的全局构造函数 | 原先 `RW` 的 `.data.rel.ro` 与 `.got` 私有脏页变为**只读私有脏页**（内容属于本进程专属地址，但运行期任何覆写都会立即触发 `SIGSEGV`） |

### 5.2 具体地址重算数值演算实例表

假设某共享库 `libdemo.so` 静态最低虚拟地址为 `0x0`，本次进程启动时：
- 内核 ASLR 为 `libdemo.so` 分配加载基址 **`B = load_bias = 0x7000000000`**；
- 进程内已加载的 `libc.so` 基址为 `0x7100080000`，其中导出全局变量 `g_ext_cfg` 位于偏移 `+0x4200`（即 **`S = 0x7100084200`**），导出函数 `puts` 位于偏移 `+0x19A0`（即 **`S = 0x71000819A0`**）。

下面追踪 `linker64` 对四类典型条目的逐步计算与内存字节变化：

| 序号与来源表 | 静态重定位记录内容 | 目标槽位运行期地址 `rel_target` | Patch 前槽位原始 8 字节（小端） | Linker 地址重算过程 | Patch 后槽位最终 8 字节（小端） |
| --- | --- | --- | --- | --- | --- |
| **#1 `.rela.dyn`**<br/>`R_AARCH64_RELATIVE` (`1027`) | `r_offset = 0x2080`<br/>`r_sym = 0`<br/>`r_addend = 0x1140`（内部函数 `internal_fn` 静态偏移） | `0x7000000000 + 0x2080`<br/>`= 0x7000002080`（位于 `.data.rel.ro` 页） | `00 00 00 00 00 00 00 00` | 无需查符号表：<br/>`result = B + A`<br/>`= 0x7000000000 + 0x1140`<br/>`= 0x7000001140` | `40 11 00 00 70 00 00 00` |
| **#2 `.rela.dyn`**<br/>`R_AARCH64_GLOB_DAT` (`1025`) | `r_offset = 0x2088`<br/>`r_sym = 3` (`"g_ext_cfg"`)<br/>`r_addend = 0x0` | `0x7000000000 + 0x2088`<br/>`= 0x7000002088`（位于 `.got` 页） | `00 00 00 00 00 00 00 00` | 查 `.dynsym[3]` → 在 `libc.so` 命中 `S = 0x7100084200`：<br/>`result = S + A`<br/>`= 0x7100084200` | `00 42 08 00 71 00 00 00` |
| **#3 `.rela.plt`**<br/>`R_AARCH64_JUMP_SLOT` (`1026`) | `r_offset = 0x3018`<br/>`r_sym = 5` (`"puts"`)<br/>`r_addend = 0x0` | `0x7000000000 + 0x3018`<br/>`= 0x7000003018`（位于 `.got.plt` 页） | `00 00 00 00 00 00 00 00` | 查 `.dynsym[5]` → 在 `libc.so` 命中 `S = 0x71000819A0`：<br/>`result = S + A`<br/>`= 0x71000819A0` | `A0 19 08 00 71 00 00 00` |
| **#4 `.relr.dyn`**<br/>（RELR 隐式相对重定位） | 地址项 `0x3040`（偶数，无显式 `r_info` / `r_addend`） | `0x7000000000 + 0x3040`<br/>`= 0x7000003040`（位于 `.data` 页） | `80 12 00 00 00 00 00 00`<br/>（编译期已将隐式加数 `0x1280` 预填在槽位内） | 原地读取并累加 `B`：<br/>`*rel_target += B`<br/>`= 0x1280 + 0x7000000000`<br/>`= 0x7000001280` | `80 12 00 00 70 00 00 00` |

---

## 六、实机与离线排查常用命令速查表

在日常分析 `.so` 体积膨胀、符号未定义（`cannot locate symbol`）、启动耗时或重定位引起的 `Private_Dirty` CoW 内存开销时，可按以下工具链命令逐层核对：

| 排查目标 | 推荐命令 | 重点关注输出字段与工程判读 |
| --- | --- | --- |
| **查看 `PT_LOAD` 与 `PT_GNU_RELRO` 页映射布局** | `llvm-readelf -lW libxxx.so` | 核对各 `LOAD` 段的 `FileSiz`、`MemSiz`、`Flags`（`R E` / `RW`）与 `Align`，以及 `GNU_RELRO` 覆盖的虚拟地址范围 |
| **查看运行期 `PT_DYNAMIC` 重定位入口与绑定策略** | `llvm-readelf -d libxxx.so` | 检查是否存在 `RELR`（现代紧凑格式）还是庞大的 `RELA`（`RELASZ` 字节数 ÷ `24` 即条目数），以及 `FLAGS` 是否包含 `BIND_NOW` |
| **列出全部动态重定位明细** | `llvm-readelf -rW libxxx.so` | 逐行输出 `.relr.dyn`、`.rela.dyn`、`.rela.plt` 的 `Offset`、`Info`、`Type`（如 `R_AARCH64_RELATIVE`）、符号名与 `+ Addend` |
| **对照反汇编查看 `.plt` / `.got` 寻址指令** | `llvm-objdump -d -R libxxx.so` | 观察 `.text` 中的 `adrp` + `ldr` 如何指向 `.got` 偏移，以及 `.plt` 桩如何加载 `.got.plt` 槽位并执行 `br x17` |
| **实机核验运行期 `load_bias` 与 CoW 私有脏页数** | `cat /proc/<pid>/smaps`（筛选目标 `.so`） | 第一段 `r--p`（`Offset 00000000`）的起始地址即为 `load_bias`；观察 `r--p`（原 `RELRO` 区）与 `rw-p` 段的 **`Private_Dirty`** 大小，其 `4 KiB` 页数即等于被 `linker64` 重定位 Patch（及业务写入）实际触发 CoW 私有化的物理页数 |
