from apps.operation_analysis.services.dashboard_proposal_service import _choices_from_rows, _match_option_value, _rewrite_param_value


def test_collapsed_metric_choices_keep_legacy_ids_and_match_old_values():
    choices = _choices_from_rows(
        [{"id": 12, "option_label": "CPU 使用率", "legacy_ids": [12, 18]}],
        "id",
        "option_label",
    )
    assert choices == [{"label": "CPU 使用率", "value": 12, "legacy_ids": [12, 18]}]
    assert _match_option_value(18, choices) == 12
    assert _match_option_value("18", choices) == 12
    assert _match_option_value("CPU 使用率", choices) == 12


def test_multi_metric_proposal_keeps_legacy_ids_as_array():
    choices = _choices_from_rows(
        [
            {"id": 12, "option_label": "CPU 使用率", "legacy_ids": [12, 18]},
            {"id": 21, "option_label": "内存使用率", "legacy_ids": [21, 22]},
        ],
        "id",
        "option_label",
    )
    param = {"name": "metric_id", "value": [18, 22]}
    assert _rewrite_param_value(param, choices, True) == "ok"
    assert param["value"] == [12, 21]
