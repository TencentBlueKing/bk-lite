"""目标 Excel 导入：独立校验和落库，不走手动创建接口。"""

import ipaddress
from collections import defaultdict

from django.db import transaction

from apps.core.logger import job_logger as logger
from apps.core.logger import safe_exception_info
from apps.core.utils.module_scope import client_id_from_module
from apps.core.utils.platform_scope import bypasses_write_guard, is_readonly_scope
from apps.core.utils.team_utils import get_current_team
from apps.core.utils.viewset_utils import user_group_id_set
from apps.job_mgmt.constants import CredentialSource, ExecutorDriver, OSType, SSHCredentialType, WinRMScheme, WinRMTransport
from apps.job_mgmt.models import Target, TargetTeamConcurrentUpdateError
from apps.job_mgmt.serializers.target import _delete_unreferenced_key
from apps.job_mgmt.services.cloud_regions import cloud_region_names
from apps.job_mgmt.services.target_import_excel import MAX_FILE_BYTES, TargetImportFileError, load_target_import_rows
from apps.system_mgmt.services.credential_service import CredentialServiceError, query_credentials
from apps.system_mgmt.utils.group_utils import GroupUtils

_APP = client_id_from_module("apps.job_mgmt.views.target")

_OS = {"linux": OSType.LINUX, "windows": OSType.WINDOWS}
_SCHEME = {"http": WinRMScheme.HTTP, "https": WinRMScheme.HTTPS}
_SSH_TYPE = {"密码": SSHCredentialType.PASSWORD, "密钥": SSHCredentialType.KEY}
_SOURCE = {"手动录入": CredentialSource.MANUAL, "凭据管理": CredentialSource.CREDENTIAL}
_CREDENTIAL_TYPE = {OSType.LINUX: "ssh", OSType.WINDOWS: "winrm"}


class TargetImportRowError(Exception):
    pass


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


def _credential_index(request, current_team):
    user = request.user
    actor = {
        "username": getattr(user, "username", ""),
        "domain": getattr(user, "domain", ""),
        "current_team": current_team,
        "group_list": getattr(user, "group_list", ()),
        "is_superuser": bool(getattr(user, "is_superuser", False)),
    }
    try:
        queryset = query_credentials({"current_team": current_team, "disabled": False}, actor=actor)
    except CredentialServiceError:
        return {}
    grouped = defaultdict(list)
    for credential in queryset:
        if credential.type_id not in {"ssh", "winrm"} or not credential.type.is_builtin or credential.disabled:
            continue
        grouped[(credential.type_id, credential.name.strip())].append(credential.credential_id)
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
        permissions = permissions.get("job", set())
    return permission in permissions


def _optional_target_id(raw_id):
    if not raw_id:
        return None
    target_id = _positive_int(raw_id)
    if target_id is None:
        raise TargetImportRowError("目标编号必须是正整数")
    return target_id


def _require_name(name):
    if not name:
        raise TargetImportRowError("目标名称必填")
    if len(name) > 128:
        raise TargetImportRowError("目标名称最长 128 个字符")


def _require_os(raw_os):
    os_type = _OS.get(raw_os.lower())
    if os_type is None:
        raise TargetImportRowError("操作系统只能填写 Linux 或 Windows")
    return os_type


def _require_ip(ip_text):
    try:
        ipaddress.ip_address(ip_text)
    except ValueError as exc:
        raise TargetImportRowError("IP 地址不合法") from exc


def _one_organization(org_name, organizations, writable_org_ids):
    matched = organizations.get(org_name) or []
    if not matched:
        raise TargetImportRowError(f"找不到组织「{org_name}」")
    distinct = list(dict.fromkeys(matched))
    if len(distinct) != 1:
        raise TargetImportRowError("组织名称不唯一")
    org_id = distinct[0]
    if writable_org_ids is not None and org_id not in writable_org_ids:
        raise TargetImportRowError(f"无权使用组织「{org_name}」")
    return org_id


def _require_organizations(raw_orgs, organizations, writable_org_ids):
    if "，" in raw_orgs:
        raise TargetImportRowError("所属组织请使用英文逗号分隔")
    org_names = [part.strip() for part in raw_orgs.split(",")] if raw_orgs else []
    if not org_names or any(not part for part in org_names):
        raise TargetImportRowError("所属组织必填")
    org_ids = []
    for org_name in org_names:
        org_id = _one_organization(org_name, organizations, writable_org_ids)
        if org_id not in org_ids:
            org_ids.append(org_id)
    return org_ids


def _one_credential(credential_name, os_type, credentials):
    if not credential_name:
        raise TargetImportRowError("凭据管理时凭据名称必填")
    matched = credentials.get((_CREDENTIAL_TYPE[os_type], credential_name)) or []
    if not matched:
        raise TargetImportRowError("找不到匹配的凭据名称，或类型与操作系统不符，或凭据已停用")
    distinct = list(dict.fromkeys(matched))
    if len(distinct) != 1:
        raise TargetImportRowError("凭据名称不唯一，请在凭据管理中改为唯一名称后再导入")
    return distinct[0]


