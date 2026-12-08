"""当前插件指标目录导入/导出契约。"""

import json

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.base.models import User
from apps.core.exceptions.base_app_exception import ValidationAppException
from apps.monitor.models import MonitorObject, MonitorPlugin
from apps.monitor.models.monitor_metrics import Metric, MetricGroup
from apps.monitor.services.metric_catalog_import import METRIC_CATALOG_SHAPE_ERROR, extract_metric_catalog_items, parse_metric_catalog_items
from apps.monitor.views.monitor_metrics import MetricViewSet


def test_extract_metric_catalog_items_accepts_array_and_plugin_export():
    items = [{"name": "cpu"}]
    assert parse_metric_catalog_items(items) == items
    assert parse_metric_catalog_items({"plugin": "x", "metrics": items}) == items
    assert extract_metric_catalog_items(items) == items
    assert extract_metric_catalog_items({"plugin": "x", "metrics": items}) == items


def test_extract_metric_catalog_items_rejects_invalid_payload():
    assert parse_metric_catalog_items({"plugin": "x"}) is None
    with pytest.raises(ValidationAppException, match="metrics"):
        extract_metric_catalog_items({"plugin": "x"})


def _superuser(username):
    user = User.objects.create_user(username=username, password="testpass123")
    user.is_superuser = True
    user.save(update_fields=["is_superuser"])
    return user


def _plugin_fixture(*, suffix, template_type="api", collect_type="api", is_pre=False):
    monitor_object = MonitorObject.objects.create(
        name=f"CatalogImportHost{suffix}",
        display_name=f"CatalogImportHost{suffix}",
        instance_id_keys=["instance_id"],
    )
    plugin = MonitorPlugin.objects.create(
        name=f"CatalogImportPlugin{suffix}",
        display_name=f"CatalogImportPlugin{suffix}",
        template_id=f"catalog-import-{suffix}",
        template_type=template_type,
        collector="test",
        collect_type=collect_type,
        is_pre=is_pre,
    )
    plugin.monitor_object.add(monitor_object)
    return monitor_object, plugin


def _metric(*, monitor_object, plugin, group, name, is_pre=False, query="up{__$labels__}"):
    return Metric.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        metric_group=group,
        name=name,
        display_name=name,
        query=query,
        unit="none",
        data_type="Number",
        instance_id_keys=["instance_id"],
        is_pre=is_pre,
    )


def _import(user, payload):
    request = APIRequestFactory().post("/monitor/api/metrics/import/", payload, format="json")
    force_authenticate(request, user=user)
    return MetricViewSet.as_view({"post": "import_catalog"})(request)


def _export(user, params):
    request = APIRequestFactory().get("/monitor/api/metrics/export/", params)
    force_authenticate(request, user=user)
    return MetricViewSet.as_view({"get": "export_catalog"})(request)


def _payload_metric(name, group="Base", **overrides):
    item = {
        "metric_group": group,
        "name": name,
        "display_name": name.replace("_", " ").title(),
        "query": f'{name}{{instance_id="x"}}',
        "unit": "none",
        "data_type": "Number",
        "description": "",
        "dimensions": [],
    }
    item.update(overrides)
    return item


@pytest.mark.django_db
def test_import_accepts_plugin_export_metrics_wrapper():
    monitor_object, plugin = _plugin_fixture(suffix="wrap")
    user = _superuser("catalog_import_wrap")
    response = _import(
        user,
        {
            "monitor_plugin": plugin.id,
            "monitor_object": monitor_object.id,
            "metrics": {"plugin": "ignored", "metrics": [_payload_metric("wrapped_metric")]},
        },
    )
    payload = json.loads(response.content)
    assert payload["data"]["created"] == ["wrapped_metric"]


@pytest.mark.django_db
def test_import_creates_custom_metrics_and_groups_with_is_pre_false():
    monitor_object, plugin = _plugin_fixture(suffix="create")
    user = _superuser("catalog_import_create")
    response = _import(
        user,
        {
            "monitor_plugin": plugin.id,
            "monitor_object": monitor_object.id,
            "metrics": [_payload_metric("cpu_usage_total", "CPU"), _payload_metric("mem_used", "Memory")],
        },
    )
    payload = json.loads(response.content)

    assert response.status_code == 200
    assert payload["result"] is True
    assert payload["data"]["created"] == ["cpu_usage_total", "mem_used"]
    assert payload["data"]["updated"] == []
    assert payload["data"]["skipped"] == []

    metrics = list(Metric.objects.filter(monitor_plugin=plugin).order_by("name"))
    assert [item.name for item in metrics] == ["cpu_usage_total", "mem_used"]
    assert all(item.is_pre is False for item in metrics)
    assert {item.metric_group.name for item in metrics} == {"CPU", "Memory"}
    assert all(item.metric_group.is_pre is False for item in metrics)
    assert "__$labels__" in metrics[0].query


