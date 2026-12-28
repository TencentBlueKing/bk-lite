from functools import partial, wraps

from core.logger import logger, safe_exception_info


def log_request_failure(operation, error):
    logger.exception(
        "event=cloud_request_failed operation=%s failed_stage=request error_type=%s",
        operation,
        type(error).__name__,
        exc_info=safe_exception_info(error),
    )


def cloud_request(method, *, translate_http_error=False):
    """只包装 (self, **kwargs) 接口，参数绑定错误仍交给调用方。"""

    @wraps(method)
    def request(self, **kwargs):
        try:
            return method(self, **kwargs)
        except Exception as error:  # noqa: BLE001  SDK 和参数异常均遵循原接口的失败返回约定。
            log_request_failure(method.__qualname__, error)
            message = str(error)
            if translate_http_error and str(error).startswith("SDK.HttpError"):
                message = "连接云服务器失败，请稍后再试！"
            return {"result": False, "message": message}

    return request


aliyun_http_request = partial(cloud_request, translate_http_error=True)
