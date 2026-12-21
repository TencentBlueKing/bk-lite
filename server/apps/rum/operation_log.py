"""RUM 操作日志。只记页面上的保存动作。"""

from apps.system_mgmt.models.operation_log import OperationLog
from apps.system_mgmt.utils.operation_log_utils import log_operation

APP = "rum"


def log_rum(request, action_type, summary, *, target_type="", target_id="", target_name="", detail=None):
    log_operation(
        request,
        action_type,
        APP,
        summary,
        target_type=target_type,
        target_id="" if target_id is None else target_id,
        target_name=target_name or "",
        detail=detail,
        outcome=OperationLog.OUTCOME_SUCCESS,
    )
