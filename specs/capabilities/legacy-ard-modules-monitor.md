# 模块 ARD：Monitor（监控告警策略）

> Migrated from `spec/ARD/modules/monitor.md` as legacy capability evidence.

> 路径 `server/apps/monitor` ｜ API 前缀 `api/v1/monitor/`

## 1. 职责【已实现/已存在】
管理监控对象/实例、指标定义、插件化采集配置与告警策略；基于 VictoriaMetrics 周期扫描评估阈值，维护告警生命周期。

## 2. 数据模型与存储【已实现/已存在】
| 模型 | 文件 | 说明 |
|------|------|------|
| MonitorObjectType / MonitorObject / MonitorInstance | `models/monitor_object.py` | 监控对象类型/定义/目标实例（实例含 `fallback_sampling_rate` 兜底采样率、`enabled_protocols` Flow 协议） |
| MonitorInstanceOrganization / MonitorObjectOrganizationRule | `models/monitor_object.py:70,80` | 实例-组织关联表（权限隔离载体）、对象分组规则 |
| MetricGroup / Metric | `models/monitor_metrics.py` | 指标分组与定义（PromQL、单位、维度） |
| MonitorPlugin / MonitorPluginConfigTemplate / MonitorPluginUITemplate | `models/plugin.py:8,26,39` | 采集插件（telegraf）、配置模板、UI 模板 |
| MonitorPolicy / PolicyTemplate / PolicyOrganization | `models/monitor_policy.py:21,10,72` | 告警策略、模板、策略-组织关联表（权限隔离载体） |
| MonitorAlert / MonitorEvent | `models/monitor_policy.py` | 告警聚合（含生成时组织快照 `organizations`）/ 事件 / 原始数据 / 生命周期快照 |
| PolicyInstanceBaseline / CollectConfig | `models/*.py` | 无数据基线、采集配置。`CollectConfig` 另有仓库绑定字段，见下 |
| MonitorCondition / MonitorConditionOrganization | `models/monitor_condition.py:7,21` | 可复用监控条件、条件-组织关联表（权限隔离载体） |
| CollectDetectTask | `models/collect_detect.py` | 接入前采集探测任务（状态、阶段、结果、错误信息） |
| Setting | `models/setting.py:7` | 监控全局设置（`name` + `value` JSONField 键值对） |

**存储**：PostgreSQL（ORM；活跃告警快照点在 `MonitorAlertSnapshotPoint`）；VictoriaMetrics（指标查询，`utils/victoriametrics_api.py`）；MinIO（已归档告警快照与事件原始数据等，`monitor-alert-raw-data`，S3JSONField）。

采集配置仓库绑定【已实现】：`CollectConfig` 增加 `vault_credential_id`（默认空串，有索引；非空表示选用凭据仓库，空表示手填）、`vault_variant`、`vault_actor_context`（只存绑定人 `username` / `domain` / `current_team`）、`vault_credential_name`、`vault_applied_version`（默认 0，表示尚未成功下发；与从 1 起的 `secret_version` 不相等时要解析，0 不是哨兵）、`vault_sync_error`、`vault_synced_at`。不另存来源列或类型列。口令不写入这些字段。手填行保持空绑定。

