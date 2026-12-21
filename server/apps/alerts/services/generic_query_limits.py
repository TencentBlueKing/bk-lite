"""运营分析通用查询在告警中心侧的执行上限。"""

# 明细每页最多 100 条。
DETAIL_PAGE_SIZE_MAX = 100

# 不分页的告警或事件明细最多 500 条，超出直接失败。
ALERT_CENTER_LIST_MAX = 500

# 统计分组最多 500 组。
STAT_GROUP_MAX = 500

# 时间范围必填，最长 90 天。
RANGE_MAX_DAYS = 90
RANGE_MAX_SECONDS = 90 * 24 * 60 * 60

# 平台 NATS 默认消息上限 1MB。查询正文另有 900KB 预算，见 nats_reply_budget。
NATS_MESSAGE_MAX_BYTES = 1_048_576
