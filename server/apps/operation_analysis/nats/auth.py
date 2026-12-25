"""供旧版OpsPilot 与 RPC 客户端独立升级期间导入，行为由 apps.rpc.operation_analysis_auth 统一维护。"""

from apps.rpc.operation_analysis_auth import sign_dashboard_request, sign_module_data_request  # noqa: F401
