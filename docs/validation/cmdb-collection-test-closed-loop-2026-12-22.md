# 配置采集测试闭环验证报告

> 执行日期：2026-12-22
>
> 规格：`specs/changes/cmdb-collection-test-closed-loop/spec.md`
>
> 分支：`enhance/cmdb-collect-detail-sync-wait`
>
> 插件级完整结果：`docs/validation/cmdb-collection-plugin-test-results-2026-12-22.md`

## 1. 结论

**当日未完成。** 单元测试和本机前端范围观察已执行并通过。2026-12-23 起，没有真实目标的链路降级为 mock，只要求链路正常。当日 R1、R6、R10、R11、R16、R18 尚未收到规格要求。后续隔离复测已通过，最终结果见 `docs/validation/cmdb-collection-test-closed-loop-2026-12-23.md` 和 `docs/validation/cmdb-collection-test-session-summary-2026-12-23.md`。采集未实现和 mock 未通的插件见插件结果文档。规格现为 `done`。

## 2. 环境

| 项目 | 实际值 |
|---|---|
| 本机 Web | `127.0.0.1:3000` 可访问，进程工作目录是本仓库 `web/` |
| 本机 API | `127.0.0.1:8011` 可访问，进程工作目录是另一 worktree `.../bk-lite/vx0e/server`，仍是旧的 13 个模型测试范围 |
| Web 代理 | `NEXTAPI_URL=http://127.0.0.1:8011`，页面请求打到 vx0e，不是本变更的 CMDB |
| 本机 NATS / Stargazer / Telegraf | `4222`、`8083` 关闭；本机没有 `telegraf`、`nats-server` 进程；Docker 未运行 |
| 本机 PostgreSQL | `5432` 可连，但不是本变更的完整采集链路库 |
| 实验环境 `10.10.41.149` | `80`/`443`/`4222`/`5432` 可连；`8011`/`8083` 关闭。本变更未部署到该环境 |
| 堡垒机 | 当前账号资产列表不含该实验主机，未能登录核对节点进程 |
| 浏览器操作限制 | 未点击「测试」或「立即采集」。这两次动作会打到 vx0e API，立即采集还会写共享 CMDB |

## 3. 单元测试

以下命令在本轮实际执行。未跑过的命令不计为通过。

| 范围 | 命令 | 结果 |
|---|---|---|
| Stargazer | `cd agents/stargazer && uv run pytest tests/test_access_check_mode.py tests/test_access_check_plugins.py tests/test_ssl_cer_info.py tests/test_script_probe.py tests/test_enterprise_remaining_probes.py tests/test_progress_callback.py tests/test_round_complete.py tests/test_snmp_facts_probe.py tests/test_custom_script_collector.py tests/test_probe_logging.py tests/test_nats_metrics_batch.py::test_structured_metrics_keep_row_collect_status_when_target_succeeds -q` | 162 passed |
| CMDB | `cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/cmdb/tests/test_collect_access_check.py apps/cmdb/tests/test_immediate_collection_views.py apps/cmdb/tests/test_ssl_cer_collection_pure.py apps/cmdb/tests/test_ssl_cer_node_params.py apps/cmdb/tests/test_collect_base_and_cloud_pure.py --no-cov -q` | 123 passed |
| 节点 one-shot 与配置文件下发 | `cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/cmdb/tests/test_node_params_multicred.py apps/cmdb/tests/test_network_config_file_node_params.py apps/node_mgmt/tests/test_telegraf_oneshot_service.py --no-cov -q` | 与上列 CMDB 合跑时合计 197 passed、2 skipped。skipped 是 Linux watchdog，本机不是 Linux |
| Web | `cd web && pnpm exec vitest run` 五个采集相关测试文件 | 23 passed |
| Web 静态检查 | 改动文件 ESLint；`pnpm type-check` | 均退出码 0。Node 版本提示 wanted `>=24.22.1 <25`，当前 `v24.15.0` |

本轮数据库用例使用 sqlite 内存库。本地虽有 PostgreSQL，但当前可服务页面的 API 不是本变更进程，没有把共享库切过来跑真实链路。

