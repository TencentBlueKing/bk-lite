"""用本轮作业清单为目标选择卡提供主键，供后续写操作复核。"""

import json
import re

from langchain_core.messages import ToolMessage

from apps.opspilot.utils.pending_question import KIND_USER_CHOICE

OTHER_JOB_TARGET = "指定其他主机"
INVENTORY_TOOLS = {"job_mgmt_list_targets", "job_mgmt_search_targets"}
_DECORATED_TARGET = re.compile(r"(.+?)\s*[（(]\s*([^,，）)]+)(?:[,，][^）)]*)?[）)]")
_CANCEL_TARGET = re.compile(r"^取消(?=$|[\s（(：:，,]|本次|此次|操作|任务|执行)")
_IMPLICIT_TARGET_CONFIRMATION = re.compile(
    r"(?:请\s*)?(?:再(?:次)?\s*)?(?:是否|确认|要)?\s*(?:选择|选定|使用)\s*(?:这|此|该)\s*(?:一?台|个)?" r"\s*(?:主机|服务器|节点|机器|容器)?\s*(?:吗|么)?[？?。]?"
)
_AFFIRMATIVE_TARGET_OPTION = {"是", "yes", "使用", "选定"}
_NEGATIVE_TARGET_OPTION = {"否", "no", "不使用", "取消"}
_TARGET_SELECTION_QUESTION = re.compile(r"(?:是否|要不要|确认|可以)\s*(?:选择|选定|使用)\s*([^。！？?；\n]+)")
_TARGET_LOCATION_QUESTION = re.compile(r"(?:是否|要不要|确认|可以)\s*(?:在|到|从)\s*([^。！？?；\n]{1,96}?)\s*(?:上|内|里|中)\s*" r"(?:采集|获取|收集|读取|查询|检查|查看|核验|执行|运行)")
_NAMED_TARGET_QUESTION = re.compile(r"是\s*(.+?)\s*(?:吗|么)[？?。]?")
_REFERENTIAL_TARGET = re.compile(r"(?:这|此|该)\s*(?:一?[个台])?\s*(?:容器节点|主机节点|主机|服务器|节点|机器|容器)")
_TARGET_TYPE = re.compile(
    r"(?:^|[。！？\n])\s*(?:请\s*)?(?:在|到|从)\s*(?:任一|一个|任意一个)?\s*"
    r"(?P<location>容器(?:节点|主机)?|主机节点)(?:上|内|中|里|的|下|\s)|"
    r"(?:节点管理(?:中|里)\s*)?(?:只有|仅有)\s*(?:一个|一台)\s*(?P<inventory>容器节点|主机节点)(?=[。！？\s]|$)|"
    r"(?:^|[，,。！？\n])\s*(?:请\s*)?(?:帮我\s*)?(?:获取|采集|收集|读取|查看|检查|查询|盘点)\s*(?:任一|一个|任意一个|目标|指定的?)?\s*"
    r"(?P<collection>容器(?:节点|主机)?|主机节点)\s*(?:上|内|的\s*(?:系统|运行|硬件|软件|资源|服务|进程|网卡|网络|磁盘|内存|CPU|内核|文件|环境|配置|日志|状态|健康|负载))|"
    r"^\s*(?:please\s+)?(?:on|inside)\s+(?:an?\s+|the\s+)?(?P<english>container|host)\s+nodes?\b",
    re.IGNORECASE,
)
_TARGET_REFERENCE_QUESTION = re.compile(
    r"(?:请\s*)?(?:提供|输入|指定|告诉我)[^。！？\n]{0,64}?"
    r"(?:主机|节点|服务器|机器|执行目标)\s*(?:(?:在(?:节点管理|作业管理)(?:中|里)?)?\s*的\s*|[（(:：]\s*)?"
    r"(?:主键|编号|标识|名称|名|IP\b|ID\b)",
    re.IGNORECASE,
)


