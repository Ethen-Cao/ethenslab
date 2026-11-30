# Ethen 的实验室

智能座舱软件知识库，涵盖系统架构、软硬件平台、功能域、问题定位和工程实践。站点通过 Hugo 构建，发布到 [GitHub Pages](https://ethen-cao.github.io/ethenslab/)。

## 写文章

在 `content/` 下选择一个栏目，将 Markdown 文件直接放在该目录中。

| 目录 | 栏目 |
| --- | --- |
| `content/architecture/` | 总体架构 |
| `content/platform/` | 软硬件平台 |
| `content/domains/` | 座舱功能域 |
| `content/performance-stability/` | 性能与稳定性 |
| `content/standards-methods/` | 标准与方法 |

```bash
git submodule update --init
hugo new content/domains/new-article.md
hugo server -D
```

预览地址为 `http://localhost:1313/ethenslab/`。用 `categories` 写一个主分类，用 `tags` 写跨栏目检索所需的关键词。系列文章的阅读顺序由导读维护。发布前将 `draft` 设为 `false`。

公开图片放在 `static/images/`，独立图解放在 `static/diagrams/`，下载文件放在 `static/` 中对应的发布位置。Markdown 中可以用 `/static/images/example.png` 引用图片，主题会加上站点的部署前缀。文章里的 Mermaid 和 PlantUML 使用对应语言名的代码块。

## 仓库目录

| 目录 | 用途 |
| --- | --- |
| `tools/` | 可复用的 Python、Shell 和 Node.js 工具，同类工具的配置、测试和说明放在一起。 |
| `design/` | 可编辑的 Draw.io、Astah 和 PlantUML 源文件。 |
| `work/` | 按项目存放工作稿、分析材料和样例日志，仓库技能位于 `work/skills/`。 |
| `themes/` | 站点主题和渲染逻辑，主题资源位于各主题的 `assets/`。 |
| `static/` | 会随站点发布的静态图解、图片和下载文件。 |
| `docs/` | 提交到 Git 的 Hugo 发布产物。由构建生成。 |
| `tests/` | 站点验证脚本及其测试数据。 |

日志工具的主路径在 `tools/logcat/`，本机 PlantUML 可通过 `tools/plantuml/plantuml.jar` 调用。旧 `assets/code/` 里保留六条兼容链接，供已配置的本地命令继续使用。

## 验证与发布

```bash
bash tests/wiki-rendering.sh
python3 tests/wiki-assets.py docs https://ethen-cao.github.io/ethenslab/
./update-blog.sh
```

渲染测试覆盖 Markdown、Mermaid 和 PlantUML。资源检查验证当前 `docs/` 中的媒体、独立图解、CSS、脚本和下载附件。发布命令生成 `docs/`，然后提交并推送到 `origin/master`。
