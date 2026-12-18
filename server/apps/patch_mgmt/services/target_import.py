"""补丁目标 Excel 导入：按行校验和落库，不走手动创建接口。"""

import ipaddress
from collections import defaultdict

from django.db import transaction

from apps.core.logger import patch_mgmt_logger as logger
from apps.core.logger import safe_exception_info
from apps.core.utils.module_scope import client_id_from_module
from apps.core.utils.platform_scope import bypasses_write_guard, is_readonly_scope
from apps.core.utils.viewset_utils import user_group_id_set
from apps.node_mgmt.models import CloudRegion
from apps.patch_mgmt.constants import ConnectivityStatus, OSType, PatchTargetSource, SSHCredentialType, WinRMScheme
from apps.patch_mgmt.models import PatchTarget
from apps.patch_mgmt.services.target_import_excel import (
    COL_ID,
    COL_IP,
    COL_NAME,
    COL_ORG,
    COL_OS,
    COL_PORT,
    COL_REGION,
    COL_SCHEME,
    COL_SSH_TYPE,
    COL_USER,
    MAX_FILE_BYTES,
    TargetImportFileError,
    load_target_import_rows,
)
from apps.system_mgmt.utils.group_utils import GroupUtils

_APP = client_id_from_module("apps.patch_mgmt.views.patch_target")

_OS = {"linux": OSType.LINUX, "windows": OSType.WINDOWS}
_SCHEME = {"http": WinRMScheme.HTTP, "https": WinRMScheme.HTTPS}
_SSH_TYPE = {"密码": SSHCredentialType.PASSWORD, "密钥": SSHCredentialType.KEY}
NODE_IMPORT_LOCKED = "节点管理同步来源的目标不能通过导入改写基本信息"


class TargetImportRowError(Exception):
    pass


def _column(header: str, message: str) -> TargetImportRowError:
    return TargetImportRowError(f"「{header}」{message}")


def _positive_int(text: str):
    if not text or not text.isdecimal():
        return None
    value = int(text)
    return value if value > 0 else None


def _visible_organizations(user):
    if getattr(user, "is_superuser", False) or bypasses_write_guard(user, _APP):
        return list(GroupUtils.active_queryset().values("id", "name"))
    named = []

    def walk(nodes):
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            org_id = node.get("id")
            try:
                org_id = int(org_id)
            except (TypeError, ValueError):
                org_id = None
            name = node.get("name")
            if org_id and isinstance(name, str) and name.strip():
                named.append({"id": org_id, "name": name.strip()})
            walk(node.get("subGroups") or node.get("children") or [])

    walk(getattr(user, "group_tree", None) or [])
    if named:
        active_ids = set(GroupUtils.active_queryset(id__in=[item["id"] for item in named]).values_list("id", flat=True))
        return [item for item in named if item["id"] in active_ids]
    fallback = []
    bare_ids = []
    for group in getattr(user, "group_list", None) or []:
        if isinstance(group, dict):
            org_id = group.get("id")
            name = group.get("name")
        else:
            org_id, name = group, None
        try:
            org_id = int(org_id)
        except (TypeError, ValueError):
            continue
        if isinstance(name, str) and name.strip():
            fallback.append({"id": org_id, "name": name.strip()})
        else:
            bare_ids.append(org_id)
    if bare_ids:
        fallback.extend(GroupUtils.active_queryset(id__in=bare_ids).values("id", "name"))
    return fallback


def _organization_index(user):
    grouped = defaultdict(list)
    for item in _visible_organizations(user):
        name = str(item.get("name") or "").strip()
        if name:
            grouped[name].append(item["id"])
    return grouped


def _writable_org_ids(user):
    if bypasses_write_guard(user, _APP):
        return None
    if is_readonly_scope(user, _APP):
        return set()
    return user_group_id_set(user)


def _can(user, permission: str) -> bool:
    if bypasses_write_guard(user, _APP):
        return True
    if is_readonly_scope(user, _APP):
        return False
    permissions = getattr(user, "permission", None) or set()
    if isinstance(permissions, dict):
        permissions = permissions.get("patch", set())
    return permission in permissions


def _targets_for_id(target_id):
    return list(PatchTarget.objects.filter(pk=target_id)[:2])


def _optional_target_id(raw_id):
    if not raw_id:
        return None
    target_id = _positive_int(raw_id)
    if target_id is None:
        raise _column(COL_ID, "目标编号必须是正整数")
    return target_id


