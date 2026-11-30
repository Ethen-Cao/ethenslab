# 清爽文档

面向中文个人知识库的 Hugo 主题组件。普通文章采用专题、正文和章节目录三栏，窄屏可展开导航。首页和栏目页根据已发布的内容生成索引。

## 启用

将 `clean-doc` 和 `PaperMod` 放在站点的 `themes/` 下，在 Hugo 配置中启用：

```toml
theme = ["clean-doc", "PaperMod"]
defaultContentLanguage = "zh"
```

当前仓库使用 Hugo 0.170.1。标题、简介和顶部菜单沿用站点配置。共用的颜色、字号和阅读宽度在 `assets/css/clean-doc.css`，首页和栏目页排版在 `assets/css/clean-index.css`。

## 写作和预览

把 Markdown 直接添加到 `content/<栏目>/`。在 front matter 的 `categories` 中填写一个主分类，栏目页用它筛选文章。`tags` 用于跨栏目查找，可按需填写。系列文章可设置相同的 `series` 和对应的 `weight`，用于前后篇导航。普通文章和手写导读共用文档布局，导读保留作者编排的阅读顺序和目录。已有篇首标题与页面标题相同时，主题将两者合并，并保留原有锚点。

在仓库根目录运行 `hugo server`，按终端显示的本地地址预览。加上 `-D` 可预览草稿。`hugo --minify -d docs` 生成 GitHub Pages 所需的文件。`./update-blog.sh` 还会提交并推送到远端。

## Markdown 与图表

章节目录取自 Markdown 标题。`ShowToc: false` 可关闭当前文章的自动目录。原有图片路径、图注、外链和 GitHub 风格提示块继续由 `layouts/_markup/` 下的渲染模板处理。站点当前启用了原生 HTML，内嵌图页仍使用原来的路径。

Mermaid 使用 `mermaid` 围栏，在浏览器中绘图。PlantUML 使用 `plantuml` 围栏，也兼容历史拼写 `planuml`。浏览器加载原有 CDN 脚本，并向配置在 `layouts/_partials/extend_footer.html` 中的 PlantUML 服务请求 SVG。服务不可用时保留 PlantUML 源码。普通文章中的宽图可切换原图尺寸，在图内滚动。

在本仓库中运行 `bash tests/wiki-rendering.sh` 可验证 Markdown 和图表的静态构建。脚本使用临时站点及单独的输出目录。
