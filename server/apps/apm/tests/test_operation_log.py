"""APM 页面写入口：恰好一条操作日志，查询和试算不写。"""

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.apm.models import (
    ApmApplication,
    ApmApplicationOrganization,
    ApmPolicy,
    ApmPolicyOrganization,
    ApmService,
    ApmServiceInstance,
    ApmServiceInstanceOrganization,
    ApmServiceOrganization,
    ApmSlo,
)
from apps.apm.views.control_plane import ApmSloViewSet
from apps.system_mgmt.models.operation_log import OperationLog

pytestmark = pytest.mark.django_db

DESC_SENTINEL = "apm-page-desc-sentinel-9f3a"
REASON_SENTINEL = "apm-archive-reason-sentinel-9f3a"
ENDPOINT_SENTINEL = "apm-endpoint-sentinel-9f3a"

APPLICATIONS = "/api/v1/apm/applications/"
SERVICES = "/api/v1/apm/services/"
INSTANCES = "/api/v1/apm/instances/"
SLOS = "/api/v1/apm/slos/"
POLICIES = "/api/v1/apm/policies/"


def _ok(response):
    assert 200 <= response.status_code < 300, getattr(response, "data", response.status_code)
    return response


def _application(name="支付"):
    suffix = uuid.uuid4().hex[:6]
    application = ApmApplication.objects.create(application_id=f"pay-{suffix}", name=name)
    ApmApplicationOrganization.objects.create(application=application, organization=10)
    return application


def _service(name="checkout"):
    now = timezone.now()
    service = ApmService.objects.create(
        application=_application(),
        namespace="shop",
        normalized_namespace="shop",
        name=name,
        normalized_name=f"{name}-{uuid.uuid4().hex[:6]}",
        first_seen_at=now,
        last_seen_at=now,
    )
    ApmServiceOrganization.objects.create(service=service, organization=10)
    return service


def _instance(service):
    now = timezone.now()
    suffix = uuid.uuid4().hex[:6]
    instance = ApmServiceInstance.objects.create(
        service=service,
        instance_id=f"pod-{suffix}",
        normalized_instance_id=f"pod-{suffix}",
        first_seen_at=now,
        last_seen_at=now,
    )
    ApmServiceInstanceOrganization.objects.create(instance=instance, organization=10)
    return instance


def _slo(service, name="可用性"):
    return ApmSlo.objects.create(
        name=name,
        service=service,
        environment="production",
        sli_type=ApmSlo.SliType.AVAILABILITY,
        objective=Decimal("99.900"),
        evaluation_window=ApmSlo.EvaluationWindow.ROLLING_7D,
    )


def _policy(service, name="结账错误率"):
    policy = ApmPolicy.objects.create(
        name=name,
        service=service,
        environment="production",
        metric_type=ApmPolicy.MetricType.ERROR_RATE,
        endpoints=[ENDPOINT_SENTINEL],
        thresholds=[{"severity": "warning", "comparator": "gt", "value": "0.05"}],
    )
    ApmPolicyOrganization.objects.create(policy=policy, organization=10)
    return policy


def _policy_payload(service):
    return {
        "name": "结账错误率",
        "service_id": str(service.id),
        "organizations": [10],
        "environment": "production",
        "endpoints": [ENDPOINT_SENTINEL],
        "metric_type": "error_rate",
        "evaluation_interval": 1,
        "metric_window": 5,
        "thresholds": [{"severity": "warning", "comparator": "gt", "value": "0.05"}],
        "trigger_after": 1,
        "recover_after": 3,
        "notification_targets": [],
    }


def _quiet_slo(monkeypatch):
    class _Eval:
        def evaluate(self, *args, **kwargs):
            raise ValueError("unavailable")

    monkeypatch.setattr(ApmSloViewSet, "_service", staticmethod(lambda: _Eval()))


def _assert_absent(sentinel):
    row = OperationLog.objects.get()
    assert sentinel not in f"{row.summary} {row.detail}"


