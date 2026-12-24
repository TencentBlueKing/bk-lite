from apps.alerts.enrichment.projection import project


def test_project_selects_and_renames():
    records = [{"responsible_person": "alice", "biz": "pay", "noise": "x"}]
    proj = [{"source": "responsible_person", "as": "owner"}, {"source": "biz"}]
    assert project(records, proj, "first") == {"owner": "alice", "biz": "pay"}


def test_project_keeps_dotted_alias():
    records = [{"application.inst_name": "ops-portal"}]
    proj = [{"source": "application.inst_name", "as": "application.inst_name"}]
    assert project(records, proj, "first") == {"application.inst_name": "ops-portal"}


def test_empty_projection_does_not_expose_provider_fields():
    records = [{"a": 1, "b": 2}]
    assert project(records, [], "first") == {}


def test_zero_records_returns_empty():
    assert project([], [{"source": "a"}], "first") == {}


def test_on_multiple_first():
    records = [{"a": 1}, {"a": 2}]
    assert project(records, [{"source": "a"}], "first") == {"a": 1}


def test_on_multiple_list():
    records = [{"a": 1}, {"a": 2}]
    assert project(records, [{"source": "a"}], "list") == {"a": [1, 2]}


def test_empty_projection_does_not_merge_provider_fields():
    records = [{"a": 1, "b": 1}, {"a": 2}]
    assert project(records, [], "merge") == {}


def test_project_copies_declared_cloud_display_name():
    records = [{"cloud": 2, "cloud_display": "腾讯金融云"}]
    projection = [{"source": "cloud"}, {"source": "cloud_display"}]
    assert project(records, projection, "first") == {"cloud": 2, "cloud_display": "腾讯金融云"}
