"""隔离 Compose 验收的 HTTPS 探针。probe 只读，两项写操作须由主程序显式放行。"""

import hashlib
import json
import os
import re
from http.client import HTTPException, HTTPSConnection
from time import monotonic
from urllib.parse import urlencode, urlsplit

_GATEWAY = "/openapi/v1/itsp/tickets"
_LIST = "/api/proxy/itsm/api/tickets"
_MENU = "/api/v1/core/api/get_user_menus/?name="
_HEALTH = "/api/v1/itsm/api/health/"
_LEGACY = "/openapi/v1/itsm/openapi/v1/ticket/detail/?id="
_OPERATE = _GATEWAY + "/operate"
_LIMIT = 2 * 1024 * 1024
_TIMEOUT = 10
_BOUNDARY = "itsp-compose-attachment"


class ProbeError(RuntimeError):
    """只携带固定阶段名和原因，不包含地址、凭据、响应正文或用户信息。"""


def _check(condition, message):
    if not condition:
        raise ProbeError(message)


def _env(name, pattern=r"[0-9a-fA-F]{64}"):
    value = os.environ.get(name, "")
    _check(re.fullmatch(pattern, value), name + " 缺失或格式错误")
    return value


def _ms(start):
    return round((monotonic() - start) * 1000, 2)


def _positive(value):
    return type(value) is int and value > 0


class _Site:
    def __init__(self, base_url):
        try:
            origin = urlsplit(base_url)
            _check(
                origin.scheme == "https"
                and origin.hostname
                and origin.username is None
                and origin.port != 0
                and origin.path in ("", "/")
                and not re.search(r"[\\?#\x00-\x20\x7f]", base_url),
                "验收地址必须为无凭据的 HTTPS 站点根地址",
            )
            self.host, self.port = origin.hostname, origin.port or 443
        except ValueError:
            raise ProbeError("验收地址无效") from None

    def request(self, stage, path, token=None, body=None):
        # 直连唯一站点，使用系统受信 CA（含 SSL_CERT_FILE），不使用代理、不跟随重定向、不重发。
        headers = {"Accept-Language": "zh-Hans", "Cache-Control": "no-cache"}
        if token:
            if path.startswith("/openapi/"):
                headers["Authorization"] = "Bearer " + token
            else:
                headers["Api-Authorization"] = token
        payload = None
        if isinstance(body, bytes):
            headers["Content-Type"] = "multipart/form-data; boundary=" + _BOUNDARY
            payload = body
        elif body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body).encode()
        try:
            start = monotonic()
            conn = HTTPSConnection(self.host, self.port, timeout=_TIMEOUT)
            try:
                conn.request("POST" if payload else "GET", path, payload, headers)
                with conn.getresponse() as response:
                    data = bytearray()
                    while chunk := response.read1(65536):
                        data.extend(chunk)
                        _check(len(data) <= _LIMIT and monotonic() - start <= _TIMEOUT, stage + " 响应超限")
                    _check(not response.length, stage + " 响应不完整")
                    return response.status, response.headers, bytes(data)
            finally:
                conn.close()
        except (HTTPException, OSError, ValueError):
            raise ProbeError(stage + " 连接、证书或超时异常") from None

    def api(self, stage, path, token=None, body=None, *, expected=200, kind=dict):
        status, headers, data = self.request(stage, path, token, body)
        _check(status == expected, stage + f" HTTP {status}")
        _check(headers.get_content_type() == "application/json", stage + " 非 JSON")
        try:
            obj = json.loads(data)
        except (ValueError, RecursionError):
            raise ProbeError(stage + " JSON 无效") from None
        _check(isinstance(obj, dict), stage + " 响应结构无效")
        if expected != 200:
            _check(obj.get("result") is False and not obj.get("data"), stage + " 拒绝语义异常")
            return obj
        if path.startswith(_LEGACY):
            _check(str(obj.get("code")) == "20000" and obj.get("result") is not False, stage + " 业务失败")
        else:
            _check(obj.get("result") is True, stage + " 业务失败")
        _check(isinstance(obj.get("data"), kind), stage + " 数据结构无效")
        return obj["data"]


def _login(site):
    status, headers, page = site.request("旧版登录入口", "/itsm/?third_login_code=bklite")
    location = headers.get("Location", "")
    if status in (301, 302, 303, 307, 308):
        try:
            target = urlsplit(location)
            local = location.startswith("/") and not location.startswith("//")
            same_origin = target.scheme == "https" and target.hostname == site.host and target.username is None and (target.port or 443) == site.port
        except ValueError:
            raise ProbeError("旧版登录跳转地址无效") from None
        _check(
            (local or same_origin)
            and "\\" not in location
            and re.match(r"^/(?:itsm|auth|login)(?:/|$)", target.path)
            and not (target.path == "/itsm/" and target.query == "third_login_code=bklite"),
            "旧版登录跳转异常",
        )
    else:
        _check(
            status == 200
            and headers.get_content_type() == "text/html"
            and b"<html" in page.lower()
            and b"itsm" in page.lower()
            and b"/_next/" not in page,
            "旧版登录页异常",
        )


