"""保留本轮授权趋势明细，模型只接收覆盖统计与少量样例。"""

import csv
import json
import re
from datetime import UTC, datetime
from io import StringIO

from apps.monitor.services.metric_trend_summary import MAX_TREND_ROWS, MIN_SLOPE_PER_DAY
from apps.opspilot.metis.llm.tools.resident_builtins import looks_like_attachment_file_task
from apps.opspilot.metis.llm.tools.rpc_identity import configurable_from_config, resolve_rpc_user_info
from apps.opspilot.services.attachment_verification import MAX_FILE_BYTES

_STATS = (
    "instance_count",
    "analyzed_count",
    "missing_count",
    "partial",
    "scanned_series",
    "hit_count",
    "risk_host_count",
    "truncated",
    "omitted_count",
    "threshold",
    "lookback_days",
    "horizon_days",
    "as_of",
    "sample_step",
    "monitor_obj_id",
    "metric",
)


def chat_trend_summary(data):
    """覆盖和方向按全部可分析分区统计，模型只接收有界明细。"""
    rows = data["rows"]
    shown = [row for row in rows[:MAX_TREND_ROWS] if len(json.dumps(row)) <= 512]
    rising = sum(row["slope_per_day"] > MIN_SLOPE_PER_DAY for row in rows)
    falling = sum(row["slope_per_day"] < -MIN_SLOPE_PER_DAY for row in rows)
    omitted = len(rows) - len(shown)
    return {
        **{key: data[key] for key in _STATS if key in data},
        "rising_series": rising,
        "falling_series": falling,
        "stable_series": len(rows) - rising - falling,
        "rows": shown,
        "truncated": omitted > 0,
        "omitted_count": omitted,
        "skipped_count": len(data.get("skipped_instance_ids", ())),
        "incomplete_count": len(data["incomplete_ids"]),
        "note": "按最近样本和历史斜率线性估算。缺数或样本不足的目标风险未知，省略的明细不能按无风险处理。",
    }


class TrendReportStore:
    """由宿主按轮次创建，浅复制工具配置时保留同一个实例。"""

    def __init__(self, question: str):
        self.enabled = looks_like_attachment_file_task(question)
        self.monitoring = bool(re.search(r"监控|主机|磁盘|分区|容量|指标|磁碟|内存|monitor|disk|host|cpu|memory", question or "", re.IGNORECASE))
        self.compare_thresholds = bool(re.search(r"比较|对比|多个阈值|分档|分级|compare|\d+\s*[%％].*\d+\s*[%％]", question or "", re.IGNORECASE))
        self.disk_full = bool(re.search(r"爆满|耗尽|用尽|用完|满盘|disk full", question or "", re.IGNORECASE)) and not re.search(
            r"[0-9]\s*[%％]|阈值|预警|threshold", question or "", re.IGNORECASE
        )
        self.caller = None
        self.entries = {}
        self.history_scopes = {}
        self.remaining = MAX_FILE_BYTES

    def _key(self, params):
        fields = {"lookback_days": 14, "horizon_days": 7, "threshold": 100, **params}
        if not self.compare_thresholds:
            fields.pop("threshold")
            fields.pop("lookback_days")
        if not fields.get("instance_ids"):
            fields.pop("instance_ids", None)
        return json.dumps(fields, sort_keys=True, ensure_ascii=False)

    def already_covered(self, params):
        return self._key(params) in self.entries

    def _store(self, caller, entries, key, params, data):
        if self.caller is not None and self.caller != caller:
            raise ValueError("趋势查询的执行身份已改变。")
        if key not in entries:
            size = len(json.dumps(data, ensure_ascii=False).encode("utf-8"))
            if size > self.remaining:
                raise ValueError("趋势报告明细已超过本轮容量，请缩小范围。")
            self.remaining -= size
            self.caller = caller
            entries[key] = {**data, "monitor_obj_id": int(params["monitor_obj_id"]), "metric": params["metric"]}
        return entries[key]

    def remember_history(self, caller, params, data):
        """按网关实际返回的实例复核下载权限，不保留原始点或生成趋势附录。"""
        ids = [item["instance_id"] for item in data["items"]]
        partial = bool(data.get("skipped_instance_ids")) or any(not any(s.get("points") for s in item["series"]) for item in data["items"])
        scope = {"authorized_ids": ids, "instance_count": len(ids), "partial": partial}
        key = (int(params["monitor_obj_id"]), params["metric"], tuple(ids), partial)
        self._store(caller, self.history_scopes, key, params, scope)

    def remember(self, caller, params, data):
        stored = self._store(caller, self.entries, self._key(params), params, data)
        return {
            **{k: stored[k] for k in _STATS if k in stored},
            "rows": [row for row in stored["rows"][:3] if len(json.dumps(row)) <= 512],
            "retained_count": len(stored["rows"]),
            "skipped_count": len(stored.get("skipped_instance_ids", ())),
            "incomplete_count": len(stored["incomplete_ids"]),
            "note": (
                f"已分析 {stored['analyzed_count']}/{stored['instance_count']} 个实例，缺少有效样本 {stored['missing_count']} 个。"
                f"有效序列 {stored['scanned_series']} 条，风险序列 {stored['hit_count']} 条。"
                "rows 仅展示风险样例，retained_count 仅统计保留的风险明细。系统自动将风险明细与缺数清单写入报告，不要重复抄写或切换阈值补数。"
            ),
        }


