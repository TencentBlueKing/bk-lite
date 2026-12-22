"""目标表格共用的字段校验。错误类型与列名提示由调用方决定。"""

import ipaddress
from collections.abc import Callable
from dataclasses import dataclass

from apps.core.target_protocols import SSHCredentialType, WinRMScheme

_SCHEME = {"http": WinRMScheme.HTTP, "https": WinRMScheme.HTTPS}
_SSH_TYPE = {"密码": SSHCredentialType.PASSWORD, "密钥": SSHCredentialType.KEY}


def _positive_int(text: str) -> int | None:
    if not text or not text.isdecimal():
        return None
    value = int(text)
    return value if value > 0 else None


@dataclass(frozen=True)
class TargetImportFields:
    error: Callable[[str, str], Exception]

    def target_id(self, raw_id: str, seen_ids: set[int]) -> int | None:
        if not raw_id:
            return None
        target_id = _positive_int(raw_id)
        if target_id is None:
            raise self.error("目标编号", "目标编号必须是正整数")
        if target_id in seen_ids:
            raise self.error("目标编号", "表格内目标编号重复")
        # 后续列校验失败时，这一行仍占用编号。
        seen_ids.add(target_id)
        return target_id

    def require_name(self, name: str) -> None:
        if not name:
            raise self.error("目标名称", "目标名称必填")
        if len(name) > 128:
            raise self.error("目标名称", "目标名称最长 128 个字符")

    def os_type(self, raw_os: str, os_types: dict[str, str]) -> str:
        os_type = os_types.get(raw_os.lower())
        if os_type is None:
            raise self.error("操作系统", "操作系统只能填写 Linux 或 Windows")
        return os_type

    def require_ip(self, ip_text: str) -> None:
        try:
            ipaddress.ip_address(ip_text)
        except ValueError as exc:
            raise self.error("IP", "IP 地址不合法") from exc

    def organization_ids(self, raw_orgs: str, organizations: dict[str, list[int]], writable_org_ids: set[int] | None) -> list[int]:
        if "，" in raw_orgs:
            raise self.error("所属组织", "所属组织请使用英文逗号分隔")
        names = [part.strip() for part in raw_orgs.split(",")] if raw_orgs else []
        if not names or not all(names):
            raise self.error("所属组织", "所属组织必填")

        org_ids = []
        for name in names:
            matched = organizations.get(name)
            if not matched:
                raise self.error("所属组织", f"找不到组织「{name}」")
            if len(set(matched)) != 1:
                raise self.error("所属组织", "组织名称不唯一")
            org_id = matched[0]
            if writable_org_ids is not None and org_id not in writable_org_ids:
                raise self.error("所属组织", f"无权使用组织「{name}」")
            if org_id not in org_ids:
                org_ids.append(org_id)
        return org_ids

    def port(self, raw_port: str) -> int:
        port = _positive_int(raw_port)
        if port is None or port > 65535:
            raise self.error("端口", "端口必须是 1 到 65535 的整数")
        return port

    def winrm_scheme(self, raw_scheme: str, *, windows: bool) -> str:
        if not windows:
            if raw_scheme:
                raise self.error("协议", "Linux 目标的协议必须留空")
            return ""
        if not raw_scheme:
            raise self.error("协议", "Windows 目标必须填写协议")
        scheme = _SCHEME.get(raw_scheme.lower())
        if scheme is None:
            raise self.error("协议", "协议只能填写 HTTP 或 HTTPS")
        return scheme

    def manual_ssh_type(self, username: str, raw_ssh_type: str, *, linux: bool, missing_username: str, missing_ssh_type: str) -> str:
        if not username:
            raise self.error("用户名", missing_username)
        if len(username) > 64:
            raise self.error("用户名", "用户名最长 64 个字符")
        if not linux:
            if raw_ssh_type:
                raise self.error("SSH 凭据类型", "SSH 凭据类型必须留空")
            return SSHCredentialType.PASSWORD
        if not raw_ssh_type:
            raise self.error("SSH 凭据类型", missing_ssh_type)
        ssh_type = _SSH_TYPE.get(raw_ssh_type)
        if ssh_type is None:
            raise self.error("SSH 凭据类型", "SSH 凭据类型只能填写密码或密钥")
        return ssh_type
