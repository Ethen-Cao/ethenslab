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

> [!NOTE]
> 本文及配套交互演示均以 **`4 KiB` 页大小**为例（与当前 8397 Android Guest `4k` 内核一致）。在启用 `16 KiB` 页的 Android 15+ 设备上，段映射与 `RELRO` 权限保护按 `16 KiB` 页边界取整（或对旧 `4 KiB` 对齐库走 Bionic `16 KiB compat` 兼容加载模式），重定位地址计算公式与核心机制不变。

---

## 一、交互式动态演示：从静态 ELF 文件到内存页映射与 Linker Patch

下方动态图完整演示了一个共享库 `libdemo.so` 从**磁盘静态 ELF 镜像**经 `mmap` 按 `4 KiB` 页映射到进程虚拟内存，再由 **`linker64` 解析 `PT_DYNAMIC` 重定位表、重算运行期地址、触发写时复制（CoW）修改目标内存页，最终通过 `soinfo::protect_relro()` 锁死 `PT_GNU_RELRO` 只读权限**的全过程。你可以逐步点击或自动播放，也可以随时切换 **ASLR 随机加载基址（`load_bias`）** 观察所有内存页地址与 8 字节小端指针如何联动重算。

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
| **4. 物理内存页跨进程共享与安全加固** | 若直接修改 `.text` 代码段中的指令地址，会导致所有代码页触发写时复制（CoW）无法跨进程共享，且需要可执行页可写（违反 `W^X`） | 保持 `.text` 100% 纯只读不修改（`R-X` 多进程共享同一份物理页），将绝大多数需要 Patch 的指针槽位（通常 `8 B`，`TLSDESC` 为 `16 B`）集中到数据页：<br/>• **RELRO 保护区**（`.data.rel.ro` / `.got` / `.got.plt` / `.init_array` / `.fini_array`）：加载期只写一次，Patch 完毕立即 `mprotect(PROT_READ)` 锁为只读；<br/>• **非 RELRO 读写区**（`.data`）：运行期仍需修改的全局指针同样会被重定位写入，但保持 `RW` | 显著降低整机物理内存占用（多进程共享代码页），兼顾 `W^X` 与防 GOT 劫持安全（注：留在 `.data` 中的可写函数指针/回调表不在 `RELRO` 防护范围内） |

---

## 三、重定位的种类全景表

重定位既可以按**生命周期阶段**划分（编译链接期 vs 运行加载期），也可以按**记录编码格式**与**具体架构重定位类型（`r_type`）**划分。

### 3.1 按生命周期阶段划分：静态重定位 vs 动态重定位

| 对比维度 | 静态重定位（Compile / Link-time Relocation） | 动态重定位（Load / Runtime Relocation） |
| --- | --- | --- |
| **所在文件形态** | 可重定位目标文件（`.o` / `.a` 静态库，`ET_REL`） | 动态可执行文件（PIE，`ET_DYN`；或传统 Linux 非 PIE，`ET_EXEC`）与共享库（`.so`，`ET_DYN`） |
| **存储节（Section）** | `.rela.text`、`.rela.data`、`.rela.rodata` 等（不进入运行时内存视图） | `.rela.dyn`、`.rela.plt`、`.relr.dyn`（归属 `PT_LOAD` 只读段，随文件映射进内存） |
| **执行主体与时机** | 静态链接器（`ld.lld` / `GNU ld`），在宿主机编译构建阶段执行 | 动态链接器（Android `/system/bin/linker64` 或 GNU `ld-linux-aarch64.so.1`），在目标机进程启动或 `dlopen()` 时执行 |
| **修改对象** | 直接修改指令机器码立即数（如 `BL`、`ADRP`、`ADD` 位域）或静态数据初值 | 在现代 PIC/PIE 代码中**不修改指令**，仅修改数据页（`.got`、`.got.plt`、`.data.rel.ro`、`.data` 等）中的指针/描述符槽位 |
| **完成后去向** | 能静态消解的条目直接消费并移除；无法静态消解的（如跨 `.so` 符号、受 ASLR 影响的绝对指针）转化为动态重定位项写入产物 | 加载期在进程私有 CoW 物理页中完成 Patch；重定位表本身留在只读映射页中备查 |

### 3.2 按 ELF 记录编码格式划分（从传统 `RELA` 到紧凑 `RELR`）

64 位架构（如 AArch64、x86_64、RISC-V）传统上使用带显式加数的 `RELA` 格式。由于大型 C++ / 密码学库往往包含上万个内部绝对指针（如虚函数表 `vtable`、函数指针数组），为了缩减 ELF 体积并加速加载，Android 与现代工具链引入了紧凑编码格式：

| 编码格式 | 动态段标签（`PT_DYNAMIC`） | C 结构体 / 编码布局（64-bit） | 单条记录大小 | 特点与适用场景 |
| --- | --- | --- | --- | --- |
| **`REL`**（隐式加数） | `DT_REL` / `DT_RELSZ` | `{ r_offset (8B), r_info (8B) }`，加数直接预存在目标内存槽位 `*r_offset` 中 | `16 B` | 常见于 32 位 ARM（`arm32`，`8 B`）；Patch 前需先从目标槽位读出原值作为隐式加数 |
| **`RELA`**（显式加数） | `DT_RELA` / `DT_RELASZ` / `DT_JMPREL` | `{ r_offset (8B), r_info (8B), r_addend (8B) }` | `24 B` | **AArch64 标准基础格式**。加数直接存在 `r_addend` 字段中，Patch 时无需先读目标槽位；但每条占 `24 B`，数万条时体积高达数百 KiB |
| **`APS2`**（Android Packed） | `DT_ANDROID_RELA`（`0x60000011`） | `"APS2"` 魔数头 + `SLEB128` 差分分组变长编码 | 约 `2 ~ 6 B`（变长） | Android 较早期压缩方案，利用相邻重定位 `r_offset` 与 `r_addend` 的等差规律做差分压缩，解码后仍交由通用重定位分支处理 |
| **`RELR`**（相对重定位位图） | `DT_RELR`（`36`）/ `DT_RELRSZ`（`35`） | 按条目**数值最低位（`bit 0`）**区分：<br/>• **`bit 0 == 0`（偶数值地址项）**：修正偏移 `entry` 处的 1 个槽位，并将基准 `base` 设为 `entry + 8`；<br/>• **`bit 0 == 1`（奇数值位图项）**：`bit 1..63` 依次指示从 `base` 起连续 63 个 `8 B` 槽位是否需累加 `load_bias`，处理后 `base += 63 * 8` | 平均 `< 0.5 B ~ 2 B` | **Android 平台构建默认启用**（`-Wl,--pack-dyn-relocs=android+relr` 或 `relr`；上游通用 LLD 需显式传参开启）。专为占比最高的 `RELATIVE` 重定位设计，隐式加数预存在目标槽位中，由独立高速循环 `relocate_relr()` 批量处理 |

