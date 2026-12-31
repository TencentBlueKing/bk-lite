# 训练与算法服务

代码基线 `0d906e18`。六个算法包各自发布镜像，清单见[代码索引](../code-index.md)。[MLOps](mlops.md) 管理数据集、训练任务和服务实例。跟踪一次自训练模型上线时，镜像标识决定运行哪套算法代码，MLflow 模型名和版本决定加载哪次训练的产物。

```mermaid
flowchart TD
    A["MLOps 训练任务"] --> B["webhookd 启动容器或 Job"]
    B --> C["训练脚本"]
    D["MinIO 数据集和配置"] --> C
    C --> E["算法 CLI 训练和评估"]
    E --> F["MLflow 运行记录和模型文件"]
    F -->|注册成功| G["模型版本"]
    F -->|轮询| A
    H["MLOps 服务实例"] --> I["webhookd 启动推理服务"]
    I --> J["BentoML 加载模型"]
    G --> J
    K["MLOps 预测接口"] -->|HTTP| J
```

## 训练任务如何使用镜像

以日志聚类为例，[Makefile](../../../algorithms/classify_log_server/Makefile#L17) 的 `serving` 目标直接运行 BentoML，`release` 目标以当前算法目录为构建上下文，另传入共享的 `training_runtime`，构建并推送镜像。[Dockerfile](../../../algorithms/classify_log_server/support-files/release/Dockerfile#L21) 复制两个共享脚本，默认通过 [startup.sh](../../../algorithms/classify_log_server/support-files/release/startup.sh) 启动推理。

1. [WebhookClient](../../../server/apps/mlops/utils/webhook_client.py#L94) 按运行环境选择执行端。[Docker](../../../agents/webhookd/mlops/docker/train.sh#L88) 覆盖镜像入口，[Kubernetes](../../../agents/webhookd/mlops/kubernetes/train.sh#L182) 设置 Job 命令。两者都运行 `/apps/support-files/scripts/train-model.sh`。
2. [服务脚本](../../../algorithms/classify_log_server/support-files/scripts/train-model.sh#L5) 指定 CLI 名和默认数据集，加载[共享训练入口](../../../algorithms/training_runtime/train.sh#L60)。前三个参数依次是桶名、数据集对象名、配置对象名。[下载器](../../../algorithms/training_runtime/download_dataset.py#L111) 从 MinIO 取文件。脚本解压 ZIP，未传配置对象名时使用服务自带的 `train.json`。
3. [训练命令](../../../algorithms/training_runtime/train.sh#L115) 将解压目录和配置路径传给[算法 CLI](../../../algorithms/classify_log_server/classify_log_server/cli/bootstrap.py#L124)。[训练数据存储决定](../../design/product-decisions/mlops-training-data-storage.md)中的文件引用由 MLOps 管理，容器消费已打包的训练数据。
4. [状态轮询任务](../../../server/apps/mlops/tasks/poll_train_job_status.py#L23) 再按训练任务查 MLflow 实验及运行记录。容器创建成功后仍需等待训练结束。

## 六类算法的训练数据和预测接口

| 算法 | 训练时如何处理数据 | 预测输入和结果 |
|---|---|---|
| 异常检测 | [最终拟合](../../../algorithms/classify_anomaly_server/classify_anomaly_server/training/trainer.py#L626)合并训练和验证特征，只有两边都有标签才合并标签。 | [时间点数组](../../../algorithms/classify_anomaly_server/classify_anomaly_server/serving/schemas/api_schema.py#L29)用 `data` 传入时间戳和值，默认最多 10,000 点。为确保逐点对应，时间戳应递增且唯一。 |
| 时序预测 | [训练器](../../../algorithms/classify_timeseries_server/classify_timeseries_server/training/trainer.py#L445)分别传入训练集和验证集，[树模型](../../../algorithms/classify_timeseries_server/classify_timeseries_server/training/models/_tree_model.py#L38)依 `merge_val` 决定是否合并。 | [历史点和预测步数](../../../algorithms/classify_timeseries_server/classify_timeseries_server/serving/schemas/api_schema.py#L27)分别用 `data` 和 `config.steps`，返回未来时间点序列。 |
| 日志聚类 | [最终训练](../../../algorithms/classify_log_server/classify_log_server/training/trainer.py#L459)将可用的验证日志追加到训练日志，由 Spell 提取模板。 | [调用方](../../../server/apps/mlops/views/log_clustering.py#L178)用 `request` 包装日志列表和配置，返回[模板分组、匹配摘要和未匹配日志](../../../algorithms/classify_log_server/classify_log_server/serving/schemas/api_schema.py#L101)。 |
| 文本分类 | [训练器](../../../algorithms/classify_text_classification_server/classify_text_classification_server/training/trainer.py#L103)在调参后拼接稀疏特征和编码标签，重训分类器。 | `texts` 传一批文本，逐条返回[预测类别和候选类别](../../../algorithms/classify_text_classification_server/classify_text_classification_server/serving/schemas/api_schema.py#L104)。 |
| 图像分类 | [数据加载器](../../../algorithms/classify_image_classification_server/classify_image_classification_server/training/data_loader.py#L54)从 `train` 下的类别目录读取图像，另读可选的 `val` 和 `test`。 | 每张图返回[分类结果](../../../algorithms/classify_image_classification_server/classify_image_classification_server/serving/schemas/api_schema.py#L217)。 |
| 目标检测 | [CLI](../../../algorithms/classify_object_detection_server/classify_object_detection_server/cli/bootstrap.py#L80)要求解压根目录有 `data.yaml`，[训练器](../../../algorithms/classify_object_detection_server/classify_object_detection_server/training/trainer.py#L333)将数据集配置交给 YOLO。 | 每张图返回[目标框、类别和置信度](../../../algorithms/classify_object_detection_server/classify_object_detection_server/serving/schemas/api_schema.py#L232)。 |

异常检测会给[模型输入排序并去重](../../../algorithms/classify_anomaly_server/classify_anomaly_server/serving/schemas/api_schema.py#L52)，但[返回处理](../../../algorithms/classify_anomaly_server/classify_anomaly_server/serving/service.py#L257)按原始点数校验、按请求顺序配对。重复时间戳可能导致长度不匹配，乱序输入可能令标签与时间点错位。

两类图像服务共用[图像预测契约](../../../algorithms/contracts/image_predict_v1.json)。`images` 每批接收 1 至 100 张 Base64 图片。算法进程内的批次字节和像素预算默认只观察，切到 `enforce` 才按预算拒绝。还有两处独立限制。

- [MLOps 接口](../../../server/apps/mlops/views/prediction.py#L20)默认限制每批 100 张，单张 Base64 字符串长度超过 `10 × 1024 × 1024` 时返回 413。
- [分类](../../../algorithms/classify_image_classification_server/classify_image_classification_server/serving/service.py#L169)和[检测](../../../algorithms/classify_object_detection_server/classify_object_detection_server/serving/service.py#L171)解码后都拒绝最长边超过 4096 像素的图片。[分类响应](../../../algorithms/classify_image_classification_server/classify_image_classification_server/serving/service.py#L447)和[检测响应](../../../algorithms/classify_object_detection_server/classify_object_detection_server/serving/service.py#L481)只要有一张成功就将批次 `success` 设为真。排查时还要看逐图结果。

## 如何确认模型已上线

[日志训练器](../../../algorithms/classify_log_server/classify_log_server/training/trainer.py#L468)先保存 `runs:/<run_id>/model`，再尝试注册。保存失败会抛出异常，注册失败只记警告。训练已结束却找不到版本时，可分别核对 MLflow 运行产物和注册记录。

MLOps 将 `latest` [解析成具体版本](../../../server/apps/mlops/utils/mlflow_service.py#L297)，再把 `models:/<模型名>/<版本>` 和算法镜像交给[服务启动接口](../../../server/apps/mlops/views/model_serving.py#L53)。执行端指定 MLflow 来源并关闭加载失败时的模拟模型回退。[时序加载器](../../../algorithms/classify_timeseries_server/classify_timeseries_server/serving/models/loader.py#L14)在此设置下会向上抛出加载错误。

- [Docker 启动脚本](../../../agents/webhookd/mlops/docker/serve.sh#L406)检查 `/health` 返回的状态和本次启动标识。[日志 MLService](../../../algorithms/classify_log_server/classify_log_server/serving/service.py#L293)在健康响应中返回该标识。host 网络要求标识匹配。bridge 模式下，旧镜像未返回标识且未开启 `SERVING_REQUIRE_INSTANCE_ID` 时，脚本还可用 `/readyz` 判断就绪。
- [Kubernetes 启动脚本](../../../agents/webhookd/mlops/kubernetes/serve.sh#L230)创建 Deployment 和 Service，以 `/healthz` 探测存活，以 `/readyz` 判断就绪。创建后可以先返回 `pending`。

预测时还需区分内置和自训练服务。例如[日志聚类](../../../server/apps/mlops/views/log_clustering.py#L148)的 HTTP 和 NATS 调用共用预测函数。内置服务按算法查地址，自训练服务按实例 ID 和容器信息生成地址。

## 可核验用例

- [构建上下文](../../../algorithms/tests/test_docker_build_context.py)检查各镜像能取得共享脚本。[训练参数](../../../algorithms/tests/test_issue_3851_train_script_shell_safety.py)覆盖参数传递和命令边界。
- [异常检测输入](../../../algorithms/classify_anomaly_server/tests/test_predict_input_limit.py)和[时序预测输入](../../../algorithms/classify_timeseries_server/tests/test_issue_3533_input_bounds.py)覆盖点数与步数限制。[日志模板](../../../algorithms/classify_log_server/tests/test_issue_4616_incremental_template.py)对照旧模型验证增量更新结果。
- [时序模型回退](../../../algorithms/classify_timeseries_server/tests/test_issue_3850_loader_fallback_policy.py)覆盖加载失败的处理。[图像分类本地模型](../../../algorithms/classify_image_classification_server/tests/test_loader_checksum.py)验证配置校验值后，文件不匹配会阻止加载。
