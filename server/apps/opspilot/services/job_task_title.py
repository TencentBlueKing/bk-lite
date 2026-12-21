"""作业标题规范化。"""

import re
from collections.abc import Sequence

_PHASE_TITLE = {"preflight": "环境预检", "supplement": "执行方式补查", "operation": "执行运维脚本", "postcheck": "变更后只读复核"}
_GENERIC_OPERATION_TITLES = {"自定义脚本", "执行运维脚本", "执行脚本", "运行脚本", "运维任务", "运维操作", "脚本作业"}
_SCRIPT_FORM = re.compile(
    r"[`{}<>|;\[\]]|&&|\$\(|(?:^|\s)--?[a-z][\w-]*(?=\s|=|$)|^(?:#|[a-z_]\w*\s*=)"
    r"|^(?:[\w./-]*/)?(?:[\w.-]+ctl|awk|bash|cat|chmod|curl|echo|exec|grep|kill|perl|printf|python[\d.]*|rm|sed|sh|sudo|wget)\s+[a-z0-9./-]"
)
_SECRET_OR_URL = re.compile(
    r"[a-z][a-z0-9+.-]*://|\bwww\."
    r"|(?:password|passwd|token|secret|credential|api[_ -]?key|private[_ -]?key|密码|口令|令牌|密钥|凭据)\s*[:=：]\s*\S"
    r"|\bbearer\s+[a-z0-9_./+=-]{8,}|\b(?:[rs]k-|gh[pousr]_|xox[abprs]-)[a-z0-9_-]{12,}"
    r"|\beyJ[a-z0-9_-]{8,}\.[a-z0-9_-]{8,}\.[a-z0-9_-]{8,}",
    re.IGNORECASE,
)
_REQUEST_CREDENTIAL = re.compile(
    r"密码|口令|令牌|密钥|凭据|\b(?:password|passwd|token|secret|credential|authorization|api[_ -]?key)\s+\S",
    re.IGNORECASE,
)
_REQUEST_PREAMBLE = re.compile(
    r"^(?:(?:请|帮我|麻烦|先|进行)\s*|在[^，。！？,!?]{1,28}?(?:系统|环境|节点|主机|服务器|测试机|集群)上\s*)+",
)
_REQUEST_ACTION = re.compile(
    r"^(?:重启|启动|停止|部署|发布|检查|核验|查看|查询|升级|更新|回滚|清理|安装|卸载|配置|同步|修复|巡检|"
    r"创建|删除|恢复|启用|禁用|restart\b|start\b|stop\b|deploy\b|check\b|verify\b|inspect\b|update\b|rollback\b)",
    re.IGNORECASE,
)
_REQUEST_SUFFIX = re.compile(r"的(?:运维|维护|操作|自动化)?任务$")
_VERBOSE_STATE_REQUEST = re.compile(r"并自动(?:查看|检查|查询)(?:(?:服务|进程|组件|应用|容器|实例)的?)?(?:运行)?状态$")
_TITLE_CJK_BOUNDARY = re.compile(r"(?<=[\u3400-\u9fff])(?=[A-Za-z0-9])|(?<=[A-Za-z0-9])(?=[\u3400-\u9fff])")


def _allowed_title(title: str, *, explicit: bool, script: str) -> bool:
    return (
        any(char.isalnum() for char in title)
        and len(title) <= (80 if explicit else 48)
        and not _SCRIPT_FORM.search(title)
        and not _SECRET_OR_URL.search(title)
        and not any(title == line.strip() for line in script.splitlines())
    )


def _title_from_request(request: str, script: str) -> str:
    if (
        not isinstance(request, str)
        or len(request) > 160
        or not request.isprintable()
        or _SCRIPT_FORM.search(request)
        or _SECRET_OR_URL.search(request)
        or _REQUEST_CREDENTIAL.search(request)
    ):
        return ""
    title = _REQUEST_PREAMBLE.sub("", request.strip().rstrip("。！？.!?")).strip()
    title = _REQUEST_SUFFIX.sub("", title).strip()
    action = _REQUEST_ACTION.match(title)
    if not action:
        return ""
    object_text = title[action.end() :].strip()
    if not object_text or re.search(r"[。！？]", title) or _SCRIPT_FORM.search(object_text):
        return ""
    title = _VERBOSE_STATE_REQUEST.sub("并核验状态", title)
    title = _TITLE_CJK_BOUNDARY.sub(" ", " ".join(title.split()))
    if title not in _GENERIC_OPERATION_TITLES and _allowed_title(title, explicit=False, script=script):
        return title
    return ""


def resolve_job_title(proposed: str, *, user_text: str, pending_title: str, phase: str, script: str, task_requests: Sequence[str] = ()) -> str:
    """使用简短的候选名称，确认续接时恢复已展示的原始名称。"""
    if pending_title:
        return pending_title
    fallback = _PHASE_TITLE.get(phase, _PHASE_TITLE["operation"])
    title = proposed.strip() if isinstance(proposed, str) and proposed.isprintable() else ""
    explicit = bool(title and title in user_text)
    generic = not explicit and (title == "自定义脚本" or (phase == "operation" and title in _GENERIC_OPERATION_TITLES))
    if not generic and _allowed_title(title, explicit=explicit, script=script):
        return title
    if phase == "operation":
        for request in reversed(task_requests):
            if title := _title_from_request(request, script):
                return title
    return fallback
