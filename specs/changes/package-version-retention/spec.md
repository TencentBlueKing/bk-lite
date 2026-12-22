# 包初始化命令保留最近 N 个版本

Status: in-progress

关联：缺陷 p398_1263（每次升级向 `OBJ_bklite` 残留历史采集器包，已转需求）。
需求 p398_1280 只做"同内容跳过重传"，明确不清理历史包，本 change 单独承接清理。

档位：删数据，PR 进 `review:human`。

## Problem Statement

`collector_package_init` / `controller_package_init` 每次发布新版本都会新增一行
`PackageVersion` 和一个 JetStream 对象，旧版本永不删除。`OBJ_bklite` 随发布次数
单调增长，运维只能在页面上逐个删除。

## Solution

两个命令新增可选参数：

- `--keep-versions N`：N 为正整数。上传结束后，对本次命令所在的组只保留最近 N 个
  系统版本，其余删除行和对象。
- `--dry-run`：只打印清理计划，不删除。必须和 `--keep-versions` 同时使用。

不传 `--keep-versions` 时，行为、日志和返回值与现在完全一致。

## 数据形状

一次清理只处理一个组，组键等于本次命令的参数：

```
group = (type, os, cpu_architecture, object)

candidates = PackageVersion
  where group 匹配
    and status in (ready, deleting)
    and created_by in ("system", "")      # system=初始化命令；""=采集器导入
    and version 可解析为纯数字点分版本     # ^v?\d+(\.\d+)*$

ranked  = candidates 中 status=ready 的行，按版本元组降序，同版本按 id 降序
keep    = ranked[:N] ∪ protected
delete  = candidates - keep
```

- 版本元组按所有数字段比较（`1.0.0.2 > 1.0.0.1`），不复用只取三段的
  `VersionUtils.parse_version`，也不修改它。
- 不满足可解析规则的版本（含 `latest`）不进 candidates：不占名额，也不删除。
- `created_by` 为用户名的行（页面上传）不进 candidates：不占名额，也不删除。
- `status=deleting` 的行是上次没删完的，只要不被保护就进 delete，用于重试收敛。
- `cpu_architecture` 精确匹配。历史空架构行不与 `x86_64` 合并。

### 保护集合 `protected`

以下引用的 `PackageVersion.id` 永远不删。"未结束"指 status 不在终态集合
`{finished, success, error, timeout, cancelled}` 内；遇到未知状态按未结束处理。

| 来源 | 条件 |
|---|---|
| 本次命令的版本行 | 上传成功或因已存在而跳过的那一行 |
| `ControllerTask.package_version_id` | 任务未结束 |
| `ControllerTaskNode.resolved_package_version_id` | 节点未结束 |
| `CollectorTask.package_version_id` | 任务未结束 |
| `ControllerBulkBatch.package_version_id` | `status=active` |
| `ControllerManualInstall.package_version_id` | `created_at` 在 `InstallerConstants.INSTALL_TOKEN_EXPIRE_TIME` 内（安装令牌可能仍有效） |
| `Collector.imported_package_version` | 仅 collector 类型；`name=object`、`node_operating_system=os`、`cpu_architecture` 相同的采集器当前导入版本 |

节点上正在运行的版本不保护（产品决定：节点不受影响，只失去重装或回退该版本的能力）。

## Implementation Decisions

### 位置

- 新模块 `server/apps/node_mgmt/services/package_retention.py`：
  - `plan_retention(package_type, os, cpu_architecture, object, keep, current_package_id) -> RetentionPlan`，
    只读，返回 `keep`、`delete`、`protected_ids`。
  - `apply_retention(plan) -> RetentionResult`，返回 `deleted`、`failed` 计数。
- `server/apps/node_mgmt/management/utils.py` 的 `package_version_upload`：
  - 拿到当前版本行：跳过分支直接用 `pk_v`；上传分支用 `upload_file` 的返回值。
  - 跳过上传时也要执行清理，否则版本已存在的重跑无法收敛。
  - 参数缺失、上传抛异常时不执行清理。
  - 不改现有跳过与覆盖逻辑、现有返回值和现有日志。