`RELR` 解码逻辑（对应 Bionic `linker.cpp` 中的 `relocate_relr()`）仅需数行代码即可表达清楚，注意一个偶数值地址项后可以连续跟随零个、一个或多个奇数值位图项：

```c
Elf64_Addr base = 0;
for (Elf64_Relr entry : relr_entries) {
  if ((entry & 1) == 0) {                // bit 0 == 0：地址项
    *(Elf64_Addr*)(load_bias + entry) += load_bias;
    base = entry + 8;                    // 后续位图从下一个 8B 槽位起算
  } else {                               // bit 0 == 1：63-bit 位图项
    for (int i = 1; i < 64; ++i)
      if ((entry >> i) & 1) *(Elf64_Addr*)(load_bias + base + (i - 1) * 8) += load_bias;
    base += 63 * 8;                      // 推进 63 个 8B 槽位（504 B）
  }
}
```

> [!TIP]
> 在排查第三方预编译 `.so`（尤其是未传 `--pack-dyn-relocs=relr` 的外部工具链产物）时，常会看到 `.rela.dyn` 中存有数万条原始 `24 B` 的 `R_AARCH64_RELATIVE` 记录，每次进程加载都会触发数万次通用重定位解析与密集写操作。

### 3.3 AArch64（ARM64）核心重定位种类与计算公式速查表 {#aarch64-reloc-table}

设符号含义如下：
- **`B`（`load_bias`）**：当前模块实际映射起始地址与 ELF 静态最低页对齐 `p_vaddr` 的差值（运行期基址偏移）。
- **`S`（`sym_addr`）**：由 `r_info` 高 32 位符号索引 `r_sym` 在符号表中解析出的目标符号真实运行期虚拟地址（TLS 类型中记作 **`S_tls`**，表示符号在所属模块 TLS 模板段内的相对偏移 `st_value`）。
- **`A`（`r_addend`）**：`Elf64_Rela` 中显式携带的有符号 64 位加数常量。
- **`P`（`place`）**：被重定位指令或槽位自身的地址（用于编译期 PC 相对计算）。

#### 表 A：AArch64 动态重定位种类速查表（以 Android Bionic `linker64` 为主，兼顾通用 ELF ABI）

