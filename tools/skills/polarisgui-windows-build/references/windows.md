# PolarisGUI Windows x64 构建与断网验收

## 选择本次构建输入

可以直接在 Windows 工作树上操作。若源码在另一台机器，用 [prepare_source.py](../scripts/prepare_source.py) 在宿主机生成 ZIP，记录脚本输出的版本和 SHA-256。ZIP 只有工程源码与项目资源。用于构建的工具链、缓存、运行组件单独准备。

- 优先复用 Windows 现有的 Node.js、npm、Rust `x86_64-pc-windows-msvc`、MSVC、Windows SDK 与 NSIS。核对 `rustc -Vv`、`cargo -V`、`node -v`、`npm.cmd -v`、`where.exe cl`、`where.exe rc`。使用 x64 开发者命令行，或在同一个 cmd 会话中 `call` 本地环境脚本。普通开发机没有必要改全局 PATH。
- 断网来宾优先使用已有的本地共享或临时传输盘。宿主侧写入镜像应在挂载前完成，来宾写回的文件关闭并安全卸载后再取出。不要直接挂载或改写运行中的系统盘。新建本次工作目录，校验 ZIP 摘要后解压，避免在有用户修改的目录上覆盖解压。
- 工程脚本强制离线。锁文件变化时，在允许联网的构建环境按目标锁文件预存 Windows x64 npm 依赖及完整 Cargo 缓存。Windows 原生 npm 包包括 Tauri CLI、Rollup 和 esbuild。在 Windows 上可用 `npm.cmd ci` 和 `cargo fetch --locked --manifest-path src-tauri\Cargo.toml` 准备。仅下载单一 Cargo 目标的依赖可能不足以完成全量 metadata。不要复制 Linux 的 node_modules。
- 在新目录中使用脚本默认的 `npm ci --offline`。仅在 Windows 依赖目录、平台和锁文件均已确认匹配时用 `-ReuseNodeModules`。内存紧张时保持原有 VM 配置，可用 `CARGO_BUILD_JOBS=2` 或降低并行度。

## 运行组件

按当前工程离线脚本检查输入。版本更新时以对应分支和资源清单为准。

| 参数 | 内容 |
| --- | --- |
| `-RuntimeRoot` | 下设 `adb`、`python`。ADB 含 adb.exe、AdbWinApi.dll、AdbWinUsbApi.dll、NOTICE 和 SDK 条款。Python 使用 x64 嵌入发行包，保留标准库、DLL、许可证及两份 VC 运行库。 |
| `-WebViewInstaller` | 微软 Evergreen x64 完整独立安装器。核对官方来源、发布者及脚本固定的摘要。不要用依赖联网的小型引导程序替代。 |
| `-NsisRoot` | NSIS 根目录，含 makensis.exe 和匹配当前 Tauri 的 Plugins/x86-unicode/additional/nsis_tauri_utils.dll。已有匹配的工程 NSIS 缓存时可省略。 |

核对嵌入式 Python 的 `python3xx._pth` 文件。除标准库 ZIP 和当前目录外，需要 `..\..\vhr` 和 `..\..\winscope\实际版本\proxy`。后者取自 `src-tauri/resources/winscope`。如果 ADB 或 Python 被系统版本抢先解析，检查 `windows_runtime.rs`、`adb.rs`、`vhr.rs`、`winscope.rs` 的实际调用。

项目使用 `webviewInstallMode.type=skip` 配合 `offline-webview.nsh`。构建脚本设置 `PG_WEBVIEW_INSTALLER`，NSIS 钩子在安装时检测和补装 WebView2。保留配置、钩子和完整安装器三者。只看到 skip 不能判断安装包内容。

## 构建

在已加载工具链的 PowerShell 会话中，将以下变量设为实际路径。环境脚本如固定了 CARGO_TARGET_DIR，确认最终指向本次工作目录。脚本会重设为工程内的 src-tauri/target。

```powershell
Set-Location -LiteralPath $Project
$version = (Get-Content -Raw -Encoding UTF8 package.json | ConvertFrom-Json).version
$started = Get-Date
& .\scripts\windows\build-offline.ps1 -RuntimeRoot $RuntimeRoot -WebViewInstaller $WebView -NsisRoot $Nsis
if (!$?) { throw 'Build failed' }
$matchesNow = @(Get-ChildItem .\src-tauri\target\release\bundle\nsis\*-setup.exe |
    Where-Object { $_.LastWriteTime -ge $started -and $_.Name.Contains("_${version}_x64") })
if ($matchesNow.Count -ne 1) { throw 'Check NSIS output and build log' }
$setup = $matchesNow[0].FullName
$hash = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash
"$hash  $(Split-Path -Leaf $setup)" | Set-Content -Encoding ASCII -LiteralPath "$setup.sha256"
```

如果项目改变了安装包命名，按本次构建日志确认精确路径。另存时保留原包，若发行文件改名，用同一摘要和新文件名生成校验文件。记录实际版本、日志和签名状态。仅要求 EXE 时交付本次 NSIS 安装程序。遇到首次错误先查日志中第一条编译错误或缺失依赖，避免无差别删除缓存和重复安装工具。

## 断网验证

仅在任务包含安装测试时执行。使用单独的 Windows x64 PowerShell 进程，将 [test_install.ps1](../scripts/test_install.ps1) 一同复制到测试目录。通过独立渠道核对构建端的 SHA-256 后，给 `$hash` 赋该值。

```powershell
.\test_install.ps1 -Setup $setup -ExpectedHash $hash
.\test_install.ps1 -Setup $setup -ExpectedHash $hash -Install -Report .\validation.json
```

第一条仅比对摘要。第二条在新测试用户下运行静默安装，使用系统 PATH 验证随包 ADB、Python 模块、WebView2 和窗口响应，写入新 JSON，保留程序供交互检查。脚本不自动关闭程序、断网、卸载或覆盖现有安装。旧版本已安装时优先用干净测试用户或用户指定的测试环境。若任务仅要求检查现状，可核验旧记录与当前 EXE 的对应关系，明确记录时间。安装超时先确认进程是否仍在运行。

观察设备总览和另一个可操作页面，核对版本并保存必要截图。无设备时记录“未检测到可用 ADB 设备”，不要把工具自检等同于实车连接。登录、在线查询、下载和设备操作需要对应环境及用户授权。回传校验见 [技能入口](../SKILL.md)。记录首尾的网络状态，只有确实隔离网络时才声称全程离线。当前 Windows 版的 Super 镜像分析不支持本地运行。