@pytest.mark.django_db
def test_import_ignores_client_is_pre_true():
    monitor_object, plugin = _plugin_fixture(suffix="ispre")
    user = _superuser("catalog_import_ispre")
    response = _import(
        user,
        {
            "monitor_plugin": plugin.id,
            "monitor_object": monitor_object.id,
            "metrics": [_payload_metric("forced_pre", is_pre=True)],
        },
    )
    payload = json.loads(response.content)
    metric = Metric.objects.get(monitor_plugin=plugin, name="forced_pre")

    assert payload["data"]["created"] == ["forced_pre"]
    assert metric.is_pre is False


@pytest.mark.django_db
def test_import_skips_builtin_metrics_instead_of_updating():
    monitor_object, plugin = _plugin_fixture(suffix="builtin", template_type="builtin", is_pre=True)
    group = MetricGroup.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="CPU",
        is_pre=True,
    )
    builtin = _metric(monitor_object=monitor_object, plugin=plugin, group=group, name="cpu_usage_total", is_pre=True)
    user = _superuser("catalog_import_builtin")
    response = _import(
        user,
        {
            "monitor_plugin": plugin.id,
            "monitor_object": monitor_object.id,
            "on_conflict": "update_custom",
            "metrics": [
                _payload_metric("cpu_usage_total", display_name="Hacked", query="1"),
                _payload_metric("custom_extra", "Custom"),
            ],
        },
    )
    payload = json.loads(response.content)
    builtin.refresh_from_db()

    assert payload["data"]["created"] == ["custom_extra"]
    assert payload["data"]["updated"] == []
    assert payload["data"]["skipped"][0]["name"] == "cpu_usage_total"
    assert payload["data"]["skipped"][0]["code"] == "builtin_readonly"
    assert builtin.display_name == "cpu_usage_total"
    assert builtin.query == "up{__$labels__}"
    assert Metric.objects.get(monitor_plugin=plugin, name="custom_extra").is_pre is False


@pytest.mark.django_db
def test_import_updates_existing_custom_metrics_when_on_conflict_update():
    monitor_object, plugin = _plugin_fixture(suffix="update")
    group = MetricGroup.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="Base",
        is_pre=False,
    )
    existing = _metric(monitor_object=monitor_object, plugin=plugin, group=group, name="app_qps")
    user = _superuser("catalog_import_update")
    response = _import(
        user,
        {
            "monitor_plugin": plugin.id,
            "monitor_object": monitor_object.id,
            "on_conflict": "update_custom",
            "metrics": [_payload_metric("app_qps", display_name="QPS", unit="short", query='app_qps{job="api"}')],
        },
    )
    payload = json.loads(response.content)
    existing.refresh_from_db()

    assert payload["data"]["created"] == []
    assert payload["data"]["updated"] == ["app_qps"]
    assert existing.display_name == "QPS"
    assert existing.unit == "short"
    assert existing.is_pre is False
    assert "__$labels__" in existing.query


@pytest.mark.django_db
def test_import_skips_existing_custom_metrics_when_on_conflict_skip():
    monitor_object, plugin = _plugin_fixture(suffix="skip")
    group = MetricGroup.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="Base",
        is_pre=False,
    )
    existing = _metric(monitor_object=monitor_object, plugin=plugin, group=group, name="app_qps")
    user = _superuser("catalog_import_skip")
    response = _import(
        user,
        {
            "monitor_plugin": plugin.id,
            "monitor_object": monitor_object.id,
            "on_conflict": "skip",
            "metrics": [_payload_metric("app_qps", display_name="Should Stay")],
        },
    )
    payload = json.loads(response.content)
    existing.refresh_from_db()

    assert payload["data"]["updated"] == []
    assert payload["data"]["skipped"][0]["code"] == "exists"
    assert existing.display_name == "app_qps"


