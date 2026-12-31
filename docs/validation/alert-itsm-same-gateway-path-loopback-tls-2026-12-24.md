# 告警转工单同网关改路径与回环 TLS 测试报告

> 执行日期：2026-12-24
>
>
> 分支：`feature_windyzhao`
>
> 环境：本机 sqlite 单测；实验室主机 `https://10.10.41.149`，组织 Default（team id 1）。

## 1. 结论

本次修改覆盖两件事：同一网关只改 API 路径时，已有工单也可以保存并改绑 `instance_id`；容器回环访问内部网关时，TLS 按用户填写的公开主机名校验证书。

2026-12-24 17:26 起重新执行：

- ITSM 相关 pytest **180 passed**，耗时 65.19s。命令见第 2 节。
- 149 真实场景 **L1 到 L14 全部通过**。工单 `SQ2026102800000002` 详情可读，状态 `running` / `處理中`，`sync_error` 为空，最近同步 `2026-12-24 09:24:01.458865+00:00`。
- 本轮没有改保存配置，也没有新建或删除规则。

仍未闭环的相邻问题不在本次两处修改范围内：失败通知接收人为空；规则 `场景48转工单映射` 最近建单失败，执行 12 为 `config_error`「请选择允许传递的告警字段」，执行 13 为 `failed`「ITSM 拒绝请求，请检查表单及连接权限」。149 上的修复是热替换明文源码，容器重建后会丢失。

## 2. 环境与命令

| 项目 | 实际值 |
|---|---|
| 本机单测 | `cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/alerts/tests/test_itsm_client.py apps/alerts/tests/test_itsm_integration_views.py apps/alerts/tests/test_itsm_mapping_fields.py apps/alerts/tests/test_itsm_sync.py apps/alerts/tests/test_itsm_service.py apps/alerts/tests/test_itsm_integrity.py apps/alerts/tests/test_itsm_event_to_ticket.py apps/alerts/tests/test_itsm_draft_connection.py apps/alerts/tests/test_itsm_views.py --no-cov` |
| 单测结果 | `180 passed in 65.19s` |
| 149 容器 | `compose-server-1`，Up 26 hours (healthy) |
| 149 补丁 | `client.py` 含 `assert_hostname`，284 行；`integration.py` 含 `_same_gateway`，193 行 |
| 149 当前地址 | `https://10.10.41.149/openapi/v1/itsm/openapi/v1` |
| 回环改写 | `https://traefik/openapi/v1/itsm/openapi/v1/ticket/list/` |
| 当前实例标识 | `itsm:d7883474eb051df227af2e7195dd63ae0d05431075398f39dbac97bdfe56abfc` |
| 149 场景脚本 | 容器内 Django 检查，只打印状态，不打印令牌、证书或响应正文 |

本轮 UI 没有重新打开全局配置页和告警详情页。Chrome 当时停在 GitHub 页面，地址栏跳转没有落到 149。上一轮已看到全局配置为已启用、令牌已配置、地址为新路径；本轮以 149 后端检查为准。

## 3. 本次修改覆盖的全部场景

### 3.1 回环 TLS

