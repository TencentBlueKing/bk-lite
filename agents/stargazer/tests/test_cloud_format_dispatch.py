from types import SimpleNamespace

import pytest
from common.cmp.cloud_apis.cloud_constant import CloudPlatform
from common.cmp.cloud_apis.resource_apis.resource_format.common import base_format
from common.cmp.cloud_apis.resource_apis.resource_format.common.common_format import FormatResource


@pytest.fixture
def isolated_formatters():
    # 按类缓存的厂商实例不能在本组测试间串用，也不能覆盖其他测试的状态。
    classes = (FormatResource, base_format.TCEResourceFormat, base_format.AliyunResourceFormat)
    saved = {cls: cls._instance for cls in classes if "_instance" in vars(cls)}
    for cls in saved:
        del cls._instance
    try:
        yield
    finally:
        for cls in classes:
            if "_instance" in vars(cls):
                del cls._instance
        for cls, instance in saved.items():
            cls._instance = instance


@pytest.mark.parametrize(
    ("platform", "expected_class"),
    [
        (CloudPlatform.Aliyun, base_format.AliyunResourceFormat),
        (CloudPlatform.Apsara, base_format.AliyunResourceFormat),
        (CloudPlatform.QCloud, base_format.QCloudResourceFormat),
        (CloudPlatform.HuaweiCloud, base_format.HuaweicloudFormatResource),
        (CloudPlatform.VMware, base_format.VmWareResourceFormat),
        (CloudPlatform.OpenStack, base_format.OpenStackFormatResource),
        (CloudPlatform.TCE, base_format.TCEResourceFormat),
        (CloudPlatform.FusionCloud, base_format.FusionCloudFormatResource),
        (CloudPlatform.TKE_CLOUD, base_format.TKECloudResourceFormat),
        (CloudPlatform.TDSQL, base_format.TDSQLResourceFormat),
        (CloudPlatform.EasyStack, base_format.EasyStackFormatResource),
        (CloudPlatform.Cas, base_format.CasFormatResource),
        (CloudPlatform.TSF, base_format.TSFResourceFormat),
        (CloudPlatform.QingCloud, base_format.QingCloudFormatResource),
        (CloudPlatform.AmazonAws, base_format.AmazonAwsFormatResource),
        (CloudPlatform.QingCloudPrivate, base_format.QingCloudFormatResource),
    ],
)
def test_platform_dispatches_to_its_formatter(platform, expected_class, isolated_formatters):
    instance = base_format._get_format_instance(platform)
    assert type(instance) is expected_class
    if platform != CloudPlatform.TKE_CLOUD:
        assert instance.cloud_type == platform


def test_method_receives_context_and_each_qcloud_call_gets_fresh_instance():
    first = base_format.get_format_method(CloudPlatform.QCloud, "zone", region_id="region-one")
    second = base_format.get_format_method(CloudPlatform.QCloud, "zone", region_id="region-two")
    assert first.__self__ is not second.__self__
    assert first.__self__.region_id == "region-one"
    assert second.__self__.region_id == "region-two"
    zone = SimpleNamespace(Zone="zone-1", ZoneName="一区", ZoneState="AVAILABLE")
    assert first(zone)["region"] == "region-one"
    assert second(zone)["region"] == "region-two"


def test_invalid_cloud_type_preserves_errors():
    with pytest.raises(Exception, match="^cloud_type参数不能为空$"):
        base_format.get_format_method("", "zone")
    with pytest.raises(Exception, match="^传入参数unknown有误，无法找到对应云平台。请参照云平台枚举取值$"):
        base_format.get_format_method("unknown", "zone")
    with pytest.raises(AttributeError, match="^方法format_missing不存在于QCloud的格式化类中$"):
        base_format.get_format_method(CloudPlatform.QCloud, "missing")
