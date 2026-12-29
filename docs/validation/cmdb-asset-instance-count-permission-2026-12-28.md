# CMDB 资产实例数量权限复现与修复后验收

> 执行日期：2026-12-28
>
> 规格：`specs/changes/cmdb-asset-instance-count-permission/spec.md`
>
> 测试方案：`specs/changes/cmdb-asset-instance-count-permission/test-plan.md`

第 1 到第 8 节是修复前复现。第 9 节起是修复后验收。

## 1. 修复前结论

点名授权用户 `p3981311_u1` 打开资产页时，左侧主机数量是 13，列表是 2。同一用户的计数接口返回主机 13、MySQL 8、交换机 4，列表分别是 2、0、0。

隐藏空模型、资产总览、检索页、模型管理和移动端目录都消费同一份未过滤计数。创建人实例会进入列表，计数仍按组织总量增加。其他组织主机和子组织主机仍受组织边界限制。模块审计员看到当前组织总量，计数与列表一致，写操作返回 403。

修复前页面截图：

- 资产页：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28.png`
- 隐藏空模型：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-hide-empty.png`
- 资产总览：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-overview.png`
- 检索页：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-search.png`
- 模型管理：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-management.png`
- 移动端主机：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-mobile.png`

## 2. 修复前环境

| 项目 | 实际值 |
|---|---|
| Web 页面 | `http://127.0.0.1:3000`，代理到 `8015` |
| 移动端页面 | `http://127.0.0.1:3003`，`BK_SERVER_DEV_URL=http://127.0.0.1:8015` |
| 接口 | `127.0.0.1:8015`，当前工作区 `feature_windyzhao`，现网 PostgreSQL |
| 单元测试 | `.worktrees/p398_1311-master`，`upstream/master` `428b0f4220`，测试库 `localhost:55432` |
| 进程内统计 | master 代码直连现网图库 `cmdb_graph` |
| 组织 | `current_team=1`，`include_children=0` |
| 点名主机 | `172.18.0.18[default]`、`172.18.0.1[default]` |

`8011` 是 PyCharm 调试进程，请求无响应。这次页面改走新起的 `8015`。`.env.local` 仍指向 `8011`。按原命令重启 `3000` 会回到 `8011`。

## 3. 修复前页面

用户 `p3981311_u1`，规则只点名上述 2 台主机。打开 `/cmdb/assetData?modelId=host&classificationId=host_manage`。2026-12-28 18:05 复核结果如下。

| 位置 | 实际值 |
|---|---|
| 左侧主机 | `(13)` |
| 左侧 MySQL | `(8)` |
| 左侧交换机 | `(4)` |
| 主机列表 | 2 行，分页显示「共 2 项」 |
| 列表名称 | `172.18.0.18[default]`、`172.18.0.1[default]` |

### 3.1 隐藏空模型

开关切到「隐藏空模型」后，数量为 0 的模型消失。`主机 (13)`、`MySQL (8)`、`交换机 (4)` 仍在树上。列表仍是「共 2 项」。隐藏逻辑只看未过滤计数是否大于 0，所以无权但组织内有实例的模型不会被藏掉。测完后开关已恢复为「显示空模型」。

### 3.2 资产总览、检索页、模型管理

同一用户打开这三页，数字与未过滤计数一致。

| 页面 | 实际值 |
|---|---|
| `/cmdb/assetOverview` | 主机 13，MySQL 8，交换机 4 |
| `/cmdb/assetSearch` 分类入口 | 逻辑主机 15，数据库 13，网络设备 109，K8S 431，阿里云 811，VMware 42 |
| `/cmdb/assetManage/management` | 主机 13，MySQL 8 |

检索页分类数字是该分类下各模型 `model_inst_count` 的合计。

### 3.3 移动端目录

`p3981311_u1` 打开 `http://127.0.0.1:3003/assets` 的「全部资产」。

| 位置 | 实际值 |
|---|---|
| 逻辑主机分类 | 15 |
| 数据库分类 | 13 |
| 网络设备分类 | 109 |
| 主机模型 | `· 13`，列表只有上述 2 台点名主机 |
| MySQL 模型 | `· 8`，列表显示「当前模型暂无资产」 |
| 交换机模型 | `· 4`，列表显示「当前模型暂无资产」 |

## 4. 修复前接口