def _require_name(name):
    if not name:
        raise _column(COL_NAME, "目标名称必填")
    if len(name) > 128:
        raise _column(COL_NAME, "目标名称最长 128 个字符")


def _require_os(raw_os):
    os_type = _OS.get(raw_os.lower())
    if os_type is None:
        raise _column(COL_OS, "操作系统只能填写 Linux 或 Windows")
    return os_type


def _require_ip(ip_text):
    if not ip_text:
        raise _column(COL_IP, "IP 必填")
    try:
        ipaddress.ip_address(ip_text)
    except ValueError as exc:
        raise _column(COL_IP, "IP 地址不合法") from exc


def _one_organization(org_name, organizations):
    matched = organizations.get(org_name) or []
    if not matched:
        raise _column(COL_ORG, f"找不到组织「{org_name}」")
    distinct = list(dict.fromkeys(matched))
    if len(distinct) != 1:
        raise _column(COL_ORG, "组织名称不唯一")
    return distinct[0]


def _require_organizations(raw_orgs, organizations):
    if "，" in raw_orgs:
        raise _column(COL_ORG, "所属组织请使用英文逗号分隔")
    org_names = [part.strip() for part in raw_orgs.split(",")] if raw_orgs else []
    if not org_names or any(not part for part in org_names):
        raise _column(COL_ORG, "所属组织必填")
    org_ids = []
    kept_names = []
    for org_name in org_names:
        org_id = _one_organization(org_name, organizations)
        if org_id not in org_ids:
            org_ids.append(org_id)
            kept_names.append(org_name)
    return org_ids, kept_names


def _assert_writable_orgs(org_ids, org_names, writable_org_ids):
    if writable_org_ids is None:
        return
    for org_id, org_name in zip(org_ids, org_names):
        if org_id not in writable_org_ids:
            raise _column(COL_ORG, f"无权使用组织「{org_name}」")


def _require_region_name(cloud_region_name):
    if not cloud_region_name:
        raise _column(COL_REGION, "云区域必填")


def _require_scheme(os_type, raw_scheme):
    if os_type != OSType.WINDOWS:
        if raw_scheme:
            raise _column(COL_SCHEME, "Linux 目标的协议必须留空")
        return ""
    if not raw_scheme:
        raise _column(COL_SCHEME, "Windows 目标必须填写协议")
    scheme = _SCHEME.get(raw_scheme.lower())
    if scheme is None:
        raise _column(COL_SCHEME, "协议只能填写 HTTP 或 HTTPS")
    return scheme


def _require_port(raw_port):
    port = _positive_int(raw_port)
    if port is None or port > 65535:
        raise _column(COL_PORT, "端口必须是 1 到 65535 的整数")
    return port


def _require_ssh_type(os_type, raw_ssh_type):
    if os_type != OSType.LINUX:
        if raw_ssh_type:
            raise _column(COL_SSH_TYPE, "SSH 凭据类型必须留空")
        return ""
    if not raw_ssh_type:
        raise _column(COL_SSH_TYPE, "Linux 目标必须填写 SSH 凭据类型")
    ssh_type = _SSH_TYPE.get(raw_ssh_type)
    if ssh_type is None:
        raise _column(COL_SSH_TYPE, "SSH 凭据类型只能填写密码或密钥")
    return ssh_type


def _require_username(username):
    if not username:
        raise _column(COL_USER, "用户名必填")
    if len(username) > 64:
        raise _column(COL_USER, "用户名最长 64 个字符")


def _resolve_row(values, *, organizations):
    (
        raw_id,
        name,
        raw_os,
        cloud_region_name,
        ip_text,
        raw_orgs,
        raw_port,
        raw_scheme,
        username,
        raw_ssh_type,
    ) = values
    target_id = _optional_target_id(raw_id)
    _require_name(name)
    os_type = _require_os(raw_os)
    _require_region_name(cloud_region_name)
    _require_ip(ip_text)
    org_ids, org_names = _require_organizations(raw_orgs, organizations)
    scheme = _require_scheme(os_type, raw_scheme)
    port = _require_port(raw_port)
    _require_username(username)
    ssh_type = _require_ssh_type(os_type, raw_ssh_type)
    return {
        "id": target_id,
        "name": name,
        "ip": ip_text,
        "os_type": os_type,
        "cloud_region_name": cloud_region_name,
        "org_ids": org_ids,
        "org_names": org_names,
        "scheme": scheme,
        "port": port,
        "username": username,
        "ssh_type": ssh_type or SSHCredentialType.PASSWORD,
    }


