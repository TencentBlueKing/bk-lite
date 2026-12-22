"""RUM 操作日志。只记页面上的保存动作。"""

from apps.system_mgmt.utils.operation_log_utils import success_logger_for

APP = "rum"
log_rum = success_logger_for(APP)
