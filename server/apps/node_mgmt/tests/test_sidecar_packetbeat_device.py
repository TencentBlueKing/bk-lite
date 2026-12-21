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


@pytest.mark.parametrize(
    ("operating_system", "device", "expected"),
    [
        ("windows", None, "default_route"),
        ("windows", "", "default_route"),
        ("windows", "   ", "default_route"),
        ("Windows", None, "default_route"),
        (" windows ", "", "default_route"),
        ("windows", "any", "default_route"),
        ("windows", " ANY ", "default_route"),
        ("windows", "any,any", "default_route"),
        ("windows", "any, eth0", "eth0"),
        ("windows", "eth0, ANY", "eth0"),
        ("windows", "any,eth0,eth1", "eth0"),
        ("windows", "0,1", "0"),
        ("windows", "Ethernet,Wi-Fi", "Ethernet"),
        ("windows", "0", "0"),
        ("windows", "default_route", "default_route"),
        ("windows", r"\Device\NPF_{GUID}", r"\Device\NPF_{GUID}"),
        ("windows", "Ethernet", "Ethernet"),
        ("linux", None, "any"),
        ("linux", "", "any"),
        ("linux", "   ", "any"),
        ("LINUX", "", "any"),
        ("linux", "eth0,eth1", "any"),
        ("linux", " eth0 , eth1 ", "any"),
        ("linux", "eth0", "eth0"),
        ("linux", " any ", "any"),
        ("linux", "ANY", "ANY"),
        ("darwin", "eth0", "eth0"),
    ],
)
def test_resolve_packetbeat_device(operating_system, device, expected):
    assert Sidecar.resolve_packetbeat_device(device, operating_system) == expected
