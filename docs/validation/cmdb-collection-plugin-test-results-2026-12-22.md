# 配置采集插件测试结果

> 执行日期：2026-12-22
>
> 规格：`specs/changes/cmdb-collection-test-closed-loop/spec.md`
>
> 过程记录：`docs/validation/cmdb-collection-test-closed-loop-2026-12-22.md`
>
> 分支：`enhance/cmdb-collect-detail-sync-wait`

本文按插件记录 2026-12-22 的探测和采集结果。社区版 `agents/stargazer/plugins/inputs` 有 64 个 `plugin.yml`。企业版 overlay `agents/stargazer/enterprise/plugins/inputs` 有 70 个 `plugin.yml`。两边都有 `dameng`，运行时优先 overlay，因此去重后 133 个插件。

核对命令：

```bash
cd agents/stargazer
find plugins/inputs -name plugin.yml | wc -l
find enterprise/plugins/inputs -name plugin.yml | wc -l
```

## 1. 结论

133 个插件都有记录。7 个对真实目标跑过隔离 Stargazer 探测和采集。64 个脚本插件用 mock 执行器跑通探测和采集。2026-12-22 有 31 个协议插件用 mock 目标跑通探测和采集，18 个插件 mock 未通。2026-12-23 修复采集执行器对同步 `list_all_resources` 的兼容后，复测了原先因 TypeError 或 coroutine 失败的 10 个插件。其中 9 个探测和采集都成功，`f5` 采集成功、探测仍返回 `unsupported`。当前 mock 协议链路通 40 个，mock 未通 9 个。12 个插件的采集本来就没做。`ip` 不做连通性测试。2026-12-23 已在隔离 CMDB 上跑通 IP 发现立即采集，见 `docs/validation/cmdb-collection-test-closed-loop-2026-12-23.md`。

这些结果证明的是隔离 NATS、本仓库 Stargazer、回调订阅这一段。2026-12-23 起，没有真实目标的插件按 mock 收口，只要求链路正常。mock 链路通的插件按该口径记通过。同日确认：采集未实现本轮不管；`f5` `manageone` `mssql` `hwcloud` `volcengine` `azure` `azurelocal` `azurelocal_cmdb` `hyperv` 本轮不再测试。R15 到 R21 的隔离 CMDB 复测见 `docs/validation/cmdb-collection-test-closed-loop-2026-12-23.md`。会话汇总见 `docs/validation/cmdb-collection-test-session-summary-2026-12-23.md`。规格状态是 `done`。

凭据未写入本文。

## 2. 分类口径

| 分类 | 含义 |
|---|---|
| 真实测试 | 目标是用户提供的真实主机、云账号或本机真实服务。Stargazer 走 `/api/collect/probe` 和 `/api/collect/collect_info`。 |
| mock 链路通 | 没有客户环境目标。远端或脚本输出由本机 mock 提供。探测和采集都成功。这证明调用链路，不证明客户侧真实字段。 |
| 采集未实现 | 采集器 `list_all_resources()` 抛出 `NotImplementedError`。社区版占位实现返回空列表。overlay 改成显式失败，避免空结果被当成采集成功。 |
| mock 未通 | 做过 mock，探测或采集失败。失败原因是采集契约、本机驱动、mock 接不住 SDK，或插件没有采集器。 |
| 范围外 | 规格排除测试。`ip` 仍支持立即采集。K8s 没有 Stargazer `plugin.yml`，测试和立即采集都不做。 |

企业版 overlay 存在时，运行时加载 overlay 采集器。下表的「来源」按这次实际加载的一侧记录。

## 3. 汇总

