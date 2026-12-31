"""Read gateway pages, plan monitoring queries and create an Excel report in this workspace."""

import argparse
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from statistics import fmean

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

BASE = Path(__file__).resolve().parents[1]
RES = BASE / "resources"
GROUPS = ["扩容", "缩容", "扩缩容", "保持现状", "持续观察"]
KEYS = ("cpu", "mem", "disk")
NAMES = ("CPU", "内存", "磁盘")


class Stop(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise Stop(message)


def unique(items):
    require(len(dict(items)) == len(items), "策略存在重复键")
    return dict(items)


def merge_config(a, b):
    require(type(b) == dict and b.keys() <= a.keys(), "配置结构或变量名有误")
    for k, v in b.items():
        if isinstance(a[k], dict):
            merge_config(a[k], v)
        else:
            require(type(v) == type(a[k]) or (type(a[k]) == float and type(v) == int), "配置类型错误 " + k)
            a[k] = v


def resources():
    path = RES / "defaults.json"
    require(path.is_file() and not path.is_symlink(), "缺少默认配置")
    cfg = json.loads(path.read_bytes(), object_pairs_hook=unique)
    raw = os.environ.get("CAPACITY_CONFIG")
    if raw and raw.strip():
        try:
            merge_config(cfg, json.loads(raw, object_pairs_hook=unique))
        except json.JSONDecodeError:
            raise Stop("CAPACITY_CONFIG 不是有效 JSON")
    require(not cfg["require_database_flag"] or cfg["protect_database"], "要求数据库标识时应开启保护")
    require(1 <= cfg["days"] <= 366 and cfg["memory_unit"] in ("GiB", "MiB", "B"), "默认天数或内存单位错误")
    require(re.fullmatch(r"[\w .-]{1,32}", cfg["profile"]) and cfg["profile"].strip(), "策略名称有误")
    for k in KEYS[:2]:
        p = cfg[k]
        require(
            0 <= p["low"] < p["high"] <= 100 and 0 < p["retain"] < 1 and 1 <= p["floor"] <= 1048576 and 1 <= p["add"] <= 1048576,
            k + " 阈值、保留比例或步长无效",
        )
    for key in ("fields", "metrics", "relations"):
        vals = list(cfg[key].values())
        require(
            len(set(vals)) == len(vals) and all(re.fullmatch(r"[A-Za-z_][A-Za-z_0-9.:-]{0,100}", v) for v in vals),
            key + " 标识无效或重复",
        )
    require(re.fullmatch(r"[\w .-]{1,60}", cfg["object"]) and cfg["object"].strip(), "监控对象无效")
    for key in ("protect_sizes", "exclude", "strict_clouds"):
        require(all(type(x) == str and x and x.strip() == x for x in cfg[key]), key + " 元素应为非空文本")
    require(all(re.fullmatch(r"[1-9]\d*C[1-9]\d*G", v) for v in cfg["protect_sizes"]), "保护规格格式错误")
    seen = set()
    for key, more, prices in [("rates", [], ["cpu", "mem"]), ("catalog", ["sku", "cores", "gib"], ["price"])]:
        for row in cfg[key]:
            dims = ["cloud", "region", "currency", "period"]
            require(type(row) == dict and set(row) == set(dims + more + prices), key + " 列名不符")
            require(
                all(type(row[k]) == str and row[k].strip() == row[k] and row[k] for k in dims + more[:1]),
                key + " 维度缺失",
            )
            require(all(type(row[k]) == int and row[k] > 0 for k in more[1:]), "规格配置无效")
            require(
                all((row[k] is None and key == "catalog") or (type(row[k]) in (int, float) and 0 <= row[k] < 1e12) for k in prices),
                "价格格式错误",
            )
            ident = tuple(row[k] for k in dims + more[:1])
            require(ident not in seen, "价格行或规格重复")
            seen.add(ident)
            require((row["cloud"] in cfg["strict_clouds"]) == (key == "catalog"), "规格目录与计价方式不一致")
    require(set(cfg["strict_clouds"]) == {r["cloud"] for r in cfg["catalog"]}, "严格匹配缺少目录")
    return cfg


def fingerprint(cfg):
    return hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:12]


def metadata(h):
    source = h.copy()
    for field, name in CFG["fields"].items():
        h[field] = source.get(name)
    v = number(h["memory"])
    unit = {"GiB": 1, "MiB": 1024, "B": 1073741824}[CFG["memory_unit"]]
    h["memory"] = v // unit if v and v % unit == 0 else None


