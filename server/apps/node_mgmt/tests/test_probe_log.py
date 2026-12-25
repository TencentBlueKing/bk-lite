import json
import logging
from datetime import datetime, timedelta, timezone

import pytest
from nats.errors import NoRespondersError
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.base.models import User
from apps.base.tests.factories import UserFactory
from apps.core.logger import SafeLogException
from apps.core.utils import current_team_scope
from apps.node_mgmt.models.sidecar import CloudRegion, Collector, CollectorConfiguration, Node, NodeOrganization
from apps.node_mgmt.services import probe_log as probe_log_service
from apps.node_mgmt.utils import permission as node_permission
from apps.node_mgmt.views import node as node_view
from apps.rpc.exceptions import RpcTimeoutError
from apps.system_mgmt.models import Group

pytestmark = pytest.mark.django_db
factory = APIRequestFactory()
FROZEN = datetime(2026, 12, 2, 8, 0, 0, tzinfo=timezone.utc)
STAMP = "2026-12-02T07:50:00Z"
URL_SECRET = "SENTINEL_URL_9f3aK"
PW_SECRET = "SENTINEL_PW_9f3aK"
TOKEN_SECRET = "SENTINEL_TOKEN_9f3aK"
PASSWD_SECRET = "SENTINEL_PASSWD_9f3aK"
SECRET_SECRET = "SENTINEL_SECRET_9f3aK"
PWD_SECRET = "SENTINEL_PWD_9f3aK"
EXC_SECRET = "SENTINEL_EXC_9f3aK"
ONLINE = {"collectors": [{"collector_id": "natsexecutor_linux", "status": 0}]}
STOPPED = {"collectors": [{"collector_id": "natsexecutor_linux", "status": 1}]}


class _Recorder:
    calls = []
    payload = None
    error = None

    def __init__(self, instance_id):
        self.instance_id = instance_id
        _Recorder.calls.append(("init", instance_id))

    def read_probe_log(self, collector, configuration_ids, minutes, timeout=15):
        _Recorder.calls.append(
            {
                "instance_id": self.instance_id,
                "collector": collector,
                "configuration_ids": list(configuration_ids),
                "minutes": minutes,
                "timeout": timeout,
            }
        )
        if _Recorder.error is not None:
            raise _Recorder.error
        return _Recorder.payload


def _reset_recorder(payload=None, error=None):
    _Recorder.calls = []
    _Recorder.payload = payload
    _Recorder.error = error


