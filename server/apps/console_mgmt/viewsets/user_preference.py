from django.http import JsonResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action

from apps.console_mgmt.services.user_preference import PreferenceRejected, preference_visible, save_active_group


class UserPreferenceViewSet(viewsets.ViewSet):
    """只接受已登记的偏好。本期只有主动选择的组织。"""

    @action(detail=False, methods=["post"], url_path="active_group")
    def save_active_group(self, request):
        if not preference_visible(request):
            return JsonResponse({"result": False, "message": "preference_hidden"}, status=status.HTTP_403_FORBIDDEN)
        try:
            save_active_group(request.user, request.data.get("group_id"))
        except PreferenceRejected as exc:
            http_status = status.HTTP_401_UNAUTHORIZED if exc.reason == "unauthenticated" else status.HTTP_400_BAD_REQUEST
            return JsonResponse({"result": False, "message": exc.reason}, status=http_status)
        return JsonResponse({"result": True})
