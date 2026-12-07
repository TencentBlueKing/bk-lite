import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from apps.core.utils.time_util import format_rfc3339_utc
from apps.log.constants.victoriametrics import VictoriaLogsConstants
from apps.log.models import CollectConfig, CollectInstance, CollectInstanceOrganization, CollectType
from apps.log.services.syslog_source_device import quote_logsql_value
from apps.log.views.collect_config import CollectInstanceViewSet

LOG_BODY = "LOG_BODY_SENTINEL_do_not_return"
CONFIG_BODY = "CONFIG_BODY_SENTINEL_do_not_return"
ENV_BODY = "ENV_CONFIG_SENTINEL_do_not_return"
FAILURE_LOG = "event=collect_instance_last_log_failed instance_id=%s failed_stage=%s error_type=%s"


def make_request(data):
    return SimpleNamespace(
        user=SimpleNamespace(username="alice", domain="default", is_superuser=False),
        data=data,
        COOKIES={"current_team": "1", "include_children": "0"},
    )


def allow(monkeypatch, instance, permissions):
    monkeypatch.setattr(
        "apps.log.views.collect_config.get_permissions_rules",
        lambda *args, **kwargs: {
            "data": {
                str(instance.collect_type_id): {
                    "instance": [{"id": instance.id, "permission": permissions}],
                }
            },
            "team": [1],
        },
    )


def create_instance(type_name, collector, instance_id="inst-1", **fields):
    collect_type = CollectType.objects.create(name=type_name, collector=collector, icon=type_name)
    instance = CollectInstance.objects.create(
        id=instance_id,
        name=instance_id,
        collect_type=collect_type,
        node_id=fields.pop("node_id", "node-1"),
        **fields,
    )
    CollectInstanceOrganization.objects.create(collect_instance=instance, organization=1)
    return instance


def payload(response):
    body = json.loads(response.content)
    return body["data"] if "data" in body else body


def response_text(response):
    return response.content.decode()


@pytest.mark.django_db
def test_publish_time_uses_node_config_not_log_config(monkeypatch):
    instance = create_instance("file", "Vector")
    allow(monkeypatch, instance, ["View"])
    log_config = CollectConfig.objects.create(id="cfg-log", collect_instance=instance, file_type="toml", is_child=True)
    log_later = datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc)
    node_time = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)
    CollectConfig.objects.filter(id=log_config.id).update(updated_at=log_later)
    node = Mock()
    node.get_config_updated_at_by_ids.return_value = [
        {"id": "cfg-log", "updated_at": format_rfc3339_utc(node_time), "content": CONFIG_BODY, "env_config": {"token": ENV_BODY}}
    ]
    node.get_collector_process_fact.return_value = {
        "node_exists": True,
        "collector_found": True,
        "status": 0,
        "report_stale": False,
    }
    monkeypatch.setattr("apps.log.services.collect_instance_status.NodeMgmt", lambda: node)
    query = Mock(return_value=[{"ingested_at": "2026-12-06T01:02:03.000Z", "_msg": LOG_BODY}])
    monkeypatch.setattr("apps.log.services.collect_instance_status._query_rows", query)

    response = CollectInstanceViewSet().collect_status(make_request({"instance_id": instance.id, "query": LOG_BODY}))

    assert response.status_code == 200
    body = payload(response)
    assert body["config_publish"] == {"state": "published", "published_at": format_rfc3339_utc(node_time)}
    assert format_rfc3339_utc(log_later) != body["config_publish"]["published_at"]
    assert CONFIG_BODY not in response_text(response)
    assert ENV_BODY not in response_text(response)
    assert LOG_BODY not in response_text(response)
    node.get_config_updated_at_by_ids.assert_called_once_with(["cfg-log"])
    sent_query, start, end = query.call_args.args
    assert sent_query == f"instance_id:{quote_logsql_value(instance.id)} | stats max(_time) as ingested_at"
    assert LOG_BODY not in sent_query
    span = datetime.fromisoformat(end.replace("Z", "+00:00")) - datetime.fromisoformat(start.replace("Z", "+00:00"))
    assert span == timedelta(minutes=VictoriaLogsConstants.QUERY_MAX_WINDOW_MINUTES)


@pytest.mark.django_db
def test_missing_node_config_is_unpublished(monkeypatch):
    instance = create_instance("file", "Vector", instance_id="inst-empty")
    allow(monkeypatch, instance, ["View"])
    CollectConfig.objects.create(id="only-on-log", collect_instance=instance, file_type="toml", is_child=False)
    node = Mock()
    node.get_config_updated_at_by_ids.return_value = []
    node.get_collector_process_fact.return_value = {
        "node_exists": True,
        "collector_found": False,
        "status": None,
        "report_stale": False,
    }
    monkeypatch.setattr("apps.log.services.collect_instance_status.NodeMgmt", lambda: node)
    monkeypatch.setattr("apps.log.services.collect_instance_status._query_rows", Mock(return_value=[]))

    response = CollectInstanceViewSet().collect_status(make_request({"instance_id": instance.id}))

    assert response.status_code == 200
    body = payload(response)
    assert body["config_publish"] == {"state": "unpublished", "published_at": None}
    assert body["collector_process"]["state"] == "unknown"
    assert body["last_log"] == {"state": "empty", "ingested_at": None}


