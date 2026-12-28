"""内部 DRF 接口的响应体。调用方决定文案和 HTTP 状态，渲染仍由 DRF 完成。"""

from rest_framework.response import Response


def drf_detail(detail, *, status):
    return Response({"detail": detail}, status=status)


def drf_error(error, *, status):
    return Response({"error": error}, status=status)


def drf_coded_detail(code, detail, *, status):
    return Response({"code": code, "detail": detail}, status=status)


def drf_coded_message(code, message, *, status):
    return Response({"code": code, "message": message}, status=status)
