"""对话里整理技能包成稿，确认卡点选后才新建一条技能包。

模型输出只进入缓存快照。写入使用快照和数据库里已保存的管理分组，
不采用请求里的未保存分组，也不改智能体已选技能包。
"""

from __future__ import annotations

import ast
import contextvars
import json
import re
import shutil
import sys
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

from langchain_core.messages import HumanMessage

from apps.core.logger import opspilot_logger as logger
from apps.core.models.maintainer_info import maintainer_kwargs
from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.metis.llm.chain.token_utils import count_message_tokens
from apps.opspilot.metis.llm.common.llm_client_factory import LLMClientFactory, resolve_gateway_temperature
from apps.opspilot.metis.llm.common.vendor_tls import vendor_skips_ssl_verify
from apps.opspilot.metis.llm.middleware.terminal_user_choice import finalize_user_choice
from apps.opspilot.models import LLMModel, LLMSkill, SkillPackage
from apps.opspilot.services.github_skill_source import download_selected_github, find_github_url, load_public_github
from apps.opspilot.services.llm_context_budget import DEFAULT_CONTEXT_WINDOW_TOKENS
from apps.opspilot.services.skill_package.importer import DEFAULT_SKILL_PACKAGE_ROOT
from apps.opspilot.services.skill_package.skill_deps import script_dependencies
from apps.opspilot.utils.pending_question import (
    build_choice_request,
    consume_pending_question,
    peek_pending_question,
    resolve_conversation_key,
    resolve_conversation_key_from_mapping,
    save_pending_question,
)

PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL = "prepare_conversation_skill_package"
AUTHORING_EXTRA_KEY = "conversation_skill_package_authoring"
CONFIRM_OPTION = "确认写入"
ABANDON_OPTION = "放弃"
ATTACH_YES = "是"
ATTACH_NO = "否"
SOURCE_CONVERSATION = "conversation"
SOURCE_GITHUB = "github"
PACKAGE_VERSION = "0.1.0"
ENTRY_SKILL_TEST = "skill_test"
ALLOWED_ENTRIES = frozenset({ENTRY_SKILL_TEST, "platform", "web_chat"})
ADD_PERMISSION = "tool_list-Add"

AUTHORING_PROMPT_SUFFIX = (
    "\n\n【技能包制作】用户是在要求制作技能包时才调用 prepare_conversation_skill_package。说法不限。"
    "用户消息里有 GitHub 地址时，把地址放进 source_url 后直接调用。不要先追问名称、说明、触发词或正文，也不要说无法访问外链。服务端会读取公开仓库。"
    "如果工具要求用 Python 重写，就根据它给出的实现写 scripts 和 requirements.txt，并立刻再次调用。不要把源码贴给用户，也不要停下来追问。"
    "没有 GitHub 地址时，调用前给出名称、何时使用的说明、至少一条触发词，以及包含步骤和完成标准的正文。"
    "有计算、处理文件或要跑命令时，在 files 里给出 scripts 下的 Python 脚本，并给出 requirements.txt。"
    "requirements.txt 只写脚本真实 import 的 pip 包。脚本要能在服务器的 Python 里运行，不要依赖 Java、Node 或其他本机运行时。正文里的脚本路径必须是提交的文件。"
    "用户说过的规则、样例和阈值写成 references 下的文件，正文指向这些文件。"
    "没有命令可执行时不要给脚本。"
    "没有 GitHub 地址且缺了名称、说明、触发词或正文就先追问，不要调用工具。"
    "工具只会发出确认卡；用户没点确认就不要说已经写入。"
    "普通问答不要调用这个工具，也不要主动提议做成技能包。"
)

_SKILL_PACKAGE_REQUEST_RE = re.compile(
    r"(?:做成|做个|做一个|做一下|做一份|生成|制作|创建|建立|保存|存成|存为|转成|变成|弄成|打包|整理成|写成|搞成|导出|包装成|想要|来个|来一个|整一个|搞一个|做).{0,24}技能包"
    r"|技能包.{0,16}(?:生成|制作|创建|保存|转成|变成|做成)"
    r"|(?:做成|做个|做一个|生成|制作|创建|保存成|存成|转成|变成|弄成|写成|搞成).{0,12}技能(?!包)"
    r"|make (?:me )?(?:a |an )?skill package|save (?:this )?as a skill package|create a skill package|turn .{0,40} into a skill",
    re.IGNORECASE,
)
_SKILL_PACKAGE_REFUSAL_RE = re.compile(r"不|别|勿")
_USER_ROLES = frozenset({"user", "human"})
_FIELD_LABELS = (
    ("name", "名称"),
    ("description", "何时使用的说明"),
    ("triggers", "触发词"),
    ("skill_markdown", "正文"),
)

_SAVED_LOG = "event=conversation_skill_package_saved skill_id=%s package_id=%s"
_REJECTED_LOG = "event=conversation_skill_package_rejected reason=%s skill_id=%s"

_STALE_REPLY = "这次确认已经失效，没有写入技能包。需要的话请重新生成成稿。"
_ABANDON_REPLY = "已放弃，没有写入技能包。"
_PERMISSION_REPLY = "没有工具管理的新增权限，没有写入技能包。"
_ENTRY_REPLY = "当前入口不能写入技能包。"
_TEAM_REPLY = "这个智能体还没有已保存的管理分组，请先保存管理分组，再做成技能包。"
_SKILL_REPLY = "找不到这个智能体，没有写入技能包。"
_DUPLICATE_WARNING = "这些管理分组里已有同名技能包，确认后会再增加一条。"
_CARD_TITLE = "确认写入这条技能包？"
_CARD_FOOTER = "请点「确认写入」或「放弃」。只有点确认写入才会保存；在输入框里打字不会写入。"
_ENTRY_NAME_FAILED = "没能按这个功能起名，请再选一次。"
_ENTRY_EXCERPT_CHARS = 4000
_MAX_COPY_BYTES = 20 * 1024 * 1024
_SCRIPT_FILE_RE = re.compile(r"^scripts/[^/]+\.py$")


def _confirm_prompt(name: str, *, notice: str = "", duplicate: bool = False, source_url: str = "", files=None) -> str:
    """确认卡说明将写入什么。不贴文件正文、触发词和能力说明。"""
    lines = []
    if duplicate:
        lines.append(_DUPLICATE_WARNING)
    notice_text = str(notice or "").strip()
    if notice_text:
        lines.append(notice_text)
    lines.append(f"要写入「{name}」。")
    url = str(source_url or "").strip()
    if url:
        lines.append(f"来源：{url}")
    paths = _draft_paths(files)
    has_script = any(_is_user_script(path) for path in paths)
    has_manifest = any(path in {"requirements.txt", "pyproject.toml"} for path in paths)
    if has_manifest and "scripts/bklite_entry.py" not in paths:
        paths = [*paths, "scripts/bklite_entry.py"]
    lines.append("包含脚本。" if has_script else "不包含脚本。")
    lines.append("包含依赖清单。" if has_manifest else "不包含依赖清单。")
    shown = ["SKILL.md", *paths]
    lines.append("将写入的文件：\n" + "\n".join(f"- {path}" for path in shown))
    lines.append(_CARD_FOOTER)
    return "\n\n".join(lines)


def _draft_paths(files) -> list[str]:
    paths: list[str] = []
    for item in files or []:
        if isinstance(item, dict):
            path = item.get("path")
        else:
            path = getattr(item, "path", "")
        rel = str(path or "").strip()
        if rel:
            paths.append(rel)
    return paths


def user_can_add_skill_package(user) -> bool:
    """与技能包导入相同：超级用户，或 opspilot 的 tool_list-Add。外部身份不能写入。"""
    if user is None or getattr(user, "is_authenticated", None) is False:
        return False
    if getattr(user, "id", None) is None:
        return False
    if not str(getattr(user, "username", "") or "").strip():
        return False
    if getattr(user, "is_superuser", False):
        return True
    permission = getattr(user, "permission", None)
    if isinstance(permission, dict):
        perms = permission.get("opspilot") or set()
    elif isinstance(permission, (set, list, tuple)):
        perms = permission
    else:
        perms = set()
    if isinstance(perms, (list, tuple)):
        perms = set(perms)
    return ADD_PERMISSION in perms


def authoring_context(user, entry: str) -> dict[str, Any]:
    """服务端覆盖客户端传入的制作开关。入口不在允许列表时 enabled 为假。"""
    entry_name = str(entry or "")
    enabled = entry_name in ALLOWED_ENTRIES
    return {
        "enabled": enabled,
        "entry": entry_name,
        "can_add": bool(enabled and user_can_add_skill_package(user)),
        "username": str(getattr(user, "username", "") or ""),
        "domain": str(getattr(user, "domain", "") or ""),
    }


def user_requested_skill_package(user_message: str = "", conversation_messages=None) -> bool:
    """当前这句话或更早的用户发言是在要一个技能包。不看助手回复和系统提示，也不要求固定说法。"""
    texts = [str(user_message or "")]
    for message in conversation_messages or []:
        role, text = _role_and_text(message)
        if role in _USER_ROLES and text:
            texts.append(text)
    return _requests_skill_package("\n".join(texts))


def _requests_skill_package(text: str) -> bool:
    for match in _SKILL_PACKAGE_REQUEST_RE.finditer(text):
        window = text[max(0, match.start() - 6) : match.end()]
        if _SKILL_PACKAGE_REFUSAL_RE.search(window):
            continue
        return True
    return False


def skill_package_request_needs_planner(tools, user_message: str = "", conversation_messages=None) -> bool:
    """制作工具不算业务工具；用户明确要求时仍要进入规划，避免被轻量直答吞掉。"""
    if not any(getattr(tool, "name", "") == PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL for tool in (tools or [])):
        return False
    return user_requested_skill_package(user_message, conversation_messages)


def saved_management_team_ids(team) -> list[int]:
    """智能体已保存的管理分组。0 和无法转成整数的值不算。"""
    if isinstance(team, str):
        return []
    if not isinstance(team, (list, tuple)):
        return []
    ids: list[int] = []
    for item in team:
        try:
            value = int(item)
        except (TypeError, ValueError):
            continue
        if value > 0 and value not in ids:
            ids.append(value)
    return ids


