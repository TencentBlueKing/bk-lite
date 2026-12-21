"""Recognize explicit target lists in job instructions."""

import ipaddress
import re

_QUOTED = re.compile(
    r"""```[\s\S]*?(?:```|\Z)|~~~[\s\S]*?(?:~~~|\Z)|`[^`\n]*`|“[^”\n]*”|「[^」\n]*」|"[^"\n]*"|'[^'\n]*'|^[ \t]*>[^\n]*""",
    re.MULTILINE,
)
_NON_TARGET_CONTEXT = re.compile(r"(?:日志|输出|报错|示例)(?:内容|文本|片段)?\s*[:：]")
_LOG_REFERENCE = re.compile(r"^(?:日志|输出|报错|记录)\s*(?:中|里)(?:的|\s)")
_AMBIGUOUS_SCOPE = re.compile(
    r"排除|除外|除(?:了|去)[^\n。；;]*?以外|不包括|不含|跳过|例外|但不(?:在|对|执行)|不要\s*(?:在|对|执行|运行)|也(?:要)?(?:执行|运行)|"
    r"(?:源主机|源节点|来源主机|来源节点)|"
    r"(?:源|来源|source(?: hosts?)?)\s*[:：](?!\s*(?:节点管理|作业管理|node_mgmt\b|manual\b|job_mgmt\b))|"
    r"从[^\n。；;]*(?:到|至)\s*\w|\b(?:except|excluding|skip|between|versus)\b|"
    r"\bfrom\b[^\n。；;]*\bto\b",
    re.IGNORECASE,
)
_ZH_CLAUSE = r"(?:\A|[，,。！？；;\n]|并(?=在)|再(?=在))\s*(?:(?:请|帮我|麻烦|再|然后|改为|改成|改到|换到)\s*)*"
_ZH_ACTION = r"(?:执行|运行|查询|查看|检查|读取|采集|获取|列出|核验|部署|安装|重启|启动|停止|更新|下发)"
_ZH_LOCATION = re.compile(
    _ZH_CLAUSE + r"(?:在|到)\s*(?:(?:以下|下列)(?:主机|节点|服务器)?\s*)?(?P<targets>[^\n。！？；;]+?)\s*(?:上|内)\s*(?=(?:" + _ZH_ACTION + r"|[，,]))"
)
_ZH_DIRECT = re.compile(_ZH_CLAUSE + r"对\s*(?P<targets>[^\n。！？；;]+?)(?:\s+(?=" + _ZH_ACTION + r")|(?=(?:执行|运行)(?:作业|脚本|命令)))")
_ZH_POSSESSIVE = re.compile(
    _ZH_CLAUSE + r"(?:查询|查看|检查|读取|采集|获取|列出|核验)\s*(?P<targets>[^\n。！？；;]+?)\s*的\s*" + r"(?=(?:/|目录|文件|日志|磁盘|进程|内存|系统|配置|运行状态|状态|CPU))",
    re.IGNORECASE,
)
_EN_ACTION = r"(?:run|execute|check|inspect|list|read|collect|deploy|restart|reboot)"
_EN_LOCATION = re.compile(
    r"(?:\A|[\n;])\s*(?:please\s+)?"
    + _EN_ACTION
    + r"\b[^\n;]*?\bon\s+(?P<targets>[^\n;]+?)\s*[.!?]?\s*(?=\Z|[\n;]|,\s*(?:then\s+)?"
    + _EN_ACTION
    + r"\s+\S)",
    re.IGNORECASE,
)
_EN_FRONT_LOCATION = re.compile(r"(?:\A|[\n;])\s*(?:please\s+)?on\s+(?P<targets>[^\n;]+?),\s*(?=" + _EN_ACTION + r"\b)", re.IGNORECASE)
_REPLACE_TARGET = re.compile(
    _ZH_CLAUSE + r"(?:把|将)\s*(?:本次|整批)?(?:作业目标|执行目标|目标|主机|节点|服务器)(?:列表)?\s*" r"(?:改为|改成|换为|换成|替换为|替换成|调整为)\s*(?P<targets>[^\n。！？；;]+)"
)
_COUNT = r"[0-9]+|[一二两三四五六七八九十]"
_HEADER = re.compile(
    r"(?:\A|[\n。；;，])\s*(?:请\s*)?(?:(?:目标)?(?:主机|节点|服务器)(?:列表)?|执行目标|"
    rf"在?(?:以下|下列)\s*(?:(?P<count>{_COUNT})\s*台\s*)?(?:主机|节点|服务器)(?:上)?(?:执行(?:作业|脚本)?|运行(?:作业|脚本)?)?|"
    r"(?:target\s+)?hosts)\s*(?:如下)?\s*[:：][ \t]*",
    re.IGNORECASE,
)
_ACTION_LINE = re.compile(
    r"(?:请\s*)?" + _ZH_ACTION + r"(?=\s|[:：]|(?:作业|脚本|命令)\s*[:：])|" r"(?:命令|操作|作业|脚本|来源)\s*[:：]|(?:please\s+)?" + _EN_ACTION + r"\s+",
    re.IGNORECASE,
)
_SEPARATOR = re.compile(
    r"\s*[,，、\n]\s*|\s+(?:以及|和|与|及|and)\s+|(?<=[A-Za-z0-9:\]])(?:以及|和|与|及)(?=[A-Za-z0-9:\[])",
    re.IGNORECASE,
)
_TARGET_COUNT = re.compile(rf"(?:\s+|(?:这|共)\s*)({_COUNT})\s*(?:台(?:主机|节点|服务器)?|个(?:节点|目标))\s*$")
_CHINESE_COUNTS = dict(zip("一二三四五六七八九十两", (*range(1, 11), 2)))
_CONJUNCTION = re.compile(r"^(?:以及|和|与|及|and)\s+", re.IGNORECASE)
_REFERENCE = re.compile(r"[A-Za-z0-9\u3400-\u9fff](?:[A-Za-z0-9\u3400-\u9fff_-]*[A-Za-z0-9\u3400-\u9fff])?\Z")
_HOST_LETTER = re.compile(r"[A-Za-z\u3400-\u9fff]")
_TARGET_REVISION = re.compile(
    r"(?:\A|[。！？；，,\n])\s*(?:请\s*)?(?:(?:只|仅)\s*(?:在|对|跑|执行第|运行第)|不在|"
    r"(?:把|将)?\s*(?:本次|整批)?\s*(?:作业目标|目标主机|主机列表|目标|主机|节点|服务器)\s*(?:改|换|替换|调整|减少|增加)|"
    r"(?:去掉|移除|排除|追加|更换)(?!\s*(?:脚本|命令|参数|输出|核验))\s*[^\n。！？]{1,60}|换到)"
)