@pytest.mark.django_db
def test_publish_time_uses_latest_node_config(monkeypatch):
    instance = create_instance("docker", "Vector", instance_id="inst-multi")
    allow(monkeypatch, instance, ["View"])
    CollectConfig.objects.create(id="cfg-early", collect_instance=instance, file_type="toml", is_child=True)
    CollectConfig.objects.create(id="cfg-late", collect_instance=instance, file_type="yaml", is_child=False)
    early = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    late = datetime(2026, 12, 2, 4, 5, tzinfo=timezone.utc)
    node = Mock()
    node.get_config_updated_at_by_ids.return_value = [
        {"id": "cfg-early", "updated_at": format_rfc3339_utc(early)},
        {"id": "cfg-late", "updated_at": format_rfc3339_utc(late)},
    ]
    node.get_collector_process_fact.return_value = {
        "node_exists": False,
        "collector_found": False,
        "status": None,
        "report_stale": False,
    }
    monkeypatch.setattr("apps.log.services.collect_instance_status.NodeMgmt", lambda: node)
    monkeypatch.setattr("apps.log.services.collect_instance_status._query_rows", Mock(return_value=[]))

    body = payload(CollectInstanceViewSet().collect_status(make_request({"instance_id": instance.id})))

    assert body["config_publish"] == {"state": "published", "published_at": format_rfc3339_utc(late)}
    called_ids = node.get_config_updated_at_by_ids.call_args.args[0]
    assert set(called_ids) == {"cfg-early", "cfg-late"}


@pytest.mark.django_db
def test_removed_node_does_not_read_process_and_returns_saved_name(monkeypatch):
    instance = create_instance(
        "file",
        "Vector",
        instance_id="inst-removed",
        collector_node_removed=True,
        removed_collector_node_name="edge-a",
    )
    allow(monkeypatch, instance, ["View"])
    CollectConfig.objects.create(id="cfg-kept", collect_instance=instance, file_type="toml", is_child=True)
    published = datetime(2026, 10, 10, 10, 10, tzinfo=timezone.utc)
    node = Mock()
    node.get_config_updated_at_by_ids.return_value = [{"id": "cfg-kept", "updated_at": format_rfc3339_utc(published)}]
    monkeypatch.setattr("apps.log.services.collect_instance_status.NodeMgmt", lambda: node)
    monkeypatch.setattr("apps.log.services.collect_instance_status._query_rows", Mock(return_value=[]))

    body = payload(CollectInstanceViewSet().collect_status(make_request({"instance_id": instance.id})))

    assert body["config_publish"] == {"state": "published", "published_at": format_rfc3339_utc(published)}
    assert body["collector_process"] == {
        "state": "node_removed",
        "status": None,
        "report_stale": False,
        "removed_node_name": "edge-a",
    }
    node.get_collector_process_fact.assert_not_called()


@pytest.mark.django_db
def test_kubernetes_publish_and_process_do_not_apply_but_last_log_is_queried(monkeypatch):
    instance = create_instance("kubernetes", "Vector", instance_id="inst-k8s", node_id="node-k8s")
    allow(monkeypatch, instance, ["View"])
    CollectConfig.objects.create(id="cfg-k8s", collect_instance=instance, file_type="yaml", is_child=False)
    node = Mock()
    monkeypatch.setattr("apps.log.services.collect_instance_status.NodeMgmt", lambda: node)
    query = Mock(return_value=[{"ingested_at": "2026-12-05T00:00:00.000Z", "_msg": LOG_BODY}])
    monkeypatch.setattr("apps.log.services.collect_instance_status._query_rows", query)

    body = payload(CollectInstanceViewSet().collect_status(make_request({"instance_id": instance.id})))

    assert body["config_publish"] == {"state": "not_applicable", "published_at": None}
    assert body["collector_process"] == {
        "state": "not_applicable",
        "status": None,
        "report_stale": False,
        "removed_node_name": "",
    }
    assert body["last_log"] == {"state": "found", "ingested_at": "2026-12-05T00:00:00.000Z"}
    assert LOG_BODY not in json.dumps(body)
    node.get_config_updated_at_by_ids.assert_not_called()
    node.get_collector_process_fact.assert_not_called()
    query.assert_called_once()


