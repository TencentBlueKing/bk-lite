# Algorithms 模块约束

先读取根 [AGENTS.md](../AGENTS.md)，任务仍由 poteto-mode 路由。本文件仅补充算法服务的实际差异。

## 训练入口与构建

六个 `classify_*_server` 服务共用 `algorithms/training_runtime`。在仓库内运行入口时保留相对软链接。各服务持有自己的 CLI、默认数据集、文案和 `train.json`；不要将服务差异硬编码进共享运行时。

Python 依赖使用 `uv`，版本以各服务 `pyproject.toml` 和锁文件为准。服务命令以其 Makefile 和 README 为准，在服务目录运行 `uv run pytest <相关路径>`。涉及共享训练入口时，从仓库根运行 `pytest algorithms/tests`。

镜像以单个服务目录为构建上下文。本地构建命令为 `docker build --build-context training_runtime=../training_runtime -f support-files/release/Dockerfile .`，需要支持命名上下文的 BuildKit。发布使用服务 Makefile，并受用户授权限制。

## 模型与配置

- 新模型沿用对应服务的基类和 `ModelRegistry` 注册机制，实现该基类要求的方法，并同步实际使用的配置 Schema 与 `SUPPORTED_MODELS`。
- 特征工程沿用对应服务 `preprocessing/` 的实现和配置开关，不旁路已有训练流水线。
- 训练参数由 `train.json` 等配置承载，必需项在配置边界校验，不在训练代码中静默补齐缺失配置。
- MLflow 地址从 `MLFLOW_TRACKING_URI` 注入；使用 MinIO 下载脚本时，所需连接信息和凭据也由环境注入。
- `training/` 负责离线训练，`serving/` 负责在线推理。CPU 密集训练可以同步执行；不得因此把耗时任务塞进在线请求的事件循环。

## 数据切分与日志

异常检测、时间序列、日志和文本服务在最终训练阶段存在 train 与 val 合并流程。图片分类和目标检测遵循 YOLO 的 train/val 分离与验证过程。修改策略前核对对应 `training/trainer.py`、数据加载器和测试，不以统一形式为由合并验证集，不以未经测量的百分比宣称收益。test 集必须保留为独立评估数据。

独立算法服务沿用现有 Loguru 入口，不套用 Server 的 `apps.core.logger` 导入。日志的等级、敏感值、traceback 所有权及回归测试遵守 `docs/engineering/backend-engineering.md` §8。公共 API 保留类型提示，Python 格式以当前工具配置为准。
