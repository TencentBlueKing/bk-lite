"""policy_calculate 测试 — VM 结果转 DataFrame 与阈值告警计算的真实逻辑。"""

import pytest

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.monitor.services.policy_dry_run import PolicyDryRunService
from apps.monitor.tasks.utils.policy_calculate import _all_meet_threshold, _format_value_with_unit, calculate_alerts, vm_to_dataframe

pytestmark = pytest.mark.unit


def _vm_rows():
    return [
        {"metric": {"instance_id": "h1", "device": "eth0"}, "values": [[1, "10"], [2, "20"]]},
        {"metric": {"instance_id": "h2", "device": "eth1"}, "values": [[1, "1"], [2, "2"]]},
    ]


def test_vm_to_dataframe_default_instance_id_col():
    df = vm_to_dataframe(_vm_rows())
    assert list(df["instance_id"]) == [("h1",), ("h2",)]


def test_vm_to_dataframe_with_instance_id_keys():
    df = vm_to_dataframe(_vm_rows(), instance_id_keys=["instance_id", "device"])
    assert list(df["instance_id"]) == [("h1", "eth0"), ("h2", "eth1")]


def test_vm_to_dataframe_empty_result_does_not_raise():
    df = vm_to_dataframe([], instance_id_keys=["instance_id"])
    assert df.empty
    assert list(df["instance_id"]) == []


def test_vm_to_dataframe_unlabeled_series_does_not_raise():
    df = vm_to_dataframe(
        [{"metric": {}, "values": [[1, "190"], [2, "191"]]}],
        instance_id_keys=["instance_id"],
    )
    assert len(df) == 1
    assert df.iloc[0]["instance_id"] == ()
    assert df.iloc[0]["values"][-1][1] == "191"


def test_format_value_none_returns_na():
    assert _format_value_with_unit(None, "%") == "N/A"


def test_format_value_enum_mapping_hit():
    assert _format_value_with_unit(1.0, "", {1: "在线"}) == "在线"


def test_format_value_enum_mapping_miss_falls_back_to_number():
    assert _format_value_with_unit(3.0, "%", {1: "在线"}) == "3.00%"


def test_format_value_with_unit_two_decimals():
    assert _format_value_with_unit(12.345, "MB") == "12.35MB"


def test_format_value_without_unit():
    assert _format_value_with_unit(5, "") == "5.00"


def test_calculate_alerts_triggers_above_threshold():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "90"], [2, "95"]]},
        ]
    )
    thresholds = [{"method": ">", "value": 80, "level": "error"}]
    ctx = {
        "instance_id_keys": ["instance_id"],
        "monitor_object": "Host",
        "metric_name": "cpu",
        "display_unit": "%",
        "instances_map": {"('h1',)": "主机1"},
    }
    alerts, infos, holds = calculate_alerts("$instance_name $value", df, thresholds, ctx, n=2)
    assert len(alerts) == 1
    assert infos == []
    assert holds == []
    a = alerts[0]
    assert a["level"] == "error"
    assert a["value"] == 95.0
    assert a["monitor_instance_id"] == "('h1',)"
    assert "主机1" in a["content"] and "95.00%" in a["content"]


def test_calculate_alerts_below_threshold_goes_to_info():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "10"], [2, "20"]]},
        ]
    )
    thresholds = [{"method": ">", "value": 80, "level": "error"}]
    ctx = {"instance_id_keys": ["instance_id"]}
    alerts, infos, holds = calculate_alerts("x", df, thresholds, ctx, n=2)
    assert alerts == []
    assert holds == []
    assert len(infos) == 1
    assert infos[0]["level"] == "info"
    assert infos[0]["value"] == "20"


@pytest.mark.parametrize("bad_value", ["inf", "-inf", "nan"])
def test_calculate_alerts_skips_non_finite_values(bad_value):
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "90"], [2, bad_value]]},
        ]
    )
    thresholds = [{"method": ">", "value": 80, "level": "error"}]
    alerts, infos, holds = calculate_alerts("x", df, thresholds, {"instance_id_keys": ["instance_id"]}, n=2)

    assert alerts == []
    assert infos == []
    assert holds == []


def test_calculate_alerts_skips_rows_with_insufficient_values():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "90"]]},
        ]
    )
    thresholds = [{"method": ">", "value": 80, "level": "error"}]
    alerts, infos, holds = calculate_alerts("x", df, thresholds, {"instance_id_keys": ["instance_id"]}, n=3)
    assert alerts == [] and infos == [] and holds == []


def test_calculate_alerts_invalid_threshold_method_raises():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "90"], [2, "95"]]},
        ]
    )
    thresholds = [{"method": "~=", "value": 1, "level": "error"}]
    with pytest.raises(BaseAppException, match="Invalid threshold method"):
        calculate_alerts("x", df, thresholds, {"instance_id_keys": ["instance_id"]}, n=2)


def test_equal_threshold_methods_treat_double_equals_as_equals():
    assert _all_meet_threshold([2.0], "=", 2.0) is True
    assert _all_meet_threshold([3.0], "=", 2.0) is False
    assert _all_meet_threshold([2.0], "==", 2.0) is True
    assert _all_meet_threshold([3.0], "==", 2.0) is False


def test_calculate_alerts_double_equals_triggers_like_equals():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "sw1"}, "values": [[1, "2"], [2, "2"]]},
        ]
    )
    ctx = {"instance_id_keys": ["instance_id"]}
    eq_alerts, eq_infos, eq_holds = calculate_alerts("x", df, [{"method": "=", "value": 2, "level": "critical"}], ctx, n=2)
    dbl_alerts, dbl_infos, dbl_holds = calculate_alerts("x", df, [{"method": "==", "value": 2, "level": "critical"}], ctx, n=2)
    assert len(eq_alerts) == 1
    assert eq_infos == []
    assert eq_holds == []
    assert [(item["level"], item["value"]) for item in dbl_alerts] == [(item["level"], item["value"]) for item in eq_alerts]
    assert dbl_infos == []
    assert dbl_holds == []


