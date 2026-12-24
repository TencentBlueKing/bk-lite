# 告警丰富带上云区域显示名

Status: done

## Problem Statement

告警通知里的「云区域」目前是数字。截图中的主机 `172.20.23.11` / `prd-vsap-db1` 显示「云区域：2」。同一条标题已经带了区域名 `腾讯金融云`。

CMDB 主机字段 `cloud`、子网字段 `cloud_id` 存的是节点管理 `CloudRegion.id`。CMDB 页面用浏览器把 ID 映射成名称。告警丰富走 `search_instances_batch`，拿到的是原始 ID。内置规则投影 `{"source": "cloud"}`，通知模板再原样渲染 `enrichment.cmdb.cloud`。

客户要求两件事同时成立：

1. 告警通知展示云区域名称。
2. 告警丰富结果里带上云区域显示名，供模板、详情和后续引用使用。

## Solution

CMDB 在实例查询结果上按当前云区域列表补显示名。存储仍是 ID。告警丰富同时投影 ID 和显示名。通知模板改引用显示名。

```text
图库主机
  cloud: 2

CMDB 查询返回
  cloud: 2
  cloud_display: "腾讯金融云"

告警丰富快照
  enrichment.cmdb.cloud: 2
  enrichment.cmdb.cloud_display: "腾讯金融云"

通知模板
  云区域：{{ enrichment.cmdb.cloud_display }}
```

子网对应字段是 `cloud_id` 和 `cloud_id_display`。

## User Stories

1. As a 通知接收人, I want 告警通知里的云区域显示名称, so that 我不用再对照数字 ID。
2. As a 告警值班人员, I want 告警详情里的丰富结果带上云区域名称, so that 页面 JSON 和通知看到的是同一份显示名。
3. As a 告警配置人, I want 丰富规则可以投影 `cloud_display`, so that 自定义模板和规则能引用区域名。
4. As a 告警配置人, I want `cloud` 继续保留数字 ID, so that 已有按 ID 匹配、过滤、聚合的用法不被改掉。
5. As a 已上线环境的管理员, I want 内置 CMDB 丰富规则自动补上 `cloud_display`, so that 升级后新告警不用手工改内置投影。
6. As a 通知接收人, I want 区域名查不到或节点管理暂时不可用时通知仍能发出, so that 显示名失败不会挡住告警。

## Implementation Decisions

### 数据形状

- 主机显示名字段是 `cloud_display`。子网显示名字段是 `cloud_id_display`。
- `cloud`、`cloud_id` 继续返回存储值。不把名称写回这两个字段。
- 显示名是查询期字段。不写入图库，不加入模型 attrs，不纳入现有 `DISPLAY_FIELD_TYPES`。
- 采集快照里偶发的 `cloud_name` 不是本契约。即使实例上已有 `cloud_name`，仍按 `cloud` / `cloud_id` 现查区域名，写入 `cloud_display` / `cloud_id_display`。

### CMDB 查询

- 在 `search_instances` 和 `search_instances_batch` 返回实例前补显示名。告警丰富走 `search_instances_batch`，含按 `model_id`、`inst_uuid`、`monitor_id` 三条定位路径。
- 不把补名放进 `_serialize_instance_for_transport`。该函数还序列化模型节点，以及创建、更新、列表、全文检索等其他出口。这次只改丰富实际调用的查询。
- 名称来自 `NodeMgmt().cloud_region_list()`，形状是 `[{"id", "name"}]`。一次响应只拉一次列表，再按字符串化后的 ID 匹配。`2` 和 `"2"` 视为同一区域。
- 实例没有 `cloud` / `cloud_id`，或值为空时，不写对应显示字段。
- 列表里找不到该 ID 时，显示字段回退为原来的 ID 字符串，与 CMDB 页面 `getCloudRegionDisplayName` 一致。
- `cloud_region_list` 抛错或返回空时，查询仍成功。有 ID 则显示字段回退为 ID 字符串。不把这次失败升级成查询失败。
- 不改 CMDB 页面映射，不改 `list_proxys`，不改 `get_cloud_region_options`。

