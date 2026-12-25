"""仪表盘对话决定数据从哪来。

对外结果有复用、选定、直接配置、离开去检索、说明可复用项、追问、询问是否新增、待确认、已保存、取消和保存失败。
是否新增和确认保存是两步。确认必须是后一句用户原话。保存走手建的连接和数据源接口。
"""

from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import urlsplit

from django.core import signing
from django.core.cache import cache
from django.db import transaction
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.core.logger import operation_analysis_logger as logger
from apps.operation_analysis.constants.import_export import SENSITIVE_PLACEHOLDER, is_sensitive_field_name
from apps.operation_analysis.services.dashboard_proposal_service import displayable_query, user_utterance, utterance_supplies_origin

_LEDGER_SALT = "operation_analysis.dashboard_data_origin.v1"
_LEDGER_MAX_AGE = 12 * 60 * 60
_ORIGIN_STATE_PREFIX = "operation_analysis:dashboard_data_origin"
_ORIGIN_STATE_TTL = _LEDGER_MAX_AGE
_CONNECTION_TYPES = {"mysql", "postgresql", "rest_api", "elasticsearch"}
_SOURCE_TYPES = _CONNECTION_TYPES | {"prometheus", "nats", "excel"}
_WIDGET_QUERY_TYPES = {"prometheus"}


def origin_source_types() -> tuple[str, ...]:
    return tuple(sorted(_SOURCE_TYPES))


def origin_identity_fields(source_type: str) -> list[str]:
    if source_type not in _SOURCE_TYPES or source_type == "excel":
        return ["file"] if source_type == "excel" else []
    return _identity_missing({"source_type": source_type}, [])


def origin_create_fields(source_type: str) -> list[str]:
    if source_type in {"mysql", "postgresql"}:
        return ["database", "username", "password"]
    return []


def origin_optional_auth_fields(source_type: str) -> list[str]:
    if source_type in {"prometheus", "rest_api", "elasticsearch"}:
        return ["username", "password"]
    return []


_MISSING_LABELS = {
    "source_type": "数据源类型",
    "file": "Excel 文件",
    "address": "地址",
    "host": "地址",
    "port": "端口",
    "database": "数据库",
    "username": "用户名",
    "password": "密码",
    "sql": "SQL",
    "query": "查询",
    "path": "接口",
    "index": "索引",
    "rest_api": "接口",
    "namespace": "已有命名空间",
}
_MISSING_ORDER = (
    "source_type",
    "file",
    "address",
    "host",
    "port",
    "database",
    "username",
    "password",
    "sql",
    "query",
    "path",
    "index",
    "rest_api",
    "namespace",
)
_CONFIRM_RE = re.compile(r"^(确认(保存)?|好的?|可以|同意|保存|是|yes|ok|就按这个|按这个保存)[。.!！]?$", re.I)
_CANCEL_RE = re.compile(r"^(?:(?:请|帮我|那|先)?(?:停止|取消|算了|停下|不要了|先别动)(?:吧|啊|了)?|不用了|不要(?:保存)?|先不要|否|不)[。.!！]?$")
_DATASOURCE_OBJECT_RE = re.compile(r"(?:新增|新建|添加|另建|单独建|再建|建一条|建一个).{0,24}(?:数据源|连接)")
_RESTATE_CREATE_RE = re.compile(r"^(?:另建一条|单独建(?:一条)?|单独新建|(?:仍然|还是|仍要|还要)?要?(?:单独|另)?(?:新建|新增|再建)(?:一条)?)[。.!！]?$")
_ACCEPT_OFFER_RE = re.compile(
    r"^(?:是的?[，,])?(?:新增|新建|添加|要新增|同意新增|同意|需要新增|可以新增|要|是|好的?|可以|行|yes|ok)[。.!！]?$",
    re.I,
)
_OTHER_ADD_OBJECT_RE = re.compile(r"(?:新增|新建|添加)一[个条](?!数据源|连接)")
_USE_EXISTING_RE = re.compile(r"用已有|用现有|用这个|用原来|不要新建|不新建|不用新建")
_PHASES = {"offered", "accepted", "disclosed", "staged"}
_DB_ADDRESS_RE = re.compile(r"^(?P<host>[^/:]+):(?P<port>\d+)/(?P<database>[^/]+)$")
_HOST_PORT_RE = re.compile(r"^(?P<host>[^/:]+):(?P<port>\d+)$")
_TYPE_PHRASES = (
    ("rest_api", ("rest api", "rest_api", "restapi")),
    ("postgresql", ("postgresql", "postgres")),
    ("elasticsearch", ("elasticsearch",)),
    ("prometheus", ("prometheus",)),
    ("mysql", ("mysql",)),
    ("excel", ("excel",)),
    ("nats", ("nats",)),
)
_CHART_PHRASES = (
    ("line", ("折线图", "折线")),
    ("bar", ("柱状图", "柱图")),
    ("single", ("单值图", "单值")),
    ("pie", ("饼图",)),
    ("table", ("表格",)),
)
_UTTERANCE_URL_RE = re.compile(r"https?://[^\s，。,]+", re.I)
_UTTERANCE_HOST_RE = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}:\d+")
_UTTERANCE_INTERFACE_RE = re.compile(r"接口[:：\s]+([A-Za-z0-9_./-]+)")
_UTTERANCE_QUERY_RE = re.compile(r"(?:查询|PromQL|promql)[:：\s]*([A-Za-z_][\w{}:]*)", re.I)
_UTTERANCE_SQL_RE = re.compile(r"(SELECT\s[^，。;；]+)", re.I)
_SELECT_RE = re.compile(r"select\s+(?P<cols>.+?)\s+from\s", re.I | re.S)
_FIELD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PROMETHEUS_FIELDS = (
    ("name", "string", "时间"),
    ("value", "number", "值"),
    ("series", "string", "序列"),
)
_CANVAS_ID_KEYS = {"dataSource", "dataSourceId"}


