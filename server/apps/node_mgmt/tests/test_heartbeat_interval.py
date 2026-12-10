import json
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from apps.node_mgmt.models import Node
from apps.node_mgmt.models.cloud_region import CloudRegion
from apps.node_mgmt.services.sidecar import Sidecar
from apps.node_mgmt.utils.heartbeat_interval import HEARTBEAT_INTERVAL_BASE_SECONDS, HEARTBEAT_INTERVAL_SPREAD_SECONDS, heartbeat_interval_for

pytestmark = pytest.mark.django_db


def test_interval_is_stable_and_stays_inside_the_spread():
    node_id = "node-stable"
    assert heartbeat_interval_for(node_id) == heartbeat_interval_for(node_id)
    values = {heartbeat_interval_for(f"node-{index}") for index in range(50)}
    assert len(values) > 1
    assert values <= set(range(HEARTBEAT_INTERVAL_BASE_SECONDS, HEARTBEAT_INTERVAL_BASE_SECONDS + HEARTBEAT_INTERVAL_SPREAD_SECONDS))


def test_heartbeat_202_sends_the_interval_for_that_node():
    region = CloudRegion.objects.create(name=f"cr-heartbeat-{uuid.uuid4().hex[:8]}")
    node = Node.objects.create(
        id=f"node-heartbeat-{uuid.uuid4().hex[:8]}",
        name="n",
        ip="10.20.0.9",
        operating_system="linux",
        collector_configuration_directory="/opt/fusion-collectors",
        cloud_region=region,
        status={"collectors": []},
    )
    request = SimpleNamespace(
        headers={"If-None-Match": "etag-old"},
        META={},
        data={
            "node_name": node.name,
            "node_details": {
                "ip": node.ip,
                "operating_system": node.operating_system,
                "collector_configuration_directory": node.collector_configuration_directory,
                "metrics": {},
                "status": {"collectors": []},
                "log_file_list": [],
                "tags": [],
            },
        },
    )

    with patch("apps.node_mgmt.services.sidecar.cache") as cache_mock:
        cache_mock.get.return_value = None
        response = Sidecar.update_node_client(request, node.id)

    payload = json.loads(response.content)
    assert response.status_code == 202
    assert payload["configuration"]["update_interval"] == heartbeat_interval_for(node.id)
