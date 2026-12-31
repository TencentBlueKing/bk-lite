# 补丁管理与主机治理

代码基线 `0d906e18`。PatchMgmt 管理补丁目录、目标主机、基线和执行记录。[待治理风险](../../../server/apps/patch_mgmt/services/risk_service.py#L401)随当前评估结果变化。[执行记录的风险项](../../../server/apps/patch_mgmt/services/execution_record_service.py#L304)保留当次验证结果，详情中的[主机要求列表](../../../server/apps/patch_mgmt/serializers/governance.py#L303)另查最新合规快照。

```mermaid
flowchart TD
    S["补丁源或手工录入"] --> P["补丁库"]
    P --> B["基线要求"]
    T["目标主机"] --> H["主机与基线的绑定"]
    B --> H
    H --> A["手工或周期评估"]
    A --> C["逐项合规快照"]
    C --> R["按可见主机汇总风险"]
    R -->|选择主机和补丁| I["安装任务"]
    I --> W["按主机分派给执行器"]
    W -->|无需重启| V["验证任务"]
    W -->|需要重启| D["按策略或人工安排重启"]
    D -->|确认启动标识变化| V
    V --> C
```

## 目录、基线与权限

[应用路由](../../../server/apps/patch_mgmt/urls.py)在 `/api/v1/patch_mgmt/api/` 下提供补丁、目标、基线、风险和治理接口。[补丁源、补丁与基线](../../../server/apps/patch_mgmt/services/target_access.py#L149)是共享资源。接口检查功能权限和当前组织，不按这三类资源的实例授权过滤。

| 数据 | 写入与读取边界 |
|---|---|
| [补丁目录](../../../server/apps/patch_mgmt/models/patch.py#L24) | 一条 `Patch` 可关联多个 `PatchSource`。Linux 详情记录公告涉及的软件包、版本和架构，Windows 详情记录 KB、更新 ID 和手工安装包。 |
| [基线要求](../../../server/apps/patch_mgmt/models/baseline.py#L36) | 同一基线只引用同一补丁一次。[保存基线](../../../server/apps/patch_mgmt/views/baseline.py#L112)核对版本，要求变化时取消相关评估，[重置绑定](../../../server/apps/patch_mgmt/views/baseline.py#L574)并清除旧快照与人工确认。 |
| [目标主机](../../../server/apps/patch_mgmt/models/patch_target.py#L29) | `PatchTarget` 独立保存来源、节点或云区域标识及连接配置。`HostBaselineBinding` 使每台主机最多绑定一条基线。[绑定接口](../../../server/apps/patch_mgmt/views/baseline.py#L207)检查操作权限和系统类型，换绑后等待重新评估。 |

[补丁源预览](../../../server/apps/patch_mgmt/views/patch_source.py#L257)只返回候选项。选中后，Linux 在请求内[写入目录](../../../server/apps/patch_mgmt/services/source_sync_service.py#L427)，WSUS 则先返回受理结果与任务 ID，由 [Celery 任务](../../../server/apps/patch_mgmt/tasks.py#L789)写入元数据并释放同步标记。[内置源](../../../server/apps/patch_mgmt/views/patch_source.py#L218)拒绝全量同步。

[目标权限](../../../server/apps/patch_mgmt/services/target_access.py#L32)按当前组织、团队授权和主机实例规则分别计算 `View` 与 `Operate`。[风险列表](../../../server/apps/patch_mgmt/views/risk.py#L67)按可见主机过滤。[回归用例](../../../server/apps/patch_mgmt/tests/test_target_rooted_access_views.py#L123)核对此行为。它与[产品文档](../../design/product-decisions/patch-management-product.md#L86)中主机、补丁、基线三类权限取交集的描述有差异。[数据权限候选项](../../../server/apps/patch_mgmt/nats_api.py#L12)只登记 `patch_target`，查询的组织必须在调用者获准的集合中。

[执行记录](../../../server/apps/patch_mgmt/views/governance.py#L43)中有可见主机就可能查到该任务。[详情序列化](../../../server/apps/patch_mgmt/serializers/governance.py#L298)对 `host_results` 和 `risk_items` 按可见主机过滤，另保留原始 `risk_snapshot` 字段。该字段来自[提交时的完整选择](../../../server/apps/patch_mgmt/services/governance_service.py#L392)，不能假设其中各项都已按当前查看者的权限过滤。

## 评估如何产生风险

- [手工评估基线](../../../server/apps/patch_mgmt/views/baseline.py#L410)要求 `patch_governance-Add`。接口从绑定中选取可操作主机，缺少要求或可操作主机时拒绝创建。任务保存要求和绑定的签名。
- [扫描设置](../../../server/apps/patch_mgmt/serializers/scan_setting.py#L308)按时区更新 Beat 的周期任务。[周期扫描](../../../server/apps/patch_mgmt/tasks.py#L91)读取全局开关，直接为全部目标创建 `assess` 任务并保存通知规则。未绑定主机没有基线合规结果。
- [评估和验证](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L3229)共用采集逻辑。[解析器](../../../server/apps/patch_mgmt/services/assess_parsers.py#L561)将 Linux 软件包版本或 Windows 更新、替代 KB 等事实交给[合规评估器](../../../server/apps/patch_mgmt/services/compliance_evaluator.py#L547)。启用 [Windows 离线目录](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L1192)却找不到可用文件时，该主机评估失败。
- [回写服务](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L1913)用本次结果替换绑定下的 `HostComplianceSnapshot`。每条要求记录满足、缺失、未知或不适用及依据。评估命令失败时绑定记为失败，验证命令失败时[保留上次合规结果](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L1861)。
- [风险计算](../../../server/apps/patch_mgmt/services/risk_service.py#L458)跳过待评估、评估中、未配置、失败或不适用的绑定。对其余绑定，缺少逐项快照且绑定状态非未知时按缺失展示。已有快照时，[人工确认](../../../server/apps/patch_mgmt/services/requirement_decision.py#L383)可将无法识别的 Windows KB 标为需要安装或已确认不安装。安装后复评仍无法识别时回到待确认。
- [重启状态](../../../server/apps/patch_mgmt/services/risk_service.py#L361)按主机与补丁判断。新评估和失败的重装都不会自动消除[尚待重启的安装](../../../server/apps/patch_mgmt/services/risk_service.py#L248)。后续重启任务完成、评估或验证发现启动标识变化可提供[重启证据](../../../server/apps/patch_mgmt/services/requirement_decision.py#L225)。Windows 缺少原标识时还能比较启动时间与安装结束时间。

基线评估的签名有一处范围差异。[创建时](../../../server/apps/patch_mgmt/views/baseline.py#L463)只计可操作主机，[回写时](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L1834)比对该基线全部绑定。例如一条基线绑定两台主机，操作者只能操作其中一台。[任务只纳入这一台](../../../server/apps/patch_mgmt/tests/test_target_rooted_access_views.py#L246)，回写时却读到两条绑定，签名不匹配，服务跳过本次合规回写。

## 两台主机各安装一个补丁

[双主机用例](../../../server/apps/patch_mgmt/tests/test_execution_records.py#L507)为主机 A 选择 `openssl`，为主机 B 选择 `curl`。这两个选择决定了每台主机的安装范围。

1. [待治理页](../../../web/src/app/patch-manager/%28pages%29/risk-pending/page.tsx#L481)把每项转成 `(host_id, patch_id)`，连同执行窗口和自动重启选项[提交](../../../web/src/app/patch-manager/api/index.ts#L378)到 `risk/remediate/`。[风险视图](../../../server/apps/patch_mgmt/views/risk.py#L139)检查 `patch_risk-Add` 和全部所选主机的 `Operate`。成功返回 201 和任务 ID。
2. [治理服务](../../../server/apps/patch_mgmt/services/governance_service.py#L291)锁定目标并重读绑定，逐对检查当前基线要求与缺失快照。无法识别的 Windows KB 还可凭[有效安装确认与手工包](../../../server/apps/patch_mgmt/services/requirement_decision.py#L545)进入治理。立即执行遇到活动任务返回 409。
3. [建单事务](../../../server/apps/patch_mgmt/services/governance_service.py#L154)写入 `GovernanceTask` 和每台主机的 `GovernanceTaskHost`，将选择对保存在 `risk_snapshot`。[事务提交后](../../../server/apps/patch_mgmt/services/governance_service.py#L102)才投递父任务，未来窗口用起始时间调度。投递失败时父任务和主机记录均标为失败。
4. [父任务](../../../server/apps/patch_mgmt/tasks.py#L366)进入运行态，给每台等待中的主机分派子任务。[主机任务](../../../server/apps/patch_mgmt/tasks.py#L586)检查执行窗口和[主机占用](../../../server/apps/patch_mgmt/tasks.py#L485)。重启要等立即安装结束。自动重启和验证优先于尚未开始的独立窗口任务。执行前[原子领取](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L1503)等待记录，写入执行令牌和阶段截止时间，随后[再次检查占用](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L3950)。
5. [安装前复核](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L3975)按主机读取选择对。主机 A 只取 `openssl`。基线或可治理范围不再匹配时记录 `assessment_stale` 并结束该主机的执行。[安装预检](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L2828)还核对 Linux 平台和磁盘空间，Windows 手工包在分发前[复核内容、签名及 KB](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L2473)。

安装超时后若走[重新评估核验](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L3328)，服务取该主机当前基线与整张任务 `patch_list` 的交集，并检查[是否全部满足](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L3411)。若两台主机共用包含这两项要求的基线，核验 A 时也可能检查 `curl`，即使安装时只为 A 选择了 `openssl`。

## 主机命令发往哪里

[连通性探测](../../../server/apps/patch_mgmt/services/target_connectivity.py#L89)与[命令执行](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L467)共用[目标路由](../../../server/apps/patch_mgmt/services/target_execution_route.py#L80)。默认路由要求已安装 NodeMgmt。PatchMgmt 直接调用执行器 RPC，不创建 JobMgmt 作业。

| 目标 | 执行器与回执 |
|---|---|
| 从节点管理纳入 | [Executor](../../../server/apps/rpc/executor.py#L88)按 `node_id` 请求节点的 [本机执行器](../../../agents/nats-executor/local/executor.go#L824)。Windows 节点用 PowerShell。 |
| 手工 Linux | [区域服务](../../../server/apps/node_mgmt/services/cloudregion.py#L101)根据云区域路由名确定执行器实例。[SSH 客户端](../../../server/apps/rpc/executor.py#L191)向[区域执行器](../../../agents/nats-executor/ssh/executor.go#L1170)提交目标连接参数与命令。 |
| 手工 Windows | [区域解析器](../../../server/apps/node_mgmt/services/windows_remote_bootstrap.py#L64)选择健康的 Ansible Executor。[手工目标执行入口](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L191)通过 WinRM 运行 `win_shell`。收到异步受理回执后按任务 ID [查询结果](../../../agents/ansible-executor/service/nats_service.py#L565)。显式直连仅允许在调试模式使用。 |

Windows 安装时，[执行器](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L552)在主机上安排计划任务，平台[轮询安装结果](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L2752)。收到提交回执时仍需等待安装完成。

## 完成、超时与回收

[队列配置](../../../server/apps/core/celery_runtime/manifest.py#L173)将父任务、主机任务和重启恢复检查发到 `background`，[超时巡检](../../../server/apps/patch_mgmt/config.py#L92)在[任务声明](../../../server/apps/patch_mgmt/tasks.py#L647)中指定 `patch_maintenance`，单机结果核验发到 `state`。

- [父任务汇总](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L3655)区分两种 `pending_reboot`。安装任务可在等待重启时结束，重启任务仍需等待主机恢复。前者不占用主机，后者仍占用。安装完成且无需重启的主机进入[自动验证](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L3823)。
- [主机忙时](../../../server/apps/patch_mgmt/tasks.py#L542)，独立窗口任务只能在窗口内延后。后续重启或验证任务仍在等待时更新心跳，10 秒后重新排队。[派发超时巡检](../../../server/apps/patch_mgmt/tasks.py#L686)跳过仍受阻或近期更新过心跳的后续任务。
- 开启[自动重启](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L3733)时，链路超期或重启需求不明的主机不自动重启。从待治理页[新建手工重启任务](../../../server/apps/patch_mgmt/services/governance_service.py#L420)要求窗口和预览所得的 `scope_token`，拒绝容器目标。[下发前](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L2377)取不到启动标识时跳过重启并记为 `reboot_failed`。[恢复检查](../../../server/apps/patch_mgmt/tasks.py#L915)只领取重启任务中的待恢复主机，[启动标识变化](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L2320)后创建或复用验证任务。领取超时可回收，超过恢复期限记为 `reboot_failed`。
- [超时巡检](../../../server/apps/patch_mgmt/tasks.py#L647)和[主机软超时](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L3594)将超时的扫描阶段标为失败。安装或重启转入 `reconciling`，[核验任务](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L3504)不重复安装或重启。核验到期仍无结论时记为 `pending_confirmation`。[阶段与令牌检查](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L1524)阻止迟到的执行结果覆盖已变化的主机状态。
- [历史对账](../../../server/apps/patch_mgmt/services/governance_convergence.py#L240)可将过期活动记录标为失败，不重跑过期主机。[立即任务检查](../../../server/apps/patch_mgmt/services/governance_service.py#L134)、[父任务启动](../../../server/apps/patch_mgmt/tasks.py#L407)和[管理命令](../../../server/apps/patch_mgmt/management/commands/reconcile_patch_governance_history.py)都可触发。运行期对账启用 [`continue_chain`](../../../server/apps/patch_mgmt/services/governance_convergence.py#L350) 时，如果带链路期限的安装父任务因此结束，事务提交后会为同批符合条件的主机安排自动重启或验证。管理命令默认不接续。
- [执行记录列表](../../../server/apps/patch_mgmt/services/execution_record_service.py#L87)只列安装与重启根任务。自动步骤按 `parent_task` 归入原记录。[取消](../../../server/apps/patch_mgmt/views/governance.py#L167)只影响有操作权限且仍在等待的主机。[重试](../../../server/apps/patch_mgmt/services/governance_service.py#L526)另建根记录，用 `source_record` 关联来源。重试可[立即创建单主机任务](../../../server/apps/patch_mgmt/services/governance_service.py#L592)，不沿用原窗口。安装后的自动重启子任务处于 `failed`、`reboot_failed` 或 `pending_confirmation` 时，[重试只执行重启](../../../server/apps/patch_mgmt/services/governance_service.py#L565)。已有重启证据时会拒绝重试，提示重新评估。
- 启用周期通知且有不合规或失败主机时（[合规状态未知也计入失败](../../../server/apps/patch_mgmt/services/assessment_notification.py#L25)），[通知服务](../../../server/apps/patch_mgmt/services/assessment_notification.py#L87)按任务和渠道创建投递记录。[发送任务](../../../server/apps/patch_mgmt/tasks.py#L191)通过 SystemMgmt 投递，[定期对账](../../../server/apps/patch_mgmt/tasks.py#L303)补建遗漏记录并处理到期重试。

## 测试与相关资料

[权限范围](../../../server/apps/patch_mgmt/tests/test_target_rooted_access_views.py)和[逐项评估](../../../server/apps/patch_mgmt/tests/test_compliance_evaluator.py)覆盖可操作主机、架构适用性和替代 KB。[提交后投递](../../../server/apps/patch_mgmt/tests/test_governance_task_commit_visibility.py)、[逐主机选择](../../../server/apps/patch_mgmt/tests/test_execution_records.py#L571)、[超时处理](../../../server/apps/patch_mgmt/tests/test_governance_timeout.py#L506)和[恢复超时后结束父任务](../../../server/apps/patch_mgmt/tests/test_governance_timeout.py#L800)覆盖任务边界。

相关资料见[补丁管理产品约定](../../design/product-decisions/patch-management-product.md)和[补丁执行与治理专题](patch-execution.md)。两份资料有各自的同步基线。

## 历史分析与演进边界

以下保留原分析日期、代码行号和图件。图中现状对应当时的代码，演进建议与待验收事项仍需单独核对。

<details>
<summary>2026-08-21 的模块分析、图件与演进建议</summary>

> 分析日期：2026-08-21
> 分析范围：`server/apps/patch_mgmt/`，以及直接相连的 HTTP/Beat、Celery、数据库、NodeMgmt、SystemMgmt、Ansible/Executor、SSH/WinRM、Linux Repo 与 WSUS 边界。
> 分析方式：按“补丁来源事实—基线与评估—风险投影—治理计划—逐主机执行—终态与后续动作”完整闭环分析，不按单个 tech-debt 或大文件逐项罗列。

## 1. 结论摘要

PatchMgmt 已经具备一套相当完整的治理系统，而不是简单的补丁 CRUD：

- `GovernanceTask + GovernanceTaskHost` 把父任务与逐主机执行事实分离；
- 主机任务以原子 `waiting → running` claim 和 `execution_token` 做 fencing，陈旧 worker 不能覆盖新结果；
- 安装、重启超时后进入 `reconciling`，通过只读核验判断远端真实状态，不自动重放未知副作用；
- 基线要求或绑定变化时用签名阻止旧评估结果回写；
- 周期评估通知有唯一 delivery、claim token、退避与重扫，已经形成可恢复投递闭环；
- 创建治理任务时锁定目标和基线绑定，并重新验证补丁仍属于当前基线、当前合规事实确为缺失。

这些能力应作为后续演进的可靠性内核保留。

当前最关键的问题不是某个 2,703 行文件本身，而是同一个业务闭环仍有三组不一致边界：

1. **治理终态和后续动作没有原子闭环。** 父任务终态事务提交后，才即时创建自动重启/验证任务并投 Celery；进程在两者之间退出会永久丢步骤，创建子任务后 broker 失败也没有原始意图可恢复。通知已经有 durable delivery，但治理链没有。
2. **周期评估和风险读侧以全库为容量单位。** 全局 `ScanSetting` 将所有 `PatchTarget` 放入一条任务并一次性扇出；风险 API 先计算全库主机×基线要求，再按请求目标权限过滤。团队边界只在结果阶段出现，成本和任务事实却已经跨团队混合。
3. **合规与补丁关系主要是“当前投影”。** 基线明确不做版本，`HostComplianceSnapshot` 每次评估删除重建，补丁依赖/替代又以 JSON ID 保存；当前页面可用，但历史审计、规则重放、关系完整性和规模化查询都会受限。

建议短期不拆微服务，先把 `Transition Intent/Outbox`、父任务原子 claim、周期扫描分区、同步租约和风险查询下推补齐；中期建立 `GovernancePlan + WorkItem + BudgetedScheduler`；长期再引入版本化基线、不可变评估证据和规范化补丁关系图。

## 2. 模块规模与职责边界

本次统计生产 Python 约 17,069 行（排除 migrations/tests）；测试目录有 41 个 Python 文件、至少 257 个显式测试函数。HTTP 侧注册 8 个 Router，另有 Celery/Beat、NATS 查询接口与多个远端执行适配器。

| 能力 | 当前实现 | 主要事实与外部依赖 |
|---|---|---|
| 补丁来源 | PatchSource、Repo/WSUS preview、selected ingest、来源删除快照 | Linux Repo、WSUS、HTTP/WinRM |
| 补丁目录 | Patch、Windows/Linux detail、source M2M | 依赖/替代 JSON IDs、文件/S3 |
| 基线与绑定 | PatchBaseline、BaselineRequirement、HostBaselineBinding | 当前清单，无不可变版本 |
| 合规与风险 | HostComplianceSnapshot、RiskService、三视角聚合 | 当前投影；请求时动态计算风险 |
| 治理编排 | GovernanceService、GovernanceTask、自动链路 | Celery、执行窗口、风险快照 |
| 逐主机执行 | patch_execution_service、路由与连接适配 | NodeMgmt、Executor、Ansible、SSH/WinRM |
| 收敛与通知 | Watchdog、reconcile、AssessmentNotificationDelivery | SystemMgmt、Celery broker |

模块直接导入 NodeMgmt 的 `Node`、`CloudRegion`、RegionService、Ansible resolver 与 S3 helper；直接调用 RPC Executor/Ansible/SystemMgmt，也直接使用 SystemMgmt operation log。它们目前多是实现级依赖，而非 PatchMgmt 稳定 Port。

PatchTarget 与 JobMgmt Target 有重叠，但二者领域语义并不完全相同：PatchTarget 持有补丁 OS、包管理与治理约束。短期不建议直接合表；应共享“目标目录查询、执行能力解析、远端命令执行、凭据引用”接口，PatchMgmt 保留自己的治理投影和策略。

## 3. 现状架构图

- [PatchMgmt 现状架构（Archify HTML）](../diagrams/patch-mgmt-current.architecture.html)
- [PatchMgmt 现状架构源文件](../diagrams/patch-mgmt-current.architecture.json)
- [PatchMgmt 现状架构静态图](../diagrams/patch-mgmt-current.architecture.light.png)

现状可以概括为三条相互连接但演进程度不一致的路径：

```text
来源同步 → Patch Catalog → 当前基线 → 当前合规投影
                                     ↓
HTTP / Beat → GovernanceTask → Celery 父任务扇出 → GovernanceTaskHost
                                                     ↓
                                              远端副作用与结果
                                                     ↓
                                    Watchdog / terminal follow-ups
```

目录和基线负责“应该是什么”，评估投影负责“现在是什么”，治理任务负责“如何从当前状态走到目标状态”。当前边界问题集中在这三类事实的版本、团队范围和终态事务没有采用同一套协议。

## 4. 应保留并扩展的架构基础

### 4.1 逐主机 WorkItem 已经存在雏形

`GovernanceTaskHost` 具有唯一 `(task, target_id)`、阶段、deadline、heartbeat、reconcile deadline、boot marker 和 execution token，见 [governance.py:112](../../../server/apps/patch_mgmt/models/governance.py#L112)。它已经比将所有目标结果塞入父任务 JSON 更适合作为并发和恢复单位。

后续无需重建第二套执行记录；应把它演进为显式 WorkItem/Attempt：

```text
WorkItem(task, target, phase, partition, desired_state)
Attempt(work_item, token, lease, heartbeat, executor, started_at, outcome)
```

父任务继续保存摘要与用户命令快照，逐主机行保存可查询状态，较大日志/证据独立存储。

### 4.2 execution_token 是正确的陈旧写回防线

主机 worker 通过条件更新领取等待任务并生成新 token，见 [patch_execution_service.py:984](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L984)；结果更新同时匹配当前阶段与 token，失败时记录“忽略过期执行结果”，见 [patch_execution_service.py:1005](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L1005)。

后续拆分协议 Adapter 或增加重试时，不得只依赖 Celery task ID。所有远端回调、补偿核验和手工确认都应携带 attempt identity，并由数据库当前版本裁决。

### 4.3 未知副作用进入核验，而不是盲目重试

安装/重启发生 timeout 时，系统不会自动再执行一次危险命令，而是将主机进入 `reconciling`，由定时任务通过包状态或 boot marker 做只读判断；超过核验期限仍无法确认时进入 `pending_confirmation`。这是补丁系统必须保留的安全语义。

未来即使接入新的 Agent、Ansible 或云厂商通道，也要明确区分：

- transport failure：可以安全重投消息；
- command not started：可以重新领取；
- side effect outcome unknown：只能核验或人工确认；
- business precondition changed：计划失效，不得继续执行。

### 4.4 基线签名阻止陈旧评估覆盖当前事实

评估任务冻结 baseline、requirements 和 bindings signature；写回前重新计算并比较，变化时忽略旧结果，见 [patch_execution_service.py:1246](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L1246)。基线编辑也会取消仍在等待的评估任务并重置当前投影，见 [baseline.py:193](../../../server/apps/patch_mgmt/views/baseline.py#L193)。

这套 invalidation 思路正确。长期引入 `BaselineVersion` 后，可以用不可变 version ID 替代字符串签名，但不能删除“结果只能写入它所评估版本”的约束。

### 4.5 通知投递已经给出了通用恢复模式

周期评估通知使用任务快照、`notification_reconciled_at`、每任务/渠道唯一 delivery、claim token、attempt 和退避，并由 Beat 扫描未对账和过期发送。这不是通知专属能力，而是治理链后续动作应复用的模式。

## 5. 治理与恢复数据流

- [PatchMgmt 治理与恢复数据流（Archify HTML）](../diagrams/patch-mgmt-governance.dataflow.html)
- [PatchMgmt 治理与恢复数据流源文件](../diagrams/patch-mgmt-governance.dataflow.json)
- [PatchMgmt 治理与恢复数据流静态图](../diagrams/patch-mgmt-governance.dataflow.light.png)

### 5.1 评估流：签名正确，但当前事实会覆盖历史

评估任务冻结基线签名，逐主机采集已安装包/KB，解析每条 requirement，并对缺失 Linux 补丁逐项执行 dry-run 收集安装影响。完成后先删除 binding 下全部 `HostComplianceSnapshot`，再 bulk create 当前结果，见 [patch_execution_service.py:1336](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L1336)。模型注释也明确“每次新的 assess 成功后替换全部快照”，见 [baseline.py:113](../../../server/apps/patch_mgmt/models/baseline.py#L113)。

这适合作为 CurrentCompliance 读模型，不适合作为唯一审计事实。基线后续变化后，系统无法直接回答：

- 某主机在某一历史基线版本下为何被判定为合规；
- 当时使用了哪一组补丁来源与替代关系；
- 某次治理验证改变了哪些 requirement facts；
- 同一主机连续两次评估之间发生了什么变化。

建议保留当前表作为快速读模型，新增不可变 `AssessmentRun + AssessmentEvidence`；投影更新与证据写入同一事务完成。

### 5.2 治理创建流：前置条件保护较完整

创建 remediation 时会在事务内：

1. 从 request 取得可信 current team；
2. 锁定 PatchTarget 并收敛陈旧任务；
3. 检查主机是否忙；
4. 锁定 HostBaselineBinding，防止基线切换 TOCTOU；
5. 验证补丁仍属于主机当前基线；
6. 验证当前 HostComplianceSnapshot 状态仍为 missing；
7. 冻结风险快照并创建逐主机等待记录。

运行阶段又会重新计算当前可治理补丁集合，避免窗口任务在等待期间继续执行已经满足或已移除的要求。这是正确的“command acceptance 与 execution precondition 分离”。

### 5.3 父任务派发流：非原子 claim 与全量扇出

`execute_governance_task` 先普通读取 PENDING，再直接保存 RUNNING，未用行锁或 compare-and-set，见 [tasks.py:341](../../../server/apps/patch_mgmt/tasks.py#L341)。重复 Celery delivery 可能同时通过 PENDING 检查，并各自遍历全部目标投递子任务。

逐主机原子 claim 会阻止同一远端副作用被重复执行，因此当前更常见的后果是 broker 消息放大、日志噪声和 host 创建竞态，而不是必然重复安装。但父任务仍应成为明确原子裁决点：

```text
UPDATE governance_task
SET status='running', dispatch_token=?, started_at=?
WHERE id=? AND status='pending'
```

claim 成功者才能创建/投递批次；失败者直接退出。

父任务随后逐个 target 立即 `apply_async`，无 chunk、queue quota、团队/区域/协议并发预算。实际峰值由“活动父任务数 × 每任务目标数 × Celery worker 并发”共同放大，增加 worker 也会同步放大 SSH、WinRM、Ansible、源仓库与目标主机压力。

### 5.4 终态流：通知可恢复，自动链路不可恢复

父任务汇总在事务中锁定 GovernanceTask，只有首次进入终态返回 true，见 [patch_execution_service.py:2307](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L2307)。但事务提交后才调用 `_run_terminal_followups`：

- install + auto_reboot：创建 reboot child task，再 `execute_governance_task.delay`；
- install：为无需重启的成功主机创建 verify child task，再投 broker；
- periodic assess：生成 notification delivery intent。

自动重启和验证的 child 创建与 broker 投递见 [patch_execution_service.py:2388](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L2388) 和 [patch_execution_service.py:2458](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L2458)。没有 `(parent_task, transition_kind, target/phase)` 唯一约束，也没有持久化 transition intent。

故障窗口是结构性的：

```text
terminal commit ── crash ──X── create child       → 后续步骤永久缺失
create child ── broker failure ──X── run child    → 留下 PENDING 记录但原始意图不重放
retry follow-up ── duplicate create                → 缺少唯一业务键
```

Watchdog 能把长时间 waiting 的 host 收敛为失败，但不能恢复“这个 install 本应触发哪一个后续步骤”。短期应新增：

```text
GovernanceTransitionIntent(
  parent_task, kind, target_set_digest,
  status, attempt, next_retry_at, lease_token, lease_expires_at,
  UNIQUE(parent_task, kind, target_set_digest)
)
```

父任务终态、链路 intent 和通知 intent 在同一事务生成；worker 领取 intent 后幂等创建 child/work items 并投递，Beat 重扫 broker 失败和过期 lease。

## 6. 不合理设计要素与影响

### P0：全局周期扫描跨团队聚合

`ScanSetting` 明确是 pk=1 的全系统单例，见 [scan_setting.py:9](../../../server/apps/patch_mgmt/models/scan_setting.py#L9)。周期任务读取 `PatchTarget.objects` 全部 ID，创建一条 team 为空的 GovernanceTask，再一次性派发，见 [tasks.py:72](../../../server/apps/patch_mgmt/tasks.py#L72)。

影响：

- 不同团队目标共享同一个任务、deadline、结果摘要和通知快照；
- 任务数据本身缺乏单一团队归属，后续权限投影和审计更难解释；
- 一次扫描规模等于全系统目标数，JSON target_list、父任务循环和 broker burst 同步增长；
- 通知规则虽然冻结了创建者团队的 channel/receiver 信息，任务结果却可能是全局统计，存在跨团队汇总语义风险。

短期至少按 `PatchTarget.team` 的规范化查询结果分区，每个团队创建独立 ScanRun，并为每批设置目标上限与 cursor。长期 ScanPolicy 应是显式 scope，而不是 UI 用户最后一次保存的全局单例配置。

### P0：治理链缺少 durable transition intent

这是最优先的可靠性问题。它影响自动重启、安装后验证和未来任何自动步骤；不能通过给 `.delay()` 加 try/except 解决，因为缺口位于数据库事务提交和 broker/子任务创建之间。

验收标准应是：任意位置 kill worker 后，系统最终只能产生一个语义相同的后续步骤，且不会永久丢失；恢复过程不自动重放结果未知的远端副作用。

### P1：风险 API 先计算全库，再做权限过滤

RiskViewSet `_scoped_items` 先调用无参数 `compute_risk_items()`，之后才保留用户可见 target，见 [risk.py:75](../../../server/apps/patch_mgmt/views/risk.py#L75)。`compute_risk_items` 读取所有 binding、requirements 和 snapshots，在主机×要求循环内继续调用 `_compute_remediation`，后者针对每个风险项查询多类 GovernanceTask 与 Host 记录，见 [risk_service.py:258](../../../server/apps/patch_mgmt/services/risk_service.py#L258)。

影响不仅是 O(H×R)：

- 未授权团队的数据仍参与 Python 内存计算；
- 分页发生在聚合之后，page_size 不降低数据库和 CPU 成本；
- 每个风险项的活跃 install/reboot/verify/failed 状态继续触发查询，形成规模化 N+1；
- 三种视角重复使用同一高成本全量结果，无法利用数据库索引和增量投影。

短期把 `visible_target_ids` 作为 query boundary 传入 service，并批量预取所有相关 task/host 状态。中期将 RiskItem 建为受事件更新的读模型，按 `(team, target, patch, baseline_version)` 可索引查询；API 只做过滤、聚合和分页。

### P1：补丁源同步是无租约布尔锁

接口使用条件更新将 `sync_in_progress=False → True`，同步完成 finally 重置，见 [patch_source.py:47](../../../server/apps/patch_mgmt/views/patch_source.py#L47)。WSUS 异步任务如果成功启动也会在 finally 清理，见 [tasks.py:653](../../../server/apps/patch_mgmt/tasks.py#L653)。

但若进程在设置布尔值后、任务执行前退出，或 broker 接受消息后长期丢失，该 source 会永久保持 syncing，删除和再次同步都被阻塞。字段没有 owner、started_at、heartbeat、deadline，也无法区分真正运行和陈旧状态。

应替换为 `PatchSourceSyncRun`：source、mode、requested_by、status、lease token/expiry、cursor、counts、failure reason；Source 只保留 last_success/last_failure/current_run 投影。对同步数据量大的源按页/游标入库，避免请求线程同步拉全量公告。

### P1：基线和评估事实缺少版本

模型注释明确“基线只有当前清单，无历史版本快照”，见 [baseline.py:10](../../../server/apps/patch_mgmt/models/baseline.py#L10)。运行签名可以防止旧结果误写当前状态，却不能恢复历史定义。

这会限制：审计报告、变更影响分析、基线灰度发布、回滚、按时间比较、监管证据导出。应新增不可变 `BaselineVersion`，编辑动作创建新版本而不是原位变更 requirements；HostBinding 指向 effective version，治理计划冻结 version ID。

### P1：执行内核承载过多变化轴

`patch_execution_service.py` 同时包含：

- Linux/Windows 命令构造；
- SSH/WinRM/Ansible/Executor 路由；
- 安装影响 dry-run 与输出解析；
- 主机 claim、heartbeat、结果写回；
- assessment persistence；
- timeout/reconcile；
- 父任务 terminal reducer；
- 自动 reboot/verify 编排。

2,703 行只是症状。真正问题是协议、OS、命令、解析、状态机和链路编排六条独立变化轴交叉。建议在同一 Django app 内形成深模块接口：

```text
PatchExecutionPort.plan(target, requirements, phase) -> CommandPlan
RemoteExecutor.execute(attempt, command_plan) -> TransportOutcome
PatchResultInterpreter.interpret(target_facts, outcome) -> DomainEvidence
GovernanceReducer.apply(work_item, evidence) -> StateTransition + Intents
```

先拆内部 seam 和测试，不要以文件大小为理由直接拆服务。

### P1：日志在单行 TextField 上反复全量追加

`GovernanceTaskHost.log` 是 TextField，`_append_host_log` 使用 `host.log = old + entry` 后保存，见 [governance.py:136](../../../server/apps/patch_mgmt/models/governance.py#L136) 和 [patch_execution_service.py:1058](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L1058)。命令多、输出大时，每次追加都会重写整行，累计写放大接近 O(total_log²)，并扩大主机详情查询与数据库备份。

短期设置单命令与单主机日志字节上限、截断标志和摘要；中期将结构化 command attempt/result 与大文本对象存储分离，数据库只存引用、大小、digest 和预览。

### P2：补丁依赖/替代使用 JSON ID

依赖和 replacement IDs 缺少 FK、唯一、环检测、来源/version 约束。当前规模下读取方便，但源删除、同名 Linux advisory 合并、WSUS supersedence 更新和跨源关系会逐渐形成无法由数据库保护的悬空或冲突边。

中长期改为 `PatchRelation(from_patch, to_patch, relation_type, source_identity, valid_from/to)`，写入时做环与 OS/package-family 校验。迁移阶段可保留 JSON 作为读缓存，但不能继续作为唯一事实。

### P2：PatchTarget 与跨模块执行能力耦合

PatchMgmt 直接导入 Node/CloudRegion、Ansible resolver、S3 helper 和 SystemMgmt 工具。短期可运行，但 NodeMgmt 模型、凭据或区域策略变化会直接穿透 PatchMgmt，测试也需大量 mock 内部实现。

应建立仓内 Port，不必先拆服务：

- `TargetDirectoryPort.resolve(refs, actor)`；
- `ExecutionCapabilityPort.resolve(targets)`；
- `RemoteCommandPort.submit/probe/cancel`；
- `ArtifactStorePort.put/get/delete`；
- `NotificationPort.resolve_authorized_channels/send`。

## 7. 目标架构

- [PatchMgmt 目标架构（Archify HTML）](../diagrams/patch-mgmt-target.architecture.html)
- [PatchMgmt 目标架构源文件](../diagrams/patch-mgmt-target.architecture.json)
- [PatchMgmt 目标架构静态图](../diagrams/patch-mgmt-target.architecture.light.png)

目标结构不是“把一个 app 拆成多个服务”，而是把变化和一致性边界显式化：

```text
Adapter
  → trusted PatchCommand
  → GovernancePlanner（验证、冻结、按 team/region/protocol 分区）
  → BudgetedScheduler（共享预算、分片、lease）
  → GovernanceWorkItem / Attempt
  → ExecutionKernel + protocol adapters
  → TerminalReducer
      ├─ 更新 WorkItem / aggregate
      └─ 同事务写 TransitionOutbox
            → child phases / notification / broker delivery
```

目录侧同时演进为：

```text
SourceSyncRun → Canonical Patch Graph
                         ↓
                  BaselineVersion
                         ↓
                  AssessmentEvidence
                         ↓
                  CurrentCompliance projection
```

核心不变量：

1. 一个 WorkItem 同一时刻只有一个有效 attempt token；
2. 一个 parent + transition kind + target-set 只能生成一个链路 intent；
3. 未知副作用只能核验/确认，不能自动重复执行；
4. 每条治理命令只属于一个可信 team scope；
5. 计划必须冻结 baseline version、patch source identity 与 executor partition；
6. 当前合规只是读模型，不覆盖不可变证据；
7. scheduler 必须有 global/team/region/protocol/target 预算和 lease 回收。

## 8. 优化路线与优先级

| 阶段 | 优先级 | 优化项 | 预期收益 | 验证重点 |
|---|---|---|---|---|
| 0–4 周 | P0 | 父任务 CAS claim；终态同事务写 GovernanceTransitionIntent；唯一键、lease、Beat 重扫 | 消除自动重启/验证永久丢失与重复链路 | 在 terminal commit、child create、broker publish 各位置 kill worker，最终仅有一个后续步骤 |
| 0–4 周 | P0 | 周期扫描按可信团队分区，设置 batch/cursor 和单任务 target 上限 | 消除跨团队任务聚合，控制 broker burst | 两团队隔离、十万目标分片、重复 Beat tick 幂等 |
| 0–6 周 | P1 | 风险 service 接受 scope，批量加载 task/host；权限过滤在查询入口完成 | 降低全库 CPU/内存和 N+1 | 查询数随 page/批次稳定，不随全库团队数线性增加 |
| 0–6 周 | P1 | PatchSourceSyncRun lease/heartbeat/expiry；陈旧同步自动恢复 | 消除永久 syncing | 设置锁后、投递前、执行中 kill worker 的恢复测试 |
| 1–2 月 | P1 | 日志字节预算、结构化 command result、大输出对象存储 | 降低 DB 行写放大与详情载荷 | 最大输出、Unicode、截断、对象缺失和权限测试 |
| 1–3 月 | P1 | 拆分 Planner / Executor Port / Interpreter / Reducer 内部 seam | 降低多协议和状态机改动互相传播 | 按行为 contract 测试每条 seam，不 mock 私有函数链 |
| 2–4 月 | P1 | GovernancePlan、Partition、WorkItem Attempt、共享 Scheduler budget | 可控并发、公平性、故障恢复 | 多 worker 抢占、lease 过期、团队/区域配额、目标互斥 |
| 3–6 月 | P1 | BaselineVersion、AssessmentRun/Evidence、CurrentCompliance 投影 | 可审计、可比较、可回放 | 版本生效、历史重放、投影重建一致性 |
| 3–6 月 | P2 | PatchSourceIdentity 与 PatchRelation 规范化 | 去重与依赖/替代关系可验证 | 多源同公告、源删除、替代环、跨生态冲突 |
| 持续 | P2 | NodeMgmt/SystemMgmt/Executor 依赖经 Port 收口 | 降低跨模块改动传播和测试脆弱性 | contract tests + adapter integration tests |

## 9. 后续设计提醒

### 给开发同学的硬约束

- 不要把 Celery `max_retries` 当成补丁副作用重试策略；先证明命令未开始，结果未知必须核验。
- 不要在终态事务提交后直接追加新的业务步骤；先持久化唯一 intent，再异步投递。
- 不要让 API 的分页参数只裁剪 Python list；权限、过滤和分页必须尽可能下推到查询/读模型。
- 不要把 team 只放在 JSON 快照中作为长期授权事实；command、task、scan run、work item 都要有单一可信 scope。
- 不要用全局 Celery worker 数表达容量；团队、区域、协议和目标互斥是不同预算维度。
- 不要把 `pending_confirmation` 自动解释为 failed 或 retryable；它表示远端事实仍未知。
- 不要把 CurrentCompliance 当历史证据；投影可以重建，证据必须不可变。
- 不要继续向 `patch_execution_service.py` 添加新协议分支；新执行通道先实现 RemoteExecutor contract。
- 不要直接合并 PatchTarget 和 JobMgmt Target；先抽共享能力 Port，再用真实重复度决定数据模型归属。
- 所有批量入口都必须给出最大目标数、分片策略、deadline、输出预算、幂等键和取消语义。

### 新增执行通道前必须回答

1. 如何解析可信 actor/team，调用方能否覆盖？
2. 目标能力如何分区，混合 OS/区域/协议是拒绝还是拆分？
3. WorkItem/Attempt 的唯一键、claim、lease、heartbeat 是什么？
4. broker 重复投递时是否会重复远端副作用？
5. worker 在命令提交前、提交后、结果写回前退出时如何恢复？
6. 如何证明远端命令未开始，何时必须进入核验/人工确认？
7. stdout/stderr、包列表、dry-run evidence 的最大字节数和保留期是什么？
8. 终态与后续步骤/通知是否在同一事务形成 durable intent？
9. 取消是“停止派发”“请求远端终止”还是“已证明终止”？状态是否区分？
10. 历史基线版本、补丁来源身份和评估证据能否重放当时判定？

## 10. 本轮不建议做的事

- 不因单文件较大立即拆 PatchMgmt 微服务；先收敛事务边界和内部深接口。
- 不删除现有 GovernanceTaskHost、execution token、reconcile 和通知 delivery 机制；它们是可复用基础。
- 不用缓存掩盖 `compute_risk_items()` 的全库计算；先让 scope 成为 service 输入并消除逐项查询。
- 不把自动链路失败简单标记成父任务失败；父任务事实和后续 transition delivery 是两个独立、可恢复的状态。
- 不以“最终 Watchdog 会失败”替代可靠投递；失败收敛不能恢复缺失的业务意图。

## 11. 验证说明

三份 Archify 交付物均通过 showcase 验证：9/9 检查、0 composition errors、0 warnings。HTML 还通过 1440×900、1600×1000、1920×1080、2048×1320 的 light containment 检查，并人工检查了最小 light 与最大 dark 截图；未发现节点遮挡、路线歧义、卡片溢出或不可读文本。

</details>