def _team_ids(team):
    stored = set()
    for item in team if isinstance(team, list) else []:
        try:
            stored.add(int(item))
        except (TypeError, ValueError):
            continue
    return stored


def _name_conflict(name, org_ids, exclude_id=None):
    wanted = set(org_ids)
    for target_id, team in PatchTarget.objects.filter(name=name).values_list("id", "team"):
        if exclude_id is not None and target_id == exclude_id:
            continue
        if wanted.intersection(_team_ids(team)):
            return True
    return False


def _ensure_unique_name(name, org_ids, exclude_id=None):
    if _name_conflict(name, org_ids, exclude_id=exclude_id):
        raise _column(COL_NAME, "同组织下已存在同名目标")


def _domain(user):
    return getattr(user, "domain", "") or "domain.com"


def _connection_changed(target, parsed):
    if target.ip != parsed["ip"] or target.os_type != parsed["os_type"] or target.cloud_region_id != parsed["cloud_region_id"]:
        return True
    if parsed["os_type"] == OSType.LINUX:
        return target.ssh_port != parsed["port"] or target.ssh_user != parsed["username"] or target.ssh_credential_type != parsed["ssh_type"]
    return target.winrm_port != parsed["port"] or target.winrm_scheme != parsed["scheme"] or target.winrm_user != parsed["username"]


def _fill_manual(target, parsed, user):
    """写入手动目标的基本信息和连接方式。不写密码、私钥、密钥口令。"""
    target.name = parsed["name"]
    target.ip = parsed["ip"]
    target.os_type = parsed["os_type"]
    target.cloud_region_id = parsed["cloud_region_id"]
    target.team = list(parsed["org_ids"])
    if parsed["os_type"] == OSType.LINUX:
        target.ssh_port = parsed["port"]
        target.ssh_user = parsed["username"]
        target.ssh_credential_type = parsed["ssh_type"]
        target.winrm_user = ""
    else:
        target.winrm_port = parsed["port"]
        target.winrm_scheme = parsed["scheme"]
        target.winrm_user = parsed["username"]
        target.ssh_user = ""
    target.updated_by = getattr(user, "username", "") or ""
    target.updated_by_domain = _domain(user)


def _create_target(parsed, user):
    with transaction.atomic():
        _ensure_unique_name(parsed["name"], parsed["org_ids"])
        target = PatchTarget(source_type=PatchTargetSource.MANUAL, node_id="", arch="")
        _fill_manual(target, parsed, user)
        target.connectivity_status = ConnectivityStatus.UNKNOWN
        target.created_by = target.updated_by
        target.domain = target.updated_by_domain
        target.save()
    return target


def _matches_by_name_or_ip(parsed):
    """同一组织下的名称，或任意相同 IP，都指向已有目标。"""
    found = {}
    org_ids = set(parsed["org_ids"])
    for target in PatchTarget.objects.filter(name=parsed["name"]):
        if org_ids.intersection(_team_ids(target.team)):
            found[target.pk] = target
    for target in PatchTarget.objects.filter(ip=parsed["ip"]):
        found[target.pk] = target
    return list(found.values())


def _update_target(parsed, user, assert_can_update, matched=None):
    if matched is None:
        matches = _targets_for_id(parsed["id"])
        if not matches:
            raise _column(COL_ID, "找不到目标编号")
        matched = matches[0]
    assert_can_update(matched)
    with transaction.atomic():
        try:
            locked = PatchTarget.objects.select_for_update().get(pk=matched.pk)
        except PatchTarget.DoesNotExist as exc:
            raise TargetImportRowError("目标已变更，请刷新后重试") from exc
        if locked.source_type == PatchTargetSource.NODE_MGMT:
            if parsed["id"] is None:
                raise TargetImportRowError(NODE_IMPORT_LOCKED)
            raise _column(COL_ID, NODE_IMPORT_LOCKED)
        _ensure_unique_name(parsed["name"], parsed["org_ids"], exclude_id=locked.id)
        reset_connectivity = _connection_changed(locked, parsed)
        _fill_manual(locked, parsed, user)
        if reset_connectivity:
            locked.connectivity_status = ConnectivityStatus.UNKNOWN
            locked.last_checked_at = None
        locked.save()
    return locked


