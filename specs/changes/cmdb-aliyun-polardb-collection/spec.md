# 阿里云 PolarDB 配置采集

Status: implemented

## Problem Statement

现场把阿里云 PolarDB（常见是 PostgreSQL 版，集群 ID 以 `pc-` 开头）当成 PostgreSQL 来同步。现有 `aliyun_pgsql` 只调用 RDS `DescribeDBInstances`（`Engine=PostgreSQL`），PolarDB 走另一套 OpenAPI，任务可以显示成功，清单里却没有这些集群。产品手册已写明 PolarDB PostgreSQL 有监控、无 CMDB 对象；管理员无法在资产里看到 PolarDB，也无法把它挂到应用资源视图。

## Solution

在现有阿里云账号采集任务中增加一类子资源：PolarDB 集群。不新增采集任务类型，不改 RDS PostgreSQL / MySQL。一次 `DescribeDBClusters` 拉回该地域全部 PolarDB（MySQL、PostgreSQL、Oracle 兼容），写入新模型 `aliyun_polardb`。集群归属账号；空规格、Serverless、按量无到期时间仍入库。某一类资源失败时，已成功的类继续更新，这一轮不把 PolarDB 失败当成「账号下没有 PolarDB」。

## User Stories

1. As a CMDB 管理员, I want 在阿里云分组下看到 PolarDB 集群模型, so that PolarDB 与 RDS PostgreSQL 分开管理，不会互相覆盖。
2. As a CMDB 管理员, I want 现有阿里云账号采集任务自动发现 PolarDB 集群, so that 不必另建任务或另填一套 AK。
3. As a CMDB 管理员, I want 资产里看到集群 ID、名称、引擎、版本、状态、规格、地域和账号归属, so that 能对上控制台里的 `pc-` 集群。
4. As a CMDB 管理员, I want 同一模型收录 MySQL、PostgreSQL 和 Oracle 兼容的 PolarDB, so that 不用按引擎拆三套采集。
5. As a CMDB 管理员, I want Serverless 或规格字段为空的集群仍然入库, so that 不会因为没有包年规格而整条同步失败。
6. As a CMDB 管理员, I want 云上改名后仍更新原来那条资产, so that 手工属性和关系留在同一 `inst_uuid` 上。
7. As a CMDB 管理员, I want PolarDB 接口失败时 RDS 和其他产品照常更新，且这一轮不删除已有 PolarDB, so that 缺 `polardb:DescribeDBClusters` 权限不会被当成「集群已释放」。
8. As a CMDB 管理员, I want PolarDB 出现在应用资源视图的应用服务层, so that 可以把它挂到应用上。

## Implementation Decisions

### 边界

- 本期只做 CMDB 配置采集。清单调用放在阿里云账号采集和 Stargazer 阿里云输入里。
- 不新增对外 API，不新增采集任务类型。任务保存、手动执行、周期执行、地域下发沿用现有阿里云账号任务。
- 不把 PolarDB 行写入 `aliyun_pgsql` 或 `aliyun_mysql`。RDS 继续只走 RDS 接口。
- 不采集 PolarDB-X。不把节点、数据库、连接地址拆成子模型。
- 不把 `aliyun_polardb` 加入监控实例同步，也不对它开放「建立监控关联」。企业包 PolarDB PG Exporter 仍是独立 SQL 监控，本期不对账。
- 采集不写、不清 `node_id` 和 `monitor_id`。
- AK/SK 沿用现有云任务加密凭据。日志不包含凭据、请求正文或响应正文。

### 模型

- 模型 id 为 `aliyun_polardb`，名称「阿里云 PolarDB」，放在现有阿里云分组下。
- 粒度是集群。`resource_id` 保存 `DBClusterId`。`inst_name` 写成 `名称(资源ID)`，名称为空时用资源 ID。
- 应用拓扑层级为应用服务层，与 `aliyun_pgsql` 相同。
- 子资源 `belong` 账号，关系 n:1，沿用现有 `set_asso_instances`。
- 对账键与现有阿里云子资源一致：采集用 `resource_id` 认同一条资产，改名只更新 `inst_name` 和其他采集字段。
- 组织和清理策略沿用现有云采集。只有整轮快照完整时才按任务策略删除本任务拥有、且本轮清单不再出现的资产。

### 清单接口

