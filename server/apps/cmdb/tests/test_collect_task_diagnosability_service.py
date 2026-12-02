import logging

import pytest

from apps.cmdb.constants.constants import CollectPluginTypes, CollectRunStatusType
from apps.cmdb.models.collect_model import CollectModels
from apps.cmdb.tasks import celery_tasks as collect_tasks

pytestmark = pytest.mark.integration


def _create_protocol_task(name: str) -> CollectModels:
    return CollectModels.objects.create(
        name=name,
        task_type=CollectPluginTypes.PROTOCOL,
        model_id="mysql",
        driver_type="protocol",
        cycle_value_type="cycle",
        team=[1],
        instances=[{"_id": "instance-1", "model_id": "mysql", "inst_name": "db-1"}],
    )


@pytest.mark.django_db
def test_collect_execution_failure_has_owned_error_and_correlated_terminal_summary(monkeypatch, caplog):
    task = _create_protocol_task("diagnosability-execution-failure")

    class FailingProtocolCollect:
        def __init__(self, task):
            self.task = task

        def main(self):
            raise RuntimeError("collector unavailable")

    monkeypatch.setattr(collect_tasks, "ProtocolCollect", FailingProtocolCollect)
    caplog.set_level(logging.INFO, logger="cmdb")

    collect_tasks.sync_collect_task(task.id, execution_id="execution-log-1")

    task.refresh_from_db()
    assert task.exec_status == CollectRunStatusType.ERROR
    assert "collector unavailable" in task.collect_digest["message"]

    owned_errors = [record for record in caplog.records if "event=collect_task_stage_failed" in record.getMessage()]
    assert len(owned_errors) == 1
    assert owned_errors[0].levelno == logging.ERROR
    assert owned_errors[0].exc_info is not None
    assert owned_errors[0].exc_info[0] is RuntimeError
    assert f"task_id={task.id}" in owned_errors[0].getMessage()
    assert "execution_id=execution-log-1" in owned_errors[0].getMessage()
    assert "failed_stage=collection" in owned_errors[0].getMessage()
    assert "error_type=RuntimeError" in owned_errors[0].getMessage()

    summaries = [record for record in caplog.records if "event=collect_task_execution_finished" in record.getMessage()]
    assert len(summaries) == 1
    assert summaries[0].levelno == logging.WARNING
    assert f"task_id={task.id}" in summaries[0].getMessage()
    assert "execution_id=execution-log-1" in summaries[0].getMessage()
    assert "status=ERROR" in summaries[0].getMessage()
    assert "failed_stage=collection" in summaries[0].getMessage()


@pytest.mark.django_db
def test_collect_result_persistence_failure_identifies_stage_and_preserves_error_state(monkeypatch, caplog):
    task = _create_protocol_task("diagnosability-persistence-failure")

    class MalformedProtocolCollect:
        def __init__(self, task):
            self.task = task

        def main(self):
            return {}, {
                "add": [],
                "update": [],
                "delete": [],
                "association": [],
                "__raw_data__": [None],
            }

    monkeypatch.setattr(collect_tasks, "ProtocolCollect", MalformedProtocolCollect)
    caplog.set_level(logging.INFO, logger="cmdb")

    collect_tasks.sync_collect_task(task.id, execution_id="execution-log-2")

    task.refresh_from_db()
    assert task.exec_status == CollectRunStatusType.ERROR
    assert "采集结果写入失败" in task.collect_digest["message"]

    owned_errors = [record for record in caplog.records if "event=collect_task_stage_failed" in record.getMessage()]
    assert len(owned_errors) == 1
    assert owned_errors[0].levelno == logging.ERROR
    assert owned_errors[0].exc_info is not None
    assert owned_errors[0].exc_info[0] is AttributeError
    assert f"task_id={task.id}" in owned_errors[0].getMessage()
    assert "execution_id=execution-log-2" in owned_errors[0].getMessage()
    assert "failed_stage=result_persistence" in owned_errors[0].getMessage()
    assert "error_type=AttributeError" in owned_errors[0].getMessage()

    summaries = [record for record in caplog.records if "event=collect_task_execution_finished" in record.getMessage()]
    assert len(summaries) == 1
    assert summaries[0].levelno == logging.WARNING
    assert "status=ERROR" in summaries[0].getMessage()
    assert "failed_stage=result_persistence" in summaries[0].getMessage()
    assert "result_persisted=True" in summaries[0].getMessage()


