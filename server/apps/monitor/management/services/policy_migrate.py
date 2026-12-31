import json
from pathlib import Path

from django.core.management import CommandError

from apps.core.logger import monitor_logger as logger
from apps.monitor.constants.plugin import PluginConstants
from apps.monitor.management.utils import find_files_by_pattern
from apps.monitor.models import MonitorPolicy
from apps.monitor.services.policy import PolicyService


def _has_builtin_policy_templates():
    from apps.monitor.models import PolicyTemplate

    return PolicyTemplate.objects.filter(template_type="builtin").exists()


def _keep_last_or_fail(message, cause=None):
    if _has_builtin_policy_templates():
        return
    if cause is not None:
        raise CommandError(message) from cause
    raise CommandError(message)


def migrate_policy():
    """
    迁移策略。

    优化：使用统一的文件查找函数
    """
    # 社区版策略
    path_list = find_files_by_pattern(PluginConstants.DIRECTORY, filename_pattern="policy.json")
    # 商业版策略
    enterprise_path_list = find_files_by_pattern(PluginConstants.ENTERPRISE_DIRECTORY, filename_pattern="policy.json")
    path_list.extend(enterprise_path_list)
    logger.info(f"找到 {len(path_list)} 个策略配置文件")

    documents = []
    error_count = 0
    for file_path in sorted(path_list):
        try:
            policy_data = json.loads(Path(file_path).read_text(encoding="utf-8"))
            if policy_data == []:
                logger.info("event=skip_empty_policy_file file_path=%s", file_path)
                continue
            if isinstance(policy_data, list):
                documents.extend(policy_data)
            else:
                documents.append(policy_data)
        except Exception as e:
            logger.error(f"读取策略配置失败: {file_path}, 错误: {e}")
            error_count += 1
    if error_count:
        logger.error("部分策略配置读取失败，保留上一次有效内置模板且不执行部分对账: 失败=%s", error_count)
        _keep_last_or_fail("内置策略模板尚未重建，部分策略配置读取失败")
        return
    if not documents:
        logger.error("没有可读的策略配置，保留上一次有效内置模板: 失败=%s", error_count)
        _keep_last_or_fail("内置策略模板尚未重建，没有可读的策略配置")
        return
    try:
        result = PolicyService.sync_builtin_policy_templates(documents)
    except Exception as e:
        logger.error(f"策略模板校验或对账失败，保留上一次有效内置模板: {e}")
        _keep_last_or_fail(f"内置策略模板尚未重建，策略模板校验或对账失败: {e}", e)
        return
    logger.info(
        "策略模板对账完成: 创建=%s, 更新=%s, 删除=%s",
        result["created_count"],
        result["updated_count"],
        result["deleted_count"],
    )
    repaired = 0
    for policy in MonitorPolicy.objects.select_related("monitor_object").iterator():
        current = list(policy.group_by or [])
        identity = [str(key).strip() for key in getattr(policy.monitor_object, "instance_id_keys", None) or [] if str(key).strip()]
        if current and identity and not (set(current) & set(identity)):
            continue
        completed = PolicyService._complete_identity_group_by(current, policy.monitor_object)
        if completed == current:
            continue
        policy.group_by = completed
        policy.save(update_fields=["group_by", "updated_at"])
        repaired += 1
    if repaired:
        logger.info("event=policy_identity_group_by_repaired count=%s", repaired)
