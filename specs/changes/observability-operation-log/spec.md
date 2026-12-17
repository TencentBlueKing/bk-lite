# 可观测模块接入统一操作日志

Status: approved（2026-12-15，产品确认：RUM 保存视图按个人视图处理，不记）

## Problem Statement

操作日志要能回答谁在什么时间改了哪项配置，或者下发了哪次任务、签发了哪次安装命令。监控、节点、APM、RUM、日志里，多数会改数据的接口还没有写入统一操作日志。

页面和 OpenAPI 网关是两条代码路径。只在页面补日志，盖不住网关。网关调用日志 `OpenAPICallLog` 只保留调用方、路径和状态，看不出改了哪个对象。

## Solution

业务成功后，在页面入口写一条 `OperationLog`；网关由 `dispatch` 按端点上的声明写一条。一次请求一条。

应用名使用 `monitor`、`node`、`apm`、`rum`、`log`。这五个名字已经在 `support-files/system_mgmt/menus` 中登记，操作日志页能筛选和显示，不用补数据。动作使用 `create`、`update`、`delete`、`execute`。新记录的 `outcome` 为 `success`。

同一个业务动作，页面和网关用同一句摘要。是否来自网关，看 `detail.entry`。

已有记录保持原文，不改摘要，不回填 `outcome`。

## User Stories

1. As a 审计人员, I want 在统一操作日志里看到这五个模块的配置变更、任务下发和安装命令签发, so that 能回答谁在什么时间改了哪项配置。
2. As a 审计人员, I want 看出一条记录来自页面还是 OpenAPI，来自网关时能看到令牌或调用系统, so that 两个入口不会混在一起。
3. As a 节点管理员, I want 生成安装命令或部署脚本留下记录，但记录里没有命令正文、令牌、密码和私钥, so that 回看不会把安装凭据再发出去。
4. As a 正在操作的人, I want 日志写失败时业务仍然成功, so that 审计故障不会阻断改配置。

## Implementation Decisions

### 记什么

一次成功的请求，只要做了下面三类事之一，就写一条：

- 改了共享配置或目录数据，例如策略、采集、实例归属、对象、指标、插件、安装包、云区域、应用、SLO、提取器、分组，以及组织内共享的保存搜索条件。
- 下发了任务，例如安装、卸载、重试、采集器启停、模块下发、配置绑定并下发。
- 签发了安装命令、批量命令或云区域部署脚本。只记动作和对象，不记命令正文。

不记的接口列在后面的「明确不写的接口」。

### 一条记录的形状

沿用 `OperationLog` 和 `persist_operation_log`。

| 字段 | 取值 |
|---|---|
| `app` | 页面上直接写；网关取端点的 `permission_app` |
| `action_type` | `create`、`update`、`delete`、`execute` 之一 |
| `summary` | 一句中文，写清对象和动作。单个对象带名称，批量写数量，例如「批量修改节点组织: 3 个」 |
| `outcome` | `success` |
| `username` / `domain` | 页面取 `request.user`；网关取 `CallerIdentity.user` / `domain`。系统令牌时是代办用户 |
| `source_ip` | 页面用 `get_client_ip(request)`；网关由 `invoke_view` 传入 |
| `target_type` / `target_id` / `target_name` | 有单一主对象时填写。批量时 `target_id` 留空 |
| `detail` | 对象 id、数量、非敏感参数。网关另加 `entry`、`credential_type`、`token_id`、`caller_system` |

`detail` 里的列表最多 50 项，另写 `total`。请求体原文和响应正文都不写入。

`partial_update` 调用 `update` 时，只在最外层写一条。

### 什么时候写

