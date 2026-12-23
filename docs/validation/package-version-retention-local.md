# 包版本保留本地验证

验证日期：2026-12-22

环境：本机 Docker 底座（Postgres、`bklite-dev-nats-secure`），服务端通过
`deploy/local` 进入，NATS 走 TLS。专用测试对象 `zz-retention-check`，未改动其他包。
本文不含凭据、token 或证书内容。

进入环境：

```bash
cd deploy/local && source scripts/dev_common.sh && prepare_server_shell
```

当前 shell 是 zsh 时，上述脚本需在 bash 中执行。`prepare_server_shell` 之后工作目录为 `server/`。

## 第 4 步 基线

命令：

```bash
uv run python manage.py shell -c '
from asgiref.sync import async_to_sync
from nats.js.errors import ObjectNotFoundError
from apps.node_mgmt.models.package import PackageVersion
from apps.node_mgmt.services.package import PackageService
from apps.node_mgmt.utils.s3 import jetstream_connection
...
'
```

关键输出：

```text
row_count 4
10 1.0.1 ready linux/x86_64/zz-retention-check/1.0.1/zz-1.0.1.bin exists 15
11 1.0.2 ready linux/x86_64/zz-retention-check/1.0.2/zz-1.0.2.bin exists 15
12 1.0.3 ready linux/x86_64/zz-retention-check/1.0.3/zz-1.0.3.bin exists 15
13 1.0.4 ready linux/x86_64/zz-retention-check/1.0.4/zz-1.0.4.bin exists 15
```

4 行均为 `ready`，4 个对象 `get_info` 均成功。

## 第 5 步 预演

命令：

```bash
uv run python manage.py collector_package_init \
  --os linux --cpu_architecture x86_64 \
  --object zz-retention-check --pk_version 1.0.5 \
  --file_path /tmp/zz-retention/zz-1.0.5.bin \
  --keep-versions 2 --dry-run
```

关键输出：

```text
event=package_retention_plan package_type=collector os=linux cpu_architecture=x86_64 object=zz-retention-check keep_versions=1.0.4,1.0.5 delete_versions=1.0.1,1.0.2,1.0.3 protected_count=2 dry_run=True
event=package_retention_result deleted=0 failed=0
row_count 5
10 1.0.1 ready ... exists 15
11 1.0.2 ready ... exists 15
12 1.0.3 ready ... exists 15
13 1.0.4 ready ... exists 15
14 1.0.5 ready ... exists 15
object_exists 5
```

计划为保留 1.0.5、1.0.4，删除 1.0.1～1.0.3。预演后 5 行、5 个对象仍全部存在。
`protected_count=2`：本次版本 1.0.5，以及库中另一条不在本组的活跃批量安装引用。

## 第 6 步 真删

命令：对 1.0.5 重跑，带 `--keep-versions 2`，不加 `--dry-run`。

关键输出：

```text
包版本已存在，跳过上传 package_type=collector os=linux cpu_architecture=x86_64 object=zz-retention-check version=1.0.5
event=package_retention_plan ... keep_versions=1.0.4,1.0.5 delete_versions=1.0.1,1.0.2,1.0.3 protected_count=2 dry_run=False
event=package_retention_result deleted=3 failed=0
row_count 2
13 1.0.4 ready linux/x86_64/zz-retention-check/1.0.4/zz-1.0.4.bin exists 15
14 1.0.5 ready linux/x86_64/zz-retention-check/1.0.5/zz-1.0.5.bin exists 15
linux/x86_64/zz-retention-check/1.0.1/zz-1.0.1.bin ObjectNotFoundError
linux/x86_64/zz-retention-check/1.0.2/zz-1.0.2.bin ObjectNotFoundError
linux/x86_64/zz-retention-check/1.0.3/zz-1.0.3.bin ObjectNotFoundError
```

走了“版本已存在、跳过上传”分支。之后只剩 1.0.4、1.0.5 两行；1.0.1～1.0.3 的对象
`get_info` 抛 `ObjectNotFoundError`。

## 第 7 步 幂等

命令：再跑一次第 6 步。

关键输出：

```text
event=package_retention_plan ... keep_versions=1.0.4,1.0.5 delete_versions= protected_count=2 dry_run=False
event=package_retention_result deleted=0 failed=0
row_count 2
13 1.0.4 ready
14 1.0.5 ready
```

计划中 delete 为空，`deleted=0 failed=0`。

## 第 8 步 保护

造一条未结束的 `CollectorTask`（`status=waiting`）引用 1.0.4（`package_version_id=13`），
再上传 1.0.6 并带 `--keep-versions 1`。

关键输出：

```text
task_id 3 package_version_id 13 status waiting
event=package_retention_plan ... keep_versions=1.0.4,1.0.6 delete_versions=1.0.5 protected_count=3 dry_run=False
event=package_retention_result deleted=1 failed=0
row_count 2
13 1.0.4 ready linux/x86_64/zz-retention-check/1.0.4/zz-1.0.4.bin exists 15
15 1.0.6 ready linux/x86_64/zz-retention-check/1.0.6/zz-1.0.6.bin exists 15
deleted_tasks 1
remaining_waiting 0
```

1.0.4 因未结束采集器任务被保留，1.0.5 被删。随后已删除这条测试任务。

## 第 9 步 清场

用 `PackageService.delete_file` 加删行，清掉 `zz-retention-check` 的所有行和对象，并删除
第 3 步临时文件。

关键输出：

```text
before_cleanup [(13, '1.0.4', 'ready', 'collector', 'linux', 'x86_64'), (15, '1.0.6', 'ready', 'collector', 'linux', 'x86_64')]
removed 13 1.0.4 1 {'node_mgmt.PackageVersion': 1}
removed 15 1.0.6 1 {'node_mgmt.PackageVersion': 1}
after_cleanup_count 0
linux/x86_64/zz-retention-check/1.0.1/zz-1.0.1.bin ObjectNotFoundError
linux/x86_64/zz-retention-check/1.0.2/zz-1.0.2.bin ObjectNotFoundError
linux/x86_64/zz-retention-check/1.0.3/zz-1.0.3.bin ObjectNotFoundError
linux/x86_64/zz-retention-check/1.0.4/zz-1.0.4.bin ObjectNotFoundError
linux/x86_64/zz-retention-check/1.0.5/zz-1.0.5.bin ObjectNotFoundError
linux/x86_64/zz-retention-check/1.0.6/zz-1.0.6.bin ObjectNotFoundError
zz_count 0
temp_dir_removed
```

该组行数为 0，1.0.1～1.0.6 对象均不存在，临时目录已删除。
