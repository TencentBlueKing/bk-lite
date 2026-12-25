# -*- coding: utf-8 -*-
"""云插件格式化基础类"""
from common.cmp.cloud_apis.cloud_constant import CloudPlatform
from common.cmp.cloud_apis.resource_apis.resource_format.aliyun.aliyun_format import AliyunResourceFormat
from common.cmp.cloud_apis.resource_apis.resource_format.amazonaws.amazonaws_format import AmazonAwsFormatResource
from common.cmp.cloud_apis.resource_apis.resource_format.cas.cas_format import CasFormatResource
from common.cmp.cloud_apis.resource_apis.resource_format.easystack.easystack_format import EasyStackFormatResource
from common.cmp.cloud_apis.resource_apis.resource_format.fusioncloud.fusioncloud_format import FusionCloudFormatResource
from common.cmp.cloud_apis.resource_apis.resource_format.huaweicloud.huaweicloud_format import HuaweicloudFormatResource
from common.cmp.cloud_apis.resource_apis.resource_format.openstack.openstack_format import OpenStackFormatResource
from common.cmp.cloud_apis.resource_apis.resource_format.qcloud.qcloud_format import QCloudResourceFormat
from common.cmp.cloud_apis.resource_apis.resource_format.qingcloud.qingcloud_format import QingCloudFormatResource
from common.cmp.cloud_apis.resource_apis.resource_format.tce.tce_format import TCEResourceFormat
from common.cmp.cloud_apis.resource_apis.resource_format.tdsql.tdsql_format import TDSQLResourceFormat
from common.cmp.cloud_apis.resource_apis.resource_format.TKE_Cloud.tke_cloud_format import TKECloudResourceFormat
from common.cmp.cloud_apis.resource_apis.resource_format.tsf.tsf_format import TSFResourceFormat
from common.cmp.cloud_apis.resource_apis.resource_format.vmware.vmware_format import VmWareResourceFormat

_FORMATTERS = {
    CloudPlatform.Aliyun: AliyunResourceFormat,
    CloudPlatform.Apsara: AliyunResourceFormat,  # 结构与阿里云一致
    CloudPlatform.QCloud: QCloudResourceFormat,
    CloudPlatform.HuaweiCloud: HuaweicloudFormatResource,
    CloudPlatform.VMware: VmWareResourceFormat,
    CloudPlatform.OpenStack: OpenStackFormatResource,
    CloudPlatform.TCE: TCEResourceFormat,
    CloudPlatform.FusionCloud: FusionCloudFormatResource,
    CloudPlatform.TKE_CLOUD: TKECloudResourceFormat,
    CloudPlatform.TDSQL: TDSQLResourceFormat,
    CloudPlatform.EasyStack: EasyStackFormatResource,
    CloudPlatform.Cas: CasFormatResource,
    CloudPlatform.TSF: TSFResourceFormat,
    CloudPlatform.QingCloud: QingCloudFormatResource,
    CloudPlatform.AmazonAws: AmazonAwsFormatResource,
    CloudPlatform.QingCloudPrivate: QingCloudFormatResource,
}


def get_format_method(cloud_type, resource, **kwargs):
    """
    获取格式化方法
    Args:
        cloud_type (str): 云平台类型 取值参照云平台枚举 Aliyun
        resource (str): 资源类型名 region
        **kwargs (): 需要添加的额外参数 如region_id等（这里不要传cloud_type）

    Returns:
        function obj
    """
    instance = _get_format_instance(cloud_type, **kwargs)
    method_name = "format_{}".format(resource)
    if not hasattr(instance, method_name):
        raise AttributeError("方法{}不存在于{}的格式化类中".format(method_name, cloud_type))
    return getattr(instance, method_name)


def _get_format_instance(cloud_type, **kwargs):
    """
    获取格式化资源数据的实例
    :param kwargs:  公共数据 如region、zone等，多个资源都需要。这里保留位置备用
    :type kwargs:
    :return:
    :rtype:
    """
    if not cloud_type:
        raise Exception("cloud_type参数不能为空")
    kwargs["cloud_type"] = cloud_type
    format_class = _FORMATTERS.get(cloud_type)
    if format_class is None:
        raise Exception("传入参数{}有误，无法找到对应云平台。请参照云平台枚举取值".format(cloud_type))
    return format_class(**kwargs)