## 3. 接口【已实现/已存在】
各为独立 ViewSet 路由：`monitor_object`、`monitor_object_type`、`metrics_group`、`metrics`、`metrics_instance`、`organization_rule`、`monitor_instance`、`monitor_policy`、`monitor_plugin`、`monitor_alert`、`monitor_event`、`manual_collect`、`collect_detect`、`unit`、`monitor_condition`、`system_mgmt`、`node_mgmt`；开放端点 `open_api/infra`；另有 `api/k3s_onboarding` 与 `open_api/k3s_onboarding`（轻量集群接入）。
- `collect_detect`【已实现/已存在】：用于接入前采集探测任务的创建与结果查询。创建前会校验当前用户对监控对象与节点实例的访问权限；结果查询只允许创建人于所属组织范围内读取。`POST /api/v1/monitor/api/collect_detect/` 创建异步探测任务并返回 `task_id/status`，`GET /api/v1/monitor/api/collect_detect/{id}/` 返回任务状态、阶段、结果与错误信息（`views/collect_detect.py:15-86`）。
- 告警策略与监控条件对象级权限围栏【已实现/已存在】：`MonitorPolicyViewSet` 与 `MonitorConditionViewSet` 统一在 ViewSet 层对读/写/删按操作类型分流：list/retrieve 仅按 `View` 权限返回 actor 范围内的数据；create/update/partial_update/destroy 收紧到 `Operate` 权限；写操作前对 `organizations` 字段做授权校验（`_ensure_target_organizations`），越权即拒绝；批量模板创建 `bulk_create_from_templates`（`views/monitor_policy.py:528-580`）提前对所有 `asset_ids` 做授权预校验（`get_bulk_policy_asset_permission_error` 在 `:576-609`），越权整体回滚并返回 401，避免进入错误日志中间件。destroy（`:285-295`）先 `get_object()` 校验可操作性，再清基线/关告警/删定时任务/删策略组织/删策略。底层复用 `InstanceConfigService._get_actor_scope_groups` / `_get_authorized_monitor_instances`（`views/monitor_policy.py:38-69` helpers + `:92-153` ViewSet 内部方法；`views/monitor_condition.py:23-54,63-112,140-176` 对应镜像）。

- Celery 任务与调度【已实现/已存在】：
  - `tasks/grouping_rule.py:sync_instance_and_group`（同步实例分组，查 VM）—— 由 beat 每 10 分钟触发（`config.py:8-11`）。
  - `tasks/monitor_policy.py:retry_alert_center_lifecycle_notify_task`（告警中心生命周期通知重试，`monitor_policy.py:100`）—— 由 beat 每 5 分钟触发（`config.py:12-15`）。
  - `tasks/monitor_policy.py:scan_policy_task`（策略扫描评估）—— 不在静态 `config.py` 中，而是按每条策略的 `schedule`（sec/min/hour/day）动态注册为 django-celery-beat 的 `PeriodicTask`（任务名 `scan_policy_task_{policy_id}`）。`sec` 用 `IntervalSchedule`（10–59 秒），分钟、小时、天仍用 `format_crontab` 生成的 crontab；一条任务只填一种调度。仍属周期调度，只是周期随策略而定，非 NATS 触发。
- 策略扫描服务层 `tasks/services/policy_scan/`：`scanner.py`、`metric_query.py`、`alert_detector.py`、`event_alert_manager.py`、`snapshot_recorder.py`（入口 `MonitorPolicyScan`）。
- 多指标条件【已实现】：`query_condition.type=multi`，2–5 个条件、组合方式仅全部满足、级别取最低、前置条件只做门槛。判定在 `tasks/utils/policy_calculate_multi.py`，事件形状与 `calculate_alerts` 一致。策略组按 `condition_thresholds` 改各条件阈值。条件条目可不带 `source`（原生指标）；`source: formula` 时该条是条件内公式，操作数在 `operands[]`，结果名称是条目 `metric_name`。契约见 `specs/changes/monitor-policy-multi-metric/spec.md` 与 `specs/changes/monitor-policy-condition-source/spec.md`。
- `retry_alert_center_lifecycle_notify_task` 关键约束【已实现/已存在】：每次最多取 200 条待重试告警（`monitor_policy.py:110`）；单条最大重试 10 次（`alert_center_retry_count__lt=10`，`monitor_policy.py:109`）；达上限的告警以 ERROR 汇总告警并不再补偿，需人工介入（`monitor_policy.py:149-154`）。
- 管理命令【已实现/已存在】：
  - `management/commands/plugin_init.py:9`：监控插件初始化入口，依次执行插件、策略与默认排序迁移。插件文件逐项解析失败会记录并汇总后跳过该文件；已形成的插件批次采用原子数据库写入，批量写入失败会向上抛出，因而不继续策略和默认排序阶段。
  - `management/commands/autodiscover.py:5`：监控实例自动发现入口，调用 `sync_instance_and_group`。
  - `management/commands/backfill_metric_instance_id_keys.py:12`：回填 `monitor_object` / `metric` 缺失或漂移的 `instance_id_keys`，支持 `--dry-run`。
  - `management/commands/gen_display_fields.py:59`：为插件 `metrics.json` 插入 `display_fields` 块，支持 `--force`。
  - `management/commands/refresh_display_fields.py:26`：把 DB 中监控对象的 `display_fields` 重写为 `metrics.json` 最新种子，默认 dry-run，`--apply` 落库。
  - `management/commands/create_monitor_instance.py:14,21`：YAML 驱动的监控实例创建入口，支持输入/输出文件参数，调用 `InstanceConfigService` 创建或更新实例配置（命令说明见同目录 `create_monitor_instance.md:5`）。
