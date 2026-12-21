import json
import logging
from types import SimpleNamespace

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.core.logger import SafeLogException
from apps.operation_analysis.services.application_topology import ApplicationTopologyError, ApplicationTopologyService
from apps.operation_analysis.views.scene_widget_view import SceneWidgetViewSet

CENTER_UUID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
HOST_UUID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
MONITOR_ID = "monitor-1"
SECRET = "super-secret-nats-payload"


def _render(response):
    response.render()
    return json.loads(response.rendered_content)


def _topology():
    return {
        "result": True,
        "data": {
            "center": {"id": CENTER_UUID, "name": "系统甲", "model_id": "system", "hop": 0, "category": "application", "app_topo_layer": "system"},
            "nodes": [
                {"id": CENTER_UUID, "name": "系统甲", "model_id": "system", "hop": 0, "category": "application", "app_topo_layer": "system"},
                {"id": HOST_UUID, "name": "host-01", "model_id": "host", "hop": 1, "category": "host", "app_topo_layer": "host"},
            ],
            "links": [{"id": "edge-1", "source": CENTER_UUID, "target": HOST_UUID}],
        },
    }


class _Cmdb:
    def application_resource_topology_by_uuid(self, **kwargs):
        return _topology()

    def get_monitor_ids_by_inst_uuids(self, **kwargs):
        return {
            "result": True,
            "data": {
                "items": [
                    {"inst_uuid": CENTER_UUID, "monitor_id": ""},
                    {"inst_uuid": HOST_UUID, "monitor_id": MONITOR_ID},
                ]
            },
        }


class _Monitor:
    def __init__(self, summaries, process_items=None):
        self.ingest_client = self
        self.summaries = summaries
        self.process_items = process_items or []

    def run(self, name, query_data=None, user_info=None, host_monitor_ids=None):
        if name == "list_host_monitor_processes":
            assert SECRET not in json.dumps(host_monitor_ids)
            return {"result": True, "data": {"items": self.process_items, "secret": SECRET}}
        assert name == "query_latest_active_alerts"
        assert SECRET not in json.dumps(query_data)
        return {"result": True, "data": {"instance_summaries": self.summaries, "secret": SECRET}}


def test_application_topology_overlay_distinguishes_unmonitored_and_quiet(monkeypatch):
    monkeypatch.setattr("apps.operation_analysis.services.application_topology.CMDB", lambda: _Cmdb())
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.Monitor",
        lambda: _Monitor([{"instance_id": MONITOR_ID, "count": 0, "max_level": None}]),
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.build_nats_user_info",
        lambda request: {"user": "alice"},
    )
    result = ApplicationTopologyService.build(SimpleNamespace(), CENTER_UUID, 3)
    by_id = {node["id"]: node for node in result["nodes"]}
    assert by_id[CENTER_UUID]["alert_count"] is None
    assert by_id[CENTER_UUID]["monitor_id"] == ""
    assert by_id[HOST_UUID]["alert_count"] == 0
    assert by_id[HOST_UUID]["monitor_id"] == MONITOR_ID
    assert SECRET not in json.dumps(result)


def test_application_topology_missing_summary_stays_unknown(monkeypatch):
    monkeypatch.setattr("apps.operation_analysis.services.application_topology.CMDB", lambda: _Cmdb())
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.Monitor",
        lambda: _Monitor([]),
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.build_nats_user_info",
        lambda request: {"user": "alice"},
    )
    result = ApplicationTopologyService.build(SimpleNamespace(), CENTER_UUID, 3)
    host = next(node for node in result["nodes"] if node["id"] == HOST_UUID)
    assert host["monitor_id"] == MONITOR_ID
    assert host["alert_count"] is None
    assert host["max_level"] is None


def test_application_topology_view_rejects_bad_depth():
    request = APIRequestFactory().post(
        "/operation_analysis/api/scene_widgets/application_topology/",
        {"inst_uuid": CENTER_UUID, "depth": 6},
        format="json",
    )
    force_authenticate(request, user=SimpleNamespace(is_authenticated=True, is_superuser=True, username="alice"))
    response = SceneWidgetViewSet.as_view({"post": "application_topology"})(request)
    assert response.status_code == 400