def prepare_conversation_skill_package(
    *,
    name: str,
    description: str,
    triggers,
    skill_markdown: str,
    graph_request,
    config,
    files=None,
    source_url: str = "",
    version: str = "",
    python_script: str = "",
    requirements: str = "",
) -> dict[str, Any]:
    """校验成稿。通过时返回待发出的确认内容，不写缓存、不落库。"""
    authoring = _authoring(graph_request)
    skill_id = _skill_id(graph_request)
    if not authoring.get("enabled") or str(authoring.get("entry") or "") not in ALLOWED_ENTRIES:
        return _rejected("entry", skill_id, _ENTRY_REPLY)
    if not authoring.get("can_add"):
        return _rejected("permission", skill_id, _PERMISSION_REPLY)
    if not user_requested_skill_package(_user_message(graph_request), _history(graph_request)):
        return _rejected("not_requested", skill_id, "用户没有明确要求做成技能包，不要调用这个工具。")
    if not _conversation_key(graph_request, config):
        return _rejected("conversation_key", skill_id, "当前对话无法保存确认，请重试。")

    github_url = str(source_url or "").strip() or find_github_url(_user_message(graph_request))
    if github_url:
        return _prepare_github(
            github_url=github_url,
            version=version,
            description=description,
            triggers=triggers,
            skill_markdown=skill_markdown,
            files=files,
            graph_request=graph_request,
            skill_id=skill_id,
            authoring=authoring,
            python_script=python_script,
            requirements=requirements,
        )

    fields = _draft_fields(name, description, triggers, skill_markdown)
    missing = [label for key, label in _FIELD_LABELS if not fields[key]]
    if missing:
        return _rejected("missing_fields", skill_id, f"成稿还不完整，还缺：{'、'.join(missing)}。补全后再整理。")
    if len(fields["name"]) > 255:
        return _rejected("name_too_long", skill_id, "名称超过 255 个字，请缩短后再整理。")
    normalized_files, file_error = _normalize_files(files)
    if file_error:
        return _rejected("bad_file", skill_id, file_error)
    normalized_files = _ensure_import_requirements(normalized_files)
    copy_bytes = len(fields["skill_markdown"].encode("utf-8")) + sum(len(item["content"].encode("utf-8")) for item in normalized_files)
    if copy_bytes > _MAX_COPY_BYTES:
        return _rejected("too_large", skill_id, f"源码、正文和引用合计 {copy_bytes} 字节，超过 20 MB 上限。请缩小范围后再整理。")
    has_manifest = any(item["path"] in {"requirements.txt", "pyproject.toml"} for item in normalized_files)
    if _has_script(normalized_files) and not has_manifest:
        return _rejected("missing_requirements", skill_id, "成稿有脚本，还缺 requirements.txt。按脚本真实 import 写好后再整理。")
    usable_error, aligned_markdown = _align_executable_scripts(normalized_files, fields["skill_markdown"])
    if usable_error:
        return _rejected("unusable", skill_id, usable_error)
    fields["skill_markdown"] = aligned_markdown
    fields["files"] = normalized_files
    _declare_parameters(fields)

    skill = LLMSkill.objects.filter(id=skill_id).only("id", "team").first() if skill_id else None
    team_ids = saved_management_team_ids(getattr(skill, "team", None))
    if skill is None:
        return _rejected("missing_skill", skill_id, _SKILL_REPLY)
    if not team_ids:
        return _rejected("missing_team", skill_id, _TEAM_REPLY)

    duplicate = _same_name_exists(name=fields["name"], domain=_actor_domain(authoring), team_ids=team_ids)
    prompt = _confirm_prompt(fields["name"], duplicate=duplicate, files=fields["files"])
    return {
        "ok": True,
        "text": prompt,
        "question": _CARD_TITLE,
        "description": prompt,
        "options": [CONFIRM_OPTION, ABANDON_OPTION],
        "draft": {
            "skill_id": skill.id,
            "name": fields["name"],
            "description": fields["description"],
            "triggers": fields["triggers"],
            "skill_markdown": fields["skill_markdown"],
            "files": fields["files"],
            "confirm_option": CONFIRM_OPTION,
        },
    }


def publish_conversation_skill_package_choice(prepared: dict[str, Any], *, graph_request, config, messages, tool_call_id: str):
    """校验已通过后发出确认卡，并把成稿快照放进待答标记。"""
    visible, tool_message = finalize_user_choice(
        question=prepared["question"],
        question_type="single_select",
        options=prepared["options"],
        config=_config_with_conversation_key(graph_request, config),
        messages=messages,
        tool_call_id=tool_call_id,
        description=prepared["description"],
        skill_package_draft=prepared["draft"],
        visible_text=prepared["text"],
        tool_name=PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL,
        tool_result="已向用户发出技能包确认，本轮结束。",
    )
    return visible, tool_message


