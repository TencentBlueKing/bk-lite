from aliyunsdkecs.request.v20140526 import (
    CreateDiskRequest,
    DescribeAvailableResourceRequest,
    DescribeImagesRequest,
    DescribeInstancesRequest,
    DescribeResourcesModificationRequest,
)
from aliyunsdkvpc.request.v20160428 import (
    DescribeRouteTableListRequest,
    DescribeVpcsRequest,
    DescribeVSwitchesRequest,
)


# 两个驱动共用字段名，但必填校验、SDK 写入顺序和出方向的所有者字段不同。
RULE_KEY = ("IpProtocol", "SecurityGroupId", "PortRange")
_SOURCE = ("SourceGroupId", "SourceGroupOwnerId", "SourceGroupOwnerAccount", "SourceCidrIp", "Ipv6SourceCidrIp", "SourcePortRange")
_DESTINATION = ("DestCidrIp", "Ipv6DestCidrIp")
_OPTIONS = ("Policy", "Priority", "NicType", "ClientToken", "Description")
_EGRESS_FIELDS = _DESTINATION + ("SourceCidrIp", "Ipv6SourceCidrIp", "SourcePortRange") + _OPTIONS

INGRESS_SOURCE_FIRST = _SOURCE + _DESTINATION + _OPTIONS
INGRESS_DESTINATION_FIRST = _DESTINATION + _SOURCE + _OPTIONS
ALIYUN_EGRESS = ("DestGroupId", "DestGroupOwnerId", "DestGroupOwnerAccount") + _EGRESS_FIELDS
APSARA_EGRESS = ("DestGroupId", "SourceGroupOwnerId", "SourceGroupOwnerAccount") + _EGRESS_FIELDS


def set_optional_params(request, list_param, kwargs):
    """
    设置request的非必选请求参数
    :param request: 云接口对应请求实例
    :param list_param: 需设置的请求参数
    :param kwargs: 传入参数
    :return:
    """
    for name in list_param:
        if name in kwargs:
            value = kwargs[name]
            getattr(request, "set_" + name)(int(value) if isinstance(value, int) else value)
    return request


def set_vm_info_params(**kwargs):
    """
    设置实例信息参数
    :param kwargs:
    :return:
    """
    if kwargs.get("request"):
        request = kwargs["request"]
    else:
        request = DescribeInstancesRequest.DescribeInstancesRequest()
    list_optional_params = [
        "VpcId",
        "VSwitchId",
        "VSwitchId",
        "InstanceType",
        "InstanceTypeFamily",
        "InstanceNetworkType",
        "PrivateIpAddresses",
        "ZoneId",
        "PublicIpAddresses",
        "InnerIpAddresses",
        "InstanceChargeType",
        "SecurityGroupId",
        "InternetChargeType",
        "InstanceName",
        "ImageId",
        "Tag.1.Key",
        "Tag.1.Value",
        "Tag.2.Key",
        "Tag.2.Value",
        "Status",
        "PageNumber",
        "PageSize",
    ]
    request = set_optional_params(request, list_optional_params, kwargs)
    request.set_accept_format("json")
    return request


def set_available_vm_params(**kwargs):
    """
    查询升级和降配实例规格或者系统盘时，某一可用区的可用资源信息
    :param kwargs:
    :return:
    """
    if "ResourceId" in kwargs:
        request = DescribeResourcesModificationRequest.DescribeResourcesModificationRequest()
        request.set_DestinationResource(kwargs["DestinationResource"])
        request.set_ResourceId(kwargs["ResourceId"])
    else:
        request = DescribeAvailableResourceRequest.DescribeAvailableResourceRequest()
        request.set_DestinationResource("InstanceType")
        if kwargs.get("ZoneId", None):
            request.set_ZoneId(kwargs["ZoneId"])
    request.set_Cores(kwargs["Cores"])
    request.set_Memory(kwargs["Memory"])
    request.set_accept_format("json")
    return request


def set_snapshot_info_params(**kwargs):
    """
    设置快照信息参数
    :param kwargs:
    :return:
    """
    if kwargs.get("request"):
        request = kwargs["request"]
    else:
        request = DescribeInstancesRequest.DescribeInstancesRequest()
    list_optional_params = [
        "InstanceId",
        "DiskId",
        "SnapshotLinkId",
        "SnapshotIds",
        "Status",
        "Usage",
        "SourceDiskType",
        "ResourceGroupId",
        "KMSKeyId",
        "Filter.1.Key",
        "Filter.2.Key",
        "Filter.1.Value",
        "Filter.2.Value",
        "Tags",
        "Encrypted",
        "DryRun",
    ]  # 可选参数列表
    request = set_optional_params(request, list_optional_params, kwargs)
    request.set_accept_format("json")
    return request