- 产品：云原生数据库 PolarDB。接口 `DescribeDBClusters`，版本 `2017-08-01`。
- 必填 `RegionId` 为任务当前地域。不传 `DBType`，一次收下 MySQL、PostgreSQL、Oracle。
- 分页：`PageSize=100`，`PageNumber` 递增，直到本页为空或已达 `TotalRecordCount`。
- 权限拒绝、限流耗尽、分页中断记为 PolarDB 产品失败，不能当成空清单。
- 标签优先使用列表返回的 `Tags`。失败时不得把已有标签写成空。

### 身份与字段

每条集群都有 `organization`、`resource_name`、`resource_id`、`inst_name`、`region`、`tag`、`auto_collect`、`collect_time`、`collect_task`。

另外写入：

- `zone`：`ZoneId`
- `vpc`：`VpcId`
- `engine`：`DBType` 原值（`MySQL` / `PostgreSQL` / `Oracle`）
- `version`：`DBVersion` 原值
- `status`：`DBClusterStatus` 原值
- `class`：`DBNodeClass`；缺失写空串
- `node_count`：`DBNodeNumber`；缺失按 0
- `cpu`：`CpuCores`；缺失按 0
- `memory_mb`：`MemorySize`；缺失按 0。接口若已是 MB 则原样入库，实现时按当时官方单位核对，不得把空值送进强制 `int`
- `storage_type`：`StorageType`
- `storage_gb`：`StorageSpace`；单位按官方 GB；缺失按 0
- `network_type`：`DBClusterNetworkType`
- `lock_mode`：`LockMode`
- `charge_type`：`PayType` 原值
- `serverless_type`：`ServerlessType`；非 Serverless 写空串
- `create_time` / `expire_time`：北京时间，与现有阿里云 RDS 时间处理一致；按量到期为空串

状态和付费类型保存接口原值。用户在模型上另加的属性不写、不清。

### 失败

- 与现有阿里云采集一致：PolarDB 查询或格式化失败时，该模型带采集错误，其它成功产品继续入库。
- 本轮任一产品失败则快照不完整，不用于删除已有 PolarDB。
- 错误记录带任务地域和产品，单条格式化失败时带集群 ID。不写凭据。

## Testing Decisions

好的测试只断言用户可见结果：清单是否包含 `pc-` 集群、引擎原值、空规格能否入库、PolarDB 失败是否不影响 RDS、改名是否仍是同一资产、输出中没有凭据。不锁 SDK 内部字段顺序，不连接真实阿里云账号。

测试缝：

- Stargazer 清单与格式化：用 PolarDB SDK 响应模型或同等 `to_map` 结构驱动 `list` / `format`，对齐现有阿里云 Kafka / RDS 纯函数测试。
- CMDB 入库：用固定 Prometheus 向量驱动现有阿里云账号采集插件的 `format_data` / `format_metrics`，对齐 Kafka Serverless 缺失数字仍入库。
- 模型契约：应用拓扑层级、连接依赖白名单、账号采集指标名包含 `aliyun_polardb`。

## Out of Scope

- PolarDB-X、节点子模型、库和连接串。
- 把 PolarDB 并进 `aliyun_pgsql` / `aliyun_mysql`。
- PolarDB 监控对象、Exporter、监控实例同步、建立监控关联。
- 新增采集任务类型或对外 API。
- 修改 RDS PostgreSQL 现有清单与字段。
- CMP 旧客户端路径上的重复实现，除非它仍是当前阿里云账号采集入口。

## Further Notes

- 接口字段以 PolarDB `DescribeDBClusters`（2017-08-01）为准。实现时若官方分页或单位已变，先核对当前文档，再保持本规格的模型和产品边界。
- 现场验收：账号只有 PolarDB、没有 RDS PG 时，`aliyun_pgsql` 可以为空，`aliyun_polardb` 必须有对应 `pc-` 集群。

## Completion evidence

- Stargazer：`cd agents/stargazer && PYTHONPATH=. uv run pytest tests/test_aliyun_collection_pure.py -q` → **49 passed**
- Server：`cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/cmdb/tests/test_aliyun_collection_service.py apps/cmdb/tests/test_application_connect_dependency_model_config.py apps/cmdb/tests/test_app_topo_layer.py apps/cmdb/tests/test_model_config_tag.py --no-cov -q` → **73 passed**