def _old_ticket(site):
    ticket_id = _env("ITSM_TICKET_ID", r"[1-9][0-9]{0,63}")
    token = _env("ITSM_TOKEN")
    start = monotonic()
    row = site.api("旧版工单", _LEGACY + ticket_id, token)
    _check(
        str(row.get("id")) == ticket_id
        and all(isinstance(row.get(k), str) and row[k] for k in ("sn", "title", "status"))
        and isinstance(row.get("end_at"), (str, type(None))),
        "旧版工单不匹配",
    )
    fields = [ticket_id, row["sn"], row["title"], row["status"], row.get("end_at")]
    digest = hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
    return {"legacy_sha256": digest, "legacy_ms": _ms(start)}


def legacy(base_url):
    site = _Site(base_url)
    _login(site)
    return _old_ticket(site)


def continuity(base_url, expected):
    site = _Site(base_url)
    try:
        _login(site)
        entry = True
    except ProbeError:
        entry = False
    try:
        gateway = _old_ticket(site)["legacy_sha256"] == expected
    except ProbeError:
        gateway = False
    return {"entry": entry, "gateway": gateway, "ok": entry and gateway}


def _actors(site, *, handler=False):
    tokens = [_env("ITSP_TOKEN"), _env("ITSP_OUTSIDE_TOKEN")]
    if handler:
        tokens.append(_env("ITSP_HANDLER_TOKEN"))
    users, teams = set(), []
    for token in tokens:
        info = site.api("试点身份", "/openapi/v1/_me", token)
        groups = info.get("groups")
        roles = info.get("roles")
        _check(
            isinstance(roles, list)
            and all(isinstance(r, str) for r in roles)
            and not {
                "admin",
                "system-manager--admin",
                "auditor",
                "system-manager--auditor",
                "itsp--admin",
                "itsp--auditor",
                "itsp--module_admin",
                "itsp--module_auditor",
            }.intersection(roles),
            "请使用普通试点身份",
        )
        _check(
            info.get("credential_type") == "api_token"
            and isinstance(groups, list)
            and len(groups) == 1
            and isinstance(groups[0], dict)
            and _positive(groups[0].get("id"))
            and all(isinstance(info.get(k), str) and info[k] for k in ("domain", "user")),
            "试点身份或组织无效",
        )
        users.add((info["domain"], info["user"]))
        teams.append((info["domain"], groups[0]["id"]))
    _check(len(users) == len(tokens) and teams[0] != teams[1] and (not handler or teams[2] == teams[0]), "试点用户或组织未隔离")
    return tokens


def _page(site, token, path=_GATEWAY, *, complete=False, **filters):
    size = 500 if complete else 20
    query = urlencode({"page": 1, "page_size": size, **filters})
    data = site.api("新版网关列表" if path == _GATEWAY else "新版代理列表", path + "?" + query, token)
    items, count = data.get("items"), data.get("count")
    _check(
        isinstance(items, list)
        and type(count) is int
        and len(items) == min(count, size)
        and (not complete or count <= size)
        and all(isinstance(i, dict) and _positive(i.get("id")) and i.get("sn") and i.get("title") for i in items),
        "新版列表数据异常",
    )
    return items


def _detail(site, token, row):
    detail = site.api("新版详情", _LIST + "/" + str(row["id"]), token)
    _check(
        all(detail.get(k) == row[k] for k in ("id", "sn", "title"))
        and detail.get("status")
        and detail.get("engine_pending") is False
        and isinstance(detail.get("tasks"), list),
        "新版工单详情或引擎状态异常",
    )
    return detail