- NATS【已实现/已存在】：`nats/monitor.py` 注册大量 handler，经 `apps/rpc/monitor.py` 暴露并被 operation_analysis、opspilot 消费：
  - 创建类（`monitor.py`）：`create_monitor_object_type` / `create_monitor_object` / `create_monitor_plugin` / `create_metric_group` / `create_metric` / `create_monitor_policy`。
  - 策略维护类：`search_monitor_policies`（按名称、调用方组织范围查询，上限 200；**策略名允许重名，可返回多条并带 `count`，写操作须用 `policy_id`**）/ `delete_monitor_policy`（身份闸 + 组织可见性，清理 PeriodicTask / PolicyOrganization / 策略）。这两条仍服务既有调用方。
  - 智能体策略管理【已实现】：`nats/policy_admin.py` 查询策略组、成员、实例归属、单策略和可写条件的指标。不返回查询语句，不创建默认组，组内规则不进单策略列表，子组织只读。`nats/policy_admin_write.py` 的 `preview_monitor_policy_change` / `apply_monitor_policy_change` 按动作修改单策略或策略组。预览不落库。确认令牌绑定调用方、动作和正文，用过即失效。不接受直接写查询语句。组内规则不改频率、通知和实例范围。
  - 查询类：`monitor_objects` / `monitor_object_instance_count` / `monitor_metrics` / `monitor_object_instances` / `query_monitor_data_by_metric` / `monitor_instance_metrics` / `query_monitor_alert_segments` / `query_latest_active_alerts` / `mm_query_range` / `mm_query` / `get_monitor_statistics` / `get_host_instance_list` / `get_host_metric_range` / `get_host_resource_snapshot` / `get_host_resource_top`。
    - `query_monitor_data_by_metric` 以“监控对象 + 指标名”查询时，会对所有匹配的插件指标定义分别执行 PromQL 并合并序列；每条序列附加 `metric_id` 和 `monitor_plugin`（`id/name/display_name/template_id/template_type/collector/collect_type`）以标识来源，同时保留原 VictoriaMetrics 外层返回结构。
  - 权限授权类：`_get_authorized_monitor_instances` 等内部辅助（`monitor.py:491-...`）；`nats/permission.py:7,33` 另注册 `get_monitor_module_data` / `get_monitor_module_list`，按组织过滤实例/策略/条件。
- 流量监控接入（NetFlow/sFlow）【已实现/已存在】：服务层 `services/flow_*.py` 承载流量接入能力，对应 PRD「集成·流量监控接入」：
  - `flow_access_guide.py:10-18` 定义协议监听端口：NetFlow 默认接入端点为 2056，同时明确列出 NetFlow v5=2055、NetFlow v9=2056、sFlow=6343；依赖 `apps/rpc/node_mgmt` 拼接云区域接入地址。
  - `flow_onboarding.py:17` 创建/绑定流量资产，兜底采样率默认 1000（`DEFAULT_FALLBACK_SAMPLING_RATE`）。
  - `flow_env_config.py` 按云区域刷新采集器环境变量（`refresh_collect_configs`）。
  - `flow_sampling.py:10` 的 `FlowSamplingService.normalize_payload` 归一化上报载荷，产出 `effective_sampling_rate` 字段及来源标记 `sampling_rate_source`（上报值 `reported_effective_sampling_rate` / 派生 `normalized_from_*` / 兜底 `fallback_sampling_rate`）。