def _require_credential(raw_source, credential_name, os_type, credentials):
    credential_source = _SOURCE.get(raw_source)
    if credential_source is None:
        raise TargetImportRowError("凭据来源只能填写手动录入或凭据管理")
    if credential_source == CredentialSource.CREDENTIAL:
        return credential_source, _one_credential(credential_name, os_type, credentials)
    if credential_name:
        raise TargetImportRowError("手动录入时凭据名称必须留空")
    return credential_source, ""


def _require_scheme(os_type, raw_scheme):
    if os_type != OSType.WINDOWS:
        if raw_scheme:
            raise TargetImportRowError("Linux 目标的协议必须留空")
        return ""
    if not raw_scheme:
        raise TargetImportRowError("Windows 目标必须填写协议")
    scheme = _SCHEME.get(raw_scheme.lower())
    if scheme is None:
        raise TargetImportRowError("协议只能填写 HTTP 或 HTTPS")
    return scheme


def _require_port(raw_port):
    port = _positive_int(raw_port)
    if port is None or port > 65535:
        raise TargetImportRowError("端口必须是 1 到 65535 的整数")
    return port


def _require_ssh_type(os_type, raw_ssh_type):
    if os_type != OSType.LINUX:
        if raw_ssh_type:
            raise TargetImportRowError("SSH 凭据类型必须留空")
        return SSHCredentialType.PASSWORD
    if not raw_ssh_type:
        raise TargetImportRowError("Linux 手动录入时 SSH 凭据类型必填")
    ssh_type = _SSH_TYPE.get(raw_ssh_type)
    if ssh_type is None:
        raise TargetImportRowError("SSH 凭据类型只能填写密码或密钥")
    return ssh_type


def _require_identity(credential_source, os_type, username, raw_ssh_type):
    if credential_source != CredentialSource.MANUAL:
        if username:
            raise TargetImportRowError("凭据管理时用户名必须留空")
        if raw_ssh_type:
            raise TargetImportRowError("SSH 凭据类型必须留空")
        return ""
    if not username:
        raise TargetImportRowError("手动录入时用户名必填")
    if len(username) > 64:
        raise TargetImportRowError("用户名最长 64 个字符")
    return _require_ssh_type(os_type, raw_ssh_type)


def _resolve_row(values, *, organizations, credentials, writable_org_ids):
    (
        raw_id,
        name,
        raw_os,
        cloud_region_name,
        ip_text,
        raw_orgs,
        raw_driver,
        raw_source,
        credential_name,
        raw_scheme,
        raw_port,
        username,
        raw_ssh_type,
    ) = values
    target_id = _optional_target_id(raw_id)
    _require_name(name)
    os_type = _require_os(raw_os)
    if not cloud_region_name:
        raise TargetImportRowError("云区域对不上")
    _require_ip(ip_text)
    org_ids = _require_organizations(raw_orgs, organizations, writable_org_ids)
    if raw_driver != "Ansible":
        raise TargetImportRowError("执行驱动只能填写 Ansible")
    credential_source, credential_id = _require_credential(raw_source, credential_name, os_type, credentials)
    scheme = _require_scheme(os_type, raw_scheme)
    port = _require_port(raw_port)
    ssh_type = _require_identity(credential_source, os_type, username, raw_ssh_type)
    return {
        "id": target_id,
        "name": name,
        "ip": ip_text,
        "os_type": os_type,
        "cloud_region_name": cloud_region_name,
        "org_ids": org_ids,
        "credential_source": credential_source,
        "credential_id": credential_id,
        "scheme": scheme,
        "port": port,
        "username": username if credential_source == CredentialSource.MANUAL else "",
        "ssh_type": ssh_type or SSHCredentialType.PASSWORD,
    }


def _apply_common(target, parsed, cloud_region_id):
    target.name = parsed["name"]
    target.ip = parsed["ip"]
    target.os_type = parsed["os_type"]
    target.cloud_region_id = cloud_region_id
    target.driver = ExecutorDriver.ANSIBLE
    target.credential_source = parsed["credential_source"]
    target.team = parsed["org_ids"]
    if parsed["os_type"] == OSType.LINUX:
        target.ssh_port = parsed["port"]
    else:
        target.winrm_port = parsed["port"]
        target.winrm_scheme = parsed["scheme"]


