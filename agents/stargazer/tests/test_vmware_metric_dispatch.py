from types import SimpleNamespace

from common.cmp.cloud_apis.resource_apis.cw_vmware import Vmware


def _entity(value):
    return SimpleNamespace(
        entity=SimpleNamespace(_moId="vm"),
        sampleInfo=[SimpleNamespace(timestamp=2)],
        value=[SimpleNamespace(id=SimpleNamespace(counterId=7, instance=""), value=[value])],
    )


def test_counter_id_uses_first_name_and_preserves_individual_uptime_units():
    driver = Vmware.__new__(Vmware)
    driver._convert_vmware_datetime_to_timestamp = lambda timestamp: timestamp
    entity = _entity(86400)
    metric = "esxi_sys_uptime_latest"
    batch = {}
    single = {}

    driver._process_entity_values(entity, "vm", {"first": 7, "other": 7}, {"first": metric, "other": "cpu_usage_average"}, batch)
    driver._process_individual_metric_result({"res": [entity]}, metric, single)

    assert batch == {"vm": {metric: [[2000, 86400.0]]}}
    assert single == {"vm": {metric: [[2000, 1.0]]}}


def test_default_metrics_are_fresh_and_explicit_override_preserves_duplicates():
    driver = Vmware.__new__(Vmware)
    resources = [{"bk_obj_id": "vmware_vm"}]
    defaults = driver._determine_object_type_and_metrics(resources, None)[2]
    defaults.clear()
    assert "power_state" in driver._determine_object_type_and_metrics(resources, [])[2]

    metrics = ["mem_usage_average", "power_state", "power_state", "cpu_usage_average"]
    obj_type, _, selected = driver._determine_object_type_and_metrics(resources, metrics)
    assert selected is metrics
    assert driver._categorize_metrics(selected, obj_type) == (["mem.usage.average", "cpu.usage.average"], ["power_state", "power_state"])