`GET /api/v1/cmdb/api/instance/model_inst_count/` 对 `POST /api/v1/cmdb/api/instance/search/`。2026-12-28 在 `8015` 复核。

| 用户 | 授权 | 主机计数 / 列表 | MySQL 计数 / 列表 | 交换机计数 / 列表 |
|---|---|---|---|---|
| admin | 管理员 | 13 / 13 | 8 / 8 | 4 / 4 |
| `p3981311_u1` | 点名 2 台 UUID | 13 / 2 | 8 / 0 | 4 / 0 |
| `p3981311_u1n` | 按实例名点名 | 13 / 0 | 8 / 0 | 4 / 0 |
| `p3981311_u2` | 主机条件授权 | 13 / 0 | 8 / 0 | 4 / 0 |
| `p3981311_u3` | 主机全部，MySQL 和交换机无实例 | 13 / 13 | 8 / 0 | 4 / 0 |
| `p3981311_u4` | 无数据规则 | 13 / 13 | 8 / 8 | 4 / 4 |
| `p3981311_aud` | 模块审计员 | 13 / 13 | 8 / 8 | 4 / 4 |

`p3981311_u1n` 的规则按实例名保存。列表按 `inst_uuid` 过滤，所以列表是 0。

`p3981311_u2` 在运行中的 `feature_windyzhao` 上列表是 0，因为这份代码没有条件授权。master 进程内调用返回主机列表 `adv-host-linux-test`、`adv-host-linux-prod`，计数仍是 13。

`p3981311_aud` 打开 `include_children=1` 后，主机、MySQL、交换机仍是 13 / 13、8 / 8、4 / 4。该用户创建主机返回 403「权限不足」。

### 4.1 创建人、其他组织、子组织

临时主机测完后已删除。2026-12-28 18:04 复核：三台临时主机 GET 都是 404。组织 1 管理员主机回到 13 / 13。组织 2 主机回到 1，名称 `owner-drill-enriched`。组织 7 和 8 的主机列表回到 0。

| 场景 | 实际值 |
|---|---|
| `p3981311_u1` 创建 `p3981311-creator-host` | 创建人是 `p3981311_u1`，组织 `[1]`。u1 主机计数 14，列表 3，含创建人主机和两台点名主机。管理员组织 1 计数和列表都是 14 |
| 管理员在组织 `[2]` 创建 `p3981311-other-org-host` | 组织 1 管理员主机仍是当时的 14。组织 2 看到 2 台：`owner-drill-enriched`、`p3981311-other-org-host` |
| 管理员在组织 `[8]` 创建 `p3981311-child-org-host` | 组织 7、`include_children=0`：主机计数空，列表 0。组织 7、`include_children=1`：计数 1，列表 1。组织 8：计数 1，列表 1 |

`p3981311_u1` 在组织 1 打开 `include_children=1` 后，主机仍是计数 13、列表 2。组织 1 没有子组织。

## 5. 修复前单元测试

2026-12-28 在 master worktree 的 `server/` 下重跑：

```bash
env -u DB_ENGINE DB_ENGINE=postgresql DB_NAME=bklite DB_USER=postgres \
  DB_HOST=localhost DB_PORT=55432 \
  pytest apps/cmdb/tests/test_instance_count_permission.py --no-cov --reuse-db -v
```

结果：`4 failed, 7 passed`，耗时 5.62s。

通过：父模块仍读成组织全权限；host 叶子保留点名 UUID；模块分组保留各模型叶子；条件叶子保留条件行；无规则保持组织口径；管理员保持组织口径；许可公共计数不按用户裁剪。

失败：

| 用例 | 实际 | 期望 |
|---|---|---|
| 点名授权计数等于列表 | 计数 10 | 列表 3 |
| 条件授权计数等于当前命中加创建人 | 计数 10 | 列表 3 |
| 单模型全部授权不放大其他模型 | MySQL 计数 1 | 0 |
| 仪表盘统计使用过滤后数量 | `instance_count` 12 | 3 |

这 4 条失败是修复前的预期红灯。

同日在同一 worktree 重跑现有回归：

```bash
pytest apps/cmdb/tests/test_permission_util.py \
  apps/cmdb/tests/test_context_permission.py \
  apps/cmdb/tests/test_condition_match.py \
  apps/cmdb/tests/test_instance_views.py \
  --no-cov --reuse-db
```

