def pick_attrs(source: object, *fields: str) -> dict:
    """按声明顺序读取显式列出的属性，保留原值及缺失属性异常。"""
    return {field: getattr(source, field) for field in fields}
