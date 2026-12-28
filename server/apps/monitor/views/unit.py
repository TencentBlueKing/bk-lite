"""
单位管理相关视图
"""

from rest_framework import viewsets
from rest_framework.decorators import action

from apps.core.logger import monitor_logger as logger
from apps.core.utils.web_utils import WebUtils
from apps.monitor.constants.unit_converter import UnitConverterConstants
from apps.monitor.serializers.unit import UnitSerializer, UnitSystemSerializer
from apps.monitor.utils.unit_converter import UnitConverter


class UnitViewSet(viewsets.ViewSet):
    """
    单位管理视图集

    提供单位列表查询功能，用于前端配置指标时选择单位
    """

    @action(methods=['GET'], detail=False, url_path='list')
    def list_units(self, request):
        """获取所有单位列表"""
        try:
            units = UnitConverter.get_all_units()
            serializer = UnitSerializer(units, many=True)
            return WebUtils.response_success(serializer.data)
        except Exception as e:
            logger.error(f"获取单位列表失败: {e}")
            return WebUtils.response_error(f"获取单位列表失败: {str(e)}")

    @action(methods=['GET'], detail=False, url_path='by_system')
    def list_by_system(self, request):
        """按体系获取单位列表"""
        try:
            system_name = request.query_params.get('system')

            if system_name:
                # 返回指定体系的单位
                units = UnitConverter.get_units_by_system(system_name)
                serializer = UnitSerializer(units, many=True)
                return WebUtils.response_success(serializer.data)

            result = [
                {
                    "system_name": system,
                    "system_description": UnitConverterConstants.SYSTEM_DESCRIPTIONS.get(system, system),
                    "units": units,
                }
                for system, units in UnitConverter.get_units_by_system().items()
            ]
            serializer = UnitSystemSerializer(result, many=True)
            return WebUtils.response_success(serializer.data)

        except Exception as e:
            logger.error(f"按体系获取单位失败: {e}")
            return WebUtils.response_error(f"按体系获取单位失败: {str(e)}")

