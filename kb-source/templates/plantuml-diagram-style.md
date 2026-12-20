---
title: PlantUML plain 主题绘图规范与模板
type: template
status: unreviewed
publish: true
description: 提供基于 !theme plain 的架构图、流程图和时序图模板，说明如何表达边界、条件和消息顺序，并检查静态插图。
date: '2025-12-24'
updated: '2026-10-10'
tags:
- PlantUML
- plain
- 架构图
- 流程图
- 时序图
url: /others/plantuml-元素规范/
---

# PlantUML plain 主题绘图规范与模板

同一个任务服务可以用三张图来说明。评审模块职责时看架构图，检查参数错误和重试上限时看流程图，确认调用方何时收到结果时看时序图。以下三份示例均使用 PlantUML 内置的 `!theme plain`，可以分别复制和修改。

## 1. 选择图种

| 评审问题 | 图种 | 读图时先找什么 |
| --- | --- | --- |
| 谁负责接收、排队和执行请求？ | 架构图 | 进程边界、组件职责和数据流向 |
| 输入无效或执行失败后怎么办？ | 流程图 | 判断条件、重试次数和终止出口 |
| 何时返回任务编号，何时通知完成？ | 时序图 | 消息方向、同步返回和异步通知 |

## 2. 主题、文字与边界

- **统一主题。** 每份图源从 `@startuml` 开始，下一行写 `!theme plain`，最后以 `@enduml` 结束。使用内置主题的默认配色，避免覆盖整套颜色或依赖远程主题。
- **写明边界。** 用 `package` 表示逻辑分组或进程范围，在标题里说明具体含义。用 `node` 表示设备、主机或虚拟机，用 `component` 或 `rectangle` 表示职责明确的模块。队列和存储要写出承载的数据。
- **让标签能够独立说明含义。** 模块名称优先沿用设计或代码中的名称。过长的标签可用 `\n` 分行。箭头旁写明操作或传递的数据，避免只通过颜色表达区别。
- **控制信息量。** 总览图保留边界和关键路径，复杂交互另画局部时序图。若缩到正文宽度后标注难以辨认，应优先拆图。

## 3. 架构图模板

示例把请求入口、任务队列、执行线程和策略模块放进同一服务进程，外部执行服务留在边界之外。沿实线可以追踪请求和结果的流向，虚线表示执行线程依赖处理策略。

![任务服务架构中的组件职责与数据通道](images/plantuml-diagram-style-p01.svg)

```text
@startuml
!theme plain

hide stereotype
top to bottom direction

title 任务服务：职责与数据通道

rectangle "请求数据" as Request
package "任务服务进程" as Service {
    rectangle "请求入口\n校验与调度" as API
    rectangle "任务队列" as Queue
    rectangle "Worker\n执行任务" as Worker
    component "策略模块" as Policy

    API --> Queue : 写入任务
    Queue --> Worker : 提供待处理任务
    Worker ..> Policy : 依赖处理策略
}
rectangle "结果数据" as Result
rectangle "外部执行服务\n(Backend)" as Backend <<ext>>

Request --> API : 提交请求
Worker --> Result : 写出结果
Worker --> Backend : 调用外部能力

note bottom of Result
服务边界内：入口、Worker 和策略模块
数据：请求、任务队列和结果
外部依赖：Backend
end note
@enduml
```


替换示例时先画边界，再补模块。逐条核对连线的起点、终点和动词。如果一张图同时出现消息请求和共享内存访问，分别标明传递的是描述符还是实际数据。

## 4. 流程图模板

示例先校验输入，再对有效请求进行有限次尝试。参数错误直接结束。任务最多执行三次，首次执行也计入上限，因此最多重试两次。

![请求校验与任务执行流程，失败时最多重试两次](images/plantuml-diagram-style-p02.svg)

```text
@startuml
!theme plain

title 请求处理：校验与有限次重试

start
:接收请求;
if (输入有效？) then (是)
else (否)
  :返回参数错误;
  stop
endif

partition "任务处理" {
  :attempt = 0\nmaxAttempts = 3;
  repeat
    :attempt = attempt + 1;
    :执行任务\n记录本次结果;
  repeat while (本次失败且\nattempt < maxAttempts？) is (是) not (否)
}

if (本次成功？) then (是)
  :返回成功结果;
else (否)
  :返回执行失败;
endif
stop
@enduml
```


复用时将次数上限、允许重试的失败类型和最终返回值换成实际约定。评审可分别走一遍输入无效、首次成功、重试后成功、全部失败四条路径，确认每条路径都能结束。

## 5. 时序图模板

调用方提交任务后先拿到任务编号，随后由执行线程发出完成或失败通知。调用方用同一编号关联两条消息，受理成功只说明服务接收了任务。

![异步任务受理、执行及成功或失败通知的时序](images/plantuml-diagram-style-p03.svg)

```text
@startuml
!theme plain

hide stereotype

hide footbox

title 异步任务：受理、执行与完成通知
participant "调用方\n(Caller)" as Caller <<ext>>
box "任务服务"
participant "API" as API
participant "Worker" as Worker
end box
participant "外部服务\n(External)" as External <<ext>>

autonumber "[00]"
Caller -> API : 提交任务
activate API
API ->> Worker : 投递任务
activate Worker
API --> Caller : 已受理（taskId）
deactivate API
note over Caller, API
  受理返回只确认任务已接收；
  结果由后续完成通知提供。
end note

opt 本地缓存可用
    Worker -> Worker : 读取辅助数据
end
Worker -> External : 执行请求
activate External
External --> Worker : 返回处理结果
deactivate External
alt 执行成功
    Worker ->> Caller : 完成通知（taskId, result）
else 执行失败
    Worker ->> Caller : 失败通知（taskId, error）
end
deactivate Worker
@enduml
```


本模板中，`->` 表示同步调用，`->>` 表示异步投递或通知，`-->` 表示响应。用 `opt` 表示可选步骤，用 `alt` 表示互斥分支。激活条标出调用或处理范围，图中纵向距离没有固定时间单位。若设计涉及超时，请标明计时起点、期限和超时后的处理。

## 6. 导出与复核

1. 将所选模板从 `@startuml` 到 `@enduml` 完整保存为 UTF-8 编码的 `.puml` 文件，替换示例名称、条件和消息。渲染环境需具备可显示中文的字体。
2. 用本地 PlantUML 导出 PNG 或自包含的静态 SVG。知识库正文通过相对路径引用图片，读者可在 Markdown 预览中直接查看。
3. 在浅色与深色界面分别检查标题、中文字符、箭头和长标签。确认不依赖颜色也能分清参与者、方向和条件。
4. 修改图源后重新导出静态图，核对图注、正文和可复制的模板保持一致。