单元测试覆盖了规格点名的断言：自定义插件不走 MySQL 协议探测、测试准备期不拉取用户脚本、SSL 无登录不记凭据未配置、SSL 主机名不匹配仍通过、Redis 服务密码错误、网络配置文件不执行用户命令、全部不可达停在资源采集、部分失败后采集阶段仍保留逐目标原因、进度返回保留筛选。企业版无真实目标的对象补了 HighGo、Kingbase、宏杉、Storwize、EMC 的最小探测单元测试。本机通道成功映射为 `probe_ok` / `local_channel_ok`。测试执行器不发布采集结果。社区版 Nacos、HighGo、Server BMC 有回退探测。配置文件任务按目标子配置发起测试和立即采集，并等全部回传后再结束本轮。探测超时归连接超时。失败目标超过 3 条时进度保留余数。这些结果不能代替 R1–R21。

## 3.1 评审后已处理

- 自定义插件测试准备期不再拉取用户脚本。拉取失败不再挡住通用脚本探测。
- IBM Storwize 改为登录后读 `lssystem`。EMC 读 Unisphere version。Oracle ZFS 建会话后读 system。Infinidat 登录后读 system。HTTP 404/405 不再记通过。
- SSL 用本地证书夹具补了主机名不匹配仍通过。
- 探测关闭和存储登出日志补了模板、参数和哨兵测试。
- 社区版 Nacos 读健康检查，HighGo 读版本，Server BMC 读 `/redfish/v1/`。社区版 OceanBase 在 TCP 连通后仍返回不能测。
- 补了本机通道结论、测试不发布采集结果、自定义插件走 `custom_script_info`、K8s 立即采集拒绝、HDS VSP 登出日志、网络配置探测不回传配置正文、进度页厂商失败码回退。
- 范围判断同时排除 `task_type=ip`。
- ZStack、IBM DS、XSKY 的认证合同未交付。探测只区分连不上，连上后返回不能测，不再把 HTTP 2xx 记成通过。
- 配置文件和网络配置文件按 `cmdb_{task}_{uuid}` 子配置做 one-shot。测试展开全部目标。立即采集等全部回传后再结算；部分失败时成功目标继续写入，本轮记失败。
- 配置文件回传只有属于本任务的实例 UUID 才计入本轮结算。外来 UUID 不结束多目标运行。
- 共用探测超时归 `tcp_connect_timeout`。测试抽屉补了 `snmp_no_response`。失败样例超过 3 条时写「另有 N 个失败目标」。
- 部分失败的采集进度写「成功 N，失败 M」。全部失败仍写「成功 0，未完成 N」。无登录对象的凭据列留空。范围外任务的测试情况显示 —。

未做大范围探测包装去重、God 文件拆分，以及 TongRDS / IRIS / HANA 在驱动缺失时改记通过。这三类采集器本身没有可用驱动，TCP 连通不能证明登录成功。测试抽屉关闭后筛选不变，当前实现只清抽屉状态、不改列表地址；没有页面级关闭用例。一次 one-shot 最多 64 个子配置；超过这个数量的配置文件任务会在指令下发失败。

## 4. 本机前端观察

这些观察只证明本仓库前端的按钮和地址规则。接口仍由 vx0e 提供，不能证明本变更的探测、回程或立即采集失败上浮。

| 页面 | 看到的结果 |
|---|---|
| 插件总览 | 任务总数 26 |
| Redis `链路验证-redis` | 操作列有「测试」，测试情况有「查看」。本轮复核仍如此 |
| 主机 `链路验证-host` | 操作列有「测试」，测试情况有「查看」 |
| NetWork 5 条任务 | 每条都有「测试」和「查看」 |
| 自定义 Linux `nginx-linux-custom` | 有「测试」和「查看」 |
| 自定义 Windows `nginx-windows-custom` | 有「测试」和「查看」 |
| IP 发现 | 无「测试」按钮；测试情况为 —；操作为详情、立即采集、编辑、复制任务、删除 |
| K8S 3 条任务 | 无「测试」按钮，测试情况为 —；操作为详情、同步、编辑、复制任务、删除 |
| 地址 `?plugin=mysql&name=prod&exec_status=3&page=2` | 搜索框回填 `prod`，地址保持不变；结果为空时仍显示「暂无数据」和「无效页面」，筛选条件留在页面上 |

