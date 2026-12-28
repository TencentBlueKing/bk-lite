from django.apps.registry import Apps

from apps.module_link import cloud_regions


def test_uninstalled_nodes_provide_no_candidates(monkeypatch):
    monkeypatch.setattr(cloud_regions, "apps", Apps(installed_apps=()))
    assert cloud_regions.cloud_region_ids_by_name() == {}


def test_import_preserves_ambiguous_names_and_leading_zeros(monkeypatch):
    names = {1: " 001 ", 2: "1", 3: "east", 4: " east ", 5: "  ", 6: None}
    monkeypatch.setattr(cloud_regions, "cloud_region_names", lambda: names)
    assert cloud_regions.cloud_region_ids_by_name() == {"001": [1], "1": [2], "east": [3, 4]}
