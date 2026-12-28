from pathlib import Path
from types import SimpleNamespace

import pytest


def test_algorithm_get_image_endpoints_use_localized_messages():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    for module in (
        "anomaly_detection.py",
        "timeseries_predict.py",
        "log_clustering.py",
        "classification.py",
        "image_classification.py",
        "object_detection.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        assert source.count("mlops_message(request,") >= 2, module
        assert '"name 参数必填"' not in source, module
        assert '"未找到算法配置' not in source, module


def test_training_lifecycle_endpoints_use_localized_messages():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    for module in (
        "anomaly_detection.py",
        "timeseries_predict.py",
        "log_clustering.py",
        "classification.py",
        "image_classification.py",
        "object_detection.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        for message in (
            "训练任务已在运行中",
            "训练任务未在运行中",
            "训练任务已启动",
            "训练任务已停止",
            "数据集文件不存在",
            "训练配置文件不存在",
        ):
            assert f'"{message}"' not in source, f"{module}: {message}"


def test_dataset_release_archive_messages_use_i18n():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    for module in (
        "anomaly_detection.py",
        "timeseries_predict.py",
        "log_clustering.py",
        "classification.py",
        "image_classification.py",
        "object_detection.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        for message in (
            "归档成功",
            "恢复成功",
            "数据集版本已处于归档状态",
            "数据集版本已经是归档状态",
            "只能恢复已归档的数据集版本",
            "只能恢复归档状态的数据集版本",
        ):
            assert f'"{message}"' not in source, f"{module}: {message}"


def test_training_run_query_messages_use_i18n():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    for module in (
        "anomaly_detection.py",
        "timeseries_predict.py",
        "log_clustering.py",
        "classification.py",
        "image_classification.py",
        "object_detection.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        for message in (
            "分页参数必须为正整数",
            "未找到对应的MLflow实验",
            "未找到训练运行记录",
            "未找到对应的训练运行记录",
            "当前训练运行记录不允许删除",
        ):
            assert f'"{message}"' not in source, f"{module}: {message}"


def test_prediction_validation_messages_use_i18n():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    for module in (
        "anomaly_detection.py",
        "timeseries_predict.py",
        "log_clustering.py",
        "classification.py",
        "image_classification.py",
        "object_detection.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        for message in (
            "参数不能为空",
            "缺少参数",
            "必须是数组格式",
            "批量预测上限为",
            "单张图片 base64 长度超过上限",
        ):
            assert message not in source, f"{module}: {message}"


def test_algorithm_config_in_use_messages_use_i18n():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    for module in (
        "anomaly_detection.py",
        "timeseries_predict.py",
        "log_clustering.py",
        "classification.py",
        "image_classification.py",
        "object_detection.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        assert "无法禁用：有" not in source, module
        assert "无法删除：有" not in source, module


def test_training_run_resource_error_responses_use_i18n():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    direct_response_prefixes = (
        '{"error": f"获取指标列表失败:',
        '{"error": f"获取指标历史数据失败:',
        '{"error": f"获取运行参数失败:',
        '{"error": f"获取模型版本列表失败:',
        '{"error": f"下载模型失败:',
    )
    for module in (
        "anomaly_detection.py",
        "timeseries_predict.py",
        "log_clustering.py",
        "classification.py",
        "image_classification.py",
        "object_detection.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        for prefix in direct_response_prefixes:
            assert prefix not in source, f"{module}: {prefix}"


def test_dataset_release_and_serving_operation_error_responses_use_i18n():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    direct_response_prefixes = (
        '{"error": f"下载失败:',
        '{"error": f"归档失败:',
        '{"error": f"恢复失败:',
        '{"error": f"容器已存在但同步状态失败:',
        '{"error": f"启动服务失败:',
        '{"error": f"停止服务失败:',
        '{"error": f"删除容器失败:',
    )
    for module in (
        "anomaly_detection.py",
        "timeseries_predict.py",
        "log_clustering.py",
        "classification.py",
        "image_classification.py",
        "object_detection.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        for prefix in direct_response_prefixes:
            assert prefix not in source, f"{module}: {prefix}"


def test_serving_prediction_error_responses_use_i18n():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    direct_response_prefixes = (
        '{"error": f"预测失败:',
        '{"error": f"端口 ',
        '{"error": f"模型 ',
        '{"error": f"无法连接到预测服务:',
        '{"error": f"无法连接预测服务:',
        '{"error": f"无法连接推理服务:',
        '{"error": f"预测调用失败:',
        '{"error": f"推理服务错误:',
        '{"error": f"推理失败:',
        '{"error": "服务未启动或容器信息不可用"',
        '{"error": f"预测服务返回错误:',
        '{"error": "预测请求超时（超过',
        '{"error": f"预测请求超时（超过',
        '{"error": f"预测请求异常:',
        'error_info.get("message", "预测失败")',
    )
    for module in (
        "anomaly_detection.py",
        "timeseries_predict.py",
        "log_clustering.py",
        "classification.py",
        "image_classification.py",
        "object_detection.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        for prefix in direct_response_prefixes:
            assert prefix not in source, f"{module}: {prefix}"


def test_training_data_and_configuration_error_responses_use_i18n():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    direct_response_prefixes = (
        '{"error": f"删除失败:',
        '{"error": f"获取失败:',
        '{"error": "训练数据文件不存在"',
        '{"error": "Metadata 不存在"',
        '{"error": "系统配置错误，请联系管理员"',
        '{"error": f"系统配置错误:',
        '{"error": f"配置更新未生效，旧服务保持运行:',
        '{"error": f"配置更新未生效:',
    )
    for module in (
        "timeseries_predict.py",
        "log_clustering.py",
        "classification.py",
        "image_classification.py",
        "object_detection.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        for prefix in direct_response_prefixes:
            assert prefix not in source, f"{module}: {prefix}"


def test_common_dataset_release_serializer_errors_use_i18n():
    serializers_dir = Path(__file__).resolve().parents[1] / "serializers"
    direct_error_prefixes = (
        'f"数据集 {dataset.name} 的版本 {version} 已存在"',
        'f"数据集 {dataset.name} 的版本 {version} 已存在或正在处理中"',
        '"投递异步任务失败"',
        'f"训练数据文件不存在或不属于该数据集"',
        '"创建发布任务失败"',
        '"创建训练任务时必须指定数据集版本"',
    )
    for module in (
        "anomaly_detection.py",
        "classification.py",
        "log_clustering.py",
        "timeseries_predict.py",
    ):
        source = (serializers_dir / module).read_text(encoding="utf-8")
        for prefix in direct_error_prefixes:
            assert prefix not in source, f"{module}: {prefix}"


def test_text_training_data_serializer_errors_use_i18n():
    serializers_dir = Path(__file__).resolve().parents[1] / "serializers"
    direct_error_prefixes = (
        'f"缺少必需列:',
        '"\'value\'列包含空值"',
        '"\'text\'列包含空值"',
        '"\'label\'列包含空值"',
        'f"无效的CSV格式:',
        'f"读取训练数据失败:',
    )
    for module in (
        "anomaly_detection.py",
        "classification.py",
        "timeseries_predict.py",
    ):
        source = (serializers_dir / module).read_text(encoding="utf-8")
        for prefix in direct_error_prefixes:
            assert prefix not in source, f"{module}: {prefix}"


def test_image_dataset_release_and_train_config_errors_use_i18n():
    serializers_dir = Path(__file__).resolve().parents[1] / "serializers"
    direct_error_prefixes = (
        '"版本号格式应为 vX.Y.Z，例如：v1.0.0"',
        'f"数据集 {dataset.name} 的版本 {version} 已存在或正在处理中"',
        '"投递异步任务失败"',
        'f"训练数据文件不存在或不属于该数据集"',
        '"创建发布任务失败"',
        '"必须提供数据集文件或训练数据文件ID"',
        'f"数据集 {dataset.name} 的版本 {version} 已存在"',
        '"hyperopt_config 必须是字典格式"',
        '"hyperopt_config 必须包含 hyperparams 字段"',
        '"hyperparams 必须是字典格式"',
        '"模型版本必须是 \'latest\' 或正整数（如：1, 2, 3）"',
    )
    for module in ("image_classification.py", "object_detection.py"):
        source = (serializers_dir / module).read_text(encoding="utf-8")
        for prefix in direct_error_prefixes:
            assert prefix not in source, f"{module}: {prefix}"


def test_object_detection_metadata_errors_use_i18n():
    source = (Path(__file__).resolve().parents[1] / "serializers" / "object_detection.py").read_text(encoding="utf-8")
    for prefix in (
        '"metadata 必须是字典格式"',
        'f"metadata 缺少必需字段:',
        '"metadata.format 必须为 \'YOLO\'"',
        '"metadata.classes 必须是数组"',
        '"metadata.classes 不能为空"',
        '"metadata.classes 中的所有元素必须是字符串"',
        '"metadata.num_classes 必须是正整数"',
        'f"metadata.num_classes (',
        '"metadata.num_images 必须是正整数"',
        '"metadata.labels 必须是对象"',
        'f"metadata.labels 的键必须是字符串',
        'f"图片 \'{img_name}\' 的第',
        '"metadata.statistics 必须是对象"',
        '"metadata.statistics.total_annotations 必须是非负整数"',
        '"metadata.statistics.class_distribution 必须是对象"',
    ):
        assert prefix not in source, prefix


def test_serving_creation_and_update_response_messages_use_i18n():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    direct_message_prefixes = (
        'response.data["message"] = "服务已创建但启动失败：环境变量未配置"',
        'response.data["message"] = f"服务已创建但启动失败：',
        'response.data["message"] = "服务已创建并启动"',
        'response.data["message"] = "服务已创建，检测到容器已存在并同步容器状态"',
        'response.data["message"] = "服务已创建但启动失败"',
        'response.data["message"] = f"服务已创建但启动失败:',
        'response.data["message"] = f"服务已创建但启动异常:',
        'response.data["message"] = "配置已更新并重启服务"',
        'response.data["message"] = f"配置已更新但重启失败:',
        'response.data["warning"] = "容器已存在，已同步容器信息"',
        'response.data["warning"] = "请手动调用 start 接口重新启动服务"',
        '"message": "检测到容器已存在，已同步容器信息"',
        '"warning": "容器已存在"',
        '"message": "无法查询容器状态"',
        '"message": "webhookd 未返回此容器状态"',
        '"message": "webhookd 未返回容器状态"',
        '"message": "状态查询未返回目标运行时"',
        '"message": f"{transition} 结果待对账"',
    )
    for module in (
        "anomaly_detection.py",
        "classification.py",
        "model_serving.py",
        "log_clustering.py",
        "timeseries_predict.py",
        "image_classification.py",
        "object_detection.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        for prefix in direct_message_prefixes:
            assert prefix not in source, f"{module}: {prefix}"


def test_webhook_and_config_errors_do_not_passthrough_str_e():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    for module in (
        "anomaly_detection.py",
        "timeseries_predict.py",
        "log_clustering.py",
        "classification.py",
        "model_serving.py",
        "image_classification.py",
        "object_detection.py",
        "base.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        assert '{"error": str(e)}' not in source, module
        assert 'raise ValueError("环境变量 MLFLOW_TRACKER_URL 未配置")' not in source, module
        assert '"message": "环境变量 MLFLOW_TRACKER_URL 未配置"' not in source, module
        assert 'logger.error("环境变量 MLFLOW_TRACKER_URL 未配置")' not in source, module


def test_mlflow_and_container_logs_use_stable_templates():
    views_dir = Path(__file__).resolve().parents[1] / "views"
    for module in (
        "classification.py",
        "timeseries_predict.py",
        "image_classification.py",
        "object_detection.py",
        "log_clustering.py",
        "model_serving.py",
    ):
        source = (views_dir / module).read_text(encoding="utf-8")
        if module == "timeseries_predict.py":
            assert 'logger.error("MLFLOW_TRACKER_URL is not configured")' in source, module
        assert "smtp_pwd=super-secret-value" not in source
        assert "旧容器已删除" not in source


@pytest.mark.parametrize("suffix,prefix", [("image_classification", "ImageClassification"), ("object_detection", "ObjectDetection")])
def test_image_serving_missing_tracking_uri_logs_stable_event(monkeypatch, suffix, prefix):
    import logging
    from importlib import import_module

    from apps.mlops.views import image_serving, serving

    view = getattr(import_module(f"apps.mlops.views.{suffix}"), f"{prefix}ServingViewSet")()
    view.get_object = lambda: SimpleNamespace(id=17)
    request = SimpleNamespace(user=SimpleNamespace(permission={"mlops": {f"{suffix}-Start"}}))
    secret = "PRIVATE_TRACKING_CONFIGURATION_SENTINEL"
    monkeypatch.setenv("MLFLOW_TRACKER_URL", secret)
    monkeypatch.setattr(image_serving, "get_mlflow_tracking_uri", lambda: "")
    records = []
    monkeypatch.setattr(serving.logger, "handle", records.append)

    response = view.start(request)
    assert response.status_code == 500
    assert secret not in str(response.data)
    (record,) = records
    assert record.levelno == logging.ERROR
    assert record.msg == "event=mlops_serving_failed prefix=%s serving_id=%s failed_stage=%s error_type=%s"
    assert record.args == (prefix, "17", "tracking_uri", "MissingConfig")
    assert record.getMessage() == f"event=mlops_serving_failed prefix={prefix} serving_id=17 failed_stage=tracking_uri error_type=MissingConfig"
    assert record.exc_info is None
    assert secret not in logging.Formatter().format(record)


@pytest.mark.parametrize(
    "suffix,prefix",
    [
        ("classification", "Classification"),
        ("anomaly_detection", "AnomalyDetection"),
        ("log_clustering", "LogClustering"),
    ],
)
@pytest.mark.parametrize(
    "action,permission,stage",
    [
        ("create", "Add", "create_container"),
        ("update", "Edit", "restart"),
        ("start", "Start", "start_container"),
        ("create", "Add", "create_tracker"),
        ("start", "Start", "start_tracker"),
    ],
)
def test_model_lifecycle_logs_safe_failures_and_preserves_response(monkeypatch, suffix, prefix, action, permission, stage):
    import logging
    from importlib import import_module
    from unittest.mock import Mock

    from rest_framework.response import Response

    from apps.mlops.views import model_serving

    view = getattr(import_module(f"apps.mlops.views.{suffix}"), f"{prefix}ServingViewSet")()
    request = SimpleNamespace(user=SimpleNamespace(locale="en", permission={"mlops": {f"{suffix}-{permission}"}}), data={"model_version": "2"})
    instance = SimpleNamespace(
        id=17,
        is_builtin=False,
        port=9000,
        train_job=SimpleNamespace(id=4, algorithm="train"),
        model_version="latest",
        container_info={"state": "running"},
        refresh_from_db=Mock(),
        save=Mock(),
    )
    view.get_object = lambda: instance
    view._resolve_model_uri = lambda obj: "model"
    monkeypatch.setattr(view.queryset.model.objects, "get", Mock(return_value=instance))
    monkeypatch.setattr(model_serving.BaseServingViewSet, "create", Mock(return_value=Response({"id": 17}, status=201)))
    monkeypatch.setattr(model_serving.BaseServingViewSet, "update", Mock(return_value=Response({"id": 17})))

    def tracker():
        if stage.endswith("_tracker"):
            if suffix == "anomaly_detection":
                raise model_serving.ConfigurationError("PRIVATE_GUARD_SENTINEL")
            return ""
        return "PRIVATE_TRACKING_SENTINEL"

    monkeypatch.setattr(model_serving, "get_mlflow_tracking_uri", tracker)
    monkeypatch.setattr(model_serving, "get_image_by_prefix", lambda *_: "image")
    failure = model_serving.WebhookError("PRIVATE_SERVE_SENTINEL")
    serve = Mock(side_effect=failure)
    remove = Mock(side_effect=model_serving.WebhookError("PRIVATE_REMOVE_SENTINEL"))
    monkeypatch.setattr(model_serving.WebhookClient, "serve", serve)
    monkeypatch.setattr(model_serving.WebhookClient, "remove", remove)
    records = []
    monkeypatch.setattr(model_serving.logger, "handle", records.append)

    result = getattr(view, action)(request)

    assert "PRIVATE_" not in str(result.data)
    assert all("PRIVATE_" not in logging.Formatter().format(record) for record in records)
    (error,) = [record for record in records if record.levelno == logging.ERROR]
    kind = "MissingConfig" if stage.endswith("_tracker") else "WebhookError"
    assert error.msg == "event=mlops_serving_failed prefix=%s serving_id=%s failed_stage=%s error_type=%s"
    assert error.args == (prefix, "17", stage, kind)
    assert error.getMessage() == f"event=mlops_serving_failed prefix={prefix} serving_id=17 failed_stage={stage} error_type={kind}"
    if stage.endswith("_tracker"):
        serve.assert_not_called()
        assert error.exc_info is None
    else:
        serve.assert_called_once()
        assert error.exc_info[1] is not failure
        assert error.exc_info[2] is failure.__traceback__ is not None
    if action == "start" or (stage == "create_tracker" and suffix == "log_clustering"):
        assert result.status_code == 500
        assert result.data["error"]
        instance.save.assert_not_called()
    else:
        assert result.status_code == (201 if action == "create" else 200)
        assert result.data["container_info"]["status"] == "error"
        instance.save.assert_called_once_with(update_fields=["container_info"])
    if action == "update":
        remove.assert_called_once_with(f"{prefix}_Serving_17")
        (warning,) = [record for record in records if record.levelno == logging.WARNING]
        assert warning.msg == "event=mlops_serving_remove_skipped prefix=%s serving_id=%s error_type=%s"
        assert warning.args == (prefix, 17, "WebhookError")
        assert warning.getMessage() == f"event=mlops_serving_remove_skipped prefix={prefix} serving_id=17 error_type=WebhookError"
        assert warning.exc_info is None
    else:
        remove.assert_not_called()