def requested_job_target_type(text: str) -> str:
    label = text.strip().lower()
    match = _TARGET_TYPE.search(text)
    if match:
        label = next(value for value in match.groups() if value).lower()
    elif label not in {"容器节点", "主机节点", "container node", "host node"}:
        return ""
    return "container" if label.startswith(("容器", "container")) else "host"


def job_target_node_type(configurable: dict) -> str:
    requests = configurable.get("user_requests") or ()
    original = next((text for text in requests if isinstance(text, str) and text.strip()), "")
    configured = configurable.get("_opspilot_target_node_type")
    return requested_job_target_type(original) or (configured if configured in ("container", "host") else "")


def targets_of_node_type(targets, node_type: str):
    if not node_type:
        return list(targets)
    return [target for target in targets if target["source"] == "node_mgmt" and target.get("node_type") == node_type]


def job_target_text_reply(pending: dict) -> str:
    reply = pending.get("text_reply")
    if pending.get("kind") != KIND_USER_CHOICE or pending.get("options") != [] or not isinstance(reply, str):
        return ""
    target_choice = pending.get("job_target_choice") or {}
    question = pending.get("question")
    if target_choice.get("free_text") or (isinstance(question, str) and _TARGET_REFERENCE_QUESTION.search(question)):
        return reply.strip()
    return ""


def inventory_targets(messages, *, node_type: str = ""):
    targets = {}
    for msg in messages:
        if not isinstance(msg, ToolMessage) or msg.name not in INVENTORY_TOOLS or msg.status != "success" or not msg.artifact:
            continue
        try:
            result = json.loads(msg.content)
        except (ValueError, TypeError):
            continue
        if not isinstance(result, dict) or result.get("result") is False:
            continue
        rows = (result.get("data") or {}).get("items") or result.get("hits") or [result.get("use")]
        for row in rows:
            if not isinstance(row, dict) or row.get("source") not in {"manual", "node_mgmt"} or not row.get("id") or not row.get("ip"):
                continue
            target = {key: str(row.get(key) or "") for key in ("source", "id", "name", "ip")}
            if row.get("node_type") in ("host", "container"):
                target["node_type"] = row["node_type"]
            targets[target["source"], target["id"]] = target
    return targets_of_node_type(targets.values(), node_type)


def job_target_lookup_notice(message: ToolMessage, *, fallback: str) -> str:
    try:
        result = json.loads(message.content)
    except (TypeError, ValueError):
        return fallback
    if isinstance(result, dict) and isinstance(result.get("message"), str) and result.get("result") is False:
        return result["message"]
    return fallback


def target_label(target):
    return " ".join(part for part in (target["name"], target["ip"], f"({target['source']}:{target['id']})") if part)


def target_display_label(target):
    name, ip = target.get("name"), target.get("ip")
    if name and ip and name != ip:
        return f"{name}（{ip}）"
    return name or ip or f"目标编号 {target['id']}"


def selected_job_targets(selection):
    if not selection:
        return []
    return selection.get("targets", [selection])


def selected_job_target_label(selection):
    return "、".join(target_label(target) for target in selected_job_targets(selection))


def selected_job_target_args(selection):
    source = selection.get("source")
    targets = selected_job_targets(selection)
    ids = [target.get("id") for target in targets]
    if source not in {"manual", "node_mgmt"} or not ids or any(target.get("source") != source for target in targets):
        return {}
    if not all(isinstance(value, str) and value and "," not in value for value in ids) or len(set(ids)) != len(ids):
        return {}
    return {"target_source": source, "target_ids": ",".join(ids)}


def unavailable_target_notice(messages):
    """只消费选目标工具确认的空清单或失败回执。普通查询的空页不代表没有执行目标。"""
    for msg in reversed(messages):
        if not isinstance(msg, ToolMessage) or msg.name != "job_mgmt_list_targets" or not isinstance(msg.artifact, dict):
            continue
        if msg.artifact.get("job_target_inventory_empty") or msg.artifact.get("job_target_inventory_failed"):
            try:
                notice = json.loads(msg.content)["message"]
            except (ValueError, KeyError, TypeError):
                notice = "本次未取得可用的作业目标。"
            return f"{notice} 本次作业未提交。"
        break
    return ""


