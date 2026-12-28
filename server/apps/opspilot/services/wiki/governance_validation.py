"""Wiki 治理接口共用的校验错误。各业务保留自己的错误类型和文案。"""

from jsonschema import Draft202012Validator


class WikiGovernanceError(Exception):
    def __init__(self, code, message, *, status_code=422, retryable=False, details=None):
        self.code = str(code)
        self.status_code = int(status_code)
        self.retryable = bool(retryable)
        self.details = dict(details or {})
        super().__init__(message)

    @classmethod
    def from_generation_error(cls, error):
        return cls(
            error.code,
            str(error),
            status_code=409 if error.retryable else 422,
            retryable=error.retryable,
            details=error.details,
        )


def contract_issues(payload, schema):
    """按路径和错误信息排序后返回前 20 条，根路径为 $。"""
    errors = sorted(
        Draft202012Validator(schema).iter_errors(payload),
        key=lambda error: (tuple(str(part) for part in error.absolute_path), error.message),
    )
    return [
        {"path": ".".join(str(part) for part in error.absolute_path) or "$", "message": error.message}
        for error in errors[:20]
    ]