未打开测试抽屉做真实探测。此前打开 SSL「查看」只能证明 vx0e 对从未测试的任务返回「尚未测试」，GET 本身不校验本变更范围。

## 5. 链路测试

2026-12-23 起，没有真实目标的条目降级为 mock，只要求链路正常。下表按 2026-12-22 已记录的真实测试和 mock 结果重评。这些结果走隔离 Stargazer 或同一组 HTTP 入口，没有经过本变更 CMDB 页面写回。

| 编号 | 类型 | 证据 | 结果 |
|---|---|---|---|
| R1 | 协议库 | 当日 `postgresql` 错误密码落到 `system_error`。2026-12-23 隔离任务 32 已改为 `credential_rejected` | 当日部分通过。最终通过 |
| R2 | 云或虚拟化 API | 当日阿里云错误密钥为 `service_unavailable`。2026-12-23 隔离任务 34 已显示认证失败 | 当日链路通。最终通过 |
| R3 | 存储 API | `dell_unity` `netapp_ontap` mock 探测 `credential_ok`，采集成功 | mock 链路通 |
| R4 | SNMP | `network` 真实目标 `10.10.69.245` 探测 `credential_ok`，采集成功。`10.10.69.246` 为 `snmp_no_response` | 链路通 |
| R5 | Redfish | `physcial_server` Redfish mock 探测 `credential_ok`，采集成功 | mock 链路通 |
| R6 | IPMI | 当日 UDP mock 握手未完成。2026-12-23 隔离任务 78 到 80 通过 | 当日 mock 未通。最终通过 |
| R7 | SSL | `bklite.canway.net` 真实探测 `probe_ok`，采集成功。错误域名 `dns_resolution_failed` | 链路通 |
| R8 | Linux 脚本 | `host` mock SSH 通道探测 `credential_ok`，采集发布 `metrics.host_info` | mock 链路通 |
| R9 | 本机执行器 | `host` mock 在线执行器后探测 `probe_ok` / `local_channel_ok` | mock 链路通 |
| R10 | Windows WinRM | 当日只证明脚本 mock。2026-12-23 隔离任务 81、82 走 WinRM 通过 | 当日未单独证明。最终通过 |
| R11 | Redis 或 MongoDB | 当日 Redis 错误服务密码仍为 `credential_ok`。2026-12-23 任务 35 已改为 `service_credential_rejected` | 当日部分通过。最终通过 |
| R12 | 自定义插件 | `custom_script` mock 探测 `credential_ok`，采集成功 | mock 链路通 |
| R13 | 主机配置文件 | `config_file` mock 探测 `credential_ok`，采集成功 | mock 链路通 |
| R14 | 网络设备配置文件 | `network_config_file` SSH mock 探测 `credential_ok`，采集成功 | mock 链路通 |
| R15 | 立即采集，SSL 错误域名 | 2026-12-23 隔离 CMDB 已跑，见当日报告 | 通过 |
| R16 | 立即采集，SSL 一成一败 | 当日第一次同步读空。2026-12-23 任务 83 通过 | 当日部分通过。最终通过 |
| R17 | 立即采集，全部不可达 | 同上 | 通过 |
| R18 | 立即采集，协议库错误密码 | 当日中文不一致。2026-12-23 任务 37 通过 | 当日部分通过。最终通过 |
| R19 | 返回列表 | 隔离页面返回后仍是第 2 页和原筛选 | 通过 |
| R20 | 返回列表，任务详情 | 从详情进入进度页后返回，抽屉不自动打开 | 通过 |
| R21 | 互斥 | 页面禁用第二次动作，API 返回 409，原记录保持 | 通过 |

## 6. 后续复测

当日列出的 R1、R6、R10、R11、R16、R18 已在 2026-12-23 隔离环境复测通过。不要把当前页面上的「测试」「立即采集」打到共享实验库。最终记录见 `docs/validation/cmdb-collection-test-closed-loop-2026-12-23.md`。

