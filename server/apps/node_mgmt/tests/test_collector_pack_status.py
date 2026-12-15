import pytest

from apps.node_mgmt.models import Collector
from apps.node_mgmt.nats import node as nats_node
from apps.node_mgmt.services.collector_pack_status import get_collector_pack_status

pytestmark = pytest.mark.django_db


def _create_collector(
    collector_id,
    name,
    *,
    node_operating_system="linux",
    cpu_architecture="x86_64",
    imported_package_version="",
):
    return Collector.objects.create(
        id=collector_id,
        name=name,
        service_type="svc",
        node_operating_system=node_operating_system,
        cpu_architecture=cpu_architecture,
        executable_path="/bin/collector",
        execute_parameters="",
        imported_package_version=imported_package_version,
    )


def test_empty_and_blank_names_return_empty():
    assert get_collector_pack_status([]) == []
    assert get_collector_pack_status(None) == []
    assert get_collector_pack_status(["", "  ", None]) == []


def test_missing_collector_is_not_found():
    assert get_collector_pack_status(["Oracle-Exporter"]) == [
        {
            "name": "Oracle-Exporter",
            "found": False,
            "has_imported_package": False,
            "imported_package_version": "",
        }
    ]


def test_metadata_without_imported_package():
    _create_collector("oracle-linux", "Oracle-Exporter")
    assert get_collector_pack_status(["Oracle-Exporter"]) == [
        {
            "name": "Oracle-Exporter",
            "found": True,
            "has_imported_package": False,
            "imported_package_version": "",
        }
    ]


def test_any_os_arch_row_with_version_counts_as_imported():
    _create_collector("oracle-linux", "Oracle-Exporter", imported_package_version="")
    _create_collector(
        "oracle-windows",
        "Oracle-Exporter",
        node_operating_system="windows",
        imported_package_version="1.2.3",
    )
    _create_collector(
        "oracle-arm",
        "Oracle-Exporter",
        cpu_architecture="arm64",
        imported_package_version="",
    )
    assert get_collector_pack_status(["Oracle-Exporter"]) == [
        {
            "name": "Oracle-Exporter",
            "found": True,
            "has_imported_package": True,
            "imported_package_version": "1.2.3",
        }
    ]


def test_version_is_first_non_empty_by_id_order():
    _create_collector("z-later", "Demo", imported_package_version="2.0.0")
    _create_collector("a-earlier", "Demo", node_operating_system="windows", imported_package_version="1.0.0")
    assert get_collector_pack_status(["Demo"]) == [
        {
            "name": "Demo",
            "found": True,
            "has_imported_package": True,
            "imported_package_version": "1.0.0",
        }
    ]


def test_dedupe_and_preserve_first_occurrence_order():
    _create_collector("telegraf-linux", "Telegraf", imported_package_version="1.30.0")
    result = get_collector_pack_status(["  Telegraf", "Oracle-Exporter", "Telegraf", " Oracle-Exporter "])
    assert [item["name"] for item in result] == ["Telegraf", "Oracle-Exporter"]
    assert result[0]["found"] is True
    assert result[0]["has_imported_package"] is True
    assert result[0]["imported_package_version"] == "1.30.0"
    assert result[1] == {
        "name": "Oracle-Exporter",
        "found": False,
        "has_imported_package": False,
        "imported_package_version": "",
    }


def test_nats_handler_uses_the_same_service():
    _create_collector("nats-oracle", "Oracle-Exporter", imported_package_version="9.9.9")
    assert nats_node.get_collector_pack_status(["Oracle-Exporter"]) == get_collector_pack_status(["Oracle-Exporter"])