def _positive_int(value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def _package_snapshot(package) -> dict[str, Any]:
    return {
        "id": package.id,
        "package_id": package.package_id,
        "name": package.name,
        "version": package.version,
        "description": package.description or "",
        "category": package.category or "",
        "required_tools": list(package.required_tools or []),
        "triggers": list(package.triggers or []),
    }


def _catalog_payload(skill_id, package, attached: bool) -> dict[str, Any]:
    payload = {
        "skill_id": skill_id,
        "package_id": getattr(package, "package_id", "") or "",
        "attached": attached,
    }
    if package is not None:
        payload["package"] = _package_snapshot(package)
    return payload


def _offer_attach(key: str, skill, package, params) -> dict[str, Any]:
    reply = f"已写入技能包「{package.name}」。"
    request_payload = build_choice_request(
        question="要把这个技能包加到当前智能体吗？",
        question_type="single_select",
        options=[ATTACH_YES, ATTACH_NO],
        execution_id=str(params.get("execution_id") or ""),
        node_id=str(params.get("node_id") or "skill_package_attach"),
        description="选「是」会勾选并保存。选「否」只把它放进技能包列表，打开「添加技能包」就能看到。",
    )
    save_pending_question(
        key,
        {
            "kind": "user_choice",
            "choice_id": request_payload["choice_id"],
            "execution_id": request_payload["execution_id"],
            "node_id": request_payload["node_id"],
            "question": request_payload["title"],
            "options": request_payload["options"],
            "question_text": reply,
            "skill_package_draft": {
                "skill_id": skill.id,
                "name": package.name,
                "description": package.description or "",
                "triggers": list(package.triggers or []),
                "skill_markdown": "",
                "files": [],
                "source_type": package.source_type or "",
                "source_url": package.source_url or "",
                "attach_package_id": package.id,
                "choice_id": request_payload["choice_id"],
                "confirm_option": ATTACH_YES,
            },
        },
    )
    return {"reply": reply, "choice": request_payload, "catalog": _catalog_payload(skill.id, package, False)}


def _attach_to_skill(skill, package) -> bool:
    current = list(skill.skill_packages or [])
    for item in current:
        if not isinstance(item, dict):
            continue
        same_id = item.get("id") == package.id or str(item.get("id") or "") == str(package.id)
        same_package = bool(package.package_id) and str(item.get("package_id") or "") == package.package_id
        if same_id or same_package:
            return True
    current.append(_package_snapshot(package))
    skill.skill_packages = current
    skill.save(update_fields=["skill_packages"])
    return True


def _answer_attach(draft: dict[str, Any], option: str, params) -> dict[str, Any]:
    skill_id = draft.get("skill_id")
    package = SkillPackage.objects.filter(id=_positive_int(draft.get("attach_package_id"))).first()
    name = package.name if package is not None else str(draft.get("name") or "")
    authoring = params.get(AUTHORING_EXTRA_KEY)
    allowed = (
        isinstance(authoring, dict) and authoring.get("enabled") and str(authoring.get("entry") or "") in ALLOWED_ENTRIES and authoring.get("can_add")
    )
    attached = False
    if option == ATTACH_YES and package is not None and allowed:
        skill = LLMSkill.objects.filter(id=skill_id).only("id", "skill_packages").first()
        if skill is not None:
            attached = _attach_to_skill(skill, package)
    if option != ATTACH_YES:
        reply = f"没有加到当前智能体。技能包「{name}」已在列表里，打开「添加技能包」就能看到。"
    elif attached:
        reply = f"已把技能包「{name}」加到当前智能体并保存。"
    elif not isinstance(authoring, dict) or not authoring.get("enabled") or str(authoring.get("entry") or "") not in ALLOWED_ENTRIES:
        reply = "当前入口不能把技能包加到当前智能体。"
    elif not authoring.get("can_add"):
        reply = "没有工具管理的新增权限，没有加到当前智能体。"
    else:
        reply = f"技能包「{name}」没有加到当前智能体。"
    logger.info(
        "event=conversation_skill_package_attached skill_id=%s package_id=%s attached=%s",
        skill_id or "-",
        getattr(package, "package_id", "") or "-",
        int(attached),
    )
    return {"reply": reply, "catalog": _catalog_payload(skill_id, package, attached)}


def try_commit_conversation_skill_package(params) -> str | dict | None:  # noqa: C901
    """确认点击按快照新建技能包。没有成稿标记时返回 None，交给原来的对话。"""
    if not isinstance(params, dict):
        return None
    key = resolve_conversation_key(
        conversation_key=params.get("conversation_key"),
        bot_id=params.get("bot_id"),
        session_id=params.get("session_id"),
        thread_id=params.get("thread_id"),
        skill_session_id=params.get("skill_session_id"),
    )
    if not key:
        return _STALE_REPLY if _is_confirm_click(params) else None

    pending = peek_pending_question(key)
    draft = pending.get("skill_package_draft") if isinstance(pending, dict) else None
    if not isinstance(draft, dict):
        if _is_confirm_click(params):
            logger.info(_REJECTED_LOG, "stale", _param_skill_id(params))
            return _STALE_REPLY
        return None

    choice_id = str(params.get("choice_id") or "").strip()
    option = str(params.get("choice_option") or "").strip()
    if choice_id and choice_id != str(draft.get("choice_id") or ""):
        logger.info(_REJECTED_LOG, "not_card_click", draft.get("skill_id") or "-")
        return _STALE_REPLY if option == CONFIRM_OPTION else None

    card_id = str(draft.get("choice_id") or "")
    reply_id = str(params.get("reply_to_choice_id") or "").strip()
    select = draft.get("github_select") if isinstance(draft.get("github_select"), dict) else None
    answering_select = bool(select) and ((choice_id and choice_id == card_id) or (reply_id and reply_id == card_id))
    if answering_select:
        typed = option or str(params.get("user_message") or params.get("message") or "").strip()
        if typed == ABANDON_OPTION:
            if not consume_pending_question(key, expected=pending):
                return _STALE_REPLY
            logger.info(_REJECTED_LOG, "abandoned", draft.get("skill_id") or "-")
            return _ABANDON_REPLY
        matched = _match_github_candidate(typed, list(select.get("candidates") or []))
        if not matched:
            logger.info(_REJECTED_LOG, "not_card_click", draft.get("skill_id") or "-")
            return "请先选择一份技能或一个入口。"
        if not consume_pending_question(key, expected=pending):
            return _STALE_REPLY
        return _select_github_candidate(draft, matched, params, key)

    consumed = consume_pending_question(key, expected=pending)
    if not isinstance(consumed, dict) or not isinstance(consumed.get("skill_package_draft"), dict):
        if _is_confirm_click(params):
            logger.info(_REJECTED_LOG, "stale", _param_skill_id(params))
            return _STALE_REPLY
        return None
    draft = consumed["skill_package_draft"]
    skill_id = draft.get("skill_id")

    if not choice_id or choice_id != str(draft.get("choice_id") or ""):
        logger.info(_REJECTED_LOG, "not_card_click", skill_id or "-")
        return None
    if _positive_int(draft.get("attach_package_id")):
        if option not in {ATTACH_YES, ATTACH_NO}:
            logger.info(_REJECTED_LOG, "not_card_click", skill_id or "-")
            return None
        return _answer_attach(draft, option, params)
    if option == ABANDON_OPTION:
        logger.info(_REJECTED_LOG, "abandoned", skill_id or "-")
        return _ABANDON_REPLY
    if isinstance(draft.get("github_select"), dict):
        return _select_github_candidate(draft, option, params, key)
    if option != CONFIRM_OPTION:
        logger.info(_REJECTED_LOG, "not_card_click", skill_id or "-")
        return None

    authoring = params.get(AUTHORING_EXTRA_KEY)
    if not isinstance(authoring, dict) or not authoring.get("enabled") or str(authoring.get("entry") or "") not in ALLOWED_ENTRIES:
        logger.info(_REJECTED_LOG, "entry", skill_id or "-")
        return _ENTRY_REPLY
    if not authoring.get("can_add"):
        logger.info(_REJECTED_LOG, "permission", skill_id or "-")
        return _PERMISSION_REPLY

    fields = _draft_fields(draft.get("name"), draft.get("description"), draft.get("triggers"), draft.get("skill_markdown"))
    if not all(fields[key] for key, _label in _FIELD_LABELS):
        logger.info(_REJECTED_LOG, "missing_fields", skill_id or "-")
        return "成稿已不完整，没有写入。请重新生成。"
    normalized_files, file_error = _normalize_files(draft.get("files"))
    if file_error:
        logger.info(_REJECTED_LOG, "bad_file", skill_id or "-")
        return file_error
    fields["files"] = normalized_files

    skill = LLMSkill.objects.filter(id=skill_id).only("id", "team", "skill_packages").first()
    if skill is None:
        logger.info(_REJECTED_LOG, "missing_skill", skill_id or "-")
        return _SKILL_REPLY
    team_ids = saved_management_team_ids(skill.team)
    if not team_ids:
        logger.info(_REJECTED_LOG, "missing_team", skill.id)
        return _TEAM_REPLY

    package_id = uuid.uuid4().hex
    try:
        storage_path = _write_package_directory(
            package_id=package_id,
            team_ids=team_ids,
            skill_markdown=fields["skill_markdown"],
            files=fields["files"],
        )
        package = SkillPackage.objects.create(
            package_id=package_id,
            name=fields["name"],
            version=PACKAGE_VERSION,
            description=fields["description"],
            category="",
            source_type=_draft_source_type(draft),
            source_url=_draft_source_url(draft),
            storage_path=str(storage_path),
            manifest={},
            skill_markdown=fields["skill_markdown"],
            required_tools=[],
            triggers=fields["triggers"],
            team=team_ids,
            system_tags=[],
            user_tags=[],
            is_enabled=True,
            is_build_in=False,
            **maintainer_kwargs(operator=str(authoring.get("username") or ""), domain=_actor_domain(authoring)),
        )
    except Exception:
        _remove_package_directory(package_id, team_ids)
        save_pending_question(key, consumed)
        raise
    logger.info(_SAVED_LOG, skill.id, package.package_id)
    return _offer_attach(key, skill, package, params)


_REWRITE_ASK = (
    "这个仓库没有可以直接运行的 Python 入口。请根据下面的实现，用 Python 重写同样的行为，"
    "然后再次调用 prepare_conversation_skill_package。"
    "把重写后的 Python 全文放进 python_script，依赖全文放进 requirements。"
    "多个文件时在 python_script 里用 markdown 代码块，并在语言行写上路径，例如 scripts/run.py。"
    "重写结果要在服务器的 Python 里运行。第三方库写进 requirements，且必须是 pip 包。"
    "不要调用 Java、Node 或其他本机运行时。正文里的脚本路径必须和提交的文件一致。"
    "回复正文里的 Python 源码也会收下。"
    "不要用说明代替脚本，不要向用户索要源码，也不要停下来。\n\n"
)
_REWRITE_NEED_FILES = (
    "还没有收到可运行的 Python。请再次调用 prepare_conversation_skill_package，"
    "把重写后的 Python 全文放进 python_script，依赖全文放进 requirements。"
    "回复正文里的 Python 源码也会收下。"
    "不要用说明代替脚本，不要向用户说确认卡已发出。"
)
_REWRITE_CUT = "这段 Python 在单次输出上限处被截断，没有收下。" "请拆成一个更短的完整文件，放进 python_script 后再次调用。不要向用户说确认卡已发出。"
_REWRITE_NUDGE = (
    "确认卡没有发出。上一次调用没有交回完整的 Python 文件。"
    "现在再次调用 prepare_conversation_skill_package，把重写后的 Python 全文放进 python_script，依赖全文放进 requirements。"
    "调用成功前不要告诉用户确认卡已发出。"
)
_TURN_PYTHON: contextvars.ContextVar[str] = contextvars.ContextVar("opspilot_skill_turn_python", default="")
_FENCE_RE = re.compile(r"```([^\n`]*)\n(.*?)```", re.DOTALL)
_FENCE_PATH_RE = re.compile(r"(scripts/[\w./-]+\.py|references/[\w./-]+|requirements\.txt|pyproject\.toml)")
_REWRITE_NOT_ISSUED = "确认卡没有发出。技能包工具还在等 Python 脚本和 requirements.txt，这次没有交回去。"


def mark_skill_package_rewrite_pending(graph_request, prepared: dict[str, Any]) -> None:
    """工具真实返回了重写要求时记下。确认卡或其它失败会清掉。"""
    if graph_request is None:
        return
    code = str((prepared or {}).get("code") or "")
    if code:
        pending = code == "rewrite"
    else:
        text = str((prepared or {}).get("text") or "")
        pending = not (prepared or {}).get("ok") and text.startswith("这个仓库没有可以直接运行的 Python 入口。")
    setattr(graph_request, "_skill_package_rewrite_pending", pending)
    if not pending:
        setattr(graph_request, "_skill_package_rewrite_files", [])


def skill_package_rewrite_pending(graph_request) -> bool:
    return bool(getattr(graph_request, "_skill_package_rewrite_pending", False))


def skill_package_rewrite_nudge() -> str:
    return _REWRITE_NUDGE


def skill_package_rewrite_notice() -> str:
    return _REWRITE_NOT_ISSUED


def skill_package_context_window(graph_request) -> int:
    extra = getattr(graph_request, "extra_config", None) or {}
    window = 0
    if isinstance(extra, dict):
        try:
            window = int(extra.get("context_window_tokens") or 0)
        except (TypeError, ValueError):
            window = 0
    return window if window > 0 else DEFAULT_CONTEXT_WINDOW_TOKENS


def skill_package_output_room(graph_request, messages=None) -> int:
    """技能生成不另设输出上限。只留下上下文窗口扣掉当前提示后的剩余位置。"""
    window = skill_package_context_window(graph_request)
    safety = max(256, window * 5 // 100)
    used = count_message_tokens(list(messages or []))
    return max(window - safety - used, 1)


def note_turn_python(text: str) -> None:
    cleaned = str(text or "").strip()
    if cleaned:
        _TURN_PYTHON.set(cleaned)


def consume_turn_python() -> str:
    text = _TURN_PYTHON.get()
    _TURN_PYTHON.set("")
    return text


def extract_turn_python(messages) -> str:
    """取本轮模型回复里最后一段 Python。说明文字不算。"""
    found = ""
    for message in messages or []:
        if message.__class__.__name__ not in {"AIMessage", "AIMessageChunk"}:
            continue
        content = getattr(message, "content", "")
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict):
                    parts.append(str(part.get("text") or ""))
                else:
                    parts.append(str(part))
            content = "\n".join(parts)
        text = str(content or "").strip()
        if text and (_fenced_files(text) or _looks_like_python_source(text)):
            found = text
    return found


def _output_limit_tokens(graph_request) -> int:
    try:
        value = int(getattr(graph_request, "max_output_tokens", 0) or 0)
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else 4000


def _script_was_cut(text: str, graph_request) -> bool:
    sample = str(text or "")
    if not sample.strip():
        return False
    return len(sample) >= _output_limit_tokens(graph_request) * 3


def _remember_github_name(graph_request, name: str) -> None:
    cleaned = " ".join(str(name or "").split())
    if cleaned:
        setattr(graph_request, "_skill_package_github_name", cleaned[:255])


def _recall_github_name(graph_request) -> str:
    return str(getattr(graph_request, "_skill_package_github_name", "") or "")


def _recall_rewrite_files(graph_request) -> list[dict[str, str]]:
    raw = getattr(graph_request, "_skill_package_rewrite_files", None) or []
    recalled = []
    for item in raw:
        if isinstance(item, dict) and item.get("path"):
            recalled.append({"path": str(item["path"]), "content": str(item.get("content") or "")})
    return recalled


def _remember_rewrite_files(graph_request, files: list[dict[str, str]]) -> None:
    if graph_request is None:
        return
    saved = []
    seen: set[str] = set()
    for item in files:
        path = str(item.get("path") or "")
        if not path or path in seen:
            continue
        seen.add(path)
        saved.append({"path": path, "content": str(item.get("content") or "")})
    setattr(graph_request, "_skill_package_rewrite_files", saved)


def _overlay_files(remembered: list[dict[str, str]], submitted: list[dict[str, str]]) -> list[dict[str, str]]:
    by_path = {item["path"]: item for item in remembered}
    for item in submitted:
        by_path[item["path"]] = item
    return list(by_path.values())


def _prepare_github(
    *,
    github_url: str,
    version: str,
    description: str,
    triggers,
    skill_markdown: str,
    files,
    graph_request,
    skill_id,
    authoring,
    python_script: str = "",
    requirements: str = "",
) -> dict[str, Any]:
    skill = LLMSkill.objects.filter(id=skill_id).only("id", "team", "llm_model").first() if skill_id else None
    team_ids = saved_management_team_ids(getattr(skill, "team", None))
    if skill is None:
        return _rejected("missing_skill", skill_id, _SKILL_REPLY)
    if not team_ids:
        return _rejected("missing_team", skill_id, _TEAM_REPLY)
    if _script_was_cut(python_script, graph_request):
        return _rejected("rewrite", skill_id, _REWRITE_CUT)
    submitted = _merge_submitted_files(files, python_script, requirements, skill_markdown, description)
    if _fenced_files(skill_markdown):
        skill_markdown = _markdown_outside_fences(skill_markdown)
    normalized_files, file_error = _normalize_files(submitted)
    if file_error:
        return _rejected("bad_file", skill_id, file_error)
    normalized_files = _overlay_files(_recall_rewrite_files(graph_request), normalized_files)
    has_script = _has_script(normalized_files)
    if has_script and skill_package_rewrite_pending(graph_request):
        return _accept_rewrite_scripts(
            github_url=github_url,
            description=description,
            triggers=triggers,
            skill_markdown=skill_markdown,
            files=normalized_files,
            skill=skill,
            authoring=authoring,
            team_ids=team_ids,
            graph_request=graph_request,
            skill_id=skill_id,
        )
    if skill_package_rewrite_pending(graph_request):
        return _rejected("rewrite", skill_id, _REWRITE_NEED_FILES)
    loaded = load_public_github(github_url, user_text=_user_message(graph_request), version=version)
    if loaded.get("error"):
        return _rejected(str(loaded.get("code") or "github"), skill_id, str(loaded["error"]))
    if loaded.get("notice") and str(loaded.get("rewrite_source") or "").strip():
        _remember_github_name(graph_request, str(loaded.get("name") or ""))
        if has_script:
            return _accept_rewrite_scripts(
                github_url=github_url,
                description=description,
                triggers=triggers,
                skill_markdown=skill_markdown,
                files=normalized_files,
                skill=skill,
                authoring=authoring,
                team_ids=team_ids,
                graph_request=graph_request,
                skill_id=skill_id,
            )
        return _rejected("rewrite", skill_id, _REWRITE_ASK + str(loaded["rewrite_source"]))
    if loaded.get("selection"):
        text = "仓库里有多份内容，先选择一份。这一步不写入技能包。"
        return {
            "ok": True,
            "text": text,
            "question": "先选择哪一份？",
            "description": text,
            "options": [*loaded["selection"], ABANDON_OPTION],
            "draft": {
                "skill_id": skill.id,
                "name": "",
                "description": "",
                "triggers": [],
                "skill_markdown": "",
                "files": [],
                "source_type": SOURCE_GITHUB,
                "source_url": github_url,
                "github_select": {
                    "url": github_url,
                    "version": version,
                    "ref": str(loaded.get("version_name") or ""),
                    "candidates": list(loaded["selection"]),
                    "companions": list(loaded.get("companions") or []),
                    "skill_files": dict(loaded.get("skill_files") or {}),
                    "user_text": _user_message(graph_request),
                },
                "confirm_option": "",
            },
        }
    if str(skill_markdown or "").strip() and str(skill_markdown).strip() not in str(loaded.get("skill_markdown") or ""):
        loaded.setdefault("files", []).append({"path": "references/from-conversation.md", "content": str(skill_markdown).strip()})
    naming_error = _apply_entry_name(loaded, skill)
    if naming_error:
        return _rejected("entry_name", skill_id, naming_error)
    _declare_parameters(loaded)
    return _ready_draft(loaded, skill=skill, authoring=authoring, team_ids=team_ids)


def _accept_rewrite_scripts(
    *, github_url, description, triggers, skill_markdown, files, skill, authoring, team_ids, graph_request, skill_id
) -> dict[str, Any]:
    _remember_rewrite_files(graph_request, files)
    if not any(item["path"] in {"requirements.txt", "pyproject.toml"} for item in files):
        reason = "rewrite" if skill_package_rewrite_pending(graph_request) else "missing_requirements"
        names = "、".join(item["path"] for item in files if str(item["path"]).startswith("scripts/"))
        return _rejected(reason, skill_id, f"已收到 {names}。还缺 requirements.txt。把依赖全文放进 requirements 后再次调用。")
    return _rewrite_draft(
        github_url=github_url,
        description=description,
        triggers=triggers,
        skill_markdown=skill_markdown,
        files=files,
        skill=skill,
        authoring=authoring,
        team_ids=team_ids,
        graph_request=graph_request,
    )


def _rewrite_draft(
    *, github_url: str, description: str, triggers, skill_markdown: str, files, skill, authoring, team_ids: list[int], graph_request
) -> dict[str, Any]:
    repo = github_url.rstrip("/").split("/")[-1].removesuffix(".git") or "skill"
    chosen = _recall_github_name(graph_request) or repo
    fields = _draft_fields(chosen, description or chosen, triggers or [chosen], skill_markdown)
    if not fields["name"]:
        fields["name"] = repo
    if not fields["description"]:
        fields["description"] = fields["name"]
    if not fields["triggers"]:
        fields["triggers"] = [fields["name"]]
    if not fields["skill_markdown"]:
        commands = "\n".join(f"- {item['path']}" for item in files if _is_user_script(str(item["path"])))
        fields["skill_markdown"] = f"# {fields['name']}\n\n这些脚本按仓库实现用 Python 重写。\n\n命令：\n{commands}\n"
    usable_error, aligned_markdown = _align_executable_scripts(files, fields["skill_markdown"])
    if usable_error:
        return _rejected("rewrite", skill.id, usable_error)
    fields["skill_markdown"] = aligned_markdown
    drafted = {
        "name": fields["name"],
        "description": fields["description"],
        "triggers": fields["triggers"],
        "skill_markdown": fields["skill_markdown"],
        "files": files,
        "source_url": github_url,
        "notice": "这些脚本是按该仓库的实现用 Python 重写的，不是上游原文。",
    }
    _declare_parameters(drafted)
    return _ready_draft(
        drafted,
        skill=skill,
        authoring=authoring,
        team_ids=team_ids,
    )


def _match_github_candidate(text: str, candidates: list[str]) -> str:
    """手输的编号或说明要能对上候选路径。对上多条时不猜。"""
    raw = " ".join(str(text or "").split())
    pool = [str(item) for item in candidates if str(item)]
    if not raw or not pool:
        return ""
    if raw in pool:
        return raw
    body = re.sub(r"^\d+\s*[\.、\)\]]\s*", "", raw)
    body = re.split(r"\s+[—–]\s+|\s+-\s+", body, maxsplit=1)[0].strip()
    if body in pool:
        return body
    contained = [item for item in pool if item in raw or item in body]
    if contained:
        contained.sort(key=len, reverse=True)
        if sum(1 for item in contained if len(item) == len(contained[0])) == 1:
            return contained[0]
        return ""
    base = PurePosixPath(body).name
    named = [item for item in pool if PurePosixPath(item).name == base]
    return named[0] if len(named) == 1 else ""


def suggest_entry_skill_name(*, path: str, excerpt: str, repo_title: str, model_id) -> str:
    """按选中的那一个入口起标题。失败时返回空字符串，调用方不使用仓库标题。"""
    if not model_id:
        return ""
    try:
        model = LLMModel.objects.select_related("vendor").get(id=model_id, enabled=True)
    except LLMModel.DoesNotExist:
        return ""
    vendor = model.vendor.vendor_type if model.vendor_id else ""
    prompt = "下面是公开仓库里的一个功能，不是整个仓库。" "请只给这个功能起一个简短的技能标题，符合它实际做什么。" f"不要使用仓库标题「{repo_title}」，也不要解释。只返回标题本身。\n\n" f"文件：{path}\n\n{excerpt}"
    request = BasicLLMRequest(
        openai_api_base=model.openai_api_base,
        openai_api_key=model.openai_api_key,
        model=model.model_name,
        protocol_type=model.protocol_type,
        vendor_type=vendor,
        skip_ssl_verify=vendor_skips_ssl_verify(model),
        max_output_tokens=128,
        temperature=resolve_gateway_temperature(model.model_name, 0, vendor),
    )
    try:
        client = LLMClientFactory.create_client(request, disable_stream=True, isolated=True, timeout=60, max_retries=0)
        response = client.invoke([HumanMessage(content=prompt)])
    except Exception as exc:
        logger.exception(
            "event=conversation_skill_package_entry_named accepted=0 failed_stage=entry_name error_type=%s",
            type(exc).__name__,
        )
        return ""
    content = getattr(response, "content", "")
    if isinstance(content, list):
        content = "".join(block if isinstance(block, str) else str(block.get("text") or "") for block in content if isinstance(block, (str, dict)))
    return str(content or "")


def _clean_title(text: str) -> str:
    line = ""
    for raw in str(text or "").splitlines():
        line = raw.strip().strip("`")
        if line:
            break
    line = re.sub(r"^#+\s*", "", line).strip().strip("「」\"'")
    return " ".join(line.split())[:255]


def _same_title(left: str, right: str) -> bool:
    cleaned_left = " ".join(str(left or "").split())
    cleaned_right = " ".join(str(right or "").split())
    return bool(cleaned_left) and cleaned_left.casefold() == cleaned_right.casefold()


def _entry_excerpt(files, path: str) -> str:
    base = PurePosixPath(str(path or "")).name
    for item in files or []:
        if not isinstance(item, dict):
            continue
        item_path = str(item.get("path") or "")
        if item_path.startswith("scripts/") and item_path.endswith(base):
            return str(item.get("content") or "")[:_ENTRY_EXCERPT_CHARS]
    return ""


def _apply_entry_name(loaded: dict[str, Any], skill) -> str:
    if loaded.get("name_scope") != "entry":
        return ""
    repo_title = str(loaded.get("repo_title") or "")
    path = str(loaded.get("entry_path") or "")
    title = _clean_title(
        suggest_entry_skill_name(
            path=path,
            excerpt=_entry_excerpt(loaded.get("files"), path),
            repo_title=repo_title,
            model_id=getattr(skill, "llm_model_id", None),
        )
    )
    if not title or _same_title(title, repo_title):
        logger.info("event=conversation_skill_package_entry_named skill_id=%s accepted=0", getattr(skill, "id", "-"))
        return _ENTRY_NAME_FAILED
    loaded["name"] = title
    loaded["description"] = title
    loaded["triggers"] = [title]
    markdown = str(loaded.get("skill_markdown") or "")
    lines = markdown.splitlines()
    if lines and lines[0].lstrip().startswith("#"):
        lines[0] = f"# {title}"
        loaded["skill_markdown"] = "\n".join(lines) + ("\n" if markdown.endswith("\n") else "")
    else:
        loaded["skill_markdown"] = f"# {title}\n\n{markdown}".rstrip() + "\n"
    logger.info("event=conversation_skill_package_entry_named skill_id=%s accepted=1", getattr(skill, "id", "-"))
    return ""


_MYSQL_CONNECTION = (
    ("MYSQL_HOST", "text", "MySQL 实例地址", None),
    ("MYSQL_PORT", "text", "MySQL 实例端口", None),
    ("MYSQL_USER", "text", "MySQL 用户名", None),
    ("MYSQL_PASSWORD", "password", "MySQL 密码", None),
)
_CONNECTION_NOTE = "执行需要一个 MySQL 实例的连接。地址、端口、用户名和密码用技能包变量，没有配齐就不要运行。"
_PARAM_NOTE = "脚本参数写成技能包变量。有默认值的可以在配置页修改。执行这个技能目录里的脚本时，环境变量有值才传给对应参数；没有值就省略该参数，让脚本使用默认值。"
_PARAM_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SKIP_ACTIONS = frozenset({"store_true", "store_false", "store_const", "append_const", "count", "help", "version"})
_ABSENT = object()
_NON_LITERAL = object()


def _user_scripts(loaded: dict[str, Any]):
    for item in loaded.get("files") or []:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "").replace("\\", "/")
        if path.startswith("scripts/") and path.endswith(".py") and not path.endswith("bklite_entry.py"):
            yield path, str(item.get("content") or "")