- 只在业务成功后写。校验失败、权限失败、业务异常都不写。
- 网关函数返回 `{"result": false}` 时不写。这类返回仍可能是 HTTP 200，要按业务结果判断。
- 日志写入抛错时吞掉异常，业务响应保持原样，这与现有 `log_operation` 一致。
- 写入放进保存点。监控、日志、节点、APM 的不少写接口在 `transaction.atomic()` 里调用。PostgreSQL 上，事务里一次失败的 INSERT 会把外层事务置为不可用，即使异常被捕获，业务请求也会失败。`persist_operation_log` 的写入包进 `transaction.atomic()`；嵌套时只建一个保存点，失败只回滚这一条日志。业务事务回滚时，日志随之回滚，不会留下「成功」的假记录。
- 重复点击会留下多条，这张单不做幂等键。

### 页面

页面继续调用 `log_operation`，并传入 `outcome=OperationLog.OUTCOME_SUCCESS`。日志写在 View 入口，不写进页面和网关共用的 service；写进 service 会重复记，网关那边也没有 request。

### 网关：在端点上声明，由 `dispatch` 写

`@openapi_expose` 增加可选参数 `operation_log`，值是 `OperationLogSpec(action, summary, describe=None)`。

- `action`、`summary` 是固定值。
- `describe(kwargs, result)` 可选，返回 `target_type`、`target_id`、`target_name`、`detail`，用来补对象名称和数量。它只能读取已经通过 serializer 的参数和返回值。
- 声明了 `operation_log` 的端点，必须同时有 `permission_app`；缺少时注册阶段报错。现有写端点都已经带 `permission_app`。

`dispatch` 增加 `source_ip` 参数，由 `views._invoke` 传入 `get_client_ip(request)`。`_call` 返回、且结果不是 `result: false` 时，`dispatch` 写一条日志，然后返回 `ok(result)`。超时、异常和业务拒绝都不写。

这样网关函数本身不用改，`del user_info` 也可以保留。IP 不经过 `user_info`，也不从请求体读取。

`OPENAPI_INVOKE_TIMEOUT` 当前没有配置，业务函数同步执行。以后启用超时时，后台线程可能在超时后才执行完业务，这种情况不留操作日志，只有 `OpenAPICallLog` 里的 TIMEOUT。本单接受这个缺口。

### 脱敏

调用方不得把命令正文、令牌、密码、私钥、密钥放进 `summary` 或 `detail`。凭据只记引用 id，例如 `credential_id`。

`sanitize_operation_detail` 现有的敏感片段是 `password`、`token`、`secret`、`otp`、`access_key`、`private_key`，再加 `command`、`passwd`、`authorization`。键名包含这些片段时，值写成「已修改」。这是兜底，不能代替调用方自己不传。

### 已有记录保持原文

下面这些调用点不改摘要、动作、应用名，也不补 `outcome`。同一个请求不得再写第二条。

- 监控：`CollectDetectViewSet.create`。策略组的 `set_templates`、`join`、`leave`、`update_rule`、`save_rule_editor`、`update_detection`、`update_enable`、`delete_group`。
- 日志：提取器的 `create`、`update`、`partial_update`、`destroy`、`reorder`、`retry`。
- 节点安装页：生成、复制、撤销批量安装命令，调整批量安装命令，重试远程安装。撤销的动作仍是 `update`。这五类已经写了 `outcome=success`。

### 明确不写的接口

- 查询、预览、试算、导出、状态和进度。包括：监控实例搜索、指标查询、链路诊断、策略 `template` 查询、`preview`、`dry_run`、模板导出、采集探测查询、集群状态、流量检测状态、接入指南、云厂商地域查询、节点子配置与配置正文读取；日志检索、命中、统计、提取器预览和样例、发布状态、采集状态、配置正文、`collect_setting` 的 GET；节点搜索、导出、枚举、探针日志、`node_config_asso`、`config_node_asso`、`collector/action/.../nodes`、安装进度、手动安装状态、安装包下载、发布预览；APM 的 trace、指标、拓扑、健康、策略 `test-query` / `preview` / `dry-run`；RUM 的会话和视图查询、状态、概览、`sourcemaps/restore`。
- 只生成、不保存的接入片段：APM 页面 `integration-config` 的 POST，APM 网关 `integration-configs`，RUM `snippets`。
- 探针和安装器自己拉取或上报：节点 `open_api` 下的 sidecar 接口、`installer/bulk_enroll`、`installer/bulk_result`；监控 `open_api/infra`、`open_api/k3s_onboarding`；日志 `open_api/k8s`、`open_api/system_vector`；RUM sourcemap 的 CI ingest。
- 当前用户自己的偏好和命名视图：监控、日志的 `user_habits`；监控对象的 `view_column_preference`；RUM 保存视图（`saved-views`），它按创建人归属，只有本人能删。
- 告警处置：监控、日志、APM、RUM 的认领、分派、转派、关闭；APM 和 RUM 的通知投递重试；RUM 错误问题 `issues` 的状态修改。
- 只为当前查看签发的短时读取凭据：RUM replay grant。
- 页面不调用的写入口：日志 `collect_types` 是 `ModelViewSet`，默认带增删改，但前端只读取；本单不为它加日志。