def _patch_scope(monkeypatch, team_id):
    class _ScopedSystemMgmt:
        def __init__(self, *args, **kwargs):
            pass

        def get_authorized_groups_scoped(self, actor_context, include_children=False):
            return {"result": True, "data": [team_id]}

    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(node_permission, "SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(node_permission, "get_node_data_permission", lambda *args, **kwargs: {"team": [team_id], "instance": []})
    monkeypatch.setattr(probe_log_service, "Executor", _Recorder)
    monkeypatch.setattr(probe_log_service.timezone, "now", lambda: FROZEN)


def _user():
    user = User.objects.filter(username="probe-log-admin", domain="domain.com").first()
    if user is None:
        user = UserFactory(username="probe-log-admin", domain="domain.com")
    user.is_superuser = True
    user.permission = {"node": {"cloud_region_node-View"}}
    return user


def _request(node_id, team_id, **params):
    request = factory.get(f"/node/{node_id}/probe_log/", params)
    request.COOKIES["current_team"] = str(team_id)
    request.COOKIES["include_children"] = "0"
    force_authenticate(request, user=_user())
    return request


def _call(node_id, team_id, **params):
    response = node_view.NodeViewSet.as_view({"get": "probe_log"})(_request(node_id, team_id, **params), pk=node_id)
    body = json.loads(response.content)
    return response, body


def _world(monkeypatch):
    team_a = Group.objects.create(name="probe-log-a", parent_id=0)
    team_b = Group.objects.create(name="probe-log-b", parent_id=0)
    region = CloudRegion.objects.create(name="probe-log-region")
    _patch_scope(monkeypatch, team_a.id)
    return team_a, team_b, region


def _node(region, node_id, organization, *, status=None):
    node = Node.objects.create(
        id=node_id,
        name=node_id,
        ip="10.1.2.8",
        operating_system="linux",
        collector_configuration_directory="/opt/fusion-collectors/generated",
        cloud_region=region,
        status=status or {},
    )
    NodeOrganization.objects.create(node=node, organization=organization)
    return node


def _collector(collector_id, name):
    return Collector.objects.create(
        id=collector_id,
        name=name,
        service_type="exec",
        node_operating_system="linux",
        executable_path="/bin/telegraf",
        execute_parameters="",
    )


def _bind(node, collector, config_id):
    config = CollectorConfiguration.objects.create(
        id=config_id,
        name=f"name-{config_id}",
        collector=collector,
        cloud_region=node.cloud_region,
    )
    config.nodes.add(node)
    return config


def _age(node, seconds, status):
    node.status = status
    node.save(update_fields=["status"])
    Node.objects.filter(id=node.id).update(updated_at=FROZEN - timedelta(seconds=seconds))


def _ready_raw(groups=None, **overrides):
    result = {
        "read_at": "2026-12-02T08:00:00Z",
        "window_start": "2026-12-02T07:45:00Z",
        "covered_from": "2026-12-02T07:45:00Z",
        "files": 1,
        "truncated": False,
        "groups": groups
        if groups is not None
        else [
            {
                "level": "E",
                "plugin": "outputs.nats",
                "message": "write failed",
                "count": 3,
                "first_at": STAMP,
                "last_at": STAMP,
            }
        ],
    }
    result.update(overrides)
    return {"success": True, "instance_id": "node-a", "result": result}


def _reads():
    return [item for item in _Recorder.calls if isinstance(item, dict)]


def test_hidden_node_matches_missing_node_and_does_not_call_executor(monkeypatch):
    team_a, team_b, region = _world(monkeypatch)
    _node(region, "node-a", team_a.id, status=ONLINE)
    _node(region, "node-b", team_b.id, status=ONLINE)
    _reset_recorder()

    hidden, hidden_body = _call("node-b", team_a.id, collector_id="telegraf_linux", minutes=15)
    missing, missing_body = _call("missing-node", team_a.id, collector_id="telegraf_linux", minutes=15)

    assert hidden.status_code == missing.status_code == 404
    assert hidden_body == missing_body
    assert hidden["Cache-Control"] == "no-store"
    assert _Recorder.calls == []


def test_invalid_query_returns_400_without_executor(monkeypatch):
    team_a, _, region = _world(monkeypatch)
    node = _node(region, "node-a", team_a.id, status=ONLINE)
    _age(node, 10, ONLINE)
    telegraf = _collector("telegraf_linux", "Telegraf")
    _bind(node, telegraf, "cfg1")
    _reset_recorder()

    missing_collector, body = _call("node-a", team_a.id, collector_id="", minutes=15)
    bad_minutes, _ = _call("node-a", team_a.id, collector_id="telegraf_linux", minutes=0)
    bad_over, _ = _call("node-a", team_a.id, collector_id="telegraf_linux", minutes=61)
    unknown, _ = _call("node-a", team_a.id, collector_id="missing", minutes=15)

    assert missing_collector.status_code == bad_minutes.status_code == bad_over.status_code == unknown.status_code == 400
    assert body["result"] is False
    assert missing_collector["Cache-Control"] == "no-store"
    assert _Recorder.calls == []

    _reset_recorder(payload=_ready_raw())
    accepted, accepted_body = _call("node-a", team_a.id, collector_id="telegraf_linux", minutes=10)
    assert accepted.status_code == 200
    assert accepted_body["data"]["status"] == "ready"
    assert _reads()[0]["minutes"] == 10


@pytest.mark.parametrize(
    ("name", "seconds", "status", "configs", "expected"),
    [
        ("NodeExporter", 10, ONLINE, 1, "unsupported"),
        ("Telegraf", 60, ONLINE, 1, "offline"),
        ("Telegraf", 120, STOPPED, 0, "offline"),
        ("Telegraf", 10, STOPPED, 0, "executor_stopped"),
        ("Telegraf", 10, ONLINE, 0, "not_configured"),
        ("Telegraf", 59, ONLINE, 6, "read_failed"),
    ],
)
def test_early_statuses_do_not_call_executor(monkeypatch, name, seconds, status, configs, expected):
    team_a, _, region = _world(monkeypatch)
    node = _node(region, "node-a", team_a.id)
    _age(node, seconds, status)
    collector = _collector("collector-1", name)
    for index in range(configs):
        _bind(node, collector, f"cfg{index}")
    _reset_recorder(payload=_ready_raw())

    response, body = _call("node-a", team_a.id, collector_id="collector-1", minutes=15, configuration_ids="from-client")

    assert response.status_code == 200
    assert body["result"] is True
    assert body["data"] == {"status": expected}
    assert response["Cache-Control"] == "no-store"
    assert _reads() == []


def test_configuration_ids_come_from_server_binding(monkeypatch):
    team_a, _, region = _world(monkeypatch)
    node = _node(region, "node-a", team_a.id)
    _age(node, 10, ONLINE)
    telegraf = _collector("telegraf_linux", "Telegraf")
    other = _node(region, "node-other", team_a.id)
    _bind(node, telegraf, "cfg-b")
    _bind(node, telegraf, "cfg-a")
    _bind(other, telegraf, "cfg-other")
    _reset_recorder(payload=_ready_raw())

    response, body = _call("node-a", team_a.id, collector_id="telegraf_linux", minutes=30, configuration_ids="cfg-evil")

    assert body["data"]["status"] == "ready"
    assert response["Cache-Control"] == "no-store"
    assert _reads() == [
        {
            "instance_id": "node-a",
            "collector": "Telegraf",
            "configuration_ids": ["cfg-a", "cfg-b"],
            "minutes": 30,
            "timeout": 15,
        }
    ]


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (NoRespondersError(), "executor_no_response"),
        (RpcTimeoutError("local.read_probe_log", "node-a", 15), "timeout"),
    ],
)
def test_transport_errors_map_to_status(monkeypatch, error, expected, caplog):
    team_a, _, region = _world(monkeypatch)
    node = _node(region, "node-a", team_a.id)
    _age(node, 10, ONLINE)
    collector = _collector("telegraf_linux", "Telegraf")
    _bind(node, collector, "cfg1")
    _reset_recorder(error=error)

    with caplog.at_level(logging.DEBUG, logger="node"):
        response, body = _call("node-a", team_a.id, collector_id="telegraf_linux", minutes=15)

    assert response.status_code == 200
    assert body["data"] == {"status": expected}
    errors = [record for record in caplog.records if record.name == "node" and record.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert errors[0].msg == "event=probe_log_failed node_id=%s failed_stage=%s error_type=%s"
    assert errors[0].args == ("node-a", "executor_request", type(error).__name__)
    assert errors[0].exc_info[0] is SafeLogException
    assert errors[0].exc_info[2] is error.__traceback__


def test_executor_codes_and_unparsed_payload(monkeypatch, caplog):
    team_a, _, region = _world(monkeypatch)
    node = _node(region, "node-a", team_a.id)
    _age(node, 10, ONLINE)
    collector = _collector("telegraf_linux", "Telegraf")
    _bind(node, collector, "cfg1")

    _reset_recorder(payload={"success": False, "code": "no_file", "error": "stderr log not found", "result": "SECRET_FILE_BODY"})
    with caplog.at_level(logging.DEBUG, logger="node"):
        _, no_file = _call("node-a", team_a.id, collector_id="telegraf_linux", minutes=15)
    assert no_file["data"] == {"status": "no_file"}
    assert "SECRET_FILE_BODY" not in json.dumps(no_file)
    assert [record for record in caplog.records if record.name == "node" and record.levelno >= logging.ERROR] == []

    caplog.clear()
    _reset_recorder(payload={"success": False, "code": "read_failed", "error": "failed"})
    _, read_failed = _call("node-a", team_a.id, collector_id="telegraf_linux", minutes=15)
    assert read_failed["data"] == {"status": "read_failed"}

    caplog.clear()
    _reset_recorder(payload={"success": False, "code": "invalid_request", "error": "invalid request"})
    _, other = _call("node-a", team_a.id, collector_id="telegraf_linux", minutes=15)
    assert other["data"] == {"status": "read_failed"}

    caplog.clear()
    _reset_recorder(payload={"success": True, "result": "not-an-object"})
    with caplog.at_level(logging.DEBUG, logger="node"):
        _, unparsed = _call("node-a", team_a.id, collector_id="telegraf_linux", minutes=15)
    assert unparsed["data"] == {"status": "read_failed"}
    errors = [record for record in caplog.records if record.name == "node" and record.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert errors[0].args[1:] == ("read_probe_log", "ValueError")


def test_ready_payload_drops_bad_groups_and_masks_secrets(monkeypatch, caplog):
    team_a, _, region = _world(monkeypatch)
    node = _node(region, "node-a", team_a.id)
    _age(node, 10, ONLINE)
    collector = _collector("telegraf_linux", "Telegraf")
    _bind(node, collector, "cfg1")
    secret_message = (
        f"dial https://alice:{URL_SECRET}@logs.example/db password={PW_SECRET} "
        f"token={TOKEN_SECRET} passwd={PASSWD_SECRET} secret={SECRET_SECRET} pwd={PWD_SECRET}"
    )
    groups = [
        {"level": "E", "plugin": "outputs.nats", "message": secret_message, "count": 4, "first_at": STAMP, "last_at": STAMP},
        {"level": "I", "plugin": "agent", "message": "drop-level", "count": 1, "first_at": STAMP, "last_at": STAMP},
        {"level": "E", "plugin": "agent", "message": "drop-count", "count": 0, "first_at": STAMP, "last_at": STAMP},
        {"level": "E", "plugin": "agent", "message": "drop-bool", "count": True, "first_at": STAMP, "last_at": STAMP},
        {"level": "W", "plugin": "p" * 129, "message": "drop-plugin", "count": 1, "first_at": STAMP, "last_at": STAMP},
        {"level": "W", "plugin": "agent", "message": "x" * 1025, "count": 1, "first_at": STAMP, "last_at": STAMP},
        {"level": "E", "plugin": "agent", "message": "drop-time", "count": 1, "first_at": "yesterday", "last_at": STAMP},
    ]
    groups.extend(
        {
            "level": "W",
            "plugin": "agent",
            "message": f"extra-{index}",
            "count": 1,
            "first_at": STAMP,
            "last_at": STAMP,
        }
        for index in range(50)
    )
    _reset_recorder(payload=_ready_raw(groups, truncated=False))

    with caplog.at_level(logging.DEBUG, logger="node"):
        response, body = _call("node-a", team_a.id, collector_id="telegraf_linux", minutes=15)

    data = body["data"]
    assert response.status_code == 200
    assert set(data) == {"status", "read_at", "window_start", "covered_from", "truncated", "groups"}
    assert data["status"] == "ready"
    assert data["truncated"] is True
    assert len(data["groups"]) == 50
    assert data["groups"][0]["message"] == ("dial https://***@logs.example/db password=*** token=*** passwd=*** secret=*** pwd=***")
    rendered = json.dumps(body)
    formatted_logs = "\n".join(logging.Formatter().format(record) for record in caplog.records)
    for secret in (URL_SECRET, PW_SECRET, TOKEN_SECRET, PASSWD_SECRET, SECRET_SECRET, PWD_SECRET):
        assert secret not in rendered
        assert secret not in caplog.text
        assert secret not in formatted_logs
    infos = [record for record in caplog.records if record.name == "node" and record.levelno == logging.INFO]
    assert len(infos) == 1
    assert infos[0].msg == "event=probe_log_finished node_id=%s collector_id=%s minutes=%s status=%s groups=%s"
    assert infos[0].args == ("node-a", "telegraf_linux", 15, "ready", 50)
    assert [record for record in caplog.records if record.name == "node" and record.levelno >= logging.ERROR] == []


def test_unexpected_exception_logs_one_traceback_without_the_sentinel(monkeypatch, caplog):
    team_a, _, region = _world(monkeypatch)
    node = _node(region, "node-a", team_a.id)
    _age(node, 10, ONLINE)
    collector = _collector("telegraf_linux", "Telegraf")
    _bind(node, collector, "cfg1")
    holder = {}

    def explode(*args, **kwargs):
        exc = RuntimeError(f"password={EXC_SECRET}")
        holder["exc"] = exc
        raise exc

    class _Exploding:
        def __init__(self, instance_id):
            self.instance_id = instance_id

        def read_probe_log(self, **kwargs):
            explode()

    monkeypatch.setattr(probe_log_service, "Executor", _Exploding)

    with caplog.at_level(logging.DEBUG, logger="node"):
        _, body = _call("node-a", team_a.id, collector_id="telegraf_linux", minutes=5)

    assert body["data"] == {"status": "read_failed"}
    assert holder["exc"].args == (f"password={EXC_SECRET}",)
    errors = [record for record in caplog.records if record.name == "node" and record.levelno >= logging.ERROR]
    infos = [record for record in caplog.records if record.name == "node" and record.levelno == logging.INFO]
    assert len(errors) == 1
    assert len(infos) == 1
    record = errors[0]
    assert record.msg == "event=probe_log_failed node_id=%s failed_stage=%s error_type=%s"
    assert list(record.args) == ["node-a", "read_probe_log", "RuntimeError"]
    assert record.exc_info[0] is SafeLogException
    assert record.exc_info[2] is holder["exc"].__traceback__
    formatted = logging.Formatter().format(record)
    assert EXC_SECRET not in record.getMessage()
    assert EXC_SECRET not in formatted
    assert EXC_SECRET not in json.dumps(body)
    assert infos[0].args[-2:] == ("read_failed", 0)


EXTENDED_COLLECTORS = (
    "Filebeat",
    "Auditbeat",
    "Packetbeat",
    "Winlogbeat",
    "Vector",
    "Ansible-Executor",
    "NATS-Executor",
    "OTel-Collector",
    "Snmptrapd",
)


def test_extended_collectors_use_server_configuration_ids_and_mask_secrets(monkeypatch, caplog):
    team_a, team_b, region = _world(monkeypatch)
    node = _node(region, "node-a", team_a.id)
    _age(node, 10, ONLINE)
    hidden = _node(region, "node-b", team_b.id)
    _age(hidden, 10, ONLINE)
    secret_message = f"dial https://alice:{URL_SECRET}@logs.example/db password={PW_SECRET} token={TOKEN_SECRET}"
    group = {
        "level": "E",
        "plugin": "agent",
        "message": secret_message,
        "count": 1,
        "first_at": STAMP,
        "last_at": STAMP,
    }

    for index, name in enumerate(EXTENDED_COLLECTORS):
        collector = _collector(f"ext-{index}", name)
        _bind(node, collector, f"id-{index}-b")
        _bind(node, collector, f"id-{index}-a")
        _bind(hidden, collector, f"id-{index}-hidden")
        _reset_recorder(payload=_ready_raw([group]))
        caplog.clear()
        with caplog.at_level(logging.DEBUG, logger="node"):
            response, body = _call("node-a", team_a.id, collector_id=f"ext-{index}", minutes=15)

        assert response.status_code == 200
        assert body["data"]["groups"][0]["message"] == "dial https://***@logs.example/db password=*** token=***"
        rendered = json.dumps(body)
        formatted = "\n".join(logging.Formatter().format(record) for record in caplog.records)
        for secret in (URL_SECRET, PW_SECRET, TOKEN_SECRET):
            assert secret not in rendered
            assert secret not in caplog.text
            assert secret not in formatted
        assert _reads() == [
            {
                "instance_id": "node-a",
                "collector": name,
                "configuration_ids": [f"id-{index}-a", f"id-{index}-b"],
                "minutes": 15,
                "timeout": 15,
            }
        ]

    for name in ("NodeExporter", "filebeat"):
        collector = _collector(f"no-{name}", name)
        _bind(node, collector, f"no-{name}-cfg")
        _reset_recorder(payload=_ready_raw())
        _, body = _call("node-a", team_a.id, collector_id=collector.id, minutes=15)
        assert body["data"] == {"status": "unsupported"}
        assert _reads() == []

    _reset_recorder(payload=_ready_raw())
    hidden_response, hidden_body = _call("node-b", team_a.id, collector_id="ext-0", minutes=15)
    missing_response, missing_body = _call("missing-node", team_a.id, collector_id="ext-0", minutes=15)
    assert hidden_response.status_code == missing_response.status_code == 404
    assert hidden_body == missing_body
    assert hidden_response["Cache-Control"] == "no-store"
    assert _reads() == []
