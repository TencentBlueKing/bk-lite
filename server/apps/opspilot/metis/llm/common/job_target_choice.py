"""用本轮作业清单为目标选择卡提供主键，供后续写操作复核。"""

import json
import re

from langchain_core.messages import ToolMessage

OTHER_JOB_TARGET = "指定其他主机"
INVENTORY_TOOLS = {"job_mgmt_list_targets", "job_mgmt_search_targets"}
_DECORATED_TARGET = re.compile(r"(.+?)\s*[（(]\s*([^,，）)]+)(?:[,，][^）)]*)?[）)]")
_CANCEL_TARGET = re.compile(r"^取消(?=$|[\s（(：:，,]|本次|此次|操作|任务|执行)")
_IMPLICIT_TARGET_CONFIRMATION = re.compile(
    r"(?:请\s*)?(?:再(?:次)?\s*)?(?:是否|确认|要)?\s*(?:选择|选定|使用)\s*(?:这|此|该)\s*(?:一?台|个)?" r"\s*(?:主机|服务器|节点|机器|容器)?\s*(?:吗|么)?[？?。]?"
)


def inventory_targets(messages):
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
            targets[target["source"], target["id"]] = target
    return list(targets.values())


def target_label(target):
    return " ".join(part for part in (target["name"], target["ip"], f"({target['source']}:{target['id']})") if part)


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

    available = {target_label(t): t for t in targets}
    if inventory_step and kind == "single_select" and options:
        # 只用候选引用识别清单步骤中的选主机请求。按钮、主键全部来自服务端查询结果。
        # 同一目标在多个方案中出现（如两种检查方式）不是选主机。
        mentioned = [t for opt in options if isinstance(opt, str) for t in available.values() if matches(opt, t) or opt == target_label(t)]
        if mentioned and len({(t["source"], t["id"]) for t in mentioned}) == len(mentioned):
            return "请选择本次作业的执行目标。", kind, [*available, OTHER_JOB_TARGET, "取消"], available
    if kind in {"text", "confirm"}:
        choices = {label: target for label, target in available.items() if matches(question, target)}
        if kind == "confirm" and not choices and len(available) == 1 and _IMPLICIT_TARGET_CONFIRMATION.fullmatch(question.strip()):
            # “这台”没有主机标识，让按钮本身明确表达目标，免除下一轮再次选择。
            label, target = next(iter(available.items()))
            accept = f"是，使用 {label}"
            return question, "single_select", [accept, "否"], {accept: target}
        if len(choices) == 1:
            label, target = next(iter(choices.items()))
            if kind == "confirm":
                return f"{question}\n选择「是」将使用作业目标 {label}。", kind, options, {"yes": target}
            return question, "single_select", [label, "取消"], choices
    if kind == "single_select" and options:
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
