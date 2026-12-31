# 训练与算法服务

算法服务按目录独立构建，服务清单和包声明见[代码索引](../code-index.md)。[共享训练入口](../../../algorithms/training_runtime/train.sh)与[数据集下载](../../../algorithms/training_runtime/download_dataset.py)承担公共流程。服务的 CLI、训练参数和依赖由各自目录维护。

以日志分类为例，[Makefile](../../../algorithms/classify_log_server/Makefile) 的 serving 目标通过 BentoML 加载 [MLService](../../../algorithms/classify_log_server/classify_log_server/serving/service.py)。排查服务启动时应核对对应包的入口和镜像构建方式。训练容器由执行侧的 [Docker](../../../agents/webhookd/mlops/docker/train.sh) 或 [Kubernetes](../../../agents/webhookd/mlops/kubernetes/train.sh) 脚本启动。训练任务与数据集管理见 [MLOps](mlops.md)。