def active_store(config) -> TrendReportStore | None:
    store = configurable_from_config(config).get("trend_report_store")
    if isinstance(store, TrendReportStore) and store.enabled:
        return store
    return None


def trend_report_prompt(store: TrendReportStore) -> str:
    if not store.enabled or not store.monitoring:
        return ""
    return (
        "生成监控趋势报告时，先用 monitor/objects 确认对象，再用 monitor/metrics 的 monitor_object_id 和 keyword 查指标名称。"
        "跨天趋势用 openapi_http GET monitor/metrics/history，body 填 monitor_obj_id 和 metric（指标名称）。"
        "报告模式下工具自动填写 start、end、step 和分页参数，在本地用可选参数 lookback_days、horizon_days、threshold 计算趋势。"
        "全量分析省略 instance_ids，同一对象和指标一次查询即可。磁盘使用率耗尽以 100% 为准，预警阈值另行说明。"
        "磁盘空间用 disk_used_percent，未要求 inode 时无需查询 inode。不要改回看窗口、阈值或用 range 查询补明细。按覆盖数与缺口说明结论，样本不足不能认定无风险。"
        "报告内容写摘要与建议，生成工具自动附明细，直接传正文，不走沙箱直传。"
    )


def _entries(config):
    store = active_store(config)
    if not store or not (store.entries or store.history_scopes):
        return []
    if resolve_rpc_user_info(config, "趋势报告") != store.caller:
        raise ValueError("当前身份不能使用此轮趋势明细。")
    return list(store.entries.values())


def report_coverage(config, *, trends_only=False) -> dict | None:
    store = active_store(config)
    if not store:
        return None
    scopes = [{k: item[k] for k in (*_STATS, "authorized_ids") if k in item} for item in _entries(config)]
    if not trends_only:
        scopes.extend(store.history_scopes.values())
    if not scopes:
        return None
    if len(scopes) == 1:
        return scopes[0]
    return {"partial": any(scope["partial"] for scope in scopes), "scopes": scopes}


