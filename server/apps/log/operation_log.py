"""日志操作日志。页面和网关同一动作用同一句摘要。"""

from apps.system_mgmt.utils.operation_log_utils import success_logger_for

APP = "log"
log_log = success_logger_for(APP)


def _ids(values):
    return [str(item) for item in values or [] if item not in (None, "")]


def describe_create_collect_instances(kwargs, result):
    instance_ids = _ids(result.get("instance_ids")) if isinstance(result, dict) else []
    return {
        "target_type": "collect_instance",
        "target_id": instance_ids[0] if len(instance_ids) == 1 else "",
        "detail": {
            "instance_ids": instance_ids,
            "total": len(instance_ids),
            "collect_type_id": kwargs.get("collect_type_id"),
        },
    }


def describe_update_collect_config(kwargs, result):
    del result
    return {
        "target_type": "collect_instance",
        "target_id": str(kwargs.get("instance_id") or ""),
        "detail": {"instance_id": kwargs.get("instance_id"), "collect_type_id": kwargs.get("collect_type_id")},
    }


def describe_delete_collect_instances(kwargs, result):
    instance_ids = _ids(result.get("instance_ids") if isinstance(result, dict) else kwargs.get("instance_ids"))
    return {
        "target_type": "collect_instance",
        "target_id": instance_ids[0] if len(instance_ids) == 1 else "",
        "detail": {"instance_ids": instance_ids, "total": len(instance_ids)},
    }


def describe_create_k8s_collector(kwargs, result):
    del result
    return {
        "target_type": "collect_instance",
        "target_id": str(kwargs.get("instance_id") or ""),
        "target_name": str(kwargs.get("name") or ""),
        "detail": {"instance_id": kwargs.get("instance_id"), "collect_type_id": kwargs.get("collect_type_id")},
    }


def describe_save_k8s_setting(kwargs, result):
    del result
    return {
        "target_type": "collect_instance",
        "target_id": str(kwargs.get("instance_id") or ""),
        "detail": {
            "instance_id": kwargs.get("instance_id"),
            "runtime_profile": kwargs.get("runtime_profile"),
            "tolerations_updated": kwargs.get("tolerations") is not None,
        },
    }


def describe_k8s_install_command(kwargs, result):
    del result
    return {
        "target_type": "collect_instance",
        "target_id": str(kwargs.get("instance_id") or ""),
        "detail": {
            "instance_id": kwargs.get("instance_id"),
            "cloud_region_id": kwargs.get("cloud_region_id"),
            "tolerations_updated": kwargs.get("tolerations") is not None,
        },
    }
