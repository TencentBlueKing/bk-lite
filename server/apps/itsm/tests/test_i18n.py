import json
from types import SimpleNamespace

import pytest

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.loader import LanguageLoader, clear_language_cache
from apps.itsm.services.ticket.actions import NodeActionValidationError
from apps.itsm.views.access import api_errors


def _leaf_keys(node, prefix=""):
    keys = set()
    for name, value in node.items():
        path = f"{prefix}.{name}" if prefix else name
        if isinstance(value, dict):
            keys.update(_leaf_keys(value, path))
        else:
            keys.add(path)
    return keys


def _leaf_values(node):
    values = []
    for value in node.values():
        values.extend(_leaf_values(value) if isinstance(value, dict) else [value])
    return values


def _request(locale):
    return SimpleNamespace(user=SimpleNamespace(locale=locale))


def test_itsm_language_keys_align_and_cover_fixed_api_copy():
    clear_language_cache(app="itsm")
    english = LanguageLoader(app="itsm", default_lang="en")
    chinese = LanguageLoader(app="itsm", default_lang="zh-Hans")
    english_keys = _leaf_keys(english.translations)
    chinese_keys = _leaf_keys(chinese.translations)
    expected = {
        "default.product_name",
        "default.tab_title",
        "portal.default_title",
        "portal.default_subtitle",
        "error.record_not_found",
        "error.attachment_storage_unavailable",
        "error.flowable_unavailable",
        "error.permission_denied",
        "error.request_validation_failed",
        "error.view_messages.request_method_not_supported",
        "error.view_messages.ticket_title_length_invalid",
        "error.view_messages.attachment_extension_not_allowed",
        "error.service_errors.handling_opinion_required",
        "error.service_errors.bound_query_api_removed",
        "error.service_errors.field_fetch_config_check",
        "error.service_errors.invalid_export_request",
        "error.service_errors.manual_trigger_node_id_conflict",
        "error.service_errors.ticket_filter_workflow_required",
        "trigger_catalog.system_fields.sn",
        "trigger_catalog.system_fields.title",
        "trigger_catalog.system_fields.status",
        "trigger_catalog.system_fields.creator",
        "trigger_catalog.system_fields.workflow_id",
        "trigger_catalog.system_fields.service_id",
        "trigger_catalog.system_fields.is_test",
        "trigger_catalog.is_test.yes",
        "trigger_catalog.is_test.no",
    }
    assert english_keys == chinese_keys
    assert not any(any("\u4e00" <= character <= "\u9fff" for character in value) for value in _leaf_values(english.translations))
    assert expected <= english_keys
    assert all(english.get(key) != chinese.get(key) for key in expected)
    english_view_messages = english.get("error.view_messages")
    chinese_view_messages = chinese.get("error.view_messages")
    assert english_view_messages.keys() == chinese_view_messages.keys()
    assert all(english_view_messages[key] != chinese_view_messages[key] for key in english_view_messages)
    english_service_errors = english.get("error.service_errors")
    chinese_service_errors = chinese.get("error.service_errors")
    assert english_service_errors.keys() == chinese_service_errors.keys()
    assert len(set(chinese_service_errors.values())) == len(chinese_service_errors)
    assert all(english_service_errors[key] != chinese_service_errors[key] for key in english_service_errors)


@pytest.mark.parametrize(
    ("locale", "expected"),
    [("en", "You are not allowed to perform this action."), ("zh-CN", "无权执行此操作")],
)
def test_api_permission_errors_follow_user_locale(locale, expected):
    @api_errors
    def forbidden(_request):
        raise PermissionError()

    response = forbidden(_request(locale))
    assert json.loads(response.content)["message"] == expected


@pytest.mark.parametrize(("locale", "expected"), [("en", "Please enter a handling opinion."), ("zh-CN", "请填写处理意见")])
def test_service_validation_exceptions_follow_user_locale(locale, expected):
    @api_errors
    def invalid_action(request):
        raise NodeActionValidationError("请填写处理意见")

    response = invalid_action(_request(locale))

    assert json.loads(response.content)["message"] == expected


def test_api_field_error_details_follow_user_locale():
    @api_errors
    def invalid_field(request):
        raise ValueError({"fetch": ["绑定的查询接口已下线，请重新选择字段取数接口"]})

    response = invalid_field(_request("en"))

    assert json.loads(response.content)["data"]["errors"] == {
        "fetch": ["The bound query API is no longer available. Select another field fetch API."]
    }


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("en", "The bound query API is no longer available. Select another field fetch API."),
        ("zh-CN", "绑定的查询接口已下线，请重新选择字段取数接口"),
    ],
)
def test_field_fetch_validation_errors_follow_user_locale(locale, expected):
    from apps.itsm.views.field_fetch import field_validation_errors

    @field_validation_errors
    def invalid_field_fetch(request):
        raise ValueError("绑定的查询接口已下线，请重新选择字段取数接口")

    response = invalid_field_fetch(_request(locale))

    assert json.loads(response.content)["message"] == expected


@pytest.mark.parametrize(("locale", "expected"), [("en", "Invalid export request."), ("zh-CN", "无效的导出请求")])
def test_export_filter_errors_follow_user_locale(locale, expected, monkeypatch):
    from apps.itsm.services.ticket import export_jobs
    from apps.itsm.services.ticket.form_filters import InvalidFormFilter
    from apps.itsm.views.ticket_export import export_tickets

    def reject_export(*_args):
        raise InvalidFormFilter("无效的导出请求")

    monkeypatch.setattr(export_jobs, "prepare_export", reject_export)
    request = _request(locale)
    request.method = "POST"
    request.body = b"{}"
    request.user.permission = {"itsp": {"ticket-View", "ticket-Export"}}

    response = export_tickets(request)

    assert response.status_code == 400
    assert json.loads(response.content)["message"] == expected


