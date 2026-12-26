# 构图与可编辑示例

以下图片均由同名 JSON 生成。命令与格式见[图源与命令](rendering.md)。

## 逐步讲解

![原帧录像和裁剪预览两条支路](../assets/examples/mixed-fanout.svg)

[编辑图源](../assets/examples/mixed-fanout.json) · [步骤一，原帧](../assets/examples/steps/mixed-fanout-record.svg) · [步骤二，局部预览](../assets/examples/steps/mixed-fanout-crop.svg)

录像输入直接取完整画面。局部预览需要额外裁剪。各步保留另一条路径。读者可跟踪同一个路锥，分辨视野变化。

## 地址引用

![消息字段先引用调用缓冲区，参数描述再引用两个张量](../assets/examples/tensor-references.svg)

[编辑图源](../assets/examples/tensor-references.json) · [追踪输入](../assets/examples/steps/tensor-references-read.svg) · [追踪输出](../assets/examples/steps/tensor-references-write.svg)

箭头表示两级地址引用。张量实际由哪一端写、哪一端读，标在相应存储对象内。输出参数在调用前就能描述写入目标，数据要等到执行完成并可见后才能读取。

## 分发

来源画一次。表达分支用途时，让同一特征跨图保持可识别，例如路锥、车辆与停车线。仪表局部来自原帧，中控保留整帧。辅助线仅示意叠加效果，不表示标定距离。

![同一帧在仪表和中控的两种显示结果](../assets/examples/fanout.svg)

[编辑同帧分送](../assets/examples/fanout.json) · [编辑四方订阅](../assets/examples/fanout-four.json)

只关心接收者时，按同一顺序排列去向，用一条主箭头交代方向。分支圆点表示关联端点，分发符号仅表示操作类型。实际分支数由可追溯的连线决定。

![同一车速更新分发给四个订阅方](../assets/examples/fanout-four.svg)

## 汇聚

多个输入均参与处理。音频混合用加号。普通汇聚用收束符号，避免暗示算术求和。若当前只允许一路通过，采用切换图。

![三路声音同时送入一个音区混音器](../assets/examples/aggregation.svg)

[编辑音区混音](../assets/examples/aggregation.json)

![远端事件筛选后再与本地事件汇聚](../assets/examples/preprocess.svg)

[编辑带预处理的事件汇聚](../assets/examples/preprocess.json)

## 顺序处理

阶段之间等距表示顺序。每个阶段说明一次变化，避免画出没有依据的耗时或线程边界。示例突出字幕叠加发生在图层合成阶段。

![视频帧经过解码、缩放和图层合成后显示](../assets/examples/pipeline.svg)

[编辑视频帧处理](../assets/examples/pipeline.json)

## 状态对照

两侧使用相同设备清单、顺序和尺寸。节目保持不变，只有选择器位置、活动路径和对应状态变化。

![后排乘客切换播放设备前后的两个稳定状态](../assets/examples/comparison.svg)

[编辑耳机与头枕切换](../assets/examples/comparison.json)

![主信号失效且备用信号有效时切换输入](../assets/examples/input-switch.svg)

[编辑输入切换](../assets/examples/input-switch.json)。主备状态使用勾选、虚实边框和状态词共同标记。选择器图标也指向对应端点。

## 分层

分清一个共享来源和两个本地来源。蓝色实线指向共享节目所到的两个混音点，灰色点线表示各区本地通路及混音输出。若读者还要判断具体硬件接口，另绘硬件图。

![两个音区共享节目并分别混入本区提示](../assets/examples/layered.svg)

[编辑节目共享](../assets/examples/layered.json)

![三类独立音量请求送入同一队列](../assets/examples/layered-merge.svg)

[编辑三输入汇聚](../assets/examples/layered-merge.json)。只描述入队，未指定仲裁策略。

![原帧绕过显示处理，沿预留空列直达缓存](../assets/examples/layered-bypass.svg)

[编辑同列跨层直连](../assets/examples/layered-bypass.json)。原帧不经过缩放或辅助线叠加。

## 指标分解

总量突出，分项从同一零点开始。示例中 8、5、3 ms 是阶段耗时，0、8、13、16 ms 是相对起点的时刻。末点为合成完成，后续显示刷新未计入。

![单帧串行处理的示例耗时及累计时刻](../assets/examples/metrics.svg)

[编辑单帧耗时](../assets/examples/metrics.json)

![单帧处理耗时与总预算的差值](../assets/examples/budget.svg)

[编辑预算示例](../assets/examples/budget.json)。预算标记与累计时间轴对齐。上方横条比较三个阶段，下方单独比较总量和预算。

## 并行区间

![串行与跨帧流水处理的总历时](../assets/examples/intervals.svg)

[编辑时间区间](../assets/examples/intervals.json)。按帧分行，同组共享时钟。帧 B 开始解码时，帧 A 仍在后续阶段。重叠 8 ms 只减少两帧总历时。

## 独立指标对照

![两组单帧延迟 P95 采用相同刻度](../assets/examples/paired.svg)

[编辑独立对照](../assets/examples/paired.json)。每组变化率分别以同组版本 A 的数值为分母。小尺寸相对降幅更大，大尺寸绝对减少的毫秒数更多。

## 经典分层图

原有蓝、绿、灰三种色带区分来源、处理与设备。红色实线强调当前解释的路径，深色点线也是有效通路。保留旧图风格时，直接复用以下示例的结构。

| 主题 | JSON | SVG |
| --- | --- | --- |
| 两名乘客独立收听 | [图源](../assets/independent.json) | [成图](../assets/independent.svg) |
| 两区镜像与各自提示 | [图源](../assets/mirror.json) | [成图](../assets/mirror.svg) |
| 后排选曲跨区播放 | [图源](../assets/cast.json) | [成图](../assets/cast.svg) |
| 后排切换输出设备 | [图源](../assets/switch.json) | [成图](../assets/switch.svg) |
| 同帧分发与显示处理 | [图源](../assets/camera.json) | [成图](../assets/camera.svg) |