def _lookup(site, token, sn, tab="all"):
    _check(isinstance(sn, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", sn), "新版单号无效")
    rows = [i for i in _page(site, token, _LIST, q=sn, tab=tab) if i["sn"] == sn]
    _check(len(rows) == 1, "指定工单未在预期列表唯一命中")
    return rows[0]


def _outside(site, token, row):
    # 外组织可以有自己的工单。针对目标单分别核对网关、代理筛选和同一路径详情。
    for items in (_page(site, token, complete=True), _page(site, token, _LIST, q=row["sn"])):
        _check(all(i["id"] != row["id"] and i["sn"] != row["sn"] for i in items), "外组织可见指定工单")
    site.api("外组织详情必须拒绝", _LIST + "/" + str(row["id"]), token, expected=404)


def probe(base_url: str, mode: str) -> dict:
    _check(mode in ("legacy", "off", "on"), "无效的验收模式")
    site = _Site(base_url)
    platform = _env("PLATFORM_TOKEN")
    result = legacy(base_url)
    start = monotonic()
    menus = site.api("平台菜单", _MENU + "system-manager", platform, kind=list)
    _check(menus and all(isinstance(item, dict) and item for item in menus), "平台菜单为空或异常")
    result["menu_ms"] = _ms(start)
    status, headers, page = site.request("新版门户", "/itsp/portal")
    missing = status == 404 or (status == 200 and b"NEXT_HTTP_ERROR_FALLBACK;404" in page)
    if mode != "on":
        _check(missing, "关停时门户仍可达或异常")
        _check(site.request("关停时健康路由", _HEALTH, platform)[0] == 404, "关停时健康路由异常")
        absent = site.api("关停时网关", _GATEWAY, platform, expected=404)
        _check(absent.get("code") == "NOT_FOUND", "关停时网关未摘除")
        _check(not site.api("关停时菜单", _MENU + "itsp", platform, kind=list), "关停时菜单仍可见")
        return result

    _check(
        status == 200 and not missing and headers.get_content_type() == "text/html" and b"/_next/" in page and (b"itsp" in page or b"itsm" in page),
        "新版门户未就绪",
    )
    result.update(readiness(base_url))
    applicant, outside = _actors(site)
    menus = site.api("新版菜单", _MENU + "itsp", applicant, kind=list)
    _check(menus and all(isinstance(item, dict) and item for item in menus), "新版菜单为空或异常")
    start = monotonic()
    _page(site, applicant)
    result["gateway_ms"] = _ms(start)
    start = monotonic()
    _page(site, applicant, _LIST)
    result["ticket_ms"] = _ms(start)
    sn = os.environ.get("ITSP_TICKET_SN")
    if sn:
        row = _lookup(site, applicant, sn)
        _detail(site, applicant, row)
        _check(sum(x["sn"] == sn and x["id"] == row["id"] for x in _page(site, applicant, complete=True)) == 1, "申请人网关未唯一命中受控单")
        _outside(site, outside, row)
    else:
        _page(site, outside)
    result["scope_checked"] = bool(sn)
    return result


def available(base_url, mode):
    # 只用于启动等待。授权、组织边界、旧单和业务内容核对在等待结束后执行一次。
    site = _Site(base_url)
    site.api("平台就绪", _MENU + "system-manager", _env("PLATFORM_TOKEN"), kind=list)
    status = site.request("Web 就绪", "/itsp/portal")[0]
    _check(status in (200, 404), "Web 尚未就绪")
    if mode == "on":
        readiness(base_url)


def readiness(base_url: str) -> dict:
    """免登录检查候选后端与 Flowable 的实际连通性。"""
    start = monotonic()
    health = _Site(base_url).api("Flowable 健康检查", _HEALTH)
    _check(health.get("reachable") is True and health.get("status_code") == 200, "Flowable 不可达")
    return {"health_ms": _ms(start)}


def outage(base_url: str) -> dict:
    """仅在外部已主动停止 Flowable 时调用。配置缺失、路由 404 和 5xx 均不算通过。"""
    site = _Site(base_url)
    result = legacy(base_url)
    start = monotonic()
    health = site.api("引擎中断检查", _HEALTH)
    _check(
        health.get("reachable") is False
        and "status_code" in health
        and health["status_code"] is None
        and health.get("detail") in ("ConnectionError", "ConnectTimeout", "ReadTimeout", "Timeout"),
        "健康接口未明确报告引擎连接中断",
    )
    result["health_ms"] = _ms(start)
    return result


def _title(marker):
    _check(isinstance(marker, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", marker), "合成单标记格式无效")
    return "ITSP Compose 验收 " + marker


def _task(detail, node, action):
    tasks = detail["tasks"]
    _check(len(tasks) == 1 and isinstance(tasks[0], dict), "未到唯一预期待办")
    task = tasks[0]
    _check(
        task.get("node_id") == node
        and _positive(task.get("id"))
        and task.get("status") in ("pending", "claimed")
        and task.get("can_operate") is True
        and isinstance(task.get("allowed_actions"), list)
        and action in task["allowed_actions"],
        "待办节点、授权或动作不匹配",
    )
    return {"ticket_id": detail["id"], "task_id": task["id"], "action": action}


def _operate(site, token, body):
    result = site.api("办理合成单", _OPERATE, token, body)
    _check(result.get("id") == body["ticket_id"] and result.get("status"), "办理回执异常")


def _attach(site, applicant, outside, ticket_id, marker):
    content = f"ITSP acceptance {marker}"
    context = json.dumps({"ticket_id": ticket_id})
    form = (
        f'--{_BOUNDARY}\r\nContent-Disposition: form-data; name="context"\r\n\r\n{context}\r\n'
        f'--{_BOUNDARY}\r\nContent-Disposition: form-data; name="file"; filename="acceptance.txt"\r\n'
        f"Content-Type: text/plain\r\n\r\n{content}\r\n--{_BOUNDARY}--\r\n"
    ).encode("ascii")
    signed = site.api("上传合成附件", "/api/proxy/itsm/api/attachments/presign", applicant, form)
    receipt = signed.get("receipt")
    _check(isinstance(receipt, str) and receipt, "上传回执无效")
    path = f"{_LIST}/{ticket_id}/attachments"
    item = site.api("登记合成附件", path, applicant, {"receipt": receipt})
    _check(_positive(item.get("id")) and item.get("size") == len(content), "附件登记结果异常")
    download = f"{path}/{item['id']}?download=1"
    status, _, data = site.request("读取合成附件", download, applicant)
    _check(status == 200 and data == content.encode("ascii"), "合成附件内容异常")
    site.api("外组织附件必须拒绝", download, outside, expected=404)


def create_pending(base_url: str, marker: str, *, attachment: bool = False) -> dict:
    """使用已发布的试点服务创建一次。失败后按 marker 人工核对，禁止自动重试。"""
    site = _Site(base_url)
    title = _title(marker)
    workflow = _env("ITSP_WORKFLOW_KEY", r"[A-Za-z0-9_.-]{1,64}")
    applicant, outside, handler = _actors(site, handler=True)
    for token in (applicant, outside, handler):
        _page(site, token)
    _check(not _page(site, applicant, _LIST, q=marker), "标记已存在，停止建单")
    start = monotonic()
    created = site.api("创建合成单", _GATEWAY, applicant, {"workflow_key": workflow, "title": title})
    row = _lookup(site, applicant, created.get("sn"), "created")
    _check(row["id"] == created.get("id") and row["title"] == title, "新建工单身份不匹配")
    submit = _task(_detail(site, applicant, row), "submit", "submit")
    submitted = monotonic()
    _operate(site, applicant, submit)
    mine = _lookup(site, handler, row["sn"], "mine")
    elapsed, request_ms = _ms(submitted), _ms(start)
    _check(mine["id"] == row["id"] and mine["title"] == title, "合成单未到指定处理人")
    approval = _task(_detail(site, handler, row), "approve", "approve")
    _outside(site, outside, row)
    if attachment:
        denied = site.api("跨组织办理必须拒绝", _OPERATE, outside, approval, expected=403)
        _check(denied.get("code") == "TEAM_OUT_OF_SCOPE", "外组织办理未被组织边界拒绝")
        _check(_task(_detail(site, handler, row), "approve", "approve") == approval, "越权请求改变了待办")
        _attach(site, applicant, outside, row["id"], marker)
    return {"sn": row["sn"], "submit_ms": elapsed, "request_ms": request_ms}


def finish_pending(base_url: str, sn: str, marker: str) -> dict:
    """仅审批并办结本次合成单。同一审批的负向验证只在明确成功且已到下一节点后触发。"""
    site = _Site(base_url)
    title = _title(marker)
    applicant, outside, handler = _actors(site, handler=True)
    row = _lookup(site, applicant, sn, "created")
    _check(row["title"] == title and _lookup(site, handler, sn, "mine")["id"] == row["id"], "待办理工单与本轮标记不符")
    _outside(site, outside, row)
    approve = _task(_detail(site, handler, row), "approve", "approve")
    start = monotonic()
    _operate(site, handler, approve)
    handle = _task(_detail(site, handler, row), "handle", "submit")
    _check(handle["task_id"] != approve["task_id"], "审批后未切换待办")
    rejected = site.api("重复审批必须拒绝", _OPERATE, handler, approve, expected=400)
    _check(rejected.get("code") == "BUSINESS_REJECTED" and rejected.get("message") == "工单操作无效", "未明确拒绝重复审批")
    _check(_task(_detail(site, handler, row), "handle", "submit") == handle, "重复审批改变待办")
    _operate(site, handler, handle)
    done = _detail(site, applicant, row)
    _check(done["status"] == "finished" and not done["tasks"], "合成单未办结")
    return {"finish_ms": _ms(start), "duplicate_rejected": True}