结果：`109 passed`，耗时 25.02s。

## 6. 修复前统计入口

运营分析 HTTP 数据源连 `tls://nats:4222`，本机解析不到 `nats`，返回 500。下面是 2026-12-28 用 master 代码对现网图库的进程内调用。受限用户与管理员数字相同。

| 入口 | admin | `p3981311_u1` |
|---|---|---|
| `get_cmdb_statistics.instance_count` | 1439 | 1439 |
| `get_classification_instance_counts` 的 `host_manage` | 15 | 15 |
| `get_classification_model_instance_counts` 的主机 | 13 | 13 |
| `get_model_inst_statistics` 的主机 | 13 | 13 |
| 许可公共 `model_inst_count` 的主机 | 15 | 15 |
| `get_room_device_type_distribution` | 交换机 1，物理服务器 1 | 相同 |
| `get_room_rack_capacity` summary | 机柜 1，设备 2，已用 U 1 | 相同 |
| `get_room_active_alarms` coverage | 未监控 2 | 相同 |
| `get_cloud_region_resource_counts` | IP 1，MySQL 2，应用 2，主机 10 | 相同 |

许可公共计数的主机是 15。组织口径主机是 13。公共计数按设计不套用户数据权限，也不套当前组织。

`get_region_options` 返回空列表，所以 `get_region_resource_overview` 没有可比较的地区数量。

`get_directory_mail_summary` 和 `get_directory_mail_runtime_gaps` 的相关模型本身是 0，分不出权限过滤。

## 7. 相邻入口

这些入口留到后续单。本单只记录修复前现状。

`POST /api/v1/cmdb/api/instance/fulltext_search/stats/`，查询词 `default`。`p3981311_u1`、`u1n`、`u2`、`u3`、`u4` 都返回总数 1439，主机 13。

`POST /api/v1/cmdb/api/instance/fulltext_search/`：

| 查询词 | `p3981311_u1` | admin |
|---|---|---|
| `adv-host` | 3 台：`adv-host-win-prod`、`adv-host-linux-test`、`adv-host-linux-prod` | 相同 3 台 |
| `owner-drill` | `owner-drill-enriched`、`owner-drill-empty`、`owner-drill-windy` | 相同 3 台 |
| `default` | 总数 1439，主机含未授权主机 | 相同 |

`POST /api/v1/cmdb/api/instance/fulltext_search/by_model/`，`model_id=host`，查询词 `default`。`p3981311_u1` 和 admin 都返回 `total` 13，名称列表相同，含未授权主机。

master 进程内调用 `query_cmdb_instances(model_id="host")`。admin 和 `p3981311_u1` 都返回 `count` 13，名称含未授权主机。`query_cmdb_model_counts(model_id="host")` 对两个用户都返回 `model_count` 1，这个字段统计的是模型个数。

监控告警分发没有调用。

## 8. 修复前仍未测

- 客户现场 112 对 2
- 修复后的第 4 节验收
- 运营分析 HTTP 数据源。本机解析不到 `nats`
- `get_region_resource_overview` 的有效地区。现网没有 region 选项
- 监控告警分发

## 9. 修复后结论

`p3981311_u1` 打开资产页时，左侧主机数量是 2，列表是「共 2 项」。同一用户的计数接口主机为 2，MySQL 和交换机缺省为 0，列表分别是 2、0、0。未授权模型数量为 0。隐藏空模型后树上只剩主机。

资产总览、检索页、模型管理和移动端目录都吃到过滤后的计数。创建人实例同时进入计数和列表。其他组织主机和子组织主机仍受组织边界限制。模块审计员看到当前组织总量，写操作返回 403。

运营分析 HTTP 仪表盘仍因本机解析不到 `nats` 返回 500。同一授权下的进程内统计已经按过滤后数量返回。

修复后页面截图：

- 资产页：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-postfix-asset.png`
- 显示空模型：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-postfix-show-empty.png`
- 隐藏空模型：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-postfix-hide-empty.png`
- 资产总览：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-postfix-overview.png`
- 检索页：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-postfix-search.png`
- 模型管理：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-postfix-management.png`
- 移动端目录：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-postfix-mobile.png`
- 移动端主机：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-postfix-mobile-host.png`
- 运营分析仪表盘：`docs/validation/cmdb-asset-instance-count-permission-2026-12-28-postfix-dashboard.png`

