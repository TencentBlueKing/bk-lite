import json
import uuid
from unittest.mock import MagicMock

import pytest

from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models.cloud_region import CloudRegion
from apps.node_mgmt.models.sidecar import ChildConfig, Collector, CollectorConfiguration, Node
from apps.node_mgmt.services.sidecar import Sidecar

pytestmark = pytest.mark.django_db

DEVICE_LINE = 'packetbeat.interfaces.device: "${PACKETBEAT_DEVICE}"'


def _request():
    request = MagicMock()
    request.headers = {}
    request.META = {}
    return request


def _render_device(operating_system, packetbeat_device):
    suffix = uuid.uuid4().hex[:8]
    region = CloudRegion.objects.create(name=f"pb-device-{suffix}")
    collector = Collector.objects.create(
        id=f"collector-pb-{suffix}",
        name=f"Packetbeat-{suffix}",
        service_type="exec",
        node_operating_system=operating_system,
        executable_path="/opt/packetbeat",
        execute_parameters="-c",
    )
    node = Node.objects.create(
        id=f"node-pb-{suffix}",
        name=f"node-pb-{suffix}",
        ip="10.8.0.8",
        operating_system=operating_system,
        collector_configuration_directory="/etc/collector",
        cloud_region=region,
    )
    configuration = CollectorConfiguration.objects.create(
        id=f"cfg-pb-{suffix}",
        name=f"cfg-pb-{suffix}",
        collector=collector,
        config_template=DEVICE_LINE,
        cloud_region=region,
    )
    configuration.nodes.add(node)
    ChildConfig.objects.create(
        id=f"child-pb-{suffix}",
        collect_type="flows",
        config_type="child",
        content="# flows\n",
        collector_config=configuration,
        env_config={"PACKETBEAT_DEVICE": packetbeat_device},
    )

    response = Sidecar.get_node_config(_request(), node.id, configuration.id)

    assert response.status_code == 200
    return json.loads(response.content)["template"]


@pytest.mark.parametrize(
    ("operating_system", "packetbeat_device", "expected"),
    [
        (NodeConstants.WINDOWS_OS, "any", "default_route"),
        (NodeConstants.WINDOWS_OS, "", "default_route"),
        (NodeConstants.LINUX_OS, "eth0,eth1", "any"),
        (NodeConstants.LINUX_OS, "eth0", "eth0"),
    ],
)
def test_get_node_config_resolves_packetbeat_device_before_render(operating_system, packetbeat_device, expected):
    template = _render_device(operating_system, packetbeat_device)

    assert f'packetbeat.interfaces.device: "{expected}"' in template
    assert "${PACKETBEAT_DEVICE}" not in template