## 7. 本机隔离 Stargazer 与 Telegraf 实测

2026-12-22 14:22 之后，本机 Docker 拉起隔离 NATS `127.0.0.1:4222`。本仓库 `agents/stargazer` 以 `NATS_URLS=nats://127.0.0.1:4222` 启动在 `8083`，`/api/health/ready` 返回 ready。回调由本机临时订阅接收，没有写入共享实验库，也没有经过 vx0e。

这组实测证明 Telegraf 或同一组 Stargazer HTTP 入口能完成探测和采集。按 2026-12-23 的口径，没有真实目标的条目用 mock 证明链路。第 5 节按这个口径重评。

| 对象 | 动作 | 实测结果 |
|---|---|---|
| SNMP `10.10.69.245` | `/api/collect/probe`，正确团体名 | 回调 `credential_ok` |
| SNMP `10.10.69.248` | `/api/collect/probe`，正确团体名 | 回调 `credential_ok` |
| SNMP `10.10.69.247` | 第一次 probe/collect | 当时 `snmp_no_response`。随后 `snmpget` 恢复后，再次 probe 为 `credential_ok`，collect 汇总采集成功 1 |
| SNMP `10.10.69.245` | `/api/collect/collect_info` | 发布 `metrics.snmp_facts`，`network_system` 与接口行 `collect_status=success` |
| SNMP `10.10.69.246` | 进程内 probe | 仍为 `snmp_no_response` |
| 阿里云广州 | probe 正确密钥 / 错误密钥 | 正确为 `credential_ok`。错误密钥为 `service_unavailable` |
| 阿里云广州 | collect | 汇总采集成功 1，发布成功 1 |
| 腾讯云 | probe 正确密钥 / 错误密钥 | 正确为 `credential_ok`。错误密钥为 `credential_rejected` / `authentication_failed` |
| 腾讯云 | collect | 汇总采集成功 1，发布成功 1。`qcloud_pulsar_cluster` 因 Limit exceeded 被跳过 |
| VMware `10.10.16.254` | probe 正确密码 / 错误密码 | 正确为 `credential_ok`。错误密码为 `credential_rejected` / `credential_user_or_password` |
| VMware `10.10.16.254` | collect | 汇总采集成功 1，发布成功 1。`get_vms summary: total=44, collected=35, skipped_templates=9, failed=0` |
| Telegraf 1.34 one-shot | SNMP `10.10.69.245` probe | Telegraf 退出码 0，回调 `credential_ok` |
| Telegraf 1.34 one-shot | VMware collect | Telegraf 收到 `status=accepted`。Stargazer 汇总采集成功 1，发布成功 1 |

2026-12-22 16:13，同一套隔离 NATS 和本仓库 Stargazer 再次就绪。回调仍由本机临时订阅接收。Redis 没有 fusion-collectors 执行器，本机临时订阅 `ssh.execute.scene-redis` 后在本机执行 `true`、`redis-cli PING` 和 `redis_default_discover.sh`。这不是采集节点上的正式执行器。

| 对象 | 动作 | 实测结果 |
|---|---|---|
| SSL `bklite.canway.net` | `/api/collect/probe` | 回调 `probe_ok` |
| SSL `no-such-ssl.invalid` | `/api/collect/probe` | 回调 `network_unreachable` / `dns_resolution_failed` |
| SSL `bklite.canway.net` | `/api/collect/collect_info` | 发布 `metrics.ssl_cer_info`，`collect_status=success`。签发者 DigiCert `Encryption Everywhere DV TLS CA - G2`，到期 `2027-01-15 23:59:59` |
| PostgreSQL `10.10.41.149:5432` 库 `bklite` | `/api/collect/probe`，正确密码 | 回调 `credential_ok` |
| PostgreSQL `10.10.41.149:5432` 库 `bklite` | `/api/collect/probe`，错误密码 | 回调 `system_error` / `system_error`。psycopg 连接失败的 `sqlstate` 为空，分类器只认 `28P01`，随后把异常上浮 |
| PostgreSQL `10.10.41.149:5432` 库 `bklite` | `/api/collect/collect_info` | 汇总采集成功 1，发布成功 1。版本 `15.18 (Debian 15.18-1.pgdg13+1)`，`max_conn=100` |
| Redis `127.0.0.1:6379` | `/api/collect/probe`，正确服务密码 | 回调 `credential_ok`。`redis-cli PING` 返回 `PONG` |
| Redis `127.0.0.1:6379` | `/api/collect/probe`，错误服务密码 | 回调仍为 `credential_ok`。本机 `redis-cli PING` 打印 `NOAUTH Authentication required.`，退出码仍是 0；探测只看执行成功，没有核对 `PONG` |
| Redis `127.0.0.1:6379` | `/api/collect/collect_info` | 发布 `metrics.redis_info`，`collect_status=success`。版本 `6.2.4`，`inst_name=127.0.0.1-redis-6379`，`database_role=master` |

