# -- coding: utf-8 --
# @File: app_topo_layer.py
from rest_framework import status
from rest_framework.decorators import action

from apps.cmdb.models.app_topo_layer import CmdbAppTopoLayer
from apps.cmdb.services import app_topo_layer_config as layer_service
from apps.cmdb.utils.base import get_current_team_from_request
from apps.core.decorators.api_permission import HasPermission
from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.utils.viewset_utils import AuthViewSet
from apps.core.utils.web_utils import WebUtils


class AppTopoLayerViewSet(AuthViewSet):
    queryset = CmdbAppTopoLayer.objects.all()
    ORGANIZATION_FIELD = "team"

    def _team(self, request) -> int:
        return get_current_team_from_request(request)

    @HasPermission("model_management-View")
    def list(self, request):
        try:
            return WebUtils.response_success(layer_service.list_layers(self._team(request)))
        except BaseAppException as e:
            return WebUtils.response_error(e.message, status_code=status.HTTP_400_BAD_REQUEST)

    @HasPermission("model_management-Edit Model")
    def create(self, request):
        try:
            result = layer_service.create_layer(self._team(request), request.data, operator=request.user.username)
            return WebUtils.response_success(result)
        except BaseAppException as e:
            return WebUtils.response_error(e.message, status_code=status.HTTP_400_BAD_REQUEST)

    @HasPermission("model_management-Edit Model")
    def update(self, request, pk: str):
        try:
            result = layer_service.update_layer(self._team(request), pk, request.data, operator=request.user.username)
            return WebUtils.response_success(result)
        except BaseAppException as e:
            code = status.HTTP_404_NOT_FOUND if "不存在" in e.message else status.HTTP_400_BAD_REQUEST
            return WebUtils.response_error(e.message, status_code=code)

    @HasPermission("model_management-Edit Model")
    def destroy(self, request, pk: str):
        try:
            layer_service.delete_layer(self._team(request), pk, operator=request.user.username)
            return WebUtils.response_success({"message": "删除成功"})
        except BaseAppException as e:
            code = status.HTTP_404_NOT_FOUND if "不存在" in e.message else status.HTTP_400_BAD_REQUEST
            return WebUtils.response_error(e.message, status_code=code)

    @HasPermission("model_management-Edit Model")
    @action(detail=False, methods=["post"], url_path="reorder")
    def reorder(self, request):
        try:
            result = layer_service.reorder_layers(self._team(request), request.data.get("ordered_ids"), operator=request.user.username)
            return WebUtils.response_success(result)
        except BaseAppException as e:
            return WebUtils.response_error(e.message, status_code=status.HTTP_400_BAD_REQUEST)