@pytest.mark.django_db
def test_queryable_type_reports_found_empty_and_unavailable(monkeypatch, caplog):
    instance = create_instance("nginx", "Filebeat", instance_id='ngx"1')
    allow(monkeypatch, instance, ["View"])
    node = Mock()
    node.get_config_updated_at_by_ids.return_value = []
    node.get_collector_process_fact.return_value = {
        "node_exists": True,
        "collector_found": True,
        "status": 3,
        "report_stale": True,
    }
    monkeypatch.setattr("apps.log.services.collect_instance_status.NodeMgmt", lambda: node)
    query = Mock(return_value=[{"ingested_at": "2026-12-04T12:00:00.000Z", "_msg": LOG_BODY}])
    monkeypatch.setattr("apps.log.services.collect_instance_status._query_rows", query)

    found = payload(CollectInstanceViewSet().collect_status(make_request({"instance_id": instance.id})))
    assert found["collector_process"] == {
        "state": "reported",
        "status": 3,
        "report_stale": True,
        "removed_node_name": "",
    }
    assert found["last_log"] == {"state": "found", "ingested_at": "2026-12-04T12:00:00.000Z"}
    assert query.call_args.args[0] == f"instance_id:{quote_logsql_value(instance.id)} | stats max(_time) as ingested_at"

    query.return_value = []
    empty = payload(CollectInstanceViewSet().collect_status(make_request({"instance_id": instance.id})))
    assert empty["last_log"] == {"state": "empty", "ingested_at": None}

    query.side_effect = RuntimeError(LOG_BODY)
    caplog.set_level(logging.ERROR, logger="log")
    failed = CollectInstanceViewSet().collect_status(make_request({"instance_id": instance.id}))
    assert failed.status_code == 200
    assert payload(failed)["last_log"] == {"state": "unavailable", "ingested_at": None}
    records = [record for record in caplog.records if record.name == "log" and record.msg == FAILURE_LOG]
    assert len(records) == 1
    record = records[0]
    assert record.levelno == logging.ERROR
    assert record.args == (instance.id, "query", "RuntimeError")
    formatted = logging.Formatter().format(record)
    assert record.getMessage() == (f"event=collect_instance_last_log_failed instance_id={instance.id} failed_stage=query error_type=RuntimeError")
    assert LOG_BODY not in record.getMessage()
    assert LOG_BODY not in formatted
    assert LOG_BODY not in caplog.text
    assert formatted.count("Traceback (most recent call last)") == 1


@pytest.mark.django_db
def test_syslog_and_snmp_trap_do_not_query_logs(monkeypatch):
    syslog = create_instance("syslog", "Vector", instance_id="inst-syslog")
    trap = create_instance("snmp_trap", "Snmptrapd", instance_id="inst-trap")
    allow(monkeypatch, syslog, ["View"])
    node = Mock()
    node.get_config_updated_at_by_ids.return_value = []
    node.get_collector_process_fact.return_value = {
        "node_exists": True,
        "collector_found": True,
        "status": 0,
        "report_stale": False,
    }
    monkeypatch.setattr("apps.log.services.collect_instance_status.NodeMgmt", lambda: node)
    query = Mock(return_value=[{"ingested_at": "2026-12-04T12:00:00.000Z"}])
    monkeypatch.setattr("apps.log.services.collect_instance_status._query_rows", query)

    syslog_body = payload(CollectInstanceViewSet().collect_status(make_request({"instance_id": syslog.id})))
    allow(monkeypatch, trap, ["View"])
    trap_body = payload(CollectInstanceViewSet().collect_status(make_request({"instance_id": trap.id})))

    assert syslog_body["last_log"] == {"state": "unsupported", "ingested_at": None}
    assert trap_body["last_log"] == {"state": "unsupported", "ingested_at": None}
    query.assert_not_called()


@pytest.mark.django_db
def test_collect_status_requires_view_permission(monkeypatch):
    instance = create_instance("file", "Vector", instance_id="inst-denied")
    allow(monkeypatch, instance, ["Operate"])
    node = Mock()
    monkeypatch.setattr("apps.log.services.collect_instance_status.NodeMgmt", lambda: node)
    query = Mock()
    monkeypatch.setattr("apps.log.services.collect_instance_status._query_rows", query)

    response = CollectInstanceViewSet().collect_status(make_request({"instance_id": instance.id}))

    assert response.status_code == 403
    node.get_config_updated_at_by_ids.assert_not_called()
    node.get_collector_process_fact.assert_not_called()
    query.assert_not_called()


@pytest.mark.django_db
def test_missing_instance_uses_existing_absence_response():
    response = CollectInstanceViewSet().collect_status(make_request({"instance_id": "missing-instance"}))

    assert response.status_code == 400
    assert json.loads(response.content)["message"] == "collect instance does not exist"


@pytest.mark.django_db
def test_instance_search_does_not_add_last_log_fields(monkeypatch):
    instance = create_instance("file", "Vector", instance_id="inst-list")
    monkeypatch.setattr(
        "apps.log.views.collect_config.get_permission_rules",
        lambda *args, **kwargs: {"team": [1], "instance": []},
    )
    monkeypatch.setattr(
        "apps.log.services.collect_type.NodeMgmt",
        lambda: SimpleNamespace(get_node_names_by_ids=lambda ids: []),
    )
    query = Mock()
    monkeypatch.setattr("apps.log.services.collect_instance_status._query_rows", query)

    response = CollectInstanceViewSet().search(make_request({"collect_type_id": instance.collect_type_id, "page": 1, "page_size": 10}))

    assert response.status_code == 200
    item = payload(response)["items"][0]
    assert item["id"] == instance.id
    assert "last_log" not in item
    assert "ingested_at" not in item
    assert "config_publish" not in item
    assert "collector_process" not in item
    query.assert_not_called()
