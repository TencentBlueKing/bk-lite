# 组织包含子组：优化前基线

日期：2026-11-30。未改业务代码，未 `git stash pop`，未重建/重启前后端。

## 1. 环境

| 项 | 实测 |
| --- | --- |
| 日期 | 2026-11-30 |
| 前端 | 已有 `pnpm run start`（pid 19376）→ `next-server` v16.3.0 pid 19392，监听 `:3000` |
| 后端 | 已有 `uv run uvicorn asgi:application --host 0.0.0.0 --port 8011 --reload --workers 1`（父 18596 / 子 18599），监听 `:8011` |
| DEBUG | `True`（`server/.env`） |
| 数据库 | Postgres `10.10.42.181:5432` / `bklite` |
| nats_listener | 已在跑：44271 / 44272。本次未启停 |
| celery background | 已在跑：9902，以及 launcher 59874 / worker 59875。本次未启停 |
| 组织树 | PerfRoot id **1474**（ORM 查询，非猜测）。活跃组织含自身 **400** |
| 叶子组织 | `PerfRoot-L7-0001` id **1661**。该组织 alerts / nodes / job-targets / monitor-instance-orgs 各 20 |
| 数据量 | alerts / nodes / monitor-instance-orgs / job-targets 各 **8000**（根 + include_children=1） |
| 监控对象 | 名称 `org_perf_seed`，id **174** |
| 账号 | `perf_scope_admin`、`perf_scope_user`；`group_list` 仅 PerfRoot。未使用 org-scope-load-root（id 674） |
| 日志行 | 两用户登录日志 8001、操作日志 8000、错误日志 0。include_children 不增加日志行数 |
| 代码形态 | 组织切换仍 `window.location.reload()`（`web/src/app/(core)/components/top-menu/user-info/index.tsx`）。`_get_child_group_ids` 仍在 `server/apps/system_mgmt/utils/group_filter_mixin.py` |
| 上次 DB RTT | 12–96 ms，中位数约 20 ms。低于 100 ms 的差距与 RTT 不可分 |

API 认证：环境未设 `ORG_PERF_SEED_PASSWORD`，未走 `--login-username`（避免再写登录日志）。JWT 在进程内签发且 **未** `user.save()`。timeout 保持 120 s，未上调。百分位只计入 `result is True` 的样本；超时记 HTTP 0 且不进延迟。原始 JSON/MD 在 `/tmp/org-scope-bench-{admin,user}.{json,md}`。

## 2. API 基线（六接口）

条件：`--base-url http://127.0.0.1:8011`，`--current-team 1474`，`--rounds 30`，`--warmup 3`。domain `domain.com`。脚本还会打 login_info / group_tree / user_list / cmdb_instances，**不进下表**。cmdb_instances 无 `model_id` 为 skip。未测错误日志。Server-Timing 全程空，阶段列写「未返回」。admin 墙钟约 19.3 min，user 约 12.2 min。

