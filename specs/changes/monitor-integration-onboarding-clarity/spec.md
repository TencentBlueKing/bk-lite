# 监控中心集成接入前置说明

Status: done

## Problem Statement

运维在监控中心「集成」里接入对象时，看不清这条监控怎么采、要不要先做前置动作。

自建模板卡片只打「自建」，API、PULL、SNMP、脚本混在一起。Exporter 类（如 Oracle）要靠节点管理里的对应组件包下发，但包不是产品全量内置的；接入页不提示缺包，填完才发现下发不了。Telegraf、Exporter、StarGazer 的依赖关系没有总览，只有部分标题带 Telegraf，容易懵。

## Solution

集成列表把「来源」和「采集方式」拆开：自建卡片保留「自建」，再打类型标签。Exporter 接入页顶部 Warning：节点管理还没有对应 Exporter 包时提示去上传，保存不拦截。监控中心通过内部 NATS 向节点管理查询组件包状态，前端不直连节点管理。集成工具栏「新建」旁边放问号，打开侧栏讲清四类依赖。

对照原型：`web/public/prototypes/monitor-integration-opt.html`。问号在搜索条右侧、新建按钮左侧。

## User Stories

1. As a 运维, I want 自建集成卡片同时看到「自建」和 API / PULL / SNMP / 脚本, so that 不用点进去也能分清采集方式。
2. As a 运维, I want 内置卡片继续只显示来源（内置或导入包版本）, so that 卡片上不堆 Telegraf / Exporter / StarGazer 标签。
3. As a 运维, I want 打开 Oracle 这类 Exporter 接入页时，若节点管理没有对应已导入的 Exporter 包，页面最上方出现 Warning 和「去节点管理上传」, so that 我先补包再接入。
4. As a 运维, I want 缺包时仍能填写并保存接入配置, so that 准备包和填表可以并行。
5. As a 运维, I want 集成列表搜索条右侧、新建按钮旁边有问号，点开侧栏说明 Telegraf、Exporter、StarGazer、自建各自依赖什么, so that 接入前知道要不要做前置动作。
6. As a 没有节点管理菜单的用户, I want Warning 仍可见，但没有上传跳转, so that 不会打开无权限页。

## Implementation Decisions

- 自建判定沿用现有 `template_type`：`api`、`pull`、`snmp`、`script`。卡片第二枚标签文案：API、PULL、SNMP、脚本。来源标签仍用现有 SourceOriginBadge（自建灰、内置蓝）。
- 内置卡片不加采集依赖标签。依赖只写在全局说明抽屉里。
- 「节点管理有没有对应 Exporter」指：节点管理 `Collector` 中存在同名采集器，且至少一条记录的 `imported_package_version` 非空。只有采集器元数据、没有导入包，视为缺失。不检查某个节点是否已安装。
- 仅 `collect_type = exporter` 的集成详情做缺包检测（配置、指标等子页共用详情壳）。匹配键是当前插件的 `collector` 名称（Oracle-Exporter、Kafka-Exporter 等），不是对象展示名，也不写死 Oracle。
- 监控中心查询节点管理必须走内部 NATS：节点管理注册新方法（不要复用现有空实现的 `collector_list`），RPC 客户端转发，监控 HTTP 再包一层给前端。前端只调监控接口，不调节点管理 HTTP。
- NATS 入参是采集器名称列表。出参按名称给出：是否找到采集器、是否已导入包、导入版本。监控在 RPC 失败时视为「无法确认」，Warning 仍展示，文案区分「未检测到包」和「无法确认」。
- Warning 是 Ant Design `Alert` `type="warning"`，放在接入配置区最上方。有节点管理采集器菜单时，「去节点管理上传」新开 `/node-manager/collector`。保存、接入提交不因缺包禁用。
- 全局问号放在集成列表 `SearchActionBar` 的 `actions` 里，顺序为问号、新建。侧栏复用现有 OperateDrawer。内容按运行依赖分四块（Telegraf / Exporter / StarGazer / 自建），不枚举全部插件。单插件操作指南仍用现有接入指南，不合并进这个抽屉。
- 原型对照条和「内置也打依赖标签」开关不是产品功能。

NATS 与 HTTP 形状（来自对齐讨论，不是现网接口）：

```json
{
  "collector_names": ["Oracle-Exporter"],
  "items": [
    {
      "name": "Oracle-Exporter",
      "found": true,
      "has_imported_package": false,
      "imported_package_version": ""
    }
  ]
}
```

`has_imported_package` 为真当且仅当该名称下至少一条采集器 `imported_package_version` 非空。

## Testing Decisions

- 好的测试只锁用户可观察行为：卡片标签、Warning 显隐与跳转、NATS 入参出参、监控在 RPC 失败时的展示。不测 NATS 传输、不测节点安装过程。
- 节点管理：按采集器名称聚合包状态；同名多 OS/架构时只要一条有版本即视为已导入；空名称列表返回空 items。
- RPC 客户端：方法名和参数原样转发，沿用现有 NodeMgmt 转发测试。
- 监控：Exporter 插件在缺包、有包、RPC 失败三种结果下的 HTTP 契约。
- 前端：自建四类标签与内置不打类型标签；问号在新建左侧；Exporter 接入页 Warning 与链接；非 Exporter 不请求或缺省不展示。
- 先验：`test_node_mgmt_forwarding.py`、`pluginSourceBadge`、集成列表卡片、`pluginGuidePanel` 抽屉。

## Out of Scope

- 内置卡片上的 Telegraf / Exporter / StarGazer 标签。
- 拦截保存或禁用接入。
- 检测节点上是否已安装该 Exporter。
- 自动打开导入弹窗或代为上传包。
- 改 Telegraf / StarGazer 的健康检查或接入连通性测试。
- 自定义模板类型集合以外的新采集方式。
- 实现或改变现有空的 `collector_list` NATS 方法。

## Further Notes

- 已确认：缺包 Warning 可保存；问号在新建旁；查询走内部 NATS。
- GitHub：[#7394](https://github.com/TencentBlueKing/bk-lite/issues/7394) 类型标签、[#7395](https://github.com/TencentBlueKing/bk-lite/issues/7395) NATS、[#7396](https://github.com/TencentBlueKing/bk-lite/issues/7396) Warning（依赖 7395）、[#7397](https://github.com/TencentBlueKing/bk-lite/issues/7397) 依赖说明。
