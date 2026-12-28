"""Evaluate a stored CMDB FilterItem query_list against one instance dict."""


def instance_matches_query_list(instance, query_list):
    items = [item for item in (query_list or []) if isinstance(item, dict) and item.get("field") and item.get("type")]
    if not items:
        return False
    return all(_match_item(instance or {}, item) for item in items)


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def _is_empty(value):
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, (list, tuple, set, dict)):
        return len(value) == 0
    return False


def _to_number(value):
    if value is None or value is False:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        text = str(value).strip()
        if not text:
            return None
        if "." in text:
            return float(text)
        return int(text)
    except (TypeError, ValueError):
        return None


def _to_text(value):
    if value is None:
        return ""
    return str(value)


def _texts(value):
    return [_to_text(item) for item in _as_list(value)]


def _match_item(instance, item):
    field = item.get("field")
    op = item.get("type")
    actual = instance.get(field)
    expected = item.get("value")
    if op == "empty":
        return _is_empty(actual)
    if op == "not_empty":
        return not _is_empty(actual)
    if op == "str=":
        return _to_text(actual) == _to_text(expected)
    if op == "str<>":
        return _to_text(actual) != _to_text(expected)
    if op == "str*":
        return _to_text(expected) != "" and _to_text(expected) in _to_text(actual)
    if op == "str!*":
        return _to_text(expected) not in _to_text(actual)
    if op == "str[]":
        return _to_text(actual) in set(_texts(expected))
    if op in ("int=", "int<>", "int>", "int<", "int>=", "int<="):
        left = _to_number(actual)
        right = _to_number(expected)
        if left is None or right is None:
            return False
        if op == "int=":
            return left == right
        if op == "int<>":
            return left != right
        if op == "int>":
            return left > right
        if op == "int<":
            return left < right
        if op == "int>=":
            return left >= right
        return left <= right
    if op == "bool":
        return bool(actual) is bool(expected)
    if op == "time":
        text = _to_text(actual)
        start = _to_text(item.get("start"))
        end = _to_text(item.get("end"))
        if not text or not start or not end:
            return False
        return start <= text <= end
    if op == "time<":
        return _to_text(actual) != "" and _to_text(actual) < _to_text(expected)
    if op == "time>":
        return _to_text(actual) != "" and _to_text(actual) > _to_text(expected)
    if op in ("list[]", "user[]"):
        wanted = set(_texts(expected))
        return any(text in wanted for text in _texts(actual))
    if op == "list_any[]":
        wanted = set(_texts(expected))
        return any(text in wanted for text in _texts(actual))
    if op == "list_none[]":
        wanted = set(_texts(expected))
        return not any(text in wanted for text in _texts(actual))
    return False
