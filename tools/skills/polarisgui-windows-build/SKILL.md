---
name: polarisgui-windows-build
description: 在 Windows x64 实机或虚拟机中编译 PolarisGUI 的 React、Rust 和 Tauri 工程，生成集成 ADB、Python 和 WebView2 的 NSIS 离线安装包，或排查构建错误、校验已有 EXE 与断网验收记录。适用于“编译 PolarisGUI Windows 版”“给同事打一个离线安装包”等请求。
---

# PolarisGUI Windows 编译

先区分用户要新构建、复核已有安装包，还是仅询问编译方法。复核已有包时直接进入校验步骤。只询问方法时无需操作虚拟机。用户明确指定的源码、目标版本、运行环境和交付方式优先。

## 确定输入

- 若本技能目录下有 `.local/environment.md`，先读本机路径和缓存说明，并核实当前状态。没有本机配置时，从工作区的 `package.json`、`src-tauri/Cargo.toml` 和 `src-tauri/tauri.conf.json` 确认工程。使用用户指定的 Windows 或可用的 Windows 构建环境。
- 先看工程指引、`git status --short`、`scripts/windows/README.md`、`scripts/windows/build-offline.ps1` 和 `src-tauri/windows-offline.json`。默认用当前工作树，包含构建需要的未提交修改。保留用户变更，避免复用旧版本源码或旧 EXE。
- 以下示例在技能目录执行。宿主侧脚本使用 Python 3.11+。将 `PROJECT` 指到工程根目录，将 `RUN` 指到本次独立输出目录。先运行只读检查。跨机传输才需生成 ZIP。

```bash
python3 scripts/prepare_source.py "$PROJECT"
python3 scripts/prepare_source.py "$PROJECT" --zip "$RUN/source.zip"
```

脚本检查前后端版本、锁文件、Tauri 资源及 Rust 字面量引用。ZIP 收集当前工程布局下的必要源码，排除本机依赖、历史下载和运行数据。新增资源目录、动态引用或其他构建入口时核对清单并补齐。若分支缺少离线构建支持，先查清差异，按任务范围适配或说明限制。

## 构建与验收

按 [Windows 构建与断网验收](references/windows.md) 使用工程自带的离线脚本。优先复用已就绪的工具链和缓存，保持虚拟机资源及网络配置。把最新源码同步到独立目录，核对输入摘要。只有最终 NSIS 安装程序可作为完整交付物。不要用 `--no-bundle` 的主程序替代。

- 只需编译时，确认本次构建退出码、版本、安装包时间或独立输出路径，记录 Windows 端 SHA-256，回传后再比对。按需使用下方静态检查。
- 需要断网安装验证时，在获准的测试环境中使用 [test_install.ps1](scripts/test_install.ps1)。已有安装时保护现有版本和用户数据。安装后查看渲染结果并实际切换页面，记录截图。网络业务和实车功能分别说明验证范围。
- 复核时用 7-Zip 的 `7z` 检查 NSIS、主程序架构、ADB、Python 和 WebView2。提供同一安装包的 Windows 实测 JSON 才校验运行结果。按实有材料选用可选参数。

```bash
python3 scripts/verify_setup.py "$SETUP" --sha256 "$SUM"
python3 scripts/verify_setup.py "$SETUP" --sha256 "$SUM" --webview "$WEBVIEW" --validation "$REPORT"
```

交付时先给可打开的安装 EXE、大小和校验文件，再写实测结果、签名状态及未测项。已有 WebView2 的电脑只能证明复用正常。静态校验、历史实测和本次安装结果分别说明。保留复现所需日志，清理本次临时挂载。没有明确授权时不外发、不提交或发布。