| endpoint | include_children | user | n | P50 (ms) | P95 (ms) | max (ms) | last HTTP | result | 行数 | fail |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| user_login_log | 0 | perf_scope_admin | 30 | 1034.9 | 1211.3 | 1420.5 | 200 | true | 8001 | 0 |
| user_login_log | 1 | perf_scope_admin | 30 | 6681.7 | 9977.4 | 10739.9 | 200 | true | 8001 | 0 |
| operation_log | 0 | perf_scope_admin | 30 | 1225.0 | 1756.1 | 1885.1 | 200 | true | 8000 | 0 |
| operation_log | 1 | perf_scope_admin | 30 | 7170.7 | 9528.4 | 10066.4 | 200 | true | 8000 | 0 |
| alerts | 0 | perf_scope_admin | 30 | 725.4 | 953.7 | 1072.4 | 200 | true | 20 | 0 |
| alerts | 1 | perf_scope_admin | 30 | 4636.0 | 5106.1 | 5250.4 | 200 | true | 8000 | 0 |
| nodes | 0 | perf_scope_admin | 30 | 905.5 | 1371.2 | 1569.6 | 200 | true | 20 | 0 |
| nodes | 1 | perf_scope_admin | 30 | 2378.0 | 2897.4 | 3556.6 | 200 | true | 8000 | 0 |
| job_targets | 0 | perf_scope_admin | 30 | 461.9 | 716.1 | 873.7 | 200 | true | 20 | 0 |
| job_targets | 1 | perf_scope_admin | 30 | 2165.9 | 2540.4 | 3187.2 | 200 | true | 8000 | 0 |
| monitor_instances | 0 | perf_scope_admin | 30 | 970.0 | 1447.5 | 1823.9 | 200 | true | 20 | 0 |
| monitor_instances | 1 | perf_scope_admin | 30 | 925.8 | 1172.2 | 1301.7 | 200 | true | 8000 | 0 |
| user_login_log | 0 | perf_scope_user | 30 | 958.2 | 1227.8 | 1913.7 | 200 | true | 8001 | 0 |
| user_login_log | 1 | perf_scope_user | 30 | 5571.7 | 6477.4 | 6952.2 | 200 | true | 8001 | 0 |
| operation_log | 0 | perf_scope_user | 30 | 1056.5 | 1263.2 | 1367.5 | 200 | true | 8000 | 0 |
| operation_log | 1 | perf_scope_user | 30 | 6062.6 | 6665.0 | 7298.9 | 200 | true | 8000 | 0 |
| alerts | 0 | perf_scope_user | 30 | 512.5 | 698.9 | 788.2 | 200 | true | 20 | 0 |
| alerts | 1 | perf_scope_user | 30 | 534.0 | 688.0 | 750.3 | 200 | true | 20 | 0 |
| nodes | 0 | perf_scope_user | 30 | 947.3 | 1198.5 | 1832.7 | 200 | true | 20 | 0 |
| nodes | 1 | perf_scope_user | 30 | 1035.9 | 1217.7 | 1410.5 | 200 | true | 20 | 0 |
| job_targets | 0 | perf_scope_user | 30 | 392.6 | 440.1 | 474.2 | 200 | true | 20 | 0 |
| job_targets | 1 | perf_scope_user | 30 | 474.6 | 626.4 | 658.9 | 200 | true | 20 | 0 |
| monitor_instances | 0 | perf_scope_user | 30 | 847.6 | 1159.2 | 1244.0 | 200 | true | 20 | 0 |
| monitor_instances | 1 | perf_scope_user | 30 | 902.3 | 1128.2 | 1337.0 | 200 | true | 20 | 0 |

Server-Timing 各阶段：未返回。

## 3. 组织切换基线（整页 reload）

账号 `perf_scope_admin`，cookie `include_children=1` 保持勾选。浅路由仍 `location.reload()`，**未**用 `orgSwitchPerf.ts` / `performance.measure('org-switch')`。计时：点树节点前写入 `sessionStorage` 墙钟，reload 后等到正文出现 `共 N 条`。白屏定义：`document.readyState === complete`、列表请求已结束、主表 `ant-table-row` 仍为 0。根 / 叶交替；CMDB 第 6 次连续点了叶子（操作失误，仍计入）。

监控页带 `?object_id=174`。CMDB 主机 `?modelId=host&classificationId=host_manage`：根 800 条（400 组织 × 2 主机），叶 2 条。

告警页：默认勾选「警告」时请求 `level=2`，种子告警 `level=warning`，列表为空。本次取消「警告」、保留「未分派」、关闭「我的告警」、停在「活跃告警」。根 `共 8000 条`，叶 `共 20 条`。

原始时长：`/tmp/org-switch-durations.json`。`pnpm exec tsx scripts/perf/org-switch-bench.ts --from-json` 汇总：

