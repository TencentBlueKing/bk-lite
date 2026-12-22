"""批量推理的输入边界和 60 秒 JSON 请求。目标检测有独立的路由校验顺序和错误协议。"""

import os

from rest_framework import status
from rest_framework.response import Response

from apps.core.logger import mlops_logger as logger
from apps.mlops.predict_response import map_predict_upstream_status
from apps.mlops.utils.i18n import mlops_message


def validate_batch(request, field, items):
    if not items:
        return Response({"error": mlops_message(request, "error.predict_input_required", field=field)}, status=status.HTTP_400_BAD_REQUEST)
    if not isinstance(items, list):
        return Response({"error": mlops_message(request, "error.predict_input_must_be_array", field=field)}, status=status.HTTP_400_BAD_REQUEST)

    if field == "images":
        limit = int(os.getenv("MLOPS_PREDICT_MAX_IMAGE_BATCH_SIZE", "100"))
    else:
        limit = int(os.getenv("MLOPS_PREDICT_MAX_BATCH_SIZE", "10000"))
    if len(items) > limit:
        return Response(
            {"error": mlops_message(request, "error.predict_batch_limit_exceeded", limit=limit, count=len(items))},
            status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )

    if field == "images":
        max_bytes = int(os.getenv("MLOPS_PREDICT_MAX_IMAGE_BYTES", str(10 * 1024 * 1024)))
        for image in items:
            if isinstance(image, str) and len(image) > max_bytes:
                return Response(
                    {"error": mlops_message(request, "error.image_base64_too_large", limit=max_bytes)},
                    status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                )
    return None


def predict_batch(view, request, serving, *, field, build_url, post):
    items = request.data.get(field)
    config = None if field == "data" else request.data.get("config")
    invalid = validate_batch(request, field, items)
    if invalid is not None:
        return invalid

    try:
        url = build_url(serving_id=view._container_id(serving.id), container_info=serving.container_info)
    except ValueError as error:
        return Response({"error": mlops_message(request, str(error))}, status=status.HTTP_400_BAD_REQUEST)

    payload = {field: items}
    if config is not None:
        payload["config"] = config
    upstream = post(url, json=payload, timeout=60, headers={"Content-Type": "application/json"})
    if upstream.status_code != 200:
        message = mlops_message(request, "error.serving_prediction_service_error", status_code=upstream.status_code)
        logger.error(
            "event=mlops_prediction_rejected prefix=%s serving_id=%s failed_stage=http error_type=UpstreamStatus status=%s",
            view.MLFLOW_PREFIX,
            serving.id,
            upstream.status_code,
        )
        return Response({"error": message, "detail": upstream.text}, status=map_predict_upstream_status(upstream.status_code))

    result = upstream.json()
    # 图片分类直接透传成功响应，包括上游自定义的 success 字段。
    if field != "images" and result.get("success") is False:
        info = result.get("error") or {}
        code = info.get("code", "UNKNOWN")
        message = info.get("message") or mlops_message(request, "error.prediction_failed")
        logger.error(
            "event=mlops_prediction_rejected prefix=%s serving_id=%s failed_stage=result error_type=BusinessError",
            view.MLFLOW_PREFIX,
            serving.id,
        )
        return Response({"error": message, "error_code": code, "details": info.get("details")}, status=status.HTTP_400_BAD_REQUEST)
    return Response(result)
