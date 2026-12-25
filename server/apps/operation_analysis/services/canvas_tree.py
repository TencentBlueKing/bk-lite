from collections.abc import Iterator


def iter_canvas_dicts(value) -> Iterator[dict]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from iter_canvas_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_canvas_dicts(child)
