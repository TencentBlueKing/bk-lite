# 模块 ARD：CMDB（配置管理）

> Migrated from `spec/ARD/modules/cmdb.md` as legacy capability evidence.

> 路径 `server/apps/cmdb` ｜ API 前缀 `api/v1/cmdb/`

## 1. 职责【已实现/已存在】
管理基础设施资产清单、模型定义与自动化采集；以图数据库维护资产关系与拓扑，记录变更历史，支持配置文件版本化，并提供 IPAM 子网/IP 视图、IP 发现与自动对账能力。

## 2. 数据模型与存储【已实现/已存在】
| 模型 | 文件 | 说明 |
|------|------|------|
| CollectModels / OidMapping / PortFingerprint | `models/collect_model.py` | 采集任务（SNMP/云/协议/K8s/DB/拓扑），加密凭据，结果 JSON；端口指纹 `(port, target_type)` 唯一 |
| ChangeRecord | `models/change_record.py` | 变更审计（前后快照、操作类型、场景） |
| ConfigFileVersion | `models/config_file_version.py` | 配置文件版本，内容存 MinIO |
| ShowField | `models/show_field.py:7` | 实例列表展示字段配置，按 创建人×model_id 保存 `show_fields` 列表（JSON） |
| FieldGroup / UserPersonalConfig / PublicEnumLibrary | `models/*.py` | UI 字段分组、个人偏好、共享枚举 |
| SubscriptionRule | `models/subscription_rule.py` | 变更订阅 |
| NodeMgmtSyncConfig / NodeMgmtSyncRun | `models/node_mgmt_sync.py:7,22` | 节点管理同步配置与运行记录（两个独立模型） |
| CollectTaskCredentialHit | `models/collect_task_credential_hit.py` | 采集任务凭据使用审计 |
| IPAMReconcileSource | `models/ipam_models.py:7` | IPAM 自动对账来源登记表，记录参与对账的 `(model_id, ip_attr_id)`，默认由迁移预置 `host.ip_addr` 与 `network.ip` |
| ScanTask / ScanExecution / ScanFamilyRun / ScanHit | `models/scan_model.py:39,115,148,177` | 网段扫描任务、执行、家族运行与命中；任务勾选 `network/host/physcial_server/database/middleware/influxdb`（读取旧 mysql/postgresql/mssql 合并为 database）；触发时 database 按端口指纹拆 mysql/postgresql/mssql 三枪，协议族一次接纳，JOB 族（主机/中间件）按执行 `schedule` 切批排队；`ScanFamilyRun` 以 `(execution, model_id, driver_type, batch_index)` 区分同模型多批；网段前缀下限 /21。递进扫描以 `schedule.scan_done`（Stargazer `stage=done`）收口，不以去重 host 到齐为准，墙钟兜底；`recover_due_scan_executions` 每分钟补偿卡住的 running。中间件收口可按 VM `listen_port` 拆行，但 JOB success 命中不得因指标尚未可读而删除（`scan_finalize_service.explode_middleware_hits`）；路径字段晚到时由 `enrich_scan_middleware_snapshots` 异步补齐 snapshot |

**存储**：PostgreSQL（ORM）；**Neo4j / FalkorDB**（关系图谱，驱动实现 `graph/{neo4j,falkordb}.py`，运行期由 `graph/drivers/graph_client.py:46-52` 按环境变量 `FALKORDB_HOST` 动态二选一——设置则用 FalkorDB，否则回落 Neo4j，并非两者并存【已实现/已存在】）；Neo4j 搜索/过滤路径已参数化（`graph/neo4j.py:10,301`，引入 `FORMAT_TYPE_PARAMS + ParameterCollector`，`format_search_params/format_final_params` 返回 `(params_str, query_params)` 元组并以 `session.run(**query_params)` 执行，权限过滤条件同步参数化，该路径的 Cypher 注入风险已消除【已实现/已存在】；但写入与按 id 取详情等路径仍为 f-string 拼接、未参数化——`create_entity` `CREATE (n:{label} {properties_str})`（`:197`）、`MATCH (n) WHERE id(n) = {id}`（`:408`），属局部加固而非全面消除【已实现/待确认风险】）；MinIO（配置文件，`cmdb-config-file` bucket）；VictoriaMetrics（K8s 指标查询，`collection/query_vm.py`）。