| 分类 | 数量 | 插件 |
|---|---|---|
| 真实测试 | 7 | `aliyun` `network` `postgresql` `qcloud` `redis` `ssl_cer` `vmware_vc` |
| mock 脚本链路通 | 64 | 见第 5 节 |
| mock 协议链路通 | 40 | 见第 6 节和第 11 节 |
| 采集未实现 | 12 | `ambari` `couchbase` `emc_symmetrix` `ibm_ds` `ibm_storwize` `infinidat` `iris` `oraclezfs` `sap_hana` `tongrds` `xsky` `zstack` |
| mock 未通 | 9 | `f5` `manageone` `mssql` `hwcloud` `volcengine` `azure` `azurelocal` `azurelocal_cmdb` `hyperv`。`f5` 采集已通，探测仍返回不能测 |
| 范围外 | 1 | `ip` |
| 合计 | 133 | |

`physcial_server` 记在 mock 脚本链路通。同一插件的 Redfish 通道 mock 探测和采集成功。IPMI 通道在 2026-12-23 用 pyghmi BMC 模拟器补测通过，见闭环报告 R6。

## 4. 真实测试

隔离环境是本机 Docker NATS `127.0.0.1:4222`，本仓库 Stargazer 监听 `8083`。回调由本机临时订阅接收。没有写入共享实验库，也没有经过 vx0e。

| 插件 | 来源 | 目标 | 探测 | 采集 | 结果 |
|---|---|---|---|---|---|
| `network` | 社区版 | SNMP `10.10.69.245` `10.10.69.248` `10.10.69.247` | 正确团体名为 `credential_ok` | `10.10.69.245` 发布 `metrics.snmp_facts`，`network_system` 与接口行 `collect_status=success` | 链路通。`10.10.69.246` 仍为 `snmp_no_response`。`10.10.69.247` 第一次无响应，恢复后再次探测和采集成功 |
| `aliyun` | 社区版 | 阿里云广州；隔离错误密钥 | 正确密钥 `credential_ok`。隔离任务 34 错误密钥抽屉为「凭据不正确 / 认证失败」 | 汇总采集成功 1，发布成功 1 | 链路通。错误密钥已显示认证失败 |
| `qcloud` | 社区版 | 腾讯云 | 正确密钥 `credential_ok`。错误密钥 `credential_rejected` / `authentication_failed` | 汇总采集成功 1，发布成功 1。`qcloud_pulsar_cluster` 因 Limit exceeded 被跳过 | 链路通 |
| `vmware_vc` | 社区版 | VMware `10.10.16.254` | 正确密码 `credential_ok`。错误密码 `credential_rejected` / `credential_user_or_password` | 汇总采集成功 1，发布成功 1。`get_vms summary: total=44, collected=35, skipped_templates=9, failed=0` | 链路通 |
| `ssl_cer` | 社区版 | `bklite.canway.net` | 正确域名 `probe_ok`。`no-such-ssl.invalid` 为 `network_unreachable` / `dns_resolution_failed` | 发布 `metrics.ssl_cer_info`，`collect_status=success` | 链路通 |
| `postgresql` | 社区版 | 隔离 mock `127.0.0.1:15432` | 任务 33 正确密码 `credential_ok`。任务 32 错误密码 `credential_rejected` / `credential_user_or_password` | 早前真实目标采集成功 1，版本 `15.18` | 错误密码已落到凭据不正确 |
| `redis` | 社区版 | 本机 `127.0.0.1:6379` | 任务 36 正确服务密码 `credential_ok`。任务 35 错误服务密码 `service_credential_rejected` | 早前正确密码发布 `metrics.redis_info`，版本 `6.2.4` | 错误服务密码已落到服务凭据不正确 |

同一轮还用 Telegraf 1.34 one-shot 跑了 SNMP `10.10.69.245` 探测和 VMware 采集，退出码和采集汇总与上表一致。

