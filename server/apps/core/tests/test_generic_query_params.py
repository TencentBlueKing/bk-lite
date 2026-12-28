from datetime import datetime

import pytest

from apps.core.utils.generic_query_params import QueryError, QueryParams


class SourceError(QueryError):
    pass


params = QueryParams(SourceError)


def test_page_validates_both_numbers_before_bounds_and_preserves_cause():
    with pytest.raises(SourceError, match="page_size 必须是整数") as failure:
        params.page(0, True, 20)
    assert isinstance(failure.value.__cause__, ValueError)
    assert failure.value.status == "failed"
    assert failure.value.message == str(failure.value)


def test_page_and_distribution_have_different_omission_rules():
    assert params.optional_page(None, "", 2) is None
    assert params.optional_page("1", "2", 2) == (1, 2)
    with pytest.raises(SourceError, match="必须同时填写"):
        params.optional_page("", "2", 2)
    assert params.distribution_limit("", "2", 2) == 2
    with pytest.raises(SourceError, match="不支持页码"):
        params.distribution_limit(1, "2", 2)
    with pytest.raises(SourceError, match="每页最多 1 条"):
        params.distribution_limit("", "2", 1)


def test_unused_fields_distinguish_false_and_zero_from_empty_containers():
    checks = [(value, name, ()) for value, name in [(False, "开关"), ([], "空列表"), (0, "数量"), ({}, "空对象")]]
    with pytest.raises(SourceError, match="^当前分析方式不支持开关、数量$"):
        params.reject_unused("count", checks)


def test_sort_checks_direction_before_field_and_trims_inputs():
    assert params.checked_sort(" ", None, {"id"}) is None
    assert params.checked_sort(" id ", " desc ", {"id"}) == ("id", True)
    with pytest.raises(SourceError, match="排序方式不受支持"):
        params.checked_sort("secret", "DESC", {"id"})
    with pytest.raises(SourceError, match="不支持的排序字段: secret"):
        params.checked_sort("secret", "asc", {"id"})


def test_time_range_uses_source_parser_for_both_endpoints():
    parse = datetime.fromisoformat
    start, end = "2026-01-01", "2026-01-02"
    assert params.time_range({"start": start, "end": end}, parse) == (parse(start), parse(end))
    with pytest.raises(SourceError, match="开始时间必须小于结束时间"):
        params.time_range([end, end], parse)
