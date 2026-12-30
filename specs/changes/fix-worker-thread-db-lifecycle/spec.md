# 作业与编排工作线程连接回收

Status: done

## 已确认问题

Django 连接按线程隔离。线程池里的工作线程查库后没有在本线程归还连接，线程结束后连接仍以 idle 留在 PostgreSQL，直到垃圾回收才释放。连接攒满后，登录认证查库失败，页面报 `Authentication service unavailable`。

三处入口都在真实函数上复现，只替换远程执行和消息发布，结束后不主动触发垃圾回收：

| 入口 | 线程池 | 工作线程里的查库 | 修复前 idle 残留 |
|---|---|---|---|
| `script_execution_runner.py` `_run_via_sidecar` | 每批新建，`max_workers=len(batch)` | `is_cancelled`；手动目标取凭据 | 30 个目标后 26 条，10 秒不变 |
| `file_distribution_runner.py` `run_distribution_for_targets` | 同上 | 每个目标和每个文件前 `is_cancelled`；手动目标查 `Target` | 30 个目标后 24 条，10 秒不变 |
| `run_workflow_worker.py` `_run_atom_with_heartbeat` | 每个原子新建，`max_workers=1`，`shutdown(wait=False)` | 原子处理函数查 `AtomDefinition`、`WorkflowExecution`、`AtomExecution`、`ExecutionArtifact`、`User` | 连续 20 个原子后 6 条，10 秒不变 |

三个场景在 `gc.collect()` 之后都回到 0，说明连接挂在已结束线程的残留对象上。

补丁管理没有线程池或后台线程查库，不在本次范围。

## 契约与边界

- 连接在提交给线程池的那层归还：工作线程跑完目标函数后，`finally` 里调用 `connections.close_all()`。这些线程随本批或本原子结束，留下的连接没有后续使用者，所以不按 `CONN_MAX_AGE` 保留。当前各数据库配置的 `CONN_MAX_AGE` 都是 0，行为与 `close_old_connections()` 相同。
- 不把清理写进 `execute_script_on_target`、`distribute_file_to_target` 或 `is_cancelled`。这些函数也会在主线程的事务里被直接调用，事务中关连接后，后续查询直接失败。
- 目标函数的返回值、异常对象、取消语义、分批方式、并发数、完成哨兵、心跳续租都不变。清理自身失败按 `finally` 的标准传播，不另加处理。
- 不加日志、配置项、重试或公共抽象。作业和编排各自一个小函数，不动 `apps/core`。

### 改动点

1. `server/apps/job_mgmt/services/execution_base_service.py`：新增模块函数 `run_in_pool_thread(func, *args)`，`try` 里调用 `func`，`finally` 里 `connections.close_all()`。
2. `script_execution_runner.py`：`pool.submit(run_in_pool_thread, self.execute_script_on_target, ...)`，其余参数不变。
3. `file_distribution_runner.py`：`pool.submit(run_in_pool_thread, self.distribute_file_to_target, ...)`，其余参数不变。
4. `run_workflow_worker.py`：新增 `_execute_in_atom_thread(execute, runtime_inputs)`，结构同上；`executor.submit(_execute_in_atom_thread, execute, runtime_inputs)`。

### 不做的事

- 不改 `max_connections`、`CONN_MAX_AGE`、Celery 信号钩子。Celery 已在任务前后回收主线程连接。
- 不在远程执行前提前归还连接。修复后，执行期间每个作业进程最多持有 1 + 10 条连接；作业池默认最多 2 个进程（`JOB_CELERY_CONCURRENCY`），上限 22 条，任务结束即归还。
- 不处理编排 Worker 主线程和触发器调度进程长期持有的那 1 条连接。它们不增长，是另一类问题。

## 测试

新增两个文件，沿用 `test_zombie_report_db_lifecycle_service.py` 的做法：只在 PostgreSQL 上跑，监听 `connection_created` 并保留工作线程的驱动连接引用，让垃圾回收无法掩盖未关闭的连接。

`server/apps/job_mgmt/tests/test_runner_db_lifecycle_service.py`

- 脚本：真实 `_run_via_sidecar` 和真实 `execute_script_on_target`，7 个目标分 3 批。返回时每个目标开过的连接都已关闭，主线程连接仍可用。`CONN_MAX_AGE` 取 0、3600、`None` 各跑一遍。
- 目标函数抛异常：该目标仍按现有逻辑记为失败，连接已关闭。
- 文件分发：真实 `run_distribution_for_targets` 和真实 `distribute_file_to_target`，断言同脚本。`CONN_MAX_AGE` 取 0、3600、`None` 各跑一遍。
- 文件分发目标函数抛异常：该目标仍按现有逻辑记为失败，连接已关闭。

