"""Wiki 活跃版本冲突不带 retryable 字段，其他服务错误按原样保留该字段。"""

from django.http import JsonResponse


def active_generation_conflict(error):
    return JsonResponse(
        {
            "result": False,
            "message": str(error),
            "code": error.code,
            "details": error.details,
        },
        status=409,
    )


def service_error_response(error, *, message=None, status=None):
    return JsonResponse(
        {
            "result": False,
            "message": str(error) if message is None else message,
            "code": error.code,
            "retryable": error.retryable,
            "details": error.details,
        },
        status=error.status_code if status is None else status,
    )