def test_application_topology_view_maps_unsupported_model(monkeypatch):
    def fail(request, inst_uuid, depth):
        raise ApplicationTopologyError("unsupported_model")

    monkeypatch.setattr(ApplicationTopologyService, "build", staticmethod(fail))
    request = APIRequestFactory().post(
        "/operation_analysis/api/scene_widgets/application_topology/",
        {"inst_uuid": CENTER_UUID},
        format="json",
    )
    force_authenticate(request, user=SimpleNamespace(is_authenticated=True, is_superuser=True, username="alice"))
    response = SceneWidgetViewSet.as_view({"post": "application_topology"})(request)
    body = _render(response)
    assert response.status_code == 400
    assert body["result"] is False
    assert "应用拓扑仅支持" in body["message"]


def test_application_topology_blank_count_stays_unknown(monkeypatch):
    monkeypatch.setattr("apps.operation_analysis.services.application_topology.CMDB", lambda: _Cmdb())
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.Monitor",
        lambda: _Monitor([{"instance_id": MONITOR_ID, "count": "", "max_level": "critical", "secret": SECRET}]),
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.build_nats_user_info",
        lambda request: {"user": "alice"},
    )
    result = ApplicationTopologyService.build(SimpleNamespace(), CENTER_UUID, 3)
    host = next(node for node in result["nodes"] if node["id"] == HOST_UUID)
    assert host["alert_count"] is None
    assert host["max_level"] is None
    assert SECRET not in json.dumps(result)


def test_application_topology_source_failure_logs_once_without_payload(monkeypatch, caplog):
    original = RuntimeError(f"nats unavailable {SECRET}")

    class BoomCmdb:
        def application_resource_topology_by_uuid(self, **kwargs):
            raise original

    monkeypatch.setattr("apps.operation_analysis.services.application_topology.CMDB", lambda: BoomCmdb())
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.build_nats_user_info",
        lambda request: {"user": "alice", "token": SECRET},
    )

    with caplog.at_level(logging.ERROR, logger="operation_analysis"):
        with pytest.raises(ApplicationTopologyError) as exc_info:
            ApplicationTopologyService.build(SimpleNamespace(), CENTER_UUID, 3)

    assert exc_info.value.code == "source_failure"
    assert SECRET not in str(exc_info.value)
    error_records = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert len(error_records) == 1
    record = error_records[0]
    assert record.msg == "event=application_topology_source_failed failed_stage=%s error_type=%s inst_uuid=%s"
    assert record.args == ("topology", "RuntimeError", CENTER_UUID)
    assert record.exc_info[0] is SafeLogException
    assert str(record.exc_info[1]) == "RuntimeError"
    assert record.exc_info[2] is original.__traceback__
    rendered = record.getMessage()
    rendered = f"{rendered}\n{logging.Formatter().formatException(record.exc_info)}"
    assert SECRET not in rendered
    assert SECRET not in caplog.text


def test_application_topology_alert_failure_still_returns_graph(monkeypatch, caplog):
    class FalseMonitor(_Monitor):
        def run(self, name, query_data=None, user_info=None, host_monitor_ids=None):
            if name == "list_host_monitor_processes":
                return {"result": True, "data": {"items": []}}
            assert name == "query_latest_active_alerts"
            return {"result": False, "message": SECRET, "data": {"secret": SECRET}}

    monkeypatch.setattr("apps.operation_analysis.services.application_topology.CMDB", lambda: _Cmdb())
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.Monitor",
        lambda: FalseMonitor([]),
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.build_nats_user_info",
        lambda request: {"user": "alice", "token": SECRET},
    )

    with caplog.at_level(logging.ERROR, logger="operation_analysis"):
        result = ApplicationTopologyService.build(SimpleNamespace(), CENTER_UUID, 3)

    by_id = {node["id"]: node for node in result["nodes"]}
    assert result["links"][0]["id"] == "edge-1"
    assert by_id[CENTER_UUID]["name"] == "系统甲"
    assert by_id[HOST_UUID]["monitor_id"] == MONITOR_ID
    assert by_id[HOST_UUID]["alert_count"] is None
    assert by_id[HOST_UUID]["max_level"] is None
    error_records = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert len(error_records) == 1
    record = error_records[0]
    assert record.msg == "event=application_topology_source_failed failed_stage=%s error_type=%s inst_uuid=%s"
    assert record.args == ("active_alerts", "NatsResultFalse", CENTER_UUID)
    assert record.exc_info in (None, (None, None, None))
    assert SECRET not in record.getMessage()
    assert SECRET not in caplog.text
    assert SECRET not in json.dumps(result)


