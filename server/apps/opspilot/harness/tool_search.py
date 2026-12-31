"""当前授权目录的 BM25 索引，仅索引工具和参数的公开说明。"""

import json
import math
import re
from collections import Counter, defaultdict

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_HAN = re.compile(r"([\u3400-\u9fff]+)")


def _terms(text):
    if not isinstance(text, str):
        return
    for i, part in enumerate(_HAN.split(text)):
        if i % 2:
            # 中文按相邻双字切分，允许长句命中短语，避免单字误匹配。
            for j in range(len(part) - 1):
                yield part[j : j + 2]
        else:
            yield from re.findall(r"[^\W_]+", _CAMEL.sub(" ", part).casefold())


def _parameter_terms(schema):
    if not isinstance(schema, dict):
        return
    yield from _terms(schema.get("description"))
    for field in ("properties", "$defs", "definitions"):
        children = schema.get(field)
        if isinstance(children, dict):
            for name, child in children.items():
                if field == "properties":
                    yield from _terms(name)
                yield from _parameter_terms(child)
    for field in ("items", "additionalProperties", "anyOf", "oneOf", "allOf", "prefixItems"):
        child = schema.get(field)
        if isinstance(child, (dict, list)):
            for item in child if isinstance(child, list) else [child]:
                yield from _parameter_terms(item)


class ToolIndex:
    def __init__(self, catalog: dict[str, dict]):
        self._names = tuple(catalog)
        documents = {}
        frequency = Counter()
        for name, spec in catalog.items():
            counts = Counter(_terms(name))
            counts.update(_terms(spec.get("module")))
            counts.update(_terms(spec.get("description")))
            counts.update(_parameter_terms(spec.get("parameters")))
            documents[name] = counts
            frequency.update(counts.keys())

        # 当前任务的目录不变，预先计算各词在每个工具上的 BM25 得分。
        size = len(documents)
        average = sum(counts.total() for counts in documents.values()) / max(size, 1) or 1
        k1, b = 1.2, 0.75
        self._scores = defaultdict(dict)
        for name, counts in documents.items():
            norm = k1 * (1 - b + b * counts.total() / average)
            for term, count in counts.items():
                idf = math.log((size + 1) / (frequency[term] + 0.5))
                self._scores[term][name] = idf * count * (k1 + 1) / (count + norm)

    def search(self, query: str) -> list[str]:
        query = query.strip()
        if not query:
            return list(self._names)
        scores = Counter()
        for term in dict.fromkeys(_terms(query)):
            scores.update(self._scores.get(term, {}))
        exact = query.casefold()
        matches = [name for name in self._names if name in scores or name.casefold() == exact]
        return sorted(matches, key=lambda name: (name.casefold() == exact, scores[name]), reverse=True)


def _public_schema(schema):
    if not isinstance(schema, dict):
        return {}
    # 只返回请求字段的约束和说明。默认值、示例和额外元数据不进入工具检索结果。
    fields = ("type", "description", "required", "enum", "format", "pattern", "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems")
    result = {key: schema[key] for key in fields if key in schema}
    if isinstance(schema.get("properties"), dict):
        result["properties"] = {key: _public_schema(value) for key, value in schema["properties"].items()}
    if isinstance(schema.get("items"), dict):
        result["items"] = _public_schema(schema["items"])
    for key in ("oneOf", "anyOf", "allOf"):
        if isinstance(schema.get(key), list):
            result[key] = [_public_schema(value) for value in schema[key]]
    return result


def _example_fields(source, schema):
    """只提取已发布请求示例中的字段组合，不把示例值、额外键或默认值带入上下文。"""
    properties = schema.get("properties", {})
    required = set(schema.get("required", []))
    groups = []
    for sample in source.get("examples") or ():
        if not isinstance(sample, dict) or not required <= sample.keys() <= properties.keys():
            continue
        fields = [key for key in properties if key in sample]
        if fields and fields not in groups:
            groups.append(fields)
    return groups


class EndpointIndex:
    """每个接口作为一个检索条目，命中只激活统一 HTTP 工具。"""

    def __init__(self, catalog, rows):
        self.endpoints = {}
        search = dict(catalog)
        for row in rows:
            key = f"{row['method']} {row['path']}"
            schema = _public_schema(row["request_schema"])
            self.endpoints[key] = {"method": row["method"], "path": row["path"], "summary": row["summary"], "request_schema": schema}
            groups = _example_fields(row["request_schema"], schema)
            if len(groups) > 1:
                self.endpoints[key]["example_fields"] = groups
            search[key] = {"description": row["summary"], "parameters": schema}
        self.index = ToolIndex(search)

    def search(self, query):
        matches = self.index.search(query)
        path = query.strip().casefold()
        if matches and matches[0] in self.endpoints and matches[0].casefold() == path:
            return matches[:1]
        return sorted(matches, key=lambda key: key in self.endpoints and self.endpoints[key]["path"].casefold() == path, reverse=True)

    def page(self, keys):
        # 以单条消息默认预算的字符数限制接口定义，避免一次检索回填整个目录。
        remaining = 4000
        rows = []
        names = []
        for key in keys:
            if key not in self.endpoints:
                names.append(key)
                continue
            row = self.endpoints[key]
            size = len(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            if size > remaining and "example_fields" in row:
                row = {key: value for key, value in row.items() if key != "example_fields"}
                size = len(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            if size > remaining:
                if rows:
                    break
                row = {k: row[k] for k in ("method", "path", "summary")}
                row["summary"] = row["summary"][: remaining // 2]
                row["schema_truncated"] = True
                remaining = 0
            else:
                remaining -= size
            rows.append(row)
            names.append("openapi_http")
        return names, rows
