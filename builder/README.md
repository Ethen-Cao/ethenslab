# 静态构建器

日常操作见 [统一入口](../README.md#日常写作)。以下是底层命令，在仓库根目录运行。默认输入为 `kb-source/`。只读取 UTF-8 Markdown 和实际使用的本地附件。无需 Hugo、远程字体或绘图服务。

```bash
python3 -B builder/kb_build.py check --preview
python3 -B builder/kb_build.py build --preview
python3 -B builder/kb_build.py check
python3 -B builder/kb_build.py build
python3 -B builder/kb_build.py build --base-prefix /ethenslab --out build/subpath
```

## 选择范围与输出

- `check` 执行解析、链接和锚点校验、输出冲突检查、代码块绘图和页面模板渲染，临时绘图文件会自动清理。
- `--preview` 包含草稿，默认输出 `build/preview/`。正式构建只收录明确允许发布的非草稿，默认输出 `build/site/`。两种模式均排除 inbox、隐藏文件、AGENTS.md 及未引用文件。旧稿兼容参数仅供历史格式预览，重建后的正文无需兼容模式。
- 日常使用 `./wiki build`，它会额外生成带 `/ethenslab/` 前缀的 `docs/`，并按公开范围更新 `kb-source/.gitignore` 和 `design/.gitignore`。直接调用 `kb_build.py build` 只构建指定站点。
- `--src` 和 `--out` 可指定独立的输入输出路径。构建使用临时目录，校验通过后才替换带本工具标志的同模式输出。不要在输出目录保存手写文件。
- YAML 文档头保留 `url` 与 `aliases` 时，生成指向新路径的重定向页。子路径部署支持 `--base-prefix`，只有指定站点来源才生成 canonical。无自动提交、推送或上传步骤。
- `local_index: true` 的导读从二级标题“目录索引”起供 Markdown 阅读。网站按实际收录页面生成目录。公开导读本身随仓库提交，只能链接公开文章。
- 浏览器全文搜索按需加载本地索引。供 AI 使用的 `kb-index.json` 记录源路径、分类、状态、标签和引用关系。脚本关闭时仍可阅读正文、查看图片和打开链接。

## 文档头示例

```yaml
---
title: 音频路由验证
type: diagnostics
status: draft
publish: false
updated: 2026-12-19
scope:
  software: AAOS Android 16
tags: [音频, 路由]
---
```

下载文件使用相对链接，预览与正式构建均需在 attachments 中逐项声明下载文件的相对路径。允许 PNG、静态 SVG 和明确列出的文本、JSON、PDF、CSV、ZIP、draw.io、C 源文件、补丁。参阅 [离线绘图](DIAGRAMS.md)。

## 验证

```bash
python3 -B -m unittest discover -s builder/tests -v
python3 -B builder/sync_diagrams.py check
python3 -B tests/audit.py
```

最后一项检查知识库和站点，需先执行 `./wiki build --preview` 和 `./wiki build`。本机保留迁移台账时还会核对迁移交付基线。另可在预装 Node.js、playwright-core 及 Chrome 的机器运行 `node tests/browser.cjs build/preview` 进行离线浏览检查。

迁移后明确移除的文档可登记在本机 `migration/RETIRED.json` 中。该文件是 JSON 数组，每项取自 `MAPPING.json` 的 `original` 字段，去掉 `content/` 前缀。审计会核对登记项属于原始清单、没有重复且目标文件确已移除。未登记的缺失文档仍会报错。

## 给读者一份独立的 Markdown 副本

执行 `python3 -B builder/export_reader.py`。将生成的 `build/reader/` 整体复制，打开其中的 README.md。它只包含正式范围内的文章、按该范围重写的导读目录、实际引用的附件及输出标记。导出会重新解析副本，校验文档、图片和链接。不要分发含草稿的 kb-source、build/preview 或迁移记录。

全文搜索按空格拆分关键词，要求每个词至少出现在标题、标签、简介、分类、适用范围或正文中的一处。CSS、脚本与搜索索引的地址携带内容摘要，更新后按新地址读取。

## 导读与再次构建

- 导读的“目录索引”是生成目录的保留标题。使用它时，在 YAML 里声明 `local_index: true`，二级标题后只写一个单层列表，每行放一个相对文档链接。把补充段落和下级标题写在目录索引之前。草稿链接单独写入本机的 `kb-source/inbox/drafts.md`。
- 建议为新专题维护真实的 README.md。缺少导读的目录会生成临时导航页并标记“自动目录”。只有磁盘上存在的 Markdown 才进入全文索引和 AI 索引，正文请链接真实的 .md 文件。
- 阅读版导出时，绘图围栏在副本内变成相对 SVG 插图。原文件、普通代码与独立图源均保持不变。含有绘图围栏时机器需安装对应的本地渲染器。没有围栏时只复制静态附件。
- 验证阅读版可用 `python3 -B builder/kb_build.py check --src build/reader`，独立重建可用 `python3 -B builder/kb_build.py build --src build/reader --out build/from-reader`。

## 发布与故障处理

1. 用 `./wiki publish --dry-run` 离线检查图源、Markdown 目录、预览和正式站。发布包位于 `build/pages/ethenslab/`，演练不会改写 `docs/` 或提交、推送。运行 `python3 -m http.server 8002 --bind 127.0.0.1 --directory build/pages` 可在[本机复核发布路径](http://127.0.0.1:8002/ethenslab/)。请勿从仓库根目录直接提供 HTTP 服务。
2. 在本仓库的 `master` 分支运行 `./wiki publish`。脚本执行校验和构建，核对 `origin` 及远端分支。确认后执行 `git add -A -- .`，提交源文件、工具、`docs/` 等全部变更，连同本地尚未推送的提交一起推送到 `origin/master`。仅在已核对范围时使用 `--yes` 跳过确认。若需逐项检查暂存内容，参阅[手动发布步骤](../README.md#发布与版本管理)。
3. GitHub Pages 部署源应为 `master` 分支的 `/docs`。`docs/` 中的 `.nojekyll`、构建标记和版本文件由工具维护。`./wiki publish` 仅在线上 `wiki-version.txt` 与本次构建一致时报告上线成功。修改域名或仓库名时先核对[发布配置](pages.py)和 GitHub 设置。

遇到以下情况时，请先检查本机状态。

- **文件改为本机专用**。核对文件清单，用 `git rm --cached -- 文件路径` 单独取消跟踪并保留本机文件，重新构建并检查暂存区。忽略规则不会清除历史。
- **部分暂存或未推送的提交含本机文件**。脚本会停止发布。检查 `git diff`、`git diff --cached` 和本地提交记录，避免误传尚未准备公开的内容。
- **远端有新提交**。合并需要保留的源码变更，再重新构建和发布，切勿强推。若推送成功但等待超时，请先查看 [Pages 部署记录](https://github.com/Ethen-Cao/ethenslab/actions)。

`serve` 只监听本机，观察 `kb-source/`、`design/` 和构建器文件。收件箱、隐藏文件及协作说明不会触发刷新。修改图源后同步器还会更新 SVG 和锁文件，可能多触发一次快速构建。若修改 Python 工具代码，建议重启预览进程。