def test_application_topology_alert_exception_still_returns_graph(monkeypatch, caplog):
    original = RuntimeError(f"monitor down {SECRET}")

    class BoomMonitor(_Monitor):
        def run(self, name, query_data=None, user_info=None, host_monitor_ids=None):
            if name == "list_host_monitor_processes":
                return {"result": True, "data": {"items": []}}
            raise original

    monkeypatch.setattr("apps.operation_analysis.services.application_topology.CMDB", lambda: _Cmdb())
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.Monitor",
        lambda: BoomMonitor([]),
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.build_nats_user_info",
        lambda request: {"user": "alice", "token": SECRET},
    )

    with caplog.at_level(logging.ERROR, logger="operation_analysis"):
        result = ApplicationTopologyService.build(SimpleNamespace(), CENTER_UUID, 3)

    host = next(node for node in result["nodes"] if node["id"] == HOST_UUID)
    assert host["name"] == "host-01"
    assert host["monitor_id"] == MONITOR_ID
    assert host["alert_count"] is None
    error_records = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert len(error_records) == 1
    record = error_records[0]
    assert record.msg == "event=application_topology_source_failed failed_stage=%s error_type=%s inst_uuid=%s"
    assert record.args == ("active_alerts", "RuntimeError", CENTER_UUID)
    assert record.exc_info[0] is SafeLogException
    assert str(record.exc_info[1]) == "RuntimeError"
    assert record.exc_info[2] is original.__traceback__
    rendered = f"{record.getMessage()}\n{logging.Formatter().formatException(record.exc_info)}"
    assert SECRET not in rendered
    assert SECRET not in caplog.text
    assert SECRET not in json.dumps(result)


def test_application_topology_monitor_id_failure_still_returns_graph(monkeypatch, caplog):
    class FalseCmdb(_Cmdb):
        def get_monitor_ids_by_inst_uuids(self, **kwargs):
            return {"result": False, "message": SECRET}

    monkeypatch.setattr("apps.operation_analysis.services.application_topology.CMDB", lambda: FalseCmdb())
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.Monitor",
        lambda: _Monitor([{"instance_id": MONITOR_ID, "count": 3, "max_level": "critical"}]),
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.build_nats_user_info",
        lambda request: {"user": "alice", "token": SECRET},
    )

    with caplog.at_level(logging.ERROR, logger="operation_analysis"):
        result = ApplicationTopologyService.build(SimpleNamespace(), CENTER_UUID, 3)

    assert [node["name"] for node in result["nodes"]] == ["系统甲", "host-01"]
    assert all(node["alert_count"] is None and node["monitor_id"] == "" for node in result["nodes"])
    error_records = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert len(error_records) == 1
    record = error_records[0]
    assert record.args == ("monitor_ids", "NatsResultFalse", CENTER_UUID)
    assert SECRET not in record.getMessage()
    assert SECRET not in caplog.text


SECOND_UUID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
SECOND_MONITOR = "monitor-2"


def _topology_with_second():
    payload = _topology()
    payload["data"]["nodes"].append(
        {
            "id": SECOND_UUID,
            "name": "host-02",
            "model_id": "host",
            "hop": 1,
            "category": "host",
            "app_topo_layer": "host",
        }
    )
    return payload


