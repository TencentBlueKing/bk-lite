import json
import re
from pathlib import Path
from typing import Any, Iterable

import yaml

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.services.skill_package.materialize_cache import cached_materialize_dir, store_materialized_dir
from apps.opspilot.utils.db_cleanup import run_with_db_cleanup

# SKILL.md frontmatter 提取正则(与 importer._split_frontmatter 保持一致)
_SKILL_MD_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", re.DOTALL)
# 策略字段:由 SKILL.md frontmatter / skill.yaml 决定,覆盖 DB manifest
_STRATEGY_FIELDS = ("capabilities", "reports", "workflows", "variables")
_DOMAIN_MATCH_ALIASES = (
    (
        ("kubernetes", "k8s"),
        ("kubernetes", "k8s", "集群", "工作负载", "pod", "pods", "deployment", "namespace", "命名空间"),
    ),
)


def normalize_skill_packages(raw_packages: Any) -> list[dict[str, Any]]:
    if not raw_packages:
        return []
    if isinstance(raw_packages, str):
        try:
            raw_packages = json.loads(raw_packages)
        except json.JSONDecodeError:
            return []
    if not isinstance(raw_packages, list):
        return []
    return [item for item in raw_packages if isinstance(item, dict)]


def package_is_builtin(package: dict[str, Any]) -> bool:
    """平台自带的技能包。用户从对话或 GitHub 生成的包不是内置。"""
    if package.get("is_build_in") is True:
        return True
    return str(package.get("package_id") or "").strip().casefold() == "ppt-master"


