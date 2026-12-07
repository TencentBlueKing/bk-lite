# 模块 ARD：MLOps（机器学习生命周期）

> Migrated from `spec/ARD/modules/mlops.md` as legacy capability evidence.

> 路径 `server/apps/mlops` ｜ API 前缀 `api/v1/mlops/`

## 1. 职责【已实现/已存在】
管理 ML 数据集、训练任务、模型发布与服务；集成 MLflow 做实验跟踪。覆盖 6 类场景：异常检测、时序预测、日志聚类、分类、图像分类、目标检测。

## 2. 数据模型与存储【已实现/已存在】
每类场景含 **5 个场景实体**（类名带场景前缀，如 `AnomalyDetectionDataset`，见 `models/anomaly_detection.py:12,31,81,140,209`）+ 全局共享的 `AlgorithmConfig`：
| 实体 | 说明 |
|------|------|
| {Scenario}Dataset | 数据集容器（team 范围） |
| {Scenario}TrainData | 训练样本文件（存 MinIO `munchkin-public`，含 train/val/test 标记，`TrainDataFileCleanupMixin`） |
| {Scenario}TrainJob | 训练执行；实际字段为 `name/description/team/status/algorithm/dataset_version(FK→{Scenario}DatasetRelease)/hyperopt_config(JSONField,工作配置)/config_url(MinIO 归档备份)/max_evals`，**无 `mlflow_run_id`、无 `model_version`、无独立 `params` 字段**。MLflow 关联不存 run_id，而是按命名约定 `{prefix}_{algorithm}_{id}` 推算实验/模型名（`utils/mlflow_service.py:26-38`）【已实现/已存在】 |
| {Scenario}DatasetRelease | 版本化数据集快照（ZIP 存 MinIO） |
| {Scenario}Serving | 模型服务实例；实际字段为 `name/description/team/train_job(FK)/model_version/port/status/container_info(JSONField)`，**无 `serving_url` 字段**。推理地址不持久化，而在 predict 时由 `predict_url_builder.build_predict_url()` 按 `MLOPS_RUNTIME`（docker/kubernetes/主机模式）动态拼接（`predict_url_builder.py:19-41`）【已实现/已存在】 |
| AlgorithmConfig（`models/algorithm_config.py`，**全局共享，非按场景**） | 算法注册；字段 `algorithm_type`（6 选一，db_index）/`name`/`display_name`/`scenario_description`/`image`（训练与推理 Docker 镜像地址）/`form_config`/`is_active`（db_index）；`db_table=mlops_algorithm_config`，`unique_together=(algorithm_type,name)`；禁用或删除时若有训练任务在用会被阻止（`views/anomaly_detection.py:1480-1508`）【已实现/已存在】 |

> 共享行为由 `models/mixins.py` 提供（`TrainJobConfigSyncMixin`、`TrainDataFileCleanupMixin`）。

**TrainJob 配置同步（核心数据流）**【已实现/已存在】：`{Scenario}TrainJob` 同时继承 `DataPointFeaturesInfo` 混入，并以 `_model_prefix` 类属性供 `TrainJobConfigSyncMixin` 在 `save()` 时自动把 `hyperopt_config` 补全（注入顶层 `model`/`mlflow` 段，并把 `max_evals` 字段值写入 `hyperparams.max_evals`，模型标识为 `{_model_prefix}_{algorithm}_{id}`）并同步到 MinIO（写入 `config_url`）；该同步包裹在事务中，失败抛 `ConfigSyncError` 并回滚整笔保存（`models/anomaly_detection.py:140-148`、`models/mixins.py:118-242`）。

**存储**：PostgreSQL（ORM）；MinIO（训练数据/ZIP/配置备份/元数据）；MLflow（实验/指标/模型）。

## 3. 接口【已实现/已存在】
每场景注册 6 个 ViewSet：`{scenario}_{algorithm_configs,datasets,train_data,train_jobs,dataset_releases,servings}`（六场景共 36 个 ViewSet）。每个 ViewSet 除标准 CRUD 外还含大量 `@action` 自定义端点（远不止 36 个）：`TrainJob` 含 `train/stop/runs_data_list/runs/<id>(delete)/.../metrics_list/.../metrics_history/.../run_params/model_versions/.../download_model`；`Serving` 含 `start/stop/remove/predict`；`DatasetRelease` 含 `download/archive/unarchive`；`AlgorithmConfig` 含 `by_type/get_image`（`views/anomaly_detection.py:86,209,259,385,421,442,488,529,567,1127,1237,1274,1320,694,722,750,1510,1517`）。