def can_access_report(user, team_id, include_children, coverage) -> bool:
    from apps.monitor.nats.monitor import _get_authorized_instance_queryset, _get_monitor_instance_permission

    if not isinstance(coverage, dict) or not coverage:
        return False
    permission = getattr(user, "permission", {})
    if not (
        getattr(user, "is_superuser", False)
        or "monitor--admin" in (getattr(user, "roles", None) or ())
        or (isinstance(permission, dict) and "view_list-View" in (permission.get("monitor") or ()))
    ):
        return False
    actor = {"user": user, "team": team_id, "include_children": include_children}
    scopes = coverage.get("scopes", [coverage])
    if not isinstance(scopes, list) or not scopes:
        return False
    for scope in scopes:
        if not isinstance(scope, dict) or not scope.get("monitor_obj_id") or not isinstance(scope.get("authorized_ids"), list):
            return False
        selected = scope["authorized_ids"]
        if len(selected) != scope.get("instance_count"):
            return False
        rules, error = _get_monitor_instance_permission(scope["monitor_obj_id"], actor)
        if error or not rules:
            return False
        allowed = _get_authorized_instance_queryset(rules).filter(monitor_object_id=scope["monitor_obj_id"], is_deleted=False, id__in=selected)
        if allowed.values("id").distinct().count() != len(selected):
            return False
    return True


def _report_tables(data):
    ts = datetime.fromtimestamp(data["as_of"], UTC).strftime("%Y-%m-%d %H:%M UTC") if data.get("as_of") else ""
    status = "部分完成" if data["partial"] else "完成"
    if not data["analyzed_count"]:
        status += "，无有效数据，无法判断风险"
    yield [
        ["指标趋势", data["metric"]],
        ["覆盖状态", status],
        ["数据截止", ts],
        ["采样间隔", data.get("sample_step", "未提供")],
        ["回看与预测", f"{data.get('lookback_days', 14)} 天历史，预测未来 {data['horizon_days']} 天"],
        ["阈值", data["threshold"]],
        ["授权实例", data["instance_count"]],
        ["已分析实例", data["analyzed_count"]],
        ["缺少有效样本", data["missing_count"]],
        ["有效序列", data["scanned_series"]],
        ["风险实例", data["risk_host_count"]],
        ["风险序列", data["hit_count"]],
        ["省略的风险明细", data["omitted_count"]],
    ]
    if data["rows"]:
        risks = [["实例", "挂载点", "设备", "文件系统", "当前值", "每日变化", "达到阈值"]]
        for hit in data["rows"]:
            labels = hit["labels"]
            days = hit["days_to_threshold"]
            when = "已达到" if hit["current"] >= data["threshold"] else (f"{days} 天后" if days else "不足 0.01 天")
            risks.append(
                [
                    hit["instance_id"],
                    labels.get("path", ""),
                    labels.get("device", ""),
                    labels.get("fstype", ""),
                    hit["current"],
                    hit["slope_per_day"],
                    when,
                ]
            )
        yield risks
    gaps = [["实例", "缺失范围"]]
    for key, reason in (("missing_ids", "缺少有效样本"), ("incomplete_ids", "部分序列样本不足"), ("skipped_instance_ids", "未识别或无权限")):
        gaps.extend([host, reason] for host in data.get(key, ()))
    if len(gaps) > 1:
        yield gaps


def _cell(value):
    return re.sub(r"[\x00-\x1f]", " ", str(value)).translate(str.maketrans({"|": "｜", "[": "［", "]": "］", "`": "｀", "*": "＊"}))


def report_content(config, content: str | list[str], file_type: str) -> str | list[str]:
    if file_type not in {"docx", "pdf", "pptx", "xlsx"}:
        return content
    entries = _entries(config)
    if not entries:
        return content
    output = StringIO()
    for data in entries:
        if file_type != "xlsx":
            output.write(f"\n\n## 指标趋势核对表（{_cell(data['metric'])}）\n")
        for table in _report_tables(data):
            if file_type == "xlsx":
                csv.writer(output).writerows(table)
                continue
            output.write("\n")
            for index, row in enumerate(table):
                output.write("|" + "|".join(_cell(value) for value in row) + "|\n")
                if index == 0:
                    output.write("|" + "---|" * len(row) + "\n")
    if isinstance(content, list):
        return [*content, output.getvalue().strip()]
    return content.rstrip() + "\n" + output.getvalue()