@pytest.mark.django_db
def test_empty_raw_collect_logs_decision_and_keeps_error_contract(monkeypatch, caplog):
    task = _create_protocol_task("diagnosability-empty-raw")

    class EmptyProtocolCollect:
        def __init__(self, task):
            self.task = task

        def main(self):
            return {"password": "sentinel-secret-9f3a"}, {
                "add": [],
                "update": [],
                "delete": [],
                "association": [],
                "__raw_data__": [],
            }

    monkeypatch.setattr(collect_tasks, "ProtocolCollect", EmptyProtocolCollect)
    caplog.set_level(logging.INFO, logger="cmdb")

    collect_tasks.sync_collect_task(task.id, execution_id="execution-log-empty")

    task.refresh_from_db()
    assert task.exec_status == CollectRunStatusType.ERROR
    assert task.collect_digest["decision"] == "empty_raw"
    assert task.collect_digest["message"] == "未发现任何有效数据，请检查采集目标连通性、凭据与采集范围配置"
    assert task.collect_data["password"] == "sentinel-secret-9f3a"

    summaries = [record for record in caplog.records if "event=collect_task_execution_finished" in record.getMessage()]
    assert len(summaries) == 1
    assert summaries[0].levelno == logging.WARNING
    assert summaries[0].msg == (
        "event=collect_task_execution_finished task_id=%s execution_id=%s "
        "status=%s failed_stage=%s result_persisted=%s duration_ms=%.2f "
        "decision=%s raw_host=%s raw_process=%s collect_success=%s collect_failed=%s"
    )
    rendered = summaries[0].getMessage()
    assert f"task_id={task.id}" in rendered
    assert "execution_id=execution-log-empty" in rendered
    assert "status=ERROR" in rendered
    assert "failed_stage=-" in rendered
    assert "decision=empty_raw" in rendered
    assert "raw_host=0" in rendered
    assert "raw_process=0" in rendered
    assert "sentinel-secret-9f3a" not in rendered
    assert "sentinel-secret-9f3a" not in str(summaries[0].args)
    assert "sentinel-secret-9f3a" not in caplog.text


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("summary", "message", "decision"),
    [
        (
            {"outcome": "no_targets", "scan_method": "icmp", "target_count": 0, "alive_count": 0, "probe_error_count": 0},
            collect_tasks._IP_SCAN_NO_TARGETS_ICMP,
            "ip_scan_no_targets",
        ),
        (
            {"outcome": "no_targets", "scan_method": "tcp", "target_count": 0, "alive_count": 0, "probe_error_count": 0},
            collect_tasks._IP_SCAN_NO_TARGETS_TCP,
            "ip_scan_no_targets",
        ),
        (
            {"outcome": "no_reply", "scan_method": "icmp", "target_count": 2, "alive_count": 0, "probe_error_count": 0},
            collect_tasks._IP_SCAN_NO_REPLY_ICMP,
            "ip_scan_no_reply",
        ),
        (
            {"outcome": "no_reply", "scan_method": "tcp", "target_count": 3, "alive_count": 0, "probe_error_count": 0},
            collect_tasks._IP_SCAN_NO_REPLY_TCP,
            "ip_scan_no_reply",
        ),
        (
            {
                "outcome": "probe_error",
                "scan_method": "icmp",
                "target_count": 4,
                "alive_count": 0,
                "probe_error_count": 4,
                "error_type": "PermissionError",
            },
            collect_tasks._IP_SCAN_PROBE_ERROR,
            "ip_scan_probe_error",
        ),
    ],
)
def test_ip_scan_summary_replaces_generic_empty_result(monkeypatch, summary, message, decision):
    task = _create_protocol_task(f"ip-scan-{summary['outcome']}-{summary['scan_method']}")

    class ScanProtocolCollect:
        def __init__(self, task):
            self.task = task

        def main(self):
            return {}, {
                "add": [],
                "update": [],
                "delete": [],
                "association": [],
                "__raw_data__": [{"__name__": "ip_scan_info", "scan_outcome": summary["outcome"]}],
                "ip_scan_summary": summary,
            }

    monkeypatch.setattr(collect_tasks, "ProtocolCollect", ScanProtocolCollect)

    collect_tasks.sync_collect_task(task.id, execution_id=f"execution-{summary['outcome']}")

    task.refresh_from_db()
    assert task.exec_status == CollectRunStatusType.ERROR
    assert task.collect_digest["message"] == message
    assert task.collect_digest["decision"] == decision
    assert task.collect_digest["scan_method"] == summary["scan_method"]
    assert task.collect_digest["scan_outcome"] == summary["outcome"]
    assert task.collect_digest["scan_target_count"] == summary["target_count"]
    if summary.get("error_type"):
        assert task.collect_digest["scan_error_type"] == summary["error_type"]


