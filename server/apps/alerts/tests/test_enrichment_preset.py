import pytest

from apps.alerts.constants.init_data import BUILTIN_CMDB_OUTPUT_PROJECTION, BUILTIN_CMDB_OWNER_FIELDS, BUILTIN_ENRICHMENT_RULES


def test_builtin_cmdb_preset_shape():
    rule = next(r for r in BUILTIN_ENRICHMENT_RULES if r["provider_type"] == "cmdb")
    sources = [item["source"] for item in rule["output_projection"]]
    assert rule["preset_key"] == "builtin_cmdb_resource"
    assert rule["input_binding"] == {"model_id": "resource_type", "inst_uuid": "cmdb_id"}
    assert sources == [item["source"] for item in BUILTIN_CMDB_OUTPUT_PROJECTION]
    assert "business_system" not in sources
    assert "owner" not in sources
    assert "cloud" in sources
    assert "cloud_display" in sources
    assert rule["provider_config"]["owner_fields"] == list(BUILTIN_CMDB_OWNER_FIELDS)
    assert set(BUILTIN_CMDB_OWNER_FIELDS).issubset(set(sources))
    assert rule["on_multiple"] == "first"
    assert rule["is_active"] is True


@pytest.mark.django_db
def test_init_enrichment_rules_upsert_idempotent():
    from apps.alerts.constants.init_data import init_enrichment_rules
    from apps.alerts.models.enrichment import EnrichmentRule

    init_enrichment_rules()
    init_enrichment_rules()  # second call must not duplicate
    assert EnrichmentRule.objects.filter(name="内置-CMDB资源丰富").count() == 1
    rule = EnrichmentRule.objects.get(preset_key="builtin_cmdb_resource")
    assert [item["source"] for item in rule.output_projection] == [item["source"] for item in BUILTIN_CMDB_OUTPUT_PROJECTION]
    assert rule.provider_config["owner_fields"] == list(BUILTIN_CMDB_OWNER_FIELDS)


@pytest.mark.django_db
def test_init_enrichment_rules_does_not_overwrite_existing_preset():
    from apps.alerts.constants.init_data import init_enrichment_rules
    from apps.alerts.models.enrichment import EnrichmentRule

    init_enrichment_rules()
    rule = EnrichmentRule.objects.get(preset_key="builtin_cmdb_resource")
    rule.is_active = False
    rule.save(update_fields=["is_active"])

    init_enrichment_rules()

    rule.refresh_from_db()
    assert rule.is_active is False
