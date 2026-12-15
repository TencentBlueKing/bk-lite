# 预置日志聚类模型的内置发布记录

Status: ready

## Problem Statement

日志聚类的正常发布来自一条训练任务，启停、状态和预测都按容器名 `LogClustering_Serving_{记录ID}` 处理。预置镜像里已经带有 Spell 模型，部署时用 `MLOPS_PRESET_BASE_URL` 告诉 Server 这只容器的地址，预测路径是 `{MLOPS_PRESET_BASE_URL}/Spell/predict`。这只容器对不上现有容器名，所以日志聚类发布列表看不到它。

## Solution

只做日志聚类，做法和已经落地的预置时序一致。预置镜像里的 Spell 对应一条内置训练任务和一条内置发布记录，第一次写入挂在内置根组织上。`MLOPS_PRESET_BASE_URL` 有值时，这两条记录出现在列表里，预测走预置地址。变量没有值时，内置记录不出现。Server 不查看容器状态，也不访问容器的健康检查。

发布列表藏起内置记录的启停和删除，接口同时拒绝。使用示例保留，并且可以发送。配置保留，内置发布只能改组织。训练任务列表藏起训练、详情、编辑、删除。重新训练、编辑、删除由接口拒绝。详情接口也拒绝，避免用内置记录去查询 MLflow。训练任务的组织不随发布记录改变。

## User Stories

1. As a 发布列表用户, I want the builtin Spell model to appear in the existing log-clustering serving list, so that I can open its usage example without starting a container named after the serving id.
2. As a 发布列表用户, I want start, stop, and delete to be absent on a builtin serving row and rejected by the API, so that those actions cannot target the preset container. Configuration stays, and only the organizations can change.
3. As a 训练任务用户, I want train, detail, edit, and delete to be absent on a builtin training job and rejected by the API, so that the job cannot be changed and its detail view cannot query MLflow.
4. As a 部署管理员, I want a missing builtin root or a failed builtin seed to warn and let the server finish starting, so that I can run the seed command again after the organization exists.

## Implementation Decisions

- 本次只种子 `Spell`。发布记录的名称只用于列表展示，预测地址使用训练任务的 `algorithm`。
- 部署是否带有预置容器，只看 `MLOPS_PRESET_BASE_URL` 去空白、去尾部斜杠后是否非空。变量存在时内置记录出现；不存在时从发布列表、训练任务列表和 NATS 的 `log_clustering_serving` 中排除。
- 两条记录都带 `is_builtin`。序列化器原样返回，页面不把这个字段画成表单项，调用方不能修改。训练任务的 `dataset_version` 为空，`hyperopt_config` 为空，因此保存时不上传 MinIO。发布记录不写端口，`container_info` 为空对象。
- 第一次写入挂在 `GroupUtils.builtin_root()` 上，也就是 `parent_id=0` 且 `is_builtin=True` 的活动组织。这个组织不存在时，种子命令失败，消息是「默认组织 Default 不存在，无法写入预置日志聚类发布记录」，并且自己不写失败日志。`batch_init` 把这次种子放在时序种子之后、单独的 try 里：失败时写一条告警，包含稳定事件名、`failed_stage`、`error_type`、异常消息和受控堆栈，标准输出只保留异常类型和重试命令 `init_builtin_log_clustering`，然后继续启动。一边失败不跳过另一边。已有记录的名称和组织保持不变；缺发布记录时，新发布记录仍挂内置根组织，不复制已经漂走的训练任务组织。不给内置记录加数据库唯一约束。
- 发布列表和训练任务列表沿用现有页面：页面只看 `is_builtin`。内置发布隐藏启停和删除，保留使用示例和配置。配置里只有组织可改，提交走原来的编辑接口，请求体只有组织。打开配置时不查询模型版本。内置发布的组织不必与训练任务相同。
- 状态刷新跳过内置发布，不向 webhookd 查询 `LogClustering_Serving_{记录ID}`。启停、删除、移除容器，以及除组织以外的编辑，都在拼接该容器名或调用 MLflow 之前拒绝。只改组织时不查询 MLflow，也不启停容器。
- 训练任务的重新训练、停止、编辑、删除，以及运行记录、指标、参数、模型版本和模型下载，都返回拒绝，并且不访问 MLflow。训练任务的组织不能通过编辑修改。
- 调用方发给 MLOps 的请求体保持 `{"data":[日志文本], "config"?: dict}`。转发给算法服务时包成 `{"request": {"data":[日志文本], "config"?: dict}}`，对应 BentoML 方法参数 `request: LogClusterRequest`。内置发布的地址是 `{MLOPS_PRESET_BASE_URL}/{algorithm}/predict`。算法名为空，或包含 `/`、`\`、`..`、`?`、`#` 时拒绝，并且不发出上游请求。日志和标准输出不记录预置地址。

## Testing Decisions

测试从命令、列表接口和预测入口观察结果。页面按钮沿用时序预测已经验证过的 `is_builtin` 分支，这次不改页面。

- 种子命令：变量不存在时不写记录；变量存在且内置根组织在时写下一对记录，重复执行不新增；内置根组织缺失时命令失败且不写失败日志；已有内置训练任务但没有发布记录时只补发布记录，发布记录挂内置根组织；已有内置训练任务的名称或组织与种子不同时复用该行，不覆盖字段；同名普通训练任务旁边仍新建内置记录。
- `batch_init`：日志聚类种子失败时初始化仍成功，时序种子仍会执行；告警模板带独立的异常类型和异常消息，恰好一条受控堆栈成立，异常正文不进入标准输出。
- 发布与训练接口：变量不存在时列表看不到内置记录；存在时可见，并返回 `is_builtin`。内置发布的启停、删除、移除容器返回拒绝，并且不调用 webhookd。状态刷新不查询内置发布。只提交组织的编辑可以改发布记录，训练任务的组织不变，名称不变，并且不查询 MLflow。编辑里再带其它字段则拒绝，组织不改变。训练任务的重新训练、编辑、删除，以及运行记录详情返回拒绝，并且不查询 MLflow。NATS 的日志聚类发布列表在变量不存在时排除内置记录。
- 预测：内置发布把请求发到 `{基址}/Spell/predict`。调用方请求体仍是日志列表和可选 config，转发时放在 `request` 字段里。算法名会改变路径时返回拒绝，上游请求不发出。连接失败的日志不包含预置地址。

## Out of Scope

- 异常检测的 ECOD、PELT、EWMA，以及时序预测以外的其它预置模型。
- 把预置容器改成按 `LogClustering_Serving_{记录ID}` 启停或刷新状态。
- 用卷挂载或本地路径代替 `MLOPS_PRESET_BASE_URL`。
- 为同时跑两次种子增加唯一约束或冲突后重读。
- 修改 Spell 的窗口或样本长度。