2026-12-22 16:28，同一套隔离 NATS 和本仓库 Stargazer 再次就绪。脚本采集没有客户环境目标，执行器改由本机临时订阅 mock：探测命令返回成功，采集命令返回可解析 JSON。这证明 Stargazer 探测、脚本通道、解析和指标发布这条链路能走通，不证明客户机上的真实脚本输出。回调仍由本机临时订阅接收，没有写入共享实验库，也没有经过 vx0e。

| 对象 | 动作 | 实测结果 |
|---|---|---|
| 主机 `host`，SSH 通道 | mock probe / collect | 探测 `credential_ok`。采集发布 `metrics.host_info`，含 host、mount、nic，`collect_status=success` |
| 主机 `host`，本机执行器 | mock `get_nodes_by_ips` 返回在线执行器后 probe | 走 `local.execute.scene-mock`。回调 `probe_ok` / `local_channel_ok` |
| 社区版其余 job 插件 | mock probe / collect | `activemq` `apache` `ceph` `config_file` `consul` `custom_script` `dameng` `db2` `docker` `es` `etcd` `haproxy` `hbase` `hyperv_host` `iis` `jboss` `jetty` `kafka` `keepalived` `memcached` `minio` `nginx` `openresty` `pgsql` `physcial_server` `rabbitmq` `rocketmq` `spark` `squid` `tidb` `tomcat` `tongweb` `tuxedo` `weblogic` `websphere` `zookeeper` 均为探测 `credential_ok`，采集成功 1 |
| MongoDB | 第一次 mock collect | 失败。mock 把发现脚本里的 `mongosh` 当成服务探测，返回了 `1`，解析失败。修正 mock 后重跑：探测 `credential_ok`，采集发布 `metrics.mongodb`，`collect_status=success` |
| 企业版 overlay job 插件 | mock probe / collect | `ad_exchange` `aix` `apusic` `bes` `brocade_fc` `cics` `cisco_fc` `dameng` `domestic_linux` `exchange` `gbase8s` `hdfs` `hmc` `hpux` `ibmmq` `ihs` `informix` `inforsuite_as` `mycat` `oscar` `pc` `redis_sentinel` `storm` `sybase` `tonggtp` `tonglinkq` `yarn` 均为探测 `credential_ok`，采集成功 1 |

2026-12-22 16:35 起，同一套隔离 NATS 和本仓库 Stargazer 再次就绪。协议插件没有客户环境目标，远端改由本机 mock：MySQL/PostgreSQL/Oracle 用独立容器，HTTP/HTTPS、SSH、SNMP、TCP 探测口返回可解析响应。Stargazer 仍走 `/api/collect/probe` 和 `/api/collect/collect_info`。回调由本机临时订阅接收，没有写入共享实验库，也没有经过 vx0e。这证明探测、协议调用、解析和指标发布这条链路，不证明客户侧真实 API 字段。企业版 overlay 存在时，运行时加载 overlay 采集器。

本轮 mock 探测且采集都成功的对象：`mysql` `gbase8a` `kingbase` `opengauss` `vastbase` `greenplum` `oracle` `influxdb` `fusioninsight` `dell_unity` `netapp_ontap` `netapp_cluster` `storage` `dell_powerstore` `hp_3par` `pure_array` `hds_vsp` `physcial_server` Redfish `network_topo` `macrosan` `security_device` `tape_library` `network_config_file` `openstack` `nutanixhci` `fusioncompute` `h3c_cas` `inspurincloudrail` `sangforhci` `sangforscp` `smartx` `winsphere`。