| 编号 | 场景 | 覆盖方式 | 结果 | 证据 |
|---|---|---|---|---|
| A1 | 回环且保存了 CA 时，按配置的公开 IP 校验证书主机名 | 单测 | 通过 | `test_loopback_with_saved_ca_checks_the_configured_hostname`，`assert_hostname == "10.10.41.149"` |
| A2 | 非回环请求不改证书主机名校验 | 单测 | 通过 | `test_non_loopback_does_not_override_certificate_hostname` |
| A3 | 回环时使用配置里的 DNS 名，并按 `urlsplit` 转成小写 | 单测 | 通过 | `test_loopback_hostname_check_uses_configured_dns_name`，断言 `itsm.example` |
| A4 | 回环且未保存 CA 时，仍钉住配置主机名，`verify` 可为 False | 单测 | 通过 | `test_loopback_without_ca_still_pins_configured_hostname` |
| A5 | 真实 TLS：证书 SAN 等于配置主机名时连接成功 | 单测，本地 HTTPS | 通过 | `test_loopback_ca_accepts_certificate_for_configured_host` |
| A6 | 真实 TLS：证书 SAN 是其他主机名时失败 | 单测，本地 HTTPS | 通过 | `test_loopback_ca_rejects_certificate_for_another_host`，错误含 TLS |
| A7 | 真实 TLS：证书 SAN 等于配置 IP 时连接成功 | 单测，本地 HTTPS | 通过 | `test_loopback_ca_accepts_certificate_for_configured_ip` |
| A8 | 真实 TLS：证书 SAN 是其他 IP 时失败 | 单测，本地 HTTPS | 通过 | `test_loopback_ca_rejects_certificate_for_another_ip`，错误含 TLS |
| A9 | 149 上回环到 `traefik` 且不改主机名时，原 TLS 失败模式仍在 | 真机 | 通过 | L7，`ssl_error` |
| A10 | 149 上带修复后的 `ItsmClient.test_connection` 成功 | 真机 | 通过 | L4，`connected` |

### 3.2 同一网关改路径

| 编号 | 场景 | 覆盖方式 | 结果 | 证据 |
|---|---|---|---|---|
| B1 | 已有工单时，同一网关改路径可保存，并改绑 `instance_id` | 单测 | 通过 | `test_same_gateway_path_change_rebinds_existing_tickets` |
| B2 | 改绑后旧实例标识被拒绝，工单可再次同步 | 单测 | 通过 | `test_same_gateway_path_change_lets_existing_ticket_sync_again` |
| B3 | 没有工单、令牌留空时，探测打到新路径并沿用旧令牌 | 单测 | 通过 | `test_same_gateway_path_change_without_tickets_reuses_saved_token` |
| B4 | 默认 HTTPS 端口 `:443` 和主机名大小写视为同一网关 | 单测 | 通过 | `test_same_gateway_treats_default_https_port_and_host_case_as_same_target` |
| B5 | 已有工单时改端口仍拒绝 | 单测 | 通过 | `test_different_port_is_still_blocked_when_tickets_exist` |
| B6 | 同一网关改路径允许 `running` 在途执行 | 单测 | 通过 | `test_same_gateway_path_change_allows_in_flight_execution[running]` |
| B7 | 同一网关改路径允许 `unknown` 在途执行 | 单测 | 通过 | `test_same_gateway_path_change_allows_in_flight_execution[unknown]` |
| B8 | `unknown` 在途时换到其他主机仍拒绝 | 单测 | 通过 | `test_different_host_still_blocks_unknown_execution` |
| B9 | 未绑定工单号的行也会改绑，其他团队不受影响 | 单测 | 通过 | `test_same_gateway_path_change_rebinds_unlinked_rows_and_leaves_other_team` |
| B10 | 地址未变时，工单 `instance_id` 保持不变 | 单测 | 通过 | `test_unchanged_url_keeps_ticket_instance_id` |
| B11 | 停用状态下同一网关改路径仍改绑工单 | 单测 | 通过 | `test_disabled_same_gateway_path_change_still_rebinds_tickets` |
| B12 | 同一网关改路径时可以同时轮换令牌 | 单测 | 通过 | `test_same_gateway_path_change_can_rotate_token` |
| B13 | 路径可以改回去，并再次改绑到原实例标识 | 单测 | 通过 | `test_same_gateway_path_can_change_back_and_rebind_again` |
| B14 | 测试连接草稿接受同一网关新路径，并沿用旧令牌 | 单测 | 通过 | `test_connection_probe_accepts_same_gateway_path_draft` |
| B15 | 同一网关探测失败时不保存、不改绑 | 单测 | 通过 | `test_failed_same_gateway_probe_does_not_rebind_tickets` |
| B16 | 已有工单时，测试连接草稿换到其他主机仍拒绝，且不发 HTTP | 单测 | 通过 | `test_connection_probe_still_blocks_different_host_when_tickets_exist` |
| B17 | 同一网关改路径时可以同时轮换 CA | 单测 | 通过 | `test_same_gateway_path_change_can_rotate_ca` |
| B18 | 没有工单时换到其他主机仍须重新提供令牌 | 单测 | 通过 | `test_different_host_without_tickets_still_requires_new_token` |
| B19 | 已有工单时换到其他主机仍拒绝，旧令牌不发往新目标 | 单测 | 通过 | `test_new_target_never_receives_old_token_and_existing_tickets_keep_target` |
| B20 | 149 当前地址与 `:443` 视为同一网关 | 真机 | 通过 | L12 |
| B21 | 149 已有工单时，校验层仍拒绝换到其他主机，且不保存 | 真机 | 通过 | L13 |
| B22 | 149 原有 9 条关联都绑到新实例标识 | 真机 | 通过 | L9，`count=9 hashes=1` |