def _case_create_application(client, monkeypatch):
    del monkeypatch
    _ok(
        client.post(
            APPLICATIONS,
            {"application_id": f"pay-{uuid.uuid4().hex[:6]}", "name": "支付", "description": DESC_SENTINEL, "organization_ids": [10]},
            format="json",
        )
    )
    _assert_absent(DESC_SENTINEL)


def _case_update_application(client, monkeypatch):
    del monkeypatch
    application = _application()
    _ok(client.put(f"{APPLICATIONS}{application.id}/", {"name": "支付二", "description": DESC_SENTINEL, "organization_ids": [10]}, format="json"))
    _assert_absent(DESC_SENTINEL)


def _case_delete_application(client, monkeypatch):
    del monkeypatch
    application = _application()
    _ok(client.delete(f"{APPLICATIONS}{application.id}/"))


def _case_service_orgs(client, monkeypatch):
    del monkeypatch
    service = _service()
    _ok(client.put(f"{SERVICES}{service.id}/organizations/", {"organization_ids": [10]}, format="json"))


def _case_archive(client, monkeypatch):
    del monkeypatch
    service = _service()
    _ok(client.post(f"{SERVICES}{service.id}/archive/", {"reason": REASON_SENTINEL}, format="json"))
    _assert_absent(REASON_SENTINEL)


def _case_restore(client, monkeypatch):
    del monkeypatch
    service = _service()
    service.archived_at = timezone.now()
    service.save(update_fields=("archived_at",))
    _ok(client.post(f"{SERVICES}{service.id}/restore/", {}, format="json"))


def _case_instance_orgs(client, monkeypatch):
    del monkeypatch
    instance = _instance(_service())
    _ok(client.put(f"{INSTANCES}{instance.id}/organizations/", {"organization_ids": [10]}, format="json"))


def _case_create_slo(client, monkeypatch):
    _quiet_slo(monkeypatch)
    service = _service()
    _ok(
        client.post(
            SLOS,
            {
                "name": "可用性",
                "service_id": str(service.id),
                "environment": "production",
                "sli_type": "availability",
                "objective": "99.9",
                "evaluation_window": "rolling7d",
            },
            format="json",
        )
    )


def _case_update_slo(client, monkeypatch):
    _quiet_slo(monkeypatch)
    slo = _slo(_service())
    _ok(
        client.put(
            f"{SLOS}{slo.id}/",
            {
                "name": "可用性二",
                "service_id": str(slo.service_id),
                "environment": "production",
                "sli_type": "availability",
                "objective": "99.9",
                "evaluation_window": "rolling7d",
            },
            format="json",
        )
    )


def _case_delete_slo(client, monkeypatch):
    del monkeypatch
    slo = _slo(_service())
    _ok(client.delete(f"{SLOS}{slo.id}/"))


def _case_enable_slo(client, monkeypatch):
    _quiet_slo(monkeypatch)
    slo = _slo(_service())
    _ok(client.post(f"{SLOS}{slo.id}/enable/", {}, format="json"))


def _case_disable_slo(client, monkeypatch):
    _quiet_slo(monkeypatch)
    slo = _slo(_service())
    _ok(client.post(f"{SLOS}{slo.id}/disable/", {}, format="json"))


def _case_create_policy(client, monkeypatch):
    del monkeypatch
    _ok(client.post(POLICIES, _policy_payload(_service()), format="json"))
    _assert_absent(ENDPOINT_SENTINEL)


def _case_update_policy(client, monkeypatch):
    del monkeypatch
    policy = _policy(_service())
    payload = _policy_payload(policy.service)
    payload["name"] = "结账错误率二"
    _ok(client.put(f"{POLICIES}{policy.id}/", payload, format="json"))
    _assert_absent(ENDPOINT_SENTINEL)


def _case_delete_policy(client, monkeypatch):
    del monkeypatch
    policy = _policy(_service())
    _ok(client.delete(f"{POLICIES}{policy.id}/"))