`host` 没有进入本仓库隔离 Stargazer 的真实 SSH 探测和采集。本机密钥登不上 `10.10.41.149`，堡垒机资产列表里也没有这台机器。实验环境已有主机采集样本：VictoriaMetrics 里 `10.10.41.149` 的 `host_info_gauge` 为 `collect_status=success`，主机名 `weops-lite`，系统 Debian GNU/Linux 12。那是实验环境自己的 `stargazer-10.10.41.149` 采到的，页面接口仍是 vx0e，不能记成本变更隔离链路的真实测试。本变更对 `host` 的隔离验证是 mock，见第 5 节。

## 5. mock 脚本链路通

2026-12-22 16:28，脚本采集没有客户环境目标。执行器改由本机临时订阅 mock：探测命令返回成功，采集命令返回可解析 JSON。这证明 Stargazer 探测、脚本通道、解析和指标发布，不证明客户机上的真实脚本输出。

| 插件 | 来源 | 探测 | 采集 | 结果 |
|---|---|---|---|---|
| `host` | 社区版 | SSH 通道 `credential_ok`。本机执行器 mock 后 `probe_ok` / `local_channel_ok` | 发布 `metrics.host_info`，含 host、mount、nic，`collect_status=success` | mock 链路通 |
| `mongodb` | 社区版 | 修正 mock 后 `credential_ok` | 第一次 mock 把发现脚本里的 `mongosh` 当成服务探测，解析失败。修正后发布 `metrics.mongodb`，`collect_status=success` | mock 链路通 |
| `activemq` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `apache` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `ceph` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `config_file` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `consul` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `custom_script` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `db2` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `docker` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `es` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `etcd` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `haproxy` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `hbase` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `hyperv_host` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `iis` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `jboss` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `jetty` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `kafka` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `keepalived` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `memcached` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `minio` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `nginx` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `openresty` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `pgsql` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `physcial_server` | 社区版 | SSH 脚本通道 `credential_ok` | 成功 1 | mock 脚本链路通。Redfish 见第 6 节。IPMI 见第 8 节 |
| `rabbitmq` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `rocketmq` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `spark` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `squid` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `tidb` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `tomcat` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `tongweb` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `tuxedo` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `weblogic` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `websphere` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `zookeeper` | 社区版 | `credential_ok` | 成功 1 | mock 链路通 |
| `ad_exchange` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `aix` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `apusic` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `bes` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `brocade_fc` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `cics` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `cisco_fc` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `dameng` | overlay | `credential_ok` | 成功 1 | mock 链路通。社区版同名插件被 overlay 覆盖 |
| `domestic_linux` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `exchange` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `gbase8s` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `hdfs` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `hmc` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `hpux` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `ibmmq` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `ihs` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `informix` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `inforsuite_as` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `mycat` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `oscar` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `pc` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `redis_sentinel` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `storm` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `sybase` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `tonggtp` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `tonglinkq` | overlay | `credential_ok` | 成功 1 | mock 链路通 |
| `yarn` | overlay | `credential_ok` | 成功 1 | mock 链路通 |

`hyperv_host`、`iis`、`ad_exchange`、`exchange`、`pc` 走的是脚本 mock，不是真实 WinRM。

## 6. mock 协议链路通

2026-12-22 16:35 起，协议插件没有客户环境目标。MySQL、PostgreSQL、Oracle 用独立容器。HTTP、HTTPS、SSH、SNMP、TCP 探测口返回可解析响应。Stargazer 仍走 `/api/collect/probe` 和 `/api/collect/collect_info`。

