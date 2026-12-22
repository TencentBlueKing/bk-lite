"""供旧版系统管理独立升级期间导入，行为由 apps.rpc.workflow 统一维护。"""

from apps.rpc.workflow import build_nats_trigger_subject  # noqa: F401
