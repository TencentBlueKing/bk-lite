import json
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.core.utils.time_util import format_rfc3339_utc
from apps.node_mgmt.models import ChildConfig, CloudRegion, Collector, CollectorConfiguration, Node, NodeCollectorInstallStatus
from apps.node_mgmt.nats.node import NatsService
from apps.node_mgmt.services.node_status_filter import ACTIVE_WINDOW_SECONDS

pytestmark = pytest.mark.django_db

CONTENT_SENTINEL = "CONFIG_BODY_SENTINEL_do_not_leak"
ENV_SENTINEL = "ENV_CONFIG_SENTINEL_do_not_leak"
LOG_SENTINEL = "LOG_BODY_SENTINEL_do_not_leak"


def _region(name):
    return CloudRegion.objects.create(name=name)


def _collector(collector_id, name):
    return Collector.objects.create(
        id=collector_id,
        name=name,
        service_type="svc",
        node_operating_system="linux",
        executable_path="/bin/collector",
        execute_parameters="",
    )


def _node(region, node_id, name="node-a"):
    return Node.objects.create(
        id=node_id,
        name=name,
        ip="10.1.0.8",
        operating_system="linux",
        collector_configuration_directory="/etc",
        cloud_region=region,
        status={"collectors": []},
    )


def _parent(region, collector, config_id, content=CONTENT_SENTINEL):
    return CollectorConfiguration.objects.create(
        id=config_id,
        name=config_id,
        collector=collector,
        cloud_region=region,
        config_template=content,
        env_config={"password": ENV_SENTINEL},
    )


def test_config_updated_at_returns_only_id_and_time():
    region = _region("collect-status-times")
    collector = _collector("collect-status-collector", "Vector")
    parent = _parent(region, collector, "parent-time")
    child = ChildConfig.objects.create(
        id="child-time",
        collect_type="file",
        config_type="child",
        content=CONTENT_SENTINEL,
        collector_config=parent,
        env_config={"token": ENV_SENTINEL},
    )
    earlier = timezone.now() - timedelta(hours=2)
    later = timezone.now() - timedelta(hours=1)
    ChildConfig.objects.filter(id=child.id).update(updated_at=earlier)
    CollectorConfiguration.objects.filter(id=parent.id).update(updated_at=later)
    child_stored = ChildConfig.objects.get(id=child.id).updated_at
    parent_stored = CollectorConfiguration.objects.get(id=parent.id).updated_at

    rows = NatsService().get_config_updated_at_by_ids(["child-time", "parent-time", "missing-config"])

    assert sorted(rows, key=lambda item: item["id"]) == [
        {"id": "child-time", "updated_at": format_rfc3339_utc(child_stored)},
        {"id": "parent-time", "updated_at": format_rfc3339_utc(parent_stored)},
    ]
    rendered = json.dumps(rows, ensure_ascii=False)
    assert CONTENT_SENTINEL not in rendered
    assert ENV_SENTINEL not in rendered
    assert LOG_SENTINEL not in rendered
    for row in rows:
        assert set(row) == {"id", "updated_at"}


def test_collector_process_uses_node_list_display_rules():
    region = _region("collect-status-process")
    filebeat = _collector("filebeat-id", "Filebeat")
    vector = _collector("vector-id", "Vector")
    node = _node(region, "node-process")
    node.status = {
        "collectors": [
            {
                "collector_id": filebeat.id,
                "status": 2,
                "verbose_message": "one or more modules must be configured",
                "message": LOG_SENTINEL,
            }
        ],
        "log": LOG_SENTINEL,
    }
    node.save(update_fields=["status"])
    NodeCollectorInstallStatus.objects.create(node=node, collector=vector, status="error", result={"message": LOG_SENTINEL})
    Node.objects.filter(id=node.id).update(updated_at=timezone.now() - timedelta(seconds=ACTIVE_WINDOW_SECONDS + 5))

    filebeat_fact = NatsService().get_collector_process_fact(node.id, "filebeat")
    vector_fact = NatsService().get_collector_process_fact(node.id, "Vector")
    missing = NatsService().get_collector_process_fact("missing-node", "Vector")

    assert filebeat_fact == {
        "node_exists": True,
        "collector_found": True,
        "status": 0,
        "report_stale": True,
    }
    assert vector_fact == {
        "node_exists": True,
        "collector_found": True,
        "status": 12,
        "report_stale": True,
    }
    assert missing == {
        "node_exists": False,
        "collector_found": False,
        "status": None,
        "report_stale": False,
    }
    rendered = json.dumps([filebeat_fact, vector_fact, missing], ensure_ascii=False)
    assert CONTENT_SENTINEL not in rendered
    assert ENV_SENTINEL not in rendered
    assert LOG_SENTINEL not in rendered


def test_install_only_collector_maps_installing_and_not_started():
    region = _region("collect-status-install")
    installing = _collector("installing-id", "Vector")
    waiting = _collector("waiting-id", "Filebeat")
    node = _node(region, "node-install")
    NodeCollectorInstallStatus.objects.create(node=node, collector=installing, status="running", result={})
    NodeCollectorInstallStatus.objects.create(node=node, collector=waiting, status="success", result={})

    assert NatsService().get_collector_process_fact(node.id, "Vector")["status"] == 10
    assert NatsService().get_collector_process_fact(node.id, "Filebeat")["status"] == 11
    unknown = NatsService().get_collector_process_fact(node.id, "Auditbeat")
    assert unknown["node_exists"] is True
    assert unknown["collector_found"] is False
    assert unknown["status"] is None
    assert unknown["report_stale"] is False


def test_process_facts_return_each_requested_collector_without_config_body():
    region = _region("collect-status-page-facts")
    filebeat = _collector("page-filebeat", "Filebeat")
    vector = _collector("page-vector", "Vector")
    node = _node(region, "node-page")
    other = _node(region, "node-other", name="node-b")
    node.status = {
        "collectors": [
            {"collector_id": filebeat.id, "status": 0, "verbose_message": LOG_SENTINEL},
            {"collector_id": vector.id, "status": 3, "message": LOG_SENTINEL},
        ]
    }
    node.save(update_fields=["status"])
    Node.objects.filter(id=node.id).update(updated_at=timezone.now())

    rows = NatsService().get_collector_process_facts(
        [
            {"node_id": node.id, "collector_name": "Filebeat"},
            {"node_id": node.id, "collector_name": "Vector"},
            {"node_id": other.id, "collector_name": "Filebeat"},
            {"node_id": "missing-node", "collector_name": "Vector"},
        ]
    )

    by_pair = {(row["node_id"], row["collector_name"]): row for row in rows}
    assert by_pair[(node.id, "Filebeat")]["status"] == 0
    assert by_pair[(node.id, "Filebeat")]["collector_found"] is True
    assert by_pair[(node.id, "Vector")]["status"] == 3
    assert by_pair[(other.id, "Filebeat")]["collector_found"] is False
    assert by_pair[(other.id, "Filebeat")]["node_exists"] is True
    assert by_pair[("missing-node", "Vector")]["node_exists"] is False
    rendered = json.dumps(rows, ensure_ascii=False)
    assert CONTENT_SENTINEL not in rendered
    assert ENV_SENTINEL not in rendered
    assert LOG_SENTINEL not in rendered
    for row in rows:
        assert set(row) == {"node_id", "collector_name", "node_exists", "collector_found", "status", "report_stale"}