## 10. 修复后环境

| 项目 | 实际值 |
|---|---|
| Web 页面 | `http://127.0.0.1:3000`，`NEXTAPI_URL=http://127.0.0.1:8016` |
| 移动端页面 | `http://127.0.0.1:3003`，`BK_SERVER_DEV_URL=http://127.0.0.1:8016` |
| 接口 | `127.0.0.1:8016`，worktree `.worktrees/p398_1311-master`，分支 `fix/p398_1311-instance-count-permission`，现网 PostgreSQL |
| 单元测试 | 同一 worktree，测试库 `localhost:55432` |
| 进程内统计 | 修复后 worktree 代码直连现网图库 |
| 组织 | `current_team=1`，`include_children=0` |

`8014` 和 `8015` 仍在，但不作为修复后证据。`8015` 仍跑未修复的 `feature_windyzhao`。

## 11. 修复后页面

用户 `p3981311_u1`。2026-12-28 18:50 在原资产页复核。

| 位置 | 实际值 |
|---|---|
| 左侧主机 | `(2)` |
| 左侧 MySQL | `(0)` |
| 左侧交换机 | `(0)` |
| 主机列表 | 2 行，分页显示「共 2 项」 |
| 列表名称 | `172.18.0.18[default]`、`172.18.0.1[default]` |

打开「显示空模型」后，未授权模型显示 `(0)`。关掉后树上只剩 `逻辑主机 / 主机 (2)`。列表仍是「共 2 项」。

| 页面 | 实际值 |
|---|---|
| `/cmdb/assetOverview` | 主机 2，其余可见模型 0 |
| `/cmdb/assetSearch` 分类入口 | 逻辑主机 2，其余可见分类 0 |
| `/cmdb/assetManage/management` | 主机 2，其余可见模型 0 |
| 移动端 `/assets` | 逻辑主机 2，数据库 0，网络设备 0。主机列表是上述 2 台。MySQL 显示「当前模型暂无资产」 |

检索页「最近资产变更」仍列出该用户无权的 VMware 变更记录。这是相邻内容泄漏，不在本单数量范围内。

`/ops-analysis/view?type=dashboard&id=dashboard_1` 打开了 CMDB 仪表盘。各统计卡片显示「数据查询失败」。`3000` 代理记录 `POST /api/v1/operation_analysis/api/data_source/get_source_data/30/` 等数据源返回 500。原因与修复前相同，本机解析不到 `nats`。

## 12. 修复后接口

2026-12-28 18:49 在重启后的 `8016` 复核。计数缺省表示该模型未出现在返回结果中，页面按 0 处理。

| 用户 | 授权 | 主机计数 / 列表 | MySQL 计数 / 列表 | 交换机计数 / 列表 |
|---|---|---|---|---|
| admin | 管理员 | 13 / 13 | 8 / 8 | 4 / 4 |
| `p3981311_u1` | 点名 2 台 UUID | 2 / 2 | 缺省 / 0 | 缺省 / 0 |
| `p3981311_u1n` | 按实例名点名 | 缺省 / 0 | 缺省 / 0 | 缺省 / 0 |
| `p3981311_u2` | 主机条件授权 | 2 / 2 | 缺省 / 0 | 缺省 / 0 |
| `p3981311_u3` | 主机全部，MySQL 和交换机无实例 | 13 / 13 | 缺省 / 0 | 缺省 / 0 |
| `p3981311_u4` | 无数据规则 | 13 / 13 | 8 / 8 | 4 / 4 |
| `p3981311_aud` | 模块审计员 | 13 / 13 | 8 / 8 | 4 / 4 |

`p3981311_u1` 非零模型只有 `host`。`p3981311_u2` 列表是 `adv-host-linux-test`、`adv-host-linux-prod`。`p3981311_aud` 打开 `include_children=1` 后仍是 13 / 13。

### 12.1 创建人、其他组织、子组织

临时主机测完后已删除。恢复后 u1 主机 2 / 2，组织 1 管理员 13 / 13，组织 2 回到 1 台 `owner-drill-enriched`。

