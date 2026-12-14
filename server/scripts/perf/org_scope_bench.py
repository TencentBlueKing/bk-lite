#!/usr/bin/env python3
"""HTTP latency bench for org-scope list endpoints.

Does not import Django. Talks to an already-running API with urllib.

Cookie names match the console: current_team, include_children ("0" or "1").
Auth matches the web client: Authorization: Bearer <token>.

Do not run this against a live server from an agent unless asked.
Never prints the token.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

DEFAULT_TEAM_COOKIE = "current_team"
DEFAULT_INCLUDE_COOKIE = "include_children"
LOGIN_PATH = "/api/v1/core/api/login/"


@dataclass(frozen=True)
class EndpointSpec:
    name: str
    method: str
    path: str
    required_keys: tuple[str, ...] = ()
    body: dict[str, Any] | None = None
    skip_reason: str = ""


ENDPOINTS: tuple[EndpointSpec, ...] = (
    EndpointSpec("login_info", "GET", "/api/v1/core/api/login_info/"),
    EndpointSpec("group_tree", "GET", "/api/v1/system_mgmt/group/search_group_list/"),
    EndpointSpec("user_list", "GET", "/api/v1/system_mgmt/user/search_user_list/"),
    EndpointSpec("user_login_log", "GET", "/api/v1/system_mgmt/user_login_log/"),
    EndpointSpec("operation_log", "GET", "/api/v1/system_mgmt/operation_log/"),
    EndpointSpec(
        "cmdb_instances",
        "POST",
        "/api/v1/cmdb/api/instance/search/",
        required_keys=("model_id",),
        body={"page": 1, "page_size": 10},
        skip_reason="InstanceViewSet.search requires model_id; pass required-params.cmdb_instances.model_id",
    ),
    EndpointSpec(
        "monitor_instances",
        "GET",
        "/api/v1/monitor/api/monitor_instance/{monitor_object_id}/list/",
        required_keys=("monitor_object_id",),
        skip_reason="monitor_instance list is /{monitor_object_id}/list/; pass required-params.monitor_instances.monitor_object_id",
    ),
    EndpointSpec("alerts", "GET", "/api/v1/alerts/api/alerts/"),
    EndpointSpec("nodes", "POST", "/api/v1/node_mgmt/api/node/search/", body={}),
    EndpointSpec("job_targets", "GET", "/api/v1/job_mgmt/api/target/"),
)


@dataclass
class ServerTiming:
    durations: dict[str, float] = field(default_factory=dict)
    db_count: int | None = None


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    xs = sorted(values)
    if len(xs) == 1:
        return xs[0]
    rank = (len(xs) - 1) * (p / 100.0)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return xs[low]
    return xs[low] * (high - rank) + xs[high] * (rank - low)


def parse_server_timing(header: str | None) -> ServerTiming:
    parsed = ServerTiming()
    if not header:
        return parsed
    for raw_metric in header.split(","):
        parts = [p.strip() for p in raw_metric.split(";") if p.strip()]
        if not parts:
            continue
        name = parts[0]
        dur = None
        desc = None
        for param in parts[1:]:
            if "=" not in param:
                continue
            key, value = param.split("=", 1)
            key = key.strip().lower()
            value = value.strip().strip('"')
            if key == "dur":
                try:
                    dur = float(value)
                except ValueError:
                    dur = None
            elif key == "desc":
                desc = value
        if dur is not None:
            parsed.durations[name] = dur
        if name == "db" and desc:
            count = _db_count_from_desc(desc)
            if count is not None:
                parsed.db_count = count
    return parsed


def _db_count_from_desc(desc: str) -> int | None:
    text = desc.strip()
    if text.startswith("q="):
        text = text[2:]
    try:
        return int(text)
    except ValueError:
        return None


def _tree_node_count(nodes: list[Any]) -> int:
    total = 0
    for node in nodes:
        total += 1
        children = node.get("subGroups") if isinstance(node, dict) else None
        if isinstance(children, list):
            total += _tree_node_count(children)
    return total


def _list_count(value: Any) -> int | None:
    if not isinstance(value, list):
        return None
    if value and all(isinstance(item, dict) and "subGroups" in item for item in value):
        return _tree_node_count(value)
    return len(value)


def row_count_from_json(payload: Any) -> int | None:
    """条数按接口真实结构取。

    分页响应用 count/total。组织树没有 count，按 subGroups 递归计节点。
    login_info 用 group_list 长度（授权组织数），不用嵌套 group_tree。
    {result:false} 没有列表，返回 None。
    """
    if payload is None:
        return None
    if isinstance(payload, list):
        return _list_count(payload)
    if not isinstance(payload, dict):
        return None
    for key in ("count", "total"):
        value = payload.get(key)
        if isinstance(value, int):
            return value
    data = payload.get("data")
    if isinstance(data, list):
        return _list_count(data)
    if isinstance(data, dict):
        for key in ("count", "total"):
            value = data.get(key)
            if isinstance(value, int):
                return value
        for key in ("results", "items", "users", "list", "insts"):
            counted = _list_count(data.get(key))
            if counted is not None:
                return counted
        groups = data.get("group_list")
        if isinstance(groups, list):
            return len(groups)
        tree = data.get("group_tree")
        counted = _list_count(tree)
        if counted is not None:
            return counted
    for key in ("results", "items", "users"):
        counted = _list_count(payload.get(key))
        if counted is not None:
            return counted
    return None


def response_envelope(payload: Any) -> tuple[bool | None, str]:
    if not isinstance(payload, dict):
        return None, ""
    result = payload.get("result")
    message = payload.get("message")
    text = message if isinstance(message, str) else ""
    if isinstance(result, bool):
        return result, text
    return None, text


def _join_url(base: str, path: str) -> str:
    return base.rstrip("/") + path


def _cookie_header(team_name: str, team_value: str, include_name: str, include_value: str) -> str:
    return f"{team_name}={team_value}; {include_name}={include_value}"


def _load_json_map(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    raw = raw.strip()
    if raw.startswith("@"):
        with open(raw[1:], encoding="utf-8") as handle:
            loaded = json.load(handle)
    else:
        loaded = json.loads(raw)
    if not isinstance(loaded, dict):
        raise SystemExit("required-params must be a JSON object")
    return loaded


def _endpoint_params(required_params: dict[str, Any], name: str) -> dict[str, Any]:
    value = required_params.get(name, {})
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise SystemExit(f"required-params.{name} must be an object")
    return value


def _resolve_endpoint(spec: EndpointSpec, params: dict[str, Any]) -> tuple[str, dict[str, Any] | None, str | None]:
    missing = [key for key in spec.required_keys if params.get(key) in (None, "")]
    if missing:
        return spec.path, spec.body, spec.skip_reason or f"missing {', '.join(missing)}"
    path = spec.path.format(**{key: params[key] for key in spec.required_keys})
    body = dict(spec.body) if spec.body is not None else None
    if body is not None:
        for key in spec.required_keys:
            if "{" + key + "}" not in spec.path:
                body[key] = params[key]
        extra_body = params.get("body")
        if isinstance(extra_body, dict):
            body.update(extra_body)
        for key, value in params.items():
            if key in spec.required_keys or key == "body":
                continue
            body[key] = value
    return path, body, None


def _decode_json(raw: bytes) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def _extract_token(payload: Any) -> str | None:
    if not isinstance(payload, dict):
        return None
    data = payload.get("data")
    if isinstance(data, dict):
        token = data.get("token")
        if isinstance(token, str) and token:
            return token
    token = payload.get("token")
    if isinstance(token, str) and token:
        return token
    return None


def _request(
    url: str,
    method: str,
    token: str,
    cookie: str,
    body: dict[str, Any] | None,
    timeout: float,
) -> tuple[int, dict[str, str], bytes, float]:
    data = None
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "Cookie": cookie,
    }
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            header_map = {k.lower(): v for k, v in response.headers.items()}
            return int(response.status), header_map, raw, elapsed_ms
    except urllib.error.HTTPError as error:
        raw = error.read()
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        header_map = {k.lower(): v for k, v in error.headers.items()} if error.headers else {}
        return int(error.code), header_map, raw, elapsed_ms


def _login(base_url: str, username: str, password: str, domain: str, timeout: float) -> str:
    url = _join_url(base_url, LOGIN_PATH)
    payload = {"username": username, "password": password, "domain": domain}
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            status = int(response.status)
    except urllib.error.HTTPError as error:
        raise SystemExit(f"login failed with HTTP {error.code}") from None
    body = _decode_json(raw)
    token = _extract_token(body)
    if status >= 400 or not token:
        message = ""
        if isinstance(body, dict):
            message = str(body.get("message") or "")
        raise SystemExit(f"login did not return a token{': ' + message if message else ''}")
    return token


def _summarize_samples(samples: list[dict[str, Any]]) -> dict[str, Any]:
    elapsed = [s["elapsed_ms"] for s in samples]
    stage_values: dict[str, list[float]] = {}
    db_counts: list[int] = []
    row_counts: list[int] = []
    statuses: list[int] = []
    for sample in samples:
        statuses.append(sample["status"])
        timing: ServerTiming = sample["timing"]
        for name, dur in timing.durations.items():
            stage_values.setdefault(name, []).append(dur)
        if timing.db_count is not None:
            db_counts.append(timing.db_count)
        if sample["row_count"] is not None:
            row_counts.append(sample["row_count"])
    stage_p95 = {name: percentile(values, 95) for name, values in sorted(stage_values.items())}
    last = samples[-1] if samples else {}
    return {
        "n": len(samples),
        "p50_ms": percentile(elapsed, 50),
        "p95_ms": percentile(elapsed, 95),
        "max_ms": max(elapsed) if elapsed else None,
        "server_timing_p95_ms": stage_p95,
        "db_count_median": statistics.median(db_counts) if db_counts else None,
        "row_count_median": statistics.median(row_counts) if row_counts else None,
        "http_status_last": statuses[-1] if statuses else None,
        "result_last": last.get("result"),
        "message_last": last.get("message") or "",
    }


def _markdown_table(rows: list[dict[str, Any]]) -> str:
    headers = [
        "endpoint",
        "include_children",
        "skip",
        "http_status",
        "result",
        "message",
        "p50_ms",
        "p95_ms",
        "max_ms",
        "db_count_median",
        "row_count_median",
        "server_timing_p95",
    ]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        skip = row.get("skip") or ""
        timing = row.get("server_timing_p95_ms") or {}
        timing_text = ", ".join(f"{k}={v:.1f}" for k, v in timing.items()) if timing else ""
        cells = [
            str(row.get("name") or ""),
            str(row.get("include_children")),
            skip.replace("|", "/"),
            _fmt(row.get("http_status_last")),
            _fmt(row.get("result_last")),
            str(row.get("message_last") or "").replace("|", "/").replace("\n", " "),
            _fmt(row.get("p50_ms")),
            _fmt(row.get("p95_ms")),
            _fmt(row.get("max_ms")),
            _fmt(row.get("db_count_median")),
            _fmt(row.get("row_count_median")),
            timing_text.replace("|", "/"),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.1f}"
    return str(value)


def run_bench(args: argparse.Namespace) -> dict[str, Any]:
    token = args.token
    if args.login_username:
        password = args.login_password or os.environ.get("ORG_SCOPE_BENCH_PASSWORD")
        if not password:
            raise SystemExit("login requires --login-password or ORG_SCOPE_BENCH_PASSWORD")
        token = _login(args.base_url, args.login_username, password, args.login_domain, args.timeout)
    if not token:
        raise SystemExit("provide --token or --login-username")

    required_params = _load_json_map(args.required_params)
    include_values = ("0", "1")
    result_rows: list[dict[str, Any]] = []

    for spec in ENDPOINTS:
        params = _endpoint_params(required_params, spec.name)
        path, body, skip_reason = _resolve_endpoint(spec, params)
        for include in include_values:
            row: dict[str, Any] = {
                "name": spec.name,
                "method": spec.method,
                "path": path,
                "include_children": include,
            }
            if skip_reason:
                row["skip"] = skip_reason
                result_rows.append(row)
                continue
            cookie = _cookie_header(
                args.cookie_name_team,
                str(args.current_team),
                args.cookie_name_include_children,
                include,
            )
            url = _join_url(args.base_url, path)
            samples: list[dict[str, Any]] = []
            total_calls = args.warmup + args.rounds
            for index in range(total_calls):
                status, headers, raw, elapsed_ms = _request(url, spec.method, token, cookie, body, args.timeout)
                if index < args.warmup:
                    continue
                payload = _decode_json(raw)
                result_flag, message = response_envelope(payload)
                samples.append(
                    {
                        "status": status,
                        "elapsed_ms": elapsed_ms,
                        "timing": parse_server_timing(headers.get("server-timing")),
                        "row_count": row_count_from_json(payload),
                        "result": result_flag,
                        "message": message,
                    }
                )
            row.update(_summarize_samples(samples))
            result_rows.append(row)

    return {
        "base_url": args.base_url,
        "current_team": args.current_team,
        "rounds": args.rounds,
        "warmup": args.warmup,
        "endpoints": result_rows,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Org-scope list endpoint latency bench")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--token", default=os.environ.get("ORG_SCOPE_BENCH_TOKEN"))
    parser.add_argument("--login-username")
    parser.add_argument("--login-password")
    parser.add_argument("--login-domain", default="domain.com")
    parser.add_argument("--current-team", required=True)
    parser.add_argument("--rounds", type=int, default=30)
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--cookie-name-team", default=DEFAULT_TEAM_COOKIE)
    parser.add_argument("--cookie-name-include-children", default=DEFAULT_INCLUDE_COOKIE)
    parser.add_argument(
        "--required-params",
        help='JSON object or @path, e.g. {"cmdb_instances":{"model_id":"host"},"monitor_instances":{"monitor_object_id":"1"}}',
    )
    parser.add_argument("--json-out")
    parser.add_argument("--md-out")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = run_bench(args)
    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            handle.write(encoded)
            handle.write("\n")
    else:
        sys.stdout.write(encoded)
        sys.stdout.write("\n")
    if args.md_out:
        with open(args.md_out, "w", encoding="utf-8") as handle:
            handle.write(_markdown_table(report["endpoints"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