def _apply_identity(target, parsed, *, clear_secrets):
    old_key = target.ssh_key_file if clear_secrets else None
    if parsed["credential_source"] == CredentialSource.CREDENTIAL:
        target.credential_id = parsed["credential_id"]
        target.ssh_user = ""
        target.winrm_user = ""
        target.ssh_credential_type = SSHCredentialType.PASSWORD
        if clear_secrets:
            target.ssh_password = ""
            target.ssh_key_passphrase = ""
            target.ssh_key_file = None
            target.winrm_password = ""
    else:
        target.credential_id = ""
        if parsed["os_type"] == OSType.LINUX:
            target.ssh_user = parsed["username"]
            target.ssh_credential_type = parsed["ssh_type"]
        else:
            target.winrm_user = parsed["username"]
    return old_key


def _create_target(parsed, cloud_region_id, user):
    target = Target(node_id="")
    _apply_common(target, parsed, cloud_region_id)
    _apply_identity(target, parsed, clear_secrets=False)
    if parsed["os_type"] == OSType.WINDOWS:
        target.winrm_cert_validation = False
        target.winrm_transport = WinRMTransport.NTLM
    target.created_by = user.username
    target.updated_by = user.username
    target.domain = getattr(user, "domain", "") or "domain.com"
    target.updated_by_domain = target.domain
    target.save()
    return target


def _update_target(parsed, cloud_region_id, user, assert_can_update):
    current = Target.objects.filter(pk=parsed["id"]).first()
    if current is None:
        raise TargetImportRowError("找不到目标编号")
    assert_can_update(current, parsed["org_ids"])
    with transaction.atomic():
        try:
            locked = Target.objects.select_for_update().get(pk=parsed["id"])
        except Target.DoesNotExist as exc:
            raise TargetImportRowError("目标已变更，请刷新后重试") from exc
        if (
            locked.updated_at != current.updated_at
            or locked.credential_source != current.credential_source
            or locked.credential_id != current.credential_id
            or locked.team != current.team
        ):
            raise TargetImportRowError("目标已变更，请刷新后重试")
        clear_secrets = parsed["credential_source"] == CredentialSource.CREDENTIAL
        old_key = _apply_identity(locked, parsed, clear_secrets=clear_secrets)
        _apply_common(locked, parsed, cloud_region_id)
        locked.updated_by = user.username
        locked.updated_by_domain = getattr(user, "domain", "") or "domain.com"
        try:
            locked.save()
        except TargetTeamConcurrentUpdateError as exc:
            raise TargetImportRowError("目标已变更，请刷新后重试") from exc
        if clear_secrets and old_key:
            transaction.on_commit(lambda key_file=old_key: _delete_unreferenced_key(key_file))
    return locked


def import_target_workbook(upload, request, *, can_add: bool, can_edit: bool, assert_can_update):
    """导入一个 xlsx。文件级错误抛 TargetImportFileError；行级错误写入 failed。"""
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
    current_team = int(get_current_team(request))
    organizations = _organization_index(user)
    credentials = _credential_index(request, current_team) if any(len(row[1]) > 7 and row[1][7] == "凭据管理" for row in rows) else {}
    writable_org_ids = _writable_org_ids(user)
    regions = defaultdict(list)
    for region_id, name in cloud_region_names().items():
        cleaned = str(name or "").strip()
        if cleaned:
            regions[cleaned].append(region_id)
    allow_add = can_add and _can(user, "target-Add")
    allow_edit = can_edit and _can(user, "target-Edit")

    created, updated, failed = [], [], []
    seen_ids = set()
    for row_number, values in rows:
        try:
            raw_id = values[0]
            if raw_id:
                target_number = _positive_int(raw_id)
                if target_number is None:
                    raise TargetImportRowError("目标编号必须是正整数")
                if target_number in seen_ids:
                    raise TargetImportRowError("表格内目标编号重复")
                seen_ids.add(target_number)
            parsed = _resolve_row(values, organizations=organizations, credentials=credentials, writable_org_ids=writable_org_ids)
            matched_regions = regions.get(parsed["cloud_region_name"]) or []
            if len(matched_regions) != 1:
                raise TargetImportRowError("云区域对不上")
            cloud_region_id = matched_regions[0]
            with transaction.atomic():
                if parsed["id"] is None:
                    if not allow_add:
                        raise TargetImportRowError("无权新增目标")
                    target = _create_target(parsed, cloud_region_id, user)
                    created.append({"row": row_number, "id": target.id, "name": target.name})
                else:
                    if not allow_edit:
                        raise TargetImportRowError("无权修改该目标")
                    target = _update_target(parsed, cloud_region_id, user, assert_can_update)
                    updated.append({"row": row_number, "id": target.id, "name": target.name})
        except TargetImportRowError as exc:
            failed.append({"row": row_number, "reason": str(exc), "values": values})
        except Exception as exc:
            logger.error(
                "event=job_target_import_row_failed row=%s failed_stage=persist error_type=%s",
                row_number,
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )
            failed.append({"row": row_number, "reason": "导入失败", "values": values})

    logger.info(
        "event=job_target_import created=%s updated=%s failed=%s",
        len(created),
        len(updated),
        len(failed),
    )
    return {"created": created, "updated": updated, "failed": failed}