@pytest.mark.django_db
def test_ip_scan_ok_keeps_success_and_records_probe_method(monkeypatch):
    task = _create_protocol_task("ip-scan-ok")

    class ScanProtocolCollect:
        def __init__(self, task):
            self.task = task

        def main(self):
            return {}, {
                "add": [{"_status": "success", "ip_addr": "10.0.0.8"}],
                "update": [],
                "delete": [],
                "association": [],
                "__raw_data__": [{"__name__": "ip_info", "ip_addr": "10.0.0.8"}],
                "ip_scan_summary": {
                    "outcome": "ok",
                    "scan_method": "icmp",
                    "target_count": 2,
                    "alive_count": 1,
                    "probe_error_count": 0,
                },
            }

    monkeypatch.setattr(collect_tasks, "ProtocolCollect", ScanProtocolCollect)

    collect_tasks.sync_collect_task(task.id, execution_id="execution-ip-scan-ok")

    task.refresh_from_db()
    assert task.exec_status == CollectRunStatusType.SUCCESS
    assert "message" not in task.collect_digest
    assert task.collect_digest["scan_method"] == "icmp"
    assert task.collect_digest["scan_outcome"] == "ok"
    assert task.collect_digest["decision"] == "ok"


@pytest.mark.django_db
def test_ip_scan_probe_error_drops_unsafe_error_text(monkeypatch, caplog):
    task = _create_protocol_task("ip-scan-unsafe-error")

    class ScanProtocolCollect:
        def __init__(self, task):
            self.task = task

        def main(self):
            return {}, {
                "add": [],
                "update": [],
                "delete": [],
                "association": [],
                "__raw_data__": [],
                "ip_scan_summary": {
                    "outcome": "probe_error",
                    "scan_method": "icmp",
                    "target_count": 1,
                    "alive_count": 0,
                    "probe_error_count": 1,
                    "error_type": "PermissionError\nsentinel-scan-secret",
                },
            }

    monkeypatch.setattr(collect_tasks, "ProtocolCollect", ScanProtocolCollect)
    caplog.set_level(logging.INFO, logger="cmdb")

    collect_tasks.sync_collect_task(task.id, execution_id="execution-ip-scan-unsafe")

    task.refresh_from_db()
    assert task.collect_digest["message"] == collect_tasks._IP_SCAN_PROBE_ERROR
    assert "scan_error_type" not in task.collect_digest
    assert "sentinel-scan-secret" not in str(task.collect_digest)
    assert "sentinel-scan-secret" not in str(task.format_data)
    assert "sentinel-scan-secret" not in caplog.text