云区域 `deploy_command` 会返回可执行脚本，脚本里可能有密钥。这个接口要记，摘要是「生成云区域部署命令」，`detail` 只放云区域 id。

## 要新增的记录

单个对象把名称放进摘要；批量把数量放进摘要，id 放进 `detail`。页面和网关是同一个动作时，用同一句摘要。

### 监控

页面：

| 入口 | 动作 | 摘要 |
|---|---|---|
| 策略组 `create_from_templates` | create | 新建策略组 |
| 策略组 `update_notice` | update | 修改策略组通知 |
| 策略组 `copy_group` | create | 复制策略组 |
| 策略组 `set_default` | update | 设置默认策略组 |
| 策略组 `create_standalone` | create | 新建独立策略 |
| 策略的创建、更新、删除、批量删除 | create / update / delete | 新增策略、编辑策略、删除策略、批量删除策略 |
| 策略模板的保存、更新、导入、批量删除；从模板批量创建策略 | create / update / delete | 保存策略模板、编辑策略模板、导入策略模板、批量删除策略模板、从模板批量创建策略 |
| `node_mgmt/batch_setting_node_child_config` | create | 创建监控接入（与网关 `create_integration` 同一个 service） |
| `node_mgmt/update_instance_collect_config` | update | 修改采集配置。凭据只记 id |
| `node_mgmt/update_collect_template_configs` | update | 按模板更新采集配置 |
| 实例删除、更新、解绑插件、换采集节点、清理已移除采集器、改组织、推送到 CMDB | delete / update / execute | 删除监控实例、编辑监控实例、解绑监控插件、调整采集节点、清理已移除采集器、修改实例组织、推送实例到 CMDB |
| 手动接入：新建实例；流量资产的新建和编辑；`generate_install_command` | create / update / execute | 新建集群采集实例、新建流量资产、编辑流量资产、生成集群安装命令 |
| K3s：`create_instance`、`install_command` | create / execute | 新建集群采集实例、生成集群安装命令 |
| 监控对象和对象类型的增删改；排序、可见性、对象展示字段 | create / update / delete | 新增 / 编辑 / 删除监控对象，调整监控对象顺序、修改监控对象可见性、修改对象展示字段；对象类型同理 |
| 指标和指标分组的增删改、批量更新、批量删除、导入、排序 | create / update / delete | 新增 / 编辑 / 删除 / 导入指标，调整指标顺序；分组同理 |
| 插件的增删改、导入、恢复内置；`collect_template` 的 PUT | create / update / delete | 新增 / 编辑 / 删除 / 导入监控插件、恢复内置插件、保存采集模板 |
| 条件规则、组织规则的增删改 | create / update / delete | 新增 / 编辑 / 删除监控条件；组织规则同理 |

对象展示字段是共享目录（`display_fields`），要记。用户自己的列偏好不记。

网关：

| 函数 | 动作 | 摘要 |
|---|---|---|
| `create_integration` | create | 创建监控接入 |
| `delete_integrations` | delete | 删除监控实例 |
| `create_cluster_collector` | create | 新建集群采集实例 |
| `cluster_install_command` | execute | 生成集群安装命令 |

