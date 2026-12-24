# 容器节点按真实 CPU 架构登记并重绑父配置

Status: done

## Problem Statement

ARM64 Fusion Collector 容器首次登记时，节点被写成 `x86_64`。采集器安装按这个错误值选包。运维把节点改成 `arm64` 之后，已有 Telegraf 父配置仍挂在 x86 采集器上，新增依赖 Telegraf 的监控无法保存。已保存的子配置还能继续跑。

容器启动配置没有上报架构。服务端在容器且架构为空时，把节点写成 `x86_64`。主机安装已经会写入 `cpu_architecture` tag，容器路径没有这一步。节点架构后来被改对时，默认父配置不会跟着改绑。

## Solution

容器启动时把本机真实架构写入 sidecar tag。服务端按上报值登记节点，不再把缺架构的容器猜成 `x86_64`。节点架构变化时，原地重绑默认父配置，保留父配置 ID，已有子配置继续挂在原父配置上。保存子配置时，按节点当前架构匹配父配置；架构不一致的旧父配置先重绑，再创建子配置。

存量节点用运行期命令处理：先列出登记架构、父配置架构和不一致项，支持预演、写入和按改前记录回滚。不改 Graylog collector-sidecar 二进制。

## User Stories

1. As a 运维管理员, I want ARM64 采集容器登记成 `arm64`, so that 默认采集器和安装包按真实架构选择
2. As a 运维管理员, I want x86_64 采集容器仍登记成 `x86_64`, so that 现有 x86 区域行为保持不变
3. As a 运维管理员, I want 节点架构被纠正后仍能保存新的 Telegraf 子监控, so that ME5、SNMP 这类监控可以继续下发
4. As a 运维管理员, I want 已保存的子配置在架构纠正后继续采集, so that 修正登记不会中断现网采集
5. As a 运维管理员, I want 先预演再修复存量架构不一致, so that 误标节点可以核对后再改，并且能够回滚
6. As a 发布负责人, I want 这次改动只涉及本仓库的容器启动脚本和服务端逻辑, so that 发版时按现有流程重做 fusion-collector 镜像并升级 Server 即可

## Implementation Decisions

- 容器启动脚本在拉起 sidecar 前读取本机架构，写入 `cpu_architecture` tag。`aarch64` 与 `amd64` 沿用现有别名，分别规范成 `arm64` 与 `x86_64`。不在共用的 sidecar 配置模板里写死某一个架构。
- 服务端继续接受心跳里的 `cpu_architecture`、`architecture` 和 `cpu_architecture` tag。有真实上报时，以该值为准，覆盖此前错误的登记值。
- 容器节点在请求和库内都没有架构时，保持为空，不再默认写成 `x86_64`。空心跳不得用空值覆盖已有架构。
- 默认父配置仍按节点当前架构选择采集器。ARM64 节点只绑定 ARM64 采集器。
- 节点架构发生变化时，把该节点上名为「采集器名-节点ID」的预置父配置，原地改绑到同名且架构匹配的采集器。保留父配置 ID，不改配置正文，不新建第二个同名父配置。
- 保存子配置时，如果已有父配置的采集器架构与节点当前架构不一致，先按上一条重绑，再解析父配置。ARM64 节点仍然只接受 ARM64 父配置。找不到匹配采集器时，返回能区分「节点架构」和「父配置采集器架构」的错误，不再只报找不到配置。
- 某个默认采集器没有目标架构的注册项时，该采集器记为明确失败，不继续绑在旧架构采集器上。
- 存量修复做成运行期管理命令，不放进 Server 启动过程。命令支持预演、按节点过滤、写出改前记录，并能按该记录回滚。命令按节点当前已登记或已上报的架构重绑，不扫描后盲目改写全部节点的配置正文。
- 现有「容器缺架构默认 x86_64」和「心跳改架构但不重绑父配置」的测试改为锁定新行为。
- 实现放在独立分支，不写进当前的包版本保留分支。
- 完成后更新节点管理能力说明中与容器架构登记、父配置匹配和存量修复相关的条目。

## Testing Decisions

