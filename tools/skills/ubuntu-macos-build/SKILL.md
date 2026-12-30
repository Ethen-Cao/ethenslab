---
name: ubuntu-macos-build
description: 在 Ubuntu 上交叉编译、打包和静态校验 Apple 芯片 macOS 应用，生成本地临时签名的 .app、ZIP 和 SHA-256。适用于“编译 PolarisGUI Mac 版”“在 Linux 上打 macOS 包”、Rust/Tauri 2 或 Python/Qt 应用移植、Mach-O 依赖和签名排错。内置 PolarisGUI 构建脚本。
---

# 在 Ubuntu 上构建 macOS 应用

先确认用户要编译、复核现有包还是只了解方法。读项目指引和实际构建清单，查看工作树状态，保留未提交修改。优先使用项目已有的 macOS 构建入口。未指定架构时，本流程默认 Apple 芯片 arm64。用户要求 Intel、Universal、开发者签名、公证或 DMG 时另选相应工具链，不能把本流程的 ZIP 当作这些产物。

本技能中的命令在技能目录执行，可通过 `cd "${CODEX_HOME:-$HOME/.codex}/skills/ubuntu-macos-build"` 进入。若存在 `.local/environment.md`，读取并核实其中的本机路径。否则从用户指定位置或当前项目确定绝对路径 `PROJECT`，把 `WORK` 设在工程和技能目录之外，例如 `WORK="${XDG_CACHE_HOME:-$HOME/.cache}/ubuntu-macos-build"`。脚本要求 Python 3.11+，工具下载包面向 Ubuntu x86_64。

## PolarisGUI

从 `package.json`、`src-tauri/Cargo.toml` 和 `src-tauri/tauri.conf.json` 确认是 PolarisGUI。用当前磁盘源码在隔离目录构建，包含尚未提交的功能。无需启动 Windows 虚拟机。先检查输入，核对失败按 [Tauri 构建与排查](references/polaris.md) 处理。

```bash
python3 -B scripts/polaris.py "$PROJECT" --work "$WORK" --check
python3 -B scripts/polaris.py "$PROJECT" --work "$WORK"
```

已有可用 macOS SDK 时追加 `--sdk "$SDKROOT"`。默认使用限定范围的链接接口，不依赖已安装的 Xcode。首次构建会下载并校验工具、补装 Rust arm64 macOS 目标、按锁文件获取依赖。缓存齐全可加 `--offline`。不使用开发服务器、不改原项目或已有安装包。输入检查不生成产物。

按终端给出的本次 `run-*/success.json` 确认所有步骤通过。交付同目录 `release/` 中的 ZIP 和校验文件。不要交付 `stage/`、Cargo 裸程序、缓存或其他运行目录中的旧包。复核之前的产物时使用该次的 `device-files.json`，命令见 [校验与真机验收](references/polaris.md#复核和真机验收)。

## 其他应用

- [通用构建与 Python/Qt](references/portable.md) 包含无工程依赖的 C 示例、Python 运行时、Qt 插件、动态库路径和权限清单。先核实目标平台依赖，按项目实际入口编译。通用脚本负责已有 arm64 应用的临时签名、校验和归档。
- 其他 Rust/Tauri 工程可复用 [工具链](scripts/toolchain.py) 和 [打包器](scripts/bundle.py)。按该工程自己的资源清单、生产特性、外部程序和权限生成独立适配，不套用 PolarisGUI 资源过滤规则。
- 现有签名包只读复核用 `python3 -B scripts/bundle.py "$APP"`。它专门校验本流程的单架构 ad-hoc 包。保留原始签名，避免重签已有的正式发行包。

## 交付边界

给出路径、架构、目标最低系统版本、大小、摘要、验证结果和功能限制。区分 Ubuntu 静态检查、Mac 真机启动及业务验收。临时签名不含 Developer ID 或 Apple 公证，不承诺通过 Gatekeeper。没有真机结果时明确写出未测项。仅在用户授权范围内传输或发布。