def requests_job_target_revision(text: str) -> bool:
    return bool(_TARGET_REVISION.search(text) or mentions_explicit_job_target_batch(text))


def _host_reference(token: str) -> str | None:
    if not token or len(token) > 128:
        return None
    bracketed = token.startswith("[") and token.endswith("]")
    address = token[1:-1] if bracketed else token
    if "%" not in address:
        try:
            parsed = ipaddress.ip_address(address)
        except ValueError:
            pass
        else:
            return address if not bracketed or parsed.version == 6 else None
    labels = token.split(".")
    if _HOST_LETTER.search(labels[-1]) and all(_REFERENCE.fullmatch(label) for label in labels):
        return token
    return None


def _split_candidates(body: str) -> tuple[str, ...]:
    body = body.strip().rstrip("。！？")
    count = _TARGET_COUNT.search(body)
    parts = _SEPARATOR.split(body[: count.start()] if count else body)
    refs = tuple(_CONJUNCTION.sub("", part.strip()) if index else part.strip() for index, part in enumerate(parts))
    return _check_reference_count(refs, count[1]) if count else refs


def _check_reference_count(refs: tuple[str, ...], count: str) -> tuple[str, ...]:
    expected = str(_CHINESE_COUNTS.get(count, count)).lstrip("0")
    return refs if str(len(refs)) == expected else (*refs, "")


def _header_candidates(text: str, header: re.Match[str]) -> tuple[str, ...]:
    rows = []
    for line in text[header.end() :].strip().splitlines():
        line = line.strip()
        if not line:
            continue
        if rows and _ACTION_LINE.match(line):
            break
        rows.append(re.sub(r"^(?:[-*•]|\d+[.)、])\s+", "", line))
    refs = _split_candidates("\n".join(rows))
    return _check_reference_count(refs, header["count"]) if header["count"] else refs


def _candidate_lists(text: str) -> list[tuple[str, ...]]:
    if _NON_TARGET_CONTEXT.search(text):
        return []
    headers = list(_HEADER.finditer(text))
    lists = [_header_candidates(text, header) for header in headers]
    for pattern in (_ZH_LOCATION, _ZH_DIRECT, _ZH_POSSESSIVE, _EN_LOCATION, _EN_FRONT_LOCATION, _REPLACE_TARGET):
        for match in pattern.finditer(text):
            if any(header.start() <= match.start() < header.end() for header in headers):
                continue
            body = match["targets"]
            if pattern is not _ZH_POSSESSIVE or not _LOG_REFERENCE.match(body):
                lists.append(_split_candidates(body))
    return lists


def explicit_job_target_refs(text: str, *, allow_single: bool = False) -> tuple[str, ...]:
    """Return one clearly delimited group of host references."""
    text = _QUOTED.sub(" \ufffd ", text.strip())
    if _AMBIGUOUS_SCOPE.search(text):
        return ()
    lists = _candidate_lists(text)
    minimum = 1 if allow_single else 2
    if len(lists) != 1 or len(lists[0]) < minimum:
        return ()
    refs = tuple(ref for target in lists[0] if (ref := _host_reference(target)) is not None)
    return refs if len(refs) == len(lists[0]) else ()


def mentions_explicit_job_target_batch(text: str) -> bool:
    """Detect an explicit-looking batch, including invalid or conflicting lists."""
    lists = _candidate_lists(_QUOTED.sub(" \ufffd ", text.strip()))
    if any(len(targets) > 1 and any(targets) for targets in lists):
        return True
    targets = {ref.casefold() for candidates in lists for target in candidates if (ref := _host_reference(target)) is not None}
    return len(targets) > 1
