def test_lookup_cloud_instance_keeps_a_single_org_match(monkeypatch):
    from apps.cmdb.services.cloud_instance_lookup import lookup_cloud_instance

    rows = [
        {"inst_uuid": "uuid-1", "organization": [1], "resource_id": "i-test-1"},
        {"inst_uuid": "uuid-2", "organization": [2], "resource_id": "i-test-1"},
    ]

    class Client:
        def __init__(self):
            self.kwargs = {}

        def query_entity(self, label, params, **kwargs):
            self.kwargs = {"label": label, "params": params, **kwargs}
            return rows, len(rows)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    client = Client()
    monkeypatch.setattr("apps.cmdb.services.cloud_instance_lookup.GraphClient", lambda **_kwargs: client)
    inst_uuid, outcome = lookup_cloud_instance("aliyun_ecs", "i-test-1", [1])
    assert (inst_uuid, outcome) == ("uuid-1", "matched")
    assert {"field": "resource_id", "type": "str=", "value": "i-test-1"} in client.kwargs["params"]
    assert 1 in client.kwargs["format_permission_dict"]

    client.query_entity = lambda *_args, **_kwargs: (
        [
            {"inst_uuid": "uuid-1", "organization": [1]},
            {"inst_uuid": "uuid-2", "organization": [1]},
        ],
        2,
    )
    assert lookup_cloud_instance("aliyun_ecs", "i-test-1", [1]) == (None, "ambiguous")

    client.query_entity = lambda *_args, **_kwargs: ([], 0)
    assert lookup_cloud_instance("aliyun_ecs", "i-test-1", [1]) == (None, "empty")

    client.query_entity = lambda *_args, **_kwargs: ([rows[0]], 2)
    assert lookup_cloud_instance("aliyun_ecs", "i-test-1", [1]) == (None, "ambiguous")
    assert lookup_cloud_instance("", "i-test-1", [1]) == (None, "empty")
    assert lookup_cloud_instance("aliyun_ecs", "", [1]) == (None, "empty")
    assert lookup_cloud_instance("aliyun_ecs", "i-test-1", []) == (None, "empty")