def target_choice(question, kind, options, targets, *, inventory_step=False):
    """文本只用于决定展示哪些候选。用户实际选择的主键一律取自服务端清单。"""

    def matches(text, target):
        for value in (target["ip"], target["name"]):
            if value and re.search(r"(?<![\w.:-])" + re.escape(value) + r"(?![\w.:-])", text, flags=re.ASCII):
                return True
        return False

    def references_target(fragment, previous, target):
        text = fragment.strip()
        if any(value and re.match(re.escape(value) + r"(?![\w.:-]|\s*的)", text, flags=re.ASCII) for value in (target["name"], target["ip"])):
            return True
        reference = _REFERENTIAL_TARGET.match(text)
        return bool(reference and not text[reference.end() :].lstrip().startswith("的") and matches(previous, target))

    available = {target_label(t): t for t in targets}
    option_texts = {opt.strip().casefold() for opt in options or () if isinstance(opt, str)}
    binary_options = (
        kind == "single_select" and len(option_texts) == 2 and option_texts & _AFFIRMATIVE_TARGET_OPTION and option_texts & _NEGATIVE_TARGET_OPTION
    )
    if kind == "confirm" or (binary_options and len(available) == 1):
        named = _NAMED_TARGET_QUESTION.fullmatch(question.strip())
        referenced = {
            label: target
            for label, target in available.items()
            if (named and named[1].strip() in (target["name"], target["ip"], label))
            or any(
                references_target(match[1], question[: match.start()], target)
                for pattern in (_TARGET_SELECTION_QUESTION, _TARGET_LOCATION_QUESTION)
                for match in pattern.finditer(question)
            )
        }
        if kind == "confirm" and len(referenced) == 1:
            label, target = next(iter(referenced.items()))
            return f"{question}\n选择「是」将使用作业目标 {label}。", kind, options, {"yes": target}
        if len(available) == 1 and (referenced or _IMPLICIT_TARGET_CONFIRMATION.fullmatch(question.strip())):
            label, target = next(iter(available.items()))
            accept = f"是，使用 {label}"
            return question, "single_select", [accept, "否"], {accept: target}
    if inventory_step and kind in {"single_select", "multi_select"} and options:
        # 只用候选引用识别清单步骤中的选主机请求。按钮、主键全部来自服务端查询结果。
        # 同一目标在多个方案中出现（如两种检查方式）不是选主机。
        mentioned = [t for opt in options if isinstance(opt, str) for t in available.values() if matches(opt, t) or opt == target_label(t)]
        if mentioned and len({(t["source"], t["id"]) for t in mentioned}) == len(mentioned):
            return "请选择本次作业的执行目标。", kind, [*available, OTHER_JOB_TARGET, "取消"], available
    if kind == "text":
        choices = {label: target for label, target in available.items() if matches(question, target)}
        if len(choices) == 1:
            label = next(iter(choices))
            return question, "single_select", [label, "取消"], choices
    if kind in {"single_select", "multi_select"} and options:
        normalized = []
        choices = {}
        for opt in options:
            text = opt.strip() if isinstance(opt, str) else ""
            decorated = _DECORATED_TARGET.fullmatch(text)
            hits = [
                (label, target)
                for label, target in available.items()
                if text in (label, target["name"], target["ip"])
                or (decorated and (decorated[1].strip(), decorated[2].strip()) == (target["name"], target["ip"]))
            ]
            if len(hits) == 1:
                label, target = hits[0]
                choices[label] = target
            elif not hits and _CANCEL_TARGET.match(text):
                label = "取消"
            elif not hits and text == OTHER_JOB_TARGET:
                label = OTHER_JOB_TARGET
            else:
                return None
            normalized.append(label)
        if choices and len(set(normalized)) == len(normalized):
            return question, kind, normalized, choices
    return None
