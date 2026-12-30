# 通用构建与 Python/Qt

## 最小自检

准备 Python 3.11+、curl 和 unzip。在技能目录运行，WORK 指向独立缓存目录。首次会获取固定版本的 Zig 和 rcodesign，已有缓存时可追加 `--offline`。

```bash
python3 -B scripts/example.py "$WORK"
```

[示例](../scripts/example.py) 在临时目录编译一个返回 0 的 C 程序，构造 .app，完成临时签名、归档、解压以及主程序和资源篡改测试。它没有图形界面，无法替代业务应用测试。

## 应用适配

先查目标的语言、原生库、宿主依赖、权限和签名要求。把当前源码同步到输入快照，排除旧包、缓存、凭据及运行日志。工具链和中间文件留在构建目录，Mac 应用只带运行时所需内容。

1. 优先使用项目的交叉构建入口。C 启动器可用 `"$TOOLS/ziglang/zig" cc -target aarch64-macos.13.4 -O2 main.c -o "$EXE"`。需要系统框架的项目独立检查 SDK 和宿主构建脚本。依赖 Xcode 专属工具的步骤单列到可用的 Mac 构建环境，不给 Linux 可执行文件换扩展名。
2. 生成 `Name.app/Contents/{Info.plist,MacOS,Frameworks,Resources}`。用 plistlib 写入 CFBundleName、CFBundleIdentifier、CFBundleExecutable、CFBundlePackageType=APPL、CFBundleVersion、CFBundleShortVersionString 和 LSMinimumSystemVersion。使用项目图标和所需的权限描述。确保启动器有执行权限，加载路径不依赖构建机目录。
3. Python/Qt 应用使用 **macOS arm64** 的可重定位 CPython、相同 ABI 的 arm64 或 universal2 wheel。用哈希清单固定下载物；在独立目录展开 wheel，正确处理 .data 目录和符号链接。使用 universal2 时先用适当的 Mach-O 工具在副本中提取 arm64，再重新签名。本校验器不处理胖二进制。不要复制 Ubuntu 的 venv、Linux Qt 插件、CUDA 运行时或 Windows DLL。
4. 将 libpython 放在 Contents/Frameworks，启动器链接时设置 `-Wl,-rpath,@executable_path/../Frameworks`。用 PyConfig 指向包内标准库、扩展和 site-packages。Qt 使用对应版本的 Cocoa 平台插件并保留 .framework 链接层级。摄像头或麦克风只在功能需要时加入用途说明。可写文件放入用户数据目录，避免启动后改变签名覆盖的资源。
5. 在 Ubuntu 上可用同一份业务代码和 Linux 原生依赖做逻辑回归。对模型、词表和关键资源与导出清单逐项比对。Mac 的原生扩展、Cocoa、中文输入、录音授权和硬件加速要在 Mac 上另测。

## 临时签名与归档

APP 指向待签名的 .app 目录。OUT 为尚不存在的新目录。打包器会复制输入，在副本上递归签名。完整保留项目已有的正式发行流程，不用 ad-hoc 覆盖其产物。

```bash
TOOLS=$(python3 -B scripts/toolchain.py "$WORK")
python3 -B scripts/bundle.py "$APP" --out "$OUT" --signer "$TOOLS/rcodesign"
python3 -B scripts/bundle.py "$OUT/$(basename "$APP")"
(cd "$OUT" && sha256sum -c ./*.zip.sha256)
```

[打包器](../scripts/bundle.py) 检查 arm64 Mach-O、最低系统版本、包内相对加载路径、签名分页摘要、Info.plist 及 CodeResources，校验 ZIP 中的文件字节、权限和链接。它仅覆盖这里使用的签名与包布局，无法模拟所有 dyld 规则、动态加载和信任策略。分析 ignored_rpaths 中的非包内搜索路径。对正式包应在 Mac 上检查签名、依赖与应用实际启动。保留 SHA-256 和实测记录。