- 两个命令的 `add_arguments` 增加 `--keep-versions`（`type=int`）和 `--dry-run`。
  `N < 1`、或只传了 `--dry-run` 时抛 `CommandError`，且不做任何上传。

### 删除动作

对 `delete` 中每一行，按 id 升序逐个执行：

1. `PackageService.delete_file(row)`：置为 `deleting`，删除新、旧两种路径的对象，对象不存在视为成功。
2. `PackageVersion.objects.filter(pk=row.pk, status=PackageVersion.STATUS_DELETING).delete()`。

单行失败只记一次 WARNING，然后继续下一行。失败行停在 `deleting`，页面不可见，下次运行会重试。
清理失败不改变命令退出码。规划阶段（查库）抛出的异常照常抛出，命令失败；重跑是安全的。

不新增锁。规划和删除之间新建的安装任务可能引用到待删版本，这个窗口限于部署准备阶段，
作为已接受风险。

### 日志

遵守 `specs/capabilities/backend-engineering.md` §8，使用稳定模板和惰性参数：

- INFO 一条计划汇总：组的四个字段、keep 的版本列表、delete 的版本列表、protected 数量、`dry_run`。
- INFO 一条结果汇总：`deleted`、`failed` 计数。
- 单行失败 WARNING：`package_id`、`version`、`failed_stage=delete_object|delete_row`、
  `error_type`。不带 traceback，不记录异常正文。
- 逐行成功写 DEBUG。

### 放置

只由部署准备阶段的人或发布流水线显式传入。不进 `batch_init`、`startup.sh`，不设默认值。

## 不做

- `installer_init`、`apm_probe_init` 不加参数（它们没有多版本）。
- 不扫描对象存储里没有对应行的孤儿对象：文件名变更后的旧对象、`.staging-*` 残留、
  旧安装器路径、废弃探针。
- 不合并空架构历史行，不修改 `VersionUtils`，不修改页面删除行为。
- 不删除页面上传的版本，不保护节点在运行的版本。

## 验收

### 自动化测试

新文件 `server/apps/node_mgmt/tests/test_package_retention.py`。JetStream 只 mock
`apps.node_mgmt.services.package.upload_file_to_s3` / `delete_s3_file`，写法参照
`test_package_publish_atomicity.py`。命令入口用 `call_command`。

| # | 场景 | 期望 |
|---|---|---|
| T1 | 不传 `--keep-versions` | 行为与改动前一致，不调用删除 |
| T2 | 组内 5 个系统 ready 版本，`--keep-versions 2` | 只剩版本最高的 2 行；被删的 3 个版本的新、旧路径都调用了删除 |
| T3 | 1.4.9 晚于 2.0.0/2.1.0 上传，再对 2.1.0 带 N=2 重跑 | 删除 1.4.9，保留 2.x（直接带 N 上传 1.4.9 时它是本次版本，受保护） |
| T4 | 四段版本 `1.0.0.1` / `1.0.0.2`，N=1 | 保留 `1.0.0.2` |
| T5 | 组内有 `latest` 和不可解析版本 | 都保留，且不占名额 |
| T6 | 页面上传行（`created_by="admin"`） | 保留，不占名额 |
| T7 | 本次上传的是最旧版本，N=1 | 本次版本和最高版本都保留 |
| T8 | 保护集合中的每个来源各一个用例，含"未结束"和"已结束"对照 | 未结束或有效的保留，已结束的可删 |
| T9 | 未知任务状态 | 按未结束保护 |
| T10 | 其他组（换架构、换 object、换 type） | 完全不受影响 |
| T11 | `--dry-run` | 无删除调用，行数不变，计划日志里列出了将删版本 |
| T12 | 某行对象删除抛异常 | 其余行正常删除；失败行留在 `deleting`；命令不抛异常；重跑后删干净 |
| T13 | 版本已存在且未 `--force-upload` | 跳过上传，但仍执行清理 |
| T14 | `--keep-versions 0` 或只传 `--dry-run` | `CommandError`，没有上传和删除调用 |
| T15 | 日志回归 | 模板与参数分离；格式化后包含计数；失败 WARNING 无 traceback、不含异常正文哨兵 |