`server/apps/workflow/tests/test_worker_db_lifecycle_service.py`

- `_run_atom_with_heartbeat` 的处理函数查库后正常返回：连续三轮，返回值是同一对象，原子线程的连接在返回时已关闭。`CONN_MAX_AGE` 取 0、3600、`None` 各跑一遍。
- 处理函数抛 `ValueError` 或 `KeyboardInterrupt`：调用方拿到同一个异常对象，连接已关闭。

现有用例改一处：`test_windows_ansible_async_distribution.py` 的 `test_file_order_partial_failure_and_mixed_targets` 用 `_InlinePool` 把线程池换成在主线程同步执行，又运行在测试事务里，清理会关掉测试自己的连接。在该用例里把 `run_in_pool_thread` 替换为直接调用。

手工 SCP 前建目录之后，下列用例没有替换 `prepare_manual_directory` 或 `execute_ssh`，会打到真实执行器。本次一并补上替换，使这些用例重新只覆盖原来的下载/凭据契约：

- `test_file_distribution_manual_target.py`：`test_linux_password_routes_remote`、`test_ansible_driver_uses_ansible_node`、`test_windows_non_ansible_builds_winrm_creds`
- `test_windows_ansible_async_distribution.py`：`test_file_order_partial_failure_and_mixed_targets`
- `test_vault_runner_service.py`：`test_sidecar_scripts_and_linux_file_distribution_forward_key_passphrase`、`test_executor_exception_cannot_echo_login_material_to_job_or_logs[linux_file]`
- `test_scheduled_task_runner_team_boundary_service.py`：`test_file_runner_keeps_same_team_scheduled_execution_compatible`

Playbook 执行改为只认带压缩包的版本快照之后，下列用例没有提供快照，会在原契约之前失败。本次补上 `resolve_playbook_archive` 替换，使这些用例重新覆盖原来的凭据、团队边界、提交和文件中转契约：

- `test_vault_runner_service.py`：`test_winrm_playbook_and_files_use_target_transport_and_vault_login`、`test_ansible_batch_fails_all_targets_before_dispatch` 的 playbook 分支、`test_executor_exception_cannot_echo_login_material_to_job_or_logs[playbook]`
- `test_scheduled_task_runner_team_boundary_service.py`：两条 Playbook runner 用例
- `test_playbook_execution_service.py`：`TestExecutePlaybookViaAnsible` 三条
- `test_playbook_execution_file_transfer_service.py`：两条文件中转用例

## 验证结果

环境：一次性 PostgreSQL 15（`make test-db-up`，`max_connections=100`），基于上游 `master` `54b7b4f932`。

- 新增 10 项在修复前全部失败，失败点都是「工作线程连接未关闭」；修复后全部通过。
- 真实函数复现，修复前后 idle 残留：脚本 26 → 0，文件分发 24 → 0，编排 6 → 0。
- `apps/job_mgmt/tests` 加 `apps/workflow/tests` 全量，按用例 ID 与未改动的 `master` 比对，失败集合完全相同，没有新增失败。已有测试库上两边各 44 项失败；新建测试库上两边各 49 项失败，多出的 5 项是编排用例依赖库里已有数据。
- 补上建目录替换后，上述 7 项手工分发用例在 PostgreSQL 上通过。同批文件里仍失败的 6 项都是 Playbook 版本快照，与建目录无关。
- 补上 Playbook 版本快照替换后，上述 Playbook 用例在 PostgreSQL 上通过。
- 文件分发连接回收补上 `CONN_MAX_AGE` 三种取值和目标异常路径后，作业与编排生命周期用例在 PostgreSQL 上通过。
- 补完建目录和 Playbook 快照后，`apps/job_mgmt/tests` 加 `apps/workflow/tests` 全量为 27 failed / 1980 passed。失败点分别是自动化集成、仪表盘团队隔离、源文件分发在 macOS 上的 `find`/`head`、目标组织调整、执行流断开、内置巡检脚本、作业原子契约和附件超限文案，没有落到连接回收。
- `black`、`flake8` 对改动文件通过。`isort` 只报 `test_windows_ansible_async_distribution.py` 原有的导入写法，不在本次改动行内。

## 未解决范围

- 全量里剩下的 27 项失败与连接回收无关，本次没有改那些用例。
- 没有用部署环境跑一次真实批量脚本作业，验证停在真实执行器函数加 PostgreSQL 这一层。
- 现网连接数打满是否只由这三处造成，没有现网 `pg_stat_activity` 佐证。