- 接入前采集探测【已实现/已存在】：插件模型新增 `support_collect_detect` 能力标记；`CollectDetectService.create_task()` 创建任务后通过 `run_collect_detect_task.delay(...)` 异步执行一次性探测，结果记录到 `CollectDetectTask`，用于接入向导中的“先探测再落配置”场景。服务层会对超时时间做 1~600 秒钳制，并把请求快照中的敏感值脱敏存档（`models/plugin.py:17`、`services/collect_detect.py`、`tasks/collect_detect.py:7`）。仓库模式丢弃客户端传入的绑定人，只按当前会话用户解析；Celery 参数与 `request_snapshot` 只带凭据 ID 和会话用户，不带回填明文。手填探测的全局敏感键不变。
- 接入凭据【已实现】：插件 UI 在本地化之前推导 `credential_binding`，随 `ui_template` / `ui_template_by_params` 下发。编辑采集配置请求带 `credential`。新建可在 `configs` 里带 `credential_source`、`vault_credential_id`、`vault_variant`，读完即从配置项移除，不落来源列。手填路径不加组行锁，env 行为与仓库接线前一致。仓库配置的回显去掉受管 env 键，正文秘密显示为 `***`。
- NATS 凭据引用【已实现】：`monitor_count_credential_refs` 按实例去重返回引用数，未引用补 0，非法列表返回 `invalid`。`monitor_refresh_credential_refs` 校验同一列表后投递 Celery，不在 NATS 回调里写节点。
- 内置网络设备模板增量【已实现/已存在】：SNMP 目录本轮新增 `access_topvision`、`access_icotera`、`switch_ipinfusion`、`transmission_ifotec`、`wireless_xirrus` 五组内置模板；其中 IP Infusion 模板附带电源温度默认告警策略，其余四组提供对象接入模板但不内置策略（`support-files/plugins/Telegraf/snmp/*/policy.json`）。