## 4. 依赖与通信【已实现/已存在】
- MLflow：`utils/mlflow_service.py`（实验/模型命名、client）。
- 容器编排（训练/推理）【已实现/已存在】：训练与推理容器经 `utils/webhook_client.py:WebhookClient` 调用 webhookd（`WEBHOOK_SERVER_URL`，缺失则禁用编排）拉起；支持 `docker` 与 `kubernetes` 两种 runtime（由 `MLOPS_RUNTIME` 选择，`webhook_client.py:72,86,164-168`）。训练镜像来自 `AlgorithmConfig.image`（`get_image_by_prefix`）。训练由 `WebhookClient.train`（`views/anomaly_detection.py:163-173`）触发，发布由 `WebhookClient.serve`（`views/anomaly_detection.py:953-959`）触发。Docker 发布同步等待业务健康检查：初次启动禁用自动重启，成功后才切换策略；失败、超时或中断按本次 CID/标签回滚，强制终止由独立 watcher 兜底，Docker 瞬态失败在回滚预算内重试，最终失败保留恢复标记和原始错误；Serving GPU 探针缺镜像时在同一启动预算内显式拉取，训练探针维持原有按需拉取。Kubernetes 发布保持既有异步请求契约。
- Celery 任务【已实现/已存在】：
  - `tasks/base.py:mark_release_as_failed`。
  - `tasks/poll_train_job_status.py:poll_train_job_status`（`shared_task`，函数名无 `mlflow` 前缀，`__init__` 同名导出；轮询 MLflow run 状态同步 TrainJob，`tasks/__init__.py:23,32`）。
  - 每场景各一个数据集发布异步任务 `publish_dataset_release_async`（共 6 个，按场景在 `tasks/__init__.py:5-22` 以场景前缀导出），通用逻辑在 `tasks/base.py:publish_dataset_release_base`（下载 train/val/test → 统计样本数 → 生成元数据 → 打 ZIP → 上传 MinIO → 更新发布记录，`tasks/base.py:171-328`）。
- Django Signal 资源清理【已实现/已存在】：`signals/base.py:register_cleanup_signals` 在 app `ready()`（`apps.py` 导入 `apps.mlops.signals`）时为每场景注册 5 类 `post_delete` 信号：数据集发布文件清理、训练数据文件清理、训练任务 config 文件清理、MLflow 实验/模型清理、Serving 容器清理（`WebhookClient.remove`，`signals/base.py:26-86,302-370`）。
- NATS【已实现/已存在】：`nats_api.py` 注册 `get_mlops_module_list`（返回模块/子模块树）、`get_mlops_module_data`（按 `group_id` 分页取 `id/name` 列表）、`predict_timeseries_serving` 和 `predict_log_clustering_serving`。顶层 `MODULE_DISPLAY_NAMES` 仅含 `dataset/train_job/serving` 三个模块（`nats_api.py:116-120`）。映射区分 `ROOT_MODULE_MODEL_MAP`（根团队对象）与 `INHERITED_MODULE_MODEL_MAP`（经 FK 如 `dataset__team` 继承的嵌套权限，`nats_api.py:47-114`）。`predict_log_clustering_serving` 按用户名和域重新加载调用者，要求 `log_clustering-Predict`，并且发布记录的组织包含当前组织，然后才请求容器。容器体是 `{"request": {"data", "config"}}`。权限或组织不通过时不发出 HTTP。
- 管理命令【已实现/已存在】：`init_algorithm_config` 从 `support-files/algorithm-configs/*/*.json` 按 AlgorithmConfig 类型初始化内置算法配置，校验 JSON 字段，并以 `get_or_create` 幂等写入（证据：`management/commands/init_algorithm_config.py:11,15,48`、`support-files/algorithm-configs/anomaly_detection/ECOD.json`）。
- 关键环境变量依赖【已实现/已存在】：`WEBHOOK_SERVER_URL`（webhookd 地址，缺失则禁用容器编排）、`MLOPS_RUNTIME`（docker/kubernetes）、`MLOPS_KUBERNETES_NAMESPACE`、`MLOPS_DOCKER_NETWORK`、`DEFAULT_ZONE_VAR_NODE_SERVER_URL`（主机模式推理地址）、`MLFLOW_TRACKER_URL`、`MLFLOW_S3_ENDPOINT_URL`、`MINIO_ACCESS_KEY`、`MINIO_SECRET_KEY`（`webhook_client.py:72,86,164-168`、`predict_url_builder.py:11,23,30`、`services/config_helpers.py:40-43,97`）。预测/分页/流式读取限额还包括：`MLOPS_PREDICT_MAX_BATCH_SIZE`、`MLOPS_PREDICT_MAX_IMAGE_BATCH_SIZE`、`MLOPS_PREDICT_MAX_IMAGE_BYTES`、`MLOPS_NATS_MAX_PAGE_SIZE`、`MLOPS_STREAM_CHUNK_SIZE`，分别作用于批量预测、图像预测、NATS 分页和数据集发布流式读取（证据：`views/anomaly_detection.py:1347`、`views/classification.py:635`、`views/image_classification.py:1360,1366`、`views/object_detection.py:1353,1359`、`views/timeseries_predict.py:1223`、`views/log_clustering.py:1294`、`nats_api.py:118`、`tasks/base.py:81`）。时序预测另用 `TIMESERIES_PREDICT_TIMEOUT_SECONDS`（1～290，默认 120）作为算法预算；Django 转发增加 5 秒余量，Web 请求保留 300 秒外层上限（不是业务默认预算），使最大算法预算 290 秒仍各有 5 秒上游余量。递归特征工程组合预算使用 `MAX_RECURSIVE_FEATURE_ENGINEERING_WORK`（正整数，默认 2,000,000），同样由 `WebhookClient.serve` 仅向时序预测的 Docker/Kubernetes 容器注入；提高该值并重启可临时兼容更大存量请求，恢复原值并重启即可回滚。混合版本发布必须先升级 webhookd，再升级 Server，最后选择性重启时序 serving；旧 Server 调用新 webhookd 不带新增字段、行为不变，新 Server 调用旧 webhookd 会忽略字段并使用算法默认值，因此不得在 webhookd 升级前依赖自定义上限。回滚按相反顺序先恢复原上限并重启受影响 serving，再回滚 Server 与 webhookd。非法 Django 配置在运行时资源变更前失败，算法容器装载时也快速失败；存量时序容器需停止并重新启动后生效。
- Docker serving 启动预算与协议开关【已实现/已存在】：Server 使用 `MLOPS_SERVING_STARTUP_TIMEOUT_SECONDS`（1～290，默认 120）设置入口到业务健康检查的总预算，并为 webhookd 回滚与 HTTP 各保留 5 秒。Webhookd 的 `SERVING_REQUIRE_INSTANCE_ID` 默认为 `false`：混合版本阶段仅 bridge 网络可暂时兼容无实例标识的旧镜像，host 始终强制随机实例标识；六类内置算法镜像全部升级后设为 `true`，关闭兼容分支。
- 时序 serving 的 create/update/start/stop/remove/DELETE 在数据库事务和行锁域内串行化运行时副作用，`container_info` 对 API 输入只读；create 与 orphan cleanup 还共同锁定按 serving ID 永久保留的 guard 行，因此业务行尚未提交或已回滚时也不会发生检查后误删新运行时。create 提交或最终落库失败时先在独立事务持久化 cleanup intent，再幂等删除可能产生的运行时残留；intent 暂时无法落库时先投递携带规范 ID/token 的 bootstrap 任务，数据库恢复后重建 intent。同步对账未确认则由带 late-ack、worker-lost 重投和无限退避的任务继续处理，Beat 每分钟补投到期 intent，因此首次 Broker 发布失败也不会丢失。数据库 ID 已被新记录接管时终止旧 intent；Kubernetes 只有 Job、Deployment 和 Service 均明确不存在才返回 `not_found`。外部调用前先递增 `container_info._runtime_generation` 并记录 transition，调用失败或超时后只接受明确匹配目标 ID 的实际状态，无法对账则保留 `unknown`；成功结果和回滚也继续推进 generation。列表和详情先用唯一 query token 批量认领 generation，再以完整认领状态 CAS 写回，因此并发轮询不能乱序覆盖，旧状态也不能覆盖一次 remove→serve 切换，即使切换前后的公开状态值相同；并发删除只保留本次响应快照，不产生查询 500，批量同步固定为三条数据库查询而非逐行写入。

