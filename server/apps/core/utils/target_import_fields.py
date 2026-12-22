"""目标表格共用的字段校验。错误类型与列名提示由调用方决定。"""

import ipaddress
from collections.abc import Callable
from dataclasses import dataclass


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