| 插件 | 来源 | mock 目标 | 探测 | 采集 | 结果 |
|---|---|---|---|---|---|
| `mysql` | 社区版 | 本机 MySQL `13306` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `gbase8a` | 社区版 | 本机 MySQL `13306` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `kingbase` | 社区版 | 本机 PostgreSQL `15432` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `opengauss` | 社区版 | 本机 PostgreSQL `15432` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `vastbase` | 社区版 | 本机 PostgreSQL `15432` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `greenplum` | 社区版 | 本机 PostgreSQL `15432` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `oracle` | 社区版 | 本机 Oracle `1521` 服务 `FREE` | 容器就绪后 `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `influxdb` | 社区版 | HTTP mock `18080` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `fusioninsight` | 社区版 | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `dell_unity` | 社区版 | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `netapp_ontap` | 社区版 | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `oceanstor` | 社区版 | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | mock 链路通。`model_id` 是 `storage` |
| `network_topo` | 社区版 | SNMP mock UDP `1161` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `network_config_file` | 社区版 | SSH mock `2222` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `physcial_server` Redfish | 社区版 | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | mock 链路通。插件主分类仍是第 5 节脚本 mock |
| `netapp_cluster` | overlay | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `dell_powerstore` | overlay | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `hp_3par` | overlay | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `pure_array` | overlay | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `hds_vsp` | overlay | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `macrosan` | overlay | SNMP mock UDP `1161` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `security_device` | overlay | SNMP mock UDP `1161` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `tape_library` | overlay | SNMP mock UDP `1161` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `openstack` | overlay | HTTP mock `5000/8774/8776/9696` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `nutanixhci` | overlay | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `fusioncompute` | overlay | HTTPS mock `18443` | 补登录契约后 `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `h3c_cas` | overlay | HTTPS mock `18443` | 补 mock 后 `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `inspurincloudrail` | overlay | HTTPS mock `18443` | 补 mock 后 `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `sangforhci` | overlay | HTTPS mock `18443` | 补 mock 后 `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `sangforscp` | overlay | HTTPS mock `18443` | 补 mock 后 `credential_ok` | 成功 1，发布 1 | mock 链路通 |
| `smartx` | overlay | HTTP mock `18080` | 改 HTTP 后 `credential_ok` | 补集群清单后成功 1，发布 1 | mock 链路通 |
| `winsphere` | overlay | HTTPS mock `18443`，`https_port=18443` | `credential_ok` | 补分页后成功 1，发布 8 类对象 | mock 链路通 |

## 7. 采集未实现

这 12 个插件的配置清单采集本来就没做。mock 可以让部分探测通过，采集函数仍抛出 `NotImplementedError`。

| 插件 | 来源 | 探测 | 采集 | 结果 |
|---|---|---|---|---|
| `ambari` | overlay | HTTP mock `18080`，`credential_ok`。社区基类 `GET /api/v1/clusters` | overlay 抛出 `Native inventory collection is not implemented` | 探测通，采集未实现 |
| `couchbase` | overlay | HTTP mock `18080`，`credential_ok`。社区基类 `GET /pools` | 同上 | 探测通，采集未实现 |
| `ibm_storwize` | overlay | HTTPS mock `18443`，补 token 后 `credential_ok` | `AccountInventory` 抛出 `Storage API authentication is defined; inventory collection is not implemented` | 探测通，采集未实现 |
| `oraclezfs` | overlay | HTTPS mock `18443`，补 session 头后 `credential_ok` | 同上 | 探测通，采集未实现 |
| `emc_symmetrix` | overlay | HTTPS mock `18443`，`credential_ok` | 同上 | 探测通，采集未实现 |
| `infinidat` | overlay | HTTPS mock `18443`，`credential_ok` | 同上 | 探测通，采集未实现 |
| `ibm_ds` | overlay | 证书补 IP SAN 并信任 mock CA 后 `unsupported`。`GET https://host:port/` 成功后固定返回不能测 | 抛出 `Inventory authentication contract is not implemented` | 探测返回不能测，采集未实现 |
| `xsky` | overlay | 同上 | 同上 | 探测返回不能测，采集未实现 |
| `zstack` | overlay | 同上 | 同上 | 探测返回不能测，采集未实现 |
| `iris` | overlay | TCP mock `1972`，`unsupported`。本机无 iris 驱动，TCP 连通后返回不能测 | overlay 抛出 `Native inventory collection is not implemented` | 探测返回不能测，采集未实现 |
| `sap_hana` | overlay | TCP mock `30015`，`unsupported`。本机无 hdbcli，TCP 连通后返回不能测 | 同上 | 探测返回不能测，采集未实现 |
| `tongrds` | overlay | 本机端口探测，`unsupported`。TCP 连通后固定返回不能测 | 同上 | 探测返回不能测，采集未实现 |

