"""知识库构建入口的队列响应、重建快照和投递补偿。权限与事务边界由视图控制。"""

from typing import Literal

from django.db import transaction
from django.http import JsonResponse

from apps.opspilot import tasks as _opspilot_tasks
from apps.opspilot.models import BuildRecord, Material, WikiKnowledgeBase
from apps.opspilot.services.wiki.material_build_queue_service import MaterialBuildQueueError, enqueue_material_builds
from apps.opspilot.services.wiki.rebuild_service import create_rebuild_record
from apps.opspilot.utils.user_message import queue_error_message, user_message


def material_build_in_progress(request, loader):
    message = user_message(request, "error.material_build_in_progress", "资料正在构建中，请勿重复提交", loader)
    return JsonResponse({"result": False, "code": "material_build_in_progress", "message": message, "retryable": True}, status=409)


def retry_dispatch_failed(request, loader):
    message = user_message(request, "error.build_task_dispatch_failed", "构建任务下发失败，请重试", loader)
    return JsonResponse({"result": False, "message": message, "code": "task_dispatch_failed", "retryable": True}, status=503)


def queue_materials(request, loader, *, action: Literal["build", "batch_build", "retry"], knowledge_base_id, material_ids, operator):
    """返回队列结果或入口对应的失败响应，成功载荷由各入口组装。"""
    try:
        result = enqueue_material_builds(knowledge_base_id=knowledge_base_id, material_ids=material_ids, operator=operator)
    except MaterialBuildQueueError as error:
        data = {
            "result": False,
            "code": error.code,
            "message": queue_error_message(request, error, loader),
            "details": error.details,
        }
        if action != "batch_build":
            data["retryable"] = error.status_code >= 500
        return None, JsonResponse(data, status=error.status_code)
    except Exception:  # noqa: BLE001 - 队列启动失败的 traceback 由 kick 持有
        if action == "retry":
            return None, retry_dispatch_failed(request, loader)
        message = user_message(request, "error.material_build_dispatch_failed", "知识构建任务投递失败，请稍后重试", loader)
        return None, JsonResponse({"result": False, "code": "task_dispatch_failed", "message": message, "retryable": True}, status=503)
    return result, None


def prepare_rebuild(knowledge_base, operator, *, retry_record=None):
    """调用方已锁定知识库和待重试记录。可空外键不能随资料行一起 FOR UPDATE。"""
    materials = list(Material.objects.select_for_update().filter(knowledge_base=knowledge_base).order_by("id"))
    identity = _opspilot_tasks._freeze_wiki_task_identity(knowledge_base, materials)
    if retry_record is None:
        record = create_rebuild_record(knowledge_base, operator=operator)
    else:
        record = retry_record
        record.status = "running"
        record.stage = "queued"
        record.progress = 0
        record.errors = []
        record.activation = {}
        record.save(update_fields=["status", "stage", "progress", "errors", "activation", "updated_at"])
    _opspilot_tasks._persist_wiki_task_identity(record, identity)
    return record, (knowledge_base.pk, knowledge_base.llm_model_id, operator, record.pk, None, identity)


@transaction.atomic
def compensate_rebuild_failure(record, error, *, retry):
    WikiKnowledgeBase.objects.select_for_update().get(pk=record.knowledge_base_id)
    failed = BuildRecord.objects.select_for_update().get(pk=record.pk)
    if retry and (failed.status != "running" or failed.stage != "queued"):
        return
    _opspilot_tasks._fail_wiki_task_build(failed, "task_dispatch_failed", str(error), retryable=True)
