# CMDB 配置采集目标列表下发

## 能力边界

- 配置采集、立即采集和连通测试共用节点 Telegraf 子配置里的 HTTP Header。
- 目标个数少于 400 且目标字符串少于 6000 字节时，Header 继续携带 `get_hosts()` 的完整列表。
- 持久化采集任务达到上述任一阈值时，Header 只带 `cmdbquery_task_hosts=1` 和 `collect_task_id`，由 Stargazer 经 NATS `cmdb_get_collect_task_hosts` 取回同一份字段名和列表。
- 扫描任务继续内联目标列表，不按 `ScanFamilyRun.id` 回查采集任务。
- `collect_task_id` 只接受正整数。查询失败时本次采集或探测失败，不按空目标继续。
- 发布顺序是先 Stargazer，后 Server。