| 插件 | mock 目标 | 探测 | 采集 | 结果 |
|---|---|---|---|---|
| mysql | 本机 MySQL `13306` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| gbase8a | 本机 MySQL `13306` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| kingbase | 本机 PostgreSQL `15432` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| opengauss | 本机 PostgreSQL `15432` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| vastbase | 本机 PostgreSQL `15432` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| greenplum | 本机 PostgreSQL `15432` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| oracle | 本机 Oracle `1521` 服务 `FREE` | 第一次容器未就绪，`tcp_connection_refused`。就绪后重跑 `credential_ok` | 重跑成功 1，发布 1 | 链路通 |
| influxdb | HTTP mock `18080` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| fusioninsight | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| dell_unity | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| netapp_ontap | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| netapp_cluster | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| storage / OceanStor | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| dell_powerstore | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| hp_3par | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| pure_array | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| hds_vsp | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| physcial_server Redfish | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| network_topo | SNMP mock UDP `1161` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| macrosan | SNMP mock UDP `1161` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| security_device | SNMP mock UDP `1161` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| tape_library | SNMP mock UDP `1161` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| network_config_file | SSH mock `2222` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| openstack | HTTP mock `5000/8774/8776/9696` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| nutanixhci | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | 链路通 |
| fusioncompute | HTTPS mock `18443` | 第一次登录契约不符，`authentication_failed`。补 mock 后 `credential_ok` | 重跑成功 1，发布 1 | 链路通 |
| h3c_cas | HTTPS mock `18443` | 第一次 `service_unavailable`。补 mock 后 `credential_ok` | 重跑成功 1，发布 1 | 链路通 |
| inspurincloudrail | HTTPS mock `18443` | 第一次 `authentication_failed`。补 mock 后 `credential_ok` | 重跑成功 1，发布 1 | 链路通 |
| sangforhci | HTTPS mock `18443` | 第一次 `authentication_failed`。补 mock 后 `credential_ok` | 重跑成功 1，发布 1 | 链路通 |
| sangforscp | HTTPS mock `18443` | 第一次 `service_unavailable`。补 mock 后 `credential_ok` | 重跑成功 1，发布 1 | 链路通 |
| smartx | HTTP mock `18080` | 第一次 HTTPS 校验失败。改 HTTP 后 `credential_ok` | 补集群清单后成功 1，发布 1 | 链路通 |
| winsphere | HTTPS mock `18443`，`https_port=18443` | `credential_ok` | 补分页 `total/start` 后成功 1，发布 8 类对象 | 链路通 |
| tdsql | 本机 MySQL `13306` | `credential_ok` | 失败。`list_all_resources` 同步返回 dict，执行器 `await` 得到 TypeError | 探测通，采集契约失败 |
| oceanbase | 本机 MySQL `13306` | `credential_ok` | 失败。同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| highgo | 本机 PostgreSQL `15432` | `credential_ok` | 失败。同步方法调用异步父类且未 await，`'coroutine' object has no attribute 'get'` | 探测通，采集契约失败 |
| nacos | HTTP mock `18080` | `credential_ok` | 失败。同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| server_bmc | HTTPS mock `18443` | `credential_ok` | 失败。同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| f5 | SNMP/HTTPS mock | `unsupported` | 失败。同步 `list_all_resources`，TypeError | 探测未实现，采集契约失败 |
| ovirt | HTTPS mock URL `https://127.0.0.1:18443` | 目标写成 URL 后 `credential_ok` | 失败。同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| vcd | HTTPS mock URL `https://127.0.0.1:18443` | 目标写成 URL 后 `credential_ok` | 失败。同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| ariaops | HTTPS mock URL `https://127.0.0.1:18443` | 目标写成 URL 且关闭证书校验后 `credential_ok` | 失败。同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| aws | HTTPS mock URL `https://127.0.0.1:18443` | 目标写成 URL 后 `credential_ok` | 失败。同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| ambari | HTTP mock `18080` | `credential_ok` | 失败。overlay 采集 `NotImplementedError` | 探测通，采集未实现 |
| couchbase | HTTP mock `18080` | `credential_ok` | 失败。overlay 采集 `NotImplementedError` | 探测通，采集未实现 |
| ibm_storwize | HTTPS mock `18443` | 补 token 后 `credential_ok` | 失败。`AccountInventory` 采集未实现 | 探测通，采集未实现 |
| oraclezfs | HTTPS mock `18443` | 补 session 头后 `credential_ok` | 失败。`AccountInventory` 采集未实现 | 探测通，采集未实现 |
| emc_symmetrix | HTTPS mock `18443` | `credential_ok` | 失败。`AccountInventory` 采集未实现 | 探测通，采集未实现 |
| infinidat | HTTPS mock `18443` | `credential_ok` | 失败。`AccountInventory` 采集未实现 | 探测通，采集未实现 |
| ibm_ds | HTTPS mock `18443`，证书补 IP SAN 并信任 mock CA | `unsupported` | 失败。采集 `NotImplementedError` | 探测返回不能测，采集未实现 |
| xsky | HTTPS mock `18443`，证书补 IP SAN 并信任 mock CA | `unsupported` | 失败。采集 `NotImplementedError` | 探测返回不能测，采集未实现 |
| zstack | HTTPS mock `18443`，证书补 IP SAN 并信任 mock CA | `unsupported` | 失败。采集 `NotImplementedError` | 探测返回不能测，采集未实现 |
| iris | TCP mock `1972` | `unsupported`。本机无 iris 驱动，TCP 连通后返回不能测 | 失败。overlay 采集 `NotImplementedError` | 探测返回不能测，采集未实现 |
| sap_hana | TCP mock `30015` | `unsupported`。本机无 hdbcli，TCP 连通后返回不能测 | 失败。overlay 采集 `NotImplementedError` | 探测返回不能测，采集未实现 |
| tongrds | 本机端口探测 | `unsupported` | 失败。overlay 采集 `NotImplementedError` | 探测返回不能测，采集未实现 |
| manageone | HTTPS mock `18443` | `credential_ok` | 失败。`CwManageone` 无 `list_hosts` | 探测通，采集失败 |
| mssql | TCP mock `1433` | `system_error`。本机缺少 ODBC Driver 17 | 失败。同样缺驱动 | 本机驱动缺失，链路未通 |
| physcial_server IPMI | UDP mock `6230` | `service_unavailable` | 失败。mock BMC 的 RAKP2 打包长度不匹配 | mock 握手未完成 |
| hwcloud | HTTP mock URL | `service_unavailable`。SDK 仍请求公网 IAM，证书校验失败 | 失败 | 自定义 host 未把 SDK 指到 mock |
| volcengine | HTTP mock URL | `service_unavailable` / `volcengine_probe_failed`。请求走了 HTTPS，本机 mock 未收到 | 失败，URLError | mock 未接到 SDK 请求 |
| azure | 无本地 mock 可接 | `authentication_failed`。插件请求 `login.microsoftonline.com` | 失败，Azure authentication failed | 公网登录地址，本地 mock 接不到 |
| azurelocal | HTTPS mock `18443` | `authentication_failed` | 失败，SSLError | 登录未落到 mock 契约 |
| azurelocal_cmdb | HTTPS mock `18443` | `authentication_failed` | 失败。采集在 2.45ms 内结束，缺少 `resource_uri` | 探测和采集都未通 |
| hyperv | 无采集器 | `system_error`。protocol 执行器缺少 collector | 失败，同样缺少 collector | 社区版 plugin.yml 无采集实现 |

此前已真实测过、本轮未再 mock 的协议对象：`aliyun` `qcloud` `vmware_vc` `network` `ssl_cer` `postgresql`。`ip` 发现不在本次测试范围。

第 5 节已按 2026-12-23 的 mock 链路口径重评。R15 到 R21 的隔离 CMDB 复测见 `docs/validation/cmdb-collection-test-closed-loop-2026-12-23.md`。

凭据未写入本文。
