from django.http import JsonResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action

from apps.console_mgmt.services.user_preference import PreferenceRejected, preference_visible, save_active_group, save_console_layout
from apps.core.utils.web_utils import json_failure


def _preference_rejected(exc):
    http_status = status.HTTP_401_UNAUTHORIZED if exc.reason == "unauthenticated" else status.HTTP_400_BAD_REQUEST
    return json_failure(exc.reason, status=http_status)


class UserPreferenceViewSet(viewsets.ViewSet):
    """只接受已登记的偏好。"""

    @action(detail=False, methods=["post"], url_path="active_group")
    def save_active_group(self, request):
        if not preference_visible(request):
            return json_failure("preference_hidden", status=status.HTTP_403_FORBIDDEN)
        try:
            save_active_group(request.user, request.data.get("group_id"))
        except PreferenceRejected as exc:
            return _preference_rejected(exc)
        return JsonResponse({"result": True})

    @action(detail=False, methods=["post"], url_path="console_layout")
    def save_console_layout(self, request):
        if not preference_visible(request):
            return json_failure("preference_hidden", status=status.HTTP_403_FORBIDDEN)
        try:
            save_console_layout(request.user, request.data.get("layout"))
        except PreferenceRejected as exc:
            return _preference_rejected(exc)
        return JsonResponse({"result": True})
