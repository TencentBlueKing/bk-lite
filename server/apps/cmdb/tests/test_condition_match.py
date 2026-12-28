from apps.cmdb.utils.condition_match import instance_matches_query_list


def test_empty_query_list_does_not_match():
    assert instance_matches_query_list({"os_type": "Linux"}, []) is False


def test_and_conditions_must_all_match():
    instance = {"os_type": "Linux", "env": "prod"}
    query = [
        {"field": "os_type", "type": "str=", "value": "Linux"},
        {"field": "env", "type": "str=", "value": "prod"},
    ]
    assert instance_matches_query_list(instance, query) is True
    assert instance_matches_query_list({"os_type": "Linux", "env": "dev"}, query) is False


def test_contains_and_empty():
    assert instance_matches_query_list({"name": "web-linux-01"}, [{"field": "name", "type": "str*", "value": "linux"}])
    assert instance_matches_query_list({"name": ""}, [{"field": "name", "type": "empty"}])
    assert not instance_matches_query_list({"name": "x"}, [{"field": "name", "type": "empty"}])