- 测试只断言外部行为：节点登记架构、父配置绑定的采集器架构、安装选包结果、子配置能否保存、已有子配置是否仍指向原父配置 ID。
- 服务端测试沿用现有节点架构测试。至少覆盖：容器上报 `arm64` 或 `aarch64` 后登记为 `arm64`；容器不上报架构时不再落成 `x86_64`；x86 容器上报后仍为 `x86_64`；节点从 `x86_64` 改为 `arm64` 后默认 Telegraf 父配置改绑到 ARM64 采集器且 ID 不变；改绑后可以创建 Telegraf 子配置；已有子配置仍挂在原父配置上；安装在节点登记为 `arm64` 时选择 ARM64 包。
- 容器启动脚本补一条测试，证明启动后 sidecar 配置带有与 `uname -m` 对应的 `cpu_architecture` tag。
- 存量命令测试覆盖预演不写库、执行后不一致消失、按改前记录回滚。
- 本机验收使用 `deploy/local` 底座和应用进程。当前本机 fusion-collector 镜像是 amd64，容器内架构是 `x86_64`，即使宿主机是 ARM64。完整验收要同时看到：现有 x86 采集容器登记仍正确；另起真实 `aarch64` 采集容器后登记为 `arm64`，默认 Telegraf 父配置绑定 ARM64 采集器，并能保存新的 Telegraf 子配置。若本机拿不到可运行的 arm64 fusion-collector 镜像，验收记录里写明阻塞证据，不得把 amd64 容器的结果当成 ARM 验收通过。

## Out of Scope

- 修改 Graylog collector-sidecar 源码或重编该二进制。
- 给节点编辑页增加手工改架构。
- 重做 `repair_node_config` 作为生产修复入口。
- 为 OTel-Collector 新增 ARM64 内置采集器。
- 在本变更里发布 fusion-collector 镜像或升级客户生产环境。
- 处理安装包目录多嵌套一层、初始化漏导，以及 ME5 自签证书导致的采集失败。

## Further Notes

- 来源缺陷：SINC20261218000012。大有期货生产环境中，3 个 ARM64 Fusion Collector 容器被登记为 `x86_64`。
- 只升级会报架构的采集镜像、却不重绑父配置时，存量 ARM 节点会在下一次心跳变成 `arm64`，新增监控会保存失败。服务端重绑必须和镜像上报一起交付。
- 发版时需要重做 fusion-collector 的 amd64 与 arm64 镜像，并升级 Server。这是常规发布动作，不是另开一套 sidecar 打包改造。
- 当前仓库没有 `6.14.101800` 的版本映射，本方案不指定该构建号的修复版本。

## Implementation Evidence

实现分支：`fix/container-cpu-architecture-registration`  
worktree：`/Users/baiyufei/Documents/Codex/2026-06-01/new-chat/bk-lite-worktrees/container-cpu-architecture-registration`

缺目标架构采集器时，父配置不能继续指向旧架构采集器。现有 `CollectorConfiguration.collector` 外键必填，无法把父配置从旧采集器上解开，因此把该外键改为可空：保留父配置 ID 和已有子配置，`collector_id` 置空。不新增 ARM64 OTel 采集器，不删除子配置。

解开后的父配置会被监控更新/重渲染、节点修复命令、采集退出迁移、绑定/应用和 Telegraf one-shot 读到。这些路径跳过未绑定父配置，不再假定 `collector` 一定存在。心跳 `202` 和 `304` 把节点架构写入和 `rebind_default_parent_configs` 放进同一个 `transaction.atomic()`；重绑中途失败时，节点架构和父配置一起回到改前。

已跑命令（worktree `server/`，sqlite）：

```bash
INSTALL_APPS=system_mgmt,console_mgmt,node_mgmt,monitor,log,apm,rum,cmdb DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true MINIO_ENDPOINT=127.0.0.1:9000 MINIO_USE_HTTPS=0 MINIO_ACCESS_KEY=minio MINIO_SECRET_KEY=minio-test uv run pytest apps/node_mgmt/tests/test_architecture_support.py apps/node_mgmt/tests/test_container_startup_cpu_architecture.py apps/node_mgmt/tests/test_b75_sidecar_service.py apps/node_mgmt/tests/test_vector_collector_config.py apps/node_mgmt/tests/test_node_collection_exit.py apps/node_mgmt/tests/test_telegraf_oneshot_service.py apps/node_mgmt/tests/test_collector_configuration_service.py apps/node_mgmt/tests/test_b75_node_service.py --no-cov
```

结果：`320 passed, 1 failed, 2 skipped`。失败用例是既有的 `test_nats_ensure_parent_configs_converges_native_unique_conflict`，此前已在未改动的 `origin/master` 代码上用同一 sqlite 命令复现，报 `database table is locked`。

