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
