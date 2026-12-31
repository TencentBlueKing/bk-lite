"""以当前目录下的 server 注册表为准，生成 OpenAPI 清单并检查增量。"""

import argparse
import ast
import hashlib
import inspect
import json
import os
import re
import sys
import textwrap
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft7Validator

PAGE_KEYS = {"count", "items", "page", "page_size"}


def named_fields(schema, prefix=""):
    for branch in schema.get("oneOf", []):
        yield from named_fields(branch, prefix)
    for name, field in schema.get("properties", {}).items():
        path = f"{prefix}.{name}" if prefix else name
        yield path, field
        yield from named_fields(field, path)
    if "items" in schema:
        yield from named_fields(schema["items"], prefix + "[]")
    extra = schema.get("additionalProperties")
    if isinstance(extra, dict):
        yield from named_fields(extra, prefix + ".*")


def paging_issues(request, data, mode):
    fields = request["properties"]
    output = data.get("oneOf", [data])[0].get("properties", {})
    if "data" in output and "items" in output["data"].get("properties", {}):
        output = output["data"]["properties"]
    if mode == "cursor" or "cursor" in fields:
        if "cursor" not in fields or "next_cursor" not in output:
            yield "游标分页缺少 cursor 或 next_cursor"
    elif mode == "page" or {"page", "page_size"} & fields.keys():
        missing = ({"page", "page_size"} - fields.keys()) | (PAGE_KEYS - output.keys())
        if missing:
            yield "分页缺少 " + ", ".join(sorted(missing))
    elif mode == "window":
        if not {"start", "end"} <= fields.keys():
            yield "时间窗口缺少 start 或 end"
    elif mode not in ("batch", "summary") and ("items" in output or data.get("type") == "array"):
        yield "集合缺少分页参数 page/page_size 或游标"


@lru_cache(maxsize=None)
def source_tree(obj):
    return ast.dump(ast.parse(textwrap.dedent(inspect.getsource(obj))))


def implementation_digest(ep):
    # 连同继承的校验方法与自定义嵌套字段一起比较。忽略框架实现和纯格式变化。
    sources = {source_tree(ep.func)}

    def collect(field):
        for cls in type(field).__mro__:
            if cls.__module__.startswith("apps."):
                sources.add(source_tree(cls))
        for child in getattr(field, "fields", {}).values():
            collect(child)
        child = getattr(field, "child", None)
        if child is not None:
            collect(child)

    collect(ep.serializer_class())
    return hashlib.sha256("\n".join(sorted(sources)).encode()).hexdigest()


def contract(ep):
    from apps.core.openapi.schema import serializer_to_schema, success_response_schema

    issues = []
    request = serializer_to_schema(ep.serializer_class)
    response = success_response_schema(ep.response_serializer_class) if ep.response_serializer_class else None
    data = response["properties"]["data"] if response else {}
    if not request.get("examples"):
        issues.append("缺少请求示例")
    for index, sample in enumerate(request.get("examples", [])):
        if not Draft7Validator(request).is_valid(sample) or not ep.serializer_class(data=sample).is_valid():
            issues.append(f"请求示例 {index + 1} 与声明不符")
    if not response:
        issues.append("缺少 response_schema")
    elif not data.get("examples"):
        issues.append("缺少响应示例")
    else:
        for index, sample in enumerate(data["examples"]):
            if response_errors(response, {"result": True, "data": sample}):
                issues.append(f"响应示例 {index + 1} 与声明不符")
    if not ep.summary.strip():
        issues.append("缺少接口用途")
    for label, schema in (("请求", request), ("响应", data)):
        for path, field in named_fields(schema):
            if not field.get("description", "").strip():
                issues.append(f"{label}.{path} 缺少说明")
    mode = getattr(ep.serializer_class, "pagination", "")
    issues.extend(paging_issues(request, data, mode))
    params = inspect.signature(ep.func).parameters
    if not any(p.kind == p.VAR_KEYWORD for p in params.values()):
        for name in request["properties"]:
            if ep.inject == "user_info" and name in ("team", "include_children"):
                continue
            if ep.param_map.get(name, name) not in params:
                issues.append(f"函数不接收 {name}")

    return {
        "summary": ep.summary,
        "request": request,
        "response": response,
        "permission": [ep.permission_app, ep.permission],
        "inject": ep.inject,
        "pagination": mode,
        "team_free": ep.team_free,
        "param_map": ep.param_map,
        "pass_caller": ep.pass_caller,
        "implementation": implementation_digest(ep),
        "issues": issues,
    }