规格相关用例加本轮回归复跑：

```bash
INSTALL_APPS=system_mgmt,console_mgmt,node_mgmt,monitor,log,apm,rum,cmdb DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true MINIO_ENDPOINT=127.0.0.1:9000 MINIO_USE_HTTPS=0 MINIO_ACCESS_KEY=minio MINIO_SECRET_KEY=minio-test uv run pytest apps/node_mgmt/tests/test_architecture_support.py::test_update_node_client_keeps_container_node_cpu_architecture_empty_when_unreported apps/node_mgmt/tests/test_architecture_support.py::test_update_node_client_rebinds_existing_default_configs_when_architecture_changes apps/node_mgmt/tests/test_architecture_support.py::test_container_node_registers_reported_cpu_architecture apps/node_mgmt/tests/test_architecture_support.py::test_empty_container_heartbeat_does_not_overwrite_existing_cpu_architecture apps/node_mgmt/tests/test_architecture_support.py::test_architecture_correction_keeps_child_config_and_allows_new_telegraf_child apps/node_mgmt/tests/test_architecture_support.py::test_saving_child_config_rebinds_mismatched_default_parent_before_create apps/node_mgmt/tests/test_architecture_support.py::test_rebind_fails_collector_without_target_architecture_registration apps/node_mgmt/tests/test_architecture_support.py::test_install_collector_selects_arm64_package_for_arm64_node apps/node_mgmt/tests/test_architecture_support.py::test_repair_node_architecture_bindings_dry_run_apply_and_rollback apps/node_mgmt/tests/test_architecture_support.py::test_nats_batch_create_child_configs_rejects_legacy_x86_parent_for_arm64_node apps/node_mgmt/tests/test_architecture_support.py::test_update_node_client_prefers_container_node_cpu_architecture_tag_over_x86_default apps/node_mgmt/tests/test_architecture_support.py::test_nats_ensure_parent_configs_batches_database_queries apps/node_mgmt/tests/test_container_startup_cpu_architecture.py apps/node_mgmt/tests/test_architecture_support.py::test_rebind_missing_target_collector_logs_warning_and_unbinds_parent apps/node_mgmt/tests/test_architecture_support.py::test_rebind_success_logs_debug_item_and_info_summary apps/node_mgmt/tests/test_architecture_support.py::test_repair_node_architecture_bindings_logs_apply_and_rollback apps/node_mgmt/tests/test_architecture_support.py::test_unbound_parent_config_does_not_crash_monitor_or_node_readers apps/node_mgmt/tests/test_architecture_support.py::test_update_node_client_rolls_back_architecture_when_rebind_fails apps/node_mgmt/tests/test_architecture_support.py::test_cached_heartbeat_rolls_back_architecture_when_rebind_fails --no-cov
```

结果：`24 passed`。其中新增 3 条：未绑定父配置不让监控/节点读取崩溃；`202` 重绑失败回滚架构；`304` 重绑失败回滚架构。

本机验收（`deploy/local` 底座，worktree Server `8453`，共享 Postgres 已迁 `0057`）：

- 现有 x86 采集容器 `bklite-dev-fusion-collector` 内 `uname -m` 为 `x86_64`，节点 `fce4666076cf11f183dcf9ef8bf378b0` 仍登记 `x86_64`，Telegraf 父配置仍绑定 `telegraf_linux`。
- 仓库 `fusion-collector:latest` 仍是 `linux/amd64`。本机另起验收镜像 `bklite-local/fusion-collector:arm64-accept`，容器 `accept-arch-arm64` 内 `uname -m` 为 `aarch64`，sidecar 配置写入 `cpu_architecture:arm64`。
- 节点 `accept-arch-arm64-ctr-20261222` 登记为 `arm64`，默认 Telegraf 父配置绑定 `telegraf_linux_arm64`。子配置 `accept-arch-arm64-ctr-child-mem` 与 `accept-arch-arm64-ctr-child-snmp` 保存成功，父配置 ID 为 `46383fdc9e5345e4961c2d01fd711c77`。
- ARM Telegraf 1.34.4 采集后，VictoriaMetrics 查到 `instance_name=accept-arch-arm64` 的 68 条序列，以及 `mem_available{host="172.17.0.2"}`。
- 官方发布镜像仍需按现有流程重做 amd64 与 arm64 fusion-collector，并升级 Server。本变更不发布镜像。