def test_dry_run_counts_double_equals_hits_like_equals():
    values = [2.0, 3.0]
    assert PolicyDryRunService._count_threshold_hits(values, [{"method": "=", "value": 2}]) == 1
    assert PolicyDryRunService._count_threshold_hits(values, [{"method": "==", "value": 2}]) == 1


def test_calculate_alerts_first_matching_threshold_wins():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "95"], [2, "96"]]},
        ]
    )
    thresholds = [
        {"method": ">", "value": 90, "level": "error"},
        {"method": ">", "value": 80, "level": "warning"},
    ]
    alerts, infos, holds = calculate_alerts("x", df, thresholds, {"instance_id_keys": ["instance_id"]}, n=2)
    assert len(alerts) == 1
    assert alerts[0]["level"] == "error"
    assert infos == []
    assert holds == []


def test_calculate_alerts_hysteresis_band_goes_to_hold():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "75"], [2, "72"]]},
        ]
    )
    thresholds = [{"method": ">", "value": 80, "level": "error"}]
    recovery = {"method": "<", "value": 70}
    alerts, infos, holds = calculate_alerts(
        "x",
        df,
        thresholds,
        {"instance_id_keys": ["instance_id"]},
        n=2,
        recovery_threshold=recovery,
    )
    assert alerts == []
    assert infos == []
    assert len(holds) == 1
    assert holds[0]["level"] == "hold"


def test_calculate_alerts_hysteresis_below_recovery_goes_to_info():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "60"], [2, "65"]]},
        ]
    )
    thresholds = [{"method": ">", "value": 80, "level": "error"}]
    recovery = {"method": "<", "value": 70}
    alerts, infos, holds = calculate_alerts(
        "x",
        df,
        thresholds,
        {"instance_id_keys": ["instance_id"]},
        n=2,
        recovery_threshold=recovery,
    )
    assert alerts == []
    assert holds == []
    assert len(infos) == 1


def test_calculate_alerts_hysteresis_above_trigger_still_alerts():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "90"], [2, "95"]]},
        ]
    )
    thresholds = [{"method": ">", "value": 80, "level": "error"}]
    recovery = {"method": "<", "value": 70}
    alerts, infos, holds = calculate_alerts(
        "x",
        df,
        thresholds,
        {"instance_id_keys": ["instance_id"]},
        n=2,
        recovery_threshold=recovery,
    )
    assert len(alerts) == 1
    assert infos == []
    assert holds == []


def test_calculate_alerts_without_recovery_threshold_matches_old_behavior():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "75"], [2, "72"]]},
        ]
    )
    thresholds = [{"method": ">", "value": 80, "level": "error"}]
    alerts, infos, holds = calculate_alerts("x", df, thresholds, {"instance_id_keys": ["instance_id"]}, n=2)
    assert alerts == []
    assert holds == []
    assert len(infos) == 1


def test_calculate_alerts_hysteresis_respects_trigger_count():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "90"], [2, "75"]]},
        ]
    )
    thresholds = [{"method": ">", "value": 80, "level": "error"}]
    recovery = {"method": "<", "value": 70}
    alerts, infos, holds = calculate_alerts(
        "x",
        df,
        thresholds,
        {"instance_id_keys": ["instance_id"]},
        n=2,
        recovery_threshold=recovery,
    )
    assert alerts == []
    assert infos == []
    assert len(holds) == 1


def test_calculate_alerts_renders_overlay_template_variables():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "40"], [2, "50"]]},
        ]
    )
    thresholds = [{"method": ">", "value": 10, "level": "error"}]
    ctx = {
        "instance_id_keys": ["instance_id"],
        "display_unit": "%",
        "source_display_unit": "MB",
        "overlay_current_map": {"('h1',)": 120.0},
        "overlay_baseline_map": {"('h1',)": 80.0},
        "instances_map": {"('h1',)": "主机1"},
    }
    alerts, _, _ = calculate_alerts("$value $current_value $baseline_value", df, thresholds, ctx, n=2)
    assert "50.00%" in alerts[0]["content"]
    assert "120.00MB" in alerts[0]["content"]
    assert "80.00MB" in alerts[0]["content"]


def test_timeleft_huge_finite_hours_from_near_zero_slope_does_not_trigger():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "10000000"]]},
        ]
    )
    thresholds = [{"method": "<", "value": 2, "level": "warning"}]
    alerts, infos, holds = calculate_alerts("x", df, thresholds, {"instance_id_keys": ["instance_id"]})
    assert alerts == []
    assert holds == []
    assert len(infos) == 1


def test_timeleft_zero_hours_when_target_below_water_triggers():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "0"]]},
        ]
    )
    thresholds = [{"method": "<", "value": 2, "level": "warning"}]
    alerts, infos, holds = calculate_alerts("x", df, thresholds, {"instance_id_keys": ["instance_id"]})
    assert infos == []
    assert holds == []
    assert len(alerts) == 1
    assert alerts[0]["value"] in (0, 0.0, "0")


def test_calculate_alerts_trigger_count_with_offset_style_points():
    df = vm_to_dataframe(
        [
            {"metric": {"instance_id": "h1"}, "values": [[1, "10"], [2, "60"]]},
        ]
    )
    thresholds = [{"method": ">", "value": 50, "level": "warning"}]
    alerts, infos, holds = calculate_alerts("x", df, thresholds, {"instance_id_keys": ["instance_id"]}, n=2)
    assert alerts == []
    assert holds == []
    assert len(infos) == 1