class _SaveFailed(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def actor_for_user_info(user_info: dict):
    """按手建同一套权限装载调用人。装载失败就没有任何数据源权限。"""
    from apps.base.models import User

    username = str((user_info or {}).get("user") or "")
    domain = str((user_info or {}).get("domain") or "")
    team = (user_info or {}).get("team")
    user = User.objects.filter(username=username, domain=domain).first()
    if user is None:
        user = User(username=username, domain=domain)
        user.is_superuser = False
        user.permission = {}
        return user
    if getattr(user, "is_superuser", False):
        return user
    try:
        from apps.core.backends import APISecretAuthBackend

        APISecretAuthBackend()._populate_user_permissions(user, int(team))
    except Exception as exc:
        logger.warning(
            "event=dashboard_origin_permission_load_failed failed_stage=permission error_type=%s",
            type(exc).__name__,
        )
        user.is_superuser = False
        user.permission = {}
    return user


def resolve_dashboard_data_origin(
    *,
    utterance: str,
    intent: dict,
    ledger: str,
    actor,
    team_id: int,
    group_ids=None,
    conversation_key: str = "",
    editing_dashboard_id=None,
    edit_state_too_long: bool = False,
    canvas_id=None,
    surface: str = "",
    task_seq=None,
) -> dict:
    text = user_utterance(utterance or "").strip()
    body = intent if isinstance(intent, dict) else {}
    conversation_key = str(conversation_key or "").strip()
    editing_dashboard_id = _positive_id(editing_dashboard_id)
    edit_state_too_long = edit_state_too_long is True
    if conversation_key:
        token = _recall_origin_state(conversation_key, actor, team_id)
    else:
        token = str(ledger or "")
    state = _load_ledger(token, actor, team_id)
    _remember_origin_goal(state, text, canvas_id=canvas_id, surface=surface, task_seq=task_seq)
    if _is_cancel(text):
        state["staged"] = None
        state["staged_utterance"] = ""
        state["phase"] = ""
        state["disclosed_ids"] = []
        state["collected"] = {}
        state["goal"] = ""
        state["surface"] = ""
        state["canvasId"] = ""
        state["taskSeq"] = None
        result = _emit(state, actor, team_id, action="cancelled", message="已取消，没有保存。", secrets=_secrets(body))
    elif state.get("staged") and _is_confirm(text) and state.get("staged_utterance") != text:
        result = _commit(state, actor, team_id, editing_dashboard_id)
    elif state.get("phase") == "offered" and (_accepts_offer(text) or _explicit_create(text, state) or _agreed_with_origin(text)):
        state["phase"] = "accepted"
        body = _prepare_turn(text, body, state)
        result = _plan(text, body, state, actor, team_id, group_ids, editing_dashboard_id, edit_state_too_long)
    elif _is_confirm(text):
        result = _emit(state, actor, team_id, action="ask", message="没有待确认的内容，没有保存。", secrets=_secrets(body))
    elif not isinstance(intent, dict):
        result = _emit(state, actor, team_id, action="ask", message="数据来源说明必须是对象，没有保存。", missing=["source_type"])
    else:
        body = _prepare_turn(text, body, state)
        result = _plan(text, body, state, actor, team_id, group_ids, editing_dashboard_id, edit_state_too_long)
    return _finish_origin_state(result, conversation_key, actor, team_id)


def _origin_state_key(conversation_key: str, actor, team_id: int) -> str:
    username = getattr(actor, "username", "") or ""
    domain = getattr(actor, "domain", "") or ""
    material = "\0".join((conversation_key, username, domain, str(int(team_id))))
    return f"{_ORIGIN_STATE_PREFIX}:{hashlib.sha256(material.encode()).hexdigest()}"


def clear_origin_canvas_task(conversation_key: str, actor, team_id: int) -> None:
    """画布取消时清掉来源账本里的任务目标，避免下一句串回旧画布。"""
    conversation_key = str(conversation_key or "").strip()
    if not conversation_key:
        return
    token = _recall_origin_state(conversation_key, actor, team_id)
    if not token:
        return
    state = _load_ledger(token, actor, team_id)
    state["staged"] = None
    state["staged_utterance"] = ""
    state["phase"] = ""
    state["disclosed_ids"] = []
    state["collected"] = {}
    state["goal"] = ""
    state["surface"] = ""
    state["canvasId"] = ""
    state["taskSeq"] = None
    _remember_origin_state(conversation_key, actor, team_id, _dump_ledger(actor, team_id, state))


def _remember_origin_state(conversation_key: str, actor, team_id: int, token: str) -> None:
    if not conversation_key or not token:
        return
    try:
        cache.set(_origin_state_key(conversation_key, actor, team_id), token, _ORIGIN_STATE_TTL)
    except Exception as exc:
        logger.error(
            "event=dashboard_origin_state_store_failed failed_stage=cache error_type=%s",
            type(exc).__name__,
        )


def _recall_origin_state(conversation_key: str, actor, team_id: int) -> str:
    if not conversation_key:
        return ""
    try:
        value = cache.get(_origin_state_key(conversation_key, actor, team_id))
    except Exception as exc:
        logger.error(
            "event=dashboard_origin_state_load_failed failed_stage=cache error_type=%s",
            type(exc).__name__,
        )
        return ""
    return value if isinstance(value, str) else ""


def _finish_origin_state(result: dict, conversation_key: str, actor, team_id: int) -> dict:
    token = result.get("ledger") if isinstance(result, dict) else ""
    if isinstance(token, str):
        _remember_origin_state(conversation_key, actor, team_id, token)
    return result


def _positive_id(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
        return number if number > 0 else None
    return None


def saved_canvas_uses_datasource(source_id: int, *, exclude_dashboard_id=None) -> bool:
    """已保存的仪表盘、大屏和报表。当前正在编辑的已保存盘、未保存编辑态和草稿快照不算。"""
    from apps.operation_analysis.models.models import Dashboard, Report, Screen

    exclude = _positive_id(exclude_dashboard_id)
    for model in (Dashboard, Screen, Report):
        for row_id, view_sets in model.objects.values_list("id", "view_sets").iterator():
            if model is Dashboard and exclude is not None and row_id == exclude:
                continue
            if source_id in _collect_datasource_ids(view_sets):
                return True
    return False


_FORK_MESSAGE = "这条数据源不能原地修改。确认后在同一连接上另建一条，只配到这次的组件。"
_UNKNOWN_CURRENT_FORK_MESSAGE = "无法确认是不是只有当前这张盘在用这条数据源。这次不会修改原来的数据源，确认后会在同一连接上另建一条，配到这次的组件。"
_TOO_LONG_FORK_MESSAGE = "当前仪表盘的编辑状态过长，无法确认是不是只有当前这张盘在用这条数据源。这次不会修改原来的数据源，确认后会在同一连接上另建一条，配到这次的组件。"
_SAVED_MESSAGE = "已保存。页面取消只恢复画布，不会撤销这些数据源。"
_UNKNOWN_CURRENT_SAVED_MESSAGE = "新数据源已保存，原来的数据源没有修改。无法确认是不是只有当前这张盘在用原来的数据源。页面取消只恢复画布，不会撤销这条新数据源。"
_TOO_LONG_SAVED_MESSAGE = "新数据源已保存，原来的数据源没有修改。当前仪表盘的编辑状态过长，无法确认是不是只有当前这张盘在用原来的数据源。页面取消只恢复画布，不会撤销这条新数据源。"


def _fork_message(reason) -> str:
    if reason == "edit_state_too_long":
        return _TOO_LONG_FORK_MESSAGE
    if reason == "unknown_current_dashboard":
        return _UNKNOWN_CURRENT_FORK_MESSAGE
    return _FORK_MESSAGE


def _saved_message(plan) -> str:
    reason = plan.get("fork_reason") if isinstance(plan, dict) else None
    if reason == "edit_state_too_long":
        return _TOO_LONG_SAVED_MESSAGE
    if reason == "unknown_current_dashboard":
        return _UNKNOWN_CURRENT_SAVED_MESSAGE
    if isinstance(plan, dict) and plan.get("goal") == "create_then_canvas":
        return "已保存。画布草稿尚未保存。页面取消只恢复画布，不会撤销这些数据源。"
    return _SAVED_MESSAGE


def _clear_stage(state) -> None:
    state["staged"] = None
    state["phase"] = ""
    state["collected"] = {}


def _explicit_create(text: str, state: dict | None = None) -> bool:
    """新增的对象是数据源或连接。上一轮刚请用户再说明一次新建时，短回复也算。"""
    raw = str(text or "")
    if any(phrase in raw for phrase in ("不要新增", "不用新增", "不要新建", "不用新建", "不新建")):
        return False
    if _DATASOURCE_OBJECT_RE.search(raw):
        return True
    if state and state.get("phase") == "disclosed" and _RESTATE_CREATE_RE.fullmatch(raw.strip()):
        return True
    return False


def _accepts_offer(text: str) -> bool:
    return bool(_ACCEPT_OFFER_RE.fullmatch(str(text or "").strip()))


def _agreed_with_origin(text: str) -> bool:
    """已经问过要不要新增时，这句话一边同意，一边给出了地址或 SQL。"""
    raw = str(text or "").strip()
    if any(phrase in raw for phrase in ("不要新增", "不用新增", "不要新建", "不用新建", "不新建")):
        return False
    if _OTHER_ADD_OBJECT_RE.search(raw) or not utterance_supplies_origin(raw):
        return False
    return bool(re.search(r"新增|新建|要新增|同意新增", raw))


def note_unusable_datasource_search(*, actor, team_id: int, ledger: str = "", conversation_key: str = "") -> str:
    """检索没有可出图的数据源。这一轮会询问是否新增，记在会话里。"""
    conversation_key = str(conversation_key or "").strip()
    token = _recall_origin_state(conversation_key, actor, team_id) if conversation_key else ""
    if not token:
        token = str(ledger or "")
    state = _load_ledger(token, actor, team_id)
    if state.get("staged") or state.get("phase") not in {"", "offered"}:
        return token
    state["phase"] = "offered"
    updated = _dump_ledger(actor, team_id, state)
    _remember_origin_state(conversation_key, actor, team_id, updated)
    return updated


def _create_allowed(text: str, state: dict) -> bool:
    return _explicit_create(text, state) or state.get("phase") in {"accepted", "staged"}


def _intent_supplies_origin(intent: dict, queries: list[dict]) -> bool:
    address = _db_address(intent)
    if address.get("host") or address.get("port") not in (None, "") or address.get("database"):
        return True
    if _url_address(intent) or _es_index(intent):
        return True
    if str(intent.get("namespace") or "").strip() or intent.get("namespace_id") not in (None, ""):
        return True
    for item in queries:
        if any(str(item.get(key) or "").strip() for key in ("sql", "query", "path", "rest_api", "index", "namespace")):
            return True
        if item.get("namespace_id") not in (None, ""):
            return True
        if isinstance(item.get("body"), dict) and item.get("body"):
            return True
    return False


def _leave_for_search(text: str, intent: dict, queries: list[dict], state: dict) -> bool:
    """原话没有定位信息、意图里也没有可对上的内容时，直接去检索。"""
    if state.get("phase") in _PHASES:
        return False
    if _explicit_create(text, state) or utterance_supplies_origin(text) or _intent_supplies_origin(intent, queries):
        return False
    return True


def _search_result(state, actor, team_id, secrets) -> dict:
    _clear_stage(state)
    return _emit(
        state,
        actor,
        team_id,
        action="search",
        message="这是模糊场景。先检索已有数据源，有能用的就直接配置。不要追问还缺哪一种类型，也不要在这里新增。",
        secrets=secrets,
    )


def _ask_missing(text, state, sources, actor, team_id, secrets, missing, message, choices=None) -> dict:
    if _model_origin_must_not_ask(text, state, sources):
        return _search_result(state, actor, team_id, secrets)
    state["staged"] = None
    if state.get("phase") != "accepted":
        state["phase"] = ""
    return _emit(
        state,
        actor,
        team_id,
        action="ask",
        message=message,
        missing=missing,
        choices=list(choices or []),
        secrets=secrets,
    )


def _model_origin_must_not_ask(text: str, state: dict, sources) -> bool:
    """原话自己没给出网址、IP、主机端口、SQL，也没对上已有来源时，不用模型填的地址、SQL、接口或查询去追问、询问是否新增。

    对上已有源仍走配置。用户已经进入新增对话，或明确要新增数据源之后，才使用整理出来的地址和 SQL。
    """
    raw = str(text or "")
    if state.get("phase") in _PHASES or _explicit_create(raw, state) or utterance_supplies_origin(raw):
        return False
    from apps.operation_analysis.services.dashboard_proposal_service import specified_origin_matches

    return specified_origin_matches(raw, [_origin_brief(source) for source in sources]) is None


def _chosen_reusable(text: str, reusable, state: dict | None = None):
    """明确要新建时，不把原话里的名称当成改选已有源。"""
    if not reusable or _explicit_create(text, state):
        return None
    from apps.operation_analysis.services.dashboard_proposal_service import utterance_selects_source

    briefs = [_origin_brief(source) for _, source in reusable]
    selected = utterance_selects_source(text, briefs)
    if selected is not None:
        return selected
    if _USE_EXISTING_RE.search(text):
        unique = _unique_sources(reusable)
        if len(unique) == 1:
            return briefs[0]
        return "several"
    return None


def _when_several(text, grouped, sources, state, actor, team_id, secrets):
    """多条都能表达时先选定或直接配置。对上了但原话没圈中时仍让用户选，不说成没有。"""
    if not any(len(matches) > 1 for matches in grouped):
        return None, grouped
    from apps.operation_analysis.services.dashboard_proposal_service import origin_decision

    decision = origin_decision(text, text, [_origin_brief(source) for source in sources])
    if decision["status"] in {"selected", "single"} and decision.get("selected"):
        selected_id = decision["selected"]["id"]
        narrowed = [[source for source in matches if source.id == selected_id] or matches for matches in grouped]
        return None, narrowed
    if decision["status"] == "vague":
        _clear_stage(state)
        pool = _unique_sources([(None, source) for matches in grouped for source in matches])
        return (
            _emit(
                state,
                actor,
                team_id,
                action="configure",
                message="没有指定具体来源。直接配置，不要让用户选数据源。没有保存。",
                choices=[_choice(source) for source in pool],
                secrets=secrets,
            ),
            grouped,
        )
    listed = []
    seen = set()
    pool = [source for matches in grouped for source in matches]
    if decision["status"] == "wait" and decision.get("matches"):
        matched_ids = {item.get("id") for item in decision.get("matches") or []}
        if matched_ids:
            pool = [source for source in pool if source.id in matched_ids] or pool
    for source in pool:
        if source.id in seen:
            continue
        seen.add(source.id)
        listed.append(_choice(source))
    _clear_stage(state)
    return (
        _emit(
            state,
            actor,
            team_id,
            action="choose",
            message="有多条数据源都能表达。选定后再配，没有保存。",
            choices=listed,
            secrets=secrets,
        ),
        grouped,
    )


def _plan(text, intent, state, actor, team_id, group_ids, editing_dashboard_id=None, edit_state_too_long=False) -> dict:
    secrets = _secrets(intent)
    source_type = str(intent.get("source_type") or "")
    queries = _queries(intent)
    if source_type == "excel":
        _clear_stage(state)
        return _emit(
            state,
            actor,
            team_id,
            action="ask",
            message="对话里的文件到不了 Excel 数据源，请在数据源设置中上传。没有新增。",
            missing=["file"],
            secrets=secrets,
        )
    if _leave_for_search(text, intent, queries, state):
        return _search_result(state, actor, team_id, secrets)
    creating = _explicit_create(text, state)
    if creating and state.get("phase") != "disclosed":
        state["phase"] = "accepted"
    sources = list(_visible_sources(group_ids or [team_id]))
    if source_type not in _SOURCE_TYPES:
        return _ask_missing(text, state, sources, actor, team_id, secrets, ["source_type"], _ask_message(["source_type"]))

    queries = _promote_nats_interface(source_type, queries)
    missing = _identity_missing(intent, queries)
    namespace = None
    supplied_namespace = []
    if source_type == "nats":
        missing = [item for item in missing if item != "namespace"]
        namespace, namespace_missing, supplied_namespace = _resolve_nats_namespace(intent, queries, text)
        if namespace_missing:
            missing = _ordered(missing + ["namespace"])
    if missing:
        choices = _namespace_choices() if "namespace" in missing else []
        message = _ask_message(missing)
        if "namespace" in missing and _rejected_namespace_text(supplied_namespace):
            message = "没有这个已有命名空间，不能新建命名空间。请从已有命名空间里选。没有保存。"
        return _ask_missing(text, state, sources, actor, team_id, secrets, missing, message, choices)

    failed_id = intent.get("fetch_failed_source_id")
    if failed_id not in (None, ""):
        return _plan_revision(
            text,
            intent,
            queries,
            sources,
            state,
            actor,
            team_id,
            namespace,
            secrets,
            failed_id,
            editing_dashboard_id,
            edit_state_too_long,
        )

    grouped = [_express(source_type, intent, query, sources, namespace) for query in queries]
    several, grouped = _when_several(text, grouped, sources, state, actor, team_id, secrets)
    if several is not None:
        return several

    reusable = []
    pending = []
    for query, matches in zip(queries, grouped):
        if len(matches) == 1:
            reusable.append((query, matches[0]))
        else:
            pending.append(query)
    picked = _chosen_reusable(text, reusable, state)
    if picked == "several":
        _clear_stage(state)
        return _emit(
            state,
            actor,
            team_id,
            action="choose",
            message="有多条数据源都能表达。选定后再配，没有保存。",
            choices=[_choice(source) for source in _unique_sources(reusable)],
            secrets=secrets,
        )
    if isinstance(picked, dict):
        wanted = picked.get("id")
        pairs = [(query, source) for query, source in reusable if source.id == wanted]
        _clear_stage(state)
        return _emit(
            state,
            actor,
            team_id,
            action="reuse",
            message="使用已有数据源，没有新增。",
            widgets=[_reuse_widget(query, source) for query, source in pairs],
            sources=[_public_source(source) for source in _unique_sources(pairs)],
            secrets=secrets,
        )
    force = creating
    reusable_ids = sorted({source.id for _, source in reusable})
    if force and reusable_ids and not set(reusable_ids) <= set(state.get("disclosed_ids") or []):
        state["staged"] = None
        state["phase"] = "disclosed"
        state["disclosed_ids"] = reusable_ids
        message = "这些数据源可以复用。仍要单独新建，请再说明一次。没有保存。" if source_type in _WIDGET_QUERY_TYPES else "已经有完全相同的数据源。可以用已有的，或再说明一次新建。没有保存。"
        return _emit(
            state,
            actor,
            team_id,
            action="disclose",
            message=message,
            choices=[_choice(source) for source in _unique_sources(reusable)],
            secrets=secrets,
        )
    if force and reusable:
        pending = [query for query, _ in reusable] + pending
        reusable = []
    if pending and not _create_allowed(text, state):
        if _model_origin_must_not_ask(text, state, sources):
            return _search_result(state, actor, team_id, secrets)
        state["staged"] = None
        state["phase"] = "offered"
        return _emit(
            state,
            actor,
            team_id,
            action="offer",
            message="现在没有该数据源。要新增吗？没有保存。",
            secrets=secrets,
        )
    if pending:
        missing = _create_missing(source_type, intent, queries, team_id)
        if missing:
            state["staged"] = None
            state["phase"] = "accepted"
            return _emit(state, actor, team_id, action="ask", message=_ask_message(missing), missing=missing, secrets=secrets)
    if not pending:
        _clear_stage(state)
        widgets = [_reuse_widget(query, source) for query, source in reusable]
        return _emit(
            state,
            actor,
            team_id,
            action="reuse",
            message="使用已有数据源，没有新增。",
            widgets=widgets,
            sources=[_public_source(source) for source in _unique_sources(reusable)],
            secrets=secrets,
        )

    plan = _stage_create(source_type, intent, pending, reusable, namespace, team_id)
    state["staged"] = plan
    state["staged_utterance"] = text
    state["phase"] = "staged"
    return _emit(
        state,
        actor,
        team_id,
        action="confirm",
        message="请确认是否保存以下内容。未确认不会保存。",
        preview=_preview(plan),
        secrets=secrets + _secrets(plan),
    )


def _saved_screen_or_report_uses(source_id: int) -> bool:
    from apps.operation_analysis.models.models import Report, Screen

    for model in (Screen, Report):
        for view_sets in model.objects.values_list("view_sets", flat=True).iterator():
            if source_id in _collect_datasource_ids(view_sets):
                return True
    return False


def _plan_revision(
    text, intent, queries, sources, state, actor, team_id, namespace, secrets, failed_id, editing_dashboard_id=None, edit_state_too_long=False
) -> dict:
    try:
        failed_id = int(failed_id)
    except (TypeError, ValueError):
        failed_id = None
    source = next((item for item in sources if item.id == failed_id), None)
    if source is None:
        state["staged"] = None
        return _emit(state, actor, team_id, action="ask", message="没有找到要修改的数据源，没有保存。", secrets=secrets)
    query = queries[0]
    if source.source_type in _WIDGET_QUERY_TYPES:
        return _emit(
            state,
            actor,
            team_id,
            action="revise_widget",
            message="查询写在组件参数上，只改这个组件，没有新增数据源。",
            widgets=[_reuse_widget(query, source)],
            sources=[_public_source(source)],
            secrets=secrets,
        )
    created_here = source.id in set(state.get("created_source_ids") or [])
    exclusion = _positive_id(editing_dashboard_id)
    referenced = saved_canvas_uses_datasource(source.id, exclude_dashboard_id=exclusion)
    if created_here and not source.is_build_in and not referenced:
        plan = _stage_update(source, query)
        if exclusion is not None:
            plan["exclude_dashboard_id"] = exclusion
        state["staged"] = plan
        state["staged_utterance"] = text
        return _emit(
            state,
            actor,
            team_id,
            action="confirm",
            message="将修改本轮新建、且没有其他已保存画布使用的这条数据源。未确认不会保存。",
            preview=_preview(plan),
            secrets=secrets + _secrets(plan),
        )
    plan = _stage_create(
        source.source_type,
        _intent_from_source(source, intent, query),
        [query],
        [],
        namespace or _first_namespace(source),
        team_id,
    )
    reason = None
    if created_here and not source.is_build_in and exclusion is None and referenced and not _saved_screen_or_report_uses(source.id):
        reason = "edit_state_too_long" if edit_state_too_long else "unknown_current_dashboard"
        plan["fork_reason"] = reason
    state["staged"] = plan
    state["staged_utterance"] = text
    return _emit(
        state,
        actor,
        team_id,
        action="confirm",
        message=_fork_message(reason),
        preview=_preview(plan),
        secrets=secrets + _secrets(plan),
    )


def _remember_origin_goal(state, text, canvas_id=None, surface="", task_seq=None):
    from apps.operation_analysis.services.analysis_ai_harness import datasource_task_goal

    if not state.get("goal"):
        goal = datasource_task_goal(text, on_canvas=bool(canvas_id))
        if goal:
            state["goal"] = goal
    if canvas_id not in (None, "") and not state.get("canvasId"):
        state["canvasId"] = str(canvas_id)
    if surface and not state.get("surface"):
        state["surface"] = str(surface)
    if isinstance(task_seq, int) and state.get("taskSeq") is None:
        state["taskSeq"] = task_seq


def _commit(state, actor, team_id, editing_dashboard_id=None) -> dict:
    plan = state.get("staged") or {}
    if isinstance(plan, dict) and state.get("goal"):
        plan = {**plan, "goal": state.get("goal")}
    requested = _positive_id(editing_dashboard_id)
    if requested is not None and isinstance(plan, dict) and plan.get("mode") == "update":
        plan["exclude_dashboard_id"] = requested
    secrets = _secrets(plan)
    try:
        with transaction.atomic():
            saved = _write(plan, actor, team_id)
    except _SaveFailed as exc:
        leaks = any(secret and secret in exc.message for secret in secrets)
        logger.error(
            "event=dashboard_origin_save_failed failed_stage=save error_type=%s",
            type(exc).__name__,
            exc_info=not leaks,
        )
        state["staged"] = None
        state["staged_utterance"] = ""
        state["phase"] = ""
        state["collected"] = {}
        return _emit(state, actor, team_id, action="save_failed", message=_scrub(exc.message, secrets), widgets=[], secrets=secrets)
    created_ids = list(state.get("created_source_ids") or [])
    for source in saved["sources"]:
        if source.get("created") and source["id"] not in created_ids:
            created_ids.append(source["id"])
    state["created_source_ids"] = created_ids
    state["staged"] = None
    state["staged_utterance"] = ""
    state["phase"] = ""
    state["collected"] = {}
    return _emit(
        state,
        actor,
        team_id,
        action="saved",
        message=_saved_message(plan),
        widgets=saved["widgets"],
        connections=saved["connections"],
        sources=saved["sources"],
        secrets=secrets,
    )


def _write(plan, actor, team_id) -> dict:
    if plan.get("mode") == "update":
        return _write_update(plan, actor, team_id)
    spec = plan.get("connection")
    connection, connection_row = _write_connection(spec, actor, team_id)
    widgets = []
    sources = []
    for item in plan.get("sources") or []:
        row, created = _write_source(item, connection, actor, team_id)
        sources.append(
            {
                "id": row.id,
                "name": row.name,
                "query": displayable_query(_source_dict(row)),
                "connection_id": row.connection_id,
                "created": created,
            }
        )
        for widget in item.get("widgets") or []:
            widgets.append(
                {
                    "widget_key": widget["widget_key"],
                    "widget_key_explicit": widget.get("widget_key_explicit") is True,
                    "dataSource": row.id,
                    "chartType": widget["chart_type"],
                    "dataSourceParams": widget.get("params") or [],
                    "fields": list(widget.get("fields") or []),
                }
            )
    widgets.extend(plan.get("reused") or [])
    connections = []
    if connection_row is not None:
        connections.append(
            {
                "id": connection_row.id,
                "name": connection_row.name,
                "connection_type": connection_row.connection_type,
                "created": bool(spec and spec.get("created_now")),
                "address": _address_text(connection_row.connection_type, _decrypt(connection_row.config or {})),
            }
        )
    return {"widgets": widgets, "sources": sources, "connections": connections}


def _write_connection(spec, actor, team_id):
    if not spec:
        return None, None
    from apps.operation_analysis.models.datasource_models import DataConnection

    if spec.get("id"):
        row = DataConnection.objects.filter(pk=spec["id"]).first()
        if row is None:
            raise _SaveFailed("要复用的连接不存在，没有保存数据源。")
        spec["created_now"] = False
        return row, row
    existing = DataConnection.objects.filter(name=spec["name"], connection_type=spec["connection_type"]).first()
    if existing is not None and _connection_key(existing.connection_type, _decrypt(existing.config or {})) == tuple(spec["address_key"]):
        spec["created_now"] = False
        return existing, existing
    payload = {
        "name": spec["name"],
        "connection_type": spec["connection_type"],
        "description": "",
        "is_active": True,
        "groups": [team_id],
        "config": spec["config"],
    }
    row = _save_view("connection", payload, actor, team_id)
    spec["created_now"] = True
    return row, row


def _write_source(item, connection, actor, team_id):
    from apps.operation_analysis.models.datasource_models import DataSourceAPIModel

    rest_api = item.get("rest_api") or ""
    existing = DataSourceAPIModel.objects.filter(name=item["name"], rest_api=rest_api, is_build_in=False).first()
    if existing is not None and _model_query_key(existing) == tuple(item["query_key"]):
        return existing, False
    payload = {
        "name": item["name"],
        "rest_api": rest_api,
        "desc": "",
        "source_type": item["source_type"],
        "groups": [team_id],
        "connection": None if connection is None else connection.id,
        "connection_config": item.get("connection_config") or {},
        "connection_overrides": item.get("connection_overrides") or {},
        "query_config": item.get("query_config") or {},
        "params": item.get("params") or [],
        "chart_type": item.get("chart_type") or ["single"],
        "field_schema": item.get("field_schema") or [],
        "namespaces": item.get("namespace_ids") or [],
        "tag": [],
    }
    row = _save_view("source", payload, actor, team_id)
    return row, True


def _write_update(plan, actor, team_id) -> dict:
    from apps.operation_analysis.models.datasource_models import DataSourceAPIModel

    source = DataSourceAPIModel.objects.filter(pk=plan["source_id"]).first()
    if source is None:
        raise _SaveFailed("要修改的数据源不存在，没有保存。")
    if source.is_build_in:
        raise _SaveFailed("内置数据源不能修改，没有保存。")
    if saved_canvas_uses_datasource(source.id, exclude_dashboard_id=plan.get("exclude_dashboard_id")):
        raise _SaveFailed("这条数据源已被其他已保存画布使用，没有修改。")
    payload = {
        "query_config": plan.get("query_config") or {},
        "connection_overrides": plan.get("connection_overrides") or {},
        "field_schema": plan.get("field_schema") or [],
        "chart_type": plan.get("chart_type") or source.chart_type or ["single"],
    }
    row = _save_view("source", payload, actor, team_id, pk=source.id)
    widgets = []
    for widget in plan.get("widgets") or []:
        widgets.append(
            {
                "widget_key": widget["widget_key"],
                "widget_key_explicit": widget.get("widget_key_explicit") is True,
                "dataSource": row.id,
                "chartType": widget["chart_type"],
                "dataSourceParams": widget.get("params") or [],
                "fields": list(widget.get("fields") or []),
            }
        )
    return {
        "widgets": widgets,
        "sources": [
            {
                "id": row.id,
                "name": row.name,
                "query": displayable_query(_source_dict(row)),
                "connection_id": row.connection_id,
                "created": False,
            }
        ],
        "connections": [],
    }


def _save_view(kind, payload, actor, team_id, pk=None):
    if kind == "connection":
        from apps.operation_analysis.views.data_connection_view import DataConnectionViewSet as viewset

        path = "/operation_analysis/api/data_connection/"
    else:
        from apps.operation_analysis.views.datasource_view import DataSourceAPIModelViewSet as viewset

        path = "/operation_analysis/api/data_source/"
    method = "patch" if pk else "post"
    action = "partial_update" if pk else "create"
    request = getattr(APIRequestFactory(), method)(
        path if pk is None else f"{path}{pk}/",
        data=payload,
        format="json",
        HTTP_COOKIE=f"current_team={team_id}; include_children=0",
    )
    force_authenticate(request, user=actor)
    try:
        response = viewset.as_view({method: action})(request, **({} if pk is None else {"pk": str(pk)}))
    except Exception as exc:
        raise _SaveFailed(str(exc)) from exc
    status_code = getattr(response, "status_code", 500)
    if status_code >= 400:
        raise _SaveFailed(_response_text(response))
    data = getattr(response, "data", None)
    if pk is not None:
        from apps.operation_analysis.models.datasource_models import DataSourceAPIModel

        return DataSourceAPIModel.objects.get(pk=pk)
    if not isinstance(data, dict) or not data.get("id"):
        raise _SaveFailed("保存没有返回编号，没有配上组件。")
    if kind == "connection":
        from apps.operation_analysis.models.datasource_models import DataConnection

        return DataConnection.objects.get(pk=data["id"])
    from apps.operation_analysis.models.datasource_models import DataSourceAPIModel

    return DataSourceAPIModel.objects.get(pk=data["id"])


def _stage_create(source_type, intent, pending, reusable, namespace, team_id) -> dict:
    connection = _stage_connection(source_type, intent, pending, team_id)
    staged_sources = []
    reserved_names = set()
    for query in pending:
        item = _stage_source(source_type, intent, query, connection, namespace, reserved_names)
        item["query_key"] = list(
            _query_key(source_type, query, item.get("connection_overrides") or {}, item.get("query_config") or {}, item.get("rest_api") or "")
        )
        same = next((bucket for bucket in staged_sources if bucket["query_key"] == item["query_key"]), None)
        if same is None:
            staged_sources.append(item)
        else:
            same["widgets"].extend(item["widgets"])
            for chart in item.get("chart_type") or []:
                if chart not in same["chart_type"]:
                    same["chart_type"].append(chart)
    return {
        "mode": "create",
        "organization": team_id,
        "connection": connection,
        "sources": staged_sources,
        "reused": [_reuse_widget(query, source) for query, source in reusable],
    }


def _stage_connection(source_type, intent, pending, team_id):
    if source_type not in _CONNECTION_TYPES:
        return None
    key = _intent_address_key(source_type, intent)
    existing = _find_connection(source_type, key, team_id)
    config = _connection_config(source_type, intent, pending)
    if existing is not None:
        return {
            "id": existing.id,
            "name": existing.name,
            "connection_type": existing.connection_type,
            "config": _redact(_decrypt(existing.config or {})),
            "address_key": list(key),
        }
    label = _address_text(source_type, config)
    return {
        "id": None,
        "name": _fresh_connection_name(f"{source_type} {label}"),
        "connection_type": source_type,
        "config": config,
        "address_key": list(key),
    }


def _stage_source(source_type, intent, query, connection, namespace, reserved_names=None) -> dict:
    overrides = {}
    query_config = {}
    connection_config = {}
    params = []
    rest_api = ""
    namespace_ids = []
    if source_type in {"mysql", "postgresql"}:
        sql = str(query.get("sql") or "").strip()
        query_config = {"sql": sql}
        database = str(query.get("database") or _db_address(intent).get("database") or "")
        base = str((connection or {}).get("config", {}).get("database") or "")
        if database and database != base:
            overrides = {"database": database}
        fields = _explicit_fields(query) or _sql_fields(sql)
    elif source_type == "elasticsearch":
        query_config = {"body": query.get("body")}
        index = str(query.get("index") or _es_index(intent) or "")
        base = str((connection or {}).get("config", {}).get("index") or "")
        if index and index != base:
            overrides = {"index": index}
        fields = _explicit_fields(query)
    elif source_type == "rest_api":
        path = str(query.get("path") or "").strip()
        overrides = {"path": path}
        if query.get("method"):
            overrides["method"] = str(query.get("method")).upper()
        query_config = {}
        if query.get("response_path"):
            query_config["response_path"] = query.get("response_path")
        if isinstance(query.get("body"), dict):
            query_config["body"] = query.get("body")
        fields = _explicit_fields(query)
    elif source_type == "prometheus":
        connection_config = {"url": _url_address(intent).rstrip("/")}
        auth = _auth_type(intent)
        if auth:
            connection_config["auth_type"] = auth
        if auth == "basic":
            connection_config["username"] = intent.get("username")
            connection_config["password"] = intent.get("password")
        params = _prometheus_params()
        fields = [name for name, _type, _title in _PROMETHEUS_FIELDS]
        for extra in _explicit_fields(query):
            if extra not in fields:
                fields.append(extra)
    else:
        rest_api = str(query.get("rest_api") or "").strip()
        namespace_ids = [] if namespace is None else [namespace.id]
        fields = _explicit_fields(query)
    charts = _charts(source_type, query, fields)
    widget = {
        "widget_key": query["widget_key"],
        "widget_key_explicit": query.get("widget_key_explicit") is True,
        "chart_type": str(query.get("chart_type") or ("line" if source_type == "prometheus" else "single")),
        "params": _prometheus_widget_params(query) if source_type == "prometheus" else [],
        "fields": fields,
    }
    label = _source_label(source_type, intent, query, connection)
    return {
        "name": _fresh_source_name(label, rest_api, reserved_names),
        "source_type": source_type,
        "rest_api": rest_api,
        "query_config": query_config,
        "connection_config": connection_config,
        "connection_overrides": overrides,
        "params": params,
        "chart_type": charts,
        "field_schema": _field_schema(fields, source_type),
        "namespace_ids": namespace_ids,
        "widgets": [widget],
    }


def _stage_update(source, query) -> dict:
    source_type = source.source_type
    overrides = dict(source.connection_overrides or {})
    query_config = dict(source.query_config or {})
    if source_type in {"mysql", "postgresql"}:
        query_config = {"sql": str(query.get("sql") or "").strip()}
        fields = _explicit_fields(query) or _sql_fields(query_config["sql"])
    elif source_type == "elasticsearch":
        query_config = {"body": query.get("body")}
        fields = _explicit_fields(query) or _schema_names(source)
    elif source_type == "rest_api":
        if query.get("path"):
            overrides["path"] = str(query.get("path")).strip()
        if query.get("method"):
            overrides["method"] = str(query.get("method")).upper()
        query_config = dict(query_config)
        if query.get("response_path"):
            query_config["response_path"] = query.get("response_path")
        if isinstance(query.get("body"), dict):
            query_config["body"] = query.get("body")
        fields = _explicit_fields(query) or _schema_names(source)
    else:
        fields = _explicit_fields(query) or _schema_names(source)
    charts = _charts(source_type, query, fields)
    return {
        "mode": "update",
        "source_id": source.id,
        "query_config": query_config,
        "connection_overrides": overrides,
        "field_schema": _field_schema(fields, source_type),
        "chart_type": charts,
        "widgets": [
            {
                "widget_key": query["widget_key"],
                "widget_key_explicit": query.get("widget_key_explicit") is True,
                "chart_type": str(query.get("chart_type") or "single"),
                "params": [],
                "fields": fields,
            }
        ],
        "source_name": source.name,
        "source_type": source_type,
    }


def _express(source_type, intent, query, sources, namespace):
    key = _intent_address_key(source_type, intent)
    wanted = _query_key(
        source_type,
        query,
        _query_overrides(source_type, intent, query),
        _query_config_of(source_type, query),
        str(query.get("rest_api") or ""),
    )
    found = []
    for source in sources:
        if source.source_type != source_type:
            continue
        if source_type == "nats":
            if str(source.rest_api or "") != str(query.get("rest_api") or ""):
                continue
            if namespace is not None and namespace.id not in {item.id for item in source.namespaces.all()}:
                continue
            found.append(source)
            continue
        if _source_address_key(source) != key:
            continue
        if source_type in _WIDGET_QUERY_TYPES:
            found.append(source)
            continue
        if _model_query_key(source) == wanted:
            found.append(source)
    return found


def _identity_missing(intent, queries) -> list[str]:
    source_type = str(intent.get("source_type") or "")
    missing = []
    if source_type in {"mysql", "postgresql"}:
        address = _db_address(intent)
        if not address.get("host"):
            missing.append("host")
        if address.get("port") in (None, ""):
            missing.append("port")
        if not any(str(item.get("sql") or "").strip() for item in queries):
            missing.append("sql")
    elif source_type == "prometheus":
        if not _url_address(intent):
            missing.append("address")
        if not any(str(item.get("query") or "").strip() for item in queries):
            missing.append("query")
    elif source_type == "rest_api":
        if not _url_address(intent):
            missing.append("address")
        if not any(str(item.get("path") or "").strip() for item in queries):
            missing.append("path")
    elif source_type == "elasticsearch":
        if not _url_address(intent):
            missing.append("address")
        if not _es_index(intent) and not any(str(item.get("index") or "").strip() for item in queries):
            missing.append("index")
        if not any(isinstance(item.get("body"), dict) and item.get("body") for item in queries):
            missing.append("query")
    elif source_type == "nats":
        if not any(str(item.get("rest_api") or "").strip() for item in queries):
            missing.append("rest_api")
        if intent.get("namespace") in (None, ""):
            missing.append("namespace")
    return _ordered(missing)


def _create_missing(source_type, intent, queries, team_id) -> list[str]:
    missing = []
    if source_type in {"mysql", "postgresql"}:
        existing = _find_connection(source_type, _intent_address_key(source_type, intent), team_id)
        address = _db_address(intent)
        if existing is None:
            if not address.get("database"):
                missing.append("database")
            if not _relational_username(intent):
                missing.append("username")
            if not str(intent.get("password") or "").strip():
                missing.append("password")
    elif source_type in {"prometheus", "rest_api", "elasticsearch"}:
        missing.extend(_partial_basic_auth(intent))
        if source_type == "elasticsearch" and str(intent.get("auth_type") or "") == "api_key" and not str(intent.get("api_key") or "").strip():
            missing.append("password")
    return _ordered(missing)


def _partial_basic_auth(intent) -> list[str]:
    username = str(intent.get("username") or "").strip()
    password = str(intent.get("password") or "").strip()
    auth_type = str(intent.get("auth_type") or "")
    if auth_type == "basic" or username or password:
        missing = []
        if not username:
            missing.append("username")
        if not password:
            missing.append("password")
        return missing
    return []


def _preview(plan) -> dict:
    if plan.get("mode") == "update":
        return {
            "connections": [],
            "sources": [
                {
                    "name": plan.get("source_name"),
                    "source_type": plan.get("source_type"),
                    "query": displayable_query(
                        {
                            "source_type": plan.get("source_type"),
                            "query_config": plan.get("query_config") or {},
                            "connection_overrides": plan.get("connection_overrides") or {},
                            "params": [],
                            "rest_api": "",
                        }
                    ),
                    "action": "update",
                }
            ],
        }
    connection = plan.get("connection")
    connections = []
    if connection:
        redacted = _redact(connection.get("config") or {})
        connections.append(
            {
                "name": connection.get("name"),
                "connection_type": connection.get("connection_type"),
                "address": _address_text(connection.get("connection_type"), redacted),
                "username": redacted.get("username") or "",
                "password": SENSITIVE_PLACEHOLDER if (connection.get("config") or {}).get("password") else "",
                "reused": bool(connection.get("id")),
            }
        )
    sources = []
    for item in plan.get("sources") or []:
        shown = []
        for widget in item.get("widgets") or [{}]:
            text = displayable_query(
                {
                    "source_type": item.get("source_type"),
                    "query_config": item.get("query_config") or {},
                    "params": widget.get("params") or item.get("params") or [],
                    "connection_overrides": item.get("connection_overrides") or {},
                    "rest_api": item.get("rest_api") or "",
                }
            )
            if text and text not in shown:
                shown.append(text)
        sources.append(
            {
                "name": item.get("name"),
                "source_type": item.get("source_type"),
                "query": " | ".join(shown),
                "chart_type": list(item.get("chart_type") or []),
                "action": "create",
            }
        )
    return {"organization": plan.get("organization"), "connections": connections, "sources": sources}


def _reuse_widget(query, source) -> dict:
    fields = _schema_names(source)
    if source.source_type == "prometheus":
        fields = fields or [name for name, _type, _title in _PROMETHEUS_FIELDS]
    return {
        "widget_key": query["widget_key"],
        "widget_key_explicit": query.get("widget_key_explicit") is True,
        "dataSource": source.id,
        "chartType": str(query.get("chart_type") or ("line" if source.source_type == "prometheus" else "single")),
        "dataSourceParams": _prometheus_widget_params(query) if source.source_type == "prometheus" else [],
        "fields": fields,
    }


def _choice(source) -> dict:
    return {"id": source.id, "name": source.name, "query": displayable_query(_source_dict(source))}


def _public_source(source) -> dict:
    return {
        "id": source.id,
        "name": source.name,
        "query": displayable_query(_source_dict(source)),
        "connection_id": source.connection_id,
        "created": False,
    }


def _emit(
    state, actor, team_id, *, action, message, secrets, missing=None, choices=None, preview=None, widgets=None, connections=None, sources=None
) -> dict:
    public = {
        "action": action,
        "message": message,
        "missing": list(missing or []),
        "choices": list(choices or []),
        "preview": preview,
        "widgets": list(widgets or []),
        "connections": list(connections or []),
        "sources": list(sources or []),
        "goal": str(state.get("goal") or ""),
        "surface": str(state.get("surface") or ""),
        "canvasId": str(state.get("canvasId") or ""),
        "taskSeq": state.get("taskSeq"),
    }
    public = _scrub_value(public, secrets)
    token = _dump_ledger(actor, team_id, state)
    if any(secret and secret in token for secret in secrets):
        public["action"] = "save_failed"
        public["message"] = "无法安全展示将保存的内容，没有保存。"
        public["widgets"] = []
        public["preview"] = None
        token = _dump_ledger(actor, team_id, _empty_state())
    public["ledger"] = token
    return public


def _canonical_source_type(value) -> str:
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {"postgres": "postgresql", "elastic": "elasticsearch", "rest": "rest_api", "restapi": "rest_api"}
    text = aliases.get(text, text)
    return text if text in _SOURCE_TYPES else ""


def _named_in_utterance(text: str, phrases) -> str:
    folded = str(text or "").casefold()
    found = []
    for name, words in phrases:
        if any(word.casefold() in folded for word in words):
            found.append(name)
    if len(set(found)) == 1:
        return found[0]
    return ""


def _facts_from_utterance(text: str) -> dict:
    """原话里点名的类型、图表、地址、接口、查询。没写的不补。"""
    raw = str(text or "")
    facts = {}
    named_type = _named_in_utterance(raw, _TYPE_PHRASES)
    named_chart = _named_in_utterance(raw, _CHART_PHRASES)
    if named_type:
        facts["source_type"] = named_type
    if named_chart:
        facts["chart_type"] = named_chart
    url = _UTTERANCE_URL_RE.search(raw)
    host = _UTTERANCE_HOST_RE.search(raw)
    if url:
        facts["address"] = url.group(0).rstrip("，。,")
    elif host:
        facts["address"] = host.group(0)
    interface = _UTTERANCE_INTERFACE_RE.search(raw)
    if interface:
        facts["rest_api"] = interface.group(1)
    query = _UTTERANCE_QUERY_RE.search(raw)
    if query:
        facts["query"] = query.group(1)
    sql = _UTTERANCE_SQL_RE.search(raw)
    if sql:
        facts["sql"] = sql.group(1).strip()
    if "默认命名空间" in raw:
        facts["namespace"] = "默认命名空间"
    return facts


def _copy_queries(raw) -> list[dict]:
    copied = []
    for item in raw or []:
        if isinstance(item, dict):
            copied.append(dict(item))
    return copied


def _apply_named_chart(queries, chart: str) -> list[dict]:
    items = _copy_queries(queries) or [{"widget_key": "widget-1", "widget_key_explicit": False}]
    kept = []
    seen = []
    for item in items:
        item["chart_type"] = chart
        key = (item.get("sql"), item.get("query"), item.get("rest_api"), item.get("path"))
        if key in seen:
            continue
        seen.append(key)
        kept.append(item)
    return kept


def _fill_blank(target: dict, key: str, *sources) -> None:
    if str(target.get(key) or "").strip():
        return
    for source in sources:
        if not isinstance(source, dict):
            continue
        value = source.get(key)
        if value not in (None, ""):
            target[key] = value
            return


def _merge_turn_intent(text: str, intent: dict, state: dict) -> dict:
    """用户点名的类型和图表优先。新增过程中，本轮没再写的项沿用已经收下的。"""
    merged = dict(intent or {})
    facts = _facts_from_utterance(text)
    collected = state.get("collected") if isinstance(state.get("collected"), dict) else {}
    adding = _explicit_create(text, state) or state.get("phase") in {"accepted", "staged"}
    named = facts if adding else {}
    carried = collected if adding else {}
    if named.get("source_type"):
        merged["source_type"] = named["source_type"]
    elif carried.get("source_type"):
        merged["source_type"] = carried["source_type"]
    else:
        merged["source_type"] = _canonical_source_type(merged.get("source_type"))
    queries = _queries(merged)
    if named.get("chart_type"):
        if not queries:
            queries = _copy_queries(carried.get("queries"))
        queries = _apply_named_chart(queries, named["chart_type"])
    elif not queries and carried.get("queries"):
        queries = _copy_queries(carried.get("queries"))
    merged["queries"] = queries
    for key in ("address", "username", "database", "namespace", "namespace_id"):
        _fill_blank(merged, key, named, carried)
    if not str(merged.get("password") or "").strip() and carried.get("password"):
        merged["password"] = carried["password"]
    if merged["queries"]:
        query = merged["queries"][0]
        prior = (carried.get("queries") or [{}])[0] if carried.get("queries") else {}
        for key in ("sql", "query", "rest_api", "path", "database"):
            _fill_blank(query, key, named, prior if isinstance(prior, dict) else {})
    return merged


def _remember_collected(state: dict, intent: dict) -> None:
    state["collected"] = {
        "source_type": intent.get("source_type") or "",
        "address": intent.get("address") or "",
        "username": intent.get("username") or "",
        "password": intent.get("password") or "",
        "database": intent.get("database") or "",
        "namespace": intent.get("namespace") or "",
        "namespace_id": intent.get("namespace_id"),
        "queries": _copy_queries(intent.get("queries")),
    }


def _prepare_turn(text: str, intent: dict, state: dict) -> dict:
    merged = _merge_turn_intent(text, intent if isinstance(intent, dict) else {}, state)
    adding = _explicit_create(text, state) or state.get("phase") in {"accepted", "staged"}
    if adding or utterance_supplies_origin(text):
        _remember_collected(state, merged)
    return merged


def _empty_state():
    return {
        "staged": None,
        "staged_utterance": "",
        "phase": "",
        "disclosed_ids": [],
        "created_source_ids": [],
        "collected": {},
        "goal": "",
        "surface": "",
        "canvasId": "",
        "taskSeq": None,
    }


def _load_ledger(token, actor, team_id) -> dict:
    state = _empty_state()
    if not token:
        return state
    try:
        payload = signing.loads(str(token), salt=_LEDGER_SALT, max_age=_LEDGER_MAX_AGE)
        if payload.get("user") != getattr(actor, "username", None) or payload.get("domain") != getattr(actor, "domain", None):
            return state
        if payload.get("team_id") != team_id:
            return state
        body = _open(payload.get("body") or {})
    except Exception as exc:
        logger.warning("event=dashboard_origin_ledger_rejected failed_stage=ledger error_type=%s", type(exc).__name__)
        return state
    if not isinstance(body, dict):
        return state
    state["staged"] = body.get("staged")
    state["staged_utterance"] = str(body.get("staged_utterance") or "")
    phase = str(body.get("phase") or "")
    state["phase"] = phase if phase in _PHASES else ""
    state["disclosed_ids"] = [int(item) for item in body.get("disclosed_ids") or [] if str(item).isdigit() or isinstance(item, int)]
    state["created_source_ids"] = [int(item) for item in body.get("created_source_ids") or [] if isinstance(item, int) or str(item).isdigit()]
    collected = body.get("collected")
    state["collected"] = collected if isinstance(collected, dict) else {}
    state["goal"] = str(body.get("goal") or "")
    state["surface"] = str(body.get("surface") or "")
    state["canvasId"] = str(body.get("canvasId") or "")
    state["taskSeq"] = body.get("taskSeq") if isinstance(body.get("taskSeq"), int) else None
    return state


def _dump_ledger(actor, team_id, state) -> str:
    payload = {
        "user": getattr(actor, "username", ""),
        "domain": getattr(actor, "domain", ""),
        "team_id": team_id,
        "body": _seal(state),
    }
    return signing.dumps(payload, salt=_LEDGER_SALT)


def _seal(value):
    from apps.operation_analysis.services.data_connection.config_crypto import encrypt_secret

    if isinstance(value, list):
        return [_seal(item) for item in value]
    if isinstance(value, dict):
        sealed = {}
        for key, item in value.items():
            if is_sensitive_field_name(key) and isinstance(item, str) and item not in ("", SENSITIVE_PLACEHOLDER):
                sealed[key] = encrypt_secret(item)
            else:
                sealed[key] = _seal(item)
        return sealed
    return value


def _open(value):
    from apps.operation_analysis.services.data_connection.config_crypto import decrypt_secret

    if isinstance(value, list):
        return [_open(item) for item in value]
    if isinstance(value, dict):
        opened = {}
        for key, item in value.items():
            if is_sensitive_field_name(key) and isinstance(item, str):
                opened[key] = decrypt_secret(item)
            else:
                opened[key] = _open(item)
        return opened
    return value


def _visible_sources(group_ids):
    from apps.core.utils.viewset_utils import build_json_membership_query
    from apps.operation_analysis.common.datasource_visibility import expand_datasource_org_query
    from apps.operation_analysis.models.datasource_models import DataSourceAPIModel

    ids = []
    for item in group_ids or []:
        if isinstance(item, int) and item > 0 and item not in ids:
            ids.append(item)
    if not ids:
        return DataSourceAPIModel.objects.none()
    membership = build_json_membership_query(DataSourceAPIModel.objects.all(), "groups", ids)
    visible = expand_datasource_org_query(membership, include_all_builtins=False)
    return DataSourceAPIModel.objects.filter(visible).select_related("connection").prefetch_related("namespaces").order_by("id")


def proposal_source_ids(proposal) -> list[int]:
    """方案里已经绑上的数据源编号。来源核对只用这些编号。"""
    ids = []
    if not isinstance(proposal, dict):
        return ids
    for item in proposal.get("layout") or []:
        if not isinstance(item, dict):
            continue
        config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
        candidates = [config.get("dataSource")]
        for source in config.get("sources") or []:
            if isinstance(source, dict):
                candidates.append(source.get("dataSource"))
        for raw in candidates:
            number = _positive_id(raw)
            if number is not None and number not in ids:
                ids.append(number)
    return ids


def bound_origin_facts(source_ids, group_ids) -> list[dict]:
    """给原话核对用的类型、地址和定义查询。不含凭据。"""
    ids = []
    for raw in source_ids or []:
        number = _positive_id(raw)
        if number is not None and number not in ids:
            ids.append(number)
    if not ids:
        return []
    return [_public_origin(source) for source in _visible_sources(group_ids).filter(id__in=ids)]


def _stored_connection_config(source) -> dict:
    if getattr(source, "connection_id", None) and getattr(source, "connection", None) is not None:
        return _decrypt(source.connection.config or {})
    return _decrypt(source.connection_config or {})


def _public_origin(source) -> dict:
    source_type = str(source.source_type or "")
    overrides = source.connection_overrides if isinstance(source.connection_overrides, dict) else {}
    query_config = source.query_config if isinstance(source.query_config, dict) else {}
    fact = {"id": source.id, "source_type": source_type}
    if source_type in {"mysql", "postgresql"}:
        config = _stored_connection_config(source)
        host = str(config.get("host") or "").strip()
        port = config.get("port")
        database = str(overrides.get("database") or config.get("database") or "").strip()
        if host and port not in (None, ""):
            fact["address"] = f"{host}:{port}/{database}" if database else f"{host}:{port}"
        sql = str(query_config.get("sql") or "").strip()
        if sql:
            fact["sql"] = sql
    elif source_type == "prometheus":
        url = str((source.connection_config or {}).get("url") or "").strip()
        if url:
            fact["address"] = url
    elif source_type == "rest_api":
        config = _stored_connection_config(source)
        url = str(config.get("base_url") or config.get("url") or "").strip()
        if url:
            fact["address"] = url
        path = str(overrides.get("path") or "").strip()
        if path:
            fact["path"] = path
    elif source_type == "elasticsearch":
        config = _stored_connection_config(source)
        url = str(config.get("url") or "").strip()
        if url:
            fact["address"] = url
        index = str(overrides.get("index") or config.get("index") or "").strip()
        if index:
            fact["index"] = index
        body = query_config.get("body")
        if isinstance(body, (dict, list)) and body:
            fact["body"] = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    elif source_type == "nats":
        rest_api = str(source.rest_api or "").strip()
        if rest_api:
            fact["rest_api"] = rest_api
        names = []
        for item in source.namespaces.all():
            for value in (item.name, item.namespace):
                text = str(value or "").strip()
                if text and text not in names:
                    names.append(text)
        if names:
            fact["namespaces"] = names
    return fact


def _find_connection(source_type, key, team_id):
    from apps.core.utils.viewset_utils import build_json_membership_query
    from apps.operation_analysis.models.datasource_models import DataConnection

    typed = DataConnection.objects.filter(connection_type=source_type)
    rows = typed.filter(build_json_membership_query(typed, "groups", [team_id])).order_by("id")
    for row in rows:
        if _connection_key(row.connection_type, _decrypt(row.config or {})) == key:
            return row
    return None


def _connection_config(source_type, intent, pending) -> dict:
    if source_type in {"mysql", "postgresql"}:
        address = _db_address(intent)
        return {
            "host": address["host"],
            "port": int(address["port"]),
            "database": address["database"] or str(pending[0].get("database") or ""),
            "username": _relational_username(intent),
            "password": intent.get("password"),
        }
    if source_type == "rest_api":
        return {"base_url": _url_address(intent).rstrip("/")}
    index = _es_index(intent) or str(pending[0].get("index") or "")
    config = {"url": _url_address(intent).rstrip("/"), "index": index}
    auth = _auth_type(intent)
    if auth:
        config["auth_type"] = auth
    if auth == "basic":
        config["username"] = intent.get("username")
        config["password"] = intent.get("password")
    if auth == "api_key":
        config["api_key"] = intent.get("api_key")
    return config


def _intent_address_key(source_type, intent):
    if source_type == "prometheus":
        return ("prometheus", _norm_url(_url_address(intent)))
    if source_type == "nats":
        return ("nats",)
    if source_type in {"mysql", "postgresql"}:
        address = _db_address(intent)
        return (source_type, str(address.get("host") or "").lower(), int(address["port"]))
    return (source_type, _norm_url(_url_address(intent)))


def _source_address_key(source):
    if source.source_type == "prometheus":
        return ("prometheus", _norm_url(str((source.connection_config or {}).get("url") or "")))
    if source.source_type == "nats":
        return ("nats",)
    if getattr(source, "connection_id", None) and getattr(source, "connection", None) is not None:
        config = _decrypt(source.connection.config or {})
        return _connection_key(source.connection.connection_type, config)
    return _connection_key(source.source_type, source.connection_config or {})


def _connection_key(connection_type, config):
    config = config if isinstance(config, dict) else {}
    if connection_type in {"mysql", "postgresql"}:
        host = str(config.get("host") or "").strip().lower()
        port = config.get("port")
        if not host or port in (None, ""):
            return None
        return (connection_type, host, int(port))
    if connection_type == "rest_api":
        return ("rest_api", _norm_url(str(config.get("base_url") or config.get("url") or "")))
    if connection_type == "elasticsearch":
        return ("elasticsearch", _norm_url(str(config.get("url") or "")))
    if connection_type == "prometheus":
        return ("prometheus", _norm_url(str(config.get("url") or "")))
    return None


def _query_key(source_type, query, overrides, query_config, rest_api):
    if source_type in _WIDGET_QUERY_TYPES:
        return ("prometheus",)
    if source_type in {"mysql", "postgresql"}:
        database = str(overrides.get("database") or "")
        return (source_type, database, _norm_sql(str(query_config.get("sql") or query.get("sql") or "")))
    if source_type == "elasticsearch":
        body = query_config.get("body") if isinstance(query_config.get("body"), dict) else query.get("body")
        index = str(overrides.get("index") or query.get("index") or "")
        return ("elasticsearch", index, _canonical(body or {}))
    if source_type == "rest_api":
        path = str(overrides.get("path") or query.get("path") or "")
        method = str(overrides.get("method") or query.get("method") or "GET").upper()
        response_path = str(query_config.get("response_path") or query.get("response_path") or "")
        body = query_config.get("body") if isinstance(query_config.get("body"), dict) else query.get("body") or {}
        return ("rest_api", path, method, response_path, _canonical(body if isinstance(body, dict) else {}))
    return ("nats", str(rest_api or query.get("rest_api") or ""))


def _model_query_key(source):
    return _query_key(source.source_type, {}, source.connection_overrides or {}, source.query_config or {}, source.rest_api or "")


def _query_overrides(source_type, intent, query):
    if source_type == "rest_api":
        overrides = {"path": str(query.get("path") or "").strip()}
        if query.get("method"):
            overrides["method"] = str(query.get("method")).upper()
        return overrides
    if source_type == "elasticsearch":
        index = str(query.get("index") or _es_index(intent) or "")
        return {"index": index} if index else {}
    if source_type in {"mysql", "postgresql"}:
        database = str(query.get("database") or "")
        address_database = str(_db_address(intent).get("database") or "")
        if database and database != address_database:
            return {"database": database}
        return {}
    return {}


def _query_config_of(source_type, query):
    if source_type in {"mysql", "postgresql"}:
        return {"sql": str(query.get("sql") or "").strip()}
    if source_type == "elasticsearch":
        return {"body": query.get("body")}
    if source_type == "rest_api":
        config = {}
        if query.get("response_path"):
            config["response_path"] = query.get("response_path")
        if isinstance(query.get("body"), dict):
            config["body"] = query.get("body")
        return config
    return {}


def _intent_from_source(source, intent, query):
    copied = dict(intent)
    copied["source_type"] = source.source_type
    if source.connection_id and source.connection is not None:
        config = _decrypt(source.connection.config or {})
        if source.source_type in {"mysql", "postgresql"}:
            copied["address"] = {"host": config.get("host"), "port": config.get("port"), "database": config.get("database")}
            copied["username"] = config.get("username")
            copied["password"] = config.get("password")
        elif source.source_type == "rest_api":
            copied["address"] = {"base_url": config.get("base_url") or config.get("url")}
        elif source.source_type == "elasticsearch":
            copied["address"] = {"url": config.get("url"), "index": config.get("index")}
            if config.get("auth_type"):
                copied["auth_type"] = config.get("auth_type")
            copied["username"] = config.get("username")
            copied["password"] = config.get("password")
            copied["api_key"] = config.get("api_key")
    return copied


def _promote_nats_interface(source_type, queries):
    """NATS 接口写在 query 上时，按接口识别。其他类型的 query 仍是组件参数。"""
    if source_type != "nats":
        return queries
    for item in queries:
        if str(item.get("rest_api") or "").strip():
            continue
        text = str(item.get("query") or "").strip()
        if text:
            item["rest_api"] = text
    return queries


def _namespace_values(intent, queries):
    values = []
    for raw in (intent.get("namespace_id"), intent.get("namespace")):
        if raw not in (None, ""):
            values.append(raw)
    for item in queries:
        for raw in (item.get("namespace_id"), item.get("namespace")):
            if raw not in (None, ""):
                values.append(raw)
    return values


def _lookup_namespace(raw):
    from apps.operation_analysis.models.datasource_models import NameSpace

    if isinstance(raw, bool) or raw in (None, ""):
        return None
    if isinstance(raw, int) or (isinstance(raw, str) and raw.strip().isdigit()):
        return NameSpace.objects.filter(pk=int(raw)).first()
    text = str(raw).strip()
    if not text:
        return None
    return NameSpace.objects.filter(name=text).first() or NameSpace.objects.filter(namespace=text).first()


def _namespace_named_in_utterance(utterance):
    """原话里唯一对上的命名空间名称。不把 default 当成「默认命名空间」。"""
    from apps.operation_analysis.models.datasource_models import NameSpace

    text = str(utterance or "")
    names = [name for name in NameSpace.objects.order_by("id").values_list("name", flat=True) if name]
    mentioned = [name for name in names if name in text]
    unique = [name for name in mentioned if not any(name != other and name in other for other in mentioned)]
    if len(unique) != 1:
        return None
    return NameSpace.objects.filter(name=unique[0]).order_by("id").first()


def _resolve_nats_namespace(intent, queries, utterance):
    supplied = _namespace_values(intent, queries)
    for raw in supplied:
        found = _lookup_namespace(raw)
        if found is not None:
            return found, False, supplied
    named = _namespace_named_in_utterance(utterance)
    if named is not None:
        return named, False, supplied
    return None, True, supplied


def _rejected_namespace_text(supplied) -> bool:
    """用户写出的名称对不上已有空间。default 本身不是名称。"""
    for raw in supplied:
        if isinstance(raw, bool) or isinstance(raw, int) or (isinstance(raw, str) and raw.strip().isdigit()):
            continue
        text = str(raw or "").strip()
        if text and text.casefold() != "default":
            return True
    return False


def _namespace(intent):
    found = _lookup_namespace(intent.get("namespace"))
    if found is None:
        return None, True
    return found, False


def _namespace_choices():
    from apps.operation_analysis.models.datasource_models import NameSpace

    return [{"id": item.id, "name": item.name, "query": item.namespace} for item in NameSpace.objects.order_by("id")]


def _first_namespace(source):
    return source.namespaces.order_by("id").first()


def _queries(intent) -> list[dict]:
    raw = intent.get("queries")
    if not isinstance(raw, list):
        return []
    items = []
    for index, item in enumerate(raw[:20]):
        if not isinstance(item, dict):
            continue
        copied = dict(item)
        raw_key = str(copied.get("widget_key") or "").strip()
        copied["widget_key_explicit"] = bool(raw_key)
        copied["widget_key"] = raw_key or f"widget-{index + 1}"
        items.append(copied)
    return items


def _charts(source_type, query, _fields) -> list[str]:
    """只写入这次组件要的图表。没写图表时 Prometheus 用 line，其余用 single。这是这一张组件自己的类型，不再额外塞一个推荐类型。"""
    chart = str(query.get("chart_type") or "").strip()
    if not chart:
        chart = "line" if source_type == "prometheus" else "single"
    return [chart]


def _field_schema(fields, source_type):
    rows = []
    for name in fields:
        if source_type == "prometheus" and name == "value":
            rows.append({"key": name, "type": "number", "title": "值"})
        elif source_type == "prometheus" and name == "name":
            rows.append({"key": name, "type": "string", "title": "时间"})
        elif source_type == "prometheus" and name == "series":
            rows.append({"key": name, "type": "string", "title": "序列"})
        else:
            rows.append({"key": name, "type": "string", "title": name})
    return rows


def _prometheus_params():
    """与手建 createPrometheusDefaultParams 的声明一致。PromQL 仍写在组件参数上。"""
    return [
        {
            "name": "query",
            "alias_name": "PromQL",
            "type": "string",
            "filterType": "params",
            "value": "",
            "required": True,
        },
        {
            "name": "query_type",
            "alias_name": "查询类型",
            "type": "string",
            "filterType": "params",
            "value": "range",
            "inputConfig": {
                "control": "select",
                "optionsSource": {
                    "type": "static",
                    "staticItems": [
                        {"label": "range", "value": "range"},
                        {"label": "instant", "value": "instant"},
                    ],
                },
            },
        },
        {
            "name": "time_range",
            "alias_name": "时间范围",
            "type": "timeRange",
            "filterType": "filter",
            "value": 60,
        },
        {
            "name": "step",
            "alias_name": "Step",
            "type": "string",
            "filterType": "params",
            "value": "1m",
        },
        {
            "name": "max_series",
            "alias_name": "最大序列数",
            "type": "number",
            "filterType": "params",
            "value": 20,
        },
    ]


def _prometheus_widget_params(query) -> list[dict]:
    rows = []
    for name in ("query", "time_range", "step"):
        if query.get(name) not in (None, ""):
            rows.append({"name": name, "type": "string", "filterType": "params", "value": query.get(name)})
    return rows


def _explicit_fields(query) -> list[str]:
    raw = query.get("fields")
    if not isinstance(raw, list):
        return []
    names = []
    for item in raw:
        if isinstance(item, str) and _FIELD_RE.fullmatch(item) and item not in names:
            names.append(item)
    return names


def _sql_fields(sql: str) -> list[str]:
    match = _SELECT_RE.search(sql or "")
    if not match:
        return []
    chunk = match.group("cols").strip()
    if chunk == "*":
        return []
    names = []
    for part in chunk.split(","):
        token = re.split(r"\s+as\s+", part.strip(), flags=re.I)[-1]
        token = token.split()[-1].split(".")[-1].strip('`"[]')
        if _FIELD_RE.fullmatch(token) and token not in names:
            names.append(token)
    return names


def _schema_names(source) -> list[str]:
    names = []
    for item in source.field_schema or []:
        if isinstance(item, dict):
            name = str(item.get("key") or item.get("name") or "").strip()
            if name and name not in names:
                names.append(name)
    return names


def _query_field(intent, key) -> str:
    raw = intent.get("queries")
    if not isinstance(raw, list):
        return ""
    for item in raw:
        if isinstance(item, dict):
            value = str(item.get(key) or "").strip()
            if value:
                return value
    return ""


def _relational_username(intent) -> str:
    """用户名优先用意图顶层。顶层为空时，查询项里的 user 才算用户名。"""
    named = str(intent.get("username") or "").strip()
    if named:
        return named
    return _query_field(intent, "user")


def _db_address(intent) -> dict:
    raw = intent.get("address")
    host = ""
    port = None
    database = ""
    if isinstance(raw, dict):
        host = str(raw.get("host") or "").strip()
        port = raw.get("port")
        database = str(raw.get("database") or "").strip()
    elif isinstance(raw, str):
        text = raw.strip()
        match = _DB_ADDRESS_RE.fullmatch(text)
        if match:
            host = match.group("host")
            port = int(match.group("port"))
            database = match.group("database")
        else:
            host_port = _HOST_PORT_RE.fullmatch(text)
            if host_port:
                host = host_port.group("host")
                port = int(host_port.group("port"))
            else:
                host = text
    if not host:
        host = str(intent.get("host") or "").strip()
    if port in (None, ""):
        port = intent.get("port")
    if not database:
        database = str(intent.get("database") or "").strip() or _query_field(intent, "database")
    if port not in (None, ""):
        try:
            port = int(port)
        except (TypeError, ValueError):
            port = None
    return {"host": host, "port": port, "database": database}


def _url_address(intent) -> str:
    raw = intent.get("address")
    if isinstance(raw, dict):
        return str(raw.get("url") or raw.get("base_url") or "").strip()
    return str(raw or "").strip()


def _es_index(intent) -> str:
    raw = intent.get("address")
    if isinstance(raw, dict) and raw.get("index"):
        return str(raw.get("index")).strip()
    return str(intent.get("index") or "").strip()


def _auth_type(intent) -> str:
    """用户没说认证方式时返回空，不替用户写成 none。"""
    named = str(intent.get("auth_type") or "").strip().lower()
    if named:
        return named
    if str(intent.get("api_key") or "").strip():
        return "api_key"
    if str(intent.get("username") or "").strip() or str(intent.get("password") or "").strip():
        return "basic"
    return ""


def _norm_url(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = f"http://{raw}"
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    if not host:
        return raw.rstrip("/").lower()
    port = f":{parts.port}" if parts.port else ""
    path = parts.path.rstrip("/")
    return f"{parts.scheme.lower()}://{host}{port}{path}"


def _norm_sql(sql: str) -> str:
    return re.sub(r"\s+", " ", str(sql or "").strip()).casefold()


def _canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _address_text(connection_type, config) -> str:
    config = config if isinstance(config, dict) else {}
    if connection_type in {"mysql", "postgresql"}:
        return f"{config.get('host')}:{config.get('port')}/{config.get('database')}"
    if connection_type == "rest_api":
        return str(config.get("base_url") or config.get("url") or "")
    return str(config.get("url") or "")


def _source_label(source_type, intent, query, connection) -> str:
    if connection:
        label = _address_text(connection.get("connection_type"), connection.get("config") or {})
    elif source_type == "prometheus":
        label = _url_address(intent)
    else:
        label = str(query.get("rest_api") or source_type)
    if source_type == "elasticsearch" and isinstance(query.get("body"), dict):
        query_text = _canonical(query.get("body"))
    else:
        query_text = str(query.get("sql") or query.get("path") or query.get("rest_api") or query.get("query") or "")
    return f"{source_type} {label} {query_text}".strip()


def _fresh_source_name(base, rest_api, reserved=None) -> str:
    from apps.operation_analysis.models.datasource_models import DataSourceAPIModel

    cleaned = re.sub(r"\s+", " ", base).strip()[:80] or "数据源"
    name = cleaned
    suffix = 2
    taken = reserved if isinstance(reserved, set) else set()
    while name in taken or DataSourceAPIModel.objects.filter(name=name, rest_api=rest_api or "").exists():
        name = f"{cleaned[:70]}-{suffix}"
        suffix += 1
    taken.add(name)
    return name


def _fresh_connection_name(base) -> str:
    from apps.operation_analysis.models.datasource_models import DataConnection

    cleaned = re.sub(r"\s+", " ", base).strip()[:80] or "连接"
    name = cleaned
    suffix = 2
    while DataConnection.objects.filter(name=name).exists():
        name = f"{cleaned[:70]}-{suffix}"
        suffix += 1
    return name


def _decrypt(config):
    from apps.operation_analysis.services.data_connection.config_crypto import decrypt_connection_config

    if not isinstance(config, dict):
        return {}
    try:
        return decrypt_connection_config(config)
    except Exception as exc:
        logger.warning("event=dashboard_origin_decrypt_failed failed_stage=decrypt error_type=%s", type(exc).__name__)
        return {}


def _redact(config):
    from apps.operation_analysis.serializers.datasource_serializers import redact_sensitive_config

    return redact_sensitive_config(config if isinstance(config, dict) else {})


def _source_dict(source) -> dict:
    return {
        "source_type": source.source_type,
        "query_config": source.query_config or {},
        "params": source.params or [],
        "connection_overrides": source.connection_overrides or {},
        "rest_api": source.rest_api or "",
    }


def _origin_brief(source) -> dict:
    address = ""
    if source.source_type == "prometheus":
        address = str((source.connection_config or {}).get("url") or "")
    elif getattr(source, "connection", None) is not None:
        address = _address_text(source.connection.connection_type, _decrypt(source.connection.config or {}))
    query_config = source.query_config if isinstance(source.query_config, dict) else {}
    namespaces = []
    if source.source_type == "nats":
        for item in source.namespaces.all():
            for value in (item.name, item.namespace):
                text = str(value or "").strip()
                if text and text not in namespaces:
                    namespaces.append(text)
    index = ""
    if source.source_type == "elasticsearch":
        overrides = source.connection_overrides if isinstance(source.connection_overrides, dict) else {}
        index = str(overrides.get("index") or query_config.get("index") or "")
    return {
        "id": source.id,
        "name": source.name or "",
        "rest_api": source.rest_api or "",
        "namespaces": namespaces,
        "query": displayable_query(_source_dict(source)),
        "sql": str(query_config.get("sql") or ""),
        "address": address,
        "index": index,
    }


def _unique_sources(pairs):
    seen = set()
    sources = []
    for _, source in pairs:
        if source.id in seen:
            continue
        seen.add(source.id)
        sources.append(source)
    return sources


def _ordered(missing) -> list[str]:
    rank = {name: index for index, name in enumerate(_MISSING_ORDER)}
    unique = []
    for item in missing:
        if item not in unique:
            unique.append(item)
    return sorted(unique, key=lambda item: rank.get(item, 100))


def _ask_message(missing) -> str:
    labels = [_MISSING_LABELS.get(item, item) for item in missing]
    return f"还缺{'、'.join(labels)}。不会猜测，也没有保存。"


def _is_confirm(text: str) -> bool:
    return bool(_CONFIRM_RE.fullmatch(text.strip()))


def _is_cancel(text: str) -> bool:
    return bool(_CANCEL_RE.fullmatch(text.strip()))


def _secrets(*values) -> list[str]:
    found = []

    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if is_sensitive_field_name(key) and isinstance(item, str) and item not in ("", SENSITIVE_PLACEHOLDER):
                    if item not in found:
                        found.append(item)
                else:
                    walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    for value in values:
        walk(value)
    return found


def _scrub(text, secrets) -> str:
    cleaned = str(text or "")
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, SENSITIVE_PLACEHOLDER)
    return cleaned


def _scrub_value(value, secrets):
    text = json.dumps(value, ensure_ascii=False, default=str)
    for secret in secrets:
        if secret:
            text = text.replace(secret, SENSITIVE_PLACEHOLDER)
    return json.loads(text)


def _response_text(response) -> str:
    data = getattr(response, "data", None)
    if data in (None, ""):
        content = getattr(response, "content", b"") or b""
        if isinstance(content, bytes):
            content = content.decode("utf-8", errors="replace")
        text = content.strip() or f"HTTP {getattr(response, 'status_code', '')}"
    else:
        try:
            text = json.dumps(data, ensure_ascii=False, default=str)
        except TypeError:
            text = str(data)
    codes = []

    def walk(value):
        code = getattr(value, "code", None)
        if isinstance(code, str) and code not in codes:
            codes.append(code)
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(data)
    if codes:
        text = f"{text} {' '.join(codes)}"
    return text


def _collect_datasource_ids(node, found=None) -> set[int]:
    if found is None:
        found = set()
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _CANVAS_ID_KEYS:
                try:
                    parsed = int(value)
                except (TypeError, ValueError):
                    parsed = 0
                if parsed > 0:
                    found.add(parsed)
            else:
                _collect_datasource_ids(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_datasource_ids(item, found)
    return found
