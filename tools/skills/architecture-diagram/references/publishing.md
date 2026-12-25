# Standalone HTML and compatible host pages

当前 ethenslab 使用本地静态构建。Wiki 文章按仓库约定引用本地静态 SVG 或 PNG。独立 HTML 仅供单独交付或本地审阅，不放入 Wiki，不手改生成站点。

下列脱敏检查适用于所有 HTML 交付。文章嵌入、响应式适配和 iframe 验收仅适用于明确支持此类嵌入的其他站点，或复核历史 Hugo 资料时使用。

## Publication checks

构建 `original` 和 `article` 时均执行同一套检查。源模型保留真实来源和端口说明，保存在任务指定的非公开位置。若站点或 Git 仓库可被外部访问，避免将完整来源、禁用词文件或内部检查报告随站点提交。HTML 中的 `sources` 和 `evidence` 按来源顺序映射为 `ref-1` 等匿名引用，仅保留类别。原始 `anchorReason` 也不进入 HTML。保留源模型供后续修改和复核。

```bash
node scripts/build-diagram.mjs model.json article.html --presentation article --deny-file /private/terms.txt
node scripts/check-publication.mjs --deny-file /private/terms.txt article.html
```

`--deny-file` 可选，使用本地 UTF-8 文件，每行一个禁止发布的字面片段，忽略大小写、空行与 `#` 注释行。适合项目代号、内部主机名等。检查脚本可接收多个 HTML，按传入顺序报告编号，不改写文件。旧产物如仍携带原始来源，需从本地完整模型重新构建。不要将已脱敏 HTML 作为技术证据。

自动检查限于 v2 内嵌模型及输出文件名，覆盖常见用户目录、共享路径、仓库和网络 URL 及显式禁用词。复核实际标题、组件名、设备名、说明、无障碍描述、发布目录和文章链接。脚本无法推断未知内部代号，不能替代发布前的内容审查。其他导出格式需要单独检查。

## Legacy Hugo paths and compatible hosts

先确认文章实际 URL、内容栏可用宽度、需要支持的视口，以及图在文章中的作用。浏览器宽度不能代替 iframe 的实际内容宽度；宽栏文章、普通正文栏和移动端应按各自得到的空间验收。优先从现有页面测量，尚无页面时明确记录假设，嵌入后复核。

以下路径只适用于旧版 Hugo 布局。

- HTML 落盘于 `static/diagrams/<name>.html`，发布地址 `/ethenslab/diagrams/<name>.html`。
- 模型作为可维护源文件保存在任务约定的位置。文章使用 `article` 构建模式；需要原始尺寸详图时可另建 `original` 产物，不能直接把宽大原图嵌入后当作文章验收完成。
- 生成 HTML 自包含，不依赖 skill 安装路径或远端 CDN。父文章使用的公共高度适配脚本从 `assets/embed.js` 复制到站点可发布位置，例如 `static/diagrams/embed.js`；同页只加载一次，优先由已有模板统一加载。
- 旧版 Hugo 的输出目录为 `docs/`，由构建命令生成。
- iframe、适配脚本和备用链接使用与实际文章 URL 对应的相对路径。`../` 数量等于文章 URL 在 `/ethenslab/` 后的层数；存在自定义 URL 时以实际 URL 为准，不只数源文件目录。
- 例如 `content/platform/foo.md` 的默认 URL 是 `/ethenslab/platform/foo/`，引用 `../../diagrams/<name>.html`。迁移时保留了 `/ethenslab/android-dev/media/foo/` 的文章仍使用 `../../../diagrams/<name>.html`。发布 URL 省略 `static/`。

## Build for the article

```bash
node scripts/build-diagram.mjs /absolute/path/input.diagram.json /absolute/path/article.html --presentation article
```

`article` 保持模型的逻辑字号，由公共展示层按宽度适配且不放大。节点主名称实际显示至少 18 CSS px，其他文字至少 14 CSS px，统一取自 `theme.presentation.minNodeFontSize` / `minTextFontSize`。不要在文章中再用 `transform` 或 `zoom` 缩一遍，也不要通过降低逻辑字号、隐藏溢出或加横向滚动让文字阈值检查“通过”。

尺寸由内容决定，文章可以正常纵向滚动，不要求任意架构一屏展示。若目标宽度下字太小，重排层内组件、减少非必要展开，或拆成文章可读总览与独立详图；不能只把详图链接放在不可读缩略图下方就宣称完成。移动宽度不合格时明确记录失败，或为该宽度提供同样通过字号和几何检查的总览。

## Embed with the shared adapter

