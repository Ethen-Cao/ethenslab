# 分层图的本地图源与导出

以下路径均相对技能目录。选择最接近的样例，复制 JSON 到作品目录再编辑。脚本没有网络请求，生成 SVG 仅需 Python 3.9 以上。

| 示例 | 适用布局 |
| --- | --- |
| [independent.json](../assets/independent.json) | 两列独立播放，可与镜像图对照 |
| [cast.json](../assets/cast.json) | 一路跨区，其他声音保持原有去向 |
| [mirror.json](../assets/mirror.json) | 两个主体、一个共享资源、同层横向分流、两端各自混音 |
| [switch.json](../assets/switch.json) | 切换前后左右对照，保留未选中的设备 |
| [camera.json](../assets/camera.json) | 一帧分发、两条处理路径、两个终端 |

在技能目录执行以下命令。输出路径已存在时会更新相应文件。保留模型，避免后续编辑 SVG 后再用旧模型覆盖它。

```bash
python3 -B scripts/render.py assets/mirror.json /tmp/mirror.svg
python3 -B scripts/render.py assets/switch.json /tmp/switch.svg --png /tmp/switch.png --scale 2
```

可选 PNG 导出通过 PyGObject、librsvg 2.46+ 与 Pycairo 在本机栅格化。机器需有可用的中文字体，例如 Noto Sans CJK SC。环境缺少位图库时，先去掉 `--png` 生成 SVG，用本地浏览器查看。

## 模型

- 顶层必填 `title`、`description`、`rows`、`edges`。前两项进入 SVG 的 title、desc，供辅助阅读。需要读者在画面看到的信息放在节点或图注中。
- `columns` 默认为 4，整幅图横跨 0 到 columns。默认四列中心是 0.5、1.5、2.5、3.5。共享节点可放在 2。可选 `width` 默认 1120，单位为 SVG 像素。过多分栏会牺牲缩图可读性。
- `rows` 按阅读顺序排列。首层 `role` 为 `source`，中间可用 `process` 和 `device`，末层为 `output`。除末层外，给每层提供一个 `label`，或用 `groups` 数组按等宽分栏提供各栏标题。各栏需有节点。
- 每层 `nodes` 按 x 从左到右排序。每个节点含唯一的 `id`（字母开头，后接字母、数字、短横线或下划线）、横坐标 `x` 和短标签 `label`。可选 `note` 加一行说明，`idle: true` 表示闲置且不接边。位置取整幅图的统一坐标，不在分栏内重新计数。
- 来源默认 `kind: tile`。中间默认 `step` 表示有名称的单入单出阶段。用 `mix` 表示多入一出，`split` 表示一入多出，`switch` 表示选择器当前的一入一出。末层可选 `headphones`、`speaker`、`screen` 或默认的 `output`。
- `edges` 的每项为 `["起点ID","终点ID"]`。需要强调本次变化或共享信号时加第三项 `"focus"`，使用红色实线。其余路径为深色点线。线型含义写入图注。`focus` 只控制强调效果，与 Android 音频焦点无关。
- 边从上层走向紧邻的下一层，或在同一层的两个相邻运算符间水平连接。若一条路径必须越层或几何复杂，直接按视觉规则写独立 SVG，保留原本含义。

## 核验与排错

脚本会检查节点、活动路径、运算符的输入输出数、回路、标签估宽与折线相交。遇到标签太长先改短文案。遇到交叉先调整列顺序或拆开两种状态。脚本只验证模型内的逻辑与部分几何，不能推断真实系统行为，字体替换也可能改变字宽。

在本地浏览器检查 SVG 和 PNG，按原始宽度、文章净宽和窄屏检查。特别注意红线的首尾、标题栏过线、混音与分流符号、CJK 字形、切换前后选中的设备及未启用支路。

在 ethenslab 中，将独立 SVG 或 PNG 作为实际文件放到文章相邻的图片目录。Markdown 引用相对路径。单独成段的 SVG 由构建器按替代文字编号，PNG 如需图注可在正文书写。图源另存，避免用 HTML、脚本或外部字体作为阅读依赖。

维护模板后运行 `python3 -B scripts/check.py`，核对五个示例图源与 SVG 的一致性、关键起终点及错误输入处理。