`cluster_install_command` 在 Kubernetes 路径上可能顺带保存容忍度，仍只写这一条。`detail` 可以带 `tolerations_updated`。

### 节点

页面。安装页已有的五类不再加。

| 入口 | 动作 | 摘要 |
|---|---|---|
| `controller/install` | execute | 远程安装控制器 |
| `controller/uninstall` | execute | 远程卸载控制器 |
| `controller/retry` | execute | 重试控制器安装 |
| `controller/manual_install` | execute | 提交手动安装 |
| `collector/install` | execute | 安装采集器 |
| `collector/uninstall` | execute | 卸载采集器 |
| `get_install_command` | execute | 生成控制器安装命令 |
| 节点删除、更新、批量改组织、模块下发 | delete / update / execute | 删除节点、编辑节点、批量修改节点组织、下发节点模块 |
| `batch_binding_configuration`、`batch_operate_collector` | execute | 绑定采集配置、操作采集器 |
| 采集配置的增删改、批量删除、应用到节点、取消应用 | create / update / delete / execute | 新增 / 编辑 / 删除采集配置、应用采集配置、取消应用采集配置 |
| 采集器、子配置、环境变量的增删改与批量删除 | create / update / delete | 新增 / 编辑 / 删除采集器；子配置、环境变量同理 |
| 安装包创建、删除；发布应用、丢弃、恢复 | create / delete / execute | 新增安装包、删除安装包、应用安装包发布、丢弃安装包发布、恢复安装包发布 |
| 云区域增删改；暂存、激活、取消代理地址；`deploy_command` | create / update / delete / execute | 新增 / 编辑 / 删除云区域、暂存代理地址、激活代理地址、取消代理地址、生成云区域部署命令 |

环境变量的值和部署脚本不进 `detail`。采集器操作在 `detail` 里记 `start` / `stop` / `restart` 这类动作名。

网关：

| 函数 | 动作 | 摘要 |
|---|---|---|
| `install_controller` | execute | 远程安装控制器 |
| `controller_install_command` | execute | 生成控制器安装命令 |
| `install_collector` | execute | 安装采集器 |
| `operate_collector` | execute | 操作采集器 |
| `uninstall_collector` | execute | 卸载采集器 |
| `bind_configuration` | execute | 绑定采集配置 |

### 日志

页面。提取器六处保持原文。

| 入口 | 动作 | 摘要 |
|---|---|---|
| 采集实例：`batch_create`、`remove_collect_instance`、`clear_removed_collector`、`reassign_collector_node`、`instance_update`、`set_organizations` | create / delete / update | 新建日志采集实例、移除日志采集实例、清理已移除采集器、调整采集节点、编辑日志采集实例、修改采集实例组织 |
| `update_instance_collect_config` | update | 修改日志采集配置 |
| 分组的增删改 | create / update / delete | 新增 / 编辑 / 删除日志分组 |
| 保存的搜索条件增删改 | create / update / delete | 新增 / 编辑 / 删除搜索条件 |
| 策略的增删改；`enable` 按 `enabled` 值区分 | create / update / delete / execute | 新增 / 编辑 / 删除日志策略、启用日志策略、停用日志策略 |
| K8s `create_instance` | create | 新建日志 Kubernetes 采集实例 |
| K8s `collect_setting` 的 POST | update | 保存日志 Kubernetes 采集范围 |
| K8s `generate_install_command` | execute | 生成日志采集安装命令 |

`collect_setting` 的 POST 响应里带了命令，仍只写这一条 `update`，命令不进日志。搜索条件是组织内共享的命名查询（按组织过滤），所以要记。

网关：

| 函数 | 动作 | 摘要 |
|---|---|---|
| `create_collect_instances` | create | 新建日志采集实例 |
| `update_collect_config` | update | 修改日志采集配置 |
| `delete_collect_instances` | delete | 移除日志采集实例 |
| `create_k8s_collector` | create | 新建日志 Kubernetes 采集实例 |
| `save_k8s_setting` | update | 保存日志 Kubernetes 采集范围 |
| `k8s_install_command` | execute | 生成日志采集安装命令 |

