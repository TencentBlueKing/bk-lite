# OpsPilot 监控策略改走 OpenAPI

Status: implemented

## Problem Statement

运维人员在 OpsPilot 里改监控策略时，模型还在调用内置 `monitor_*` 策略工具。这些工具经 `apps.rpc.monitor` 访问策略管理。监控查询已经改走 OpenAPI HTTP。策略工具继续留在目录、技能模板和已保存技能上，模型会同时看到两套入口。无人值守会话以前靠隐藏策略写工具挡住修改。HTTP 工具留下之后，这层隐藏挡不住保存。

## Solution

监控策略管理经八个新的 `monitor/policy-admin` 网关路径暴露。它们包装现有 NATS 处理函数。OpsPilot 对话通过现有 HTTP 工具查询、预览和保存。预览成功后，对话记下 `PolicyDraft`。保存时会话写入预览返回的 `confirm_token`，再出示现有确认卡。选项仍是「确认执行」和「取消」。用户确认后才发出保存请求。无人值守和企业微信机器人会话可以查询，不能预览或保存。其它令牌直接调用网关时不经过确认卡，保存仍须自带 `confirm_token`。监控内置工具从目录、模板和已保存技能中删除。MLOps 继续使用 `tools/monitor/utils.py` 里的身份辅助函数。

## User Stories

1. As a 运维人员, I want 模型用我的当前组织查询策略组、单策略和可用指标, so that 它改策略前看到的范围和页面一致。
2. As a 运维人员, I want 保存前先看到这次修改的摘要并确认, so that 模型不能在我没确认时改策略。
3. As a 运维人员, I want 确认卡选项仍是确认执行和取消, so that 现有确认解释器能认出这次回复。
4. As a 运维人员, I want 无人值守和企业微信机器人会话不能改策略, so that 没人在场时策略不会被改掉。
5. As a 运维人员, I want 技能目录不再出现监控内置工具, so that 查询和改策略都走同一个 HTTP 工具。
6. As an 外部调用方, I want 继续用自己的令牌预览和保存，并自己带上 `confirm_token`, so that 对话里的确认卡不会改变现有接入。

## Implementation Decisions

### 数据形状

一次修改是 `PolicyChange`：`{action, payload}`。对话另外持有 `PolicyDraft`，里面有这次的 action、规范化 payload、`confirm_token` 和摘要。草稿存活 600 秒。

### 网关路径

已发布的 `GET monitor/policies` 和 `GET monitor/policy-groups` 不改。新路径如下。

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET | `monitor/policy-admin/groups` | `strategy_list-View` |
| GET | `monitor/policy-admin/group` | `strategy_list-View` |
| GET | `monitor/policy-admin/standalone-policies` | `strategy_list-View` |
| GET | `monitor/policy-admin/standalone-policy` | `strategy_list-View` |
| GET | `monitor/policy-admin/instance-policy` | `strategy_list-View` |
| GET | `monitor/policy-admin/condition-metrics` | `strategy_list-View` |
| POST | `monitor/policy-admin/preview` | `strategy_list-Add,strategy_list-Edit,strategy_list-Delete` |
| POST | `monitor/policy-admin/apply` | `strategy_list-Add,strategy_list-Edit,strategy_list-Delete` |

`permission_app` 是 `monitor`。写路径的逗号权限是或关系。NATS 仍检查该动作对应的菜单。处理函数用 `_monitor_actor(user_info, team)` 调用现有策略管理函数。成功时解开 NATS 的 `data`。失败字典原样返回，由网关映射为业务拒绝。组列表不要求 `monitor_object_id`。每页最多 50 条。不包装控制台 ViewSet。不新增策略组成员列表。

八个路径都进入内置令牌指定接口名单。`POST monitor/policy-admin/apply` 进入确认名单。预览不进确认名单。

### 对话约束

HTTP 工具在作业约束之后执行策略约束。不能提问的会话拒绝预览和保存，错误文案是「当前会话不能修改监控策略」。没有匹配草稿时，保存返回「请先预览这次策略修改」。匹配草稿时，会话覆盖模型带来的令牌，并把确认问题设成预览摘要。确认卡选项是「确认执行」和「取消」。不使用「确认保存」。

### 删除

监控工具从 `TOOL_MODULES` 撤下，并进入退役名单。技能改写丢掉监控工具并补上 HTTP 工具。`BUILTIN_MONITOR_TOOL_ID = -6` 留下，用来识别旧技能。`tools/monitor/policies.py` 删除。`tools/monitor/utils.py` 留给 MLOps 身份辅助函数。`call_monitor_rpc` 不再被生产代码调用，并从该模块移除。`GET monitor/metrics/range` 的缓存留给 MLOps。

## Testing Decisions

测试观察网关状态、组织隔离、确认卡、是否发出请求，以及目录里还有没有监控工具。

- 每个新路径有双租户测试，并登记到 `tenant_coverage.py`。
- 对话测试覆盖预览后出确认卡、确认后带上会话写入的令牌、无人值守和企业微信拒绝预览与保存、未预览不能保存。
- 锁定测试要求保存同时出现在指定接口名单和确认名单，预览出现在指定接口名单且不在确认名单。
- 目录、模板和技能改写测试确认监控工具不再被发现、初始化或挂到技能上。MLOps 仍在。

## Out of Scope

- 不改 `GET monitor/policies` 和 `GET monitor/policy-groups`。
- 不包装控制台 ViewSet。
- 不把 MLOps 做成网关接口。
- 不处理 `ops_analysis_dashboard`。
- 不实现 PolicyDesk 或 PolicyChangeTicket。
