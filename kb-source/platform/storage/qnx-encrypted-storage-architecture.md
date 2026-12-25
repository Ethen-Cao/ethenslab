---
title: QNX 与 Android 加密存储架构及 Recovery 排查
type: platform-realization
status: unreviewed
publish: true
description: Android 13 与 QNX 7.1 的加密存储实现，以及一次整机重启后 GVM 第 8 次启动才进入 Recovery 的案例。
date: '2026-09-16'
updated: '2026-12-24'
tags:
- 加密存储
- Recovery
- QNX
- Android
- Hypervisor
- Storage
- FBE
- UFS
- Debug
- virtio-blk
- BCB
url: /qnx/qnx-encrypted-storage-architecture/
---

# QNX 与 Android 加密存储架构及 Recovery 排查

QNX 将物理存储上的分区作为虚拟块设备（virtual block device）提供给 Android。Android 管理文件和目录的加密策略，并为 `/data` 建立加密映射。QNX 管理通用闪存存储（Universal Flash Storage，UFS）控制器，内联加密引擎（Inline Crypto Engine，ICE）在数据传输过程中完成加解密。

当 Android 无法完成用户存储初始化时，`init` 可以向共享分区 `misc` 写入恢复模式（Recovery）请求。QNX 虚拟机管理器（Virtual Machine Manager，VMM）根据该请求和启动状态选择下一轮启动模式。

## 1. 系统架构

### 1.1 组件架构

宿主机（Host）运行 QNX 7.1 和 QNX Hypervisor 2.2，客户虚拟机（Guest Virtual Machine，GVM）运行 Android 13，内核为 Qualcomm Linux 5.15.149。该平台采用 A/B 动态分区（dynamic partitions）方案。下图以 `/data` 上的内联加密（inline encryption）请求为例，实线表示块请求（block request）的提交方向，虚线表示组件间的调用依赖。

![Android 加密存储的 HAB 控制通路与 virtio-blk 数据通路](images/qnx-encrypted-storage-architecture-inline-1.svg)

Android 用户空间（userspace）的 `init` 和 `fs_mgr` 组织挂载流程，卷管理服务（Volume Daemon，`vold`）负责密钥管理和设备映射。内核中的 `fscrypt` 与 `dm-default-key` 为读写请求选择密钥。QNX 的 `fde_be` 和 `qvm` 分别处理加密控制请求和块读写请求。

### 1.2 存储设备与分区映射

Android 的 `/metadata`、`/data` 和启动控制块（Bootloader Control Block，BCB）分别使用 `metadata`、`userdata` 和 `misc` 三个分区。QNX 在 `la_dp_enabled_a.config` 和 `la_dp_enabled_b.config` 中为每个分区配置独立的 `vdev-virtio-blk.so` 实例。切换系统槽位（slot）时，这三个宿主设备路径保持不变。

![Gen4 ext4 配置下的 Android 分区、virtio-blk 实例与 QNX 宿主设备映射](images/qnx-storage-mapping.svg)

箭头从使用方指向下层设备，点线跨越虚拟机边界。中间一列的实线和虚线分别表示 `/data` 的常规路径和启用块级检查点（block checkpoint）时的路径。

- **`/metadata`**　第一阶段 `init` 直接挂载 ext4。`vold` 在此保存受保护的卷密钥材料，因此可以在挂载 `/data` 之前读取密钥。
- **`/data`**　ext4 挂载在设备映射器（Device Mapper，DM）创建的 `userdata` 映射上。该映射使用 `default-key` 目标，通常直接指向同名的原始分区。启用检查点时，下层增加名为 `bow` 的 `dm-bow` 映射。
- **`misc`**　Android 按偏移读写 BCB。文件系统表（file system table，fstab）中的 `emmc` 表示原始块设备类型，`/misc` 不作为文件系统挂载。

Gen4 设备树（device tree）的 `rename_blk` 节点将枚举名 `vdb`、`vdc`、`vdg` 分别映射为 `userdata`、`metadata`、`misc`。fstab 通过 `/dev/block/by-name/` 引用分区。`dm-N` 的编号由内核运行时分配。QNX 自用的 `/dev/disk/userdata` 与提供给 Android 的 `/dev/disk/la_userdata` 分属不同分区。

### 1.3 加密控制通路与数据通路

**控制通路**　Android 的 `crypto-qti-virt` 通过 [HAB（Hypervisor Abstraction）](../virtualization/hab-communication-mechanism.md) 的 `MM_FDE_1` 通道查询加密能力、设置和清理密钥槽（keyslot）。QNX 的 `fde_be` 经 `libfde_lib.so.1` 调用设备控制接口（`devctl`）。文件数据不经过 `fde_be`。

**数据通路**　Android 的 `virtio-blk` 驱动将块请求提交到虚拟队列（virtqueue）。`qvm` 内的 `vdev-virtio-blk.so` 将请求送至相应的宿主设备。对于使用 ICE 的请求，高通扩展头携带虚拟槽号和数据起始位置，后端据此选用已配置的密钥。

## 2. Android 数据加密机制