| 场景 | 实际值 |
|---|---|
| `p3981311_u1` 创建 `p3981311-creator-host` | u1 主机计数和列表都是 3，含创建人主机和两台点名主机。管理员组织 1 是 14 / 14。u1 打开 `include_children=1` 仍是 3 / 3 |
| 管理员在组织 `[2]` 创建 `p3981311-other-org-host` | 组织 1 管理员仍是当时的 14。组织 2 看到 2 台：`owner-drill-enriched`、`p3981311-other-org-host` |
| 管理员在组织 `[8]` 创建 `p3981311-child-org-host` | 组织 7、`include_children=0`：计数空，列表 0。组织 7、`include_children=1`：1 / 1。组织 8：1 / 1 |
| 审计员创建主机 | 403「权限不足」 |

## 13. 修复后单元测试

2026-12-28 在 master worktree 的 `server/` 下重跑：

```bash
env -u DB_ENGINE DB_ENGINE=postgresql DB_NAME=bklite DB_USER=postgres \
  DB_HOST=localhost DB_PORT=55432 \
  pytest apps/cmdb/tests/test_instance_count_permission.py --reuse-db --no-cov -q --override-ini='addopts='
```

结果：`14 passed`，耗时 6.44s。新增用例锁住模块规则读取失败或载荷缺少 `data` 时计数拒绝，以及带点名规则的模块审计员仍按当前组织计数。

同日重跑权限、计数、NATS、总览、机房、图驱动和许可回归：

```bash
pytest apps/cmdb/tests/test_instance_count_permission.py \
  apps/cmdb/tests/test_permission_util.py \
  apps/cmdb/tests/test_context_permission.py \
  apps/cmdb/tests/test_condition_match.py \
  apps/cmdb/tests/test_instance_views.py \
  apps/cmdb/tests/test_instance_views_extra.py \
  apps/cmdb/tests/test_nats_cmdb_dashboard.py \
  apps/cmdb/tests/test_nats_model_count_datasources.py \
  apps/cmdb/tests/test_nats_region_resource_overview.py \
  apps/cmdb/tests/test_nats_pure.py \
  apps/cmdb/tests/test_asset_overview_query.py \
  apps/cmdb/tests/test_room_screen_stats.py \
  apps/cmdb/tests/test_instance_service_helpers.py \
  apps/cmdb/tests/test_falkordb_client.py \
  apps/cmdb/tests/test_nats_license_instance_count.py \
  --reuse-db --no-cov -q --override-ini='addopts='
```

结果：`376 passed`，耗时 18.04s。改动文件 `flake8 --config=.flake8` 通过。

## 14. 修复后统计入口

运营分析 HTTP 仍返回 500。下面是修复后 worktree 代码对现网图库的进程内调用。

| 入口 | admin | `p3981311_u1` | `p3981311_u2` | `p3981311_u3` |
|---|---|---|---|---|
| `get_cmdb_statistics.instance_count` | 1439 | 2 | 2 | 13 |
| `get_classification_instance_counts` 的 `host_manage` | 15 | 2 | 2 | 13 |
| `get_classification_model_instance_counts` 的主机 | 13 | 2 | 2 | 13 |
| `get_model_inst_statistics` 的主机 | 13 | 2 | 2 | 13 |
| 许可公共 `model_inst_count` 的主机 | 15 | 15 | 15 | 15 |
| `get_cloud_region_resource_counts` 主机 | 10 | 2 | 2 | 10 |
| 同上 IP / MySQL / 应用 | 1 / 2 / 2 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |

`p3981311_u1` 的云区域主机 UUID 是两台点名主机。`p3981311_u2` 是两台 Linux 主机。`p3981311_u4` 和审计员的统计与管理员相同。

`p3981311_u1` 和 `p3981311_u3` 的机房列表是 0。设备分布、机柜容量和活动告警返回 403「无权限查看当前机房」。管理员仍是交换机 1、物理服务器 1，机柜 1、设备 2。

`get_region_options` 仍返回空列表。目录邮件相关模型仍是 0。

## 15. 修复后仍未测或未修

- 客户现场 112 对 2
- 运营分析 HTTP 数据源。本机解析不到 `nats`
- `get_region_resource_overview` 的有效地区。现网没有 region 选项
- 监控告警分发
- 全文检索、通用查询、检索页最近变更。这些入口仍按修复前相邻记录处理，本单不修
- `p398_1313` 的模型列表

测试账号 `p3981311_*` 和对应规则仍留在现网，等确认后再清理。
