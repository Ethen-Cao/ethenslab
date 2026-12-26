# 构图与可编辑示例

以下图片均由同名 JSON 生成。命令与格式见[图源与命令](rendering.md)。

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

## 顺序处理

阶段之间等距表示顺序。每个阶段说明一次变化，避免画出没有依据的耗时或线程边界。示例突出字幕叠加发生在图层合成阶段。

![视频帧经过解码、缩放和图层合成后显示](../assets/examples/pipeline.svg)

[编辑视频帧处理](../assets/examples/pipeline.json)

## 状态对照

两侧使用相同设备清单、顺序和尺寸。节目保持不变，只有选择器位置、活动路径和对应状态变化。

![后排乘客切换播放设备前后的两个稳定状态](../assets/examples/comparison.svg)

[编辑耳机与头枕切换](../assets/examples/comparison.json)

## 分层

分清一个共享来源和两个本地来源。蓝色实线指向共享节目所到的两个混音点，灰色点线表示各区本地通路及混音输出。若读者还要判断具体硬件接口，另绘硬件图。

![两个音区共享节目并分别混入本区提示](../assets/examples/layered.svg)

[编辑节目共享](../assets/examples/layered.json)

## 指标分解

总量突出，分项从同一零点开始。示例中 8、5、3 ms 是阶段耗时，0、8、13、16 ms 是相对起点的时刻。末点为合成完成，后续显示刷新未计入。

![单帧串行处理的示例耗时及累计时刻](../assets/examples/metrics.svg)

[编辑单帧耗时](../assets/examples/metrics.json)

## 经典分层图

原有蓝、绿、灰三种色带区分来源、处理与设备。红色实线强调当前解释的路径，深色点线也是有效通路。保留旧图风格时，直接复用以下示例的结构。

| 主题 | JSON | SVG |
| --- | --- | --- |
| 两名乘客独立收听 | [图源](../assets/independent.json) | [成图](../assets/independent.svg) |
| 两区镜像与各自提示 | [图源](../assets/mirror.json) | [成图](../assets/mirror.svg) |
| 后排选曲跨区播放 | [图源](../assets/cast.json) | [成图](../assets/cast.svg) |
| 后排切换输出设备 | [图源](../assets/switch.json) | [成图](../assets/switch.svg) |
| 同帧分发与显示处理 | [图源](../assets/camera.json) | [成图](../assets/camera.svg) |
