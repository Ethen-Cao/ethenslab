---
title: 基于 KVM 和 QEMU 搭建 Linux 桌面虚拟机
type: tool-guide
status: reviewed
publish: true
description: 在 Ubuntu 上部署 Debian Xfce 桌面，比较用户模式网络、NAT、桥接与网卡直通，配置本地代理、目录共享和 Antigravity App，并验证桌面连接与正常关机。
date: '2026-12-27'
updated: '2026-12-27'
tags:
- KVM
- QEMU
- libvirt
- Debian
- virtiofs
- Antigravity
---

# 基于 KVM 和 QEMU 搭建 Linux 桌面虚拟机

Linux 桌面虚拟机（Virtual Machine，VM）为开发工具提供独立的系统、账号和桌面会话。Ubuntu 宿主机（host）通过内核虚拟机（Kernel-based Virtual Machine，KVM）执行客户机（guest）代码，QEMU 提供虚拟设备，libvirt 管理创建、启动和关机。Debian 客户机运行 Xfce、Firefox ESR 和 Google Antigravity App，只与宿主机共享指定工作目录。

客户机直连 Google 登录页和 Antigravity 站点超时，改用宿主机已有的回环代理（loopback proxy）后访问成功。具体路径和备选方案见[网络配置与选型](#网络配置与选型)。宿主机通过 [`virtiofs` 共享工作目录](#共享工作目录)查看客户机生成的文件，无需开放网络文件服务或共享整个家目录。

## 部署基线与验收范围

| 项目 | 2026-12-26 部署记录 |
| --- | --- |
| 宿主机 | Ubuntu 24.04.3 LTS，x86-64，Intel Core Ultra 9 185H，16 核 22 线程，标称内存 32 GB |
| 虚拟化环境 | QEMU 8.2.2，libvirt 10.0.0，`virtiofsd` 1.10.0，系统连接 `qemu:///system` |
| 客户机 | Debian 13.8 `generic-amd64`，Xfce，LightDM，`en_US.UTF-8`，美式键盘 |
| 计算资源 | 4 个虚拟处理器（virtual CPU，vCPU），`host-passthrough`，内存 8 GiB |
| 固件和磁盘 | Q35，统一可扩展固件接口（Unified Extensible Firmware Interface，UEFI），OVMF，60 GiB 的 `qcow2` 虚拟盘，VirtIO 磁盘和网卡 |
| 网络与显示 | QEMU 用户模式网络（user-mode networking），按应用配置代理，本机 SPICE（Simple Protocol for Independent Computing Environments）查看器，禁用剪贴板同步和文件传输 |
| 现场已验收 | 独立 QEMU 完成初始化后转入 libvirt 管理。Xfce 正常登录，查看器可连接，共享目录可双向读写，Antigravity App 2.43.1 启动到欢迎页，登录站点可达，客户机可正常关机 |
| 未验收 | 下文由 libvirt 首次引导的简化流程未端到端执行。未验证 Google 账号登录、模型调用和应用自主写文件。其他网络模式仅供选型 |

虚拟机仍共享物理资源。`host-passthrough` 会向客户机暴露部分[宿主机处理器特征](https://www.qemu.org/docs/master/system/qemu-cpu-models.html)。语言和时区（time zone）影响界面与时间显示，公网出口由路由和代理决定。共享目录中的写入和删除会直接修改宿主机文件。

以下命令用 `dev-desktop`、`vmuser`、`/home/vm-workspace` 和端口 `8080` 表示示例虚拟机、账号、共享目录和代理监听端口。操作已有虚拟机时，先用 `virsh -c qemu:///system list --all` 和 `virsh -c qemu:///system dumpxml 虚拟机名` 核对真实配置，跳过新建步骤。`10.0.2.2` 是本次 QEMU 网络实际使用的虚拟宿主地址。

## 准备 Ubuntu 宿主机

### 检查硬件和可用空间

```bash
lscpu | grep -E 'Model name|Virtualization|^CPU\(s\)'
lsmod | grep kvm
ls -l /dev/kvm
free -h
df -h / /home
id
```

确认固件已启用 Intel VT-x 或 AMD-V，存在 `/dev/kvm`。按日常负载下的可用内存分配资源。4 vCPU 不独占四个物理核心，8 GiB 是本例起点。宿主机同时编译或运行其他虚拟机时，观察 `free -h` 和 `vmstat 1`，持续换页时减少并发负载。

本次 `/home` 独立挂载，可用空间多于根分区，虚拟盘放在 `/home/libvirt-images`。`qcow2` 以写时复制（copy-on-write，CoW）方式按需分配空间。60 GiB 是客户机可见容量，转换镜像时还要为源盘和目标盘并存预留空间。用 `du -h` 查看文件实际占用，用 `df -h` 监测分区余量。

### 安装管理工具并分配目录权限

在 [Ubuntu 的 libvirt 环境](https://ubuntu.com/server/docs/how-to/virtualisation/libvirt/)中，只有受信任的管理员应加入 `libvirt` 组。以下命令在宿主机普通用户的 Bash 终端执行。

```bash
sudo apt update
sudo apt install qemu-system-x86 qemu-system-gui qemu-utils ovmf virtiofsd \
  libvirt-daemon-system libvirt-daemon-driver-qemu libvirt-clients \
  virt-manager virt-viewer acl curl openssl genisoimage libxml2-utils
sudo systemctl enable --now libvirtd.socket
sudo adduser "$(id -un)" libvirt
```

完整注销并重新登录 Ubuntu。下文的 `virsh` 命令均显式指定系统连接 `qemu:///system`。在虚拟机管理器（Virtual Machine Manager，virt-manager）中选择相同连接。

```bash
virsh -c qemu:///system uri
virsh -c qemu:///system list --all
virsh -c qemu:///system pool-list --all
getent passwd libvirt-qemu
ls /usr/share/OVMF/OVMF_{CODE,VARS}_4M.fd
```

以下步骤只用于全新目录。先确认路径没有被占用。访问控制列表（Access Control List，ACL）只给 Ubuntu 上的 `libvirt-qemu` 进程授予镜像目录的穿越权限。镜像文件另行授权。其他发行版需核对 QEMU 的实际运行账号。

```bash
sudo mkdir -m 0700 /home/libvirt-images &&
  sudo setfacl -m "u:libvirt-qemu:--x,u:$(id -un):rwx" /home/libvirt-images
sudo mkdir -m 0700 /home/vm-workspace &&
  sudo chown "$(id -u):$(id -g)" /home/vm-workspace
stat -c '%u:%g %a %n' /home/vm-workspace
getfacl /home/libvirt-images
```

若目录已经存在，保留原有权限和存储池（storage pool），核对后复用。首次使用时可在 virt-manager 的连接详情中创建目录型存储池，目标为 `/home/libvirt-images`。下文直接指定磁盘路径。管理工具不需要穿越个人家目录。

## 从 Debian 云镜像创建客户机

现场先在独立 QEMU 中通过临时远程连接安装桌面和应用，撤销临时授权并关机，再将独立磁盘镜像交给 libvirt 管理。迁移时保留网卡地址，以匹配首次引导生成的网络配置。

下文的简化流程由 libvirt 从首启起管理新盘，通过本地串口控制台（serial console）登录，省去临时远程连接和从临时盘到正式盘的第二次转换。切勿让两个 QEMU 进程同时写同一块盘。

### 校验镜像并扩容

从下载镜像到弹出首次启动介质，宿主机命令都在同一 Ubuntu Bash 终端执行，保留 `build`、`disk` 和 `seed` 变量。选择 [Debian 云镜像](https://wiki.debian.org/Cloud)中的 `generic` 版本，使用通用内核。`latest` 会更新，如需复现某一版，应归档原镜像、版本和摘要。

```bash
dest=/home/libvirt-images
disk=$dest/dev-desktop.qcow2
seed=$dest/dev-desktop-seed.iso
build=$(mkdir -p "$HOME/vm-build" && mktemp -d "$HOME/vm-build/desktop.XXXXXXXX") && (
  set -eu
  umask 077
  cd "$build"
  printf 'Build directory: %s\n' "$build"
  base=https://cloud.debian.org/images/cloud/trixie/latest
  img=debian-13-generic-amd64.qcow2
  for path in "$disk" "$seed"; do
    if [[ -e $path || -L $path ]]; then printf 'Path in use: %s\n' "$path" >&2; exit 1; fi
  done
  curl -fSLO "$base/SHA512SUMS"
  curl -fSLO "$base/$img"
  awk -v name="$img" '$2 == name {print}' SHA512SUMS > image.sha512
  sha512sum -c image.sha512
  qemu-img info "$img"
  qemu-img convert -f qcow2 -O qcow2 "$img" "$disk"
  qemu-img resize "$disk" 60G
  qemu-img check "$disk"
  qemu-img info "$disk"
)
```

若创建临时目录或镜像处理失败，停止后续步骤。`cd`、`set -eu` 和 `exit` 均限于子 Shell，宿主机终端保留原工作目录。确认校验为 `OK`、虚拟容量为 60 GiB，且没有依赖其他文件的后备镜像（backing file）。同一下载站提供的 SHA-512 摘要可以检查传输完整性，无法独立证明来源。扩容先改变块设备容量，分区和文件系统在首次开机后另行核验。

### 制作首次启动介质

[NoCloud 数据源](https://docs.cloud-init.io/en/latest/reference/datasources/nocloud.html)从卷标为 `CIDATA` 的只读光盘读取实例和账号配置。示例适用于宿主机工作目录属主编号为 `1000` 的情形。其他编号先核对客户机是否已有同号账号，再调整 `uid` 或设计权限映射。

继续在上述临时目录操作。`openssl passwd` 交互读取一次性密码，配置中仅放入[密码散列和账号属性](https://docs.cloud-init.io/en/latest/reference/modules.html#users-and-groups)。散列仍需保密，首次登录后更换密码。此流程无需开放安全外壳协议（Secure Shell，SSH）端口。

```bash
(
  set -eu
  umask 077
  cd "$build"
  test -f "$disk"
  hash=$(openssl passwd -6)
  test -n "$hash"
  printf 'instance-id: %s\nlocal-hostname: dev-desktop\n' \
    "$(cat /proc/sys/kernel/random/uuid)" > meta-data
  cat > user-data <<EOF
#cloud-config
users:
  - name: vmuser
    uid: 1000
    groups: [sudo]
    shell: /bin/bash
    lock_passwd: false
    hashed_passwd: '$hash'
ssh_pwauth: false
growpart:
  mode: auto
  devices: ['/']
resize_rootfs: true
runcmd:
  - [systemctl, mask, --now, ssh.service, ssh.socket]
EOF
  genisoimage -quiet -output seed.iso -volid CIDATA -joliet -rock user-data meta-data
  sudo install -o libvirt-qemu -m 0600 seed.iso "$seed"
)
```

[libvirt 10.0 的 QEMU 驱动配置](https://github.com/libvirt/libvirt/blob/v10.0.0/src/qemu/qemu.conf.in#L449-L457)默认启用动态属主调整（dynamic ownership）和原属主记录。普通独占可写盘通常在启动时由 libvirt 调整属主，在关机时尝试恢复，示例不预先更改系统盘属主。若宿主机禁用 `dynamic_ownership` 或使用特殊存储，按[驱动权限要求](https://libvirt.org/drvqemu.html#posix-users-groups)另行授权。只读光盘副本单独授予 `libvirt-qemu` 读取权限。

仅有一个 VirtIO 网卡时，示例采用 `cloud-init` 的默认网络设置，通过动态主机配置协议（Dynamic Host Configuration Protocol，DHCP）获取地址。现场另外提供了 `network-config`。`ssh_pwauth: false` 仅禁止 SSH 密码认证，`runcmd` 在首次初始化后期停用服务和套接字（socket）。首启期间保留用户模式网络且不配置入站转发。

### 定义虚拟机并首次登录

把下面的域定义（domain XML）保存为宿主机上的 `$build/dev-desktop.xml`。虚拟盘和只读光盘使用上一步的路径。libvirt 自动生成实例标识和网卡地址。`memfd` 用于共享内存（shared memory），`workspace` 是挂载标签（mount tag），由客户机选择实际挂载点。

```xml
<domain type='kvm'>
  <name>dev-desktop</name>
  <memory unit='MiB'>8192</memory>
  <memoryBacking>
    <source type='memfd'/>
    <access mode='shared'/>
  </memoryBacking>
  <vcpu>4</vcpu>
  <os>
    <type arch='x86_64' machine='q35'>hvm</type>
    <loader readonly='yes' type='pflash'>/usr/share/OVMF/OVMF_CODE_4M.fd</loader>
    <nvram template='/usr/share/OVMF/OVMF_VARS_4M.fd'>/var/lib/libvirt/qemu/nvram/dev-desktop_VARS.fd</nvram>
    <boot dev='hd'/>
  </os>
  <features><acpi/><apic/></features>
  <cpu mode='host-passthrough'/>
  <clock offset='utc'/>
  <devices>
    <disk type='file' device='disk'>
      <driver name='qemu' type='qcow2' discard='unmap'/>
      <source file='/home/libvirt-images/dev-desktop.qcow2'/>
      <target dev='vda' bus='virtio'/>
    </disk>
    <disk type='file' device='cdrom'>
      <driver name='qemu' type='raw'/>
      <source file='/home/libvirt-images/dev-desktop-seed.iso'/>
      <target dev='sda' bus='sata'/>
      <readonly/>
    </disk>
    <controller type='usb' model='qemu-xhci'/>
    <controller type='virtio-serial' index='0'/>
    <filesystem type='mount' accessmode='passthrough'>
      <driver type='virtiofs'/>
      <source dir='/home/vm-workspace'/>
      <target dir='workspace'/>
    </filesystem>
    <interface type='user'>
      <model type='virtio'/>
    </interface>
    <serial type='pty'><target port='0'/></serial>
    <console type='pty'><target type='serial' port='0'/></console>
    <channel type='unix'>
      <target type='virtio' name='org.qemu.guest_agent.0'/>
    </channel>
    <channel type='spicevmc'>
      <target type='virtio' name='com.redhat.spice.0'/>
    </channel>
    <input type='tablet' bus='usb'/>
    <input type='keyboard' bus='usb'/>
    <graphics type='spice' autoport='no'>
      <listen type='none'/>
      <clipboard copypaste='no'/>
      <filetransfer enable='no'/>
      <gl enable='no'/>
    </graphics>
    <video>
      <model type='virtio' heads='1' primary='yes'>
        <acceleration accel3d='no'/>
      </model>
    </video>
    <rng model='virtio'><backend model='random'>/dev/urandom</backend></rng>
  </devices>
</domain>
```

在 Ubuntu 上确认同名虚拟机和固件变量文件都不存在。`virsh -c qemu:///system define` 能更新已有定义，禁止对正在使用的名称重复执行新建命令。可用 [libvirt 域配置规范](https://libvirt.org/formatdomain.html)核对设备字段。

```bash
(
  set -eu
  cd "$build"
  names=$(virsh -c qemu:///system list --all --name)
  if grep -Fxq dev-desktop <<< "$names"; then exit 1; fi
  sudo test ! -e /var/lib/libvirt/qemu/nvram/dev-desktop_VARS.fd
  virt-xml-validate dev-desktop.xml domain
  virsh -c qemu:///system define --validate dev-desktop.xml
  virsh -c qemu:///system start dev-desktop
  virsh -c qemu:///system console dev-desktop
)
```

按回车显示登录提示，使用 `vmuser` 和一次性密码登录 Debian。串口没有提示时可通过下一节的 `virt-viewer` 查看本机屏幕。在 Debian 执行以下检查，`cloud-init` 失败时先查看 `/var/log/cloud-init-output.log`。

```bash
sudo cloud-init status --wait --long
passwd
id
lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINTS
df -h /
ip -br address
ip route
sudo ss -lntp 'sport = :22'
```

核对初始化状态为 `done`、`vda` 为 60 GiB、根分区已扩展、端口 22 无监听。现场根文件系统约 59 GiB，受分区布局和文件系统开销影响。若仅虚拟盘变大，先定位根分区、文件系统类型和相邻空闲空间，再决定扩容方法。

## 安装桌面与连接查看器

### 在 Debian 配置 Xfce

现场通过 Debian 软件源安装桌面。若客户机无法直连软件源，先按[网络配置与选型](#网络配置与选型)验证代理，再设置 APT。Debian 13 本次安装源中 `policykit-1-gnome` 没有候选版本，使用 `mate-polkit` 提供图形授权提示。

```bash
sudo apt update
sudo apt install --no-install-recommends \
  xfce4 xfce4-terminal xfce4-notifyd xfce4-power-manager \
  lightdm lightdm-gtk-greeter xserver-xorg xserver-xorg-input-libinput \
  x11-xserver-utils xauth xinit xfonts-base libgl1-mesa-dri \
  fonts-dejavu-core fonts-noto-cjk fonts-noto-color-emoji \
  dbus-x11 dbus-user-session gvfs xdg-utils xdg-user-dirs desktop-file-utils \
  gnome-keyring libpam-gnome-keyring libsecret-tools mate-polkit \
  spice-vdagent qemu-guest-agent firefox-esr locales keyboard-configuration \
  curl ca-certificates gnupg git
sudo dpkg-reconfigure locales
sudo update-locale LANG=en_US.UTF-8
sudo dpkg-reconfigure tzdata
sudo dpkg-reconfigure keyboard-configuration
sudo systemctl set-default graphical.target
sudo systemctl enable lightdm
```

在语言区域（locale）对话框中生成 `en_US.UTF-8`，按使用需求选择时区，键盘布局选择 `English (US)`。在 LightDM 中选择 Xfce 会话并保留密码登录，让可插拔认证模块（Pluggable Authentication Modules，PAM）在登录时解锁同密码的 GNOME 密钥环（keyring）。以普通用户创建桌面配置。预置文件时逐级核对属主，避免管理员代建的父目录阻止用户写入。

### 退出初始化并移除光盘

只对已经完成初始化、后续由本地维护的桌面执行以下步骤。先用 `sudo -k` 清除认证缓存，再用 `sudo -v` 验证新密码。如果账号允许免密提权，另开本地控制台验证密码登录。核对持久化的网卡匹配条件和 DHCP 设置。使用云平台持续下发配置时应保留该服务。

```bash
sudo -k
sudo -v
ip -br link
sudo grep -E 'ethernets:|dhcp4:|match:|macaddress:|set-name:|name:' \
  /etc/netplan/50-cloud-init.yaml
```

本次使用 `/etc/netplan/50-cloud-init.yaml`。若文件缺失，先检查实际网络管理工具的持久配置。确认接口匹配并已启用动态取址后，在 Debian 停用后续初始化并关机。

```bash
sudo touch /etc/cloud/cloud-init.disabled
sudo systemctl poweroff
```

按 `Ctrl+]` 退出串口，回到 Ubuntu。确认状态为 `shut off`，光驱 `sda` 对应本次创建的 `$seed`，并核对 `$build` 与下载时打印的临时目录一致。

```bash
virsh -c qemu:///system domstate dev-desktop
virsh -c qemu:///system domblklist dev-desktop --inactive --details
printf 'Build directory: %s\nSeed image: %s\n' "$build" "$seed"
```

以下命令先从持久定义弹出光盘，确认已弹出后再清理宿主机上含密码散列的副本。客户机内可能仍有初始化缓存，首次登录时应已更换一次性密码。只适用于上文创建的新实例。路径不匹配、变量丢失或关机未完成时停止，先查明原因。

```bash
(
  set -eu -o pipefail
  [[ $build == "$HOME"/vm-build/desktop.???????? && -d $build && ! -L $build ]]
  [[ $seed == /home/libvirt-images/dev-desktop-seed.iso ]]
  [[ $(LC_ALL=C virsh -c qemu:///system domstate dev-desktop) == 'shut off' ]]
  cdrom="/domain/devices/disk[@device='cdrom' and target/@dev='sda']"
  config=$(virsh -c qemu:///system dumpxml dev-desktop --inactive)
  [[ $(xmllint --xpath "string($cdrom/source/@file)" - <<< "$config") == "$seed" ]]
  virsh -c qemu:///system change-media dev-desktop sda --eject --config
  config=$(virsh -c qemu:///system dumpxml dev-desktop --inactive)
  [[ $(xmllint --xpath "count($cdrom/source/@file)" - <<< "$config") == 0 ]]
  sudo rm -- "$seed"
  rm -- "$build/user-data" "$build/seed.iso" "$build/meta-data"
)
```

确认不再需要临时下载的镜像、摘要和 XML 副本后，可以清理剩余文件。需要归档时先保留这些文件并跳过此段。`rmdir` 只移除空目录，不会删除其他文件或位于 `/home/libvirt-images` 的系统盘。

```bash
(
  set -eu
  [[ $build == "$HOME"/vm-build/desktop.???????? && -d $build && ! -L $build ]]
  rm -- "$build/debian-13-generic-amd64.qcow2" "$build/SHA512SUMS" \
    "$build/image.sha512" "$build/dev-desktop.xml"
  rmdir -- "$build"
)
```

在 Ubuntu 重新启动客户机并连接查看器。

```bash
virsh -c qemu:///system start dev-desktop &&
  virt-viewer --connect qemu:///system --attach --auto-resize=always dev-desktop
```

### 区分显示通道和管理通道

本例的 SPICE 显示服务设置 `listen type='none'`，无独立网络监听地址。现场普通连接未能显示桌面，改用 [virt-viewer 的 `--attach`](https://manpages.ubuntu.com/manpages/noble/man1/virt-viewer.1.html) 通过 libvirt 附加连接后恢复。关闭窗口仅断开显示会话。

| 功能 | 客户机组件与通道 | 验证方式 |
| --- | --- | --- |
| 显示和分辨率调整 | `spice-vdagent` 与 `com.redhat.spice.0` | 在 Xfce 终端执行 `pgrep -a spice-vdagent`，调整窗口前后对比 `xrandr --current` 的 `current` 字段 |
| 跨端剪贴板与文件传输 | `graphics` 下的 `clipboard` 和 `filetransfer` | 本例两项均关闭。需要文字互通时关机修改 `copypaste`，重启后双向测试无敏感内容的短文本 |
| 查询与正常关机 | QEMU 客户机代理（QEMU Guest Agent，QGA）与 `org.qemu.guest_agent.0` | Debian 中检查 `systemctl is-active qemu-guest-agent`，Ubuntu 中执行下方探测 |

查看器在前台运行时，另开 Ubuntu 终端探测管理通道。

```bash
virsh -c qemu:///system qemu-agent-command dev-desktop --timeout 10 '{"execute":"guest-ping"}'
```

返回 `{"return":{}}` 表示管理通道可用。部分发行版根据 VirtIO 端口出现事件启动代理，检查运行状态比单查开机启用状态更可靠。显示、QGA 和 `virtiofs` 均不要求宿主机通过网络访问客户机。

## 网络配置与选型

虚拟网卡的接入方式决定数据包怎样离开客户机。应用代理（application proxy）决定程序先连接目标站还是代理服务。两者可以组合。本次选择 **QEMU 用户模式网络 + 宿主机已有代理**，满足单机桌面出站访问需求，宿主机代理仍只监听回环地址。

### 实测路径与连通性检查

在 Ubuntu 确认网卡类型和代理监听地址。

```bash
virsh -c qemu:///system domiflist dev-desktop
virsh -c qemu:///system dumpxml dev-desktop --inactive | grep -A6 '<interface '
ss -lnt 'sport = :8080'
```

检查 `interface type='user'` 和 `virtio`，确认没有另选 `passt` 后端。即使宿主机存在运行中的 `default` 网络和 `virbr0`，也不能据此判定本机接入了该网桥（network bridge）。检查代理只监听 `127.0.0.1` 的实际端口，再将下文 `8080` 统一替换。

![Antigravity 经 10.0.2.2 访问宿主机回环代理的路径](images/kvm-net-loopback.svg)

蓝色标出 QEMU 代连的位置。应用向虚拟宿主地址发起连接，宿主机的代理服务只需在回环地址监听同一端口。

本次 [QEMU 用户模式网络](https://www.qemu.org/docs/master/system/devices/net.html)采用 SLIRP 后端。客户机经 DHCP 获得 `10.0.2.15/24`，默认网关（default gateway）为 `10.0.2.2`，域名系统（Domain Name System，DNS）转发地址为 `10.0.2.3`。

在本次允许访问宿主机回环服务的配置下，客户机连接 `10.0.2.2:8080` 时，[libslirp](https://github.com/qemu/libslirp/blob/master/src/socket.c) 在 QEMU 所在网络命名空间内连接 `127.0.0.1:8080`。客户机自己访问 `127.0.0.1` 只会到达客户机本地。`hostfwd` 用于[从宿主机向客户机做端口转发（port forwarding）](https://www.qemu.org/docs/master/system/invocation.html)，此处无需设置。该映射也可能使客户机访问其他宿主机回环服务，部署不受信任的客户机时需单独评估。

在 Debian 先检查地址、路由和解析。网络策略允许直连测试时，再对相同目标比较两种请求。`--noproxy '*'` 忽略环境代理，`--noproxy ''` 清除排除列表。`curl` 不使用浏览器的代理设置。

```bash
ip -br address
ip route
cat /etc/resolv.conf
getent ahosts accounts.google.com
proxy=http://10.0.2.2:8080
for url in https://accounts.google.com/ https://antigravity.google.com/; do
  printf '%s\n' "$url"
  curl --noproxy '*' -sSL --max-time 20 -o /dev/null \
    -w 'direct %{http_code} %{url_effective}\n' "$url"
  curl --noproxy '' --proxy "$proxy" -sSL --max-time 20 -o /dev/null \
    -w 'proxy  %{http_code} %{url_effective}\n' "$url"
done
```

部署当天的使用说明列出的检查地址是 `accounts.google.com` 和 `antigravity.google.com`。当时直连 Debian 软件源可用，直连这两个站点超时，经代理访问记录为 HTTP 200。`curl -L` 输出最终响应码。原始请求日志未留存，无法据此确定每一跳或最终落点。复测时对照 `url_effective`，不要在公开记录中保留带授权参数的地址。

[应用下载页](https://antigravity.google/download/)使用 `antigravity.google`。软件包仓库使用 `us-central1-apt.pkg.dev`，应另用 APT 验证。页面可达、软件包可下载、账号获授权及模型可调用是不同的验收项。

### 在 Debian 落实代理设置

先确认上一节的代理测试成功。需要整个桌面会话继承代理时，用 `sudoedit /etc/environment` 合并下列键值，保留已有设置。只为单个应用配置时可以跳过这一步。

```ini
http_proxy="http://10.0.2.2:8080"
https_proxy="http://10.0.2.2:8080"
HTTP_PROXY="http://10.0.2.2:8080"
HTTPS_PROXY="http://10.0.2.2:8080"
no_proxy="localhost,127.0.0.1,::1,10.0.2.2"
NO_PROXY="localhost,127.0.0.1,::1,10.0.2.2"
```

这里的 `http://` 描述客户端连接代理所用的协议。通过支持 `CONNECT` 的 HTTP 代理仍可访问 HTTPS 网站。保留本地地址例外，使本机登录回调（login callback）可以直接到达相应程序。不要把代理口令写入全局环境文件。

需要 APT 也使用该代理时，在 `/etc/apt/apt.conf.d/87-host-proxy` 合并以下两项。使用 `sudo apt update` 验证软件源访问。

```text
Acquire::http::Proxy "http://10.0.2.2:8080/";
Acquire::https::Proxy "http://10.0.2.2:8080/";
```

Firefox ESR 在网络设置中选手动代理，HTTP 主机填 `10.0.2.2`，端口填 `8080`，HTTPS 复用该代理，排除列表与 `no_proxy` 一致。现场通过 `/etc/firefox-esr/firefox-esr.js` 预置了相同参数。完整注销并重新登录 Debian，再从桌面菜单启动浏览器和应用。

### 两种 NAT 的转发位置

网络地址转换（Network Address Translation，NAT）允许客户机使用私有地址访问外部服务。下图以应用直接访问外部网站为例，省略应用代理和返回路径。以下各图按列从上往下读，蓝色实线强调其中一条路径，灰色点线也表示相应条件下的有效连接。

![QEMU 进程代连与 libvirt 网桥接入后的内核转发](images/kvm-net-nat.svg)

| 方式 | 工作原理与设置 | 优点 | 代价与适用条件 |
| --- | --- | --- | --- |
| QEMU 用户模式（本次使用） | 网卡选 `Usermode networking`，SLIRP 在宿主机创建出站套接字 | 不用配置 Linux 网桥，适合单机桌面和已有回环代理 | 外部主动访问需另设转发，部分协议受限。`ping` 结果不能代表网页连通性 |
| libvirt `default` NAT | 网卡接到虚拟网络 `default`。宿主机的 TAP 设备（TAP device）接入 `virbr0`，宿主机内核路由转发并在 IPv4 出口改写源地址 | 便于多台虚拟机互通、分配固定租约及从宿主机管理客户机 | 依赖宿主机转发和防火墙规则，网段可能与现有网络重叠。仅监听回环的代理无法直接复用 |

客户机看到 VirtIO 网卡，宿主机通过 [TAP 设备](https://docs.kernel.org/networking/tuntap.html)收发以太网帧。地址转换由宿主机网络栈完成。本例的 SLIRP 路径不使用 TAP。

选择第二种方式前，用 `virsh -c qemu:///system net-list --all` 和 `virsh -c qemu:///system net-dumpxml default` 确认网桥、网段和 `<forward mode='nat'/>`。默认网络常用 `192.168.122.1` 作为宿主机网桥地址，访问它不会自动转到 `127.0.0.1`。`dnsmasq` 可处理 DHCP 和 DNS，普通网页数据由内核转发。参见 [libvirt 网络定义](https://libvirt.org/formatnetwork.html)和[宿主机网络配置](https://wiki.libvirt.org/Networking)。

### 应用直连、复用代理与客户机自管代理

![同一 SLIRP 网络下，直连、宿主机代理和客户机代理的外连进程与下一跳](images/kvm-net-proxies.svg)

| 应用设置 | 工作原理 | 优点 | 代价与适用条件 |
| --- | --- | --- | --- |
| 直连 | 应用直接建立目标连接，沿系统路由出站 | 配置最少，便于判断基础网络是否可用 | 依赖当前网络的解析和访问策略，本次无法完成登录页访问 |
| 复用宿主机代理 | 应用指定 `http://10.0.2.2:8080`，由宿主机代理按规则直连或转发 | 保留一套代理规则，不新增局域网监听端口 | 宿主机服务停止或端口变化会影响客户机，需核对每个应用是否采用设置 |
| 客户机自管代理 | 在 Debian 运行获准的代理服务，应用连接客户机的 `127.0.0.1:8080` | 规则和生命周期可以独立管理 | 需要维护软件、凭据和更新，上游连接仍依赖虚拟网卡的路由 |

代理设置仅影响采用该设置的连接。绕过代理的目标、域名解析位置和支持的协议取决于客户端与代理类型，参见 [Chromium 代理机制](https://chromium.googlesource.com/chromium/src/+/HEAD/net/docs/proxy.md)和 [curl 代理选项](https://curl.se/libcurl/c/CURLOPT_PROXY.html)。DNS 地址不能证明公网出口地区。需要核验出口时，在获准的检测服务上分别检查实际应用使用的 IPv4 和 IPv6 路径，保留组织规定的网络策略。

### 桥接、macvtap 与独立网卡

需要局域网（Local Area Network，LAN）内其他设备直接访问客户机时，可接入上游二层网络（Layer 2 network）。需要客户机自行选择无线网络时，可使用通用串行总线（Universal Serial Bus，USB）设备直通（device passthrough）。

![Linux 网桥和 macvtap 复用宿主机有线口，直通 USB 网卡由客户机驱动并关联无线热点](images/kvm-net-access.svg)

桥接（bridging）与 `macvtap` 示例假设上游允许同一有线端口使用多个媒体访问控制地址（Media Access Control address，MAC 地址），并为客户机提供 DHCP。

| 方式 | 工作原理与设置 | 优点 | 代价与适用条件 |
| --- | --- | --- | --- |
| Linux 网桥 | 将有线口加入 `br0`，宿主机地址配置在桥上，对应的宿主机 TAP 设备也连入该桥 | 客户机可获得独立局域网地址，适合服务发现和局域网联调 | 改动上联可能中断宿主机网络。普通 Wi-Fi 客户端模式通常不支持透明桥接 |
| `macvtap` | virt-manager 选择直连物理接口，使用 `direct` 的 `bridge` 模式 | 不需要手工建立 `br0`，客户机可直接接入上游网络 | 同一底层接口上的宿主机与客户机通常无法直接互访，上游也须允许额外网卡地址 |
| USB 无线网卡 | 添加 USB 主机设备，把专用网卡交给 Debian 驱动并连接热点 | 客户机可以独立选网，宿主机原有网卡保持工作 | 需要额外硬件、驱动和固件，直通期间宿主机不能同时使用该网卡 |
| 手机 USB 共享 | 手机启用网络共享（tethering），将相应 USB 设备交给客户机，手机负责上游转发 | 可临时使用另一条获准链路，无需改宿主机网桥 | 受流量、电量、信号和插拔影响，需确认手机实际使用的上游及设备授权范围 |

桥接和 `macvtap` 获得的局域网地址可能经同一个上游路由器出网，无法据此推断具有不同的公网地址。若使用整块 PCIe 网卡直通，还要核对输入输出内存管理单元（Input-Output Memory Management Unit，IOMMU）分组和驱动绑定。单个 USB 设备直通无需交出整个 USB 控制器。参见 [libvirt 主机设备分配](https://libvirt.org/formatdomain.html#host-device-assignment)和 [Linux VFIO](https://docs.kernel.org/driver-api/vfio.html)。

### 隔离网络与双网卡分流

![管理目标走无外部转发的隔离网桥，外部站点走客户机默认路由和手机 USB 共享网络](images/kvm-net-dual.svg)

只需宿主机与实验环境互访时，可以建立不含 `<forward>` 的 libvirt 隔离网络（isolated network）。优点是无需外部转发，适合封闭联调。限制是不能单靠该接口在线更新，宿主机和同网其他客户机仍可能互通。

需要同时访问宿主机和外部服务时，可按 [libvirt 的双网卡示例](https://wiki.libvirt.org/TroubleshootMacvtapHostFail.html)增设管理网卡。这样即使外网侧使用 `macvtap` 或直通设备，仍保留独立管理路径。代价是必须同时维护路由、DNS 和防火墙，避免客户机自行在两个网络之间转发流量。

1. 为管理网分配与外网不重叠的网段，只保留直连路由。外网接口承担默认路由（default route）。
2. 若由 NetworkManager 管理连接，管理口设置 [`ipv4.never-default`](https://www.networkmanager.dev/docs/api/latest/settings-ipv4.html) 和 [`ipv6.never-default`](https://www.networkmanager.dev/docs/api/latest/settings-ipv6.html)，并单独核对 DNS。使用 Netplan 时修改实际生效的配置，避免两套工具同时接管网卡。
3. 在 Debian 用 `ip route`、`ip -6 route` 和 `ip route get 目标地址` 分别核对管理目标和外部目标的出口。断开外网卡后复测，确认没有非预期备用出口。使用外部代理时还要检查到代理本身的路由。

## 共享工作目录

[virtiofs](https://libvirt.org/kbase/virtiofs.html) 通过 VirtIO 和宿主机 `virtiofsd` 提供文件访问。虚拟机定义中的 `source dir` 指向宿主机目录，`target dir` 指定标签，客户机用标签挂载。以下映射以示例目录为准。

| 宿主机路径 | 标签与相对路径 | Debian 路径 |
| --- | --- | --- |
| `/home/vm-workspace` | `workspace` 根目录 | `/mnt/workspace` |
| `/home/vm-workspace/demo` | `workspace` 下的 `demo` | `/mnt/workspace/demo` |
| `/home/vm-workspace/demo/input.txt` | `demo/input.txt` | `/mnt/workspace/demo/input.txt` |

在 Ubuntu 读取当前虚拟机的持久定义，可直接查出 `/mnt/workspace/demo` 对应的宿主机目录。先将 `dev-desktop` 换成 `virsh -c qemu:///system list --all` 返回的实际名称。若正在运行的配置尚未持久化，去掉 `--inactive`，同时核对客户机当前的挂载标签。

```bash
share=$(virsh -c qemu:///system dumpxml dev-desktop --inactive |
  xmllint --xpath "string(/domain/devices/filesystem[target/@dir='workspace']/source/@dir)" -)
if [ -n "$share" ]; then
  printf '%s/demo\n' "$share"
else
  printf 'No filesystem tagged workspace\n' >&2
fi
```

只导出可以交给客户机修改的项目副本。不要导出个人家目录、凭据目录或虚拟盘所在目录。即使应用只选择 `demo`，客户机中具备权限的其他进程仍可访问整个导出目录。

**宿主机执行风险。** 本例采用系统级 libvirt，未配置用户标识映射（user ID mapping）。若 [`virtiofsd`](https://gitlab.com/virtio-fs/virtiofsd/-/blob/v1.10.0/README.md) 以特权运行并保留更改属主等能力，客户机管理员可能在共享树内创建不同属主的文件，甚至写入带 `setuid` 位的程序。应用选定的目录和 `0700` 权限均不足以防范客户机管理员。

客户机的 `nosuid,nodev` 只约束客户机挂载点。宿主机不要直接执行共享目录中的程序、脚本或构建任务。需要强化隔离时，可将共享目录放在宿主机单独的文件系统上，并在宿主机挂载时设置 [`nosuid,nodev`](https://manpages.debian.org/trixie/mount/mount.8.en.html)。用 `findmnt -T /home/vm-workspace -o TARGET,OPTIONS` 核对生效范围。`nosuid` 不阻止普通代码执行。

### 按需挂载

在 Debian 执行 `sudo install -d -m 0755 /mnt/workspace`。用 `sudoedit /etc/fstab` 添加一行，已有同名条目时修改原行。`nodev,nosuid` 限制设备文件和特权执行，`nofail` 降低挂载失败对启动的影响，`x-systemd.automount` 启用[首次访问挂载](https://www.freedesktop.org/software/systemd/man/latest/systemd.mount.html)。

```fstab
workspace /mnt/workspace virtiofs rw,nodev,nosuid,nofail,x-systemd.automount,x-systemd.mount-timeout=15s 0 0
```

```bash
sudo systemctl daemon-reload
sudo systemctl start mnt-workspace.automount
ls -la /mnt/workspace/
findmnt -M /mnt/workspace -t virtiofs
id
stat -c '%u:%g %a %n' /mnt/workspace
```

先访问目录再检查，确认实际文件系统为 `virtiofs`。如果只看到 `autofs` 或查询为空，先停下排查，避免误写客户机本地目录。本例两端普通用户的用户标识符（User Identifier，UID）和组标识符（Group Identifier，GID）均为 `1000`。同号有利于直接映射，最终权限仍取决于目录模式、ACL 和安全策略。

### 用普通用户验证双向读写

在 Ubuntu 新建空的 `demo` 目录和测试文件。目录已存在时先确认内容，换用空目录测试，避免覆盖文件。

```bash
mkdir /home/vm-workspace/demo &&
  printf 'AG-DESKTOP-READY\n' > /home/vm-workspace/demo/input.txt
```

在 Debian 读取宿主机文件，将内容写到单独的回执文件。`noclobber` 防止误覆盖同名文件。

```bash
(
  set -eC
  cd /mnt/workspace/demo
  findmnt -T . -t virtiofs
  cat input.txt
  tr '[:upper:]' '[:lower:]' < input.txt > guest-check.txt
)
```

回到 Ubuntu，`cat /home/vm-workspace/demo/guest-check.txt` 应输出 `ag-desktop-ready`。这一步验证文件系统和普通用户权限，应用授权另行检查。跨端修改可能不触发对侧的 [`inotify` 事件](https://gitlab.com/virtio-fs/virtiofsd/-/issues/203)，开发工具可采用轮询或手动刷新。避免两端同时在一个 Git 工作树内切换分支。虚拟盘快照（snapshot）不包含该共享目录，需独立备份。

## 安装和验证 Antigravity App

### 校验签名并安装软件包

现场先校验 Google 仓库的 `InRelease` 签名，再逐级核对 `Packages` 索引和本地 `.deb` 的 SHA-256。安装后 `apt-cache policy` 显示已安装和候选版本均为 `2.43.1`。下面采用 [Google 官方下载页](https://antigravity.google/download/)提供的 Debian 仓库，让 [APT 完成签名和摘要校验](https://manpages.debian.org/trixie/apt/apt-secure.8.en.html)。桌面应用的包名是 `antigravity-app`，请与 IDE 包 `antigravity` 区分。

在 Debian 检查是否已配置 `antigravity-app-debian`。现场版本的 `.deb` 已包含软件源及密钥文件。已有同一来源时核对地址、`signed-by` 和密钥指纹，跳过新建步骤。有冲突的条目需先查明来源。

```bash
grep -rns 'antigravity-app-debian' /etc/apt/sources.list.d/ --include='*.list' --include='*.sources'
if [ -f /etc/apt/sources.list ]; then grep -n 'antigravity-app-debian' /etc/apt/sources.list; fi
if [ -f /etc/apt/keyrings/antigravity-repo-key.gpg ]; then
  gpg --show-keys --fingerprint /etc/apt/keyrings/antigravity-repo-key.gpg
fi
```

仅在首次配置时执行下段。`expected` 是 2026-12-26 现场验签所用的主密钥指纹。指纹不匹配时命令会停止，应通过官方渠道确认密钥是否轮换，避免直接接受新值。`signed-by` 指定此仓库使用的验签密钥，无需将它加入系统全局信任列表。

```bash
(
  set -euo pipefail
  key=/etc/apt/keyrings/antigravity-repo-key.gpg
  list=/etc/apt/sources.list.d/antigravity-app.list
  repo=https://us-central1-apt.pkg.dev/projects/antigravity-auto-updater-dev/
  expected=35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3
  for file in "$key" "$list"; do
    if [[ -e $file || -L $file ]]; then printf 'Check existing %s\n' "$file" >&2; exit 1; fi
  done
  tmp=$(mktemp -d)
  trap 'rm -f -- "$tmp/key.asc" "$tmp/key.gpg" "$tmp/app.list"; rmdir -- "$tmp"' EXIT
  curl -fsSL https://us-central1-apt.pkg.dev/doc/repo-signing-key.gpg -o "$tmp/key.asc"
  gpg --batch --dearmor -o "$tmp/key.gpg" "$tmp/key.asc"
  actual=$(gpg --batch --show-keys --with-colons "$tmp/key.gpg" |
    awk -F: '$1=="pub"{want=1} want && $1=="fpr"{print $10; want=0}')
  if [[ $actual != "$expected" ]]; then printf 'Key mismatch\n' >&2; exit 1; fi
  printf 'deb [signed-by=%s] %s antigravity-app-debian main\n' "$key" "$repo" > "$tmp/app.list"
  sudo install -d -m 0755 /etc/apt/keyrings
  sudo install -m 0644 "$tmp/key.gpg" "$key"
  sudo install -m 0644 "$tmp/app.list" "$list"
)
```

刷新索引并检查候选版本。若软件源签名、下载或摘要校验失败，应停止安装，先检查密钥、时间和代理配置。

```bash
sudo apt-get update --error-on=any &&
  apt-cache policy antigravity-app
```

确认 `Candidate` 对应 `us-central1-apt.pkg.dev/projects/antigravity-auto-updater-dev/` 下的 `antigravity-app-debian/main` 后，再执行安装。若多个仓库提供相同版本，先排除来源歧义。

```bash
sudo apt-get install antigravity-app &&
  dpkg-query -W antigravity-app
```

### 配置桌面启动器（desktop launcher）和登录回调

在 Debian 普通用户的图形会话中检查安装包提供的启动器，按[桌面入口规范](https://specifications.freedesktop.org/desktop-entry/latest/mime-types.html)读取 `MimeType`。现场版 `2.43.1` 的 `Exec` 使用 `/opt/Antigravity/antigravity-app %U`，`MimeType` 声明 `x-scheme-handler/antigravity;`。其他版本以本机文件为准。

```bash
src=/usr/share/applications/antigravity-app.desktop
apps="$HOME/.local/share/applications"
grep '^Exec=' "$src"
grep '^MimeType=' "$src"
```

确认路径和参数后，建立用户级副本。已有副本时保留原文件，对照系统版本更新。

```bash
install -d "$apps"
cp -n "$src" "$apps/antigravity-app.desktop"
```

在用户副本的主 `[Desktop Entry]` 中只为 `Exec` 增加代理参数，保留原有的链接参数和 `MimeType`。若使用桌面快捷方式，一并检查该副本。现场版本可使用以下配置。

```ini
Exec=/opt/Antigravity/antigravity-app --proxy-server=http://10.0.2.2:8080 %U
```

从系统文件读取协议声明。仅当有一个 `x-scheme-handler/` 条目且已确认是本应用的登录回调时，才用 [`xdg-mime`](https://manpages.debian.org/trixie/xdg-utils/xdg-mime.1.en.html) 设置默认处理程序。没有声明或出现多个候选时，先查当前版本说明，避免覆盖其他协议的默认应用。

```bash
(
  set -eu
  mapfile -t handlers < <(sed -n 's/^MimeType=//p' "$src" |
    tr ';' '\n' | grep '^x-scheme-handler/')
  if (( ${#handlers[@]} != 1 )); then printf 'Check MimeType\n' >&2; exit 1; fi
  handler=${handlers[0]}
  update-desktop-database "$apps"
  xdg-mime default antigravity-app.desktop "$handler"
  xdg-mime query default "$handler"
  xdg-settings get default-web-browser
)
```

确认回调关联返回 `antigravity-app.desktop`，默认浏览器为客户机内的 Firefox ESR。完全退出应用后从菜单重新启动，在页面加载期间用 `ss -ntp 'dst 10.0.2.2 and dport = :8080'` 观察连接。启动器关联验证不能代替真实登录验收。

### 分别验收欢迎页、账号和目录授权

1. **启动应用。** 以普通用户打开应用，应看到欢迎页。现场验证到此步骤并确认网络可达。
2. **登录账号。** 按 [Google 首次使用说明](https://antigravity.google/docs/getting-started/)在客户机浏览器内完成登录并允许返回应用。完全退出再打开，检查账号状态是否保留。避免把含有一次性授权信息的地址复制到宿主机。
3. **限定工作区。** 选择 `New Project → Add Folder`，仅添加 `/mnt/workspace/demo`。审阅[权限模式](https://antigravity.google/docs/permissions/)，可从 `Request Review` 开始。该模式仍可能允许沙箱（sandbox）内的部分操作，目录中只放测试数据。
4. **验证一次应用操作。** 确认 `result.txt` 不存在，再提交下面的任务。回到 Ubuntu 检查新文件和原文件，区分应用输出与前面手工生成的 `guest-check.txt`。

> 读取当前目录的 input.txt，把英文字母转换为小写，写入同目录新文件 result.txt。若目标文件已存在则停止。保留原文件，不访问其他目录。

```bash
cat /home/vm-workspace/demo/input.txt
cat /home/vm-workspace/demo/result.txt
```

期望原文件仍为 `AG-DESKTOP-READY`，新文件为 `ag-desktop-ready`。这两行是验收预期，现场未执行账号登录后的任务。

## 检查嵌套 KVM（可选）

在客户机中继续运行虚拟机称为[嵌套虚拟化（nested virtualization）](https://docs.kernel.org/virt/kvm/x86/running-nested-guests.html)。只在需要运行内层虚拟机时执行本节。

Intel 宿主机可查 `cat /sys/module/kvm_intel/parameters/nested`。现场为 `Y`，外层虚拟机采用 `host-passthrough`。这两个条件不能证明客户机内普通用户可以使用 KVM。在 Debian 内进一步检查。

```bash
grep -m1 -owE 'vmx|svm' /proc/cpuinfo
ls -l /dev/kvm
id
```

若 `/dev/kvm` 存在、属组为 `kvm` 且当前用户缺少组权限，经授权可执行 `sudo usermod -aG kvm "$(id -un)"` 并完整注销重登。需要验证内层 KVM 时，在 Debian 安装 `qemu-system-x86` 后以普通用户运行以下无磁盘、无网络、暂停启动的探测。

```bash
printf 'info kvm\nquit\n' | timeout 15s qemu-system-x86_64 \
  -machine q35,accel=kvm -cpu host -m 256 -nodefaults -nic none \
  -display none -S -monitor stdio
```

[QEMU 监视器（QEMU Monitor）](https://www.qemu.org/docs/master/system/monitor.html)返回 `kvm support: enabled` 只说明内层加速器可初始化，具体应用的本地执行能力还需独立验收。

## 日常启动、关机与备份

在 Ubuntu 核对代理监听地址，并通过该代理请求登录页。将示例端口替换为实际值。`ss` 可以确认是否监听，`curl` 用于确认代理能否访问目标。

```bash
ss -lnt 'sport = :8080'
curl --noproxy '' --proxy http://127.0.0.1:8080 -fsSL --max-time 20 \
  -o /dev/null -w 'HTTP %{http_code}\n' https://accounts.google.com/
```

若连接超时或代理拒绝请求，先检查宿主机代理。宿主机测试通过后，仍需在客户机验证到 `10.0.2.2` 的路径。现场未启用自动启动。仅在 `shut off` 时启动，`running` 时直接连接查看器。

```bash
state=$(LC_ALL=C virsh -c qemu:///system domstate dev-desktop)
case "$state" in
  'shut off') virsh -c qemu:///system start dev-desktop ;;
  running) printf 'VM running\n' ;;
  *) printf 'Check VM state: %s\n' "$state" ;;
esac
```

确认已运行后连接本地查看器。

```bash
virt-viewer --connect qemu:///system --attach --auto-resize=always dev-desktop
```

保存任务后，可从 Xfce 选择 **Log Out → Shut Down**，或在 Ubuntu 通过 QGA 请求正常关机。命令成功只表示关机请求已发出。

```bash
virsh -c qemu:///system shutdown dev-desktop --mode agent
virsh -c qemu:///system domstate dev-desktop --reason
virsh -c qemu:///system list
virsh -c qemu:///system list --all
```

重复查询直到 状态为 `shut off` 且虚拟机已从活动列表消失。`(shutdown)` 表示正常关机，`(unknown)` 表示停机原因未记录。`virsh -c qemu:///system list --all` 仍会保留虚拟机定义。若 QGA 不可用，可在客户机执行 `sudo systemctl poweroff`，或用 `virsh -c qemu:///system shutdown dev-desktop --mode acpi` 发送电源按钮事件。`virsh -c qemu:///system destroy` 相当于断电，可能丢失数据。

备份期间保持关机。先用 `virsh -c qemu:///system domblklist dev-desktop --details` 和 `stat` 核对系统盘路径、属主及读取权限。若镜像或 UEFI 变量文件仅允许服务账号或管理员读取，用授权的 `sudo` 备份，避免放宽源文件权限。保留 `virsh -c qemu:///system dumpxml dev-desktop --inactive` 的输出、系统盘和 `nvram` 指定的文件，工作目录单独备份。

更新应用可在 Debian 执行 `sudo apt update` 和 `sudo apt install --only-upgrade antigravity-app`，再核对自定义启动器与新版系统启动器的差异。

## 故障定位

| 现象 | 检查与处理 |
| --- | --- |
| 启动报镜像权限不足 | 在 Ubuntu 用 `namei -l` 查看路径每一级，核对 ACL、镜像属主和 AppArmor 拒绝记录。只修复需要的路径，保留家目录原有权限 |
| 客户机已运行，查看器连不上 | 检查 `graphics` 的 `listen`。现场 `none` 模式用 `--attach` 成功连接，无需开放显示端口 |
| 登录后黑屏，面板或桌面缺失 | 现场 `~/.xsession-errors` 提示权限不足。用 `namei -l "$HOME/.config/xfce4"` 和 `namei -l "$HOME/.local/share"` 找到属主为 `root` 的父目录，仅修复已确认误建的用户目录，重新登录 |
| 软件源可用，登录页超时 | 在 Debian 重做网络章节的直连与代理对照。若只有代理可用，复查环境变量、APT、Firefox、用户菜单及桌面快捷方式中的端口 |
| 浏览器登录完成但应用未响应 | 检查回调关联和 `%U`，确认浏览器和应用都在客户机中运行，本地回调不经代理。不要公开回调链接或令牌 |
| 目录可见但写入不同步 | 先访问挂载点，以 `findmnt -T /mnt/workspace/demo` 核对文件系统，再对照源目录、标签、两端的数字属主和权限。文件已变化但编辑器未刷新时检查事件监听 |
| 窗口已关闭，内存仍被占用 | 用 `virsh -c qemu:///system domstate dev-desktop` 区分运行、暂停和关机。若 QGA 无响应，回到客户机检查服务和 `/dev/virtio-ports/org.qemu.guest_agent.0` |
