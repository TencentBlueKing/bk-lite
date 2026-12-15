"""运营分析通用查询在 CMDB 侧的执行上限。

超限直接失败，不截断、不把超出的部分夹进结果。
"""

# 明细每页最多 100 条。
DETAIL_PAGE_SIZE_MAX = 100

# 不分页的模型列表最多 500 条，超出直接失败。
MODEL_LIST_MAX = 500

# 不分页的实例明细最多 500 条。行是整份属性，更宽的结果由 1MB 回退拦住。
INSTANCE_DETAIL_MAX = 500

# 不分页的一跳明细最多 1000 条。一行只有六个短字段，再高容易顶满 1MB。
ONE_HOP_LIST_MAX = 1000

# 分布、聚合等统计分组最多 500 组。
STAT_GROUP_MAX = 500

# 模型 / 实例统计前，扫描实例最多 5 万。
SCAN_INSTANCE_MAX = 50_000

# 图查询超时（毫秒）。FalkorDB 使用该值；Neo4j 事务使用 30 秒。
QUERY_TIMEOUT_MS = 30_000

# 平台 NATS 默认消息上限 1MB。查询正文另有 900KB 预算，见 nats_reply_budget。
NATS_MESSAGE_MAX_BYTES = 1_048_576