### 3.3 149 真实环境

| 编号 | 场景 | 结果 | 证据 |
|---|---|---|---|
| L1 | 保存地址为新路径 | 通过 | `https://10.10.41.149/openapi/v1/itsm/openapi/v1` |
| L2 | 集成启用且令牌已配置 | 通过 | `enabled=True token_configured=True` |
| L3 | CA 仍保留 | 通过 | `ca_len=1122` |
| L4 | 当前配置连接测试 | 通过 | `connected` |
| L5 | 旧路径已不存在 | 通过 | `http=404` |
| L6 | 新路径认证后可访问 | 通过 | `http=200` |
| L7 | 回环到 traefik 且不改主机名时 TLS 失败 | 通过 | `ssl_error` |
| L8 | 已绑定工单详情可同步 | 通过 | `status=running label=處理中`，单号 `SQ2026102800000002` |
| L9 | 原有九条关联都绑到新实例标识 | 通过 | `count=9 hashes=1` |
| L10 | 工单同步错误为空 | 通过 | `sync_error=''`，`last_synced_at=2026-12-24 09:24:01.458865+00:00` |
| L11 | 最近同步发生在修复之后 | 通过 | 检查时 `age_seconds=169` |
| L12 | 当前地址与默认 443 视为同一网关 | 通过 | `same_gateway` |
| L13 | 已有工单时更换其他主机仍被拒绝 | 通过 | 返回「此集成已有工单或在途建单，不能更换目标地址；可以更新令牌和证书」 |
| L14 | 新地址可读取服务目录 | 通过 | `service_count=7` |

补充快照，不计入 L1 到 L14：

- 当前团队共 10 条 `alerts_itsm_ticket`，全部是新实例标识。
- 第 10 条没有 `ticket_id`，告警 `ALERT-CE8544DE32DB4E73A63668AF2155CDBA`，是后续建单尝试留下的行，不是改绑失败。
- 规则 2 `场景48转工单映射` 仍为启用。
- `failure_notification` 为空。

## 4. 本轮未纳入通过结论的事项

| 事项 | 实测 |
|---|---|
| 失败通知 | `failure_notification` 为空。此前页面提示「失败通知接收人或渠道未配置，或不在关联团队内」。 |
| 新建工单 | 执行 13 `failed`「ITSM 拒绝请求，请检查表单及连接权限」；执行 12 `config_error`「请选择允许传递的告警字段」。连接测试和服务目录已通过，建单表单或字段映射仍失败。 |
| 热补丁 | 149 容器内是明文热替换。重建 `compose-server-1` 会回到原来的加密文件。 |
| UI 复测 | 本轮没有重新打开 149 页面。 |

## 5. 代码与测试落点

- `server/apps/alerts/itsm/client.py`：回环时设置 `assert_hostname` 为配置 URL 的主机名。
- `server/apps/alerts/itsm/integration.py`：同一网关判断、探测沿用旧令牌、保存后改绑 `AlertItsmTicket.instance_id`。
- `server/apps/alerts/tests/test_itsm_client.py`：A1 到 A8。
- `server/apps/alerts/tests/test_itsm_integration_views.py`：B1 到 B18。
- [历史记录 alert-itsm-ticket](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/alert-itsm-ticket/spec.md)：同一网关改路径和回环 CA 主机名校验。
