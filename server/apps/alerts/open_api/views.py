from apps.core.openapi.secret_views import APISecretRequired, SecretAPIView, open_api_success

from .auth import AlertsOpenAPIContext
from .errors import AlertsOpenAPIError
from .services import ALLOWED_ACTIONS, AlertsOpenAPIService


class AlertsOpenAPIView(SecretAPIView):
    permission_classes = [APISecretRequired]
    context_class = AlertsOpenAPIContext

    def service(self, request):
        return AlertsOpenAPIService(AlertsOpenAPIContext.from_request(request))


class OpenAlertListView(AlertsOpenAPIView):
    def get(self, request):
        return open_api_success(self.service(request).list_alerts(request.query_params))


class OpenAlertDetailView(AlertsOpenAPIView):
    def get(self, request, alert_id):
        return open_api_success(self.service(request).get_alert(alert_id))


class OpenAlertEventsView(AlertsOpenAPIView):
    def get(self, request, alert_id):
        return open_api_success(
            self.service(request).list_alert_events(alert_id, request.query_params)
        )


class OpenAlertActionView(AlertsOpenAPIView):
    def post(self, request, alert_id, action):
        if action not in ALLOWED_ACTIONS:
            raise AlertsOpenAPIError("alerts.validation.failed", f"不支持的操作: {action}", 400)
        return open_api_success(
            self.service(request).operate_alert(alert_id, action, request.data)
        )


class OpenAlertBatchActionView(AlertsOpenAPIView):
    def post(self, request, action):
        if action not in ALLOWED_ACTIONS:
            raise AlertsOpenAPIError("alerts.validation.failed", f"不支持的操作: {action}", 400)
        return open_api_success(
            self.service(request).operate_alerts_batch(action, request.data)
        )