运行：

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true \
  uv run pytest apps/node_mgmt/tests/test_package_retention.py \
  apps/node_mgmt/tests/test_package_publish_atomicity.py \
  apps/node_mgmt/tests/test_architecture_support.py -k "package" --no-cov
cd server && uvx ruff check apps/node_mgmt/services/package_retention.py \
  apps/node_mgmt/management/utils.py apps/node_mgmt/management/commands/collector_package_init.py \
  apps/node_mgmt/management/commands/controller_package_init.py apps/node_mgmt/tests/test_package_retention.py
```

本机 `server/.env` 的 `INSTALL_APPS` 若不含 `cmdb`，Django 会因 `monitor` 导入 `cmdb` 模型而起不来，
pytest 前加 `INSTALL_APPS="<原值>,cmdb"`。server 环境未装 ruff，用 `uvx`。

### 本地环境验证

使用本机 Docker 底座，即 `deploy/local` 的 Postgres 和 TLS NATS。用一个专用的测试 object
`zz-retention-check`，不碰真实包。

1. 确认底座：`make -C deploy/local dev-ps`，Postgres 和 `bklite-dev-nats-secure` 都在运行。
2. 进入服务端环境：

   ```bash
   cd deploy/local && source scripts/dev_common.sh && prepare_server_shell   # 之后 cwd 为 server/
   ```

3. 造 4 个版本的测试文件，用 `collector_package_init --os linux --cpu_architecture x86_64
   --object zz-retention-check --pk_version 1.0.<i> --file_path /tmp/zz-retention/zz-1.0.<i>.bin`
   依次上传 1.0.1～1.0.4，不加新参数。
4. 记录基线：用 `uv run python manage.py shell -c` 列出该组的 `id, version, status`，
   并对每个 `PackageService.build_file_path(row)` 调用 JetStream `get_info`，确认 4 个对象都存在。
5. 预演：上传 1.0.5 时带 `--keep-versions 2 --dry-run`。日志计划应为保留 1.0.5、1.0.4，
   删除 1.0.1～1.0.3。之后 5 行、5 个对象仍全部存在。
6. 真删：对 1.0.5 重跑，带 `--keep-versions 2`，不加 `--dry-run`。这会走"版本已存在、
   跳过上传"的分支。之后只剩 1.0.4、1.0.5 两行；1.0.1～1.0.3 的对象 `get_info` 抛
   `ObjectNotFoundError`。
7. 幂等：再跑一次第 6 步，计划中 delete 为空，`deleted=0 failed=0`。
8. 保护：造一条 `ControllerBulkBatch`（`status=active`）或未结束的 `CollectorTask`，
   引用 1.0.4。上传 1.0.6 并带 `--keep-versions 1`，1.0.4 应保留。删除这条测试记录。
9. 清场：用 `PackageService.delete_file` 加删行，清掉 `zz-retention-check` 的所有行和对象，
   确认该组为空。删除第 3 步的临时文件。

把第 4～9 步的命令和关键输出写入 `docs/validation/package-version-retention-local.md`，
不得包含凭据。

### 文档

- `docs/operations/builtin-package-image-release.md`：补一节"清理旧版本"，写明参数、
  先用 `--dry-run`、保护规则、不进 `batch_init`。
- `docs/operations/nats-package-init-timeout-troubleshooting.md`：如果其中示例命令
  会被照抄，补一句"清理与超时排查无关，排障时不要带 `--keep-versions`"。