**内置模型字段（rack / server_room）新增布局属性**【已实现/已存在】：`support-files/model_config.xlsx` 新增以下字段供机房俯视图与机柜正视 U 图使用，消费方为 `services/rack_room.py`（`get_rack_layout`:274-298 读取机柜 `u_count` 与设备 `rack_u_start`/`u_size`；`get_room_layout`:301-345 读取机柜位置、容量与柜内设备 U 位并组装网格数据）：
| 字段 | 所属模型 | 说明 |
|------|----------|------|
| `row` | rack | 机柜在机房网格中的行坐标（1-based） |
| `col` | rack | 机柜在机房网格中的列坐标（1-based） |
| `u_count` | rack | 机柜总 U 数 |
| `rack_u_start` | 服务器等设备 | 设备在机柜中的起始 U 位 |
| `u_size` | 服务器等设备 | 设备占用 U 数 |

**机房机柜布局读取组件**（`services/rack_room.py`）【已实现/已存在】：负责组装机房网格、机柜 U 图、冲突与空闲容量，不直接写入实例数据。核心函数：
- `build_room_layout(racks)` — 将机柜列表组装为俯视平面图，计算 `col_letter`/`usage`，标记同格冲突，未定位机柜单独成列不丢弃（`:57-95`）。
- `build_rack_layout(u_count, devices)` — 将设备列表组装为正视 U 图，检测越界与 U 段重叠，计算空闲 U 统计（`:98-122`）。
- `free_u_stats(u_count, ranges)` — 计算总空闲 U 与最大连续空闲段（`:125-142`）。
- `get_room_layout(server_room_id, ...)` — 取数入口：通过 `InstanceManage.instance_association_instance_list` 取机房下关联机柜，按 `_has_topology_view_permission` 过滤，组装利用率（`:301-345`）。
- `get_rack_layout(rack_id, ...)` — 取数入口：取机柜实体及其 contains 设备，按权限过滤，组装 U 图（`:274-298`）。