iframe 用 `data-architecture-diagram="<MODEL_META_ID>"` 标记，值必须与生成图的 `model.meta.id` 一致，`title` 使用英文。下面的初始高度只是在首次高度通知到达前保留空间，最终高度由公共适配器设置；不为不同文章复制消息监听器。

```html
<figure>
  <iframe
    data-architecture-diagram="<MODEL_META_ID>"
    src="../../diagrams/<name>.html"
    title="<English diagram title>"
    loading="lazy"
    style="display:block;box-sizing:border-box;width:100%;height:640px;border:1px solid #dadce0;border-radius:8px;">
  </iframe>
  <figcaption><a href="../../diagrams/<name>.html" target="_blank" rel="noopener">独立打开架构图</a></figcaption>
</figure>
<script src="../../diagrams/embed.js" defer></script>
```

`assets/embed.js` 服务同源嵌入：核对 `event.source`、`event.origin` 和消息 `type`。图发送 `{type: "<MODEL_META_ID>-height", height}`，高度必须为有限 number 且位于 `(0, 12000]`；父页面通过 `<MODEL_META_ID>-request-height` 请求当前高度，因此晚加载适配脚本也能获得回应。统一复用这份适配器，不逐篇复制监听代码。独立打开 HTML 不要求父页面或外部脚本存在。

确认适配脚本确实随站点发布，发送端在初次渲染和可用宽度变化后能更新高度。高度超出协议范围时应重排、拆图或报告失败，不能把拒绝同步的状态当作通过。不能设置会裁掉图的固定高度上限再隐藏溢出；也不能把 iframe 内部滚动条误认成文章页面的正常纵向滚动。若 CSP、加载错误或不同源导致适配器未工作，应修复或明确报告嵌入未通过，不能仅因原图能打开就给出成功结论。

## Responsive overview

先尝试一份可读总览。需要两种布局时，分别构建同一范围的宽、窄 `article` 总览，使用各自的 `meta.id` 和英文标题。完整路径图可另建 `original`，在图注中明确详图范围。局部服务图不得在不说明的情况下替换完整路径图。

同源 `assets/embed.js` 按 iframe 实际外宽选择总览。外宽小于 `data-narrow-below` 时同步切换 `src`、`data-architecture-diagram` 和 `title`，恢复宽栏时还原。四个窄版属性成组使用。阈值根据宽版实际字号门槛确定，下面的 560px 仅用于示例。引用当前版公共适配器，避免沿用未支持该功能的旧脚本。

```html
<iframe src="../../diagrams/services.html" title="Service architecture"
  data-architecture-diagram="services"
  data-narrow-src="../../diagrams/services-small.html" data-narrow-id="services-small"
  data-narrow-title="Service architecture" data-narrow-below="560"
  style="display:block;width:100%;box-sizing:border-box;height:640px;border:0"></iframe>
```

```bash
node scripts/verify-article.mjs --input services.html --narrow services-small.html --below 560 --widths 960,560,559,390,342 --output /tmp/pair-qa
```

覆盖断点两侧和目标最窄宽度。检查 `metrics.frames[].id` 与实际字号，缩放窗口确认同一 iframe 可以来回切换并更新高度。示例 fixture 另有两侧各 24px 宿主内边距，报告中的浏览器视口与 iframe 外宽相差 48px。

## Verify the embedding and the real page

先对实际作者生成的文章 HTML 做嵌入 fixture 验证。`--widths` 指定实际 iframe 外宽，报告中还应记录扣除边框后的内容宽度；下面数值是示例，不是全站固定宽度或必过宽度。

```bash
node scripts/verify-article.mjs --input /absolute/path/article.html --output /tmp/article-qa --widths 1200,960 --browser /path/to/chromium
```

需要支持移动端时，将实际移动宽度纳入独立运行或该列表；不能只报告桌面通过。检查每个宽度的实际字号、横向溢出、裁切、内部滚动、高度通知和视口截图。full-page 截图可以补充完整图形检查，不能替代读者视口中的截图，也不能通过扩大测试视口来适配原始画布。

fixture 只能验证模拟的嵌入环境。还要打开真实预览或发布页面，核对实际 iframe 内容宽度、父容器样式、相对路径、脚本加载、图文衔接与独立打开链接；需要时在允许的浏览器环境中手工检查。不把 fixture 通过写成真实站点已验证，不把截图成功保存写成已经目视检查。

验收记录至少包含图的源模型和生成 HTML、模式、文章 URL、可用宽度与浏览器视口、各宽度的结果、视口截图位置，以及真实页面是否已检查。回归记录模板与实际作者图的选取见 [schema.md](schema.md#regression-cases-from-authored-diagrams)。
