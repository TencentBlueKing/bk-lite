# 节点管理开放接口

统一网关前缀为 `/openapi/v1/node/`。API 令牌绑定的组织不自动包含子组织。云区域是共享目录，调用仍需绑定组织。请求字段及示例见网关 `GET /openapi/v1/_docs`。

| 方法 | 路径 | 权限 | 返回内容 |
|---|---|---|---|
| GET | `cloud-regions` | `cloud_region_list-View` | 云区域分页目录 |
| GET | `nodes` | `cloud_region_node-View` | 当前组织节点和组件状态分页列表 |
| GET | `nodes/detail` | `cloud_region_node-View` | 按 `node_id` 查询一个节点，越权按不存在处理 |
| GET | `packages` | `cloud_region_node-Edit` | 可安装的控制器、采集器安装包分页目录 |
| POST | `controllers/install` | `cloud_region_node-Edit` | 远程安装任务的 `task_id` |
| POST | `controllers/install-command` | `cloud_region_node-Edit` | 供目标主机手工执行的 `command` |
| GET | `install-tasks` | `cloud_region_node-Edit` | 指定安装任务中可见目标的进度 |
| POST | `collectors/install` | `cloud_region_node-OperateCollector` | 采集器安装任务的 `task_id` |
| POST | `collectors/operate` | `cloud_region_node-OperateCollector` | 进程启停、重启或组件下发开关任务的 `task_id` |
| POST | `collectors/uninstall` | `cloud_region_node-OperateCollector` | 采集器卸载任务的 `task_id` |
| POST | `configurations/bind` | `cloud_region_node-EditMainConfiguration` | 绑定的节点 ID 列表与配置 ID |

分页目录和节点列表接受 `page`（从 1 开始）、`page_size`（默认 20，最大 500）和 `keyword`。成功响应的 `data` 包含 `count`、`page`、`page_size`、`items`。

收到任务号仅表示受理。安装任务用 `GET /openapi/v1/node/install-tasks?task_type=controller&task_id=7` 查询，采集器安装改用 `task_type=collector`。返回的 `items` 对应一次安装中的可见目标。安装凭据和安装命令不得写入调用方日志。操作接口没有请求去重保证，超时后请先核实目标状态。
