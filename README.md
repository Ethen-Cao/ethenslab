# 智能座舱工程知识库

从 [知识首页](kb-source/README.md) 查阅功能设计、平台机制、工程方法和案例。在 VS Code 中只打开 `kb-source/` 即可离线阅读。正文采用 UTF-8 Markdown，配图和附件保存在同一目录树内。完整知识目录含未发布的草稿，请勿直接对外托管。

## 日常写作

在仓库根目录运行 `./wiki serve`，打开 [本机预览](http://127.0.0.1:8000/)。在 `kb-source/` 对应专题里编辑 Markdown，保存后网页自动刷新。构建出错时可继续看上次成功的页面，在终端查看错误位置，修复后保存即可。按 Ctrl+C 停止。端口已占用时可指定 `./wiki serve --port 8002`。

| 命令 | 用途 |
| --- | --- |
| `./wiki check` | 只读检查文档格式、VS Code 目录链接、图表摘要、预览和正式站。加 `--full` 离线重绘全部图表并比对 |
| `./wiki build --preview` | 单次生成含草稿的 `build/preview/` |
| `./wiki build` | 同步图表，生成本机正式站 `build/site/` 和 GitHub Pages 站点 `docs/`，更新 Git 忽略规则 |
| `./wiki publish --dry-run` | 离线校验并生成 `build/pages/ethenslab/`，不改 `docs/`，不提交、不推送 |
| `./wiki publish` | 在当前仓库校验、构建，确认后提交并推送到 `origin/master`，核对 [GitHub Pages](https://ethen-cao.github.io/ethenslab/) 上线版本 |

新文章默认设置 `publish: false`，将链接写入本机的 `kb-source/inbox/drafts.md`。准备公开时，设为 `publish: true`，取消 `draft: true`，将 `status: draft` 改成实际审阅状态。把链接移到所属专题的 README，按[图表流程](builder/DIAGRAMS.md)调整图源清单。`unreviewed` 也会公开，发布前请检查正文、图源和附件的授权。

日常构建、预览和发布演练都会按需更新受管理的 SVG 和摘要文件，Markdown 保持原样。只想检查时使用 `./wiki check`。查看[本机正式版](http://127.0.0.1:8001/) 可在 `./wiki build` 后运行 `python3 -B builder/serve.py`。

## 发布与版本管理

公开 Markdown、附件、图源、构建工具和生成的 `docs/` 在同一仓库的 `master` 分支管理。GitHub Pages 从 `master/docs` 部署，单独推送 Markdown 不会更新网页。能访问仓库的人也能查看源文件和提交历史。

**自动发布**时运行 `./wiki publish`。确认后，脚本在仓库根目录执行 `git add -A -- .`，提交全部变更，包括与本次文章无关的修改和删除。推送还会包含此前未推送的本地提交。首次从 Hugo 切换时，请特别核对旧站文件的删除范围。

**手动发布**时，在仓库根目录的 `master` 分支先构建，成功后再暂存并核对文件。

```bash
./wiki build && git add .
git diff --cached --stat
```

确认变更符合预期后执行以下命令。

```bash
git commit -m "更新知识库和 Pages 站点"
git push origin master
```

新增文章或调整公开范围后务必重新构建。`./wiki build` 自动生成 `kb-source/.gitignore` 和 `design/.gitignore`，仅放行公开文章、它们引用的附件、公开图源和必要的维护文件。请一并提交这两份规则。**忽略规则只对未跟踪文件生效。** 已经提交的文章转回草稿时，还需从 Git 索引移除文章及其专属附件和图源。这个操作不会清除历史提交。

`./wiki publish` 会轮询线上版本，最长约 5 分钟。手动推送或等待超时时，可查看 [Pages 部署记录](https://github.com/Ethen-Cao/ethenslab/actions)。详见[发布与故障处理](builder/README.md#发布与故障处理)。

## 环境和维护

运行环境为 Linux、Python 3.11 或更高版本。可在虚拟环境中使用 `python3 -m pip install -r builder/requirements.txt` 安装 Python 依赖。实测版本在 [requirements.lock](builder/requirements.lock)。绘图依赖见下方说明。发布需配置 Git 的用户名、邮箱和仓库写入权限。

- [写作与 AI 协作约定](kb-source/AGENTS.md)
- [构建器、站内地址和发布范围](builder/README.md)
- [图源管理与离线渲染](builder/DIAGRAMS.md)

如需仅含正式文章的离线副本，运行 `python3 -B builder/export_reader.py`，打开生成的 `build/reader/README.md`。无绘图环境时，用 `python3 -B builder/sync_diagrams.py verify` 核对已交付的图源及 SVG 摘要。

## 维护入口

- `kb-source/inbox/` 用来暂存新线索和待核材料。收件箱与[协作指南](kb-source/AGENTS.md)均不出现在网站和公开阅读版里。
- [功能域](kb-source/domains/README.md)讲功能决策与验证，[平台](kb-source/platform/README.md)讲具体系统机制。项目记录由各项目维护。

## 本机工作资料

自研 Codex Skill 由 [tools/skills](tools/skills/) 统一维护。检查仓库来源和脚本后，在仓库根目录运行 `python3 tools/link-skills.py`，为每个 Skill 建立全局软链接。`python3 tools/link-skills.py --check` 只读检查链接。已存在的实体目录或指向其他位置的链接会阻止安装，先备份并合并差异。全局链接会直接使用当前检出版本。私有参考文件放在各 Skill 的 `.local/`，不随 Git 克隆。

Git 忽略 `kb-source/inbox/`、`migration/`、`build/` 和 `tests/ui/`。收件箱保存原工作资料和早期工具，本机的 `migration/ACCEPTANCE.md` 记录备份位置和复核方法。请另行备份工作资料、草稿及其专属图源和附件，新克隆不含这些文件。
