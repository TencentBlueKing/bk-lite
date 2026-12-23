import math

import pytest

from apps.core.utils.numeric import float_or_default, int_or_default


@pytest.mark.parametrize("convert", [int_or_default, float_or_default])
@pytest.mark.parametrize("value", [None, "", "not numeric", {}, []])
def test_invalid_numeric_input_uses_only_the_callers_default(convert, value):
    assert convert(value) is None
    assert convert(value, -1) == -1
    assert convert(value, 0) == 0


@pytest.mark.parametrize("value", [True, False, 0, -1.9, "  +27 ", "1_000"])
def test_conversions_preserve_builtin_semantics(value):
    assert int_or_default(value, 9) == int(value)
    assert float_or_default(value, 9) == float(value)


def test_conversion_does_not_enforce_business_ranges_or_finiteness():
    assert int_or_default("2.5", 0) == 0
    assert float_or_default("2.5") == 2.5
    assert math.isnan(float_or_default("nan"))
    assert float_or_default("-inf") == -math.inf
    with pytest.raises(OverflowError):
        int_or_default(math.inf, 0)


@pytest.mark.parametrize("convert", [int_or_default, float_or_default])
def test_unexpected_conversion_failure_propagates_unchanged(convert):
    error = RuntimeError("conversion failed")

    class Value:
        def __int__(self):
            raise error

        def __float__(self):
            raise error

    with pytest.raises(RuntimeError) as caught:
        convert(Value(), 0)
    assert caught.value is error
