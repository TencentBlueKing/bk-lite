# ITSM

ITSM 提供服务目录、表单与流程设计、工单处理、规则通知和 SLA。接口入口在 [urls.py](urls.py)，流程引擎适配在 [flowable](flowable)，后台任务和调度分别在 [tasks.py](tasks.py) 和 [config.py](config.py)。运维时需分别核对 Django 迁移、Flowable 连接和 Celery Worker / Beat。

健康检查：`GET /api/v1/itsm/api/health/`，免登录，返回 Flowable 是否返回 200。

## 工单卡单排查

1. 从工单详情取得工单 ID、单号、当前节点和流转日志。先看页面上的「待核对」「执行失败」或「执行中」状态，不要直接重发外部动作。
2. 在 Worker 日志中按 `ticket_id=<工单 ID>` 搜索。ITSM 使用 `itsm` logger；默认写到进程标准输出。启用 `LOG_FILE_OUTPUT=true` 后，也写入 `itsm.log`。开发环境文件位于 `logs/<APP_CODE>/`，生产环境位于 `LOG_DIR/<APP_CODE>/`。
3. 按 `event=itsm_` 和执行编号串联记录。`itsm_start_attempt_*` 是启动 Flowable，`itsm_manual_*` 是人工节点操作，`itsm_auto_execution_transition` 是自动节点动作，`itsm_job_template_transition` 是逐行作业，`itsm_auto_ack_*` 是动作成功后的流程回执，`itsm_ticket_reconcile_failed` 是工单状态同步失败。日志只包含标识、状态和错误类型，不含表单值或作业参数。
4. 如果同一工单没有新的扫描记录，检查 Celery Beat 和 Worker 是否运行 `apps.itsm.tasks.auto_tick`。该任务每 30 秒执行一次；`itsm_auto_acquire_failed` 表示从 Flowable 领取任务失败。再调用健康检查，确认 Flowable 可用。
5. `running` 表示动作已领取，超过五分钟会进入中断核对；`awaiting_job` 表示等待作业结果；`executed` 表示外部动作完成但 Flowable 回执尚未确认；`unknown` 表示外部结果不明。先按作业记录或外部系统核对结果，再使用工单详情提供的核对或重试入口。不要凭日志缺失推断外部动作未执行。

排查时同时记录 `ticket_id`、`execution_id` 或 `operation_id`、`process_id`、`job_id`、失败阶段和时间。用这些标识对照工单流转日志、Flowable 历史和作业平台执行记录。`itsm_auto_tick_summary` 只在扫描产生处理结果时记录；空扫描不会持续写 INFO 日志。

`init_realm_resource` 会把名为 `manager` 的角色改成全部菜单。服务台应用的角色标识使用 `itsp--<角色名>`。

## 启用与恢复

Web 进程使用 `ITSP_ENABLED=true` 在运行时启用 `/itsp/portal`。Server、Worker 和 Beat 同步启用。自动发现模块时使用同一变量，显式配置 `INSTALL_APPS` 时须在清单中加入 `itsm`。旧版外部应用仍使用 `/itsm/` 和原网关，内置网关使用 `/openapi/v1/itsp/`。

`batch_init` 初始化本地数据和停用的预置服务。管理员核实申请范围和处理组后发布流程并启用服务。部署回执异常时先核对引擎记录，按[初始化说明](../../../specs/capabilities/itsm-initialization.md)恢复。

本地独立引擎可用 [Compose](../../../deploy/flowable/compose.yaml) 验收。通过环境注入 `FLOWABLE_DB_PASSWORD`、`FLOWABLE_USER` 和 `FLOWABLE_PASSWORD`。服务端 `FLOWABLE_URL` 指向引擎根地址，默认本机 8088 端口。独立转换服务使用 `TRANSFORM_RUNNER_URL` 和 `TRANSFORM_RUNNER_TOKEN`。
