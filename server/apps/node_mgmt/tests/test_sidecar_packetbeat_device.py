from types import SimpleNamespace

import pytest

from apps.node_mgmt.services.sidecar import Sidecar


@pytest.mark.parametrize(
    ("operating_system", "expected"),
    [
        ("windows", "default_route"),
        ("linux", "any"),
    ],
)
def test_get_variables_packetbeat_device(monkeypatch, operating_system, expected):
    monkeypatch.setattr(Sidecar, "get_cloud_region_envconfig", staticmethod(lambda node: {}))
    node = SimpleNamespace(
        id="node-1",
        cloud_region_id="region-1",
        name="node-1",
        ip="10.0.0.1",
        operating_system=operating_system,
        collector_configuration_directory="/opt/fusion-collectors",
    )

    assert Sidecar.get_variables(node)["PACKETBEAT_DEVICE"] == expected
