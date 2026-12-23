import json

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from apps.opspilot.services.caller_identity import CallerIdentityError, capture_caller_identity
from apps.opspilot.services.chat_attachment_service import ChatAttachmentError
from apps.opspilot.services.conversation_runs import RunConflict, handle_command

MAX_COMMAND_BYTES = 4 * 1024 * 1024


def _error(status, message):
    return JsonResponse({"result": False, "message": message}, status=status)


@require_POST
def conversation_runs(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated or not user.is_active or getattr(request, "api_pass", False):
        return _error(403, "请使用当前用户登录态")
    if len(request.body) > MAX_COMMAND_BYTES:
        return _error(413, "消息和上下文过大")
    try:
        identity = capture_caller_identity(request, user)
        command = json.loads(request.body)
        if not isinstance(command, dict):
            return _error(400, "请求格式无效")
        result = handle_command(user, identity, command)
    except (PermissionDenied, CallerIdentityError):
        return _error(403, "无权访问会话")
    except ObjectDoesNotExist:
        return _error(404, "会话或消息不存在")
    except RunConflict as exc:
        return _error(409, str(exc))
    except ChatAttachmentError as exc:
        return _error(exc.status, exc.message)
    except (ValueError, RecursionError, OverflowError):
        return _error(400, "请求参数无效，请检查消息和上下文")
    return JsonResponse({"result": True, "data": result})