### APM

页面：

| 入口 | 动作 | 摘要 |
|---|---|---|
| 应用创建、更新、删除 | create / update / delete | 新增 / 编辑 / 删除 APM 应用 |
| 服务改组织、归档、恢复 | update | 修改 APM 服务组织、归档 APM 服务、恢复 APM 服务 |
| 服务实例改组织 | update | 修改 APM 服务实例组织 |
| SLO 的增删改、启用、停用 | create / update / delete / execute | 新增 / 编辑 / 删除 SLO、启用 SLO、停用 SLO |
| 策略的增删改、启用、停用 | create / update / delete / execute | 新增 / 编辑 / 删除 APM 策略、启用 APM 策略、停用 APM 策略 |

网关：`create_application`，`create`，「新增 APM 应用」。

### RUM

没有网关，只写页面。

| 入口 | 动作 | 摘要 |
|---|---|---|
| 应用创建、更新、停用 | create / update / execute | 新增 RUM 应用、编辑 RUM 应用、停用 RUM 应用 |
| 应用 `keys` | execute | 重新签发 RUM 应用密钥 |
| 监控项增删改 | create / update / delete | 新增 / 编辑 / 删除 RUM 监控项 |
| 漏斗增删改 | create / update / delete | 新增 / 编辑 / 删除漏斗 |
| 发布基线 `put_baseline` | update | 设置 RUM 发布基线 |
| 页面上传 sourcemap | create | 上传 RUM sourcemap |
| 轮换 sourcemap 凭据 | execute | 轮换 RUM sourcemap 凭据 |
| 合规擦除任务创建 | execute | 创建 RUM 合规擦除任务 |

新签发的密钥、sourcemap 文件内容和凭据明文都不进摘要和 `detail`。

## 测试

- 公共层：`log_operation` 和网关写入都在外层 `transaction.atomic()` 里模拟写入失败，外层事务继续可用，业务返回值不变。脱敏新增的键会被替换成「已修改」。列表超过 50 项时截断并带 `total`。
- 网关：`OperationLogSpec` 缺少 `permission_app` 时注册失败。成功时写一条，`username`、`source_ip`、`detail.entry`、`credential_type` 正确。`result: false`、权限失败、schema 失败、异常时都不写。系统令牌下写的是代办用户和 `caller_system`。在各模块现有 `test_openapi_gateway.py` 的写接口用例里加上日志断言。
- 每个模块：按入口建一张表，用参数化用例逐条断言恰好一行，`app`、`action_type`、`summary`、`outcome` 都对。每个模块挑两三个「不写」的接口，断言零行。
- 已有记录：节点安装页、监控策略组和采集探测、日志提取器的现有用例保持不变，并补「同一请求只有一行」。
- 敏感哨兵：安装命令、部署脚本、`collect_setting`、重新签发密钥、采集配置凭据的用例里，摘要和 `detail` 都不出现哨兵字符串。

验证用 sqlite：`cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest <本步测试路径> --no-cov`。保存点的问题在 sqlite 上不一定能复现；公共层那条测试要在本机 Postgres 底座（`make -C deploy/local dev-up`）上再跑一遍。

## 实现顺序

每一步单独可测，也可以单独提 PR。

1. 公共层：保存点、脱敏新键、列表截断；`OperationLogSpec`、`dispatch` 写入、`source_ip` 传入。不改业务调用点。
2. 节点：页面缺口和网关六条。
3. 监控：页面缺口和网关四条。
4. 日志：页面缺口和网关六条。
5. APM：页面和 `create_application`。
6. RUM：页面。

## 明确不做

- 不改已有操作日志的摘要和 `outcome`，不回填历史行。
- 不把 `OpenAPICallLog` 并进 `OperationLog`。
- 不做字段级前后值。
- 告警处置、错误问题状态、个人保存视图不进这张单。
- 不加幂等键。
- 日志写失败不回滚业务。
- 不处理日志 `collect_types` 的写权限问题，另开单确认。