### 告警丰富

- 投影函数不改。记录上有 `cloud_display`，且规则声明了该 source，就会进入快照。
- 内置规则 `builtin_cmdb_resource` 的 `output_projection` 在保留 `{"source": "cloud"}` 的同时增加 `{"source": "cloud_display"}`。
- 内置投影不加 `cloud_id_display`。内置规则面向监控资源，主机告警走 `cloud`。
- 自定义规则不自动改投影。配置人可以手工加上 `cloud_display`。
- `init_enrichment_rules()` 继续 `get_or_create`。新环境靠更新后的 `BUILTIN_CMDB_OUTPUT_PROJECTION` 带上新字段。
- 已有环境用数据迁移修补 `preset_key="builtin_cmdb_resource"` 的投影。若还没有 `cloud_display`，就追加 `{"source": "cloud_display"}`。已有该 source 则不动。用户自建规则不动。管理员改过的内置规则若已去掉 `cloud`，仍补 `cloud_display`，因为需求要求丰富结果能带出显示名。
- 丰富缓存在 60 秒。发布后最多 60 秒内，旧缓存记录可能还没有 `cloud_display`。
- 丰富结果在事件入库时固化。不回填历史 Event / Alert。

### 通知

- 模板渲染器不改。它继续按路径取值。
- 要让截图里的「云区域」变成名称，模板必须引用 `{{ enrichment.cmdb.cloud_display }}`。继续引用 `{{ enrichment.cmdb.cloud }}` 时，正文仍是数字。
- 仓库默认通知模板没有「云区域」行，这次不改默认模板。
- 现网自定义模板不在仓库里。升级后需要把现网模板的云区域变量改成 `cloud_display`。
- 无模板时的兜底正文会把 enrichment 展开成 `- enrichment.cmdb.cloud_display: 腾讯金融云`。同时仍会列出 `- enrichment.cmdb.cloud: 2`。
- 历史告警快照没有 `cloud_display`。若模板已改成引用该字段，缺失值按现有模板规则显示为 `—`。

### 明确不改

- 图库中的 `cloud` / `cloud_id` 存储。
- 告警丰富引擎、投影算法、通知渲染器。
- 发送前再查一次 `cloud_region_list` 并改写通知上下文。
- 历史告警回填。
- CMDB 资产页展示。
- OpenAPI、动作参数、ITSM 快照的字段集合。它们继续读入库快照。新告警快照里会多出 `cloud_display`。

## Testing Decisions

测试分两层。

- 单元测试锁一个函数或一次迁移的可观察结果。外部依赖用桩。
- 场景测试按真实告警链路组装数据，覆盖截图同类主机告警从 CMDB 查询、丰富、入库快照到通知渲染。场景测试仍跑在 pytest 里，不连现网企业微信。

验证命令：

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest \
  apps/cmdb/tests/test_cloud_region_display.py \
  apps/cmdb/tests/test_enrichment_instance_lookup.py \
  apps/alerts/tests/test_enrichment_preset.py \
  apps/alerts/tests/test_enrichment_projection.py \
  apps/alerts/tests/test_enrichment_provider_cmdb.py \
  apps/alerts/tests/test_enrichment_chain_service.py \
  apps/alerts/tests/test_cloud_region_display_enrichment.py \
  apps/alerts/tests/test_notification_template_render_pure.py \
  --no-cov