def incompatibilities(old, new, path, request):
    if not old:
        return
    if not new or old.get("type") != new.get("type"):
        yield f"{path} 删除或类型改变"
        return
    for i, branch in enumerate(old.get("oneOf", [])):
        candidates = new.get("oneOf", [])
        yield from incompatibilities(branch, candidates[i] if i < len(candidates) else None, f"{path}.oneOf[{i}]", request)
    was = set(old.get("required", []))
    now = set(new.get("required", []))
    for key in sorted((now - was) if request else (was - now)):
        yield f"{path}.{key} 必填约束不兼容"
    for name, child in old.get("properties", {}).items():
        yield from incompatibilities(child, new.get("properties", {}).get(name), f"{path}.{name}", request)
    if "items" in old:
        yield from incompatibilities(old["items"], new.get("items"), path + "[]", request)
    if "additionalProperties" in old and isinstance(old["additionalProperties"], dict):
        extra = new.get("additionalProperties")
        yield from incompatibilities(old["additionalProperties"], extra if isinstance(extra, dict) else {}, path + ".*", request)
    if request:
        if old.get("default") != new.get("default") and "default" in old:
            yield f"{path} 默认值变化"
        if "enum" in new and ("enum" not in old or not set(old["enum"]) <= set(new["enum"])):
            yield f"{path} 枚举收紧"
        for key in ("minimum", "minLength", "minItems", "maximum", "maxLength", "maxItems"):
            if key in new and (key not in old or (new[key] > old[key] if key.startswith("min") else new[key] < old[key])):
                yield f"{path} {key} 收紧"


# 经确认直接退役的路径与替代操作，见 docs/openapi-gateway/openapi-gateway.md 的趋势调用方与退役。
RETIRED_ENDPOINTS = {"GET monitor/metrics/trend": "GET monitor/metrics/history"}


def differences(base, current, affected=()):
    failures = {}
    for key in sorted(base.keys() | current.keys() | set(affected)):
        replacement = RETIRED_ENDPOINTS.get(key)
        if replacement and key in current:
            failures[key] = [f"已下线接口不得重新注册，请使用 {replacement}"]
            continue
        if key not in current:
            if key in base and replacement in current and not current[replacement]["issues"]:
                continue
            failures[key] = ["接口已删除或未注册，请核实弃用公告和迁移记录"]
            continue
        before, after = base.get(key, {}), current[key]
        if before == after and key not in affected:
            continue
        errors = list(after["issues"])
        if before and any(before.get(attr) != after.get(attr) for attr in ("inject", "team_free", "permission")):
            errors.append("身份注入、组织口径或权限位变化，请核实兼容性")
        for side in ("request", "response"):
            for error in incompatibilities(before.get(side), after[side], side, side == "request"):
                field = error.split(" ", 1)[0].removeprefix("request.")
                # 原函数不接收此参数，旧请求必然抛 TypeError，修复时允许给首次可用的批量参数设上限。
                if error.endswith(" maxItems 收紧") and f"函数不接收 {field}" in before.get("issues", []):
                    continue
                errors.append(error)
        if errors:
            failures[key] = errors
    return failures


def response_errors(schema, body, payload=None):
    errors = [f"{error.json_path} 不符合 {error.validator}" for error in Draft7Validator(schema).iter_errors(body)]
    data = body.get("data") if isinstance(body, dict) else None
    if isinstance(data, dict) and isinstance(data.get("data"), dict) and "items" in data["data"]:
        data = data["data"]
    if payload and ({"page", "page_size"} & payload.keys()) and "cursor" not in payload:
        if not isinstance(data, dict) or ("next_cursor" not in data and not PAGE_KEYS.issubset(data)):
            errors.append("显式分页请求未返回分页对象")
    if isinstance(data, dict) and isinstance(data.get("items"), list) and all(type(data.get(key)) is int for key in ("page", "page_size", "count")):
        if not 1 <= data["page_size"] <= 500 or len(data["items"]) > data["page_size"]:
            errors.append("每页条数超过 page_size 或 page_size 越界")
        if data["page"] < 1 or data["count"] < len(data["items"]):
            errors.append("页码或总数错误")
    return errors


def snapshot():
    from apps.core.openapi.catalog import build_docs_catalog
    from apps.core.openapi.registry import default_registry
    from apps.core.openapi.token_scope import endpoint_key

    with patch("apps.core.openapi.renderer.get_external_catalog", return_value=[]):
        docs = build_docs_catalog()["services"]
    entries = [e for service in docs for e in service["endpoints"]]
    published = {endpoint_key(e["method"], e["path"]): e for e in entries}
    if len(entries) != len(published):
        raise ValueError("目录包含重复的请求方法与路径")
    result = {}
    for ep in default_registry.endpoints():
        key = endpoint_key(ep.method, ep.path)
        result[key] = contract(ep)
        if key not in published:
            result[key]["issues"].append("未进入 _docs")
        elif any(published[key][side + "_schema"] != result[key][side] for side in ("request", "response")):
            result[key]["issues"].append("目录字段与注册声明不符")
    if published.keys() - result.keys():
        raise ValueError("目录含未注册接口")
    return dict(sorted(result.items()))


