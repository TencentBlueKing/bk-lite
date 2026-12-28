"""业务模块与网关共用的操作类型和结果。保持与既有审计记录相同的字符串值。"""


class OperationAction:
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    EXECUTE = "execute"


class OperationOutcome:
    SUCCESS = "success"
    FAILURE = "failure"
    ACCEPTED = "accepted"
    UNRECORDED = ""


def success_logger_for(app, *, default_target_type=""):
    """绑定页面所属应用与默认对象类型。写入与脱敏仍由 log_operation 负责，调用方只提交业务字段。"""

    def record(request, action_type, summary, *, target_type=default_target_type, target_id="", target_name="", detail=None):
        from apps.system_mgmt.utils.operation_log_utils import log_operation

        log_operation(
            request,
            action_type,
            app,
            summary,
            target_type=target_type,
            target_id="" if target_id is None else target_id,
            target_name=target_name or "",
            detail=detail,
            outcome=OperationOutcome.SUCCESS,
        )

    return record