def _region_id(name, regions):
    matched = regions.get(name) or []
    if len(matched) != 1:
        if not matched:
            raise _column(COL_REGION, "云区域对不上")
        raise _column(COL_REGION, "云区域名称不唯一")
    return matched[0]


def _empty_import(failed):
    logger.info("event=patch_target_import created=%s updated=%s failed=%s", 0, 0, len(failed))
    return {"created": [], "updated": [], "failed": failed}


def import_target_workbook(upload, request, *, can_add: bool, can_edit: bool, assert_can_update):
    """导入一个 xlsx。格式或取值有错时整批不写入。权限和节点来源按行失败。"""
    if upload is None:
        raise TargetImportFileError("请上传 xlsx 文件")
    filename = str(getattr(upload, "name", "") or "")
    if not filename.lower().endswith(".xlsx"):
        raise TargetImportFileError("仅支持 .xlsx 文件")
    size = getattr(upload, "size", None)
    if isinstance(size, int) and size > MAX_FILE_BYTES:
        raise TargetImportFileError("文件超过 5MB 上限，未导入任何数据")
    content = upload.read()
    rows = load_target_import_rows(content)

    user = request.user
    organizations = _organization_index(user)
    writable_org_ids = _writable_org_ids(user)
    regions = defaultdict(list)
    for region_id, name in CloudRegion.objects.values_list("id", "name"):
        cleaned = str(name or "").strip()
        if cleaned:
            regions[cleaned].append(region_id)
    allow_add = can_add and _can(user, "patch_target-Add")
    allow_edit = can_edit and _can(user, "patch_target-Edit")

    validated, failed = [], []
    seen_ids = set()
    for row_number, values in rows:
        try:
            raw_id = values[0]
            if raw_id:
                target_number = _positive_int(raw_id)
                if target_number is None:
                    raise _column(COL_ID, "目标编号必须是正整数")
                if target_number in seen_ids:
                    raise _column(COL_ID, "表格内目标编号重复")
                seen_ids.add(target_number)
            parsed = _resolve_row(values, organizations=organizations)
            parsed["cloud_region_id"] = _region_id(parsed["cloud_region_name"], regions)
            validated.append((row_number, values, parsed))
        except TargetImportRowError as exc:
            failed.append({"row": row_number, "reason": str(exc), "values": values})
        except Exception as exc:
            logger.error(
                "event=patch_target_import_row_failed row=%s failed_stage=validate error_type=%s",
                row_number,
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )
            failed.append({"row": row_number, "reason": "导入失败", "values": values})
    if failed:
        return _empty_import(failed)

    created, updated = [], []
    for row_number, values, parsed in validated:
        try:
            _assert_writable_orgs(parsed["org_ids"], parsed["org_names"], writable_org_ids)
            if parsed["id"] is None:
                matches = _matches_by_name_or_ip(parsed)
                if len(matches) > 1:
                    raise TargetImportRowError("名称和 IP 匹配到多个不同目标")
                if matches:
                    if not allow_edit:
                        raise TargetImportRowError("无权修改该目标")
                    target = _update_target(parsed, user, assert_can_update, matched=matches[0])
                    updated.append({"row": row_number, "id": target.id, "name": target.name})
                else:
                    if not allow_add:
                        raise TargetImportRowError("无权新增目标")
                    target = _create_target(parsed, user)
                    created.append({"row": row_number, "id": target.id, "name": target.name})
            else:
                if not allow_edit:
                    raise TargetImportRowError("无权修改该目标")
                target = _update_target(parsed, user, assert_can_update)
                updated.append({"row": row_number, "id": target.id, "name": target.name})
        except TargetImportRowError as exc:
            failed.append({"row": row_number, "reason": str(exc), "values": values})
        except Exception as exc:
            logger.error(
                "event=patch_target_import_row_failed row=%s failed_stage=persist error_type=%s",
                row_number,
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )
            failed.append({"row": row_number, "reason": "导入失败", "values": values})

    logger.info(
        "event=patch_target_import created=%s updated=%s failed=%s",
        len(created),
        len(updated),
        len(failed),
    )
    return {"created": created, "updated": updated, "failed": failed}
