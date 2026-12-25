# 可选的本机 Astah Professional 桥接

从 Skill 目录运行。独立 SVG 路径不依赖 Java。原生桥接需要本机 Astah Professional、相应授权和兼容 JDK。已用 Linux 版 Professional 7.2.0、JDK 8 验证。默认查找 `/usr/lib/astah_professional`，可设置 `ASTAH_HOME` 和 `JAVA_HOME`。

## 读取与导图

```bash
BRIDGE=scripts/astah_bridge/bridge.py
python3 -B "$BRIDGE" probe
python3 -B "$BRIDGE" inspect source.asta
python3 -B "$BRIDGE" inspect source.asta --id "$DIAGRAM_ID"
python3 -B "$BRIDGE" png source.asta diagram.png --id "$DIAGRAM_ID"
```

使用 `inspect` 返回的图 ID，勿以图名代替。指定 ID 后可查看图元 ID、模型 ID、标签、父项与连线端点，时序图还包含生命线与消息。消息的 `modelId` 关联图元的同名字段，可据此读取画布纵坐标 `messageY`。清单用于核对内容，不保证还原全部 UML 属性。检查结果可能包含原始工程的内部标签，请勿直接放入公开材料。

脚本在隔离的临时目录中处理可信本地工程的副本，使用无界面模式，独立的 Java 用户目录与本机公开 API。PNG 使用 7.2 随附命令行工具的入口按图 ID 导出。多文件工程依赖的外部引用不会自动复制。若本机授权、版本或运行环境无法满足要求，应说明实际错误并保留 SVG 交付路径。不要修改授权设置。

## 新建原生时序工程

```bash
python3 -B scripts/astah_bridge/bridge.py sequence request.json request.asta
python3 -B scripts/astah_bridge/bridge.py sequence project.json selected.asta --view request
```

支持标准模式的基础交互。SVG 和原生桥接使用相同的模式选择。无版本且未指定 mode 的旧版时序单图默认为调查模式。确认为技术设计后再显式设置 `"mode":"standard"` 或迁移至版本 2。每条消息明确写 `messageType`，可选同步 `sync`、异步 `async`、返回 `reply`。返回与最近未返回的同步调用配对。生命线名称须互异，生命线与消息的名称均用英文，字段使用单行文本。生命线颜色来自组件来源，功能与来源写入生命线定义。Astah 使用自己的画布布局。含组合片段、手动激活条、注记、时间列、现场证据等信息的视图，继续使用 SVG。脚本不会用简化后的原生图代替它们。

```json
{
  "version": 2,
  "components": {"app":["Client","发起请求","OEM"], "svc":["Service","处理请求","原生"]},
  "diagram": {
    "type":"sequence", "title":"请求与应答", "layout":["app","svc"],
    "links":[
      {"src":"app","dst":"svc","label":"Request","messageType":"sync"},
      {"src":"svc","dst":"app","label":"Response","messageType":"reply"}
    ]
  }
}
```

有 `frame` 时将其用作原生图名，中文 `title` 和 `description` 写入图的定义。旧模型缺少 `frame` 时沿用原始图名。用 `instances` 复用类型，`roles` 为各实例提供不同的非空角色名。桥接调用 `ILifeline.setBase` 绑定类型，同一类型复用同一原生类。匿名角色、自消息和省略回复标签仅支持 SVG。

只写新文件。临时工程保存后会重新打开，逐项比较图名、生命线名称和类型、消息名称、方向、类型和顺序，按模型 ID 将消息与图元一一对应，并检查每条消息在画布上的纵坐标是否严格递增。确认输出中有 `verified: true` 后再按图 ID 导出 PNG，目视检查文字和留白。

### 交错回调与返回

用 [交错回调示例](../assets/examples/callback.json) 可复核 Panel 同步调用 RouteService，RouteService 异步通知 Driver，Driver 回调后再由 RouteService 返回 Panel。Astah 7.2 将返回线放在服务的激活条末端，异步回调可能未延长原激活条。必要时，桥接在当前事务中用临时连线为返回预留空间，创建返回线之前即删除临时连线。保存后还会检查工程中是否有多余消息。

若本机版本无法保持顺序或回读不一致，桥接拒绝输出原生工程。使用原输入生成 SVG，保留异步回调与完整交互。

```bash
python3 -B scripts/render.py request.json request.svg
python3 -B scripts/render.py project.json selected.svg --view request
```

本机 7.2 的公开接口可读已有组件图和部署图，未提供直接创建这两类原生图的编辑器。不要把类图、复合结构图或更改扩展名的 SVG 当作原生组件图。可用以下命令在临时目录中验证基本桥接行为。

```bash
ASTAH_NATIVE_TEST=1 python3 -B -m unittest discover -s tests -p test_bridge.py
```