def category(key, row):
    fields = row["request"]["properties"]
    if row["pagination"] == "batch":
        return "批量回执"
    if "cursor" in fields:
        return "游标查询"
    if "page" in fields:
        return "分页查询"
    if row["pagination"] == "window" or {"start", "end"} <= fields.keys():
        return "时间窗口"
    if row["pagination"] == "summary":
        return "限定统计"
    if key.startswith("GET ") or key == "POST job-mgmt/script":
        return "详情或状态"
    if "preview" in key:
        return "预览"
    if "async" in key:
        return "异步执行"
    return "业务操作"


def inventory(current, baseline):
    from apps.core.openapi.opspilot_builtin_scope import OPSPILOT_BUILTIN_ENDPOINTS
    from apps.core.openapi.tests.tenant_coverage import TENANT_ISOLATION_COVERAGE

    lines = [
        "# 统一网关接口清单",
        "",
        f"本地注册 {len(current)} 项。以方法和完整相对路径区分，同名读写分别验收。旧列统计目标分支的结构检查问题数。",
        "批次 3 为监控试点，4A 为高风险操作和执行类模块，4B 为其余查询，5 为趋势迁移。",
        "责任模块取自路径首段。内置名单表示 OpsPilot 有调用资格，实际调用人、外部服务和评审结论须另查。风险与验收要求见仓库 docs/openapi-gateway/openapi-gateway.md。",
        "",
        "| 方法和路径 | 用途 | 类型 | 批次 | 权限位 | 内置名单 | 租户用例数 | 旧问题 | 本次结构检查 |",
        "| --- | --- | --- | --- | --- | --- | ---: | ---: | --- |",
    ]
    for key, row in current.items():
        path = key.split()[1]
        module = path.split("/")[0]
        if path == "monitor/metrics/history":
            batch = "5"
        elif path.startswith("monitor/") and (path.endswith("/condition-metrics") or path == "monitor/metrics/range"):
            batch = "3"
        elif module in {"job-mgmt", "node", "workflow", "patch-mgmt", "system-mgmt"} or not key.startswith("GET "):
            batch = "4A"
        else:
            batch = "4B"
        old = str(len(baseline[key]["issues"])) if key in baseline else "新增"
        permission = "/".join(filter(None, row["permission"])) or "未声明，核查业务授权"
        result = "、".join(row["issues"]) or "通过"
        enabled = "是" if key in OPSPILOT_BUILTIN_ENDPOINTS else "否"
        tests = len(TENANT_ISOLATION_COVERAGE.get(key, ()))
        summary = row["summary"].split("（组织口径")[0].replace("|", "／").replace("\n", " ")
        lines.append(f"| `{key}` | {summary} | {category(key, row)} | {batch} | {permission} | {enabled} | {tests} | {old} | {result} |")
    return "\n".join(lines) + "\n"


def declared_impact(description):
    """只接受规范接口键，避免把 PR 正文当作命令或输出到日志。"""
    pattern = r"OpenAPI-Affects: ((?:GET|POST|PUT|DELETE) [a-z][a-z0-9-]*/[a-zA-Z0-9_./-]+)"
    return [m[1] for line in description.splitlines() if (m := re.fullmatch(pattern, line.strip()))]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--inventory", type=Path, help="生成按请求方法和路径分组的评审清单")
    parser.add_argument("--base", type=Path)
    parser.add_argument("--affected", action="append", default=[], help="补充指定受业务逻辑变更影响的 METHOD path")
    parser.add_argument("--changed", type=Path, help="输出需执行响应验证的接口")
    args = parser.parse_args()
    event = os.environ.get("GITHUB_EVENT_PATH")
    if args.base and event:
        description = json.loads(Path(event).read_text(encoding="utf-8")).get("pull_request", {}).get("body")
        args.affected.extend(declared_impact(description or ""))
    sys.path.insert(0, str(Path.cwd()))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "settings")
    import django

    django.setup()
    current = snapshot()
    if args.inventory:
        baseline = json.loads(args.base.read_text(encoding="utf-8")) if args.base else {}
        args.inventory.write_text(inventory(current, baseline), encoding="utf-8")
    if args.snapshot:
        args.snapshot.write_text(json.dumps(current, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    if args.base:
        base = json.loads(args.base.read_text(encoding="utf-8"))
        changed = [k for k, v in current.items() if base.get(k) != v or k in args.affected]
        if args.changed:
            args.changed.write_text(json.dumps(changed), encoding="utf-8")
        failures = differences(base, current, args.affected)
        print(f"新增或修改 {len(changed)} 个接口，{len(failures)} 个未通过")
        for key, errors in failures.items():
            print(key, "；".join(errors))
        return int(bool(failures))
    for key, row in current.items():
        print(key, "；".join(row["issues"]) or "结构检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
