# PolarisGUI 构建与排查

## 前置条件与输入

准备 Python 3.11+、curl、Node/npm、rustup 管理的 stable Rust、Cargo 与宿主 C 编译器。实测组合为 Node 22、Rust 1.99.1、Zig 0.14.1、rcodesign 0.29.0、Tauri 2.10.3。项目更新时以实际锁文件为准。检查 `rustup target list --installed`、`node -v`、`npm -v`、`rustc -Vv` 和磁盘空间。使用当前用户的 npm、Cargo、rustup 缓存，交叉工具、临时副本和编译目标位于 WORK。

`--check` 只读核对版本、资源路径、图标目录和设备端工具摘要。它不证明依赖可下载或后端能链接。脚本仅处理已适配的项目布局。若新增 macOS 专用配置、sidecar、权限、自定义特性或资源，先核对用途和目标架构，再更新输入清单、打包逻辑和对应测试。

## 工具链与构建

- [工具准备脚本](../scripts/toolchain.py) 使用固定 SHA-256 核对下载。离线准备可预放 `WORK/downloads/zig.whl`、`sign.tgz`、`interfaces.tgz`，摘要和上游 URL 见脚本 ARCHIVES。另需缓存 npm、Cargo 依赖与 `aarch64-apple-darwin` 标准库。首次联网后可离线重复构建。使用可信的私有缓存目录。
- 可用完整 SDK 时优先显式指定 `--sdk /path/to/MacOSX.sdk`，传入绝对 SDKROOT。参见 [Rust 的 Darwin 交叉编译说明](https://doc.rust-lang.org/rustc/platform-support/apple-darwin.html)。本流程的 C/Objective-C 依赖使用 Zig 头文件。若新增依赖直接需要 SDK 头文件，核对 cc-rs 实际调用，必要时使用带 sysroot 的 Clang 和项目支持的原生构建环境。
- 无 SDK 时仅对当前依赖使用 Zig 自带的 libSystem 和 [zig-gamedev/system_sdk](https://github.com/zig-gamedev/system_sdk/tree/777e76828f05d5d223df47a4c0de95ae4efde884) 的框架文本链接接口。为 Carbon、ApplicationServices 与 CoreServices 恢复其接口文件中已有的子库公开转出关系。WebKit 和 iconv 只声明系统装载路径，强制加载 WebKit 供 Objective-C 运行时查类。没有为未知符号伪造实现，也不允许未定义符号。遇到新的静态引用应使用完整 SDK 复核。此路径无法证明目标系统 API 和 WebView 行为可用。
- Zig 只处理目标 C 和 Objective-C，包括 SQLite、ring 和异常辅助库。移除 cc-rs 传入的重复 arm64 目标选项，固定为 Zig 的 aarch64 名称。Rust 通过 `-C linker-flavor=ld64.lld` 调用宿主 `rust-lld`，避开二次传入 `-flavor darwin`。链接器、C 编译器和归档器仅按目标设置，保留 Linux 宿主构建脚本。
- [PolarisGUI 构建脚本](../scripts/polaris.py) 以 `npm ci` 和 `npm run build` 刷新 dist，再执行 `cargo build --locked --release --target aarch64-apple-darwin --bin polarisgui --features tauri/custom-protocol`。当前工程未定义同名本地特性。脚本检查生产 JS 资源名是否嵌入 Mach-O，不依赖 Vite 常驻。最低版本统一为 13.4，更新时同时检查 Rust、C、Tauri 与 Info.plist。
- 只复制当前项目的必要输入，保留 Rust 编译期引用的脚本与资源。按 tauri.conf.json 映射 Winscope、VHR、触摸回放及 UFS 工具。只允许清单内通过摘要校验的设备端 ELF。排除 Linux/Windows 主机专用 simpleperf 和 Linux Super 工具。无法在 Mac 运行的功能应明确说明，不能把对应宿主工具改名后打包。
- 构建失败先检查本次 run 目录的 npm.log、vite.log、rust.log 和 release/sign.log。缺少编译期文件时查 `include_str!`、`include_bytes!` 与目标条件。不要通过替换空文件、放宽链接校验或更改用户锁文件使构建通过。只复用依赖缓存，不把历史 dist 或 target 内旧资源当成本次打包输入。

## 复核和真机验收

RUN 指向具体一次成功构建，使用同次受信任的清单。以下命令在 Ubuntu 的技能目录执行。仅对本次生成的可信压缩包做独立解压复核。

```bash
(cd "$RUN/release" && sha256sum -c ./*.zip.sha256)
python3 -B scripts/bundle.py "$RUN/release/PolarisGUI.app" --device-manifest "$RUN/device-files.json"
CHECK=$(mktemp -d)
unzip -q "$RUN"/release/*.zip -d "$CHECK"
python3 -B scripts/bundle.py "$CHECK/PolarisGUI.app" --device-manifest "$RUN/device-files.json"
diff -qr "$CHECK/PolarisGUI.app" "$RUN/release/PolarisGUI.app"
```

ZIP 是临时签名的测试包。rcodesign 0.29.0 的 verify 对空 CMS 容器可能报 `CMS error: missing further values`。先检查 print-signature-info 中的 ADHOC 标记以及本技能的分页与资源校验结果。不能用它们代替系统验签或忽略正式签名错误。在 Mac 上解压到新目录，使用 `codesign --verify --deep --strict --verbose=2 PolarisGUI.app` 并实际从 Finder 打开。检查离线首屏、切换标签、中文输入、目录选择、数据库初始化和退出重开。常规启动测试不执行 UFS 分区写入。

- ADB 依赖 Mac 端 platform-tools。源码会尝试 PATH、Android SDK 目录、`~/Library/Android/sdk/platform-tools/adb`、`/opt/homebrew/bin/adb` 和 `/usr/local/bin/adb`。
- Winscope 的 Python 回退需要 3.10+，VHR 需要 3.11+。项目 docs/vhr-download.md 仅声明支持 Linux 和 Windows，Mac 上的 VHR 属于待验证功能。当前包未内置 ADB 或 Python。确认从 Finder 启动时也能找到 python3，并单独测试脚本依赖。CLI 能启动不代表桌面进程继承了同一 PATH。
- 当前源码限制了 Super 镜像对比与进程火焰图解析。检查提示是否准确，不把这两项列入可用功能。