| 重定位类型名称 | `r_type` 数值 | 地址计算公式 | 是否查符号表（`r_sym`） | Patch 目标区域 | 核心作用与平台行为说明 | 代码示例 |
| --- | --- | --- | --- | --- | --- | --- |
| **`R_AARCH64_NONE`** | `0` (`0x0`) | 无操作 | 否 | 无 | 占位符或链接器裁剪废弃后的空记录，`linker64` 直接跳过 | [7.1](#ex-none) |
| **`R_AARCH64_RELATIVE`** | `1027` (`0x403`) | `B + A` | **否**（`r_sym == 0`） | `.data.rel.ro`、`.data`、`.got`、`.init_array`、`.fini_array` | **占比最高（常占 80%~99%）**。修正指向**本模块内部**函数、字符串常量、全局变量的绝对指针，例如 C++ `vtable` 虚函数表、全局 `struct` 中的函数回调表 | [7.2](#ex-relative) |
| **`R_AARCH64_GLOB_DAT`** | `1025` (`0x401`) | `S + A` | **是** | `.got`（属 `RELRO` 区） | 解析跨模块（或可被外部符号介入的）**全局变量地址**及取地址的外部函数指针，将其真实运行期地址填入本模块的 GOT 表项 | [7.3](#ex-glob-dat) |
| **`R_AARCH64_JUMP_SLOT`** | `1026` (`0x402`) | `S + A`（通常 `A = 0`） | **是** | `.got.plt`（Android 上并入 `RELRO` 区） | **外部函数调用绑定**。代码通过 `.plt` 桩间接读取 `.got.plt` 槽位并 `BR X17` 跳转；`linker64` 在加载期将目标函数（如 `libc.so` 的 `puts`）入口写入该槽位 | [7.4](#ex-jump-slot) |
| **`R_AARCH64_ABS64`** | `257` (`0x101`) | `S + A` | **是** | `.data`、`.data.rel.ro` | 直接在全局数据结构中用**外部符号地址 + 常量偏移**做静态初始化，例如 `extern int ext_arr[]; int *p = &ext_arr[4];`（此时 `A = 16`） | [7.5](#ex-abs64) |
| **`R_AARCH64_IRELATIVE`** | `1032` (`0x408`) | `(*(fn*)(B + A))(hwcap, arg)` | **否** | `.got.plt` / `.got` | **GNU IFUNC 多版本函数分发**。加载时调用位于 `B + A` 的 `resolver` 解析函数（可根据 CPU 特性选择 `SVE` / `NEON` / 标量实现），将其返回的函数地址写入目标槽位 | [7.6](#ex-irelative) |
| **`R_AARCH64_TLS_TPREL64`**<br/>*(Bionic 亦称 `TLS_TPREL`)* | `1030` (`0x406`) | `S_tls + A + (mod.static_offset - tls_tp_base)` | 视局部/全局而定 | `.got` | **静态线程局部存储（Static TLS）**。`mod.static_offset - tls_tp_base` 为目标模块静态 TLS 块相对于硬件线程寄存器 `TPIDR_EL0`（`TP`）的基址偏移；最终写入值为目标 `thread_local` 变量运行期地址相对于 `TPIDR_EL0` 的字节偏移 | [7.7](#ex-tls-tprel64) |
| **`R_AARCH64_TLSDESC`** | `1031` (`0x407`) | 填入 `{resolver_fn, arg}` 双字描述符（`16 B`） | 视局部/全局而定 | `.got`（连续两个 `8 B` 槽位） | **AArch64 默认动态 TLS 描述符机制**：支持 `dlopen` 动态加载含 `thread_local` / `__thread` 变量的共享库 | [7.8](#ex-tlsdesc) |
| **`R_AARCH64_COPY`**<br/>*(仅 Linux `ET_EXEC`，Bionic 不支持)* | `1024` (`0x400`) | `memcpy(target, S, sym.st_size)` | **是** | 非 PIE 可执行文件（`ET_EXEC`）的 `.bss` | 传统 Linux/glibc 下供非 PIE 主程序直接访问共享库导出全局变量的兼容重定位。**Android 仅支持 PIE，Bionic `linker64` 显式拒绝该类型（报 `COPY relocations are not supported` 并直接加载失败）** | [7.9](#ex-copy) |

#### 表 B（对照理解）：为什么 `.text` 代码段不需要运行期重定位？（常见静态编译期重定位）

| 静态重定位类型（仅存在于 `.o`） | 作用指令示例 | 静态链接器 `ld.lld` 计算公式 | 为什么运行期 `.text` 无需修改？ |
| --- | --- | --- | --- |
| **`R_AARCH64_CALL26` / `JUMP26`** | `BL printf@PLT` | `(S + A) - P`（26 位有符号偏移，`±128 MiB`） | 模块内部调用偏移固定；外部调用统一跳向本模块内部的 `.plt` 桩（距离 `.text` 偏移固定），再由 `.plt` 去读 `.got.plt` |
| **`R_AARCH64_ADR_PREL_PG_HI21`** | `ADRP X8, :got:g_var` | `Page(G + A) - Page(P)`（`4 KiB` 页相对偏移，`±4 GiB`） | 无论整个 `.so` 被 ASLR 平移到哪里，**`.text` 页与本模块 `.got` / `.data` 页之间的相对距离恒定不变**，因此指令编码无需改动半个比特 |
| **`R_AARCH64_LD64_GOT_LO12_NC`** | `LDR X8, [X8, #:got_lo12:g_var]` | `(G + A) & 0xFFF`（GOT 槽位页内低 12 位偏移） | 页内低 12 位偏移在按页对齐加载时恒定不变；只有 `.got` 槽位里存放的那 `8 B` 指针值由 `linker64` 在加载期动态填入 |

---

## 四、重定位在 ELF 文件中位于什么位置？（双视图映射表）

理解 ELF 中重定位的位置，必须区分**两个视角**：
1. **链接视图（Section View，`readelf -S`）**：面向编译器、调试器和 `readelf` 人类阅读，按节名（`.rela.dyn`、`.got`）组织。注意：**Section Header Table 在运行时并非必需，甚至可以被 `strip` 抹除**。
2. **执行视图（Segment & Dynamic View，`readelf -l` / `readelf -d`）**：内核与 `linker64` 在运行期依赖 Program Header Table（`PT_LOAD`、`PT_DYNAMIC`、`PT_GNU_RELRO`、`PT_TLS` 等），其中 **`PT_DYNAMIC` 数组中的 `DT_*` 键值对是 `linker64` 查找重定位表与动态符号元数据的核心入口**。

| 角色分类 | Section 名称（链接视图） | `PT_DYNAMIC` 标签 / 段入口 | 所属 `PT_LOAD` 段与初始映射权限 | 重定位完成后的最终页权限 | 存放内容说明 |
| --- | --- | --- | --- | --- | --- |
| **重定位元数据（只读账单）** | `.relr.dyn` | `DT_RELR`（基址）、`DT_RELRSZ`（总字节数）、`DT_RELRENT`（`8`） | 只读段（`PF_R`）→ `PROT_READ` | `PROT_READ`（共享干净文件页） | 压缩存储的高密度 `RELATIVE` 重定位位图 |
| **重定位元数据（只读账单）** | `.rela.dyn` | `DT_RELA`（基址）、`DT_RELASZ`（总字节数）、`DT_RELAENT`（`24`）<br/>（若压缩则为 `DT_ANDROID_RELA` / `SZ`） | 只读段（`PF_R`）→ `PROT_READ` | `PROT_READ`（共享干净文件页） | 除单独归入 `.rela.plt` 的函数跳转槽位（`JUMP_SLOT` / 部分 `IRELATIVE`）外的全部数据与 GOT 动态重定位记录（每条 `24 B` `Elf64_Rela`） |
| **重定位元数据（只读账单）** | `.rela.plt` | `DT_JMPREL`（基址）、`DT_PLTRELSZ`（总字节数）、`DT_PLTREL`（`DT_RELA=7`） | 只读段（`PF_R`）→ `PROT_READ` | `PROT_READ`（共享干净文件页） | 专用于函数调用 `.plt` 跳转槽位的 `R_AARCH64_JUMP_SLOT`（及 `IRELATIVE`）记录 |
| **符号查找依赖（只读字典）** | `.dynsym` / `.dynstr` / `.gnu.hash` | `DT_SYMTAB` / `DT_STRTAB` / `DT_GNU_HASH` | 只读段（`PF_R`）→ `PROT_READ` | `PROT_READ`（共享干净文件页） | 当 `r_sym != 0` 时，`linker64` 用 `r_sym` 查 `.dynsym` 取符号名偏移，再去 `.dynstr` 取字符串，借助导出库的 `.gnu.hash` 高速定位外部符号地址 `S` |
| **被 Patch 目标区（RELRO 保护区）** | `.data.rel.ro`、`.fini_array`、`.init_array`、`.got`、`.got.plt` | 由 Program Header 中的 **`PT_GNU_RELRO`** 给出 `[p_vaddr, p_vaddr + p_memsz)`，`phdr_table_protect_gnu_relro()` 按页边界取整（覆盖整段时延伸至段尾避免多余 VMA 拆分） | 读写数据段（`PF_R \| PF_W`）→ 加载初 `PROT_READ \| PROT_WRITE`（`MAP_PRIVATE`） | **`PROT_READ`**（Patch 触发 CoW 生成私有页后，由 `mprotect` 锁死为只读） | 存放 C++ 虚表、`const` 指针结构体、构造/析构函数表、`.got` 与 `.got.plt`（Android 在加载期一次填完 `.got.plt` 并一并纳入 `RELRO`；传统 Linux 若启用延迟绑定则 `.got.plt` 保持 `RW`） |
| **被 Patch 目标区（常规读写区）** | `.data`（后接无需重定位的 `.bss`） | 位于 `PT_LOAD (PF_R \| PF_W)` 中超出 `PT_GNU_RELRO` 页边界的部分 | 读写数据段（`PF_R \| PF_W`）→ `PROT_READ \| PROT_WRITE`（`MAP_PRIVATE`） | **`PROT_READ \| PROT_WRITE`**（位于 `RELRO` 之外，运行期保持 `RW`） | 存放运行期业务代码仍需读写的全局指针变量（如非 `const` 的全局回调指针 `void (*g_cb)() = helper_fn;`） |

### `Elf64_Rela` 单条记录的 24 字节内存结构

`.rela.dyn` 与 `.rela.plt` 中的每一条记录均为如下 24 字节结构体（小端序存储）：

```c
typedef struct {
  Elf64_Addr   r_offset;  // +0x00 (8B): 待修正槽位在模块内的静态虚拟地址（运行期目标 VA = load_bias + r_offset）
  Elf64_Xword  r_info;    // +0x08 (8B): 高 32 位 r_sym = (r_info >> 32) 为 .dynsym 符号索引；低 32 位 r_type = (r_info & 0xffffffff) 为重定位类型
  Elf64_Sxword r_addend;  // +0x10 (8B): 显式有符号常量加数 A
} Elf64_Rela;             // 共 24 Bytes
```

---

## 五、动态链接器在加载时如何解析并重算地址？

以 Android Bionic 动态链接器（`/system/bin/linker64`，核心实现在 `bionic/linker/linker_phdr.cpp`、`bionic/linker/linker.cpp` 与 `bionic/linker/linker_relocate.cpp`）加载一个共享库为例，读取 ELF 头与 Program Header 后的链接过程分为 **五个严格阶段**：

```mermaid
flowchart LR
    classDef disk fill:#f4f7f6,stroke:#64748b,stroke-width:1px,color:#1e293b;
    classDef map fill:#e0f2fe,stroke:#0284c7,stroke-width:1px,color:#0c4a6e;
    classDef linker fill:#fef3c7,stroke:#d97706,stroke-width:1px,color:#78350f;
    classDef cow fill:#fce7f3,stroke:#db2777,stroke-width:1px,color:#831843;
    classDef lock fill:#dcfce7,stroke:#087566,stroke-width:1.5px,color:#14532d;

    ELF["输入：磁盘静态 ELF (.so)<br/>读取 ELF Header &amp; Phdr"]:::disk --> RSV["阶段 1：ReserveAddressSpace<br/>mmap(PROT_NONE) 预留连续虚拟空间<br/>计算 load_bias = start - min_vaddr"]:::map
    RSV --> LOAD["阶段 2：LoadSegments<br/>按页对齐映射各 PT_LOAD 文件页<br/>尾部 .bss 映射匿名零页"]:::map
    LOAD --> DYN["阶段 3：prelink_image<br/>扫描 PT_DYNAMIC 提取<br/>RELR / RELA / JMPREL / SYMTAB"]:::linker
    DYN --> REL["阶段 4：soinfo::relocate()<br/>依次执行 RELR → APS2 → RELA → JMPREL<br/>重算地址并写入 *rel_target = result"]:::cow
    REL --> RELRO["阶段 5：soinfo::protect_relro()<br/>phdr_table_protect_gnu_relro()<br/>按页 mprotect(PROT_READ) 锁死 RELRO"]:::lock
```

### 5.1 动态链接器五阶段解析与执行明细表

| 阶段 | Bionic 核心函数 / 系统调用 | 输入数据 | 核心计算与操作细节 | 虚拟内存与物理页状态变化 |
| --- | --- | --- | --- | --- |
| **阶段 1：预留空间并求 `load_bias`** | `ElfReader::ReserveAddressSpace()`<br/>`mmap(nullptr, total_sz, PROT_NONE, MAP_PRIVATE \| MAP_ANONYMOUS, -1, 0)` | 所有 `PT_LOAD` 段的最小页对齐 `min_vaddr` 与最大跨度 | 计算覆盖全部 `PT_LOAD` 所需的总跨度，向内核申请一块随机起始地址 `start_addr`（ASLR），得出：<br/>$\text{load\_bias} = \text{start\_addr} - \text{page\_start}(\min p\_vaddr)$<br/>（注：常规 `.so` 的 $\min p\_vaddr = 0$，此时 `load_bias` 即等于模块起始加载地址 `B`） | 仅在内核建立 VMA 虚拟地址区间预订，**分配 `0` 个物理页** |
| **阶段 2：按页映射各 `PT_LOAD` 段** | `ElfReader::LoadSegments()` → `MapSegment()` / `ZeroFillSegment()` / `MapBssSection()` | 每个 `PT_LOAD` 的 `p_offset`、`p_vaddr`、`p_filesz`、`p_memsz`、`p_flags` | 将 `p_vaddr + load_bias` 按页向下取整（`4 KiB` 页设备按 `4 KiB`、`16 KiB` 页设备按 `16 KiB`），以 `MAP_FIXED \| MAP_PRIVATE` 映射文件区间；若 `p_memsz > p_filesz`（含 `.bss`），对文件尾所在页的剩余字节清零，超出页边界的尾部区间由 `MapBssSection()` 映射为 `MAP_PRIVATE \| MAP_ANONYMOUS` 匿名零页 | **文件支撑的 `PT_LOAD` 页**直接关联内核 Page Cache 中的同一份文件页（`Shared_Clean`），写前零拷贝；**尾部 `.bss` 匿名页**关联零页，首次写入直接分配私有物理页（不涉及文件页 CoW） |
| **阶段 3：解析 `PT_DYNAMIC` 字典** | `soinfo::prelink_image()` | `PT_DYNAMIC` 段对应的 `Elf64_Dyn[]` 数组 | 遍历 `{d_tag, d_un}` 直至 `DT_NULL`：将 `DT_RELR`、`DT_RELA`、`DT_JMPREL`、`DT_SYMTAB`、`DT_STRTAB` 的静态虚拟地址统一加上 `load_bias`，转化为进程内存可直接解引用的指针存入 `soinfo` 对象 | 只读访问元数据页，不产生任何脏页 |
| **阶段 4：遍历重定位表并写回 Patch** | `soinfo::relocate()` → `relocate_relr()` / `packed_relocate()` / `plain_relocate()` | `relr_`、`android_relocs_`、`rela_`、`plt_rela_` 及符号查找链 `SymbolLookupList` | **按固定顺序无条件执行**：<br/>① `DT_RELR` 位图循环：`*slot += load_bias`；<br/>② `DT_ANDROID_RELA`（`"APS2"`，若有）；<br/>③ `DT_RELA`（`.rela.dyn`）；<br/>④ `DT_JMPREL`（`.rela.plt`）。<br/>对每条记录先算 `rel_target = load_bias + r_offset`，若 `r_sym != 0` 则经 `.gnu.hash` 查得 `sym_addr`，算出 `result` 后执行 **`*rel_target = result`** | 当某文件支撑的目标页收到**第一笔** `*rel_target = result` 写入时，触发写权限页异常，内核执行**写时复制（CoW）**：分配一页全新私有物理内存、拷贝原文件页内容并更新 PTE 为可写；**同一页后续多笔（密集时可达上百笔）重定位写入直接命中该私有页**（`Private_Dirty`） |
| **阶段 5：`RELRO` 权限收紧与初始化** | `soinfo::protect_relro()` → `phdr_table_protect_gnu_relro()` → `mprotect(seg_page_start, len, PROT_READ)` | `PT_GNU_RELRO` 的 `[p_vaddr, p_vaddr + p_memsz)` | Bionic **不实现延迟 PLT 解析（Lazy Binding）**，`soinfo::relocate()` 总是无条件在阶段 4 一次性处理完 `.rela.plt`（`DT_BIND_NOW` 在 `linker.cpp` 中直接被忽略），因此 `.got` 与 `.got.plt` 均已在加载期填完。随后 `phdr_table_protect_gnu_relro()` 将 `PT_GNU_RELRO` 起止地址按页取整并调用 `mprotect` 设为纯只读 `PROT_READ`，最后执行 `.init_array` 构造函数 | `PT_GNU_RELRO` 覆盖的私有脏页（`.data.rel.ro` / `.got` / `.got.plt`）变为**只读私有脏页**（运行期任何覆写都会触发 `SIGSEGV`）；`RELRO` 之外的 `.data` 页继续保持 `RW` |

### 5.2 具体地址重算数值演算实例表

假设某共享库 `libdemo.so` 静态最低 `p_vaddr` 为 `0x0`，本次进程启动时：
- 内核 ASLR 为 `libdemo.so` 分配加载基址 **`B = load_bias = 0x7000000000`**；
- 进程内已加载的 `libc.so` 基址为 `0x7100080000`，其中导出全局变量 `g_ext_cfg` 位于偏移 `+0x4200`（即 **`S = 0x7100084200`**），导出函数 `puts` 位于偏移 `+0x19A0`（即 **`S = 0x71000819A0`**）。

按照 `soinfo::relocate()` 的真实执行顺序（`RELR` → `RELA` → `JMPREL`），追踪四类典型条目的逐步计算与内存字节变化：

| 执行顺序与来源表 | 静态重定位记录内容 | 目标槽位运行期地址 `rel_target` | Patch 前槽位原始 8 字节（小端） | Linker 地址重算过程 | Patch 后槽位最终 8 字节（小端） |
| --- | --- | --- | --- | --- | --- |
| **#1 `.relr.dyn`**<br/>（RELR 隐式相对重定位） | 地址项 `0x3040`（`bit 0 == 0`，无显式 `r_info` / `r_addend`） | `0x7000000000 + 0x3040`<br/>`= 0x7000003040`<br/>（位于非 RELRO `.data` 页） | `80 12 00 00 00 00 00 00`<br/>（编译期已将隐式加数 `0x1280` 预填在槽位内） | 原地读取并累加 `B`：<br/>`*rel_target += B`<br/>`= 0x1280 + 0x7000000000`<br/>`= 0x7000001280` | `80 12 00 00 70 00 00 00` |
| **#2 `.rela.dyn`**<br/>`R_AARCH64_RELATIVE` (`1027`) | `r_offset = 0x2080`<br/>`r_sym = 0`<br/>`r_addend = 0x1140`（内部函数 `internal_fn` 静态偏移） | `0x7000000000 + 0x2080`<br/>`= 0x7000002080`<br/>（位于 `RELRO` `.data.rel.ro` 页） | `00 00 00 00 00 00 00 00` | 无需查符号表：<br/>`result = B + A`<br/>`= 0x7000000000 + 0x1140`<br/>`= 0x7000001140` | `40 11 00 00 70 00 00 00` |
| **#3 `.rela.dyn`**<br/>`R_AARCH64_GLOB_DAT` (`1025`) | `r_offset = 0x2088`<br/>`r_sym = 3` (`"g_ext_cfg"`)<br/>`r_addend = 0x0` | `0x7000000000 + 0x2088`<br/>`= 0x7000002088`<br/>（位于 `RELRO` `.got` 页） | `00 00 00 00 00 00 00 00` | 查 `.dynsym[3]` → 在 `libc.so` 命中 `S = 0x7100084200`：<br/>`result = S + A`<br/>`= 0x7100084200` | `00 42 08 00 71 00 00 00` |
| **#4 `.rela.plt`**<br/>`R_AARCH64_JUMP_SLOT` (`1026`) | `r_offset = 0x2090`<br/>`r_sym = 5` (`"puts"`)<br/>`r_addend = 0x0` | `0x7000000000 + 0x2090`<br/>`= 0x7000002090`<br/>（位于 `RELRO` `.got.plt` 页） | `00 00 00 00 00 00 00 00` | 查 `.dynsym[5]` → 在 `libc.so` 命中 `S = 0x71000819A0`：<br/>`result = S + A`<br/>`= 0x71000819A0` | `A0 19 08 00 71 00 00 00` |

---

## 六、实机与离线排查常用命令速查表

在日常分析 `.so` 体积膨胀、符号未定义（`cannot locate symbol`）、启动耗时或重定位引起的 `Private_Dirty` CoW 内存开销时，可按以下工具链命令逐层核对：

| 排查目标 | 推荐命令 | 重点关注输出字段与工程判读 |
| --- | --- | --- |
| **查看 `PT_LOAD` 与 `PT_GNU_RELRO` 页映射布局** | `llvm-readelf -lW libxxx.so` | 核对各 `LOAD` 段的 `FileSiz`、`MemSiz`、`Flags`（`R` / `R E` / `RW`）与 `Align`，以及 `GNU_RELRO` 覆盖的虚拟地址范围（确认 `.got.plt` 在 `RELRO` 内而 `.data` / `.bss` 在 `RELRO` 外） |
| **查看运行期 `PT_DYNAMIC` 重定位入口** | `llvm-readelf -d libxxx.so` | 检查是否包含紧凑格式 `RELR`（`DT_RELR` / `DT_RELRSZ`）或 `ANDROID_RELA`，还是未压缩的庞大 `RELA`（`RELASZ` 字节数 ÷ `24` 即条目数） |
| **列出全部动态重定位明细** | `llvm-readelf -rW libxxx.so` | 逐行输出 `.relr.dyn`、`.rela.dyn`、`.rela.plt` 的 `Offset`、`Info`、`Type`（如 `R_AARCH64_RELATIVE`）、符号名与 `+ Addend` |
| **对照反汇编查看 `.plt` / `.got` 寻址指令** | `llvm-objdump -d -R libxxx.so` | 观察 `.text` 中的 `adrp` + `ldr` 如何指向 `.got` 偏移，以及 `.plt` 桩如何加载 `.got.plt` 槽位并执行 `br x17` |
| **实机核验运行期 `load_bias` 与 CoW 私有脏页数** | `cat /proc/<pid>/smaps`（筛选目标 `.so`） | 当 ELF 最低 `PT_LOAD.p_vaddr == 0` 时（常规 `.so` 均满足），首段映射起始地址 `map_start` 即等于 `load_bias`（通用公式为 `map_start - page_start(min p_vaddr)`）；观察 `r--p`（原 `RELRO` 区）与 `rw-p` 段的 **`Private_Dirty`** 大小，其页数即对应被 `linker64` 重定位 Patch 及业务写入实际私有化的物理页数 |


---

## 七、AArch64 各动态重定位种类的代码示例与加载期解算对照

本章与 [3.3 节表 A](#aarch64-reloc-table) 一一对应，针对每一种动态重定位类型给出**触发该条目的最小 C/C++ 代码**、**Clang 编译后的 `llvm-readelf -rW` 输出形态**，以及 **动态链接器 `linker64` 在加载期的实际修正动作**。以下示例设当前模块加载基址 `B = 0x7000000000`，依赖库 `libext.so`（或 `libc.so`）加载基址为 `0x7100080000`。

### 7.1 `R_AARCH64_NONE` (`0` / `0x0`)：空占位记录 {#ex-none}

- **产生原因（无业务 C 代码直接对应）**：日常编写业务 C/C++ 代码不会主动请求 `R_AARCH64_NONE`。它通常由静态链接器或二进制后处理工具产生——例如链接器已为 `.rela.dyn` 预分配了表空间，随后在节垃圾回收（`--gc-sections`）、架构松弛优化（Relaxation）或符号消除阶段发现某条重定位不再需要，便将其 `r_info` 清零保留为无害占位项（也可在汇编中通过 `.reloc 0, R_AARCH64_NONE, 0` 人工构造）。
- **`llvm-readelf -rW` 输出形态**：
  ```text
  Offset            Info              Type            Symbol's Value  Symbol's Name + Addend
  0000000000000000  0000000000000000  R_AARCH64_NONE                  0
  ```
- **`linker64` 加载期动作**：在 `linker_relocate.cpp` 入口命中 `if (r_type == R_GENERIC_NONE) return true;`，不做符号查找、也不写任何内存页，直接跳过。

---

### 7.2 `R_AARCH64_RELATIVE` (`1027` / `0x403`)：模块内部绝对指针基址平移 {#ex-relative}

- **触发代码示例**：在全局变量、常量函数表或 C++ 类（编译器自动生成的虚函数表 `vtable`）中保存了**指向本 `.so` 内部函数、字符串字面量或静态变量**的绝对指针：
  ```c
  // 编译后落在 .text 代码段，库内相对偏移假设为 +0x1140
  static void internal_fn(void) { /* ... */ }

  // 编译后落在 .data.rel.ro 段（只读重定位区），库内相对偏移假设为 +0x2080
  void (*const g_handler)(void) = &internal_fn;
  ```
- **`llvm-readelf -rW` 输出形态**（未启用 `RELR` 压缩时输出在 `.rela.dyn`；启用 `--pack-dyn-relocs=relr` 时同类条目被压缩进 `.relr.dyn`）：
  ```text
  Offset            Info              Type                Symbol's Value  Symbol's Name + Addend
  0000000000002080  0000000000000403  R_AARCH64_RELATIVE                  1140
  ```
- **`linker64` 加载期动作**：
  - `Info` 高 32 位 `r_sym == 0`，无需查符号表；
  - 将本模块加载基址 `B` 与 `r_addend (0x1140)` 相加，写回 `B + 0x2080`：
    $$\text{*(uint64\_t*)(0x7000000000 + 0x2080)} = \text{0x7000000000 + 0x1140} = \text{0x7000001140}$$
  - 完成后，全局指针 `g_handler` 即指向当次 ASLR 基址下的 `internal_fn` 入口。

---

### 7.3 `R_AARCH64_GLOB_DAT` (`1025` / `0x401`)：外部全局变量（或导出符号）GOT 填表 {#ex-glob-dat}

- **触发代码示例**：在函数代码中读写**定义在外部共享库（或默认可见性、允许外部符号介入）的全局变量**，或在函数内取外部函数地址：
  ```c
  // 定义在外部 libext.so 中（假设运行期位于 0x7100084200）
  extern int g_ext_cfg;

  int read_cfg(void) {
    // 编译生成的指令先用 ADRP + LDR 从本模块 .got[+0x2088] 取出 g_ext_cfg 的地址，再解引用读 int
    return g_ext_cfg;
  }
  ```
- **`llvm-readelf -rW` 输出形态**（位于 `.rela.dyn`）：
  ```text
  Offset            Info              Type                Symbol's Value    Symbol's Name + Addend
  0000000000002088  0000000300000401  R_AARCH64_GLOB_DAT  0000000000000000  g_ext_cfg + 0
  ```
- **`linker64` 加载期动作**：
  - 提取 `Info` 高 32 位符号索引 `r_sym = 3`，从 `.dynsym[3]` 拿到符号名 `"g_ext_cfg"`；
  - 在依赖库链（如 `libext.so`）中经 `.gnu.hash` 查找得真实虚拟地址 `S = 0x7100084200`；
  - 执行 `*(uint64_t*)(B + 0x2088) = S + 0 = 0x7100084200`。运行期 `read_cfg()` 从 `.got` 读出该指针即可访问外部 `g_ext_cfg`。

---

### 7.4 `R_AARCH64_JUMP_SLOT` (`1026` / `0x402`)：外部函数 PLT 跳转槽绑定 {#ex-jump-slot}

- **触发代码示例**：直接调用外部共享库（如 `libc.so`）导出的函数：
  ```c
  #include <stdio.h>

  void greet(void) {
    // .text 中生成 `bl puts@plt`，跳到本模块只读 .plt 桩；
    // .plt 桩再读取 .got.plt[+0x2090] 中的函数指针并执行 `br x17`
    puts("hello relocation");
  }
  ```
- **`llvm-readelf -rW` 输出形态**（位于 `.rela.plt`）：
  ```text
  Offset            Info              Type                 Symbol's Value    Symbol's Name + Addend
  0000000000002090  0000000500000402  R_AARCH64_JUMP_SLOT  0000000000000000  puts + 0
  ```
- **`linker64` 加载期动作**：
  - Android Bionic 不实现延迟 PLT 解析，在加载期无条件遍历 `.rela.plt`：根据 `r_sym = 5` 在 `libc.so` 中查出 `puts` 入口地址 `S = 0x71000819A0`；
  - 执行 `*(uint64_t*)(B + 0x2090) = 0x71000819A0`，随后在 `soinfo::protect_relro()` 阶段把包含 `.got.plt` 的 `RELRO` 页一并锁为只读。

---

### 7.5 `R_AARCH64_ABS64` (`257` / `0x101`)：全局数据中的外部符号地址 + 常量偏移初始化 {#ex-abs64}

- **触发代码示例**：与 `7.3`（代码里通过 `.got` 间接访问外部变量）不同，如果**直接在全局数据变量或全局结构体初值中引用“外部符号地址 + 固定字节偏移”**，编译器就会为该数据槽位直接生成一条 `R_AARCH64_ABS64`：
  ```c
  // 定义在外部 libext.so 中（假设 ext_arr 运行期首地址 S = 0x7100085000）
  extern int ext_arr[8];

  // 全局指针静态初始化为 &ext_arr[4]，即外部数组首地址向后偏移 4 * sizeof(int) = 16 (0x10) 字节
  // 该全局变量自身落在 .data 段偏移 +0x3050
  int *g_elem4_ptr = &ext_arr[4];
  ```
- **`llvm-readelf -rW` 输出形态**（位于 `.rela.dyn`，注意末尾 `+ 10` 为十六进制 `0x10 = 16` 字节）：
  ```text
  Offset            Info              Type             Symbol's Value    Symbol's Name + Addend
  0000000000003050  0000000400000101  R_AARCH64_ABS64  0000000000000000  ext_arr + 10
  ```
- **`linker64` 加载期动作**：
  - 查符号表得出 `libext.so` 中 `ext_arr` 首地址 `S = 0x7100085000`，加上显式加数 `A = 0x10`：
    $$\text{*(uint64\_t*)(B + 0x3050)} = \text{0x7100085000 + 0x10} = \text{0x7100085010}$$

---

### 7.6 `R_AARCH64_IRELATIVE` (`1032` / `0x408`)：基于 CPU 特性的 GNU IFUNC 加载期多版本分发 {#ex-irelative}

- **触发代码示例**：在底层库（如 `libc.so` 的 `memcpy` / `memchr` 或音视频编解码算子库）中，利用 `__attribute__((ifunc("...")))` 让动态链接器在加载时根据当前 SoC 的硬件能力标志（`hwcap`）一次性选定最优指令集实现：
  ```c
  #include <stdint.h>
  #include <sys/auxv.h>

  static int dot_sve(int x)  { return x * 4; }  // 假设位于库内 +0x1300
  static int dot_neon(int x) { return x * 2; }  // 假设位于库内 +0x1320

  // 解析器（resolver）位于库内 +0x1340；Bionic 在 AArch64 上向其传入 (uint64_t hwcap, __ifunc_arg_t* arg)
  static void *resolve_dot(uint64_t hwcap, void *arg) {
    (void)arg;
    return (hwcap & HWCAP_SVE) ? (void *)&dot_sve : (void *)&dot_neon;
  }

  // 声明 fast_dot 为隐藏可见性的 IFUNC 函数（避免走外部符号查找，直接生成 IRELATIVE）
  __attribute__((visibility("hidden"), ifunc("resolve_dot")))
  int fast_dot(int x);

  int run_calc(int x) { return fast_dot(x); }
  ```
  *(注：若 `resolver` 不依赖任何入参且固定返回唯一函数，Clang `-O2` 可能会在编译期直接将其静态常量折叠为普通函数调用而不再生成 `IRELATIVE`。)*
- **`llvm-readelf -rW` 输出形态**（位于 `.rela.dyn` 或 `.rela.plt`，`r_sym == 0`，加数 `1340` 为 `resolve_dot` 的库内偏移）：
  ```text
  Offset            Info              Type                 Symbol's Value  Symbol's Name + Addend
  0000000000002098  0000000000000408  R_AARCH64_IRELATIVE                  1340
  ```
- **`linker64` 加载期动作**：
  - 计算解析器函数地址 `resolver_addr = B + 0x1340 = 0x7000001340`；
  - **在加载现场直接调用 `call_ifunc_resolver(0x7000001340)`**（传入内核辅助向量中的 CPU `AT_HWCAP`）；
  - 假设当前 CPU 支持 SVE，解析器返回 `&dot_sve`（`0x7000001300`），`linker64` 将返回值写入目标 GOT/PLT 槽位 `*(uint64_t*)(B + 0x2098) = 0x7000001300`。此后整个进程生命周期内调用 `fast_dot()` 均直达 `dot_sve()`，无每次调用的 `if` 判断开销。

---

### 7.7 `R_AARCH64_TLS_TPREL64` (`1030` / `0x406`)：静态 TLS 模型（Initial-Exec）线程指针偏移 {#ex-tls-tprel64}

- **触发代码示例**：当线程局部变量（`__thread` / `thread_local`）位于主可执行文件，或共享库显式指定了 `initial-exec` 静态 TLS 访问模型（要求该库随进程启动即加载，追求最快单次读取性能）时：
  ```c
  // 显式指定 initial-exec 静态 TLS 模型；变量在模块 PT_TLS 段内的偏移 S_tls = 0x0
  __thread int g_tls_errno __attribute__((tls_model("initial-exec"))) = 0;

  int get_last_err(void) {
    // 编译生成的指令：先从 .got[+0x20a0] 读出字节偏移 tpoff，再执行 `mrs x9, TPIDR_EL0` 并读 `[x9, tpoff]`
    return g_tls_errno;
  }
  ```
- **`llvm-readelf -rW` 输出形态**（位于 `.rela.dyn`）：
  ```text
  Offset            Info              Type                   Symbol's Value    Symbol's Name + Addend
  00000000000020a0  0000000700000406  R_AARCH64_TLS_TPREL64  0000000000000000  g_tls_errno + 0
  ```
- **`linker64` 加载期动作**：
  - 在进程静态 TLS 布局表中查出所属模块被分配的静态 TLS 块偏移 `mod.static_offset`；
  - 计算 `tpoff = S_tls + A + (mod.static_offset - tls_tp_base)`（例如得出 `+0x38`），写入 `.got` 槽位 `*(uint64_t*)(B + 0x20a0) = 0x38`；
  - 运行期任意线程读取 `TPIDR_EL0 + 0x38`，访问到的都是该线程自己栈/TLS 块中独立的 `g_tls_errno` 实例。

---

### 7.8 `R_AARCH64_TLSDESC` (`1031` / `0x407`)：AArch64 默认动态 TLS 描述符 {#ex-tlsdesc}

- **触发代码示例**：在普通共享库（`.so`，将来可能被运行时 `dlopen()` 动态按需加载）中声明标准线程局部变量，不加任何特殊 `tls_model` 属性时，AArch64 默认采用 **TLSDESC** 模型：
  ```c
  // 普通 .so 中的默认线程局部变量（假设在模块 PT_TLS 段内的偏移 S_tls = 0x4）
  __thread int g_trace_depth = 0;

  int enter_trace(void) {
    return ++g_trace_depth;
  }
  ```
- **`llvm-readelf -rW` 输出形态**（位于 `.rela.dyn`，目标槽位占用 `.got` 中**连续 `16` 字节**，即 `+0x20a8` 与 `+0x20b0` 两个 8B 槽位）：
  ```text
  Offset            Info              Type               Symbol's Value    Symbol's Name + Addend
  00000000000020a8  0000000800000407  R_AARCH64_TLSDESC  0000000000000004  g_trace_depth + 0
  ```
- **`linker64` 加载期动作**：
  - 向 `B + 0x20a8` 处的 `16 B` `TlsDescriptor { func, arg }` 写入一对函数指针与参数：
    - **快路径（该库在进程启动静态 TLS 池内）**：`func = tlsdesc_resolver_static`，`arg = S_tls + A + (mod.static_offset - tls_tp_base)`（调用只花几条指令直接返回偏移）；
    - **动态路径（该库由运行期 `dlopen` 加载）**：`func = tlsdesc_resolver_dynamic`，`arg` 指向动态 TLS 模块索引元数据，首次在某线程访问时按需为该线程懒分配动态 TLS 块。

---

### 7.9 `R_AARCH64_COPY` (`1024` / `0x400`)：非 PIE 主程序拷贝外部变量（Android Bionic 不支持） {#ex-copy}

- **触发代码示例**：仅在**传统桌面/服务器或车载 PVM Linux（glibc）** 下，当主可执行文件**关闭了位置无关编译（`-fno-pic -no-pie`，产物类型为固定地址 `ET_EXEC`）**，却直接按值引用了外部共享库（`libext.so`）导出的全局变量时产生：
  ```c
  // 定义在外部共享库 libext.so 中：int g_ext_cfg = 42;（大小 st_size = 4 字节）
  extern int g_ext_cfg;

  // 使用 `clang --target=aarch64-linux-gnu -fno-pic -no-pie main.c libext.so` 编译为非 PIE 主程序
  int main(void) {
    // 因为主程序开启了 -fno-pic，编译器不愿通过 .got 间接寻址，
    // 于是静态链接器在主程序自己的 .bss 段（如固定地址 0x230470）预留了 4 字节副本
    return g_ext_cfg;
  }
  ```
- **`llvm-readelf -rW` 输出形态**（仅出现在 `ET_EXEC` 主可执行文件的 `.rela.dyn` 中）：
  ```text
  Offset            Info              Type            Symbol's Value    Symbol's Name + Addend
  0000000000230470  0000000100000400  R_AARCH64_COPY  0000000000230470  g_ext_cfg + 0
  ```
- **不同平台动态链接器的行为差异**：
  - **Linux GNU `ld-linux-aarch64.so.1`（glibc）**：加载时找到 `libext.so` 中 `g_ext_cfg` 的初始值地址 `S`，执行 `memcpy((void*)0x230470, (void*)S, 4)` 把初值 `42` 拷入主程序 `.bss`，并通过全局符号介入（Symbol Interposition）让 `libext.so` 内部后续也统一读写主程序 `0x230470` 这份副本。
  - **Android Bionic `/system/bin/linker64`**：Android 自 Android 5.0 起强制所有可执行文件必须为 PIE（`ET_DYN`），全局变量统一走 `7.3` 的 `R_AARCH64_GLOB_DAT`（GOT 间接寻址）。若强行将含 `R_AARCH64_COPY` 的二进制放到 Android 上运行，`linker_relocate.cpp` 会直接命中 `DL_ERR("%s COPY relocations are not supported")` 并拒绝加载。
