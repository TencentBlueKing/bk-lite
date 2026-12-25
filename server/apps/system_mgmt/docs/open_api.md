# 系统管理开放接口

统一网关前缀为 `/openapi/v1/system-mgmt/`。网关提供调用人和组织身份。外部调用方可从 `GET /openapi/v1/_docs` 获取字段说明及请求样例。

| 方法 | 路径 | 权限与用途 |
|---|---|---|
| GET | `users` | `user_group-View`。分页查询授权用户。按 ID、用户名、用户名集合、关键词查询时只能使用其中一种条件。 |
| GET | `groups` | `user_group-View`。分页查询可见组织。不可见的上级组织 ID 返回空值。 |
| GET | `notification-channels` | `channel_list-View`。分页查询可投递的渠道及其接收人类型、参数和可用状态。 |
| POST | `notification-channels/send` | `channel_list-Edit`。按渠道 ID 和类型投递消息，成功时 `delivery_code` 为 `delivered`。 |
| GET | `openapi-catalog` | 返回当前调用人有权使用的内置工具清单 `endpoints`。范围受内置名单限制，不返回目录接口本身。 |

三个分页目录都接受 `page`（从 1 开始）和 `page_size`（兼容默认 200，最大 500）。`group_id` 须在授权范围内，`include_children=true` 只包含有权访问的下级。响应 `data` 包含 `count`、`page`、`page_size` 和 `items`，原有 `results` 与 `items` 内容相同。

内置工具目录先按调用权限过滤，再按内置名单的固定顺序分页。传入 `page` 或 `page_size` 即启用分页，页码默认 1，每页默认 20 条，最多 500 条。返回的 `count` 是可调用接口总数，`items` 和 `endpoints` 均只包含当前页，同时返回 `page` 和 `page_size`。两个参数都省略时兼容原响应，仅返回完整的 `endpoints`。

投递前读取渠道的 `recipient_mode` 和 `send_parameters`。一次提交 1 到 100 个不重复的接收人。渠道配置和凭据不对外返回。投递接口没有请求去重保证，超时请先核实渠道记录。
