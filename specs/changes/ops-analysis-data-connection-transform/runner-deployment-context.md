# 运营分析转换执行上下文

独立服务 `ops-analysis-transform-runner` 已从产品路径移除。REST/Excel 转换不再有 URL、Token、8 秒 HTTP 超时，也不再占用额外端口、密钥或磁盘卷。

当前边界：

- 执行位置：Server 请求进程，以及既有的 Excel 物化 Celery Worker。
- 数据：当次已经取到的行，写入系统临时目录中的临时 SQLite 表 `rows`，跑完即删。
- 语句：一条以 `SELECT` 或 `WITH` 开头的只读查询，超时 5 秒。
- 拒绝：写入、ATTACH、加载扩展、读写服务器文件。查询拿不到业务库凭据或 REST Header。
- 配置形状：`transform_config = {enabled, query}`。旧的已启用 Python（`script` 非空且没有可用 `query`）在 REST 运行时失败，并提示改为查询。

不要再部署 Runner，也不要在 `server/envs/.env.example` 中恢复 `TRANSFORM_RUNNER_*`。