### 2.1 文件级加密

[文件级加密（File-Based Encryption，FBE）](https://source.android.com/docs/security/features/encryption/file-based)按用户和存储类别区分密钥。设备加密存储（Device Encrypted storage，DE）在用户解锁前可用，凭据加密存储（Credential Encrypted storage，CE）在相应用户解锁后可用。`fscrypt` 根据目录的加密策略处理文件内容和文件名。

该 Gen4 A/B 产品的构建规则将 `fstab_AB_dynamic_partition_variant.gen4.qti` 安装为 `fstab.gen4.qcom`。普通启动时，`fs_mgr` 优先按启动配置（bootconfig）中的 `androidboot.fstab_suffix=gen4.qcom` 查找 fstab。下列选项取自使用 ext4 的 `/data` 条目，其他产品配置可以使用不同的文件系统和检查点机制。

```text
inlinecrypt
latemount,wait,formattable,check
fileencryption=aes-256-xts:aes-256-cts:v2+inlinecrypt_optimized+wrappedkey_v0
metadata_encryption=aes-256-xts:wrappedkey_v0
keydirectory=/metadata/vold/metadata_encryption
checkpoint=block
```

`fileencryption` 指定文件内容使用 AES-256-XTS，文件名使用 AES-256-CTS。`v2` 指定 `fscrypt` 策略版本，`inlinecrypt_optimized` 选择 `IV_INO_LBLK_64`，用索引节点号（inode number）和文件逻辑块号（logical block number）共同标识文件中的数据单元。

### 2.2 元数据加密

[元数据加密（metadata encryption）](https://source.android.com/docs/security/features/encryption/metadata)通过 `dm-default-key` 为 ext4 超级块（superblock）、分配位图和目录块等提供卷级保护。卷密钥独立于用户的 DE 和 CE 密钥。`keydirectory` 指定卷密钥材料在 `/metadata` 中的存放目录，受保护的文件系统结构仍位于 `userdata` 分区。

### 2.3 硬件包装密钥

两项加密配置均指定 `wrappedkey_v0`，使用[硬件包装密钥（hardware-wrapped key）](https://source.android.com/docs/security/features/encryption/hw-wrapped-keys)。`vold` 在安装文件加密密钥和创建卷映射时，通过 `exportWrappedStorageKey()` 调用 `keystore2` 的 `convertStorageKeyToEphemeral()` 接口，将持久化的包装密钥转换为本次启动使用的临时包装密钥。内核分别从 `fscrypt` 和 `dm-default-key` 接收这些密钥。

### 2.4 加密上下文与密钥选择

Linux 块层（block layer）在块 I/O 描述符（block I/O descriptor，BIO）上保存加密上下文（encryption context）。`fscrypt_set_bio_crypt_ctx()` 设置的 `bi_skip_dm_default_key` 标志决定 `default_key_map()` 是否跳过卷密钥处理。

| 请求类型 | 密钥选择 |
|---|---|
| 已加密普通文件的内容 | `fscrypt` 设置跳过标志，内联加密时附加文件内容密钥与数据单元编号（Data Unit Number，DUN）。`dm-default-key` 仅重映射扇区，保留原上下文 |
| 超级块、位图等元数据 | `dm-default-key` 按卷内扇区位置计算 DUN，附加卷密钥 |
| 无数据的丢弃请求（discard） | `dm-default-key` 跳过默认密钥处理 |

已经受文件内容密钥保护的数据不会再用卷密钥加密。文件名由 `fscrypt` 加密后保存在目录项中，承载这些目录项的块仍可受卷密钥保护。

## 3. 虚拟化存储与内联加密

### 3.1 能力协商

启用 `CONFIG_QTI_CRYPTO_VIRTUALIZATION` 且前后端协商了 `VIRTIO_BLK_F_ICE_IV` 后，`virtblk_probe()` 调用 `virtblk_init_crypto_qti_spec()`。驱动先查询加密能力和槽位数量，再将共享的密钥槽管理器（keyslot manager）`virtio_ksm` 注册到请求队列。`crypto-qti-virt.c` 通过 HAB 发送以下命令。

| 阶段 | 命令与编号 | 返回值或作用 |
|---|---|---|
| 初始化 | `FBE_GET_CRYPTO_CAPABILITIES` (11) | 获取各加密模式支持的数据单元大小 |
| 初始化 | `FBE_GET_MAX_SLOTS` (7) | `response.status` 的非负值表示分配给该虚拟机的槽位数 |
| 编程 | `FBE_VERIFY_CRYPTO_CAPS` (12) | 校验本次请求的加密模式和数据单元大小 |
| 编程 | `FBE_SET_KEY_V2` (8) | 为指定虚拟槽位设置包装密钥 |
| 清理 | `FBE_CLEAR_KEY_V2` (9) | 清除指定虚拟槽位的密钥 |
| 派生 | `FBE_DERIVE_RAW_SECRET` (10) | 为软件侧操作派生独立的秘密材料 |

加密初始化失败时，`virtblk_probe()` 跳过槽位管理器注册，仍继续调用 `virtio_device_ready()` 和 `device_add_disk()`。因此 Android 可以看到 `userdata` 设备，但其请求队列可能缺少硬件包装密钥支持。

装载 DM 映射表时，`default_key_ctr()` 调用 `blk_crypto_start_using_key()` 检查下层队列。若队列不支持该硬件包装密钥的配置，后者返回 `-EOPNOTSUPP`，建表失败。此时尚未为具体的读写请求申请槽位。

### 3.2 密钥槽复用与编程

[Linux 内联加密](https://docs.kernel.org/block/inline-encryption.html)路径上的 `blk_mq_submit_bio()` 为带加密上下文的新请求申请槽位。`blk_ksm_get_slot_for_key()` 先查找已经装入目标密钥的槽位。

- **命中**　增加引用计数（reference count），直接复用该槽位。即使空闲列表为空，命中的请求也能继续提交。
- **未命中**　从空闲列表选取槽位并调用 `keyslot_program`。若当前没有空闲槽位，调用方等待唤醒，随后重新查找目标密钥。

![密钥槽复用、按需编程和能力校验失败后的清理](images/qnx-encrypted-storage-architecture-m02.svg)

`crypto_qti_virt_program_key()` 先发送 `FBE_VERIFY_CRYPTO_CAPS`，校验通过后才发送 `FBE_SET_KEY_V2`。校验失败和设置失败都会产生 `program key failed` 日志。

本版本的 `virtblk_crypto_qti_keyslot_program()` 在编程失败后调用 `crypto_qti_virt_invalidate_key()`，用清理结果覆盖原错误码。**清理成功时，回调返回 0，槽位管理器按编程成功处理。** 清理失败时，调用方只收到清理错误。原始编程错误保留在日志中。

### 3.3 块请求提交与完成

对协商了 ICE 扩展的设备，`virtio_queue_rq()` 调用 `virtblk_get_ice_info()` 填充扩展头 `virtio_blk_ice_info`。`virtblk_add_req()` 将扩展头附在标准请求头之后，连同数据描述符一起提交。

| 字段 | 取值 |
|---|---|
| `activate` | 请求持有 `crypt_keyslot` 时为真，否则为假 |
| `ice_slot` | 启用时取 `blk_ksm_get_slot_idx(req->crypt_keyslot)`，表示 Guest 虚拟槽号 |
| `data_unit_num` | 启用时取 `req->crypt_ctx->bc_dun[0]`，表示本次请求的起始 DUN |

请求头中的 `ice_slot` 只标识 Guest 虚拟槽位。虚拟槽位与 ICE 物理槽位的对应关系由平台后端管理。请求完成后，块层释放槽位引用。最后一个引用释放后，槽位重新进入空闲列表，其密钥仍可供后续请求复用。

若申请槽位返回错误，`blk_mq_submit_bio()` 设置 `bio->bi_status`，调用 `bio_endio()` 并释放请求。该请求在 `virtio_queue_rq()` 之前结束。QNX 的 `fde_be` 可能记录了控制请求失败，`qvm` 则收不到这笔块读写请求。

### 3.4 GVM 重启与资源释放

GVM 重启后，Android 内核重新初始化虚拟块设备及槽位管理器。宿主的 `fde_be` 和 UFS 驱动可以持续运行。QNX 的 `fde.h` 声明了按虚拟机标识清理密钥的 `fbe_clear_vm_keys(vm_id)`，`fde_be` 引用了 VMM 事件注册和清理接口。单次 GVM 重启是否完成槽位清理，取决于宿主收到的事件及处理结果。`qvm` 进程号变化本身无法证明槽位已清空或 UFS 控制器已复位。

## 4. Android 加密存储初始化

### 4.1 分区挂载与超级块探测

`init` 在第一阶段挂载 `/metadata`，在 `late-fs` 阶段执行 `mount_all --late` 处理 `/data`。`checkpoint=block` 声明卷支持块级检查点。`fs_mgr` 先请求 `vold` 恢复已有检查点，再查询本轮是否需要检查点。

当启动控制服务明确报告当前系统槽位尚未标记成功，或 `/metadata/vold/checkpoint` 可读且内容不等于字符串 `0` 时，`cp_needsCheckpoint()` 可返回真。若需要检查点且尚无 `bow`，`fs_mgr` 创建映射，用其设备路径替换本轮挂载项的下层设备。创建失败时跳过该挂载项。

对于已有加密卷，`fs_mgr` 在建立 `dm-default-key` 之前看到的是密文。`read_ext4_superblock()` 从当前块设备偏移 1024 字节处读取超级块，检查魔数（magic number）、版本和每组索引节点数。即使 `pread()` 返回了完整数据，这些字段也可能不符合 ext4 格式。

此时 `fs_mgr` 设置 `FS_STAT_INVALID_MAGIC`，`mount_with_alternatives()` 将 `mount_errno` 记为 `EINVAL`，跳过该设备的 `mount()` 系统调用。对已有加密卷而言，这一结果可以出现在正常启动过程中。

### 4.2 建立加密映射并挂载 ext4

`fileencryption` 和 `keydirectory` 共同满足 `should_use_metadata_encryption()` 的条件。下图记录已有加密卷的正常挂载流程，本轮未启用检查点，分区也未被判定为已擦除。

![已有加密卷的超级块探测、映射挂载与用户 0 初始化](images/qnx-encrypted-storage-architecture-m01.svg)

`fs_mgr` 调用 `vdc cryptfs mountFstab`，`vdc` 通过 Binder 请求 `vold` 建立映射。`fscrypt_mount_metadata_encrypted()` 读取卷密钥材料，再由 `create_crypto_blk_dev()` 建立 `default-key` 映射表。

`vold` 启动时可预建名为 `userdata` 的空 DM 设备。若设备处于挂起状态（suspended），`vold` 装载映射表、激活设备并等待设备节点就绪。否则，`vold` 直接创建带映射表的设备。

映射就绪后，`mount_via_fs_mgr()` 通过 `fs_mgr_do_mount()` 再次检查 ext4。此时读取的是映射设备，`fs_mgr_do_mount_helper()` 实际调用 `__mount()` 挂载 `/data`。首次挂载失败时，该函数调用 `check_fs()` 并重试一次。

**设备节点存在、映射表激活和文件系统挂载成功是三个独立的观测结果。** 本版本的 `fscrypt_mount_metadata_encrypted()` 忽略了 `mount_via_fs_mgr()` 的返回值。即使最后一步失败，外层仍尝试设置 `ro.crypto.metadata.enabled=true` 并返回成功。实际挂载结果以相应进程的挂载表为准。

### 4.3 系统密钥与用户存储初始化

`init.rc` 依次将 `late-fs` 和 `post-fs-data` 加入事件队列。`mount_all` 返回失败不会自动取消已排队的后续动作。即使 `mountFstab` 失败，`fs_mgr` 仍会记录卷的元数据加密状态，并在汇总错误前尝试设置 `ro.crypto.type=file`。挂载报错后，`init` 仍可能执行以下命令。

| `post-fs-data` 命令 | `vold` 入口 | 处理内容 |
|---|---|---|
| `installkey /data` | `fscrypt_initialize_systemwide_keys()` | 安装系统 DE 密钥和本次启动专用的密钥 |
| `init_user0` | `fscrypt_init_user0()` | 准备用户密钥目录，必要时创建用户 0 的密钥，加载已有用户的 DE 密钥，为用户 0 准备 DE 存储 |

用户 0 是 Android 系统用户（system user）。`init_user0` 调用 `fscrypt_prepare_user_storage()` 时传入 `STORAGE_FLAG_DE`。支持文件系统密钥环（filesystem keyring）的设备还会尝试重新安装已缓存的 CE 密钥。这一过程与乘员首次解锁各自的 CE 存储相互独立。

### 4.4 挂载错误与格式化条件

初次探测或挂载未成功时，`fs_mgr` 对 `EBUSY` 和 `EACCES` 以外的错误检查格式化条件。`partition_wiped()` 只读取设备起始的 4 KiB。完整读取且内容全为 `0x00` 或全为 `0xff` 时，函数将该设备判为已擦除。这个判定只覆盖所读区域。

| 入口 | 触发条件 | 处理及返回结果 |
|---|---|---|
| `fs_mgr` 挂载已有卷 | 未进入已擦除分支，配置了 FBE 和元数据密钥目录 | 调用 `mountFstab`。失败时累计错误，最终返回 `FS_MGR_MNTALL_FAIL` |
| `fs_mgr` 初始化已擦除卷 | `/data` 具有 `formattable` 标志，`partition_wiped()` 返回真 | 恢复原设备路径并尝试撤销本轮 `bow` 映射。调用 `encryptFstab`，指定 `shouldFormat=true`。若命令失败，再尝试 `fs_mgr_do_format()` |
| `fs_mgr` 格式化回退 | `fs_mgr_do_format()` 已执行 | 成功后重新处理该挂载项。失败时设置 `FS_MGR_MNTALL_DEV_NEEDS_RECOVERY`。该状态保留到函数结束且没有累计错误时，才返回给 `init` |
| 定制 `vold` 检测格式化标志 | `mountFstab` 处理 `/data` 时，`misc` 尾部的标志有效且清除成功 | `judge_if_force_format_data()` 在首次读取密钥前置位 `force_format`。标志与分区头部的 BCB 分开存放 |
| 定制 `vold` 读取密钥失败 | `read_key()` 首次失败 | 置位 `force_format` 并重试一次。再次读取失败则返回错误 |

`force_format` 生效后，`vold` 尝试清理旧卷密钥状态、生成新密钥并创建加密映射，成功后才在映射设备上格式化 ext4。**旧密钥状态的清理早于文件系统格式化。** 格式化失败时，原有密钥状态也可能已经改变。

`ro.crypto.state` 既非空也非 `encrypted` 时，`vold` 在读取密钥之前返回错误。`create_crypto_blk_dev()` 在加载映射表、激活或等待设备时失败，也会直接返回错误。这些失败均不触发 `read_key()` 的重试分支。

若原设备上的 ext4 能直接挂载，但配置要求元数据加密，`fs_mgr` 还可在卸载成功后请求 `encryptFstab` 执行原地加密（in-place encryption）。因此 `encryptFstab` 日志需要结合 `shouldFormat` 和后续执行结果解释。

## 5. Recovery 启动机制

### 5.1 Android 写入恢复请求

普通启动时，若 `ro.crypto.type=file` 且未运行通用系统镜像（Generic System Image，GSI），`ExecVdcRebootOnFailure()` 在 `vdc --wait cryptfs init_user0` 失败后调用 `reboot_into_recovery()`。`init` 将以下内容写入 `misc`，写入和 `fsync()` 成功后才触发 `reboot,recovery`。字段中的 `\n` 表示换行符。

```text
command  = boot-recovery
recovery = recovery\n--prompt_and_wipe_data\n--reason=init_user0_failed\n
```

`write_bootloader_message(options)` 从全零的 2 KiB 结构体开始填充 `command` 和 `recovery`。若之后没有其他写入，QNX 读到的启动成功标志 `reserved[2]` 也为零。

该平台的启动控制硬件抽象层（Boot Control Hardware Abstraction Layer，Boot Control HAL）在 `mark_boot_successful()` 中将 `reserved[2]` 和当前槽位的成功标志置为 `'y'`。启用检查点时，`vold` 可在 `cp_commitChanges()` 中调用 `markBootSuccessful()`。VMM 使用本轮实际读到的值。

用户空间重启（userspace reboot）期间，`init_user0` 失败走 `reboot,userspace_failed,init_user0` 分支，不通过上述函数写入提示参数。

### 5.2 GVM 停止与重新启动

Android 通过 BCB 传递恢复请求。`reboot,recovery` 触发本轮 GVM 重启，平台定制的 `ResetPVM()` 对 `recovery` 目标直接返回。宿主侧收到的是虚拟机事件，启动模式由后续的 BCB 解析决定。

下图采用 `vm_restart_mode_manual=1` 的配置，假定 `vdev-msm` 观察到 `PSCI_SYSTEM_RESET`，且没有优先处理的看门狗（watchdog）或关机事件。图中的 Android 和 `qvm` 分别代表重启前后的两轮实例。

![Android 写入提示请求后，QNX 重启 GVM 并选择下一轮启动模式](images/qnx-encrypted-storage-architecture-m03.svg)

`qvm` 终止时，`vdev-msm` 上报 `VM_EVENT_RESTART_SELF`。`vmm_service` 完成停止流程后，通过 QNX 消息向 `vmm_lifecycle` 发送 `GVM_EVENT_DOWN`。若未请求关机，`vmm_lifecycle` 发出内部 `START_GUEST` 脉冲，再通过 `/dev/vmm` 请求启动 GVM。手动重启模式（manual restart mode）下的启动请求由生命周期服务自动发起。

### 5.3 BCB 命令与参数解析

`vm_load_img()` 在每轮加载 Android 镜像前调用 `get_gvm_boot_slot_info()`，包括首次启动。`check_for_recovery_boot_slot_info()` 从 `la_misc` 读取 BCB，依次检查命令和参数前缀。

| BCB 匹配条件 | 解析结果 |
|---|---|
| `command` 不以 `boot-recovery` 开头 | `recovery_flag = 0`，不检查参数 |
| 命令匹配，`recovery` 以 `recovery\n--wipe_data` 或 `recovery\n--fastboot` 开头，或首字节为零 | `recovery_flag = 1` |
| 命令匹配，`recovery` 以其他内容开头，如 `recovery\n--prompt_and_wipe_data` | `recovery_flag = 0`，打印 `No recovery command found` |

**`No recovery command found` 表示命令前缀已经匹配，但参数未被接受。** 分区读取失败有独立的错误返回。Android 的 `--prompt_and_wipe_data` 能由 Recovery 识别，却不能单独触发该版本 QNX 的 Recovery 分支。

### 5.4 启动模式选择

动态分区模式下，VMM 为每个 GVM 上下文维护重试计数（retry counter）`retry_cnt`，初值为 7。每轮读取成功后，`reserved[2]` 为 `'y'` 时计数重置为 7，其他值使正数计数减 1，已为 0 则保持不变。**计数由启动成功标志更新，与参数是否匹配无关。**

| BCB 请求 | 成功标志 | 新计数 | 启动模式 |
|---|---|---|---|
| 匹配 | 任意 | 按标志更新 | Recovery |
| 未匹配 | `'y'` | 7 | 普通启动 |
| 未匹配 | 其他值 | 大于 0 | 普通启动 |
| 未匹配 | 其他值 | 0 | 强制 Recovery |

计数归零只改变内存中的 `recovery_flag`，BCB 保留原始参数。计数更新发生在创建 `qvm` 之前，因此检查次数与成功创建的 `qvm` 进程数未必相等。VMM 重建 GVM 上下文时重新初始化计数。

普通启动时，`get_config_linux()` 在内核命令行（kernel command line）或 bootconfig 中追加 `androidboot.force_normal_boot=1`。第一阶段 `init` 检测到该参数后，将根目录切换到 `/first_stage_ramdisk`。Recovery 分支省略该参数。

### 5.5 Recovery 参数与数据清除

Recovery 进程没有收到显式操作参数时，`get_args()` 从 BCB 提取选项。启动模式决定运行哪个环境，操作参数决定 Recovery 在该环境中执行的动作。

| 触发条件 | 选项与原因 | 执行动作 |
|---|---|---|
| 普通启动、原生 FBE、非 GSI，`init_user0` 或 `enablefilecrypto` 命令失败 | `--prompt_and_wipe_data`，原因分别为 `init_user0_failed`、`enablefilecrypto_failed` | 显示重试和恢复出厂设置选项。选择恢复出厂设置并再次确认后才调用 `WipeData()` |
| 原生 FBE 下，`init` 创建目录时设置加密策略失败 | `--prompt_and_wipe_data`，原因为 `set_policy_failed:<目录>` | 同样进入提示流程 |
| 非 GSI，`fs_mgr` 返回 `FS_MGR_MNTALL_DEV_NEEDS_RECOVERY` | `--wipe_data`，原因为 `fs_mgr_mount_all` | 直接进入 `WipeData()` 分支 |

`FS_MGR_MNTALL_FAIL` 不触发上表的 `--wipe_data` 分支。第 4 节中的密钥重建和卷格式化可在正常启动期间发生，与 Recovery 中的清除操作分属不同执行路径。

## 6. 故障定位

### 6.1 块设备与实际挂载关系

系统属性只能说明加密配置或执行状态。`/proc/1/mountinfo` 记录 `init` 所见的挂载关系，读取该文件需要相应权限。以下查询均为只读操作。

```bash
adb shell getprop ro.boot.fstab_suffix
adb shell getprop ro.crypto.type
adb shell getprop ro.crypto.metadata.enabled
adb shell 'grep -E "^[^ ]+ [^ ]+ [^ ]+ [^ ]+ /(data|metadata) " /proc/1/mountinfo'
adb shell 'ls -l /dev/block/by-name/userdata /dev/block/by-name/metadata /dev/block/by-name/misc'
adb shell 'for d in /sys/block/dm-*; do
  [ -r "$d/dm/name" ] || continue
  echo "$d"
  cat "$d/dev" "$d/dm/name"
  ls -l "$d/slaves"
done'
```

`mountinfo` 第 5 列是挂载点（mount point），第 3 列是主次设备号（major:minor）。`/data` 对应的设备号可与 `/sys/block/dm-*/dev` 关联。`dm/name` 给出映射名称，`slaves/` 列出下层设备。如果 `userdata` 映射的下层仍为 `dm-N`，该设备的 `dm/name` 可以确认是否存在 `bow`。

### 6.2 超级块与映射表日志

| 日志特征 | 产生位置 | 能够确认的事实 |
|---|---|---|
| `Invalid ext4 superblock` | `fs_mgr` 的 `read_ext4_superblock()` | 已读足数据，ext4 结构校验未通过。在加密映射之前探测密文可出现此记录 |
| `skipping mount due to invalid magic` | `mount_with_alternatives()` | 跳过当前设备的挂载调用，继续处理其他候选项或加密分支 |
| `Can't read '<device>' superblock` | `fs_mgr` 的 `pread()` | 读取出错或返回字节数不足，未完成结构校验 |
| `DM_TABLE_LOAD failed` | DM 映射表装载 | 内核未接受该映射表。具体原因取决于映射目标及同期内核日志 |
| `EXT4-fs` 报 `unable to read superblock` | Linux 的 `ext4_sb_bread_unmovable()` 返回错误 | 内核未读到超级块，尚未检查魔数。该日志不能证明磁盘上的超级块已损坏 |
| `fs_mgr_do_mount failed` | `vold` 的 `mount_via_fs_mgr()` | 映射设备挂载失败。外层 `mountFstab` 仍可能返回成功 |

### 6.3 错误码传播

以下路径对应第 7 节记录的能力校验和清理错误。QNX 的 `errno`、FBE 协议响应和 Android 内核返回值分属不同接口。

| 位置 | 错误及其含义 |
|---|---|
| QNX 磁盘访问层 | `drvr_close_lun()` 经函数表调用 `devb_close_lun()`，后者直接返回 `close(alun->fd)` 的结果。错误码 5 对应输入输出错误（I/O error，`EIO`） |
| QNX FBE | 本地 `libfde_lib.so.1` 样本中，`fbe_verify_crypto_capabilities()` 在 `devctl()` 之后关闭设备。关闭失败可单独产生 `FDE_BLOCK_DEVICE_ERROR`（−4） |
| Android HAB 前端 | `verify_crypto_capabilities()` 将协议状态 −4 转为 `-EINVAL`（−22）。随后清理失败，槽位回调最终返回 `-ECOMM`（−70） |
| Android 块层 | `errno_to_blk_status()` 对 −70 没有专门映射，返回 `BLK_STS_IOERR`。该状态向上层报告为 `-EIO` |

`send_fbe_req()` 在 HAB 句柄有效时以 `habmm_socket_close()` 的结果覆盖 `ret`。`ret = 0` 只说明最终返回值为零。命令结果还取决于收发过程和 `response.status`。案例中的 `-EINVAL` 发生在能力校验阶段，同一次编程调用尚未发送 `FBE_SET_KEY_V2`。

### 6.4 跨系统日志关联

以下检索项按存储请求、挂载和重启事件分组。`QNX_BOOT.log` 与 `ANDROID_UART.log` 为归档日志文件名示例。

```bash
rg -n -C 3 'OCS|FBE_VERIFY_CRYPTO|FBE_GET_CRYPTO|Failed in closing|DCMD_CAM_' QNX_BOOT.log
rg -n -C 3 'verify_crypto_capabilities|program key failed|invalidate key failed|superblock|DM_TABLE_LOAD' ANDROID_UART.log
rg -n -C 3 'mountFstab|fs_mgr_do_mount|force_format|init_user0|Restarting system|Got .* arguments' ANDROID_UART.log
rg -n -C 3 'No recovery command|retry_cnt|is_recovery:|VDEV_CTRL_TERMINATE|DOWN event' QNX_BOOT.log
```

| 待确认事项 | 关联依据 |
|---|---|
| 槽位编程失败发生在哪一步 | 同一虚拟机、同一槽号的校验、设置与清理结果。清理也会调用槽位映射接口，单条 `DCMD_CAM_MAP_ICE_SLOT` 日志不足以判定槽位耗尽 |
| UFS 异常与关闭设备失败是否相关 | 对齐时钟后，比对请求标签（tag）、操作码（opcode）、逻辑单元号（Logical Unit Number，LUN）、文件描述符（file descriptor，fd）和控制器复位记录 |
| 哪一轮 GVM 进入 Recovery | 宿主运行时间、VMM 和 `qvm` 的进程号、每轮 BCB 字段、`retry_cnt` 和最终 `is_recovery`。Android 的重启日志本身无法确认 QNX 观察到的复位事件 |
| 是否实际清除了数据 | `vold` 的密钥重建、格式化结果，以及 Recovery 接收的选项、用户确认记录和 `WipeData()` 执行结果 |

诊断记录仅需操作标识、时间和结果。密钥材料及 HAB 原始载荷不属于采集范围。

## 7. 整机重启后进入 Recovery 的案例分析

### 7.1 现场记录

一次整机重启压力测试中，Android 首次报告 `init_user0` 失败后，串口随即出现请求 Recovery 的重启日志。**同一 VMM 进程先后启动了 8 个 `qvm` 实例，前 7 次选择普通启动，第 8 次选择 Recovery。** `is_recovery:0` 说明 VMM 以普通配置创建了进程，无法证明 Android 完成了启动。

下表来自历史串口和宿主日志摘录。首条 UFS 整体命令状态（Overall Command Status，OCS）异常记为 T0。Recovery 启动后时钟发生变化，最后一项采用 Recovery 自身的启动计时。

| 相对时间 | 来源 | 记录 |
|---|---|---|
| T0 | QNX UFS | `ufshc_transfer_rsp_status: OCS - INVAL STATUS (0xf)` |
| 约 +0.3 秒 | QNX FBE | `FBE_VERIFY_CRYPTO_CAPABILITIES` 关闭设备失败，返回 −1，错误码 5 |
| 随后 | Android 内核 | `verify_crypto_capabilities` 记录 `status = -4`，编程返回 −22，清理返回 −70 |
| 随后 | Android 块层、ext4 | DM 设备报告 I/O 错误，`unable to read superblock` |
| 约 +1.1 秒 | `keystore2` | 无法打开 `persistent.sqlite`，进程收到 `SIGABRT` |
| 紧接其后 | Android 串口 | `cryptfs init_user0 Failed`，随后出现 `Restarting system with command 'recovery'` |
| 约 +1.3 秒起 | QNX VMM | 多次出现 `No recovery command found` |
| 约 +23.1 秒 | QNX VMM | 第 8 次启动记录 `is_recovery:1` |
| Recovery 启动约 3.65 秒 | Recovery | `Boot command: boot-recovery` 和 `Got 3 arguments from boot message` |

另一次 GVM 启动中出现了 `DM_TABLE_LOAD failed` 和 `mountFstab ... /data Failed`。该轮错误发生在建立设备映射时，与首轮已记录的超级块读取错误分属不同启动轮次。首轮的 SQLite 错误码 14 表示数据库无法打开，现有记录不足以判定数据库损坏。

### 7.2 第 8 次启动的计数推演

现场保留了 7 条 `No recovery command found` 日志，未保留每轮完整的 `retry_cnt` 和 BCB 原文。下表假设每次镜像加载前的检查都对应一次 `qvm` 启动。首次检查读到 `'y'` 且没有恢复请求。从第 2 次起，每轮都读到非 `'y'` 的成功标志和 `--prompt_and_wipe_data` 参数。

| 启动轮次 | 推算计数 | 日志中的启动模式 |
|---|---|---|
| 第 1 次 | 7 | 普通启动 |
| 第 2 至第 7 次 | 6、5、4、3、2、1 | 普通启动 |
| 第 8 次 | 0 | Recovery |

最后一轮先解析 BCB 参数，再更新重试计数，因此 `No recovery command found` 和 `is_recovery:1` 可以同时出现。若首次检查读到的已经是非 `'y'`，在其余条件不变时，第 7 次检查就会归零。

`Got 3 arguments from boot message` 的计数包含程序名和两个选项。结合 `init_user0` 失败记录，源码对应的选项是 `--prompt_and_wipe_data` 和 `--reason=init_user0_failed`。参数内容属于推断，现有日志也未证实执行了数据清除。

### 7.3 证据边界

UFS 的 OCS 异常比 FBE 关闭设备失败早约 0.3 秒。历史摘录缺少可关联两者的请求标识，也没有将失败的槽位操作对应到某次超级块读取。UFS 首次异常的原因和 `close()` 报告 `EIO` 的来源仍未确定。

QNX 的 FBE 核心库和 UFS 驱动以预编译文件交付。第 6 节的关闭错误处理取自本地库样本，其构建标识（Build ID）尚未与故障设备比对。第 1、2 节的设备命名和 fstab 来自本地 Gen4 配置，现场未保留该轮实际加载的 fstab。

## 8. 源码索引

| 实现位置 | 关键配置或入口 |
|---|---|
| QNX `la_dp_enabled_a.config`、`la_dp_enabled_b.config` | `vdev-virtio-blk.so` 的 `hostdev`、`vmid`、`dio` |
| Android `*-vm-la.dtsi`、`fstab_AB_dynamic_partition_variant.gen4.qti`、`system/core/fs_mgr/fs_mgr_fstab.cpp` | `rename_blk`、`androidboot.fstab_suffix`、`GetFstabPath()` |
| Android `init.target.rc`、`system/core/rootdir/init.rc`、`system/core/fs_mgr/fs_mgr.cpp` | `CheckpointManager::Update()`、`read_ext4_superblock()`、`mount_with_alternatives()`、`fs_mgr_mount_all()` |
| Android `system/core/libcutils/partition_utils.cpp`、`system/vold/Checkpoint.cpp` | `partition_wiped()`、`cp_needsCheckpoint()`、`cp_commitChanges()` |
| Android `system/vold/MetadataCrypt.cpp`、`FsCrypt.cpp`、`Keystore.cpp` | `fscrypt_mount_metadata_encrypted()`、`create_crypto_blk_dev()`、`fscrypt_init_user0()`、`Keystore::exportKey()` |
| Linux `fs/crypto/inline_crypt.c`、`drivers/md/dm-default-key.c`、`fs/ext4/super.c` | `fscrypt_set_bio_crypt_ctx()`、`default_key_ctr()`、`default_key_map()`、`ext4_fill_super()` |
| Linux `block/blk-crypto.c`、`blk-mq.c`、`keyslot-manager.c`、`blk-core.c` | `blk_crypto_start_using_key()`、`blk_mq_submit_bio()`、`blk_ksm_get_slot_for_key()`、`errno_to_blk_status()` |
| Linux `drivers/block/virtio_blk.c`、`virtio_blk_qti_crypto.c` | `virtblk_get_ice_info()`、`virtblk_crypto_qti_keyslot_program()` |
| Linux `drivers/soc/qcom/crypto-qti-virt.c` | `send_fbe_req()`、`verify_crypto_capabilities()`、`crypto_qti_virt_program_key()` |
| QNX `fde.h`、`disk_accessor/drvr.c`、`drvr_devb.c` | `fbe_verify_crypto_capabilities()` 接口、`drvr_close_lun()`、`devb_close_lun()` |
| Android `system/core/init/builtins.cpp`、`reboot.cpp`、`first_stage_init.cpp` | `ExecVdcRebootOnFailure()`、`queue_fs_event()`、`ResetPVM()`、`ForceNormalBoot()` |
| Android `hardware/qcom/bootctrl/1.1/libboot_control_qti/libboot_control_qti.cpp` | `mark_boot_successful()` |
| Android `bootable/recovery/bootloader_message/bootloader_message.cpp`、`recovery_main.cpp`、`recovery.cpp` | `write_bootloader_message()`、`get_args()`、`prompt_and_wipe_data()` |
| QNX `sdm-host_la.dts`、`vdev-msm.c`、`vmm_lifecycle.c`、`vmm_drv.c` | `vm_restart_mode_manual`、`VM_EVENT_RESTART_SELF`、`GVM_EVENT_DOWN`、`START_GUEST` |
| QNX `lcm_utils.c`、`vmm_drv.h`、`vmm_fsm.c`、`vmm_utils.c` | `check_for_recovery_boot_slot_info()`、`MAX_RETRY_CNT`、`get_gvm_boot_slot_info()`、`get_config_linux()` |
