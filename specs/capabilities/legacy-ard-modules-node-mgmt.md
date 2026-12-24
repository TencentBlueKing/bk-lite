# 模块 ARD：Node Management（节点管理）

> Migrated from `spec/ARD/modules/node_mgmt.md` as legacy capability evidence.

> 路径 `server/apps/node_mgmt` ｜ API 前缀 `api/v1/node_mgmt/`

## 1. 职责【已实现/已存在】
纳管分布式基础设施：节点、控制器（controller）、采集器（collector）、云区域（cloud region）与 sidecar 配置；负责 agent 部署、健康检查、采集器生命周期与配置下发（经 NATS）。

## 2. 数据模型与存储【已实现/已存在】
| 模型 | 文件 | 说明 |
|------|------|------|
| Node / Collector / Controller | `models/sidecar.py` | 节点、采集组件、管理 agent；Node 含 `node_type`（默认 host，支持容器节点类型）与 `install_method` 字段，二者影响安装与采集行为；同时持久化 CMDB、监控两侧的关联标识及各目标最近一次推送结果，用于后续补推和退役联动 |
| SidecarApiToken | `models/sidecar.py:162` | sidecar 鉴权令牌（`node_id` + `token`），节点激活后注册获得（对齐 PRD 云区域.md §5） |
| NodeCollectorConfiguration | `models/sidecar.py:120` | 节点与采集器配置的关联 |
| NodeCollectorInstallStatus | `models/installer.py:9` | 节点-采集器安装状态跟踪 |
| CloudRegion / SidecarEnv | `models/cloud_region.py` | 部署区域、sidecar 环境变量；CloudRegion 含 `proxy_address` 字段（migration `0027_cloudregion_proxy_address.py` 新增，`models/cloud_region.py:9`），被 NATS handler `get_cloud_region_proxy_address` 与采集器配置下发逻辑消费。`name` 是可改显示名，`zone_name` 是创建后不变的运行身份，探活、部署 `ZONE_NAME` 和 Stargazer 命名空间使用 `zone_name` |
| CloudRegionService | `models/cloud_region.py:30` | 云区域服务（stargazer/nats-executor）的部署与健康状态，为 §4 `check_all_region_services` 健康检查的存储载体 |
| PackageVersion | `models/package.py` | agent/采集器安装包（存 MinIO） |
| ControllerTask(Node) / CollectorActionTask(Node) | `models/{installer,action}.py` | 安装/升级、采集器启停动作及节点级状态 |
| NodeComponentVersion | `models/node_version.py` | 组件版本与可升级标记 |

> 证据来源：server/apps/node_mgmt/models/sidecar.py:50-52　|　同步基线：d2769559　|　【已实现】

**存储**：PostgreSQL（ORM）；MinIO（安装包，`utils/s3.py`）。

## 3. 接口【已实现/已存在】
REST 路由组：`node`/`cloud_region`/`sidecar_env`/`collector`/`controller`/`configuration`/`child_config`/`installer`/`package`；`open_api`（sidecar 可访问，`OpenSidecarViewSet`）。

采集器日志只读【已实现】：`GET node/{id}/probe_log/` 读取当前可见节点上 Telegraf、Filebeat、Auditbeat、Packetbeat、Winlogbeat、Vector、Ansible-Executor、NATS-Executor、OTel-Collector、Snmptrapd 最近 1 到 60 分钟的错误和警告。节点不在当前目录范围时返回 404。离线、执行器未运行、采集器不在上述名单、没有绑定配置时不发 NATS。配置 ID 只取该节点上此采集器的绑定，超过 5 个返回 `read_failed`。正文经本接口脱敏，响应 `Cache-Control: no-store`。不写操作日志，不进 OpenAPI。

子配置与监控凭据【已实现】：仅当同 id 的监控 `CollectConfig.vault_credential_id` 非空时，子配置序列化把受管 `env_config` 键的值改成 `***`；PATCH 时这些键缺省或值为 `***` 则保留节点原值，不删键。查不到监控行，或 `vault_credential_id` 为空时，`env_config` 读写与原来一致，不遮蔽手填 env。正文里的秘密不在本接口解析。缺省或空 `env_config` 不改环境变量。凭据清除要删掉全部受管键时，调用方显式带 `replace_env`，空对象才覆盖成空 env。

