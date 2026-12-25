"""供旧版告警独立升级期间导入，行为由 apps.rpc.job_callback 统一维护。"""

from apps.rpc.job_callback import verify_callback_signature  # noqa: F401
