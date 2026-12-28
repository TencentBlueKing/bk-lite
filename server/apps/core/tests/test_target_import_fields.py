import pytest

from apps.core.utils.target_import_fields import TargetImportFields


@pytest.fixture
def fields():
    return TargetImportFields(lambda column, message: ValueError(f"「{column}」{message}"))


def test_seen_ids_only_record_positive_ids_and_normalize_leading_zeroes(fields):
    seen = set()
    assert fields.target_id("", seen) is None
    with pytest.raises(ValueError, match="目标编号必须是正整数"):
        fields.target_id("0", seen)
    assert fields.target_id("001", seen) == 1
    with pytest.raises(ValueError, match="表格内目标编号重复"):
        fields.target_id("1", seen)
    assert seen == {1}


def test_organization_order_ambiguity_and_write_scope(fields):
    names = {"ops": [1, 1], "infra": [2], "shared": [1, 2]}
    assert fields.organization_ids("infra, ops,infra", names, {1, 2}) == [2, 1]
    with pytest.raises(ValueError, match="组织名称不唯一"):
        fields.organization_ids("shared", names, None)
    with pytest.raises(ValueError, match="无权使用组织「ops」"):
        fields.organization_ids("infra,ops", names, {2})
    with pytest.raises(ValueError, match="所属组织必填"):
        fields.organization_ids("unknown,", names, None)


@pytest.mark.parametrize("raw", ["0", "-1", "65536", "1.0", ""])
def test_ports_must_be_positive_decimal_and_in_range(fields, raw):
    with pytest.raises(ValueError, match="「端口」端口必须是 1 到 65535 的整数"):
        fields.port(raw)
