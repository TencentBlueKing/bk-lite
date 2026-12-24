import json

from django.http import FileResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.web_utils import WebUtils
from apps.itsm.services import attachment
from apps.itsm.services.attachment import MAX_ATTACHMENT_SIZE, AttachmentError, presign_upload, store_upload, upload_receipt
from apps.itsm.services.basic_settings import attachment_type_allowed
from apps.itsm.utils.i18n import itsm_message, localize_itsm_exception
from apps.itsm.views.access import api_errors, domain_of, get_ticket, has_permission, json_object


class _AttachmentReader:
    """让 FileResponse 在正常结束和客户端中断时都释放 MinIO 连接。"""

    def __init__(self, response):
        self.response = response

    def read(self, size):
        return self.response.read(size)

    def close(self):
        try:
            self.response.close()
        finally:
            self.response.release_conn()


def attachment_response(request, item):
    if request.GET.get("download") == "1":
        stream = attachment.storage_client().get_object(attachment.BUCKET, item.object_name)
        name = item.name.replace("\r", "").replace("\n", "")
        response = FileResponse(_AttachmentReader(stream), as_attachment=True, filename=name, content_type="application/octet-stream")
        response["X-Content-Type-Options"] = "nosniff"
    else:
        response = WebUtils.response_success({"url": attachment.download_url(item)})
    response["Cache-Control"] = "private, no-store"
    return response


@csrf_exempt
@require_POST
@api_errors
@HasPermission("ticket-View")
def presign_attachment(request):
    upload = None
    if request.content_type == "multipart/form-data":
        upload = request.FILES.get("file")
        if upload is None:
            return WebUtils.response_error(itsm_message(request, "error.view_messages.attachment_required", "请选择附件"))
        if upload.size > MAX_ATTACHMENT_SIZE:
            return WebUtils.response_error(itsm_message(request, "error.view_messages.attachment_size_limit_exceeded", "附件不得超过 20 MB"))
        payload = json.loads(request.POST.get("context", "{}"))
        if not isinstance(payload, dict):
            raise ValueError("context")
    else:
        payload = json_object(request)
    ticket = get_ticket(request, payload["ticket_id"]) if payload.get("ticket_id") else None
    if ticket is None and not has_permission(request, "ticket-Add"):
        raise PermissionError()
    if ticket and ("field" in payload or "task_id" in payload):
        from apps.itsm.services.form.validator import FormValidator
        from apps.itsm.services.ticket.service import _find_node, _normalize_perm, workflow_schema
        from apps.itsm.views.tickets import editable_task

        task = editable_task(request, ticket, payload.get("task_id"))
        permissions = _find_node(ticket.workflow_version.design, node_id=task.node_id).get("field_perm")
        validator = FormValidator(workflow_schema(ticket.workflow_version), _normalize_perm(permissions))
        key = payload.get("field")
        if not any(field.key == key and field.type == "attachment" and mode not in {"hidden", "readonly"} for field, mode in validator._fields()):
            raise PermissionError()
    name = upload.name if upload is not None else str(payload.get("filename") or "file")[:255]
    if not attachment_type_allowed(domain_of(request), name):
        return WebUtils.response_error(itsm_message(request, "error.view_messages.attachment_extension_not_allowed", "文件扩展名不在允许的附件类型中"))
    try:
        signed = store_upload(upload) if upload is not None else presign_upload(name)
    except AttachmentError as exc:
        return WebUtils.response_error(localize_itsm_exception(request, exc))
    if ticket:
        signed["receipt"] = upload_receipt(signed, ticket, request.user.username, name)
    return WebUtils.response_success(signed)
