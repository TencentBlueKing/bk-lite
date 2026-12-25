"""供旧版监控、告警和联动层独立升级期间导入，行为由 apps.module_link.monitor_catalog 统一维护。"""

from apps.module_link.monitor_catalog import CMDB_MODEL_TO_MONITOR_OBJECT, CMDB_MONITOR_SYNC_MODEL_IDS, builtin_model_id  # noqa: F401