def test_application_topology_later_monitor_id_chunk_still_overlays(monkeypatch, caplog):
    monkeypatch.setattr("apps.operation_analysis.services.application_topology._MONITOR_ID_CHUNK", 1)

    class ChunkCmdb(_Cmdb):
        def application_resource_topology_by_uuid(self, **kwargs):
            return _topology_with_second()

        def get_monitor_ids_by_inst_uuids(self, **kwargs):
            requested = [str(item) for item in kwargs.get("inst_uuids") or []]
            if requested == [HOST_UUID]:
                return {"result": False, "message": SECRET}
            mapping = {CENTER_UUID: "", SECOND_UUID: SECOND_MONITOR}
            return {
                "result": True,
                "data": {"items": [{"inst_uuid": item, "monitor_id": mapping[item]} for item in requested if item in mapping]},
            }

    monkeypatch.setattr("apps.operation_analysis.services.application_topology.CMDB", lambda: ChunkCmdb())
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.Monitor",
        lambda: _Monitor([{"instance_id": SECOND_MONITOR, "count": 4, "max_level": "warning"}]),
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.build_nats_user_info",
        lambda request: {"user": "alice", "token": SECRET},
    )

    with caplog.at_level(logging.ERROR, logger="operation_analysis"):
        result = ApplicationTopologyService.build(SimpleNamespace(), CENTER_UUID, 3)

    by_id = {node["id"]: node for node in result["nodes"]}
    assert set(by_id) == {CENTER_UUID, HOST_UUID, SECOND_UUID}
    assert by_id[HOST_UUID]["monitor_id"] == ""
    assert by_id[HOST_UUID]["alert_count"] is None
    assert by_id[SECOND_UUID]["monitor_id"] == SECOND_MONITOR
    assert by_id[SECOND_UUID]["alert_count"] == 4
    assert by_id[SECOND_UUID]["max_level"] == "warning"
    error_records = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert len(error_records) == 1
    assert error_records[0].args == ("monitor_ids", "NatsResultFalse", CENTER_UUID)
    assert SECRET not in json.dumps(result)


def test_application_topology_later_alert_chunk_still_overlays(monkeypatch, caplog):
    monkeypatch.setattr("apps.operation_analysis.services.application_topology._MONITOR_ID_CHUNK", 1)

    class ChunkCmdb(_Cmdb):
        def application_resource_topology_by_uuid(self, **kwargs):
            return _topology_with_second()

        def get_monitor_ids_by_inst_uuids(self, **kwargs):
            requested = [str(item) for item in kwargs.get("inst_uuids") or []]
            mapping = {CENTER_UUID: "", HOST_UUID: MONITOR_ID, SECOND_UUID: SECOND_MONITOR}
            return {
                "result": True,
                "data": {"items": [{"inst_uuid": item, "monitor_id": mapping[item]} for item in requested if item in mapping]},
            }

    class ChunkMonitor(_Monitor):
        def run(self, name, query_data=None, user_info=None, host_monitor_ids=None):
            if name == "list_host_monitor_processes":
                return {"result": True, "data": {"items": []}}
            assert name == "query_latest_active_alerts"
            assert SECRET not in json.dumps(query_data)
            if query_data["instance_ids"] == [MONITOR_ID]:
                return {"result": False, "message": SECRET, "data": {"secret": SECRET}}
            assert query_data["instance_ids"] == [SECOND_MONITOR]
            return {
                "result": True,
                "data": {"instance_summaries": [{"instance_id": SECOND_MONITOR, "count": 2, "max_level": "critical"}]},
            }

    monkeypatch.setattr("apps.operation_analysis.services.application_topology.CMDB", lambda: ChunkCmdb())
    monkeypatch.setattr("apps.operation_analysis.services.application_topology.Monitor", lambda: ChunkMonitor([]))
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.build_nats_user_info",
        lambda request: {"user": "alice", "token": SECRET},
    )

    with caplog.at_level(logging.ERROR, logger="operation_analysis"):
        result = ApplicationTopologyService.build(SimpleNamespace(), CENTER_UUID, 3)

    by_id = {node["id"]: node for node in result["nodes"]}
    assert by_id[HOST_UUID]["monitor_id"] == MONITOR_ID
    assert by_id[HOST_UUID]["alert_count"] is None
    assert by_id[SECOND_UUID]["monitor_id"] == SECOND_MONITOR
    assert by_id[SECOND_UUID]["alert_count"] == 2
    assert by_id[SECOND_UUID]["max_level"] == "critical"
    error_records = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert len(error_records) == 1
    assert error_records[0].args == ("active_alerts", "NatsResultFalse", CENTER_UUID)
    assert SECRET not in json.dumps(result)