def select_skill_packages_for_message(
    skill_packages: Any,
    user_message: Any,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """外部技能包有命中时只返回外部的。外部都对不上，才返回内置命中。"""
    packages = normalize_skill_packages(skill_packages)
    if not packages:
        return []

    message = _message_to_text(user_message).casefold()
    external: list[tuple[int, int, dict[str, Any]]] = []
    builtin: list[tuple[int, int, dict[str, Any]]] = []
    for index, package in enumerate(packages):
        score = _match_score(package, message)
        if score <= 0:
            continue
        bucket = builtin if package_is_builtin(package) else external
        bucket.append((score, -index, package))

    chosen = external or builtin
    chosen.sort(reverse=True)
    return [package for _, _, package in chosen[:limit]]


def prefer_external_skill_packages(skill_packages: Any, user_message: Any) -> list[dict[str, Any]]:
    """本轮实际装载的技能包。

    外部对得上就只用外部。外部对不上、内置对得上，才用内置。
    两边都对不上时，仍先给外部技能包，不把内置技能包塞进这一轮。
    """
    packages = normalize_skill_packages(skill_packages)
    if not packages:
        return []
    selected = select_skill_packages_for_message(packages, user_message)
    if selected:
        return selected
    external = [package for package in packages if not package_is_builtin(package)]
    if external:
        return external
    return packages


def _packages_listed_for_turn(
    enabled: list[dict[str, Any]],
    matched: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """目录和本轮选择一致。外部对得上时不把内置技能包列出来。"""
    has_external = any(not package_is_builtin(package) for package in enabled)
    builtin_chosen = any(package_is_builtin(package) for package in matched)
    external_chosen = any(not package_is_builtin(package) for package in matched)
    if external_chosen or (has_external and not builtin_chosen):
        return [package for package in enabled if not package_is_builtin(package)]
    if builtin_chosen:
        return [package for package in enabled if package_is_builtin(package)]
    return enabled


def append_matching_skill_packages_to_prompt(
    base_prompt: str,
    skill_packages: Any,
    user_message: Any,
    available_tool_names: Iterable[str] | None = None,
) -> str:
    prompt, _ = build_skill_package_prompt(
        base_prompt=base_prompt,
        skill_packages=skill_packages,
        user_message=user_message,
        available_tool_names=available_tool_names,
    )
    return prompt


def build_skill_package_prompt(
    base_prompt: str,
    skill_packages: Any,
    user_message: Any,
    available_tool_names: Iterable[str] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """把已启用技能包以渐进披露目录写入 system prompt。

    只注入名称 / 短说明 / 触发词 / 依赖工具，**不**塞入完整 ``skill_markdown``。
    完整正文由 DeepAgent ``SkillsMiddleware`` 物化为 ``SKILL.md``，模型按需
    ``read_file`` 读取，避免寒暄类问题也烧掉整包 token。
    """
    # 列出所有已启用的技能包(不靠 keyword 匹配筛,避免"今天天气"也强塞正文)。
    # LLM 看到目录后按用户问题挑相关的 1+ 个用,而不是"显示的都用上"。
    enabled = normalize_skill_packages(skill_packages)
    if not enabled:
        return base_prompt or "", []

    available = {str(item) for item in (available_tool_names or [])}
    blocks = ["\n\n---\n\n## 已启用的技能包\n"]
    matched = select_skill_packages_for_message(enabled, user_message)
    matched_ids = {_package_match_key(package) for package in matched}
    matched_packages: list[dict[str, Any]] = []
    for package in _packages_listed_for_turn(enabled, matched):
        package_name = _package_display_name(package)
        missing_tools = _missing_required_tools(package, available)
        if _package_match_key(package) in matched_ids:
            matched_packages.append(_package_summary(package, missing_tools))
        missing_notice = f"\n- 缺少依赖工具：{'、'.join(missing_tools)}" if missing_tools else ""
        missing_params = _as_list(package.get("missing_params"))
        if missing_params:
            missing_notice += f"\n- 缺少必填变量：{'、'.join(missing_params)}，本包不可用"
        description = _compact_package_description(package)
        blocks.append(
            "\n".join(
                [
                    f"### {package_name}",
                    f"- 说明：{description}",
                    f"- 目录：/skills/{_skill_dir_name(package)}/SKILL.md",
                    f"- 触发词：{_join_list(package.get('triggers')) or '无'}",
                    f"- 依赖工具：{_join_list(package.get('required_tools')) or '无'}{missing_notice}",
                ]
            )
        )
    blocks.append(
        "\n使用规则：以上是技能包**目录**(仅名称、短说明和目录)。完整步骤在该条目的「目录」文件中。"
        "用 `read_file` 工具读取那个路径，建议 `limit=1000`。目录名是技能包 id，不是显示名称。"
        "不要把 `read_file` 调用写进正文，也不要改用显示名称拼路径。"
        "**不要假设本列表已包含全文**。"
        "以下技能包**已启用**(可被调用),但**仅当用户问题与某个技能包的能力边界相关时才采用**;"
        "用户明说「使用xx」时,直接调用对应那个,其他技能包忽略;用户没明说时,根据问题"
        "**挑 1 个或几个最相关的用**,不要「列出来的全用上」。"
        "有外部技能包对得上当前问题时，只用外部技能包。"
        "没有外部技能包对得上时，才使用内置技能包。"
        "如采用技能包方法,必须在思考区或最终答复开头写明 `已采用技能包:<技能包名称>`。"
        "技能包不是工具调用,不要把技能包写成已调用工具;技能包提供任务方法和输出约束,"
        "事实数据必须来自工具或上下文。"
        "\n运行规则：当用户要求你实际获取、访问、转换、读取、生成或处理外部内容时，"
        "不要只输出安装步骤或示例代码；必须优先调用当前可用工具完成任务。"
        "技能包若声明了 reports.source_tool，用该业务工具取数；不要用 `execute` 去探 "
        "`~/.kube` 代替已声明的业务工具。其他无业务工具覆盖的技能脚本，仍可用沙箱 "
        "`execute`/`read_file`/`write_file`。"
        "脚本写出 gif、png、jpg、jpeg、webp、svg 或 zip，并且用户要拿到这个文件时，"
        "调用 `generate_attachment_file`，`sandbox_path` 指向该文件，`content` 留空，`file_type` 与扩展名一致。"
        "只把文件复制到沙箱里的 attachments 不会出现下载。"
        "只有工具不可用或执行失败时，才说明失败原因并给出人工执行步骤。"
    )
    return (base_prompt or "") + "\n".join(blocks), matched_packages


_COMPACT_DESCRIPTION_LIMIT = 240


def _skill_dir_name(package: dict[str, Any]) -> str:
    # materializer 顶层会导入 ppt_master_runtime，再回到本模块，不能在这里顶层导入。
    from apps.opspilot.services.skill_package.materializer import skill_dir_name

    return skill_dir_name(package)


def _compact_package_description(package: dict[str, Any]) -> str:
    """目录用短说明；过长描述截断，避免变相塞入正文。"""
    text = " ".join(str(package.get("description") or "无").split()).strip() or "无"
    if len(text) <= _COMPACT_DESCRIPTION_LIMIT:
        return text
    return text[: _COMPACT_DESCRIPTION_LIMIT - 1].rstrip() + "…"


def build_skill_package_strategy(matched_skill_packages: Any) -> dict[str, Any]:
    matched = normalize_skill_packages(matched_skill_packages)
    capabilities = []
    seen = set()
    reports: dict[str, Any] = {}
    workflows: dict[str, Any] = {}
    for package in matched:
        for capability in _as_list(package.get("capabilities")):
            if capability in seen:
                continue
            seen.add(capability)
            capabilities.append(capability)
        reports.update(_as_dict(package.get("reports")))
        workflows.update(_as_dict(package.get("workflows")))
    return {
        "skill_package_capabilities": capabilities,
        "skill_package_reports": reports,
        "skill_package_workflows": workflows,
    }


def hydrate_skill_packages(skill_packages: Any) -> list[dict[str, Any]]:
    packages = normalize_skill_packages(skill_packages)
    ids = [item.get("id") for item in packages if item.get("id")]
    if not ids:
        return packages

    try:
        from apps.opspilot.models import SkillPackage
    except Exception:
        return packages

    try:
        # 同步 ORM 查询,调用方须在 sync 上下文(用 ThreadPoolExecutor 包一层)。
        # 该线程可能是 asyncio/LangGraph 旁路线程，必须在本线程清理连接。
        def _load_packages():
            return list(SkillPackage.objects.filter(id__in=ids, is_enabled=True))

        stored_list = run_with_db_cleanup(_load_packages)
        # key 统一转 str:LangGraph configurable 跨节点序列化会把 int id 转 str,
        # 后续 stored_packages.get(item.get("id")) 也用 str 查,保持一致。
        stored_packages = {str(item.id): item for item in stored_list}
    except Exception as e:
        logger.debug("技能包查询失败: %r", e)
        return packages
    hydrated: list[dict[str, Any]] = []
    for item in packages:
        # 兼容 str/int id(参见上面 stored_packages 的 key 处理)。
        item_id = item.get("id")
        stored = stored_packages.get(item_id) or stored_packages.get(str(item_id) if item_id is not None else None)
        if not stored:
            hydrated.append(item)
            continue
        manifest = _manifest_with_storage_overlay(stored)
        snapshot = dict(item)
        snapshot.update(
            {
                "id": stored.id,
                "package_id": stored.package_id,
                "name": stored.name,
                "version": stored.version,
                "description": stored.description,
                "category": stored.category,
                "required_tools": stored.required_tools,
                "triggers": stored.triggers,
                "capabilities": manifest.get("capabilities", []),
                "reports": manifest.get("reports", {}),
                "workflows": manifest.get("workflows", {}),
                "variables": manifest.get("variables", []),
                "skill_markdown": stored.skill_markdown,
                "source_type": stored.source_type,
                "is_build_in": bool(stored.is_build_in),
            }
        )
        # 注入物化所需的 extracted_root + asset_roots(流式路径)。
        # 真相源仍是磁盘上的 extracted_path;materalizer 用 Path.rglob 扫描读盘,
        # 不在 snapshot 里复制文件内容,避免 mb 级包占用内存。
        # 仅当 storage_path 非空时添加,空字符串保持后向兼容(走旧 dict 路径)。
        storage_path_text = str(getattr(stored, "storage_path", "") or "")
        if storage_path_text:
            disk_markdown = _skill_markdown_from_storage(storage_path_text)
            if disk_markdown:
                snapshot["skill_markdown"] = disk_markdown
            extracted_root = cached_materialize_dir(stored)
            if extracted_root is None:
                extracted_root = Path(storage_path_text) / "extracted"
                if extracted_root.is_dir():
                    store_materialized_dir(stored, extracted_root)
            snapshot["extracted_root"] = extracted_root
            asset_roots: dict[str, Path | None] = {}
            if extracted_root.is_dir():
                for child in extracted_root.iterdir():
                    if child.is_dir():
                        asset_roots[child.name] = child
            snapshot["asset_roots"] = asset_roots
        hydrated.append(snapshot)
    return hydrated


def _manifest_with_storage_overlay(stored_package) -> dict[str, Any]:
    """从 DB manifest 出发,叠加磁盘上 skill.yaml / SKILL.md frontmatter 的策略字段。

    优先级(由低到高): DB manifest → skill.yaml → SKILL.md frontmatter。

    设计原因:用户编辑磁盘上的 SKILL.md 后希望能立即热生效,而不用每次都重导 ZIP。
    - DB manifest 是导入时落盘的快照,可能落后于磁盘文件。
    - skill.yaml 与 SKILL.md frontmatter 同时存在时,SKILL.md frontmatter 优先
      (用户改 SKILL.md 比改 skill.yaml 频繁,且 SKILL.md 是 deepagent 沙箱的真相源)。
    - 磁盘文件不存在 / 不含某策略字段时,沿用 DB manifest 的值
      (后向兼容历史数据,避免删 skill.yaml 后能力丢失)。
    """
    manifest = dict(getattr(stored_package, "manifest", None) or {})
    storage_path = getattr(stored_package, "storage_path", "")
    if not storage_path:
        return manifest

    extracted_dir = Path(storage_path) / "extracted"
    if not extracted_dir.is_dir():
        return manifest

    # 1) skill.yaml 中间层(比 DB 新,但比 SKILL.md 旧)
    skill_yaml_path = extracted_dir / "skill.yaml"
    if skill_yaml_path.is_file():
        try:
            file_manifest = yaml.safe_load(skill_yaml_path.read_text(encoding="utf-8")) or {}
        except Exception:
            file_manifest = None
        if isinstance(file_manifest, dict):
            for key in _STRATEGY_FIELDS:
                if key in file_manifest:
                    manifest[key] = file_manifest[key]

    # 2) SKILL.md frontmatter 最高优先级(用户编辑磁盘文件 → 立即热生效)
    skill_md_path = extracted_dir / "SKILL.md"
    if skill_md_path.is_file():
        try:
            skill_md = skill_md_path.read_text(encoding="utf-8")
        except Exception:
            skill_md = ""
        if skill_md:
            match = _SKILL_MD_FRONTMATTER_RE.match(skill_md)
            if match:
                try:
                    frontmatter = yaml.safe_load(match.group(1)) or {}
                except Exception:
                    frontmatter = None
                if isinstance(frontmatter, dict):
                    for key in _STRATEGY_FIELDS:
                        if key in frontmatter:
                            manifest[key] = frontmatter[key]

    return manifest


def _skill_markdown_from_storage(storage_path: str) -> str:
    """读 extracted/SKILL.md 正文,供物化热生效;失败或空文件返回空串走 DB。"""
    skill_md_path = Path(storage_path) / "extracted" / "SKILL.md"
    if not skill_md_path.is_file():
        return ""
    try:
        skill_md = skill_md_path.read_text(encoding="utf-8")
    except OSError:
        return ""
    if not skill_md.strip():
        return ""
    match = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)(.*)$", skill_md, re.DOTALL)
    if match:
        return match.group(2).lstrip()
    return skill_md


_NAME_TOKEN_RE = re.compile(r"[a-z0-9]{4,}")
_GENERIC_NAME_TOKENS = frozenset(
    {
        "skill",
        "skills",
        "python",
        "master",
        "package",
        "file",
        "files",
        "tool",
        "tools",
        "data",
        "test",
        "main",
        "disk",
        "user",
        "host",
        "port",
        "time",
        "list",
        "info",
        "name",
        "code",
        "text",
        "path",
        "work",
        "open",
        "read",
        "http",
        "json",
        "yaml",
        "html",
        "help",
        "with",
        "from",
        "this",
        "that",
        "have",
        "been",
        "will",
        "your",
        "what",
        "when",
        "then",
        "than",
        "them",
        "they",
        "some",
        "only",
        "also",
        "into",
        "over",
        "such",
        "make",
        "like",
        "just",
        "know",
        "take",
        "come",
        "look",
        "want",
        "give",
        "used",
        "mode",
        "type",
        "size",
        "true",
        "none",
        "null",
        "args",
        "auto",
        "base",
        "body",
        "call",
        "case",
        "copy",
        "core",
        "date",
        "desc",
        "diff",
        "docs",
        "done",
        "each",
        "edit",
        "else",
        "exec",
        "exit",
        "fail",
        "find",
        "form",
        "full",
        "head",
        "item",
        "keep",
        "last",
        "line",
        "link",
        "load",
        "logs",
        "long",
        "mark",
        "meta",
        "next",
        "node",
        "note",
        "page",
        "part",
        "pass",
        "play",
        "plus",
        "post",
        "prev",
        "real",
        "role",
        "root",
        "rule",
        "runs",
        "save",
        "scan",
        "send",
        "show",
        "side",
        "spec",
        "step",
        "stop",
        "sync",
        "tags",
        "task",
        "team",
        "temp",
        "term",
        "view",
        "warn",
        "week",
        "year",
        "zone",
        "check",
        "error",
        "value",
        "state",
        "index",
        "query",
        "table",
        "admin",
        "event",
        "count",
        "start",
        "group",
        "local",
        "input",
        "extra",
        "other",
        "using",
        "first",
        "every",
        "while",
        "empty",
        "valid",
        "apply",
        "reset",
        "clear",
        "print",
        "build",
        "write",
    }
)


def _contains_term(message: str, term: str) -> bool:
    if not term:
        return False
    if re.search(r"[a-z0-9]", term):
        return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", message) is not None
    return term in message


def _whole_identity_token(token: str, package: dict[str, Any]) -> bool:
    fields = [package.get("name"), package.get("package_id"), package.get("id")]
    fields.extend(_as_list(package.get("triggers")))
    return any(token == str(field or "").strip().casefold() for field in fields)


def _match_score(package: dict[str, Any], message: str) -> int:
    if not message:
        return 0
    score = 0
    package_text = _package_search_text(package)
    searchable_fields = [
        package.get("name"),
        package.get("description"),
        package.get("category"),
        package.get("id"),
    ]
    for field in searchable_fields:
        text = str(field or "").casefold().strip()
        if _contains_term(message, text):
            score += 2
    for trigger in _as_list(package.get("triggers")):
        text = str(trigger).casefold().strip()
        if _contains_term(message, text):
            score += 5
    for package_aliases, message_aliases in _DOMAIN_MATCH_ALIASES:
        if any(alias in package_text for alias in package_aliases) and any(alias in message for alias in message_aliases):
            score += 4
    identity = " ".join(
        [
            str(package.get("name") or ""),
            str(package.get("package_id") or ""),
            " ".join(str(item) for item in _as_list(package.get("triggers"))),
        ]
    ).casefold()
    for token in set(_NAME_TOKEN_RE.findall(identity)):
        if token in _GENERIC_NAME_TOKENS:
            continue
        if len(token) < 5 and not _whole_identity_token(token, package):
            continue
        if not _contains_term(message, token):
            continue
        score += 3
        break
    return score


def _package_search_text(package: dict[str, Any]) -> str:
    parts = [
        package.get("name"),
        package.get("description"),
        package.get("category"),
        package.get("id"),
        package.get("package_id"),
        package.get("skill_markdown"),
        package.get("content"),
    ]
    parts.extend(_as_list(package.get("triggers")))
    parts.extend(_as_list(package.get("required_tools")))
    parts.extend(_as_list(package.get("capabilities")))
    return " ".join(str(part or "") for part in parts).casefold()


def _package_match_key(package: dict[str, Any]) -> str:
    return str(package.get("id") or package.get("package_id") or _package_display_name(package))


def _package_summary(package: dict[str, Any], missing_tools: list[str]) -> dict[str, Any]:
    package_name = _package_display_name(package)
    return {
        "id": str(package.get("id") or package.get("package_id") or package_name),
        "name": package_name,
        "package_id": str(package.get("package_id") or package.get("id") or ""),
        "description": str(package.get("description") or ""),
        "missing_tools": missing_tools,
        "capabilities": _as_list(package.get("capabilities")),
        "reports": _as_dict(package.get("reports")),
        "workflows": _as_dict(package.get("workflows")),
    }


def _package_display_name(package: dict[str, Any]) -> str:
    return str(package.get("name") or package.get("package_id") or package.get("id") or "未命名技能包")


def _message_to_text(value: Any) -> str:
    if not value:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        content = value.get("content")
        if isinstance(content, list):
            return " ".join(_message_to_text(item) for item in content)
        if content is not None:
            return str(content)
        return " ".join(str(item) for item in value.values() if item)
    if isinstance(value, list):
        return " ".join(_message_to_text(item) for item in value)
    return str(value)


def _missing_required_tools(package: dict[str, Any], available_tool_names: set[str]) -> list[str]:
    if not available_tool_names:
        return _as_list(package.get("required_tools"))
    normalized_available = [_normalize_tool_key(tool) for tool in available_tool_names]
    missing = []
    for tool in _as_list(package.get("required_tools")):
        normalized_tool = _normalize_tool_key(tool)
        if not normalized_tool or not any(_tool_key_matches(normalized_tool, available) for available in normalized_available):
            missing.append(tool)
    return missing


def _normalize_tool_key(value: Any) -> str:
    return "".join(char for char in str(value or "").casefold() if char.isalnum())


def _tool_key_matches(required: str, available: str) -> bool:
    if not required or not available:
        return False
    return required == available or required in available or available in required


def _as_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value if item]
    return []


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _join_list(value: Any) -> str:
    return "、".join(_as_list(value))
