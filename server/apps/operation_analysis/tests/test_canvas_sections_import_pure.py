import pytest
import yaml
from pydantic import ValidationError

from apps.operation_analysis.constants.import_export import ObjectType
from apps.operation_analysis.schemas.import_export_schema import YAMLDocument, iter_canvas_sections
from apps.operation_analysis.services.import_export.precheck_service import PrecheckService


SECTIONS = (
    ("dashboards", ObjectType.DASHBOARD),
    ("topologies", ObjectType.TOPOLOGY),
    ("architectures", ObjectType.ARCHITECTURE),
    ("screens", ObjectType.SCREEN),
    ("reports", ObjectType.REPORT),
    ("network_topologies", ObjectType.NETWORK_TOPOLOGY),
)


def _mixed_yaml():
    payload = {}
    for section, object_type in SECTIONS:
        item = {
            "key": f"{object_type.value}::sample",
            "name": " sample ",
            "desc": None,
            "view_sets": [] if object_type == ObjectType.DASHBOARD else {},
            "refs": {"datasource_keys": ["missing-ds"], "namespace_keys": ["missing-ns"]},
        }
        if object_type == ObjectType.SCREEN:
            item["view_sets"] = {"viewport": {"width": 100, "height": 100}, "items": [], "decorations": {}}
        if object_type == ObjectType.NETWORK_TOPOLOGY:
            item["base_url"] = " https://example.invalid "
        payload[section] = [item]
    return yaml.safe_dump(payload)


@pytest.mark.unit
def test_mixed_canvas_yaml_preserves_section_and_dependency_error_order():
    doc = YAMLDocument.model_validate(yaml.safe_load(_mixed_yaml()))

    assert [(object_type, items[0].name) for object_type, items in iter_canvas_sections(doc)] == [
        (object_type, "sample") for _, object_type in SECTIONS
    ]
    assert [getattr(doc, section)[0].desc for section, _ in SECTIONS] == [""] * len(SECTIONS)
    assert doc.network_topologies[0].base_url == "https://example.invalid"
    assert [(error["object_key"], error["missing_dependency"]) for error in PrecheckService.check_dependencies(doc)] == [
        (f"{object_type.value}::sample", dependency)
        for _, object_type in SECTIONS
        for dependency in ("missing-ds", "missing-ns")
    ]


@pytest.mark.unit
def test_mixed_canvas_yaml_preserves_field_error_order():
    payload = yaml.safe_load(_mixed_yaml())
    for section, _ in SECTIONS:
        payload[section][0]["key"] = " "
        payload[section][0]["name"] = " "
    payload["network_topologies"][0]["base_url"] = " "

    with pytest.raises(ValidationError) as error:
        YAMLDocument.model_validate(payload)

    assert [item["loc"] for item in error.value.errors()] == [
        (section, 0, field)
        for section, _ in SECTIONS
        for field in (("key", "name", "base_url") if section == "network_topologies" else ("key", "name"))
    ]