对应 PRD：[[legacy-prd-监控系统-集成.md#3.1 集成（插件管理）]]；对应功能清单：[[legacy-fuctionlist-02-监控系统-功能清单.md#7. Integration - 资产管理]]
> 证据来源：server/apps/monitor/management/commands/plugin_init.py:9-16；server/apps/monitor/management/services/plugin_migrate.py:227-268；server/apps/monitor/views/collect_detect.py:15-86；server/apps/monitor/services/collect_detect.py:29-69,198-213；server/apps/monitor/support-files/plugins/Telegraf/snmp/access_topvision/policy.json:1-5；server/apps/monitor/support-files/plugins/Telegraf/snmp/access_icotera/policy.json:1-5；server/apps/monitor/support-files/plugins/Telegraf/snmp/switch_ipinfusion/policy.json:1-18；server/apps/monitor/support-files/plugins/Telegraf/snmp/transmission_ifotec/policy.json:1-5；server/apps/monitor/support-files/plugins/Telegraf/snmp/wireless_xirrus/policy.json:1-5　|　同步基线：b98b782a7　|　【已实现】

## 5. 数据流【已实现/已存在】
- 指标采集与告警评估：telegraf 采集 → VictoriaMetrics →（PromQL）scan_policy_task → 阈值/聚合/恢复评估 → MonitorAlert（MonitorEvent 记录触发、级别升级、认领、分派、转派、恢复或关闭；告警指标快照在级别变化和生命周期事件时立即记录，级别不变时按告警持续时间降频；活跃期点存 PostgreSQL，告警结束后归档到 MinIO；详情曲线从 MonitorEvent 读取认领 / 分派 / 转派 / 关闭，以竖线标在对应时间，不写入快照点）。
- 流量监控接入：网络设备发送 NetFlow v5(2055)、NetFlow v9/默认 NetFlow 接入端点(2056) 或 sFlow(6343) → 采集器按云区域环境变量监听（`flow_env_config.py`） → 采样率归一化（`flow_sampling.py`） → 入 VictoriaMetrics，复用上述告警评估链路。
- 漏跑补偿机制【已实现/已存在】：`scan_policy_task` 基于策略 `last_run_time` 与当前时间计算 gap，按周期数自动补偿历史扫描点（`tasks/monitor_policy.py:59-77`）。补偿上限：单次最多 `MAX_BACKFILL_COUNT=30` 个周期、最大补偿时间范围 `MAX_BACKFILL_SECONDS=24*3600` 秒，超出范围的历史数据不再补偿（`constants/alert_policy.py:5-7`）。
- 凭据重下发与对账【已实现】：系统管理在秘密版本前进后调用 `monitor_refresh_credential_refs`。监控任务 `refresh_vault_credential_refs` 按实例和插件逐组调用 `apply_vault_credential`（绑定人解析，不是当前页面用户）。Beat `reconcile_vault_credentials` 每 10 分钟只把「版本为 null 且尚未记 `not_found`」或「`secret_version` 大于组内 `vault_applied_version`」的组入队。停用、删除和无权限清除都在这次下发里完成。手填配置不进入该队列。

### 5.1 跨模块实例归并与生命周期【已实现】

- Monitor 依赖 CMDB 的实例稳定身份：`MonitorInstance.cmdb_id` 最终保存 CMDB 的规范 `inst_uuid`。迁移期接收 `cmdb_id_aliases`，以规范身份与旧数字 ID 共同查找存量关联；命中旧值后会在本次更新中触达式回填为规范身份。若节点关联与 CMDB 候选分别命中不同实例，或 ip+云区域已绑定其它节点，返回冲突结果而不合并。ID 未命中后，先用 `CMDB_MODEL_TO_MONITOR_OBJECT` 把 CMDB `model_id` 换成监控对象 `name`（仅一对一能对上现有插件对象的内置模型；对不上则跳过类型身份）。主机按 IP+云区域再按同对象唯一 IP 认领；网络设备及其它已映射对象只按同对象唯一 IP 认领（不看云区域；列 `ip`、摘要 `asset.ip` 或网络设备主键中的 IP）。同 IP 多条则回落到实例名精确且唯一匹配。Docker（`model_id=docker` → 对象 `Docker Container`）跳过同对象唯一 IP，只按同对象下唯一实例名认领（容器共享宿主机 IP）。CMDB 列表可批量无凭据同步；详情可按监控实例名手绑 / 解绑（仅清指针）；占用中的 `cmdb_id` 拒绝绑定。
- 监控发起的创建与删除通知携带来源链路标识；接收自身发起的回写时仅返回既有实例，避免循环处理。主机监控实例新建后会尽力通知节点管理和 CMDB，任一对端失败不影响监控实例创建；用户也可将既有监控实例显式推送至 CMDB。
- 节点管理来源的 lifecycle 直接跳过，不再停用或软删除监控实例；节点删除或远程卸载把联动主机停在停采待处理（只清 `node_id`，本次全部 `CollectConfig` 写 `executor_node_removed` 快照，关闭活动告警）。清除与更换经 `NodeMgmt(is_local_client=True)` 本进程调用已注册 NATS 方法读写节点采集配置。CMDB 或其他来源的解绑通知只清除关联标识，不删除监控资产。节点来源的新实例会创建监控实例并套用 Host + Telegraf 主机采集模板；插件按名称 `Host` 查找，找不到模板或套用失败则整次同步失败。规范主键已被同对象占用（含软删）时回收该行并回写关联，不再 `uuid` 另建空壳；认领已有采集行后同样通知 CMDB，成对写入 `monitor_id`。接入套用复用 ingest 主键，并带上 IP / `node_id` / `cmdb_id`。CMDB 发起的自动创建路径当前处于关闭状态，未满足既有创建条件时只做关联处理。
- 主机 Telegraf Agent 接入页的「已接入主机监控」只认还活着的 Host 对象 `CollectConfig`。进程监控等同样 `collect_type=host` 的子配置不占用主机 Agent 节点；再次接入只会清掉没有任何 `CollectConfig` 行的残留子配置。停采待处理实例仍保留的采集配置行不会被当成无主子配置删掉。主机接入页再接同 IP 且主机配置全部带已删除标记时，挂回所选节点，不报已存在、不物理删除。

相关架构：[[legacy-ard-modules-cmdb.md#4. 依赖与通信【已实现/已存在】]]、[[legacy-ard-modules-node-mgmt.md#4. 通信机制【已实现/已存在】]]；相关产品能力：[[legacy-prd-监控系统-集成.md#3.2.1 资产协同]]；相关功能清单：[[legacy-fuctionlist-02-监控系统-功能清单.md#7. Integration - 资产管理]]。
> 证据来源：server/apps/cmdb/services/instance_identity.py:55-106；server/apps/monitor/models/monitor_object.py:122-136；server/apps/monitor/services/module_ingest.py:53-169,628-639,750-834；server/apps/monitor/services/module_push.py:62-178,181-239,291-406；server/apps/monitor/views/monitor_instance.py:397-410；server/apps/monitor/nats/monitor.py:1565-1578　|　同步基线：b98b782a7　|　【已实现】

## 6. 风险 / 待确认
- VM 高基数查询的性能与限流策略【待确认】。
- 与 alerts 模块的告警职责边界（monitor 自有 Alert vs 统一 alerts）【推断为分层，需确认收敛路径】。

## 2026-07-01 Code-ARD 校准
- `[monitor#20260701-001]` 与 `[monitor#20260701-003]` 已补录 Flow Sampling 状态归一化与 NetFlow/sFlow 接入端口：NetFlow v5=2055、NetFlow v9/默认接入端点=2056、sFlow=6343。
- `[monitor#20260701-004]` 与 `[monitor#20260701-006]` 补录插件初始化、自动发现、instance_id_keys 回填、display_fields 种子维护、YAML 监控实例创建等管理命令。
- `[monitor#20260701-007]` 动态 PeriodicTask、NATS 创建/查询/权限辅助函数证据行号按当前位置更新。

## 2026-07-09 Code-ARD 校准
- `[monitor#20260709-001]` 补录告警策略与监控条件 ViewSet 的对象级权限围栏：list/retrieve 受 `View` 权限、create/update/partial_update/destroy 受 `Operate` 权限，写操作前对 `organizations` 字段做授权校验，批量模板创建前对 `asset_ids` 做整体授权预校验（越权 401 整体回滚）。
- `[monitor#20260709-002]` 前端社区版 4 个企业版 EE 中间件占位 hook 已在 `web/src/app/monitor/hooks/integration/{index.tsx,objects/middleware/{jboss,jetty,tongWeb,webLogic}.tsx}` 删除，社区版不渲染 WebLogic/JBoss/Jetty/TongWeb 卡片；企业版由 `useEnterpriseConfig` 覆盖提供。
- `[monitor#20260709-003]` i18n `monitor_object_type.OS` 文案由「操作系统」改为「主机资源」（zh-Hans/en），并配套 `migrations/0044_rename_monitor_object_type_os_to_host_resource.py` 同步 DB 兜底字段（仅 `id='os'`）。

## 2026-10-09 Code-ARD 校准
- `[monitor#20261009-001]` 采集配置可绑定凭据仓库。`CollectConfig.vault_*` 只存凭据 ID、分支、绑定人、名称快照和同步状态。UI 下发 `credential_binding`。编辑请求带 `credential`。NATS `monitor_count_credential_refs` 与 `monitor_refresh_credential_refs` 已注册。重下发与每 10 分钟对账按秘密版本差补齐。手填 env 与手填探测敏感键不变。

## 2026-10-20 Code-ARD 校准
- `[monitor#20261020-001]` 告警策略增加多指标条件 `query_condition.type=multi`。模式由页面显式选择，不再按指标行数推断公式。证据见 `specs/changes/monitor-policy-multi-metric/verification.md`。
- `[monitor#20261021-001]` 策略「定义指标」改为单条件 / 多条件，条件卡内可选原生指标或计算指标。多条件计算条目使用 `source: formula`，不新增查询类型。证据见 `specs/changes/monitor-policy-condition-source/verification.md`。

## 2026-08-20 Code-ARD 校准
- `[monitor#20260820-001]` 新增主机看板 NATS：`get_host_instance_list`、`get_host_metric_range`、`get_host_resource_snapshot`；`get_host_resource_top` 增加可选 `instance_ids` 收窄。未选主机的趋势/快照不退化为全量。权限与现有监控实例可见范围一致，fail-closed。

## 2026-10-19 Code-ARD 校准
- `[monitor#20261019-001]` 主机 Telegraf Agent「已接入主机监控」只认活着的 Host 对象 `CollectConfig`。进程监控等同样 `collect_type=host` 的子配置不占用该节点；软删/删除后残留且已无活着采集配置的 host ChildConfig 会在再次接入前清理。

## 2026-11-05 Code-ARD 校准
- `[monitor#20261105-001]` 节点删除或卸载后联动主机不软删，该主机的 `CollectConfig` 标 `executor_node_removed` 后仍保护对应子配置，再次接入不会把它当成无主子配置删除。同 IP 再接挂回所选节点，不报已存在、不物理删除。「已接入主机监控」仍只认未软删的 Host 对象。

## 2026-11-26 通用监控查询范围
- `[monitor#20261126-001]` `query_monitor_collection`、`query_monitor_collection_counts`、`query_interface_current`、`query_interface_current_counts`、`get_network_device_resource_top` 仍是通用数据源。分页列表的 `count` 是过滤后的全集；计数接口不受 500 条列表上限。采集状态查询无法收窄到本次实例时不再原样下发。手动实例搭乘的插件只来自本次请求已授权并过滤的实例。调用方截止时间已过时，即使没有可发的状态查询也失败，不返回全未上报的成功结果。接口计数按合并后的接口身份做聚合，一台 VM 序列对应多台实例时仍按归属台数累加；计数响应不是成功时整次失败，不把该块当成 0。补展示列时接口名允许首尾空白。网络设备排行先按分类（CPU/内存再按既有五类对象）收窄，再做权限判断；调用方超时时停止后续分块，不返回半截榜。证据见 `specs/changes/monitor-generic-query-scope/spec.md`。

## 2026-11-20 Code-ARD 校准
- `[monitor#20261120-001]` 资产列表可对已有实例「重新下发」：`update_collect_template_configs` 带 `force_redispatch` 时按当前模板重渲并下发，不比较探针版本或内容指纹。手改和内容漂移都会覆盖，使节点配置回到当前模板。空指纹不再挡住这条路径；「升级探针」仍只在指纹变化时出现，且默认不覆盖手改。

## 2026-11-06 Code-ARD 校准
- `[monitor#20261106-001]` `query_latest_active_alerts` 增加可选 `order`。缺省和 `latest` 仍按开始时间倒序取调用方 limit（数据源默认 10）。`order=severity` 在授权组织内对全部 `status=new` 告警按 critical、error、warning、info、no_data 排序，未知级别最低，同级按开始时间更早优先，再截断。`get_host_resource_top` 的组织范围仍由调用方 `user_info.team` 决定；数据源可声明可选 `organization`，不带该参数时行为不变，额外 organization 入参不扩大范围。

## 2026-10-29 Code-ARD 校准
- `[monitor#20261029-001]` 监控资产已配置采集模板多于 1 个时，可按 `instance_id` + `monitor_plugin_id` 解绑指定模板（`POST /monitor/api/monitor_instance/unbind_monitor_plugin/`）。删除该插件的 `CollectConfig`，并同步调用 `NodeMgmt.delete_child_configs` / `delete_configs`。不删除 `MonitorInstance`，不改 CMDB，不走 `remove_monitor_instance`。只剩一个已配置模板时拒绝。告警与策略只裁明确绑定该插件、且指标名不被其余已配置模板共享的部分。

## 7. 证据来源
`server/apps/monitor/{urls.py,config.py,constants/alert_policy.py,models/*,tasks/*,views/monitor_policy.py:38-69,92-153,285-295,528-609,views/monitor_condition.py:23-54,63-112,140-176,views/collect_detect.py:15-86,services/flow_*.py,services/flow_access_guide.py:10,13,14,services/flow_sampling.py,services/collect_detect.py:29-69,198-213,utils/victoriametrics_api.py,nats/monitor.py,language/zh-Hans.yaml:4867,language/en.yaml:4865,migrations/0044_rename_monitor_object_type_os_to_host_resource.py:1-28,management/commands/{plugin_init.py:9,autodiscover.py:5,backfill_metric_instance_id_keys.py:12,gen_display_fields.py:59,refresh_display_fields.py:26,create_monitor_instance.py:14,21,create_monitor_instance.md:5},support-files/plugins/Telegraf/snmp/{access_topvision/policy.json,access_icotera/policy.json,switch_ipinfusion/policy.json,transmission_ifotec/policy.json,wireless_xirrus/policy.json}}`、`server/apps/rpc/monitor.py`、`web/src/app/monitor/api/integration.ts:220-239`、`web/src/app/monitor/hooks/integration/{index.tsx,objects/middleware/{jboss,jetty,tongWeb,webLogic}.tsx}`。
