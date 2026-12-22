"""供旧版监控独立升级期间导入，行为由 apps.module_link.monitored_host 统一维护。"""

from apps.module_link.monitored_host import build_monitored_host_row, normalize_zombie_whitelist  # noqa: F401