def test_application_topology_host_processes_follow_monitor_id(monkeypatch):
    class ProcessCmdb(_Cmdb):
        def application_resource_topology_by_uuid(self, **kwargs):
            return _topology_with_second()

        def get_monitor_ids_by_inst_uuids(self, **kwargs):
            return {
                "result": True,
                "data": {
                    "items": [
                        {"inst_uuid": CENTER_UUID, "monitor_id": ""},
                        {"inst_uuid": HOST_UUID, "monitor_id": MONITOR_ID},
                        {"inst_uuid": SECOND_UUID, "monitor_id": ""},
                    ]
                },
            }

    monkeypatch.setattr("apps.operation_analysis.services.application_topology.CMDB", lambda: ProcessCmdb())
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.Monitor",
        lambda: _Monitor(
            [
                {"instance_id": MONITOR_ID, "count": 0, "max_level": None},
                {"instance_id": "proc-java", "count": 2, "max_level": "critical"},
                {"instance_id": "proc-nginx", "count": 0, "max_level": None},
            ],
            process_items=[
                {
                    "monitor_id": MONITOR_ID,
                    "overflow": 1,
                    "processes": [
                        {"id": "proc-java", "name": "java"},
                        {"id": "proc-nginx", "name": "nginx"},
                    ],
                }
            ],
        ),
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.build_nats_user_info",
        lambda request: {"user": "alice"},
    )

    result = ApplicationTopologyService.build(SimpleNamespace(), CENTER_UUID, 3)
    by_id = {node["id"]: node for node in result["nodes"]}

    assert "processes" not in by_id[CENTER_UUID]
    assert by_id[SECOND_UUID]["processes"] == []
    assert by_id[SECOND_UUID]["process_overflow"] == 0
    java, nginx = by_id[HOST_UUID]["processes"]
    assert java == {"id": "proc-java", "name": "java", "alert_count": 2, "max_level": "critical"}
    assert nginx == {"id": "proc-nginx", "name": "nginx", "alert_count": 0, "max_level": None}
    assert by_id[HOST_UUID]["process_overflow"] == 1
    assert by_id[HOST_UUID]["alert_count"] == 0


def test_application_topology_process_list_failure_keeps_graph(monkeypatch, caplog):
    class ProcessDown(_Monitor):
        def run(self, name, query_data=None, user_info=None, host_monitor_ids=None):
            if name == "list_host_monitor_processes":
                raise RuntimeError(f"process down {SECRET}")
            return super().run(name, query_data=query_data, user_info=user_info, host_monitor_ids=host_monitor_ids)

    monkeypatch.setattr("apps.operation_analysis.services.application_topology.CMDB", lambda: _Cmdb())
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.Monitor",
        lambda: ProcessDown([{"instance_id": MONITOR_ID, "count": 1, "max_level": "warning"}]),
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.application_topology.build_nats_user_info",
        lambda request: {"user": "alice", "token": SECRET},
    )

    with caplog.at_level(logging.ERROR, logger="operation_analysis"):
        result = ApplicationTopologyService.build(SimpleNamespace(), CENTER_UUID, 3)

    host = next(node for node in result["nodes"] if node["id"] == HOST_UUID)
    assert result["links"][0]["id"] == "edge-1"
    assert host["monitor_id"] == MONITOR_ID
    assert host["alert_count"] == 1
    assert host["processes"] == []
    assert host["process_overflow"] == 0
    error_records = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert len(error_records) == 1
    assert error_records[0].args == ("host_processes", "RuntimeError", CENTER_UUID)
    assert SECRET not in json.dumps(result)
    assert SECRET not in caplog.text
