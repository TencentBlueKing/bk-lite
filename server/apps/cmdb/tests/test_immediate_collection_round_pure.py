from apps.cmdb.collection.round_identity import same_collection_round


def test_same_round_key_pairs_admission_and_completion_marker():
    admission = {"collect_task_id": 15, "round_key": "round-15"}
    marker = {"collect_task_id": 15, "round_key": "round-15"}
    other = {"collect_task_id": 15, "round_key": "round-16"}

    assert same_collection_round(admission, marker) is True
    assert same_collection_round(admission, other) is False
    assert same_collection_round({"collect_task_id": 15, "round_key": ""}, {"collect_task_id": 15, "round_key": ""}) is False