def read_pages(refs, kind):
    pages = {}
    expected = None
    for ref in refs.split(","):
        require(re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", ref), "页引用无效")
        file = Path("large_tool_results") / ref
        require(file.is_file() and not file.is_symlink(), "当前轮未找到查询页 " + ref)
        data = json.loads(file.read_text("utf-8"))
        require(data.get("success") is True and data["data"]["body"]["result"] is True, "网关查询未成功")
        page = data["data"]["body"]["data"]
        n, size, count = page["page"], page["page_size"], page["count"]
        require(all(type(v) == int for v in (n, size, count)) and n > 0 and size > 0 and count >= 0, "分页数据无效")
        if expected is None:
            expected = (size, count)
        require(
            (size, count) == expected and n not in pages and n <= max(1, math.ceil(count / size)),
            kind + " 分页冲突",
        )
        require(len(page["items"]) == max(0, min(size, count - (n - 1) * size)), kind + " 页内条数不符")
        pages[n] = page
    require(len(pages) == max(1, math.ceil(count / size)), kind + " 分页未取齐")
    rows = [r for n in sorted(pages) for r in pages[n]["items"]]
    skipped = {str(i) for p in pages.values() for i in p.get("skipped_instance_ids", [])}
    return rows, skipped


def items(ref, kind):
    return read_pages(ref, kind)[0]


def edges(groups, relation, model):
    for edge in groups:
        if edge["model_asst_id"] != relation:
            continue
        require(len(edge["inst_list"]) == edge["inst_count"], "可见关联数量不完整")
        for obj in edge["inst_list"]:
            require(
                obj["model_id"] == model and obj["inst_uuid"] and obj["dst_inst_uuid"] == obj["inst_uuid"],
                "关联方向不一致",
            )
            yield obj


def discovery():
    # 此目录由当前对话轮的工作区创建。仅识别有结构化分页回执的原始查询。
    systems = []
    catalog = []
    related = defaultdict(list)
    for file in Path("large_tool_results").iterdir():
        if file.is_symlink() or not file.is_file() or not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", file.name):
            continue
        try:
            data = json.loads(file.read_bytes())
            if data.get("success") is not True or data["data"]["body"]["result"] is not True:
                continue
            page = data["data"]["body"]["data"]
            rows = page["items"]
            if not rows or "count" not in page:
                continue
            first = rows[0]
        except (KeyError, AttributeError, TypeError, ValueError):
            continue
        if first.get("model_id") == "system" and "inst_uuid" in first:
            systems.append(file.name)
        elif "model_asst_id" in first and "inst_list" in first:
            # 关联查询返回对端节点，从边方向还原被查节点，不能依赖文件名或写入顺序。
            owners = set()
            for relation in rows:
                for peer in relation["inst_list"]:
                    src, dst = peer["src_inst_uuid"], peer["dst_inst_uuid"]
                    require(peer["inst_uuid"] in (src, dst), "关联端点缺失")
                    owners.add(src if peer["inst_uuid"] == dst else dst)
            require(len(owners) == 1, "关联页归属不唯一")
            related[owners.pop()].append(file.name)
        elif "name" in first and "id" in first:
            catalog.append(file.name)
    require(systems and catalog, "未取到应用系统或监控对象的查询页")
    systems = items(",".join(systems), "应用系统")
    require(len(systems) == 1 and systems[0]["model_id"] == "system", "系统不存在或名称有歧义，请指定唯一系统")
    system = systems[0]
    root = related.pop(system["inst_uuid"], [])
    require(root, "当前系统无可见应用关联页")
    return (
        system,
        items(",".join(root), "系统关联"),
        {k: items(",".join(v), "应用关联") for k, v in related.items()},
        items(",".join(catalog), "监控对象"),
    )


def topology():
    system, app_edges, per_app, objects = discovery()
    apps = {}
    for app in edges(app_edges, CFG["relations"]["applications"], "application"):
        require(app["src_inst_uuid"] == system["inst_uuid"] and app["inst_uuid"] not in apps, "系统与应用关联不一致")
        apps[app["inst_uuid"]] = app["inst_name"]
    require(apps and set(per_app) == set(apps), "应用为空或关联页与系统范围不一致")
    for aid, groups in per_app.items():
        require(
            any(
                h["src_inst_uuid"] == system["inst_uuid"] and h["dst_inst_uuid"] == aid
                for e in groups
                if e["model_asst_id"] == CFG["relations"]["applications"]
                for h in e["inst_list"]
            ),
            "应用关联缺少当前系统的反向边",
        )
        per_app[aid] = list(edges(groups, CFG["relations"]["hosts"], "host"))
    hosts = {}
    owners = defaultdict(list)
    repeated = Counter(apps.values())
    for aid, app in apps.items():
        for h in per_app[aid]:
            uid = h["inst_uuid"]
            require(h["src_inst_uuid"] == aid and aid not in owners[uid], "主机关联重复或方向错误")
            owners[uid].append(aid)
            obj = {k: v for k, v in h.items() if k not in ("inst_asst_id", "src_inst_uuid", "dst_inst_uuid")}
            require(hosts.setdefault(uid, obj) == obj, "同一主机在多个应用中配置冲突")
    require(hosts, "系统没有可见主机")
    for uid, h in hosts.items():
        h["app"] = "、".join(apps[k] if repeated[apps[k]] == 1 else apps[k] + " (" + k + ")" for k in owners[uid])
        metadata(h)
    links = [str(h["monitor_id"]) for h in hosts.values() if h.get("monitor_id")]
    require(len(set(links)) == len(links), "不同资产指向同一个监控实例")
    objs = [o["id"] for o in objects if o["name"] == CFG["object"]]
    require(len(objs) == 1, "无法唯一确定配置的 监控对象")
    return system, list(hosts.values()), links, objs[0]


def window(args):
    if not (args.start or args.end) and args.days is None:
        args.days = CFG["days"]
    if args.days is not None:
        require(
            not (args.start or args.end) and 1 <= args.days <= 366,
            "最近天数应为 1 至 366 天，不得同时指定起止时间",
        )
        end = int(datetime.now(UTC).timestamp()) // 3600 * 3600
        return end - args.days * 86400, end, 300
    require(args.start and args.end, "请指定最近天数或带时区的起止时间")
    start, end = [datetime.fromisoformat(v) for v in (args.start, args.end)]
    require(start.tzinfo and end.tzinfo, "起止时间缺少时区")
    seconds = (end - start).total_seconds()
    step = 300
    require(
        0 < seconds <= 366 * 86400 and seconds % step == 0 and not start.microsecond and not end.microsecond,
        "窗口需对齐采样间隔且不超过 366 天",
    )
    return int(start.timestamp()), int(end.timestamp()), step


def iso(ts):
    return datetime.fromtimestamp(ts, UTC).isoformat().replace("+00:00", "Z")


PLAN = Path("capacity-plan.json")


def tasks_for(links, start, end, step):
    # 控制每页大小，并给多天范围按无重叠时间段分批。每段至少两个点。
    left = start
    while left < end:
        right = min(end, left + 8999 * step)
        if end - right == step:
            right -= step
        count = (right - left) // step + 1
        size = min(100, 300000 // count)
        for i in range(0, len(links), size):
            yield {"ids": links[i : i + size], "start": left, "end": right}
        left = right + step


def plan(args):
    system, hosts, links, obj = topology()
    start, end, step = window(args)
    tasks = list(tasks_for(links, start, end, step))
    state = {
        "system": system["inst_name"],
        "uuid": system["inst_uuid"],
        "hosts": hosts,
        "policy": fingerprint(CFG),
        "tasks": tasks,
        "start": start,
        "end": end,
        "step": step,
    }
    with PLAN.open("x", encoding="utf8") as f:
        json.dump(state, f, ensure_ascii=False)
    return {
        "system": state["system"],
        "assets": len(hosts),
        "linked": len(links),
        "requests": [
            {
                "method": "GET",
                "path": "monitor/metrics/history",
                "body": {
                    "metric": metric,
                    "monitor_obj_id": obj,
                    "instance_ids": t["ids"],
                    "start": iso(t["start"]),
                    "end": iso(t["end"]),
                    "step": "5m",
                    "page": 1,
                    "page_size": 100,
                },
            }
            for t in tasks
            for metric in (CFG["metrics"][k] for k in KEYS)
        ],
    }


def samples(series, disk, start, end, step):
    by_time = {}
    issue = ""
    if not disk and len(series) > 1:
        return None, None, "多条序列来源不唯一", 0, None
    for part in series:
        for pt in part["points"]:
            ts = float(pt["timestamp"])
            require(start <= ts <= end and (ts - start) % step == 0, "采样点超出声明窗口或不在采样网格")
            try:
                val = float(pt["value"])
            except (TypeError, ValueError):
                val = math.nan
            if not math.isfinite(val) or not 0 <= val <= 100:
                issue = "有无效样本"
                continue
            if not disk and ts in by_time and by_time[ts] != val:
                return None, None, "同一时刻存在冲突值", 0, None
            by_time[ts] = max(val, by_time.get(ts, val))
    if not by_time:
        return None, None, "无有效采样", 0, None
    peak = max(by_time.values())
    first = min(t for t, v in by_time.items() if v == peak)
    if len(by_time) != (end - start) // step + 1:
        issue = "时段缺测"
    return fmean(by_time.values()), peak, issue, len(by_time), first


def merge(parts, expected):
    count = sum(p[3] for p in parts)
    if not count:
        return None, None, parts[0][2], 0, None
    peak = max(p[1] for p in parts if p[3])
    first = min(p[4] for p in parts if p[1] == peak)
    mean = math.fsum(p[0] * p[3] for p in parts if p[3]) / count
    issue = next((p[2] for p in parts if p[2]), "")
    if count != expected:
        issue = f"采样不全 {count}/{expected}，{issue}"
    return mean, peak, issue, count, first


def consume(task, key, batch, step):
    rows, skipped = read_pages(batch, key)
    ids = [str(r["instance_id"]) for r in rows]
    require(
        len(ids) == len(set(ids)) and set(ids).isdisjoint(skipped) and set(ids) | skipped == set(task["ids"]),
        key + " 监控实例与请求清单不匹配",
    )
    result = {mid: (None, None, "未识别或无权限", 0, None) for mid in skipped}
    for r in rows:
        result[str(r["instance_id"])] = samples(r["series"], key == "disk", task["start"], task["end"], step)
    return result


def live(args):
    require(PLAN.is_file() and not PLAN.is_symlink(), "本轮未生成查询计划")
    state = json.loads(PLAN.read_text("utf8"))
    require(state["policy"] == fingerprint(CFG), "本轮策略变化，请重新查询")
    hosts = state["hosts"]
    expected = (state["end"] - state["start"]) // state["step"] + 1
    allstats = defaultdict(list)
    used = set()
    for key in KEYS:
        refs = getattr(args, key) or []
        require(len(refs) == len(state["tasks"]), key + " 批次数有误")
        for batch, task in zip(refs, state["tasks"]):
            pages = batch.split(",")
            require(not used.intersection(pages), "同一页不得重复用于不同指标或批次")
            used.update(pages)
            for mid, p in consume(task, key, batch, state["step"]).items():
                allstats[mid, key].append(p)
    data = []
    for h in hosts:
        mid = str(h.get("monitor_id") or "")
        data.append((h, [merge(allstats[mid, k], expected) if mid else (None, None, "未关联监控", 0, None) for k in KEYS]))
    return data, state


def number(v):
    try:
        f = float(v)
        return int(f) if f > 0 and f.is_integer() else None
    except (ValueError, TypeError, OverflowError):
        return None


def fmt(c, m):
    return f"{c}C{m}G" if c and m else None


def decide(now, peak, rule, small, locked, problem):
    if locked:
        return now, "保持", "不适用"
    if not now or peak is None:
        return now, "数据不足", "不可缩容"
    if peak >= rule["high"]:
        return now + rule["add"], "扩容", "不适用"
    if peak > rule["low"]:
        return now, "保持", "不适用"
    target = max(rule["floor"], math.ceil(now * rule["retain"]))
    if small or target >= now:
        return now, "保持", "保护"
    if problem or now * peak > 100 * target:
        return now, "保持", "未通过"
    return target, "缩容", f"{now * peak / 100:.2f}≤{target}"


def analyze(h, stats, res):
    c, m = number(h.get("cpu_core")), number(h.get("memory"))
    cloud = h.get("cloud") or "未标注"
    require(not res["strict_clouds"] or h.get("cloud"), "严格匹配要求所有主机标明资源类型")
    risks = [k + v[2] for k, v in zip(NAMES, stats) if v[2]]
    if not c:
        risks.append("缺核数或非正整数")
    if not m:
        risks.append("缺内存或非整 GiB")
    reason = ""
    db = str(h.get("database")).strip().lower()
    uncertain = res["require_database_flag"] and db not in ("true", "false", "1", "0", "是", "否")
    if any(str(h[k]).strip() in res["exclude"] for k in ("inst_uuid", "resource_id", "hostname", "inst_name", "ip_addr") if h.get(k)):
        reason = "命中排除名单，不做扩缩容建议"
    elif res["protect_database"] and db in ("true", "1", "是"):
        reason = "数据库保护"
    elif all(s[1] == 0 and not s[2] for s in stats[:2]):
        reason = "CPU 与内存全程为零，暂停建议，请核实运行状态"
    elif uncertain:
        risks.append("缺少可信数据库标识")
    small = fmt(c, m) in res["protect_sizes"]
    (tc, ac, sc), (tm, am, sm) = [decide(v, s[1], res[k], small, reason or uncertain, s[2]) for k, v, s in zip(KEYS, (c, m), stats)]
    if "未通过" in (sc, sm):
        risks.append("采样不完整或峰值超过缩后容量，取消对应缩容")
    theory = fmt(tc, tm)
    current = h.get("instance_type")
    target = old = new = None
    dims = ("cloud", "region", "currency", "period")

    def compatible(r):
        return all(r[k] == h.get(k) for k in dims)

    if cloud in res["strict_clouds"]:
        specs = [r for r in res["catalog"] if r["cloud"] == cloud and r["region"] == h.get("region")]

        def size(r):
            return r["cores"], r["gib"]

        variants = {}
        for r in specs:
            require(variants.setdefault(r["sku"], size(r)) == size(r), "规格目录存在配置冲突")
        require(theory and current in variants and variants[current] == (c, m), "当前规格或区域无法核实，整批停止")
        candidates = [k for k, (x, y) in variants.items() if x >= tc and y >= tm]
        require(candidates, "无满足目标的合法规格，整批停止")
        target = current if (tc, tm) == (c, m) else next((k for k in candidates if variants[k] == (tc, tm)), candidates[0])
        tc, tm = variants[target]
        if fmt(tc, tm) != theory:
            risks.append("按目录向上匹配，按最终规格分类")
        by_sku = {r["sku"]: r["price"] for r in specs if compatible(r)}
        old, new = by_sku.get(current), by_sku.get(target)
    elif theory:
        rate = next((r for r in res["rates"] if compatible(r)), None)
        if rate:
            old, new = [x * rate["cpu"] + y * rate["mem"] for x, y in ((c, m), (tc, tm))]
    if old is None or new is None:
        old = new = None
        risks.append("未配置价格或口径不匹配，未计价" if res["rates"] or res["catalog"] else "未启用计价")
    flags = {1 if y > x else -1 for x, y in ((c, tc), (m, tm)) if x and y and x != y}
    if reason:
        group = "保持现状"
    elif uncertain:
        group = "持续观察"
    elif flags:
        group = "扩缩容" if len(flags) == 2 else ("扩容" if 1 in flags else "缩容")
    elif "数据不足" in (ac, am) or "未通过" in (sc, sm) or any(s[2] for s in stats[:2]):
        group = "持续观察"
    else:
        group = "保持现状"
    if not reason:

        def explain(name, k, s, action):
            if s[1] is None or action == "数据不足":
                return name + "数据不足"
            val = f"{s[1]:.2f}%"
            if action == "扩容":
                val += f" ≥ {res[k]['high']}%"
            if action == "缩容":
                val += f" ≤ {res[k]['low']}%"
            return name + " " + val + " " + action

        reason = "数据库标识不足，暂停建议" if uncertain else explain("CPU", "cpu", stats[0], ac) + "，" + explain("内存", "mem", stats[1], am)
        if "保护" in (sc, sm):
            reason += "，规格或下限保护"
        if theory != fmt(tc, tm):
            reason += "，实际按目录匹配"
    return [
        h.get("inst_name"),
        h.get("ip_addr"),
        cloud,
        fmt(c, m),
        fmt(tc, tm),
        group,
        *[v / 100 if v is not None else None for s in stats for v in s[:2]],
        ac,
        am,
        "CPU " + sc + " / 内存 " + sm,
        reason,
        "；".join(risks) or "无",
        theory,
        current,
        target,
        old,
        new,
        round(new - old, 6) if new is not None else None,
        h["inst_uuid"],
        tc,
        tm,
        tc - c if c else None,
        tm - m if m else None,
        " / ".join(h[k] for k in dims[1:]) if new is not None else None,
    ]


def workbook(res):
    book = Workbook()
    cover = book.active
    cover.title = "分析概览"
    detail = book.create_sheet("资产明细")

    def title(ws, r, values, bg="155960", size=11, color="FFFFFF"):
        ws.row_dimensions[r].height = 33
        for j, text in enumerate(values, 1):
            cell = ws.cell(r, j, text)
            cell.fill = PatternFill("solid", fgColor=bg)
            cell.font = Font(name="微软雅黑", size=size, bold=True, color=color)
            cell.alignment = Alignment(vertical="center", horizontal="center", wrap_text=True)

    def band(ws, r, last, text):
        ws.merge_cells(start_row=r, end_row=r, start_column=1, end_column=last)
        title(ws, r, [text], "102E47", 15)
        ws.cell(r, 1).alignment = Alignment(horizontal="left", vertical="center", indent=1)

    for ws in (cover, detail):
        ws.sheet_view.showGridLines = False
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
    for c in "ABCDEF":
        cover.column_dimensions[c].width = 26 if c == "A" else 19
    band(cover, 1, 6, "主机容量规划    /    评估摘要")
    band(cover, 2, 6, res["profile"] + "    ·    策略版本 " + fingerprint(res))
    title(cover, 4, GROUPS + ["资产总计"])
    title(cover, 5, [0] * 6, "E4F3F1", 12, "154D58")
    for r, label in enumerate(["统计范围", "监控窗口", "监控覆盖", "配置完整性", "峰值说明", "规格与价格", "变更边界", "明细核对"], 7):
        cover.merge_cells(start_row=r, end_row=r, start_column=2, end_column=6)
        title(cover, r, [label, " "], "EAF1F7" if r % 2 else "F4F8FB", 10, "143F59")
        cover.cell(r, 2).alignment = Alignment(vertical="center", wrap_text=True, indent=1)
    cover.freeze_panes = "B5"
    headers = [
        "序号",
        "资产名称",
        "IP",
        "资源类型",
        "当前配置",
        "建议配置",
        "最终分类",
        "CPU均值",
        "CPU峰值",
        "内存均值",
        "内存峰值",
        "磁盘均值",
        "磁盘峰值",
        "CPU判断",
        "内存判断",
        "缩容安全校验",
        "建议与原因",
        "数据质量与计价说明",
        "理论配置",
        "当前规格",
        "目标规格",
        "当前价格",
        "目标价格",
        "预计差额",
        "资产UUID",
        "所属应用",
        "监控实例ID",
        "CPU采样数",
        "内存采样数",
        "磁盘采样数",
        "CPU首次峰值时间",
        "内存首次峰值时间",
        "磁盘首次峰值时间",
        "建议CPU核数",
        "建议内存GiB",
        "CPU变化量",
        "内存变化GiB",
        "区域/币种/周期",
    ]
    band(detail, 1, 7, "主机容量规划    /    逐台建议")
    title(detail, 2, headers)
    for j in range(1, len(headers) + 1):
        detail.column_dimensions[get_column_letter(j)].width = {
            1: 8,
            2: 25,
            3: 22,
            16: 32,
            17: 35,
            18: 44,
            25: 40,
            26: 36,
            27: 23,
            38: 30,
        }.get(j, 22 if j in (20, 21, 31, 32, 33) else 15)
    detail.freeze_panes = "D3"
    detail.print_title_rows = "1:2"
    policy = book.create_sheet("决策依据")
    policy.sheet_view.showGridLines = False
    for j, w in enumerate([24, 21, 21, 21, 21, 21], 1):
        policy.column_dimensions[get_column_letter(j)].width = w
    band(policy, 1, 6, "策略口径    /    " + res["profile"] + "    ·    " + fingerprint(res))
    title(policy, 3, ["维度", "缩容 ≤ (%)", "扩容 ≥ (%)", "扩容步长", "缩容保留比例", "缩后下限"])
    for j, key in enumerate(KEYS[:2], 4):
        p = res[key]
        title(
            policy,
            j,
            [("CPU 核", "内存 GiB")[j - 4], p["low"], p["high"], p["add"], p["retain"], p["floor"]],
            "E4F3F1",
            11,
            "154D58",
        )
        policy.cell(j, 5).number_format = "0.0%"
    for j, note in enumerate(
        [
            "按可见关联首次出现的顺序统计。跨应用资产仅计一次。每 5 分钟采样，无法识别采样间隔内所有瞬时峰值。",
            "CPU、内存独立判断。缩容向上取整且不能低于下限。缺测、单维峰值需求超过建议容量时禁止该维缩容。",
            "双指标全程为零时暂停建议。缺少配置时整机目标留空，可用维度的结果见明细末列。",
            "禁缩配置："
            + ("、".join(res["protect_sizes"]) or "无")
            + f"。排除标识 {len(res['exclude'])} 条。数据库保护 {'开启' if res['protect_database'] else '关闭'}，"
            f"{'要求' if res['require_database_flag'] else '不要求'}数据库标识。",
            "严格匹配的资源类型：" + ("、".join(res["strict_clouds"]) or "无") + "。其余结果均为理论建议，落地前需核对可售规格。",
            "CPU 和内存判断是匹配前结论，最终分类和变化量按建议配置计算。价格差额为目标减当前，未匹配留空。",
            "监控对象 " + res["object"] + "   /   " + "、".join(res["metrics"][k] for k in KEYS),
            "只提供建议，不执行资源变更。请复核采样完整性、业务高峰、冗余要求及计费口径。",
        ],
        7,
    ):
        policy.merge_cells(start_row=j, end_row=j, start_column=1, end_column=6)
        title(policy, j, [note], "F0F5F8" if j % 2 else "E3EDF5", 10, "163E50")
        policy.cell(j, 1).alignment = Alignment(vertical="center", indent=1, wrap_text=True)
    return book


def publish(data, res, state):
    def show(ts):
        return datetime.fromtimestamp(ts, timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")

    book = workbook(res)
    cover, detail, _ = book.worksheets
    counts = Counter()
    full = 0
    for i, (h, stats) in enumerate(data, 1):
        result = analyze(h, stats, res)
        row = [
            i,
            *result[:24],
            h.get("app"),
            h.get("monitor_id"),
            *[s[3] for s in stats],
            *[show(s[4]) if s[4] is not None else None for s in stats],
            *result[24:],
        ]
        counts[row[6]] += 1
        full += bool(row[4])
        for j, value in enumerate(row, 1):
            c = detail.cell(i + 2, j, value)
            if isinstance(value, str):
                c.data_type = "s"
            fg, bg = "223B53", ("F0F5F8" if i % 2 == 0 else "FFFFFF")
            if j == 7:
                fg, bg = {
                    "扩容": ("964516", "FCE8D9"),
                    "缩容": ("106958", "D8F2E6"),
                    "扩缩容": ("3447A1", "E4E8FF"),
                    "持续观察": ("8F6214", "FFF2CE"),
                    "保持现状": ("46596B", "E8EDF3"),
                }[value]
            c.font = Font(name="微软雅黑", size=10, bold=j == 7, color=fg)
            c.fill = PatternFill("solid", fgColor=bg)
            c.alignment = Alignment(horizontal="left" if j in (2, 17, 18, 25) else "center", vertical="center", wrap_text=True)
            if 8 <= j <= 13:
                c.number_format = "0.00%"
            if 22 <= j <= 24:
                c.number_format = "#,##0.00;[Red]-#,##0.00;0.00"
        detail.row_dimensions[i + 2].height = 65
    n = len(data)
    detail.auto_filter.ref = f"A2:AL{n + 2}"
    require(sum(counts[g] for g in GROUPS) == n and n > 0, "总数不符")
    for j, v in enumerate([counts[g] for g in GROUPS] + [n], 1):
        cover.cell(5, j).value = v

    measured = [sum(series[k][1] is not None for _, series in data) for k in range(3)]
    summary = [
        state["system"] + "   /   CMDB 关联主机与监控历史",
        show(state["start"]) + " 至 " + show(state["end"]) + f" 北京时间  ·  每 {state['step'] // 60} 分钟采样",
        "  /  ".join(f"{name} 有值 {cnt} 台" for name, cnt in zip(NAMES, measured)),
        f"{full} 台配置完整，{n - full} 台缺少核数或内存，空值未补零",
        "同刻取挂载点最大值。各指标首次峰值时间见明细，均为北京时间。",
        "仅配置目录的类型做规格校验。未配置或口径不一致时价格留空。",
        "只读建议，未变更资源。请核对业务约束和可售规格，详见决策依据。",
        f"资产 {n} 台，明细 {n} 行，五类合计 {sum(counts.values())} 台。",
    ]
    for i, val in enumerate(summary, 7):
        cover.cell(i, 2).value = val
    if data:
        apps = sorted({h["app"] for h, _ in data})
        for row, label in enumerate(["按应用分组", *apps], 16):
            for j, text in enumerate(
                ([label] + GROUPS)
                if row == 16
                else [label] + [sum(1 for r in detail.iter_rows(min_row=3, values_only=True) if r[25] == label and r[6] == g) for g in GROUPS],
                1,
            ):
                cell = cover.cell(row, j, text)
                cell._style = cover.cell(4 if row == 16 else 5, j)._style
            cover.row_dimensions[row].height = 37
            if row > 16:
                cover.cell(row, 1).data_type = "s"
                cover.cell(row, 1).alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    cover["B7"].data_type = "s"
    cover["A15"] = "统计说明"
    cover.merge_cells("B15:F15")
    cover["B15"] = "同一主机仅计一次，共享主机按应用组合单列。缺测不补零。"
    for c in ("A", "B"):
        cover[c + "15"]._style = cover[c + "14"]._style
    cover.row_dimensions[15].height = 30
    title_row = 18 + len(apps)
    for j, text in enumerate(["配置净变化", "增加", "释放", "净变化", "可核算台数", "未核算台数"], 1):
        cover.cell(title_row, j, text)._style = cover.cell(4, j)._style
    totals = {}
    for r, (key, col) in enumerate([("CPU 核", 35), ("内存 GiB", 36)], title_row + 1):
        nums = [row[col] for row in detail.iter_rows(min_row=3, values_only=True) if row[col] is not None]
        inc = sum(v for v in nums if v > 0)
        totals[key] = [inc, inc - sum(nums), sum(nums), len(nums), n - len(nums)]
        for j, text in enumerate([key] + totals[key], 1):
            cover.cell(r, j, text)._style = cover.cell(5, j)._style
        cover.row_dimensions[r].height = 29
    ids = [h["inst_uuid"] for h, _ in data]
    require(len(set(ids)) == n, "资产重复")
    from io import BytesIO

    buf = BytesIO()
    book.save(buf)
    require(buf.tell() <= 16 * 1024 * 1024, "报表超过工作区传输限制")
    buf.seek(0)
    check = load_workbook(buf, read_only=True)
    rows = list(check.worksheets[1].iter_rows(min_row=3, values_only=True))
    require([r[24] for r in rows] == ids and Counter(r[6] for r in rows) == counts, "报表回读校验失败")
    check.close()
    name = "capacity-live.xlsx"
    with open(name, "xb") as f:
        f.write(buf.getvalue())
    gaps = [sum(bool(s[k][2]) for _, s in data) for k in range(3)]
    priced = sum(r[23] is not None for r in rows)
    reply = (
        f"{state['system']} · {res['profile']}，可见主机 {n} 台。\n"
        f"{show(state['start'])} 至 {show(state['end'])}（北京时间），5 分钟采样，可能漏掉更短尖峰。\n"
        + "，".join(f"{g} {counts[g]} 台" for g in GROUPS)
        + "。\n"
        + f"可核算净变化：CPU {totals['CPU 核'][2]:+d} 核，内存 {totals['内存 GiB'][2]:+d} GiB。\n"
        + f"配置不全 {n - full} 台。CPU、内存、磁盘采样异常分别为 {gaps[0]}、{gaps[1]}、{gaps[2]} 台。已计价 {priced} 台。\n"
        + "首次峰值时间见明细。请复核可售规格，仅供规划，未变更资源。"
    )
    return {
        "reply": reply,
        "file": name,
        "attachment": {
            "filename": "主机容量规划与扩缩容分析报表.xlsx",
            "sandbox_path": name,
            "file_type": "xlsx",
            "content": "",
        },
        "system": state["system"],
        "start": show(state["start"]),
        "end": show(state["end"]),
        "step_minutes": state["step"] // 60,
        "expected_per_metric": (state["end"] - state["start"]) // state["step"] + 1,
        "incomplete": [sum(bool(s[k][2]) for _, s in data) for k in range(3)],
        "points": [sum(s[k][3] for _, s in data) for k in range(3)],
        "app_groups": dict(Counter(h["app"] for h, _ in data)),
        "assets": n,
        "measured": measured,
        "configured": full,
        "categories": {g: counts[g] for g in GROUPS},
        "policy": res["profile"],
        "revision": fingerprint(res),
        "net_cpu_cores": totals["CPU 核"][2],
        "net_memory_gib": totals["内存 GiB"][2],
        "priced": sum(r[23] is not None for r in rows),
    }


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("check")
    p = sub.add_parser("plan")
    p.add_argument("--days", type=int)
    p.add_argument("--start")
    p.add_argument("--end")
    q = sub.add_parser("live")
    for k in KEYS:
        q.add_argument("--" + k, nargs="+")
    args = parser.parse_args()
    global CFG
    CFG = res = resources()
    if args.mode == "check":
        return {
            "status": "ok",
            "profile": res["profile"],
            "revision": fingerprint(res),
            "days": res["days"],
            "object": res["object"],
            "relations": res["relations"],
            "system_filters": {
                key: json.dumps([{"field": "inst_name", "type": operator, "value": "SYSTEM"}], separators=(",", ":"))
                for key, operator in (("exact", "str="), ("contains", "str*"))
            },
        }
    if args.mode == "plan":
        return plan(args)
    data, state = live(args)
    return publish(data, res, state)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (ValueError, TypeError, KeyError, OSError, IndexError, OverflowError, AttributeError) as exc:
        notice = str(exc) if isinstance(exc, Stop) else "输入数据或配置格式无法解析"
        if len(sys.argv) > 1 and sys.argv[1] == "check":
            notice = "容量策略未通过校验。请管理员检查阈值、步长、保留比例及字段配置，修正后再试。"
        print(
            json.dumps(
                {"status": "blocked", "terminal": True, "reply": notice + " 本轮已停止，未生成报表。"},
                ensure_ascii=False,
            )
        )