def set_template_info_params(**kwargs):
    """
    设置镜像信息参数
    :param kwargs:
    :return:
    """
    request = kwargs.get("request", "")
    request = request or DescribeImagesRequest.DescribeImagesRequest()
    list_optional_params = [
        "Status",
        "Status",
        "ImageName",
        "ImageOwnerAlias",
        "Usage",
        "Tag.1.Key",
        "Tag.1.Value",
        "Tag.2.Key",
        "Tag.2.Value",
        "PageNumber",
        "PageSize",
    ]
    request = set_optional_params(request, list_optional_params, kwargs)
    request.set_accept_format("json")
    return request


def set_datastore_info_params(request, **kwargs):
    """
    设置云盘信息参数
    :param kwargs:
    :return:
    """
    list_optional_params = [
        "Encrypted",
        "ZoneId",
        "DiskIds",
        "InstanceId",
        "DiskType",
        "Category",
        "Status",
        "SnapshotId",
        "DiskName",
        "Portable",
        "DeleteWithInstance",
        "DeleteAutoSnapshot",
        "EnableAutoSnapshot",
        "DiskChargeType",
        "Tag.1.Key",
        "Tag.1.Value",
        "Tag.2.Key",
        "Tag.2.Value",
        "PageNumber",
        "PageSize",
    ]
    request = set_optional_params(request, list_optional_params, kwargs)
    return request


def set_create_disk_params(**kwargs):
    """设置阿里云磁盘创建参数
    下边二选一
        ZoneId：可用区id 付费类型是按需付费  (required)  现在只做按量付费即必有zone_id
        InstanceId (str): 关联实例id 和zoneId有且仅有1个，付费类型只能是包年包月 (required)
    DiskName: 名称 (optional)
    Size: 容量  (optional)
    DiskCategory: 数据盘种类 (optional)
    Description: 数据盘描述  (optional)

    """
    request = CreateDiskRequest.CreateDiskRequest()
    request.set_ZoneId(kwargs["ZoneId"])
    # request.set_InstanceId(kwargs["InstanceId"])
    list_optional_params = ["DiskCategory", "Size", "DiskName", "Encrypted", "Description"]
    request = set_optional_params(request, list_optional_params, kwargs)
    request.set_accept_format("json")
    return request


def set_vpc_info_params(**kwargs):
    """
    设置专有网路信息参数
    :param kwargs:
    :return:
    """
    request = kwargs.pop("request", "") or DescribeVpcsRequest.DescribeVpcsRequest()
    list_optional_params = ["VpcId", "VpcName", "IsDefault", "PageNumber", "PageSize"]
    request = set_optional_params(request, list_optional_params, kwargs)
    request.set_accept_format("json")
    return request


def set_switch_info_params(**kwargs):
    """
    设置交换机信息参数
    :param kwargs:
    :return:
    """
    request = kwargs.pop("request", "") or DescribeVSwitchesRequest.DescribeVSwitchesRequest()
    list_optional_params = ["VpcId", "VSwitchId", "ZoneId", "PageNumber", "PageSize"]
    request = set_optional_params(request, list_optional_params, kwargs)
    request.set_accept_format("json")
    return request


def set_route_table(**kwargs):
    """
    设置路由表参数
    :return:
    """
    request = kwargs.get("request", "")
    request = request or DescribeRouteTableListRequest.DescribeRouteTableListRequest()
    list_optional_params = [
        "RouterType",
        "RouterId",
        "VpcId",
        "RouteTableId",
        "RouteTableName",
        "PageNumber",
        "PageSize",
        "ResourceGroupId",
        "RegionId",
    ]
    request = set_optional_params(request, list_optional_params, kwargs)
    request.set_accept_format("json")
    return request


def set_security_groups_info_params(request, **kwargs):
    """
    设置安全组信息参数
    :param kwargs:
    :return:
    """
    list_optional_params = [
        "VpcId",
        "Tag.1.Key",
        "Tag.1.Value",
        "Tag.2.Key",
        "Tag.2.Value",
        "PageNumber",
        "PageSize",
        "SecurityGroupIds",
        "SecurityGroupName",
        "NetworkType",
        "SecurityGroupId",
        "ResourceGroupId",
    ]
    request = set_optional_params(request, list_optional_params, kwargs)
    return request
