# 02 — NATS 查询采集器是否已导入包

GitHub: https://github.com/TencentBlueKing/bk-lite/issues/7395

Status: done

Blocked by: None

**What to build:** 节点管理提供内部 NATS 方法，按采集器名称返回是否存在、是否已导入探针包。监控中心通过 RPC 调用，不直连节点管理表或 HTTP。不复用空实现的 `collector_list`。

- [ ] 入参为采集器名称列表；同名多 OS/架构时，任一 `imported_package_version` 非空即 `has_imported_package=true`
- [ ] 找不到该名称时 `found=false` 且 `has_imported_package=false`
- [ ] NodeMgmt RPC 客户端原样转发方法名和参数
- [ ] 现有 `collector_list` 仍返回空列表，行为不变