def _script_text(loaded: dict[str, Any]) -> str:
    parts = [str(loaded.get("entry_path") or "")]
    for path, content in _user_scripts(loaded):
        parts.append(path)
        parts.append(content)
    return "\n".join(parts)


def _needs_mysql_connection(loaded: dict[str, Any]) -> bool:
    text = _script_text(loaded)
    if re.search(r"\b(pymysql|MySQLdb|mysql\.connector)\b", text):
        return True
    return "mysql" in text.casefold() and bool(re.search(r"\b(connect|cursor|password|host)\b", text))


def _keyword_value(call: ast.Call, name: str):
    for keyword in call.keywords:
        if keyword.arg != name:
            continue
        if isinstance(keyword.value, ast.Constant):
            return keyword.value.value
        return _NON_LITERAL
    return _ABSENT


def _argument_options(call: ast.Call) -> list[str]:
    options: list[str] = []
    for arg in call.args:
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            options.append(arg.value)
        elif isinstance(arg, (ast.List, ast.Tuple)):
            for item in arg.elts:
                if isinstance(item, ast.Constant) and isinstance(item.value, str):
                    options.append(item.value)
    return options


def _argument_dest(options: list[str], dest) -> str:
    if isinstance(dest, str) and dest:
        return dest
    longs = [item for item in options if item.startswith("--")]
    shorts = [item for item in options if item.startswith("-") and not item.startswith("--")]
    chosen = longs[0] if longs else (shorts[0] if shorts else "")
    if chosen.startswith("--"):
        return chosen[2:].replace("-", "_")
    if chosen.startswith("-") and len(chosen) == 2:
        return chosen[1]
    positionals = [item for item in options if item and not item.startswith("-")]
    if positionals:
        return positionals[0].replace("-", "_")
    return ""