@pytest.mark.parametrize(
    ("locale", "expected"),
    [("en", "The change window conflicts with another window."), ("zh-CN", "变更窗口冲突")],
)
def test_work_schedule_errors_follow_user_locale(locale, expected, monkeypatch):
    from apps.itsm.services.work_schedules import WorkScheduleError
    from apps.itsm.views import extend

    def reject_schedule(*_args, **_kwargs):
        raise WorkScheduleError("变更窗口冲突")

    monkeypatch.setattr(extend, "mutate_change_window", reject_schedule)
    request = _request(locale)
    request.method = "POST"
    request.body = b"{}"
    request.user.username = "operator"
    request.user.domain = "example.test"

    response = extend._write_work_schedule(request, "changes", ())

    assert response.status_code == 400
    assert json.loads(response.content)["message"] == expected


def test_dynamic_service_exception_does_not_match_a_static_translation():
    from apps.itsm.utils.i18n import localize_itsm_exception

    message = "绑定的查询接口已下线，请重新选择字段取数接口：field_17"

    assert localize_itsm_exception(_request("en"), message) == message


@pytest.mark.parametrize(
    ("locale", "expected"),
    [("en", "The data table must be an object containing configured fields only."), ("zh-CN", "数据必须为对象，且只能包含已配置字段")],
)
def test_data_table_validation_errors_follow_user_locale(locale, expected):
    from apps.itsm.views.m2 import data_table_errors

    @data_table_errors
    def invalid_data_table(request):
        raise ValueError("数据必须为对象，且只能包含已配置字段")

    response = invalid_data_table(_request(locale))

    assert json.loads(response.content)["message"] == expected


@pytest.mark.parametrize(
    ("locale", "expected"),
    [("en", "Enter a service name and select a workflow."), ("zh-CN", "请填写服务名称并选择流程")],
)
def test_service_serializer_validation_errors_follow_user_locale(locale, expected):
    from rest_framework.exceptions import ValidationError

    from apps.itsm.serializers.service import ServiceSerializer

    serializer = ServiceSerializer(context={"request": _request(locale)})

    with pytest.raises(ValidationError) as exc_info:
        serializer.validate({})

    assert str(exc_info.value.detail[0]) == expected


@pytest.mark.parametrize(("locale", "expected"), [("en", "Enter a handler group name."), ("zh-CN", "请填写处理组名称")])
def test_handler_group_serializer_validation_errors_follow_user_locale(locale, expected):
    from rest_framework.exceptions import ValidationError

    from apps.itsm.serializers.org import HandlerGroupSerializer

    serializer = HandlerGroupSerializer(context={"request": _request(locale)})

    with pytest.raises(ValidationError) as exc_info:
        serializer.validate_name("  ")

    assert str(exc_info.value.detail[0]) == expected


@pytest.mark.parametrize(("locale", "expected"), [("en", "The notification template syntax is invalid."), ("zh-CN", "通知模板格式不正确")])
def test_notify_template_serializer_validation_errors_follow_user_locale(locale, expected):
    from rest_framework.exceptions import ValidationError

    from apps.itsm.serializers.org import NotifyTemplateSerializer

    serializer = NotifyTemplateSerializer(context={"request": _request(locale)})

    with pytest.raises(ValidationError) as exc_info:
        serializer._validated_source("{{")

    assert str(exc_info.value.detail[0]) == expected


@pytest.mark.parametrize(
    ("locale", "reason", "expected"),
    [
        ("en", "作业参数未通过模板的必填或选项校验", "Job parameters do not meet the template's required or option rules."),
        ("zh-CN", "作业参数未通过模板的必填或选项校验", "作业参数未通过模板的必填或选项校验"),
        ("en", "接口请求失败：tenant-specific upstream text", "接口请求失败：tenant-specific upstream text"),
    ],
)
def test_ticket_history_localizes_only_known_auto_execution_reasons(locale, reason, expected):
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from apps.itsm.services.ticket.history import ticket_history

    execution = SimpleNamespace(
        id=7,
        detail={"node_id": "auto", "reason": reason},
        status="failed",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    ticket = SimpleNamespace(
        logs=SimpleNamespace(all=lambda: []),
        auto_executions=SimpleNamespace(all=lambda: [execution]),
        status_id=None,
    )

    history = ticket_history(ticket, [], {"nodes": [{"id": "auto", "type": "auto"}]}, source=_request(locale))

    assert history[0]["message"] == expected


@pytest.mark.parametrize(("locale", "expected"), [("en", "This request method is not supported."), ("zh-CN", "不支持的请求方法")])
def test_ticket_view_errors_follow_user_locale(locale, expected):
    from apps.itsm.views.ticket_operations import batch_options

    request = _request(locale)
    request.method = "GET"
    request.user.permission = {"itsp": {"ticket-View"}}

    response = batch_options(request)

    assert response.status_code == 405
    assert json.loads(response.content)["message"] == expected


@pytest.mark.parametrize(("locale", "expected"), [("en", "Insufficient permissions"), ("zh-CN", "权限不足")])
def test_has_permission_errors_follow_user_locale(locale, expected):
    @HasPermission("ticket-View")
    def protected(_request):
        raise AssertionError("a denied request must not reach the view")

    request = _request(locale)
    request.user.permission = {"itsp": set()}
    response = protected(request)
    assert json.loads(response.content)["message"] == expected