社区版 `ambari`、`couchbase`、`iris`、`sap_hana`、`tongrds` 的采集方法是占位实现，返回空列表。这次运行时加载的是 overlay。

## 8. mock 未通

这些插件有采集代码，或至少有探测代码。mock 没有把探测和采集都跑通。它们和「采集未实现」不是一类。下表是 2026-12-22 的原始结果。2026-12-23 对其中 10 个采集契约失败插件的复测见第 11 节。

| 插件 | 来源 | 探测 | 采集 | 结果 |
|---|---|---|---|---|
| `tdsql` | overlay | 本机 MySQL `13306`，`credential_ok` | `list_all_resources` 同步返回 dict，执行器 `await` 得到 TypeError | 探测通，采集契约失败 |
| `oceanbase` | overlay | 本机 MySQL `13306`，`credential_ok` | 同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| `highgo` | overlay | 本机 PostgreSQL `15432`，`credential_ok` | 同步方法调用异步父类且未 await，`'coroutine' object has no attribute 'get'` | 探测通，采集契约失败 |
| `nacos` | overlay | HTTP mock `18080`，`credential_ok` | 同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| `server_bmc` | overlay | HTTPS mock `18443`，`credential_ok` | 同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| `f5` | overlay | SNMP 或 HTTPS mock，`unsupported` | 同步 `list_all_resources`，TypeError | 探测未实现，采集契约失败 |
| `ovirt` | overlay | 目标写成 HTTPS mock URL 后 `credential_ok` | 同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| `vcd` | overlay | 目标写成 HTTPS mock URL 后 `credential_ok` | 同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| `ariaops` | overlay | 目标写成 HTTPS mock URL 且关闭证书校验后 `credential_ok` | 同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| `aws` | overlay | 目标写成 HTTPS mock URL 后 `credential_ok` | 同步 `list_all_resources`，TypeError | 探测通，采集契约失败 |
| `manageone` | overlay | HTTPS mock `18443`，`credential_ok` | `CwManageone` 无 `list_hosts` | 探测通，采集失败 |
| `mssql` | 社区版 | TCP mock `1433`，`system_error`。本机缺少 ODBC Driver 17 | 同样缺驱动 | 本机驱动缺失，链路未通 |
| `physcial_server` IPMI | 社区版 | 2026-12-22 UDP mock `6230` 为 `service_unavailable`，RAKP2 打包长度不匹配 | 脚本和 Redfish 通道已通 | 2026-12-23 改用 pyghmi BMC 后，隔离任务 78 到 80 通过。见闭环报告 R6 |
| `hwcloud` | 社区版 | HTTP mock URL，`service_unavailable`。SDK 仍请求公网 IAM，证书校验失败 | 失败 | 自定义 host 未把 SDK 指到 mock |
| `volcengine` | 社区版 | HTTP mock URL，`service_unavailable` / `volcengine_probe_failed`。请求走了 HTTPS，本机 mock 未收到 | 失败，URLError | mock 未接到 SDK 请求 |
| `azure` | overlay | 插件请求 `login.microsoftonline.com`，`authentication_failed` | 失败，Azure authentication failed | 公网登录地址，本地 mock 接不到 |
| `azurelocal` | overlay | HTTPS mock `18443`，`authentication_failed`，SSLError | 失败 | 登录未落到 mock 契约 |
| `azurelocal_cmdb` | overlay | HTTPS mock `18443`，`authentication_failed` | 采集在 2.45ms 内结束，缺少 `resource_uri` | 探测和采集都未通 |
| `hyperv` | 社区版 | `system_error`。protocol 执行器缺少 collector | 同样缺少 collector | 社区版 `plugin.yml` 无采集实现 |

