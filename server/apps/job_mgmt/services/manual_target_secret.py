"""手动目标缺密判断。

导入允许先落库再补密；执行、分发、定时任务和测试连接在连出去之前硬拦。
文案按产品约定固定为中文，不随界面语言切换。
"""

from apps.job_mgmt.constants import CredentialSource, OSType, SSHCredentialType, TargetSource
from apps.job_mgmt.models import Target

UNCONFIGURED_MANUAL_SECRET = "目标「{name}」凭据未配置，请先到目标编辑页补齐密码或密钥"


def manual_unconfigured_message(name: str) -> str:
    return UNCONFIGURED_MANUAL_SECRET.format(name=name)


def is_unconfigured_manual_message(message: str) -> bool:
    return isinstance(message, str) and message.startswith("目标「") and "凭据未配置" in message


def manual_secret_ready(target) -> bool:
    """与列表「未配置」同一口径：手动且密码或密钥未补齐则未就绪。"""
    if getattr(target, "credential_source", None) != CredentialSource.MANUAL:
        return True
    if target.os_type == OSType.WINDOWS:
        return bool(target.winrm_user and target.winrm_password)
    if not target.ssh_user:
        return False
    if target.ssh_credential_type == SSHCredentialType.KEY:
        return bool(target.ssh_key_file)
    return bool(target.ssh_password)


def unconfigured_manual_message_for(target_source, target_list) -> str | None:
    """手动目标里第一台缺密目标的硬拦文案；非手动来源返回 None。"""
    if target_source != TargetSource.MANUAL:
        return None
    target_ids = []
    for item in target_list or []:
        if isinstance(item, dict) and str(item.get("target_id") or "").isdecimal():
            target_ids.append(int(item["target_id"]))
    if not target_ids:
        return None
    for target in Target.objects.filter(id__in=set(target_ids)):
        if not manual_secret_ready(target):
            return manual_unconfigured_message(target.name)
    return None