节点跨模块同步【已实现】：节点管理可将已纳管节点显式推送至 CMDB 或监控系统；详情页可按所选目标补推。推送会携带节点、云区域、组织归属及已有对端关联标识，并在节点侧记录各目标的结果；两个对端均已建立关联时会补齐双方关联标识。该能力以 [[legacy-ard-modules-cmdb.md#4. 依赖与通信【已实现/已存在】]] 和 [[legacy-ard-modules-monitor.md#3. 接口【已实现/已存在】]] 的接收契约为准。

> 证据来源：server/apps/node_mgmt/models/sidecar.py:50-52，server/apps/node_mgmt/services/module_push.py:129-193,370-400　|　同步基线：d2769559　|　【已实现】

节点退役联动【已实现】：删除节点时必须向 CMDB 发送 lifecycle，只清除该主机上的 `node_id`（实例保留，避免悬挂指针）。远程卸载删节点前按节点自身组织调用 `best_effort_unlink_cmdb`，同样只清 `node_id`。删除和卸载都不软删 `node_id` / `monitor_id` 对应的那一台监控主机：只清监控实例 `node_id`，本次全部 `CollectConfig` 写 `executor_node_removed` 快照并关闭活动告警，实例留在列表（停采待处理：至少一条 `CollectConfig` 且全部 `executor_node_removed=True`）。监控自己创建的采集对象和日志采集实例不删除，只标记采集节点已删除，由用户清除配置或更换节点。监控清除与更换经 `NodeMgmt(is_local_client=True)` 本进程调用已注册 NATS 方法读写子配置，不读 `Node` 表。默认父配置名「采集器-节点ID」会让出。这些步骤失败不阻断页面删除；卸载步骤失败则留下节点记录。拉同步在源侧节点消失后同样只清 sidecar `node_id`，不删主机。

> 证据来源：server/apps/node_mgmt/views/node.py，server/apps/node_mgmt/services/node_collection_exit.py，server/apps/node_mgmt/tasks/installer.py，server/apps/monitor/services/collector_node_exit.py，server/apps/log/services/collector_node_exit.py　|　同步基线：d2769559　|　【已实现】

`open_api` 安装链路【已实现/已存在】：安装令牌有效期 30 分钟、最多 5 次使用；下载令牌有效期 10 分钟、最多 3 次使用；脚本渲染会调用 webhook，Linux bootstrap 入口生成安装会话，安装会话为 sidecar 生成 NATS 下载配置并按 CPU 架构选择包（证据：`views/sidecar.py:338,395,532,564,583`、`services/install_token.py:11,103`、`services/installer_session.py:51`）。

NATS handlers（`@nats_client.register`，`nats/node.py`）：
- `install_collector(data)` / `install_managed_component(data)`：经 NATS 触发采集器 / 受管组件安装，二者复用同一安装流程。
- `install_controller(data, organization_ids)`：经 NATS 触发控制器远程安装，契约对齐 REST `controller/install`；不含卸载、重试、手动安装或任务查询。调用方须单独传入已授权 `organization_ids`，不得把身份或组织范围写进 `data`。
- `get_cloud_region_proxy_address(cloud_region_id, organization_ids)`：返回云区域代理地址，支持按组织过滤；优先读 `CloudRegion.proxy_address`，为空时回退环境变量 `PROXY_ADDRESS`。
- `get_config_updated_at_by_ids` / `get_collector_process_fact` / `get_collector_process_facts`：给日志接收状态用的窄读取。时间只返回配置 id 与 `updated_at`。进程按节点一次返回展示状态和心跳是否过期，不返回配置正文或环境变量。

## 4. 通信机制【已实现/已存在】
- Sidecar 心跳：`202` 的 `update_interval` 由节点 id 固定算出，范围 30 到 39 秒。`304` 没有响应体。心跳接受 `cpu_architecture`、`architecture` 和 `cpu_architecture` tag；有真实上报时覆盖已登记架构。容器节点在请求和库内都没有架构时保持为空，不再默认写成 `x86_64`。空心跳不得用空值覆盖已有架构。节点架构变化时，名为「采集器名-节点ID」的预置父配置原地改绑到同名且架构匹配的采集器，保留配置 ID，不改配置正文。心跳写入节点架构和这次重绑在同一事务里，重绑失败则架构和父配置一起回到改前。保存子配置时若已有父配置的采集器架构与节点当前架构不一致，先按同样规则重绑再解析父配置；找不到匹配采集器时，错误信息同时给出节点架构和父配置采集器架构。某个默认采集器没有目标架构注册项时，该采集器记为明确失败，不继续绑在旧架构采集器上；父配置 `collector` 可空，解开后读取路径跳过未绑定父配置。
- NATS：`nats/{node,permission}.py` 节点数据同步与权限。安装日志事件流走 NATS core 订阅：`installer.py` 通过 `subscribe_lines_sync` 订阅普通 subject `executor.stream.{execution_id}`，并未使用 JetStream 持久消费者（`tasks/installer.py:591-604`）。`subscribe_lines_sync` 定义在服务端顶层包 `server/nats_client/clients.py:256-285`（用 `nc.subscribe(subject, cb=...)` 即 core 订阅）；同文件另有 JetStream 原语 `ensure_stream`/`iter_jetstream_subject`（`server/nats_client/clients.py:304,332`），但 node_mgmt installer 未引用。
- **CMDB 身份依赖**【已实现】：`Node.cmdb_id` 的规范值为 CMDB `inst_uuid`（UUIDv4）；节点管理直接 import CMDB 的身份工具来识别 UUID、数字图 ID 与候选别名。upsert 与 lifecycle 均以节点 ID 优先，并可按 CMDB UUID 及其旧数字 alias 定位既有关联；存量数字 `cmdb_id` 可被入站 UUID 升级。除数字升级路径外，不同现值按冲突处理并不回填；数字升级在 aliases 为空时未强制验证同一性，边界见 §5。安装请求中的推送目标仅对已存在的节点立即生效；首次 Sidecar 注册后的延迟推送尚未接线，不能表述为“安装完成即自动同步”的闭环。产品行为见 [[legacy-prd-节点管理-云区域.md#3.1 节点]]，交付范围见 [[legacy-fuctionlist-06-节点管理-功能清单.md#4. 节点管理]]。

> 证据来源：server/apps/node_mgmt/services/module_ingest.py:32-65，server/apps/node_mgmt/services/module_ingest.py:85-153，server/apps/node_mgmt/services/module_link.py:21-47，server/apps/node_mgmt/services/module_link.py:123-159，server/apps/cmdb/services/instance_identity.py:24-32，server/apps/cmdb/services/instance_identity.py:87-106　|　同步基线：b98b782a7　|　【已实现】
- SSH：`utils/installer.py` 远程安装控制器。
- WinRM：Windows 控制器远程安装由云区域内健康的 Ansible Executor 连接目标主机，固定使用 HTTPS/5986、NTLM 和服务端证书校验；Executor 将原生 `bklite-controller-bootstrap.exe` 分发到目标主机并执行，不新增独立 WinRM 服务。远程安装成功后尽力登记到 Windows「程序和功能」，失败不阻断安装。本机卸载不回写节点管理。页面远程卸载会清理该程序记录。
- Celery：
  - 控制器：`install/uninstall_controller`。
  - 采集器：`install_collector` 执行安装；`uninstall_collector` 先暂不下发并停止，再删除下发目录内的那一个包路径。成功后清理只属于该节点的配置、当前安装状态、组件版本和暂不下发。NATS Executor 拒绝卸载。进程操作 `start` / `stop` / `restart` 只入队一次 sidecar 动作，不写暂不下发；已暂不下发时这三项失败，原因是请先启动组件。停止组件 `stop_component` 写入暂不下发并入队停止；启动组件 `start_component` 删掉暂不下发，缺配置则补默认配置，再入队启动。下发属性仍只有 start/stop/restart。补停只针对暂不下发。卸载成功后，节点名单不再包含该采集器，即使心跳还报着它，直到之后有一次成功安装。
  - 收敛 / 超时（两组）：控制器安装侧 `converge_controller_install_connectivity_for_node`（`tasks/installer.py:722`）/ `timeout_controller_install_task`（`tasks/installer.py:766`）；采集器动作侧 `converge_collector_action_task_for_node`（`tasks/action_task.py:153`）/ `timeout_collector_action_task`（`tasks/action_task.py:217`）。
  - 其他：`discover_node_versions`、`sync_node_properties_to_sidecar`（推送配置到 sidecar.yaml）、`check_all_region_services`（健康检查 nats-executor/stargazer）。
- 管理命令【已实现/已存在】：`node_init` 初始化内置节点数据；`collector_package_init` / `controller_package_init` 上传 collector/controller 包；`installer_init` 上传 latest 安装器对象，其中 Windows GUI 安装器使用默认 `installer` variant，Windows 远程安装产物使用 `--variant bootstrap` 上传到 `installer/windows/x86_64/bklite-controller-bootstrap.exe`；`node_token_init` / `reset_node_token` 生成或重置节点 token；`backfill_node_cpu_architecture`、`backfill_package_storage_paths`、`verify_architecture_rollout` 分别用于 CPU 架构回填、包对象路径回填与架构发布校验。`repair_node_architecture_bindings` 是运行期命令，列出节点登记架构、上报架构和默认父配置采集器架构的不一致项，支持 `--dry-run`、`--node-id`、`--record` 和 `--rollback`；按节点当前已登记或已上报架构重绑默认父配置，不改配置正文，不进入 Server 启动过程。

> 证据来源：server/apps/node_mgmt/services/module_ingest.py:32-65，server/apps/node_mgmt/services/module_ingest.py:85-153，server/apps/node_mgmt/services/module_link.py:123-159，server/apps/node_mgmt/views/installer.py:86-103　|　同步基线：b98b782a7　|　【已实现】

## 5. 风险 / 待确认
- 安装日志事件流采用 NATS core 订阅（`subscribe_lines_sync` 订阅 `executor.stream.{execution_id}`），不依赖 JetStream，订阅在超时或 `stop_event` 后即解订阅、不做持久化与重放，进程/网络中断期间的日志行可能丢失【已实现，见 `tasks/installer.py:591-604`、`server/nats_client/clients.py:256-285`】。
- SSH 凭据/私钥的存储与保护（部分存 MinIO）【待确认】。
- CMDB UUID 入站时若 `cmdb_id_aliases` 为空，数字 `Node.cmdb_id` 仍会被升级覆盖；代码未能证明该数字必定属于同一 CMDB 实例，不能表述为已实现的同实例保障【待确认】。

> 证据来源：server/apps/node_mgmt/services/module_link.py:131-151　|　同步基线：b98b782a7　|　【待确认】

## 2026-07-01 Code-ARD 校准
- `[node_mgmt#20260701-015]` 补录初始化、包上传、安装器 latest 对象上传、token 生成/重置、CPU 架构回填、包对象路径回填与架构发布校验命令。
- `[node_mgmt#20260701-016]` 补录 open_api 安装令牌、下载令牌和安装会话链路。

## 6. 证据来源
- `server/apps/node_mgmt/{urls.py,models/*,nats/*,tasks/*,utils/{s3,installer}.py,constants/cloudregion_service.py}`。
- 模型：`models/sidecar.py:44-49`（Node.node_type/install_method）、`models/sidecar.py:162-168`（SidecarApiToken）、`models/cloud_region.py:9`（CloudRegion.proxy_address）、`models/cloud_region.py:30-42`（CloudRegionService）。
- NATS handlers：`nats/node.py` 的 `get_cloud_region_proxy_address`、`install_collector` / `install_managed_component`、`install_controller`。
- 安装事件流（NATS core）：`tasks/installer.py:591-604`、`server/nats_client/clients.py:256-285`。
- Celery 收敛/超时与卸载：`tasks/installer.py` 的 `uninstall_collector`、控制器安装收敛与超时；采集器动作侧 `tasks/action_task.py` 的收敛与超时。
- migration：`migrations/0027_cloudregion_proxy_address.py`、`migrations/0035_backfill_container_node_cpu_architecture.py`、`migrations/0057_collectorconfiguration_collector_nullable.py`。
- 管理命令与安装令牌：`management/commands/{node_init.py:8,collector_package_init.py:7,controller_package_init.py:7,installer_init.py:10,node_token_init.py:8,reset_node_token.py:8,backfill_node_cpu_architecture.py:11,backfill_package_storage_paths.py:12,verify_architecture_rollout.py:10,repair_node_architecture_bindings.py}`、`views/sidecar.py:338,395,532,564,583`、`services/install_token.py:11,103`、`services/installer_session.py:51`。
- 容器 CPU 架构登记与默认父配置重绑：`agents/fusion-collector/agent/startup.sh`、`server/apps/node_mgmt/services/sidecar.py`、`server/apps/node_mgmt/nats/node.py`、`server/apps/node_mgmt/models/sidecar.py`。