`hyperv` 的 `plugin.yml` 只有 protocol 执行器，没有 collector。这和 overlay 显式 `NotImplementedError` 不同，所以记在 mock 未通，不记在第 7 节。

## 9. 范围外

| 对象 | 测试 | 立即采集 | 说明 |
|---|---|---|---|
| `ip` | 不做 | 仍支持 | 规格排除测试。2026-12-23 隔离 CMDB 任务 43 对 `127.0.0.1/32` 做了 TCP 扫描，立即采集写回成功 |
| K8s | 不做 | 不做 | Stargazer `plugins/inputs` 和 overlay 都没有 K8s `plugin.yml` |

## 10. 和链路测试的关系

第 4 节到第 8 节都没有走本变更 CMDB 页面写回。2026-12-23 起，没有真实目标的插件用 mock 证明 Stargazer 探测和采集链路。R1 到 R14 的最终结果以 `docs/validation/cmdb-collection-test-closed-loop-2026-12-23.md` 第 5 节为准。R15 到 R21 和 IP 发现立即采集也以该报告为准。

## 11. 2026-12-23 采集契约复测

执行器恢复对同步 `list_all_resources` 的兼容后，在同一套隔离链路上复测原先因 TypeError 或 coroutine 失败的 10 个插件。Stargazer `127.0.0.1:8083`，NATS `127.0.0.1:4222`。MySQL mock `13306`，PostgreSQL mock `15432`，HTTP mock `18080`，HTTPS mock `18443`。`ovirt`、`vcd`、`ariaops`、`aws` 的请求目标写成 `https://127.0.0.1:18443`。`oceanbase` 连接的 mock 库需要事先存在。本轮 Stargazer 日志没有再出现 TypeError，也没有再出现 `'coroutine' object has no attribute 'get'`。

| 插件 | mock 目标 | 探测 | 采集 | 相对 2026-12-22 |
|---|---|---|---|---|
| `tdsql` | 本机 MySQL `13306` | `credential_ok` | 成功 1，发布 1 | 采集契约失败改为 mock 链路通 |
| `oceanbase` | 本机 MySQL `13306` | `credential_ok` | 成功 1，发布 4 | 采集契约失败改为 mock 链路通。mock MySQL 没有 OceanBase 函数和系统表，插件把这些查询失败记成空结果后仍返回成功 |
| `highgo` | 本机 PostgreSQL `15432` | `credential_ok` | 成功 1，发布 1 | coroutine 失败改为 mock 链路通 |
| `nacos` | HTTP mock `18080` | `credential_ok` | 成功 1，发布 4 | 采集契约失败改为 mock 链路通 |
| `server_bmc` | HTTPS mock `18443` | `credential_ok` | 成功 1，发布 6 | 采集契约失败改为 mock 链路通 |
| `f5` | HTTPS mock `18443` | `unsupported` | 成功 1，发布 1 | 采集契约失败已消失。探测仍返回不能测，采集仍是返回主机字段的占位实现 |
| `ovirt` | HTTPS mock URL `https://127.0.0.1:18443` | `credential_ok` | 成功 1，发布 2 | 采集契约失败改为 mock 链路通 |
| `vcd` | HTTPS mock URL `https://127.0.0.1:18443` | `credential_ok` | 成功 1，发布 2 | 采集契约失败改为 mock 链路通 |
| `ariaops` | HTTPS mock URL `https://127.0.0.1:18443` | `credential_ok` | 成功 1，发布 2 | 采集契约失败改为 mock 链路通 |
| `aws` | HTTPS mock URL `https://127.0.0.1:18443` | `credential_ok` | 成功 1，发布 10 | 采集契约失败改为 mock 链路通 |

同日契约单测：`tests/test_async_plugin_contract.py` 和 `tests/test_enterprise_remaining_probes.py` 共 38 项通过。