def _case_enable_policy(client, monkeypatch):
    del monkeypatch
    policy = _policy(_service())
    policy.is_enabled = False
    policy.save(update_fields=("is_enabled",))
    _ok(client.post(f"{POLICIES}{policy.id}/enable/", {}, format="json"))


def _case_disable_policy(client, monkeypatch):
    del monkeypatch
    policy = _policy(_service())
    _ok(client.post(f"{POLICIES}{policy.id}/disable/", {}, format="json"))


CASES = [
    ("create_application", "create", "新增 APM 应用", _case_create_application),
    ("update_application", "update", "编辑 APM 应用", _case_update_application),
    ("delete_application", "delete", "删除 APM 应用", _case_delete_application),
    ("service_orgs", "update", "修改 APM 服务组织", _case_service_orgs),
    ("archive_service", "update", "归档 APM 服务", _case_archive),
    ("restore_service", "update", "恢复 APM 服务", _case_restore),
    ("instance_orgs", "update", "修改 APM 服务实例组织", _case_instance_orgs),
    ("create_slo", "create", "新增 SLO", _case_create_slo),
    ("update_slo", "update", "编辑 SLO", _case_update_slo),
    ("delete_slo", "delete", "删除 SLO", _case_delete_slo),
    ("enable_slo", "execute", "启用 SLO", _case_enable_slo),
    ("disable_slo", "execute", "停用 SLO", _case_disable_slo),
    ("create_policy", "create", "新增 APM 策略", _case_create_policy),
    ("update_policy", "update", "编辑 APM 策略", _case_update_policy),
    ("delete_policy", "delete", "删除 APM 策略", _case_delete_policy),
    ("enable_policy", "execute", "启用 APM 策略", _case_enable_policy),
    ("disable_policy", "execute", "停用 APM 策略", _case_disable_policy),
]


@pytest.mark.parametrize(("case_name", "action", "summary", "runner"), CASES, ids=[item[0] for item in CASES])
def test_page_entry_writes_one_operation_log(case_name, action, summary, runner, apm_api_client, monkeypatch):
    runner(apm_api_client, monkeypatch)
    rows = list(OperationLog.objects.all())
    assert len(rows) == 1, [(row.app, row.action_type, row.summary) for row in rows]
    row = rows[0]
    assert row.app == "apm"
    assert row.action_type == action
    assert row.summary == summary
    assert row.outcome == OperationLog.OUTCOME_SUCCESS
    assert row.target_id and row.target_name
    if case_name.endswith("_application"):
        assert row.target_type == "apm_application"
        assert set(row.detail) == {"application_id"}
    elif case_name.endswith("_orgs"):
        assert row.target_type == ("apm_service" if case_name == "service_orgs" else "apm_service_instance")
        assert row.detail == {"organization_ids": [10]}
    else:
        assert row.target_type == "apm_" + case_name.rsplit("_", 1)[1]
        expected = {"id": row.target_id}
        if case_name in {"create_slo", "update_slo"}:
            expected["sli_type"] = "availability"
        assert row.detail == expected



@pytest.mark.parametrize("case_name", ["list_applications", "retrieve_application", "preview_policy"])
def test_query_entries_write_no_operation_log(case_name, apm_api_client, monkeypatch):
    if case_name == "list_applications":
        _ok(apm_api_client.get(APPLICATIONS))
    elif case_name == "retrieve_application":
        application = _application()
        _ok(apm_api_client.get(f"{APPLICATIONS}{application.id}/"))
    else:
        service = _service()
        queried = SimpleNamespace(
            value=Decimal("0.12"),
            breached=False,
            evaluated_at=timezone.now(),
            data_state="available",
            threshold=None,
            series=(),
        )
        monkeypatch.setattr(
            "apps.apm.views.control_plane.ApmPolicyViewSet._service",
            staticmethod(lambda: SimpleNamespace(test_query=lambda *args, **kwargs: queried)),
        )
        _ok(apm_api_client.post(f"{POLICIES}preview/", _policy_payload(service), format="json"))
    assert OperationLog.objects.count() == 0
