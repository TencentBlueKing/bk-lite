from collections.abc import Mapping


def pick_attrs(source: object, *fields: str) -> dict:
    """按声明顺序读取显式列出的属性，保留原值及缺失属性异常。"""
    return {field: getattr(source, field) for field in fields}


def pick_items(source: Mapping, *fields: str) -> dict:
    """按声明顺序取必填字段，缺失时保留原下标访问异常。"""
    return {field: source[field] for field in fields}


def pick_optional_items(source: Mapping, *fields: str) -> dict:
    """按声明顺序调用 get，保留缺失字段的键及其 None 值。"""
    return {field: source.get(field) for field in fields}
