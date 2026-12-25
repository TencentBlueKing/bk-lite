import pytest

from apps.cmdb.collection.plugins.community.cloud.aliyun import AliyunAccountCollectionPlugin
from apps.cmdb.collection.plugins.community.cloud.hwcloud import HwCloudCollectionPlugin
from apps.cmdb.collection.plugins.community.cloud.qcloud import QCloudCollectionPlugin
from apps.cmdb.collection.plugins.community.cloud.volcengine import VolcengineAccountCollectionPlugin

pytestmark = pytest.mark.unit


def _metric_model_ids(plugin):
    suffix = "_info_gauge"
    aliases = getattr(plugin, "MODEL_ID_ALIASES", {})
    return {
        aliases.get(metric_name.removesuffix(suffix), metric_name.removesuffix(suffix))
        for metric_name in plugin.metric_names
        if metric_name.endswith(suffix)
    }


@pytest.mark.parametrize(
    "plugin",
    [
        AliyunAccountCollectionPlugin,
        QCloudCollectionPlugin,
        HwCloudCollectionPlugin,
        VolcengineAccountCollectionPlugin,
    ],
)
def test_every_public_cloud_collected_object_has_a_field_mapping(plugin):
    assert set(plugin.field_mappings) == _metric_model_ids(plugin)


@pytest.mark.parametrize(
    "plugin", [AliyunAccountCollectionPlugin, QCloudCollectionPlugin, HwCloudCollectionPlugin, VolcengineAccountCollectionPlugin]
)
def test_cloud_field_binding_is_local_to_account(plugin):
    first = plugin("first", 1, 10)
    second = plugin("second", 2, 20)
    first_fields = first.model_field_mapping
    second_fields = second.model_field_mapping

    for model_id, definition in plugin.field_mappings.items():
        assert list(first_fields[model_id]) == list(second_fields[model_id]) == list(definition)
        assert first_fields[model_id] is not second_fields[model_id]
        if "assos" in definition:
            assert first_fields[model_id]["assos"].__self__ is first
            assert second_fields[model_id]["assos"].__self__ is second