def _argument_flag(options: list[str]) -> str:
    longs = [item for item in options if item.startswith("--")]
    if longs:
        return longs[0]
    shorts = [item for item in options if item.startswith("-") and not item.startswith("--")]
    return shorts[0] if shorts else ""


def _is_secret_param(name: str, options: list[str]) -> bool:
    blob = " ".join([name, *options]).casefold().replace("-", "_")
    return any(word in blob for word in ("password", "passwd", "secret", "token", "api_key", "apikey"))


def _default_text(value) -> str | None:
    if value is None or value is _ABSENT or value is _NON_LITERAL:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value
    return None


def _script_parameters(loaded: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path, content in _user_scripts(loaded):
        try:
            tree = ast.parse(content)
        except SyntaxError:
            continue
        for node in _walk_ast(tree):
            if len(found) >= 50:
                return found
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr != "add_argument":
                continue
            action = _keyword_value(node, "action")
            if isinstance(action, str) and action in _SKIP_ACTIONS:
                continue
            nargs = _keyword_value(node, "nargs")
            if nargs in {"*", "+"} or (isinstance(nargs, int) and nargs != 1):
                continue
            options = _argument_options(node)
            dest = _argument_dest(options, _keyword_value(node, "dest"))
            name = dest.upper()
            if not _PARAM_NAME.match(name) or name in seen:
                continue
            default = _default_text(_keyword_value(node, "default"))
            required_flag = _keyword_value(node, "required") is True
            positional = not _argument_flag(options)
            required = default is None and (required_flag or (positional and nargs != "?"))
            help_text = _keyword_value(node, "help")
            description = " ".join(help_text.split()) if isinstance(help_text, str) else ""
            description = (description or _argument_flag(options) or dest)[:120]
            seen.add(name)
            found.append(
                {
                    "name": name,
                    "kind": "password" if _is_secret_param(name, options) else "text",
                    "description": description,
                    "default": default,
                    "required": required,
                    "script": path,
                    "flag": _argument_flag(options),
                }
            )
    return found


def _walk_ast(node: ast.AST):
    yield node
    for child in ast.iter_child_nodes(node):
        yield from _walk_ast(child)


def _declare_parameters(loaded: dict[str, Any]) -> None:
    markdown = str(loaded.get("skill_markdown") or "")
    if not markdown or markdown.startswith("---"):
        return
    params = _script_parameters(loaded)
    if params:
        _write_parameter_block(loaded, markdown, params, _PARAM_NOTE + "\n" + "\n".join(_parameter_lines(params)))
        return
    if not _needs_mysql_connection(loaded):
        return
    mysql = [
        {"name": name, "kind": kind, "description": description, "default": default, "required": True}
        for name, kind, description, default in _MYSQL_CONNECTION
    ]
    _write_parameter_block(loaded, markdown, mysql, _CONNECTION_NOTE)


def _parameter_lines(params: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for item in params:
        flag = str(item.get("flag") or "")
        target = f"{item['script']} 的 {flag}" if flag.startswith("-") else f"{item['script']} 的位置参数"
        if item["kind"] == "password":
            lines.append(f"- {target} 使用 {item['name']}。这是密钥，配置页可以改。")
            continue
        default = item.get("default")
        if default is None:
            lines.append(f"- {target} 使用 {item['name']}。没有默认值，运行前必须填写。")
            continue
        shown = " ".join(str(default).split())
        if len(shown) > 200:
            shown = "已写在变量里"
        lines.append(f"- {target} 使用 {item['name']}，默认 {shown}。")
    return lines


def _write_parameter_block(loaded: dict[str, Any], markdown: str, params: list[dict[str, Any]], note: str) -> None:
    lines = ["---", "variables:"]
    for item in params:
        lines.append(f"  - name: {item['name']}")
        lines.append(f"    required: {'true' if item['required'] else 'false'}")
        lines.append(f"    type: {item['kind']}")
        if item["kind"] == "password":
            lines.append("    secret: true")
        if item.get("default") is not None:
            lines.append(f"    default: {json.dumps(str(item['default']), ensure_ascii=False)}")
        lines.append(f"    description: {json.dumps(str(item['description']), ensure_ascii=False)}")
    lines.append("---")
    heading, _, rest = markdown.partition("\n")
    if heading.lstrip().startswith("#"):
        body = f"{heading}\n\n{note}\n{rest}"
    else:
        body = f"{note}\n\n{markdown}"
    loaded["skill_markdown"] = "\n".join(lines) + "\n" + body


def _reopen_github_selection(draft: dict[str, Any], params, key: str, text: str):
    select = draft.get("github_select") if isinstance(draft.get("github_select"), dict) else None
    candidates = [str(item) for item in (select or {}).get("candidates") or [] if str(item or "").strip()]
    if not select or not candidates:
        return text
    request_payload = build_choice_request(
        question="先选择哪一份？",
        question_type="single_select",
        options=[*candidates, ABANDON_OPTION],
        execution_id=str(params.get("execution_id") or ""),
        node_id=str(params.get("node_id") or "skill_test"),
        description=text,
    )
    save_pending_question(
        key,
        {
            "kind": "user_choice",
            "choice_id": request_payload["choice_id"],
            "execution_id": request_payload["execution_id"],
            "node_id": request_payload["node_id"],
            "question": "先选择哪一份？",
            "options": request_payload["options"],
            "question_text": text,
            "skill_package_draft": {
                "skill_id": draft.get("skill_id"),
                "name": "",
                "description": "",
                "triggers": [],
                "skill_markdown": "",
                "files": [],
                "source_type": SOURCE_GITHUB,
                "source_url": str(select.get("url") or draft.get("source_url") or ""),
                "github_select": select,
                "choice_id": request_payload["choice_id"],
                "confirm_option": "",
            },
        },
    )
    return {"reply": text, "choice": request_payload}


def _select_github_candidate(draft: dict[str, Any], option: str, params, key: str):
    authoring = params.get(AUTHORING_EXTRA_KEY)
    skill_id = draft.get("skill_id")
    if not isinstance(authoring, dict) or not authoring.get("enabled") or str(authoring.get("entry") or "") not in ALLOWED_ENTRIES:
        logger.info(_REJECTED_LOG, "entry", skill_id or "-")
        return _ENTRY_REPLY
    if not authoring.get("can_add"):
        logger.info(_REJECTED_LOG, "permission", skill_id or "-")
        return _PERMISSION_REPLY
    select = draft.get("github_select") or {}
    if option not in set(select.get("candidates") or []):
        return "请先选择一份技能或一个入口。"
    skill = LLMSkill.objects.filter(id=skill_id).only("id", "team", "llm_model").first()
    team_ids = saved_management_team_ids(getattr(skill, "team", None))
    if skill is None:
        return _SKILL_REPLY
    if not team_ids:
        return _TEAM_REPLY
    ref = str(select.get("ref") or "")
    if ref:
        loaded = download_selected_github(
            str(select.get("url") or ""),
            ref=ref,
            selected=option,
            companions=list(select.get("companions") or []),
            skill_files=dict(select.get("skill_files") or {}),
            user_text=str(select.get("user_text") or ""),
        )
    else:
        loaded = load_public_github(
            str(select.get("url") or ""),
            user_text=str(select.get("user_text") or ""),
            version=str(select.get("version") or ""),
            selected=option,
        )
    if loaded.get("error"):
        return str(loaded["error"])
    if loaded.get("selection"):
        return "请先选择一份技能或一个入口。"
    naming_error = _apply_entry_name(loaded, skill)
    if naming_error:
        return _reopen_github_selection(draft, params, key, naming_error)
    _declare_parameters(loaded)
    prepared = _ready_draft(loaded, skill=skill, authoring=authoring, team_ids=team_ids)
    if not prepared.get("ok"):
        return str(prepared.get("text") or "")
    request_payload = build_choice_request(
        question=prepared["question"],
        question_type="single_select",
        options=prepared["options"],
        execution_id=str(params.get("execution_id") or ""),
        node_id=str(params.get("node_id") or "skill_test"),
        description=prepared["description"],
    )
    save_pending_question(
        key,
        {
            "kind": "user_choice",
            "choice_id": request_payload["choice_id"],
            "execution_id": request_payload["execution_id"],
            "node_id": request_payload["node_id"],
            "question": prepared["question"],
            "options": request_payload["options"],
            "question_text": prepared["text"],
            "skill_package_draft": {**prepared["draft"], "choice_id": request_payload["choice_id"]},
        },
    )
    return {"reply": prepared["text"], "choice": request_payload}


_REWRITTEN_NOTICE = "这些脚本是按该仓库的实现用 Python 重写的，不是上游原文。"


def _missing_module_names(files: list[dict[str, str]]) -> list[str]:
    scripts = [item for item in files if _is_user_script(str(item.get("path") or ""))]
    missing: list[str] = []
    for item in scripts:
        try:
            tree = ast.parse(str(item.get("content") or ""))
        except SyntaxError:
            continue
        for name in _undeclared_imports(tree, files, scripts):
            if name not in missing:
                missing.append(name)
    return missing


def _unresolved_text(names: list[str]) -> str:
    shown = "、".join(names)
    return f"这个入口引用了仓库里没有的模块：{shown}。这些模块没有源码可以带上，也不是可以安装的依赖，所以不能生成可运行的技能包。"


def _strip_generated_frontmatter(markdown: str) -> str:
    text = str(markdown or "")
    if not text.startswith("---"):
        return text
    end = text.find("\n---", 3)
    if end < 0:
        return text
    return text[end + 4 :].lstrip("\n")


def _resolve_missing_modules(files: list[dict[str, str]], skill) -> tuple[list[dict[str, str]], str, str]:
    """仓库里没有、也不能安装的导入，改写成能运行的 Python。失败时返回给用户的说明。"""
    missing = _missing_module_names(files)
    if not missing:
        return files, "", ""
    rewritten = _rewrite_unresolved_scripts(files, missing, skill)
    if not rewritten:
        logger.info(
            "event=conversation_skill_package_unresolved_rewrite skill_id=%s accepted=0 module_count=%s",
            getattr(skill, "id", "-"),
            len(missing),
        )
        return files, _unresolved_text(missing), ""
    rewritten = _ensure_import_requirements(rewritten)
    still = _missing_module_names(rewritten)
    usable, _aligned = _align_executable_scripts(rewritten, "# 检查\n")
    if still or usable:
        logger.info(
            "event=conversation_skill_package_unresolved_rewrite skill_id=%s accepted=0 module_count=%s",
            getattr(skill, "id", "-"),
            len(still or missing),
        )
        return files, _unresolved_text(still or missing), ""
    logger.info(
        "event=conversation_skill_package_unresolved_rewrite skill_id=%s accepted=1 module_count=%s",
        getattr(skill, "id", "-"),
        len(missing),
    )
    return rewritten, "", _REWRITTEN_NOTICE


def _rewrite_unresolved_scripts(files: list[dict[str, str]], missing: list[str], skill) -> list[dict[str, str]] | None:
    model_id = getattr(skill, "llm_model_id", None)
    if not model_id:
        return None
    try:
        model = LLMModel.objects.select_related("vendor").get(id=model_id, enabled=True)
    except LLMModel.DoesNotExist:
        return None
    vendor = model.vendor.vendor_type if model.vendor_id else ""
    scripts = [item for item in files if _is_user_script(str(item.get("path") or ""))]
    source = "\n\n".join(f"```{item['path']}\n{str(item.get('content') or '').rstrip()}\n```" for item in scripts)
    prompt = (
        "下面的 Python 入口引用了这些模块，仓库里没有它们的源码，也不能当成 pip 包安装：" + "、".join(missing) + "。请改写成服务器上能直接运行的 Python，保持原来的命令行参数和计算结果。"
        "只使用标准库，以及脚本里已经出现、并且是真实 pip 项目的第三方库。"
        "不要保留这些缺失模块的 import，也不要把它们写进 requirements。"
        "每个文件用一个 markdown 代码块，语言行写上原来的 scripts/路径。"
        "如果需要依赖，再给一个 requirements.txt 代码块，只写 pip 包名。不要解释。\n\n" + source
    )
    request = BasicLLMRequest(
        openai_api_base=model.openai_api_base,
        openai_api_key=model.openai_api_key,
        model=model.model_name,
        protocol_type=model.protocol_type,
        vendor_type=vendor,
        skip_ssl_verify=vendor_skips_ssl_verify(model),
        max_output_tokens=0,
        temperature=resolve_gateway_temperature(model.model_name, 0, vendor),
    )
    try:
        client = LLMClientFactory.create_client(request, disable_stream=True, isolated=True, timeout=120, max_retries=0)
        response = client.invoke([HumanMessage(content=prompt)])
    except Exception as exc:
        logger.exception(
            "event=conversation_skill_package_unresolved_rewrite accepted=0 failed_stage=rewrite error_type=%s",
            type(exc).__name__,
        )
        return None
    content = getattr(response, "content", "")
    if isinstance(content, list):
        content = "".join(block if isinstance(block, str) else str(block.get("text") or "") for block in content if isinstance(block, (str, dict)))
    parsed = _fenced_files(str(content or ""))
    if not parsed:
        return None
    return _replace_user_scripts(files, parsed)


def _replace_user_scripts(files: list[dict[str, str]], parsed: list[tuple[str, str]]) -> list[dict[str, str]] | None:
    scripts = [item for item in files if _is_user_script(str(item.get("path") or ""))]
    py_files = [(path, content) for path, content in parsed if str(path).endswith(".py")]
    requirements = [(path, content) for path, content in parsed if path == "requirements.txt"]
    if not py_files:
        return None
    if len(scripts) == 1 and len(py_files) == 1:
        py_files = [(str(scripts[0]["path"]), py_files[0][1])]
    kept = [item for item in files if not _is_user_script(str(item.get("path") or "")) and str(item.get("path") or "") != "requirements.txt"]
    if requirements:
        for path, content in requirements:
            kept.append({"path": path, "content": content if str(content).endswith("\n") else str(content) + "\n"})
    else:
        kept.extend(item for item in files if str(item.get("path") or "") == "requirements.txt")
    for path, content in py_files:
        rel = str(path).replace("\\", "/").strip().lstrip("/")
        if not rel.startswith("scripts/"):
            rel = f"scripts/{PurePosixPath(rel).name}"
        kept.append({"path": rel, "content": content if str(content).endswith("\n") else str(content) + "\n"})
    return kept


def _ready_draft(loaded: dict[str, Any], *, skill, authoring, team_ids: list[int]) -> dict[str, Any]:
    fields = _draft_fields(loaded.get("name"), loaded.get("description"), loaded.get("triggers"), loaded.get("skill_markdown"))
    normalized_files, file_error = _normalize_files(loaded.get("files"))
    if file_error:
        return _rejected("bad_file", skill.id, file_error)
    normalized_files = _ensure_import_requirements(normalized_files)
    if not loaded.get("preserve_sources"):
        resolved, failure, notice = _resolve_missing_modules(normalized_files, skill)
        if failure:
            return _rejected("unusable", skill.id, failure)
        if notice:
            normalized_files = resolved
            loaded["files"] = normalized_files
            loaded["notice"] = notice
            loaded["skill_markdown"] = _strip_generated_frontmatter(str(loaded.get("skill_markdown") or fields["skill_markdown"]))
            _declare_parameters(loaded)
            fields["skill_markdown"] = str(loaded.get("skill_markdown") or "")
    usable_error, aligned_markdown = _align_executable_scripts(normalized_files, fields["skill_markdown"])
    if usable_error:
        return _rejected("unusable", skill.id, usable_error)
    if not loaded.get("preserve_sources"):
        fields["skill_markdown"] = aligned_markdown
    if not all(fields[key] for key, _label in _FIELD_LABELS):
        return _rejected("empty", skill.id, "里面没有可用代码。")
    copy_bytes = len(fields["skill_markdown"].encode("utf-8")) + sum(len(item["content"].encode("utf-8")) for item in normalized_files)
    if copy_bytes > _MAX_COPY_BYTES:
        return _rejected("too_large", skill.id, f"源码、正文和引用合计 {copy_bytes} 字节，超过 20 MB 上限。请改用子目录或单个入口。")
    fields["files"] = normalized_files
    duplicate = _same_name_exists(name=fields["name"], domain=_actor_domain(authoring), team_ids=team_ids)
    prompt = _confirm_prompt(
        fields["name"],
        notice=str(loaded.get("notice") or ""),
        duplicate=duplicate,
        source_url=str(loaded.get("source_url") or ""),
        files=normalized_files,
    )
    return {
        "ok": True,
        "text": prompt,
        "question": _CARD_TITLE,
        "description": prompt,
        "options": [CONFIRM_OPTION, ABANDON_OPTION],
        "draft": {
            "skill_id": skill.id,
            "name": fields["name"],
            "description": fields["description"],
            "triggers": fields["triggers"],
            "skill_markdown": fields["skill_markdown"],
            "files": fields["files"],
            "source_type": SOURCE_GITHUB,
            "source_url": str(loaded.get("source_url") or ""),
            "confirm_option": CONFIRM_OPTION,
        },
    }


def _draft_source_type(draft: dict[str, Any]) -> str:
    source_type = str(draft.get("source_type") or SOURCE_CONVERSATION)
    if source_type not in {SOURCE_CONVERSATION, SOURCE_GITHUB}:
        return SOURCE_CONVERSATION
    return source_type


def _draft_source_url(draft: dict[str, Any]) -> str:
    if _draft_source_type(draft) != SOURCE_GITHUB:
        return ""
    return str(draft.get("source_url") or "")


def _rejected(reason: str, skill_id, text: str) -> dict[str, Any]:
    logger.info(_REJECTED_LOG, reason, skill_id or "-")
    return {"ok": False, "code": reason, "text": text}


def _draft_fields(name, description, triggers, skill_markdown) -> dict[str, Any]:
    return {
        "name": " ".join(str(name or "").split()),
        "description": str(description or "").strip(),
        "triggers": _normalize_triggers(triggers),
        "skill_markdown": str(skill_markdown or "").strip(),
    }


_FOREIGN_MODULES = frozenset({"jpype", "jnius", "jep", "py4j", "jaydebeapi"})
_OS_PROCESS_FUNCS = frozenset({"system", "popen"})
_SUBPROCESS_FUNCS = frozenset({"run", "call", "popen", "getoutput", "getstatusoutput"})
_PIP_ALIASES = {
    "mysql": frozenset({"mysql-connector-python"}),
    "mysqldb": frozenset({"mysqlclient"}),
    "pil": frozenset({"pillow"}),
    "cv2": frozenset({"opencv-python", "opencv-python-headless"}),
    "yaml": frozenset({"pyyaml"}),
    "sklearn": frozenset({"scikit-learn"}),
    "bs4": frozenset({"beautifulsoup4"}),
    "attr": frozenset({"attrs"}),
    "dotenv": frozenset({"python-dotenv"}),
    "crypto": frozenset({"pycryptodome", "pycrypto"}),
    "openssl": frozenset({"pyopenssl"}),
    "dateutil": frozenset({"python-dateutil"}),
    "serial": frozenset({"pyserial"}),
    "magic": frozenset({"python-magic"}),
}
_SCRIPT_REF_RE = re.compile(r"scripts/[\w./-]+\.py")


def _ensure_import_requirements(files: list[dict[str, str]]) -> list[dict[str, str]]:
    """脚本里已经能对应到 pip 项目的导入，补进 requirements.txt。猜出来的本地模块名不写进去。"""
    sources = [(str(item.get("path") or ""), str(item.get("content") or "")) for item in files if _is_user_script(str(item.get("path") or ""))]
    known, _guessed = script_dependencies(sources)
    if not known:
        return files
    covered = _requirement_names_from_files(files)
    missing = [name for name in known if not _known_requirement_present(name, covered)]
    if not missing:
        return files
    updated = [dict(item) for item in files]
    for item in updated:
        if item.get("path") != "requirements.txt":
            continue
        text = str(item.get("content") or "").rstrip()
        item["content"] = (text + "\n" if text else "") + "\n".join(missing) + "\n"
        return updated
    return [*updated, {"path": "requirements.txt", "content": "\n".join(missing) + "\n"}]


def _known_requirement_present(distribution: str, covered: set[str]) -> bool:
    token = distribution.lower().replace("_", "-")
    if token in covered:
        return True
    for module, options in _PIP_ALIASES.items():
        if token in options and (module in covered or bool(options & covered)):
            return True
    return False


def _has_script(files: list[dict[str, str]]) -> bool:
    return any(_is_user_script(str(item.get("path") or "")) for item in files)


def _is_user_script(path: str) -> bool:
    rel = str(path or "").replace("\\", "/")
    return rel.startswith("scripts/") and rel.endswith(".py") and PurePosixPath(rel).name != "bklite_entry.py"


def _align_executable_scripts(files: list[dict[str, str]], skill_markdown: str) -> tuple[str, str]:
    """脚本必须能在服务器的 Python 里运行。返回拒绝说明，以及补上真实路径后的正文。"""
    scripts = [item for item in files if _is_user_script(str(item.get("path") or ""))]
    if not scripts:
        return "", skill_markdown
    problems: list[str] = []
    for item in scripts:
        source = str(item.get("content") or "")
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            problems.append(f"{item['path']} 无法解析：{exc.msg}（第 {exc.lineno or 1} 行）。请提交完整文件。")
            continue
        foreign = _foreign_runtime(tree)
        if foreign:
            names = "、".join(sorted(foreign))
            problems.append(f"{item['path']} 依赖本机运行时（{names}）。技能包在服务器上只运行 Python，依赖用 pip 安装。请改成不需要这些运行时的 Python。")
        missing = _undeclared_imports(tree, files, scripts)
        if missing:
            names = "、".join(missing)
            problems.append(f"{item['path']} 使用了没有写进 requirements.txt 的库：{names}。请写上对应的 pip 包名，不要只写注释。")
    actual = [str(item["path"]) for item in scripts]
    mentioned = _mentioned_scripts(skill_markdown)
    absent = [path for path in mentioned if path not in actual]
    if absent:
        problems.append("正文里的脚本不存在：" + "、".join(absent) + "。已提交的脚本是：" + "、".join(actual) + "。")
    if problems:
        return "脚本还不能在服务器上运行。\n" + "\n".join(problems) + "\n请改完后再次调用 prepare_conversation_skill_package。", skill_markdown
    if not mentioned:
        skill_markdown = skill_markdown.rstrip() + "\n\n命令：\n" + "\n".join(f"- {path}" for path in actual) + "\n"
    return "", skill_markdown


def _mentioned_scripts(skill_markdown: str) -> list[str]:
    found: list[str] = []
    for path in _SCRIPT_REF_RE.findall(str(skill_markdown or "")):
        if PurePosixPath(path).name == "bklite_entry.py" or path in found:
            continue
        found.append(path)
    return found


def _foreign_runtime(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for module in _imported_roots(tree):
        if module.lower() in _FOREIGN_MODULES:
            found.add(module.lower())
    found.update(_blocked_process_calls(tree))
    return found


def _os_process_blocked(name: str) -> bool:
    lowered = name.lower()
    return lowered in _OS_PROCESS_FUNCS or lowered.startswith("exec")


def _subprocess_blocked(name: str) -> bool:
    lowered = name.lower()
    return lowered in _SUBPROCESS_FUNCS or lowered.startswith("check_")


def _blocked_process_calls(tree: ast.AST) -> set[str]:
    """os.system / os.popen / os.exec* 和 subprocess 的进程调用一律不可用，不看被调程序名。"""
    os_aliases = {"os"}
    subprocess_aliases = {"subprocess"}
    direct: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                local = alias.asname or root
                if root == "os":
                    os_aliases.add(local)
                elif root == "subprocess":
                    subprocess_aliases.add(local)
        elif isinstance(node, ast.ImportFrom) and node.module in {"os", "subprocess"}:
            for alias in node.names:
                local = alias.asname or alias.name
                if node.module == "os" and _os_process_blocked(alias.name):
                    direct[local] = f"os.{alias.name}"
                elif node.module == "subprocess" and _subprocess_blocked(alias.name):
                    direct[local] = f"subprocess.{alias.name}"
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in direct:
            found.add(direct[func.id])
            continue
        if not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Name):
            continue
        base = func.value.id
        attr = func.attr
        if base in os_aliases and _os_process_blocked(attr):
            found.add(f"os.{attr}")
        elif base in subprocess_aliases and _subprocess_blocked(attr):
            label = "subprocess.Popen" if attr.lower() == "popen" else f"subprocess.{attr}"
            found.add(label)
    return found


def _undeclared_imports(tree: ast.AST, files: list[dict[str, str]], scripts: list[dict[str, str]]) -> list[str]:
    local = {PurePosixPath(str(item["path"])).stem for item in scripts}
    requirements = _requirement_names_from_files(files)
    missing: list[str] = []
    for module in _imported_roots(tree):
        if module in local or module in sys.stdlib_module_names or module.lower() in _FOREIGN_MODULES:
            continue
        if _requirement_covers(module, requirements):
            continue
        if module not in missing:
            missing.append(module)
    return missing


def _imported_roots(tree: ast.AST) -> list[str]:
    roots: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.extend(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.append(node.module.split(".", 1)[0])
    return roots


def _requirement_names_from_files(files: list[dict[str, str]]) -> set[str]:
    names: set[str] = set()
    for item in files:
        path = str(item.get("path") or "")
        content = str(item.get("content") or "")
        if path == "requirements.txt":
            names.update(_requirement_names(content))
        elif path == "pyproject.toml":
            names.update(_pyproject_dependency_names(content))
    return names


def _requirement_names(text: str) -> set[str]:
    names: set[str] = set()
    for raw in str(text or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        token = re.split(r"[<>=!~;\[]", line, maxsplit=1)[0].strip().lower().replace("_", "-")
        if token:
            names.add(token)
    return names


def _pyproject_dependency_names(text: str) -> set[str]:
    names: set[str] = set()
    collecting = False
    for line in str(text or "").splitlines():
        if "dependencies" in line and "=" in line:
            collecting = True
        if not collecting:
            continue
        for match in re.finditer(r"""["']([A-Za-z0-9_.-]+)""", line):
            names.add(match.group(1).lower().replace("_", "-"))
        if "]" in line:
            collecting = False
    return names


def _requirement_covers(module: str, requirements: set[str]) -> bool:
    name = module.lower().replace("_", "-")
    options = {name} | set(_PIP_ALIASES.get(name, ()))
    return bool(options & requirements)


def _looks_like_python_source(text: str) -> bool:
    kept = []
    started = False
    for line in str(text or "").splitlines():
        stripped = line.strip()
        if not started and (not stripped or stripped.startswith("#")):
            continue
        started = True
        kept.append(line)
    sample = "\n".join(kept).strip()
    if not sample.startswith(("import ", "from ", "def ", "class ", "#!", '"""', "'''")):
        return False
    return any(token in sample for token in ("def ", "class ", "import "))


def _fence_path(info: str) -> str:
    match = _FENCE_PATH_RE.search(str(info or ""))
    if match:
        return match.group(1)
    lang = str(info or "").strip().split()
    kind = lang[0].lower() if lang else ""
    if kind in {"requirements", "req"}:
        return "requirements.txt"
    return ""


def _fenced_files(text: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    unpathed: list[str] = []
    for info, body in _FENCE_RE.findall(str(text or "")):
        content = str(body or "").strip("\n")
        if not content.strip():
            continue
        path = _fence_path(info)
        lang = str(info or "").strip().split()
        kind = lang[0].lower() if lang else ""
        if path:
            found.append((path, content))
        elif kind in {"python", "py"} or (not kind and _looks_like_python_source(content)):
            unpathed.append(content)
    if len(unpathed) == 1:
        found.append(("scripts/main.py", unpathed[0]))
    else:
        found.extend((f"scripts/part_{index}.py", content) for index, content in enumerate(unpathed, start=1))
    return found


def _script_files_from_text(text: str) -> list[tuple[str, str]]:
    fenced = _fenced_files(text)
    if fenced:
        return fenced
    if _looks_like_python_source(text):
        return [("scripts/main.py", str(text).strip("\n"))]
    return []


def _markdown_outside_fences(text: str) -> str:
    return _FENCE_RE.sub("", str(text or "")).strip()


def _merge_submitted_files(files, python_script: str, requirements: str, skill_markdown: str, description: str) -> list:
    items = list(files or [])
    seen: set[str] = set()
    for item in items:
        path = item.get("path") if isinstance(item, dict) else getattr(item, "path", "")
        rel = str(path or "").replace("\\", "/").strip().lstrip("/")
        if rel:
            seen.add(rel)

    def add(path: str, content: str) -> None:
        rel = str(path or "").replace("\\", "/").strip().lstrip("/")
        body = str(content or "").strip("\n")
        if not rel or not body.strip() or rel in seen:
            return
        seen.add(rel)
        items.append({"path": rel, "content": body + "\n"})

    for path, content in _script_files_from_text(python_script):
        add(path, content)
    if str(requirements or "").strip():
        add("requirements.txt", requirements)
    for path, content in _fenced_files(skill_markdown):
        add(path, content)
    for path, content in _fenced_files(description):
        add(path, content)
    return items


def _is_script_path(rel: str, parts: tuple[str, ...]) -> bool:
    return len(parts) >= 2 and parts[0] == "scripts" and rel.endswith(".py") and not any(part.startswith(".") for part in parts)


def _normalize_files(raw) -> tuple[list[dict[str, str]], str]:
    """只保留 scripts、references 和 requirements.txt。路径非法时返回说明。"""
    if raw is None:
        raw = []
    if not isinstance(raw, (list, tuple)):
        return [], "文件列表格式不对。"
    files: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, dict):
            path = item.get("path")
            content = item.get("content")
        else:
            path = getattr(item, "path", None)
            content = getattr(item, "content", None)
        rel = str(path or "").replace("\\", "/").strip().lstrip("/")
        parts = PurePosixPath(rel).parts
        if not rel or rel != PurePosixPath(rel).as_posix() or any(part in {"", ".", ".."} for part in parts):
            return [], "文件路径不允许。"
        name = parts[-1]
        if name == ".env" or name.startswith(".env."):
            return [], "密钥文件不写入技能包。"
        allowed = rel in {"requirements.txt", "pyproject.toml"} or _is_script_path(rel, parts) or (rel.startswith("references/") and len(parts) >= 2)
        if not allowed:
            return [], "文件只能放在 scripts、references 或 requirements.txt。"
        if rel in seen:
            return [], "文件路径重复。"
        seen.add(rel)
        files.append({"path": rel, "content": str(content or "")})
    return files, ""


_ENTRY_SCRIPT = """\
import os
import sys
from pathlib import Path

_PACKAGE = Path(__file__).resolve().parent.parent
_deps = os.environ.get("BKLITE_SKILL_DEPS", "").strip()
_DEPS = Path(_deps) if _deps else _PACKAGE.parent / "deps"
_server = os.environ.get("BKLITE_SERVER_ROOT", "").strip()
if _server:
    sys.path.insert(0, _server)

from apps.opspilot.services.skill_package.skill_deps import run_skill_entry

raise SystemExit(run_skill_entry(deps_dir=_DEPS, package_root=_PACKAGE, argv=sys.argv[1:]))
"""


def _entry_script() -> str:
    """运行时再解析依赖目录和服务器导入，不把宿主绝对路径写进技能包。"""
    return _ENTRY_SCRIPT


def _package_storage(package_id: str, team_ids: list[int]) -> Path:
    return DEFAULT_SKILL_PACKAGE_ROOT / str(team_ids[0]) / package_id / PACKAGE_VERSION


def _write_package_directory(*, package_id: str, team_ids: list[int], skill_markdown: str, files: list[dict[str, str]]) -> Path:
    storage = _package_storage(package_id, team_ids)
    extracted = storage / "extracted"
    if storage.exists():
        shutil.rmtree(storage)
    extracted.mkdir(parents=True)
    (extracted / "SKILL.md").write_text(skill_markdown, encoding="utf-8")
    if any(item["path"] in {"requirements.txt", "pyproject.toml"} for item in files):
        files = [*files, {"path": "scripts/bklite_entry.py", "content": _entry_script()}]
    root = extracted.resolve()
    for item in files:
        target = (extracted / item["path"]).resolve()
        if root not in target.parents:
            raise ValueError("文件路径超出技能包目录。")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item["content"], encoding="utf-8")
    return storage


def _remove_package_directory(package_id: str, team_ids: list[int]) -> None:
    storage = _package_storage(package_id, team_ids)
    if storage.exists():
        shutil.rmtree(storage)


def _normalize_triggers(raw) -> list[str]:
    if isinstance(raw, str):
        parts = re.split(r"[,，、\n]", raw)
    elif isinstance(raw, (list, tuple)):
        parts = []
        for item in raw:
            if isinstance(item, str):
                parts.extend(re.split(r"[,，、\n]", item))
            elif item is not None:
                parts.append(str(item))
    else:
        return []
    seen: list[str] = []
    for part in parts:
        text = str(part or "").strip()
        if text and text not in seen:
            seen.append(text)
    return seen


def _same_name_exists(*, name: str, domain: str, team_ids: list[int]) -> bool:
    wanted = set(team_ids)
    rows = SkillPackage.objects.filter(name=name, domain=domain).only("team")
    for row in rows:
        if wanted & set(saved_management_team_ids(row.team)):
            return True
    return False


def _authoring(graph_request) -> dict[str, Any]:
    extra = getattr(graph_request, "extra_config", None) or {}
    if not isinstance(extra, dict):
        return {}
    raw = extra.get(AUTHORING_EXTRA_KEY)
    return raw if isinstance(raw, dict) else {}


def _skill_id(graph_request):
    extra = getattr(graph_request, "extra_config", None) or {}
    if not isinstance(extra, dict):
        return None
    try:
        value = int(extra.get("skill_id"))
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _user_message(graph_request) -> str:
    return str(getattr(graph_request, "user_message", "") or getattr(graph_request, "graph_user_message", "") or "")


def _history(graph_request):
    history = getattr(graph_request, "chat_history", None)
    return history if isinstance(history, (list, tuple)) else []


def _config_with_conversation_key(graph_request, config) -> dict[str, Any]:
    merged = dict(config) if isinstance(config, dict) else {}
    configurable = dict(merged.get("configurable") or {})
    key = _conversation_key(graph_request, merged)
    if key:
        configurable["conversation_key"] = key
    if graph_request is not None and configurable.get("graph_request") is None:
        configurable["graph_request"] = graph_request
    merged["configurable"] = configurable
    return merged


def _conversation_key(graph_request, config) -> str:
    configurable = {}
    if isinstance(config, dict):
        raw = config.get("configurable")
        if isinstance(raw, dict):
            configurable = raw
    key = resolve_conversation_key_from_mapping(configurable)
    if key:
        return key
    extra = getattr(graph_request, "extra_config", None) or {}
    if not isinstance(extra, dict):
        extra = {}
    return resolve_conversation_key(
        conversation_key=extra.get("conversation_key"),
        bot_id=extra.get("bot_id"),
        session_id=extra.get("session_id"),
        thread_id=getattr(graph_request, "thread_id", None) or extra.get("thread_id"),
        skill_session_id=extra.get("skill_session_id"),
    )


def _actor_domain(authoring: dict[str, Any]) -> str:
    return str(authoring.get("domain") or "").strip() or "domain.com"


def _is_confirm_click(params: dict) -> bool:
    return bool(str(params.get("choice_id") or "").strip()) and str(params.get("choice_option") or "").strip() == CONFIRM_OPTION


def _param_skill_id(params: dict):
    try:
        return int(params.get("skill_id"))
    except (TypeError, ValueError):
        return "-"


def _role_and_text(message) -> tuple[str, str]:
    if isinstance(message, dict):
        role = str(message.get("event") or message.get("role") or message.get("type") or "")
        text = message.get("message", message.get("content", ""))
    else:
        role = str(getattr(message, "event", "") or getattr(message, "type", "") or getattr(message, "role", "") or "")
        text = getattr(message, "message", None)
        if text is None:
            text = getattr(message, "content", "") or ""
    if not isinstance(text, str):
        text = ""
    return role.casefold(), text
