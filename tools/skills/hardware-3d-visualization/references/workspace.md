# 三维建模工作区

命令从 Skill 根目录执行。默认根目录是 Skill 下的 `.local/`。项目放在独立磁盘或验证新环境时，设置 `HARDWARE_3D_HOME` 指向工作区根目录。相对路径按命令启动时的当前目录解释。该变量影响自动选择的目录，命令中显式填写的路径保持原义。

## 路径与保留范围

```text
.local/
├── env/                        cad、blender、web、lint
├── connectors/                 厂商 / 系列 / 料号 / original.step
├── projects/
│   ├── cockpit/
│   │   ├── src/                工程 JSON、STEP、图源
│   │   ├── final/              已核验模型、渲染成果、manifest.json
│   │   ├── images/             独立机位图及 views.json
│   │   └── media/              单独生成的网页、视频和交付包
│   ├── amplifier/
│   └── industrial/
├── cache/                      连接器网格、检查报告及工具缓存
├── scratch/                    临时构建、试渲染
└── archive/                    需要保留的历史版本和原件
```

```bash
python3 -B scripts/hardware.py workspace
python3 -B scripts/hardware.py workspace --init
python3 -B scripts/hardware.py workspace --path projects
python3 -B scripts/hardware.py doctor
```

`workspace` 输出路径，不创建目录。`--init` 只补齐六个一级目录，可重复运行。不会搬移旧工程、安装依赖、归档成果或删除文件。新项目的子目录由生成命令按需建立。已有工程继续用原路径访问，保留生成脚本依赖的相对层级、其他版本的源文件及原始资料。虚拟环境可能含绝对路径，换位置时按环境说明重新创建。

## 构建与清理

以下示例在新工作区运行。工程名 `industrial` 对应 `projects/industrial/src`。当前目录存在同名路径时，显式路径优先。可始终直接传入源目录。

```bash
projects="$(python3 -B scripts/hardware.py workspace --path projects)"
python3 -B scripts/industrial_demo.py "$projects/industrial/src"
python3 -B scripts/hardware.py check industrial --strict
python3 -B scripts/hardware.py build industrial --trial --strict
python3 -B scripts/hardware.py clean --project industrial
python3 -B scripts/hardware.py build industrial --strict --clean
python3 -B scripts/hardware.py audit "$projects/industrial/final" --project industrial --strict
```

| 命令 | 文件行为 |
| --- | --- |
| `build 工程 --trial` | 在 `scratch/trial-<随机标识>/build/` 生成独立试版。通过审计后在同级登记 `receipt.json`。结果的 `out` 可直接用于 `audit`、`views.py` 或 `--reuse-stills` |
| `build 工程` | 源目录为 `projects/…/src` 时在其旁创建 `final/`，保留嵌套的型号和配置。外部工程以源目录名建项目，目录名为 `src` 时取父目录名。目标已存在会停止 |
| `build 工程 --out 新目录` | 沿用指定路径，不登记为试版。不能同时指定 `--trial` |
| `build 工程 --clean` | 先完成正式构建、输入输出摘要和脱敏校验，再清理同一源目录在本次构建启动前已登记的试版。可配合 `--out` 或 `--reuse-stills`。构建失败时不清理 |
| `clean [--project 工程]` | 默认只读，与 `--dry-run` 等效。清单中 `trials` 列出候选批次，`bytes` 为文件字节数，`skipped` 列出跳过原因 |
| `clean --apply [--project 工程]` | 重新校验后逐批删除。不带 `--project` 时范围为当前工作区所有已登记试版。执行中断会记录 `errors`，停止后续删除 |

**试版中的全部生成文件均可随该批次删除**，包括其中的 STEP、可编辑模型和视频。需留存的方案使用正式构建或独立 `--out`。单独输出的图片、视频和压缩包放在 `final/` 外。审核和复现依赖完整的构建目录，不能从中单独删除 `scene.json`、投影数据或校验清单。分发时使用[打包命令](delivery.md#复核与打包)。

清理只检查当前工作区 `scratch/` 直属的试版目录。源目录按规范化绝对路径的 SHA-256 区分，不按项目名匹配。登记记录绑定批次名和构建清单摘要。程序核验允许的文件名、完整文件集合及各文件摘要。未完成、被改动、夹有额外文件、存在软硬链接或被其他 Skill 命令锁定的批次均跳过。清理使用 POSIX 目录句柄和文件锁。外部应用不会自动持有这些锁，直接打开试版前应停止清理。清理异常与正式构建状态分别记录。

旧版平铺目录、手工放入 `scratch/` 的文件、原厂库、工程源码、正式成果、独立校验报告、缓存及归档均不参与清理。程序不会在其他目录查找相同后缀的文件。

## 环境与旧版兼容

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
blender="$(python3 -B scripts/hardware.py workspace --path blender)"
"$cad/bin/python" -B scripts/hardware.py check assets/examples/io_fixture --strict --assembly-fit
"$blender/bin/python" -B scripts/views.py --help
```

- `--path` 支持 `home`、六个一级目录及 `cad`、`blender`、`web`、`lint`。每种环境独立查找，先用 `env/<名称>`，再用旧版 `<名称>`。设置独立根目录后，优先查该根目录，再查 Skill 自带的 `.local/`。均未找到时返回新环境建议位置。Blender 渲染仍优先使用显式指定的 `BPY_PYTHON`。
- 原厂 STEP 与网格按料号分别查找。每个根目录内先查 `cache/connectors/` 下的派生文件，再查与原厂 STEP 同目录的旧网格。新建网格仅写入当前工作区的缓存。取件与复核见[原厂模型库](connector-library.md#维护与复核)。
- 已有构建仍可按原路径审计。复用静帧和合并视频要求相同的工具版本、图源与配方摘要。跨版本重新构建时选择新目录。
- 旧版整机仅需重新拍摄时，可用 [`video` 命令](cinematography.md#复用模型)直接读取交付清单及关联原件。另选 `media/` 下的新目录保存结果，保留原版本、分发限制和工程审核状态。分段续渲用 `cache/video/` 下独立的批次目录，禁止与源工程、试版或交付目录混放。