| module | n | p50_ms | p95_ms | max_ms | white_screen | min–max (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| cmdb | 10 | 9555.0 | 18279.6 | 18821.0 | no | 7269–18821 |
| monitor | 10 | 12840.0 | 18899.7 | 21003.0 | no | 7426–21003 |
| alerts | 10 | 7242.5 | 10461.8 | 12161.0 | no | 4954–12161 |

### `/cmdb/assetData`

| i | 目标 | ms | 共 N 条 | 白屏 |
| --- | --- | --- | --- | --- |
| 1 | PerfRoot-L7-0001 | 12382 | 2 | 否 |
| 2 | PerfRoot | 8466 | 800 | 否 |
| 3 | PerfRoot-L7-0001 | 7269 | 2 | 否 |
| 4 | PerfRoot | 9560 | 800 | 否 |
| 5 | PerfRoot-L7-0001 | 8075 | 2 | 否 |
| 6 | PerfRoot-L7-0001 | 18821 | 2 | 否 |
| 7 | PerfRoot | 10313 | 800 | 否 |
| 8 | PerfRoot-L7-0001 | 9550 | 2 | 否 |
| 9 | PerfRoot | 17618 | 800 | 否 |
| 10 | PerfRoot-L7-0001 | 7845 | 2 | 否 |

### `/monitor/view`

| i | 目标 | ms | 共 N 条 | 白屏 |
| --- | --- | --- | --- | --- |
| 1 | PerfRoot | 9115 | 8000 | 否 |
| 2 | PerfRoot-L7-0001 | 7426 | 20 | 否 |
| 3 | PerfRoot | 12040 | 8000 | 否 |
| 4 | PerfRoot-L7-0001 | 13642 | 20 | 否 |
| 5 | PerfRoot | 15441 | 8000 | 否 |
| 6 | PerfRoot-L7-0001 | 16329 | 20 | 否 |
| 7 | PerfRoot | 13640 | 8000 | 否 |
| 8 | PerfRoot-L7-0001 | 10527 | 20 | 否 |
| 9 | PerfRoot | 21003 | 8000 | 否 |
| 10 | PerfRoot-L7-0001 | 11787 | 20 | 否 |

### `/alarm/alarms`

| i | 目标 | ms | 共 N 条 | 白屏 |
| --- | --- | --- | --- | --- |
| 1 | PerfRoot | 12161 | 8000 | 否 |
| 2 | PerfRoot-L7-0001 | 7360 | 20 | 否 |
| 3 | PerfRoot | 8385 | 8000 | 否 |
| 4 | PerfRoot-L7-0001 | 5603 | 20 | 否 |
| 5 | PerfRoot | 6284 | 8000 | 否 |
| 6 | PerfRoot-L7-0001 | 4954 | 20 | 否 |
| 7 | PerfRoot | 8197 | 8000 | 否 |
| 8 | PerfRoot-L7-0001 | 7774 | 20 | 否 |
| 9 | PerfRoot | 6960 | 8000 | 否 |
| 10 | PerfRoot-L7-0001 | 7125 | 20 | 否 |

## 4. 优化后复测

日期：2026-11-30。未改业务代码，未造数，未提交。第 1–3 节保留。

第一次 admin 启动在 import 阶段失败，没有发出请求，不计入。下面的 admin 是修复导入后的那一次，14:27–15:04，约 37.5 min。user 是 15:07–15:23，约 16.6 min。

| 项 | 实测 |
| --- | --- |
| 前端 | `pnpm run start` pid 35491，`next-server` v16.3.0 pid 35507，均 14:10:14 启动，监听 `:3000` |
| 后端 | `uv` pid 18596 / `uvicorn ... --reload --workers 1` pid 18599，12:44:06 启动。reload 子进程 pid 34584，14:08:35 启动。监听 `:8011`。workers 未改 |
| DEBUG | `True` |
| 代码形态 | `user-info/index.tsx` 的 `applyOrgScope` 调用 `beginOrgSwitch`，源码没有 `window.location.reload()`。正在服务的 `.next/static/chunks` 里也没有 `.reload(`。`group_filter_mixin.py` 的 `get_queryset` 用 `GroupUtils.get_group_with_descendants` 和 `Exists`，没有 `_get_child_group_ids` |
| 登录日志 | 种子 `orgperf-login/` 仍是 8000。范围总数 8002。多出的是 id 13951（已在基线 8001 里）和 id 21958。15:55 再查仍是这两个 id。操作日志范围 8000 |
| 认证 | 进程内用 `settings.SECRET_KEY` 签发 JWT，未 `user.save()`，未走登录接口。token 未写入本文 |

条件与基线相同：`http://127.0.0.1:8011`，`current_team=1474`，rounds 30，warmup 3，timeout 120 s。百分位只含 `result is True`。失败 0，没有超时。Server-Timing 未返回。`perf_scope_user` 的 alerts / nodes / job_targets / monitor_instances 在 include_children 0 和 1 都是 20 行。admin 的 monitor_instances 关上是 20、打开是 8000。这四类列表和 monitor 的耗时不作为优化是否生效的证据。

| endpoint | include_children | user | n | P50 (ms) | P95 (ms) | max (ms) | last HTTP | result | 行数 | fail |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| user_login_log | 0 | perf_scope_admin | 30 | 4198.2 | 7203.5 | 9958.8 | 200 | true | 8002 | 0 |
| user_login_log | 1 | perf_scope_admin | 30 | 4913.8 | 8048.8 | 8543.1 | 200 | true | 8002 | 0 |
| operation_log | 0 | perf_scope_admin | 30 | 4952.6 | 10516.1 | 11731.9 | 200 | true | 8000 | 0 |
| operation_log | 1 | perf_scope_admin | 30 | 5380.5 | 8516.4 | 11761.3 | 200 | true | 8000 | 0 |
| alerts | 0 | perf_scope_admin | 30 | 1463.4 | 2407.1 | 3351.6 | 200 | true | 20 | 0 |
| alerts | 1 | perf_scope_admin | 30 | 9265.4 | 14280.2 | 15858.3 | 200 | true | 8000 | 0 |
| nodes | 0 | perf_scope_admin | 30 | 2466.4 | 5186.1 | 5706.3 | 200 | true | 20 | 0 |
| nodes | 1 | perf_scope_admin | 30 | 5987.8 | 8702.9 | 9076.6 | 200 | true | 8000 | 0 |
| job_targets | 0 | perf_scope_admin | 30 | 1661.4 | 2418.0 | 3795.0 | 200 | true | 20 | 0 |
| job_targets | 1 | perf_scope_admin | 30 | 3631.0 | 4759.4 | 5272.8 | 200 | true | 8000 | 0 |
| monitor_instances | 0 | perf_scope_admin | 30 | 4076.6 | 6466.0 | 6685.3 | 200 | true | 20 | 0 |
| monitor_instances | 1 | perf_scope_admin | 30 | 1851.7 | 2575.6 | 3582.4 | 200 | true | 8000 | 0 |
| user_login_log | 0 | perf_scope_user | 30 | 1214.6 | 1668.7 | 2085.7 | 200 | true | 8002 | 0 |
| user_login_log | 1 | perf_scope_user | 30 | 1674.8 | 2342.8 | 3130.3 | 200 | true | 8002 | 0 |
| operation_log | 0 | perf_scope_user | 30 | 1724.7 | 3436.7 | 4981.5 | 200 | true | 8000 | 0 |
| operation_log | 1 | perf_scope_user | 30 | 2054.5 | 3328.1 | 3924.6 | 200 | true | 8000 | 0 |
| alerts | 0 | perf_scope_user | 30 | 1383.3 | 2031.0 | 2072.6 | 200 | true | 20 | 0 |
| alerts | 1 | perf_scope_user | 30 | 1292.2 | 2159.4 | 2524.3 | 200 | true | 20 | 0 |
| nodes | 0 | perf_scope_user | 30 | 2262.1 | 3161.6 | 3647.6 | 200 | true | 20 | 0 |
| nodes | 1 | perf_scope_user | 30 | 2318.5 | 3043.8 | 3260.2 | 200 | true | 20 | 0 |
| job_targets | 0 | perf_scope_user | 30 | 1060.2 | 1525.9 | 1924.6 | 200 | true | 20 | 0 |
| job_targets | 1 | perf_scope_user | 30 | 784.1 | 1515.8 | 1603.3 | 200 | true | 20 | 0 |
| monitor_instances | 0 | perf_scope_user | 30 | 1669.9 | 2203.1 | 2403.2 | 200 | true | 20 | 0 |
| monitor_instances | 1 | perf_scope_user | 30 | 1566.1 | 2082.2 | 2291.5 | 200 | true | 20 | 0 |

差 = 后 P50 − 前 P50。正数是变慢。这些差的绝对值都大于 100 ms。

| endpoint | include_children | user | 前 P50 | 后 P50 | 差 |
| --- | --- | --- | --- | --- | --- |
| user_login_log | 0 | perf_scope_admin | 1034.9 | 4198.2 | +3163.3 |
| user_login_log | 1 | perf_scope_admin | 6681.7 | 4913.8 | -1767.9 |
| operation_log | 0 | perf_scope_admin | 1225.0 | 4952.6 | +3727.6 |
| operation_log | 1 | perf_scope_admin | 7170.7 | 5380.5 | -1790.2 |
| user_login_log | 0 | perf_scope_user | 958.2 | 1214.6 | +256.4 |
| user_login_log | 1 | perf_scope_user | 5571.7 | 1674.8 | -3896.9 |
| operation_log | 0 | perf_scope_user | 1056.5 | 1724.7 | +668.2 |
| operation_log | 1 | perf_scope_user | 6062.6 | 2054.5 | -4008.1 |
| alerts | 0 | perf_scope_admin | 725.4 | 1463.4 | +738.0 |
| alerts | 1 | perf_scope_admin | 4636.0 | 9265.4 | +4629.4 |
| nodes | 0 | perf_scope_admin | 905.5 | 2466.4 | +1560.9 |
| nodes | 1 | perf_scope_admin | 2378.0 | 5987.8 | +3609.8 |
| job_targets | 0 | perf_scope_admin | 461.9 | 1661.4 | +1199.5 |
| job_targets | 1 | perf_scope_admin | 2165.9 | 3631.0 | +1465.1 |

打开子组织后，两个账号的登录日志和操作日志变快。关上子组织后，这四格都变慢。admin 的告警、节点、作业目标在关上和打开时都变慢。

### 组织切换

用已经打开的 `http://127.0.0.1:3000`，账号 `perf_scope_admin`，`include_children=1`。没有再走会写登录日志的登录。告警页取消「警告」、保留「未分派」、关闭「我的告警」、停在「活跃告警」。每页 10 次，根和叶交替。计时在页面内，从点中组织树节点到正文「共 N 条」变成目标数字。未读 `performance.measure('org-switch')`。换页才会加载新文档；同一页的 10 次里 `performance.timeOrigin` 不变。行数不对的样本没有出现。列表响应到达时主表行数没有变成 0，白屏为否。

第 3 节的汇总把根和叶混在一行。下表用该节逐次样本拆开。CMDB 基线第 6 次又点了叶子，所以基线根 n=4、叶 n=6。百分位用和接口脚本相同的线性插值。

| 页面 | 目标 | 前 n | 前 P50 | 后 n | 后 P50 | 后 P95 | 后 max | 后 min–max | 差 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| cmdb | 根 | 4 | 9936.5 | 5 | 27775.3 | 48211.9 | 52817.5 | 14957.3–52817.5 | +17838.8 |
| cmdb | 叶 | 6 | 8812.5 | 5 | 24451.7 | 49757.0 | 54956.2 | 13965.5–54956.2 | +15639.2 |
| monitor | 根 | 5 | 13640.0 | 5 | 15710.3 | 25966.1 | 27969.8 | 13962.6–27969.8 | +2070.3 |
| monitor | 叶 | 5 | 11787.0 | 5 | 12971.0 | 16438.8 | 16970.1 | 10962.9–16970.1 | +1184.0 |
| alerts | 根 | 5 | 8197.0 | 5 | 10322.7 | 12762.7 | 12973.4 | 7042.3–12973.4 | +2125.7 |
| alerts | 叶 | 5 | 7125.0 | 5 | 8501.9 | 14856.4 | 15233.7 | 4620.5–15233.7 | +1376.9 |

预期行数都对上了：CMDB 根 800、叶 2；监控和告警根 8000、叶 20。原始样本在 `/tmp/org-switch-durations-after.json`。接口原始结果在 `/tmp/org-scope-bench-after-{admin,user}.{json,md}`，没有覆盖优化前的 `/tmp/org-scope-bench-{admin,user}.json`。

## 5. 同一小时三遍对照（日志 vs 环境）

日期：2026-11-30。只跑 `user_login_log`、`operation_log`、`monitor_instances`。顺序是优化后、优化前、优化后。每个账号 rounds 10、warmup 3、timeout 120 s。`current_team=1474`。monitor 的 `monitor_object_id=174`。未改业务代码，未改压测脚本，未造数，未提交，未测组织切换。第 1 到第 4 节未改。百分位与 fail 只看 P50 判定。fail 是 `result` 不是 True 的次数。

认证仍是进程内 JWT，未 `user.save()`，未走登录接口。登录种子 `orgperf-login/` 8000，范围总数 8002，多出 id 13951 和 21958。操作日志 8000。三遍前后计数未增加。

DEBUG 仍是 True。uvicorn 父进程 18599 未停，`--reload --workers 1` 未改。每一遍开始时该进程 %CPU：after1 97.2，before 75.3，after2 63.9。after1 worker 34584 于 14:08:35 启动，晚于当时 mixin。before worker 83705 于 16:38:38 启动，文件有 `_get_child_group_ids`。after2 worker 1717 于 17:17:54 启动，文件是 `Exists`。`ps` 的 lstart 只有秒，1717 与 mixin mtime 落在同一秒。PID 已从 83705 换成 1717。

前端 `pnpm run start` 未由本会话重启。优化前暂存后操作者重跑了 `pnpm build`。本会话未打开浏览器。

原始结果在 `/tmp/org-scope-paired-{after1,before,after2}-{admin,user}.json`，没有覆盖 `/tmp/org-scope-bench-after-*.json` 和 `/tmp/org-scope-bench-{admin,user}.json`。

尺子是 `monitor_instances` 且 `include_children=0`，行数均为 20。

| 遍 | user | 尺子 P50 (ms) | 后/前倍数 |
| --- | --- | ---: | ---: |
| after1 / before | perf_scope_admin | 4369.1 / 3581.9 | 1.220 |
| after2 / before | perf_scope_admin | 2656.2 / 3581.9 | 0.742 |
| after1 / before | perf_scope_user | 4047.7 / 5283.8 | 0.766 |
| after2 / before | perf_scope_user | 4423.1 / 5283.8 | 0.837 |

admin 两遍优化后尺子相差 1712.9 ms。user 相差 375.4 ms。

| endpoint | include_children | user | 遍 | n | P50 (ms) | P95 (ms) | max (ms) | 行数 | fail |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| user_login_log | 0 | perf_scope_admin | after1 | 10 | 3261.3 | 4754.3 | 4853.6 | 8002 | 0 |
| user_login_log | 0 | perf_scope_admin | before | 10 | 4245.2 | 5578.7 | 5771.7 | 8002 | 0 |
| user_login_log | 0 | perf_scope_admin | after2 | 10 | 2778.6 | 5755.8 | 6078.5 | 8002 | 0 |
| user_login_log | 1 | perf_scope_admin | after1 | 10 | 3172.6 | 4503.2 | 4874.2 | 8002 | 0 |
| user_login_log | 1 | perf_scope_admin | before | 10 | 26389.2 | 36614.7 | 38888.3 | 8002 | 0 |
| user_login_log | 1 | perf_scope_admin | after2 | 10 | 3206.9 | 4743.6 | 4854.6 | 8002 | 0 |
| operation_log | 0 | perf_scope_admin | after1 | 10 | 3606.1 | 4696.7 | 5416.9 | 8000 | 0 |
| operation_log | 0 | perf_scope_admin | before | 10 | 3477.3 | 8131.9 | 9662.2 | 8000 | 0 |
| operation_log | 0 | perf_scope_admin | after2 | 10 | 3355.5 | 5347.1 | 5740.0 | 8000 | 0 |
| operation_log | 1 | perf_scope_admin | after1 | 10 | 3726.4 | 5678.1 | 5852.6 | 8000 | 0 |
| operation_log | 1 | perf_scope_admin | before | 10 | 44575.9 | 65035.5 | 65129.4 | 8000 | 0 |
| operation_log | 1 | perf_scope_admin | after2 | 10 | 4183.0 | 7650.1 | 8750.6 | 8000 | 0 |
| monitor_instances | 0 | perf_scope_admin | after1 | 10 | 4369.1 | 5788.2 | 6224.6 | 20 | 0 |
| monitor_instances | 0 | perf_scope_admin | before | 10 | 3581.9 | 5272.3 | 5421.2 | 20 | 0 |
| monitor_instances | 0 | perf_scope_admin | after2 | 10 | 2656.2 | 3021.2 | 3087.8 | 20 | 0 |
| monitor_instances | 1 | perf_scope_admin | after1 | 10 | 3548.3 | 6188.4 | 6451.3 | 8000 | 0 |
| monitor_instances | 1 | perf_scope_admin | before | 10 | 5287.1 | 7387.2 | 8299.6 | 8000 | 0 |
| monitor_instances | 1 | perf_scope_admin | after2 | 10 | 4749.1 | 6084.5 | 6230.6 | 8000 | 0 |
| user_login_log | 0 | perf_scope_user | after1 | 10 | 3165.8 | 7967.8 | 9296.1 | 8002 | 0 |
| user_login_log | 0 | perf_scope_user | before | 10 | 2724.9 | 3473.0 | 3531.2 | 8002 | 0 |
| user_login_log | 0 | perf_scope_user | after2 | 10 | 2823.7 | 4865.7 | 5829.6 | 8002 | 0 |
| user_login_log | 1 | perf_scope_user | after1 | 10 | 2850.5 | 4502.2 | 5028.7 | 8002 | 0 |
| user_login_log | 1 | perf_scope_user | before | 10 | 30738.5 | 44016.7 | 45126.8 | 8002 | 0 |
| user_login_log | 1 | perf_scope_user | after2 | 10 | 4791.2 | 10697.5 | 12743.7 | 8002 | 0 |
| operation_log | 0 | perf_scope_user | after1 | 10 | 3244.8 | 4283.3 | 4388.7 | 8000 | 0 |
| operation_log | 0 | perf_scope_user | before | 10 | 2932.2 | 4553.9 | 4749.1 | 8000 | 0 |
| operation_log | 0 | perf_scope_user | after2 | 10 | 7415.0 | 18142.3 | 20771.2 | 8000 | 0 |
| operation_log | 1 | perf_scope_user | after1 | 10 | 3292.0 | 4983.2 | 5508.4 | 8000 | 0 |
| operation_log | 1 | perf_scope_user | before | 10 | 31786.6 | 43006.3 | 44526.9 | 8000 | 0 |
| operation_log | 1 | perf_scope_user | after2 | 10 | 4897.6 | 10471.2 | 12811.8 | 8000 | 0 |
| monitor_instances | 0 | perf_scope_user | after1 | 10 | 4047.7 | 5142.9 | 5652.0 | 20 | 0 |
| monitor_instances | 0 | perf_scope_user | before | 10 | 5283.8 | 6131.0 | 6179.6 | 20 | 0 |
| monitor_instances | 0 | perf_scope_user | after2 | 10 | 4423.1 | 5350.5 | 5641.0 | 20 | 0 |
| monitor_instances | 1 | perf_scope_user | after1 | 10 | 3884.6 | 5147.2 | 5290.9 | 20 | 0 |
| monitor_instances | 1 | perf_scope_user | before | 10 | 3622.2 | 5328.7 | 5844.8 | 20 | 0 |
| monitor_instances | 1 | perf_scope_user | after2 | 10 | 4087.6 | 5571.1 | 6088.5 | 20 | 0 |

打开子组织的日志后/前倍数：

| endpoint | user | after1/before | after2/before | 尺子 after1 | 尺子 after2 | 两遍优化后相差 (ms) | 尺子波动 (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| user_login_log | perf_scope_admin | 0.120 | 0.122 | 1.220 | 0.742 | 34.3 | 1712.9 |
| operation_log | perf_scope_admin | 0.084 | 0.094 | 1.220 | 0.742 | 456.5 | 1712.9 |
| user_login_log | perf_scope_user | 0.093 | 0.156 | 0.766 | 0.837 | 1940.8 | 375.4 |
| operation_log | perf_scope_user | 0.104 | 0.154 | 0.766 | 0.837 | 1605.6 | 375.4 |

admin 打开子组织后，登录日志和操作日志两遍优化后都远快于尺子倍数，且两遍优化后相差小于尺子波动。写成这次改动。

user 打开子组织后，两遍后/前倍数也远小于尺子，但两遍优化后相差大于该账号尺子波动。幅度无法分辨。第 4 节「perf_scope_user 打开子组织后日志变快」仍保留，本小时只核对该方向，不删那条结论。

关掉子组织：

| endpoint | user | after1/before | after2/before | 后-前 after1 (ms) | 后-前 after2 (ms) | 两遍优化后相差 (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| user_login_log | perf_scope_admin | 0.768 | 0.655 | -983.9 | -1466.6 | 482.7 |
| operation_log | perf_scope_admin | 1.037 | 0.965 | 128.8 | -121.7 | 250.6 |
| user_login_log | perf_scope_user | 1.162 | 1.036 | 440.9 | 98.8 | 342.1 |
| operation_log | perf_scope_user | 1.107 | 2.529 | 312.6 | 4482.8 | 4170.2 |

admin 登录日志关掉子组织后快于 before，倍数与尺子（1.220 变慢、0.742 变快）不一致。admin 操作日志两遍倍数接近 1，差值刚过 100 ms。user 登录日志 after2 差值 98.8 ms，小于 100 ms。user 操作日志两遍优化后相差 4170 ms，大于尺子波动 375.4 ms。关掉子组织一律写成无法分辨。第 4 节关掉子组织变慢的结论不删。

限制因素（实测）：uvicorn `--reload --workers 1`，父进程 18599 在三遍开始时 %CPU 为 63.9 到 97.2。DEBUG 为 True。优化前 `include_children=1` 的登录和操作日志 P50 为 26 s 到 45 s，与递归 `_get_child_group_ids` 同在。优化后这四格落到约 3 s 到 5 s，和尺子同一量级。本数字不是发布进程形态。

## 6. 目标

打开子组织后，登录日志和操作日志落到与同一次测量里普通列表同一档，也就是这台机器上的几秒，不能停在几十秒。第 5 节里优化后是 3 到 5 秒，优化前是 26 到 45 秒。

组织切换不整页刷新，也不白屏。

1 到 2 秒的差别在当前本机加远程库的链路上无法分辨，不作为目标。

分阶段耗时默认关闭。`REQUEST_STAGE_TIMING=1` 时，响应带 `Server-Timing`：`tree`、`auth`（`desc` 为 `hit` 或 `miss`）、`db`（`desc` 为 `q=` 加查询次数）。总时间仍是 `X-Request-Time`。压测脚本按这个头解析。