```

实现时若文件名调整，以实际落地文件为准，但下面每条场景都要有对应用例。

建议新文件：

- `server/apps/cmdb/tests/test_cloud_region_display.py`
- `server/apps/alerts/tests/test_cloud_region_display_enrichment.py`

现有文件补断言：

- `server/apps/cmdb/tests/test_enrichment_instance_lookup.py`
- `server/apps/alerts/tests/test_enrichment_preset.py`
- `server/apps/alerts/tests/test_enrichment_projection.py`
- `server/apps/alerts/tests/test_enrichment_chain_service.py`
- `server/apps/alerts/tests/test_notification_template_render_pure.py`

### 单元测试

#### CMDB 显示名

| ID | 场景 | 期望 |
|---|---|---|
| U1 | 主机 `cloud=2`，区域列表含 `{id: 2, name: "腾讯金融云"}` | 返回 `cloud=2` 且 `cloud_display="腾讯金融云"` |
| U2 | 主机 `cloud="2"` | 与 U1 相同，字符串 ID 也能命中 |
| U3 | 主机 `cloud=2.0` 这类可解析整数 | 按整数 ID 命中名称 |
| U4 | 子网 `cloud_id=2` | 返回 `cloud_id=2` 且 `cloud_id_display="腾讯金融云"` |
| U5 | 实例同时没有 `cloud` 和 `cloud_id` | 不新增 `cloud_display`、`cloud_id_display` |
| U6 | `cloud` 为空字符串或 `None` | 不写 `cloud_display` |
| U7 | `cloud=9`，区域列表没有 id 9 | `cloud_display="9"` |
| U8 | `cloud_region_list` 抛错 | 查询仍返回实例，`cloud` 仍为原值，`cloud_display` 回退为 ID 字符串 |
| U9 | `cloud_region_list` 返回空列表 | 同 U8 |
| U10 | 一次 `search_instances_batch` 返回两台主机，分属区域 2 和 3 | 两条都带各自显示名，`cloud_region_list` 只调用一次 |
| U11 | 实例上已有残留 `cloud_name="旧名"`，区域表现名是「腾讯金融云」 | `cloud_display="腾讯金融云"`，不把 `cloud_name` 当作契约 |
| U12 | `search_instances` 单条查询主机 | 与批量查询一样补上 `cloud_display` |
| U13 | `search_instances_batch` 不带 `model_id`，按 `inst_uuid` 命中主机 | 返回结果含 `cloud_display` |
| U14 | `search_instances_batch` 不带 `model_id`，按 `monitor_id` 命中主机 | 返回结果含 `cloud_display` |
| U15 | 组织不匹配被过滤掉的实例 | 仍不返回该实例，行为与现网一致 |
| U16 | 查询前后图库记录 | `cloud` 仍是 ID，没有写入 `cloud_display` |
| U17 | 区域改名后再查同一主机 | `cloud_display` 为新名称 |
| U18 | `list_instances`、`create_instance`、模型列表 | 不因这次改动新增显示字段 |
| U19 | `get_cloud_region_options` | 仍返回 `{id, name}`，契约不变 |

#### 投影、内置规则、迁移

| ID | 场景 | 期望 |
|---|---|---|
| U20 | 记录含 `cloud=2`、`cloud_display="腾讯金融云"`，投影声明这两个 source | 投影结果同时含 ID 和显示名 |
| U21 | 记录含 `cloud_display`，投影只声明 `cloud` | 结果只有 `cloud`，不自动带出显示名 |
| U22 | 投影声明 `cloud_display`，记录没有该键 | 结果不含 `cloud_display` |
| U23 | 更新后的 `BUILTIN_CMDB_OUTPUT_PROJECTION` | 同时包含 `cloud` 和 `cloud_display`，仍不含 `owner`、`business_system` |
| U24 | 空库执行 `init_enrichment_rules()` | 新建内置规则投影含 `cloud_display` |
| U25 | 已有内置规则投影只有旧字段，执行迁移 | 投影追加 `cloud_display`，原有 source 顺序和内容保持 |
| U26 | 内置规则已含 `cloud_display`，再执行迁移 | 不重复追加 |
| U27 | 用户自建 CMDB 规则 | 迁移不改它的投影 |
| U28 | 再次执行 `init_enrichment_rules()` | 不覆盖已有内置规则的其他字段，与现网 `get_or_create` 行为一致 |

#### 通知渲染

| ID | 场景 | 期望 |
|---|---|---|
| U29 | 上下文 `enrichment.cmdb.cloud_display="腾讯金融云"`，模板引用该路径 | 渲染结果为「腾讯金融云」 |
| U30 | 同一上下文，模板仍引用 `enrichment.cmdb.cloud` | 渲染结果为 `2` |
| U31 | 快照没有 `cloud_display`，模板引用该路径 | 显示 `—`，`missing_fields` 含该路径 |
| U32 | 事件模板引用 `events.latest.enrichment.cmdb.cloud_display` | 渲染事件上的显示名 |
| U33 | 无模板兜底正文，快照同时有 `cloud` 和 `cloud_display` | 正文同时出现 `enrichment.cmdb.cloud: 2` 和 `enrichment.cmdb.cloud_display: 腾讯金融云` |

### 场景测试

场景数据对齐截图，便于对照：

```text
主机 IP: 172.20.23.11
主机名: prd-vsap-db1
cloud: 2
区域名: 腾讯金融云
指标: cpu_usage_core
所属应用: SAP总账系统:prd-非信创
级别: 严重
时间: 2026-11-25 21:22:14
```

| ID | 场景 | 步骤 | 期望 |
|---|---|---|---|
| S1 | 截图同类主机告警，新链路 | CMDB 返回主机且带 `cloud_display`。内置规则丰富。模板使用 `云区域：{{ enrichment.cmdb.cloud_display }}` | 事件和告警快照同时有 `cloud=2` 与 `cloud_display="腾讯金融云"`。通知正文「云区域」为「腾讯金融云」 |
| S2 | 同一告警，模板仍引用 `cloud` | 丰富结果与 S1 相同，模板不改 | 通知「云区域」仍为 `2`。用来锁住「只加字段、不改模板，正文不会变」 |
| S3 | 告警详情读取新快照 | 读取 S1 的 `alert.enrichment` | JSON 含 `"cloud": 2` 和 `"cloud_display": "腾讯金融云"` |
| S4 | 字符串云区域 ID | 主机 `cloud="2"` | 丰富和通知与 S1 相同 |
| S5 | 未知区域 ID | 主机 `cloud=9`，列表无此区域 | `cloud_display="9"`。通知在引用显示名时展示 `9`，发送不失败 |
| S6 | 节点管理区域列表失败 | `cloud_region_list` 抛错，CMDB 查询仍成功 | 事件仍入库。显示名回退为 ID。通知能发出 |
| S7 | CMDB 批量查询失败 | `search_instances_batch` 抛错 | 保持现网丰富失败语义。不入库半套显示名。通知仍按无该丰富字段发出 |
| S8 | 自定义规则只投影 `cloud` | 规则不声明 `cloud_display` | 快照含 `cloud=2`，不含 `cloud_display`。`Event.service` 仍按现网由应用归属写入。证明自定义规则不被内置迁移改写 |
| S9 | 自定义规则投影 `cloud_display` | 规则声明该 source | 快照含显示名，通知可引用 |
| S10 | 已有环境升级 | 库中已有旧内置规则，执行迁移后再接入新事件 | 新事件快照含 `cloud_display` |
| S11 | 历史告警不回填 | 升级前入库的告警快照只有 `cloud=2` | 升级后该快照仍无 `cloud_display`。旧模板继续显示 `2`。新模板引用显示名时显示 `—` |
| S12 | 提醒或恢复再次通知历史告警 | 使用 S11 的旧快照渲染 | 不在发送时补查区域名。结果与 S11 相同 |
| S13 | 区域改名后的新告警 | 区域 2 改名为「金融云」，再接入新事件 | 新快照 `cloud_display="金融云"`。已入库旧告警保持「腾讯金融云」 |
| S14 | 丰富缓存未过期 | 先按旧查询结果写入 60 秒缓存，再补上显示名逻辑 | 缓存命中期间可能仍无 `cloud_display`。缓存失效后的新查询带显示名 |
| S15 | 子网实例查询 | `search_instances_batch` 查子网 | 返回 `cloud_id_display`。内置主机规则不因此改投影 |
| S16 | 监控事件不带 `cloud_region_id` | 事件只有 `cmdb_id` / `monitor_id` | 仍能通过 CMDB 丰富得到 `cloud_display` |
| S17 | 应用名和责任人链路回归 | 同一条丰富仍投影 `ip_addr`、负责人字段，并写入 `service` | 原有丰富字段和 `Event.service` 行为不变 |
| S18 | 测试发送 | 用已入库且含 `cloud_display` 的告警走模板测试发送上下文 | 渲染结果与正式通知相同，使用显示名 |
| S19 | 无模板渠道兜底 | 分派通知未绑定模板 | 兜底正文列出 `cloud_display` 的名称 |
| S20 | 组织隔离回归 | 主机属于其他组织 | 丰富查不到该实例，不泄露其云区域名 |

S1 到 S3 是这次需求的主验收。S2、S11、S12 用来防止把「丰富已有显示名」误判成「旧模板和历史告警会自动变成名称」。

### 回归

这些现有行为必须继续成立：

- `search_instances_batch` 的组织过滤、UUID 大小写、`monitor_id` 定位。
- 投影只复制声明字段，空投影不泄露整实例。
- 内置规则 `get_or_create` 不覆盖管理员停用状态。
- 通知模板缺字段显示 `—`。
- 默认通知模板正文不被这次改写。

## Out of Scope

- 把通知里的 `enrichment.cmdb.cloud` 在发送前改写成名称。
- 回填历史告警的 `cloud_display`。
- 修改现网自定义通知模板。这是上线操作，不在本次代码改动内。
- CMDB 页面、导入导出、全文检索、LLM 查询出口补显示名。
- 把 `cloud` 改成模型 display 字段并落库。
- 子网告警的内置投影。

## Open Questions

无。字段名、保留 ID、模板改引用 `cloud_display`、历史告警不回填，已按上次方案确认口径写入上文。

## 确认清单

- [x] CMDB 查询返回 `cloud_display` / `cloud_id_display`，存储仍是 ID
- [x] 内置丰富同时投影 `cloud` 和 `cloud_display`
- [x] 通知要显示名称时，模板引用 `cloud_display`
- [x] 历史告警不回填
- [x] 上表 U1–U33、S1–S20 作为本次测试范围

## 完成证据

实现落点：

- `server/apps/cmdb/services/cloud_region_display.py`：查询期补 `cloud_display` / `cloud_id_display`。`cloud_region_list` 失败时记 WARNING，查询仍成功，显示名回退为 ID 字符串。
- `server/apps/cmdb/nats/nats.py`：`search_instances` 与 `search_instances_batch` 三条返回路径在组织过滤后补显示名。
- `server/apps/alerts/constants/init_data.py`：内置投影在 `cloud` 后增加 `cloud_display`。
- `server/apps/alerts/migrations/0046_builtin_cmdb_cloud_display.py`：已有 `builtin_cmdb_resource` 规则追加 `cloud_display`。

验证命令与结果（2026-12-24，sqlite）：

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest \
  apps/cmdb/tests/test_cloud_region_display.py \
  apps/cmdb/tests/test_enrichment_instance_lookup.py \
  apps/alerts/tests/test_enrichment_preset.py \
  apps/alerts/tests/test_enrichment_projection.py \
  apps/alerts/tests/test_enrichment_provider_cmdb.py \
  apps/alerts/tests/test_enrichment_chain_service.py \
  apps/alerts/tests/test_cloud_region_display_enrichment.py \
  apps/alerts/tests/test_notification_template_render_pure.py \
  --no-cov
```

结果：`164 passed in 21.70s`。U1–U33、S1–S20 均有对应用例且通过。同命令覆盖的既有丰富、投影、通知渲染回归也通过。

上线后仍需把现网自定义通知模板的云区域变量改成 `{{ enrichment.cmdb.cloud_display }}`。继续引用 `{{ enrichment.cmdb.cloud }}` 时正文仍是数字。
