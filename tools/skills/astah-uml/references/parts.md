# 组合结构图的部件和端口

[路由服务示例](../assets/examples/parts.json) 展示两个委托连接器（Delegation Connector）和一个装配连接器（Assembly Connector）。

```bash
python3 -B scripts/render.py assets/examples/parts.json parts.svg
```

## 部件与边界

在 `composite` 视图中，用 `domains` 的 `component` 域表示外层组件。内部部件（Part）在 `symbols` 中指定为 `part`，在 `parents` 中指定直接所属的组件域。部件为无组件图标的二维实线框。示例中 `api : RouteFacade` 的角色名来自 `roles.front`，类型来自组件定义。边界不占 `layout` 中的实例位置。

## 端口与连接器

端口（Port）由 `owner`、`interface`、`role` 声明。图中方形端口的中心落在相应边界上。每条连接器引用两个独立端口，每个端口只用于一条连接器。连线用接口名称作为标签。

| 连接器 | 两端 | 示例 |
|---|---|---|
| `assembly` | 内部需求端口与内部提供端口，接口相同。需求端画半圆，提供端画球 | `api` 通过 `IRoutePolicy` 使用 `router` 的能力 |
| `delegation` | 外层组件的边界端口与直属部件的端口。接口和角色均相同，端口间画无箭头实线 | 服务对外提供的 `IRoute` 由 `api` 实现。部件 `router` 需要的 `IDevice` 由外层引入 |

委托关系固定以外层组件域的 `id` 为 `src`，内部部件键为 `dst`。这两个字段只确定端口归属，消息可以沿接口双向传递。用 `points` 指定正交路径，首点为组件边界上的端口中心，末点为内部部件边上的端口中心。首尾线段垂直于相应边，长度至少为 16，端点距角至少为 10。外层端口向外突出 6，须在画布和上层域内预留空间。连线与标签不能穿过无关部件、其他域或域标题。

当前子集支持一个端口声明一个接口，委托限直接父子两层。跨多层委托、多接口端口、部件数组和连接器多重性尚未建模。