## 5. 风险 / 待确认
- 推理/训练容器编排已明确：经 webhookd 拉起 docker/k8s 容器，镜像由 `AlgorithmConfig` 指定（详见 §4），非平台固定用 BentoML 打包。`algorithms/` 中的 BentoML 服务仅为算法侧推理实现框架。

## 2026-07-01 Code-ARD 校准
- `[mlops#20260701-025]` 补录 `init_algorithm_config` 管理命令与内置算法配置种子。
- `[mlops#20260701-026]` 补录预测批量上限、图像预测上限、NATS 分页上限与数据集发布流式读取 chunk 环境变量。

## 2026-08-17 Code-ARD 校准
- `[mlops#20260817-4812]` 训练/Serving webhook 失败与 MLflow 配置异常不再把 `str(e)` 或中文硬编码回给 API；ViewSet 经 `mlops_exception_message` 映射到 language key（`error.webhook_*` / `error.mlflow_tracker_url_not_configured`）。预测超时/连接失败、Serving 容器已存在告警、时序更新回滚文案与训练任务数据集范围错误同样走 language key，英文 locale 不再直出中文。

## 6. 证据来源
`server/apps/mlops/{urls.py,models/*,models/mixins.py,models/algorithm_config.py,utils/mlflow_service.py,utils/webhook_client.py,predict_url_builder.py,services/config_helpers.py,tasks/*,tasks/base.py:81,signals/base.py,nats_api.py:118,apps.py,views/anomaly_detection.py:1347,views/classification.py:635,views/image_classification.py:1360,1366,views/object_detection.py:1353,1359,views/timeseries_predict.py:1223,views/log_clustering.py:1294,management/commands/init_algorithm_config.py:11,15,48,support-files/algorithm-configs/anomaly_detection/ECOD.json}`、`config/components/mlflow.py`。