**机房机柜布局编辑组件**（`services/rack_room_edit.py`）【已实现】：负责将新建或既有机柜/设备放置到指定机房网格或机柜 U 位，校验格位、U 位、模型与归属冲突；移出布局时解除当前容器关联并清空定位属性，保留实例本身。视图层负责容器与目标实例的权限校验及动作分发（`views/instance.py:1628-1750`）。产品规则见 [[legacy-prd-cmdb-资产.md#3.6.1 资产详情 · IP 地址视图与物理布局]]；交付范围见 [[legacy-fuctionlist-01-cmdb配置管理-功能清单.md#4. 资产检索与视图]]。

> 证据来源：server/apps/cmdb/services/rack_room.py:57-345，server/apps/cmdb/services/rack_room_edit.py:303-441，server/apps/cmdb/views/instance.py:1628-1750　|　同步基线：b98b782a7　|　【已实现】

**IPAM 服务**【已实现/已存在】：围绕内置 `subnet` / `ip` 模型提供子网合法性、视图、发现和对账能力。
- `services/ipam_subnet.py`：`validate_subnet_no_overlap` 在创建/更新 `subnet` 实例时校验网段重叠；入口挂在 `services/instance.py:553-555` 与 `services/instance.py:630-636`。
- `services/ipam_view.py`：`build_ipam_view` 汇总单个子网容量、利用率、IP 状态计数与落库 IP 列表（`:7-45`）。
- `services/ipam_discovery.py`：子网发现任务从采集任务 `instances` 字段读取 `subnet_ids` / `scan_method` / `ports`，下发给 Stargazer，并通过回调结果创建/更新 `ip` 实例、标记离线、回写子网利用率（`:16-218`）。
- `services/ipam_reconcile.py`：`run_reconciliation` 从 `IPAMReconcileSource` 读取参与对账的 CI 模型与 IP 字段，匹配子网，创建/更新 `ip` 实例、保护手工记录、识别冲突并回写子网利用率（`:37-228`）。
- `utils/ipam_cidr.py`：承载 CIDR 解析、容量计算、重叠判断与 IP 命中子网等纯逻辑能力。
- `services/ipam_edit.py`：负责 IP 视图中的手工登记动作判定、子网边界校验、实例写入与子网-IP 关联；创建后关联失败会回滚新建 IP，删除或创建后尝试回写子网利用率。产品规则见 [[legacy-prd-cmdb-资产.md#3.6.1 资产详情 · IP 地址视图与物理布局]]，交付范围见 [[legacy-fuctionlist-01-cmdb配置管理-功能清单.md#3. 资产详情]]。

> 证据来源：server/apps/cmdb/services/ipam_edit.py:81-88，server/apps/cmdb/services/ipam_edit.py:104-121，server/apps/cmdb/services/ipam_edit.py:169-245，server/apps/cmdb/views/instance.py:1452-1540　|　同步基线：b98b782a7　|　【已实现】

## 3. 接口【已实现/已存在】
`urls.py` 路由组：`classification`/`model`/`instance`/`change_record`/`collect`/`scan`/`config_file_versions`/`oid`/`port_fingerprint`/`field_groups`/`user_configs`/`public_enum_libraries`/`subscription`/`node_mgmt_sync`/`collect_tool`/`k8s_setup`；开放端点 `open_api/k8s_setup` 与 `api/open/*`（分类/模型/属性/关联/实例的开放 CRUD）；企业特性 `custom_reporting/{tasks,ingest}`（CE 为扩展门面，实现在企业包）。

> 证据来源：server/apps/cmdb/urls.py:27,41-87，server/apps/cmdb/models/scan_model.py:10-22,39　|　同步基线：61bace9f　|　【已实现】

**instance 路由组新增拓扑 / 布局 / IPAM 端点**【已实现/已存在】（`views/instance.py:993-1133`）：
| 端点 | 方法 | 说明 |
|------|------|------|
| `GET instance/ipam_view/<inst_id>` | `InstanceViewSet.ipam_view` | 子网 IP 视图：返回容量、利用率、状态计数与落库 IP 列表 |
| `GET instance/room_layout/<model_id>/<inst_id>` | `InstanceViewSet.room_layout` | 机房俯视平面图：返回该机房下机柜的 row/col/类型/U 占用率供前端布局渲染 |
| `GET instance/rack_layout/<model_id>/<inst_id>` | `InstanceViewSet.rack_layout` | 机柜正视 U 图：返回机柜总 U 数及其 contains 设备的 U 位排布 |
| `POST instance/ipam_reconcile` | `InstanceViewSet.ipam_reconcile` | 手动触发一次 IPAM 与 CMDB 自动对账，内部调用 `services/ipam_reconcile.run_reconciliation` |
| 3D 机房大屏场景取数（**非 ViewSet REST 数据源**）【已实现/已存在】：运营分析 3D 机房是 Screen-only 自取数场景组件，经 `scene_widgets/room3d` 包装 CMDB NATS `get_room_list` / `get_room3d_layout`（`nats/nats.py`）。`get_room3d_layout` 不注册为出图数据源；`get_room_list` 注册为只出选项的内置数据源「CMDB 机房列表（选项）」 |

**instance / collect 路由组增量端点**【已实现/已存在】：
| 端点 | 方法 | 说明 |
|------|------|------|
| `GET collect/network_config_file_supported_brands` | `CollectModelViewSet.network_config_file_supported_brands` | 返回网络设备配置文件采集支持的品牌选项，供任务配置页动态展示 |
| `GET instance/application_resource_apps/<model_id>/<inst_id>` | `InstanceViewSet.application_resource_apps` | 仅对 `system` 模型返回应用清单入口 |
| `GET instance/application_resource_topology/<model_id>/<inst_id>` | `InstanceViewSet.application_resource_topology` | 返回应用资源拓扑图，支持 `depth` 查询参数 |
| `GET instance/application_resource_resources/<model_id>/<inst_id>` | `InstanceViewSet.application_resource_resources` | 返回应用拓扑节点的资源汇总数据 |
| `POST instance/application_resource_instances/<model_id>/<inst_id>` | `InstanceViewSet.application_resource_instances` | 按选中节点返回分组后的资源实例明细 |
| `POST instance/application_resource_export/<model_id>/<inst_id>` | `InstanceViewSet.application_resource_export` | 导出当前选中节点对应的资源实例 Excel |
| `GET instance/ipam_view/<inst_id>` | `InstanceViewSet.ipam_view` | 返回子网视角的 IP 容量、利用率与地址列表 |

对应 PRD：[[legacy-prd-cmdb-自动发现.md#3.1 采集对象树与插件]]、[[legacy-prd-cmdb-资产.md#3.8 资产详情 · 应用资源总览]]；对应功能清单：[[legacy-fuctionlist-01-cmdb配置管理-功能清单.md#3. 资产详情]]
> 证据来源：server/apps/cmdb/views/collect.py:66-68，server/apps/cmdb/views/instance.py:999-1150　|　同步基线：83091efe　|　【已实现】

## 4. 依赖与通信【已实现/已存在】
- 依赖 `apps.core`（logger/异常/加密/模板沙箱）。
- NATS：`nats/nats.py` 注册 26 个 `@nats_client.register` handler（取数前按角色/团队构建实例分组权限过滤），对外提供五类能力【已实现/已存在】：
  - **实例/模型取数**：`get_cmdb_module_data`(:264)、`get_cmdb_module_list`(:303)、`search_instances`(:354)、`search_instances_batch`(:368)、`model_inst_count`(:1147)。`search_instances` 与 `search_instances_batch` 在组织过滤后按节点管理云区域列表补查询期字段 `cloud_display` / `cloud_id_display`；存储值 `cloud` / `cloud_id` 仍是区域 ID。契约见 `specs/changes/alert-cmdb-cloud-display/spec.md`。
  - **实例 CRUD / 显示字段**：`update_instance`(:396)、`sync_display_fields`(:736)。
  - **采集结果回传（Stargazer→CMDB）**：`receive_config_file_result`(:696，配置文件落库为 ConfigFileVersion)、`receive_collect_credential_result`(:711，凭据探测命中)。**注：原 `receive_ip_discovery_result` handler 已下线，IP 发现结果回写由服务层 `services/ipam_discovery.py:205` `apply_discovery_result`（落库 `ip` 台账并更新在线/离线状态）与 `:299` `apply_ip_discovery_vm_rows`（回写 VictoriaMetrics 离线 IP 行）协同完成。**
  - **运营分析统计取数**：`get_cmdb_statistics`(:758)、`get_change_trend`(:887)、`get_instance_group_by`(:960)、`get_model_inst_statistics`(:1024)、`get_cmdb_model_instance_top`(:1075)、`get_cmdb_collect_statistics`(:1120)。
  - **机房 3D 布局取数**【已实现/已存在】：`get_room3d_layout` 返回机房的 row/col 网格、U 占用与设备摘要；payload 中 `rack_type`（`datacenter_type` 枚举 id）解析为可读名称 `rack_type_name`（无值时不带该字段），`rack_state`（`datacenter_state` 枚举 id）解析为可读名称 `rack_state_name`（无值时不带该字段）；已上架设备附加告警摘要字段 `monitor_bound` / `alarm_unavailable` / `active_alarm_count` / `highest_severity`（经 Monitor `query_active_alert_summaries_by_monitor_ids`，不下发 `monitor_id`；告警失败软降级）。`rack_id`/`rack_name` 取自 `item['rack_id']` / `item['rack_name']`（`instance_name` 缺失时 fallback 到 `rack_id`）。
  - **实例/模型/关联通用查询与 CRUD（对外 RPC 供数与维护）**【已实现/已存在】（`nats/nats.py:453-679`，供跨模块经 RPC 调用）：
    | handler | 行号 | 说明 |
    |---------|------|------|
    | `create_instance` | :453 | 创建实例，支持 model_id + instance_info + operator + allowed_org_ids |
    | `delete_instance` | :482 | 删除实例，支持 inst_ids 批量 / inst_id 单个 / model_id+inst_name 定位 |
    | `list_instances` | :522 | 分页查询单模型实例列表，支持过滤条件与 format 转换 |
    | `search_model_attrs` | :562 | 查询模型属性定义列表 |
    | `search_models` | :576 | 查询模型列表，可按 classification_id 过滤 |
    | `search_classifications` | :596 | 查询模型分类列表 |
    | `search_model_associations` | :610 | 查询模型关联定义（源/目标维度） |
    | `search_instance_associations` | :624 | 查询实例关联列表（按 model_asst_id 分组） |
    | `create_instance_association` | :643 | 创建实例关联（写，需 src_inst_id/dst_inst_id/model_asst_id） |
    | `delete_instance_association` | :675 | 删除实例关联（写，需 asso_id） |
- **RPC 客户端**（`apps/rpc/cmdb.py:44-94`）：为上述第五类 NATS handler 中的 8 个新增 RPC 包装方法供跨模块调用：`list_instances`、`search_model_attrs`、`search_models`、`search_classifications`、`search_model_associations`、`search_instance_associations`、`create_instance_association`、`delete_instance_association`；`search_instances`/`search_instances_batch` 为原有包装方法。注意：第五类 NATS handler 中的 `create_instance`、`delete_instance` 暂无对应 RPC 包装方法，仅可经 NATS 主题直接调用【已实现/已存在】。
- Celery：`tasks/celery_tasks.py` 注册 14 个 `@shared_task`，详见 §5。

**主机跨模块联动**【已实现】：CMDB、监控与节点管理以包含三方关联标识的联动信封进行双向接入。CMDB 接收端优先按节点标识更新，未命中时才认领或新建，并拒绝在存量认领时用另一节点标识覆盖既有关联；监控接收端分别按节点和 CMDB 标识匹配，两类标识命中不同实例时返回冲突。CMDB 主机创建后以尽力而为方式通知节点管理和监控并回填已建立的关联；其它已纳入监控关联名单的模型（网络设备、库、中间件、Docker 等）创建时同样无凭据探测监控，命中则回填 `monitor_id`，未命中或冲突则跳过且不阻断创建、不向用户报错。用户亦可在具备资产编辑权限时显式将单个资产推送至监控。资产列表可对勾选实例批量走同一无凭据推送（已关联跳过、整批不回滚、上限 100）；详情可按监控实例名手绑 / 解绑，占用则拒绝并提示占用方，不删监控资产、不动 `node_id`。CMDB 主机删除或监控实例删除时，CMDB 侧仅清理相应关联标识；节点退役时，CMDB 侧解除关联，监控侧不软删关联主机：只清 `node_id`，采集配置标 `executor_node_removed`（停采待处理）。携带来源链路的回传被抑制，避免循环通知。相关模块：[[legacy-ard-modules-monitor.md#5. 数据流【已实现/已存在】]]、[[legacy-ard-modules-node-mgmt.md#4. 通信机制【已实现/已存在】]]。

> 证据来源：server/apps/cmdb/services/module_ingest.py:254-400，server/apps/cmdb/services/module_ingest.py:403-494，server/apps/cmdb/services/module_push.py:82-152，server/apps/cmdb/services/module_push.py:349-437，server/apps/cmdb/views/instance.py:335-369　|　同步基线：d2769559　|　【已实现】

## 5. 核心数据流 / 任务

### 实例身份与运行期迁移【已实现】
`inst_uuid` 是 CMDB 实例对外及跨 app 传递的规范身份：创建时由服务端生成且不可由常规更新修改；关联边持久化两端 UUID。图内部数字 `_id` 仅在过渡期作为查询别名与内部桥接句柄，不再作为跨模块契约。运行期任务在未完成时幂等清洗 CMDB 图与 PostgreSQL 活动引用、运营分析引用，以及监控 `MonitorInstance.cmdb_id` 和节点管理 `Node.cmdb_id` 中的历史数字引用；任务调用 `migrate_cmdb_instance_uuid_refs` 与 `migrate_oa_cmdb_instance_uuid_refs` 执行 apply 后 verify，并以分阶段完成判定和分布式锁避免重复执行。`batch_init` 在未完成时注册周期任务并异步投递一次，不同步执行清洗；未完成或失败时留待下轮重试。verify 通过并写下 `uuid_runtime_done` 后停用周期任务，之后的启动不再投递。只完成各 stage、verify 尚未通过时周期任务保持启用。出现未完成阶段时删掉旧的 `uuid_runtime_done`，避免新阶段 apply 成功后被旧标记停用。采集快照在写入时补 UUID，查图失败不落库。不阻断启动。产品侧不暴露迁移过程；相关产品能力见 [[legacy-prd-cmdb-资产.md#3.12 跨模块主机联动]]。

> 证据来源：server/apps/cmdb/services/instance_identity.py:11-15，server/apps/cmdb/services/instance_identity.py:55-66，server/apps/cmdb/services/instance_identity.py:123-137，server/apps/cmdb/services/instance.py:813-821，server/apps/cmdb/services/instance.py:1093-1094，server/apps/cmdb/services/instance.py:1813-1821，server/apps/cmdb/services/instance.py:1947-1955，server/apps/cmdb/management/commands/migrate_cmdb_instance_uuid_refs.py:145-173，server/apps/cmdb/management/commands/migrate_cmdb_instance_uuid_refs.py:958-980，server/apps/cmdb/services/uuid_migration_runtime.py:63-84，server/apps/cmdb/tasks/uuid_migration.py:66-103，server/apps/core/management/commands/batch_init.py:209-221，server/apps/cmdb/services/collect_snapshot_uuid.py:10-38，server/apps/cmdb/collection/collect_plugin/network.py:517-528　|　同步基线：b98b782a7　|　【已实现】

### 任务（Celery）【已实现/已存在】
`tasks/celery_tasks.py` 注册 14 个 `@shared_task`：
| 任务 | 行号 | 作用 |
|------|------|------|
| `sync_collect_task` | :38 | 执行非配置文件单次采集并更新状态；配置文件任务由 Telegraf 周期触发并在此早返 |
| `sync_periodic_update_task_status` | :202 | 周期巡检并更新采集任务状态 |
| `sync_collect_credential_results_task` | :232 | 同步凭据探测结果 |
| `sync_cmdb_display_fields_task` | :242 | 同步实例展示字段配置 |
| `execute_collect_tool_debug_task` | :287 | 采集工具调试执行 |
| `sync_public_enum_library_snapshots_task` | :305 | 同步共享枚举库快照 |
| `check_subscription_rules` | :313 | 巡检变更订阅规则 |
| `send_subscription_notifications` | :318 | 发送订阅通知 |
| `daily_data_cleanup_task` | :325 | 每日数据清理 |
| `reconcile_instance_auto_association_task` | :333 | 单实例自动关联对账 |
| `full_sync_auto_association_rule_task` | :341 | 自动关联规则全量同步 |
| `sync_node_mgmt_hosts` | :349 | 同步节点管理主机 |
| `collect_node_mgmt_hosts` | :361 | 采集节点管理主机 |
| `reconcile_ipam_task` | :372 | 周期执行 IPAM 与 CMDB 自动对账，调用 `services/ipam_reconcile.run_reconciliation` |

### 主机联动与节点管理同步【已实现】
主机资产联动为事件推送：节点管理或监控可将主机状态和关联标识写入 CMDB，CMDB 创建主机后会通知两端并回填其建立的关联；显式推送仅面向监控。联动路径保留组织范围和操作人上下文，且以来源链路抑制回声。节点管理拉同步默认打开，与节点→CMDB 推送共用 `node_id` → ip+cloud 认实体，禁止双建。联动新建主机时实例名默认为 `{ip}[{云区域}]`；更新时若 IP 与云区域未变则保留用户自定义实例名，任一变化则刷新为新的 `{ip}[{云区域}]`。该规则同时作用于 CMDB 接收节点管理/监控的 ingest 入口与节点管理拉同步。监控侧规范主键占用时回收同对象行，认领或新建后把 `monitor_id` 写回 CMDB，避免「监控空壳有外联、CMDB 无监控 ID」的单向指针。节点删除或拉同步发现 sidecar 节点已从源侧消失时，只清 host 上的 `node_id`，不删实例。`node_id`/`monitor_id` 对用户不可编辑；内部 `skip_permission_check` 写路径必须仍能写入或清空这两个系统联动字段。产品行为见 [[legacy-prd-cmdb-资产.md#3.12 跨模块主机联动]] 与 `specs/changes/cmdb-node-mgmt-sync-shared-identity/spec.md`。

> 证据来源：server/apps/cmdb/services/module_push.py:43-79，server/apps/cmdb/services/module_push.py:82-152，server/apps/cmdb/services/host_sync_identity.py，server/apps/cmdb/services/node_mgmt_sync_service.py　|　【已实现】

### 管理命令【已实现/已存在】
- `management/commands/model_init.py:7`：初始化 CMDB 模型种子。
- `management/commands/init_oid.py:11`：初始化 SNMP OID 映射。
- `management/commands/init_field_groups.py:15`：初始化字段分组。
- `management/commands/init_display_fields.py:24`：初始化 `_display` 字段与相关展示配置。

### 采集插件【已实现/已存在】
采集能力分两层：`collection/collect_plugin/` 下的采集映射实现（Python 文件），与 `constants/constants.py` 中面向 UI 的插件目录（`COLLECTION_METRICS` 分组，含 Beta 标记，部分条目由 Stargazer 以 JOB/PROTOCOL 驱动，无独立映射文件）。

- **协议 / 网络**：SNMP/SSH、网络拓扑（LLDP/CDP/FDB/ARP）（`network.py`、`topology/`、`protocol.py`）。
- **云平台**（constants.py 云平台分组）：阿里云、腾讯云（`qcloud.py`，id=`qcloud`，目录中仅此一项，不存在独立 Tencent 插件）、华为云、火山引擎（`volcengine.py`，账号 `volcengine_account`，子模型 ECS、EIP、传统型 CLB、MySQL、PostgreSQL、TOS）、ManageOne、OpenStack、SmartX、FusionInsight（`aliyun.py`/`qcloud.py`/`hwcloud.py`/`volcengine.py`/`manageone.py`/`openstack.py`/`smartx.py`/`fusioninsight.py`）。
- **容器 / 虚拟化**（constants.py:318-359）：K8s、Docker（`k8s.py`）；VMware vCenter（`vmware.py`）。目录中无 Hyper-V 条目，亦无 hyperv 插件文件。
- **存储设备**（constants.py:472-485，近期新增 git 640548eab）：华为存储 OceanStor（`oceanstor.py`），对象树 `storage_device→storage`，采集存储设备/存储池/磁盘/卷（LUN），主对象 `storage`，子对象 `storage_pool/storage_disk/storage_volume`，复用云家族机制（`oceanstor.py:17-19`）。
- **数据库**（constants.py:376-471）：MySQL、InfluxDB、PostgreSQL、MSSQL、Redis、MongoDB、Elasticsearch、HBase、TiDB（实现集中于 `databases.py`）。目录与映射中均无 Oracle 条目。
- **中间件**（constants.py:611-855）：Nginx、MinIO、Zookeeper、Kafka、Tomcat、Jetty、WebLogic、KeepAlive、Spark（id=`spark`，constants.py:846）等共 20+ 项，多为 JOB 驱动。目录中无 Hadoop 条目；大数据相关现仅 Spark（中间件分组）与 FusionInsight（云平台分组）。
- **配置文件采集**（task_type=`config_file`，constants.py:578）：由 Stargazer 采集后经 NATS `receive_config_file_result`(nats.py:680) 回传，落库为 `ConfigFileVersion`，内容存 MinIO。正文发布和删除补偿每 15 分钟一次（`config.py:31-34`）。`tmp/config-file/` 下超过 24 小时且没有版本引用的对象每天 03:40 按对象键续扫，单次最多删 1000 个；列出或删除失败停在失败键之前（`config.py:35-38`，`services/config_file_content_lifecycle.py:243-302`）。
- **网络设备配置文件采集**【已实现/已存在】：对象树新增 `network_config_file`，节点参数封装登录账号、口令、特权口令、命令列表与配置名称，回调仍走 `receive_config_file_result`，因此复用既有配置文件版本存储与详情查看链路（`constants/constants.py:377-387`、`node_configs/network_config_file.py:5-63`）。
- **IP 地址管理发现回写**【已实现/已存在】：对象树新增 `ip_discovery`；服务层从任务的 `instances/params` 合并读取 `subnet_ids`、`scan_method`、`ports`，再把 VictoriaMetrics 中的 `ip_info` 行按子网回写为在线 / 离线地址，同时重算子网利用率；手工维护地址不被覆盖（`constants/constants.py:391-403`、`services/ipam_discovery.py:8-175`）。
- **IP 发现采集**（task_type=`ip` 且 `input_method=CollectInputMethod.SUBNET`）：`sync_collect_task` 在 `tasks/celery_tasks.py:72-74` 派发子网扫描任务，由 Stargazer 执行；结果经 Stargazer 回传后由 `services/ipam_discovery.py`（`apply_discovery_result` 在 `:205` 创建/更新在线 IP、标记离线并回写子网利用率；`apply_ip_discovery_vm_rows` 在 `:299` 处理 VictoriaMetrics 离线行）落库。**注：原 NATS `receive_ip_discovery_result` handler 与 `services.ipam_discovery.maybe_dispatch_ip_discovery` 函数在本轮已下线（被 `tests/test_ipam_discovery_task.py:64` 显式断言不存在），功能改由服务层直连 Stargazer 回调完成。**

对应 PRD：[[legacy-prd-cmdb-自动发现.md#3.2 采集任务]]；对应功能清单：[[legacy-fuctionlist-01-cmdb配置管理-功能清单.md#5. 自动发现（采集）]]

## 6. 风险 / 待确认
- 双图库后端按 `FALKORDB_HOST` 环境变量在运行期单选（`graph/drivers/graph_client.py:46-52`），非并存；切换条件已明确【已实现/已存在】。
- Neo4j 搜索/过滤/权限取数路径已参数化（`graph/neo4j.py:10,301`），该路径 Cypher 注入风险已消除；但 `create_entity`（`:197` `CREATE (n:{label} {properties_str})`）、按 id 取详情（`:408` `WHERE id(n) = {id}`）等写入/查询路径仍为 f-string 拼接，参数化尚未覆盖全部查询，存量注入面仍需收口【已实现/待确认风险】。
- 凭据加密密钥管理与轮转策略【待确认】。

## 2026-07-01 Code-ARD 校准
- `[cmdb#20260701-001]` IPAM 视图、发现与自动对账能力已收录到职责、模型、接口、数据流与证据来源。
- `[cmdb#20260701-002]` NATS handler 数量与 Celery 任务清单按 IPAM 入口新增后的当前位置更新。
- `[cmdb#20260701-005]` 补录模型初始化、OID 初始化、字段分组初始化、`_display` 字段初始化等管理命令入口。

## 2026-07-09 Code-ARD 校准
- `[cmdb#20260709-001]` NATS `get_room3d_layout` payload 增 `rack_type_name` 字段：依据 `rack` 模型 `datacenter_type` 枚举属性将 id 解析为可读名称（计算/网络/存储/安全/其他/未分类），无值时不带该字段。消费方为运营分析 3D 大屏 `web/src/app/ops-analysis/components/widgets/room3D/`。后续于 `20260921-001` 改为场景接口包装，不再注册用户可选数据源。
- `[cmdb#20260709-002]` `get_room3d_layout` 中 `rack_id`/`rack_name` 来源统一为 `item['rack_id']` / `item['rack_name']`（`instance_name` 缺失时 fallback 到 `rack_id`），并配套新增 `test_get_room3d_layout_falls_back_to_rack_id_when_name_missing`、`test_get_room3d_layout_returns_rack_type_name_from_cmdb_enum` 两个测试。
- `[cmdb#20260709-003]` 双向校验修订：`InstanceViewSet.room3d_layout` REST 端点**不存在**（3D 数据走内置数据源 rest_api，不在 ViewSet 路由表内）；NATS `receive_ip_discovery_result` handler 与 `services.ipam_discovery.maybe_dispatch_ip_discovery` 函数**已下线**（功能下沉到 `services/ipam_discovery.py:205,299` 服务层直连 Stargazer 回调）。spec 删除相关端点行，证据行按代码当前位置刷新。

## 2026-09-04 Code-ARD 校准
- `[cmdb#20260904-001]` `get_room3d_layout` 已上架设备附加监控告警摘要（`monitor_bound` / `alarm_unavailable` / `active_alarm_count` / `highest_severity`）；经 Monitor `query_active_alert_summaries_by_monitor_ids` 聚合，不下发 `monitor_id`；告警失败软降级。契约见 `specs/changes/ops-analysis-room3d-device-alarms/spec.md`。

## 2026-09-07 网络状态拓扑闭集 NATS

- `[cmdb#20260907-001]` 新增 NATS `network_topology_among_uuids`：入参 `inst_uuids` + `user_info`，按模型构建 permission_map，调用 `InstanceManage.network_topology_among_uuids`。无权 / 非网络设备 / 非法 UUID / 超上限 / 闭集不完整一律 `{result: False, data: {nodes:[], links:[]}}`，不返回空成功图。RPC 包装：`apps.rpc.cmdb.CMDB.network_topology_among_uuids`。消费方为运营分析网络状态拓扑场景。
- `[cmdb#20261019-001]` 视图页网络拓扑多选走 HTTP `POST /cmdb/api/instance/network_topo/among/`，复用 `InstanceManage.network_topology_among_uuids`。节点等于勾选设备，边只保留两端都在名单内；超过 `NETWORK_TOPO_NODE_LIMIT`（100）或闭集不合法返回 400，任一设备无查看权限则整次拒绝。实例详情仍走 `network_topo/{model}/{uuid}` 单中心跳数展开。

## 2026-11-09 事故影响拓扑

- `[cmdb#20261109-001]` 新增 NATS `incident_impact_topology`：入参种子 UUID 与 `user_info`。基础图只批量查询 `run` / `connect`，按应用拓扑层级决定上一跳；至少两个种子共用的上一跳作为桥接返回。超过 200 个去重种子不查图。看不见的实例不返回名称。查询失败返回 `{result: False}`，不把图库异常正文带回。RPC：`CMDB.incident_impact_topology`。消费方为告警事故详情。契约见 `specs/changes/incident-impact-topology/spec.md`。
- `[cmdb#20261117-001]` 同一个 NATS 方法追加一层候选和应用归属。种子模型在 `model_association` 里的全部关系都参与，模型可以是源或目标，只展开直接相连的实例，含基础设施。候选最多 300。`ci_context` 在 CMDB 进程内按调用者组织点查，返回应用、系统和成员 UUID；组织为空则不返回应用层。模型关系目录失败时整次查询失败，不退回成只查 `run` / `connect`。上下文失败时基础图仍返回，`context_status=unavailable`。不新增第二个 RPC。契约见 `specs/changes/incident-impact-topology-related-alerts/design.md`。

## 2026-09-21 Code-ARD 校准
- `[cmdb#20261012-001]` NATS `get_room_list` 重新作为运营分析内置选项源「CMDB 机房列表（选项）」暴露，`valueField=inst_uuid`、`labelField=inst_name`。`get_room3d_layout` 仍不作为用户可选出图数据源。NATS handler 本身不变。
- `[cmdb#20260921-002]` `get_room3d_layout` payload 增 `rack_state` / `rack_state_name`：依据 `rack` 模型 `datacenter_state` 枚举属性将 id 解析为可读名称（启用/停用），无值时不带 `rack_state_name`。消费方为运营分析 3D 机房机柜顶显示。
- `[cmdb#20260921-001]` 运营分析 3D 机房改为 Screen-only 自取数场景组件，经 `scene_widgets/room3d` 包装 NATS `get_room_list` / `get_room3d_layout`；用户侧内置数据源「CMDB 3D机房布局」「CMDB 机房列表」下架。NATS handler 本身不变。

## 7. 证据来源
`server/apps/cmdb/{urls.py,models/*,models/ipam_models.py:7,graph/*,graph/neo4j.py,graph/drivers/graph_client.py,collection/*,collection/collect_plugin/oceanstor.py,constants/constants.py,tasks/celery_tasks.py:72-74,397,408,nats/nats.py:696,711,942-949,952-1050,services/rack_room.py,services/ipam_*.py,services/ipam_discovery.py:205,299,services/ipam_reconcile.py,utils/ipam_cidr.py,node_configs/network_config_file.py:5-63,views/collect.py:66-68,views/instance.py:1145,1190,1212,1282,management/commands/{model_init.py:7,init_oid.py:11,init_field_groups.py:15,init_display_fields.py:24},support-files/model_config.xlsx}`、`server/apps/operation_analysis/services/room3d.py`（包装 CMDB NATS `get_room_list` / `get_room3d_layout`）；`server/apps/rpc/cmdb.py`。