@pytest.mark.django_db
def test_import_skips_script_self_monitor_metrics():
    monitor_object, plugin = _plugin_fixture(suffix="script", template_type="script", collect_type="script")
    group = MetricGroup.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="Base",
        is_pre=False,
    )
    health = _metric(
        monitor_object=monitor_object,
        plugin=plugin,
        group=group,
        name="bklite_script_up",
        is_pre=False,
    )
    user = _superuser("catalog_import_script")
    response = _import(
        user,
        {
            "monitor_plugin": plugin.id,
            "monitor_object": monitor_object.id,
            "metrics": [_payload_metric("bklite_script_up", display_name="Hacked Health")],
        },
    )
    payload = json.loads(response.content)
    health.refresh_from_db()

    assert payload["data"]["updated"] == []
    assert payload["data"]["skipped"][0]["code"] == "self_monitor_readonly"
    assert health.display_name == "bklite_script_up"


@pytest.mark.django_db
def test_import_dry_run_does_not_write():
    monitor_object, plugin = _plugin_fixture(suffix="dry")
    user = _superuser("catalog_import_dry")
    response = _import(
        user,
        {
            "monitor_plugin": plugin.id,
            "monitor_object": monitor_object.id,
            "dry_run": True,
            "metrics": [_payload_metric("preview_only", "GPU")],
        },
    )
    payload = json.loads(response.content)

    assert payload["data"]["dry_run"] is True
    assert payload["data"]["created"] == ["preview_only"]
    assert payload["data"]["groups_to_create"] == ["GPU"]
    assert Metric.objects.filter(monitor_plugin=plugin).count() == 0
    assert MetricGroup.objects.filter(monitor_plugin=plugin).count() == 0


@pytest.mark.django_db
def test_import_skips_invalid_rows_and_keeps_valid_ones():
    monitor_object, plugin = _plugin_fixture(suffix="partial")
    user = _superuser("catalog_import_partial")
    response = _import(
        user,
        {
            "monitor_plugin": plugin.id,
            "monitor_object": monitor_object.id,
            "metrics": [
                _payload_metric("good_metric"),
                {"metric_group": "Base", "name": "", "display_name": "Bad", "query": "x", "unit": "none", "data_type": "Number"},
                _payload_metric("good_metric", display_name="Duplicate"),
            ],
        },
    )
    payload = json.loads(response.content)

    assert payload["data"]["created"] == ["good_metric"]
    skipped_codes = {item["code"] for item in payload["data"]["skipped"]}
    assert "invalid" in skipped_codes
    assert "duplicate_in_file" in skipped_codes
    assert Metric.objects.filter(monitor_plugin=plugin).count() == 1


@pytest.mark.django_db
def test_import_rejects_invalid_metrics_shape_without_exception_text():
    monitor_object, plugin = _plugin_fixture(suffix="shape")
    user = _superuser("catalog_import_shape")
    response = _import(
        user,
        {
            "monitor_plugin": plugin.id,
            "monitor_object": monitor_object.id,
            "metrics": {"plugin": "x"},
        },
    )
    response.render()
    payload = json.loads(response.content)
    text = json.dumps(payload, ensure_ascii=False)

    assert response.status_code == 400
    assert METRIC_CATALOG_SHAPE_ERROR in text
    assert "Traceback" not in text
    assert "ValidationAppException" not in text


@pytest.mark.django_db
def test_import_rejects_more_than_200_metrics():
    monitor_object, plugin = _plugin_fixture(suffix="limit")
    user = _superuser("catalog_import_limit")
    response = _import(
        user,
        {
            "monitor_plugin": plugin.id,
            "monitor_object": monitor_object.id,
            "metrics": [_payload_metric(f"m_{index}") for index in range(201)],
        },
    )

    assert response.status_code == 400


@pytest.mark.django_db
def test_export_returns_only_custom_metrics():
    monitor_object, plugin = _plugin_fixture(suffix="export", template_type="builtin", is_pre=True)
    group = MetricGroup.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="CPU",
        is_pre=True,
    )
    _metric(monitor_object=monitor_object, plugin=plugin, group=group, name="cpu_usage_total", is_pre=True)
    _metric(monitor_object=monitor_object, plugin=plugin, group=group, name="custom_extra", is_pre=False)
    user = _superuser("catalog_export_user")
    response = _export(
        user,
        {"monitor_plugin_id": plugin.id, "monitor_object_id": monitor_object.id},
    )
    payload = json.loads(response.content)

    assert response.status_code == 200
    names = [item["name"] for item in payload["data"]["metrics"]]
    assert names == ["custom_extra"]
    assert "is_pre" not in payload["data"]["metrics"][0]


@pytest.mark.django_db
def test_export_requires_monitor_object_id():
    user = _superuser("catalog_export_missing")
    with pytest.raises(ValidationAppException, match="monitor_object_id 不能为空"):
        _export(user, {"monitor_plugin_id": 1})
