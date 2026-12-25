"""父子配置批量授权保持输入顺序，部分越权时整批拒绝。"""

import pytest

from apps.node_mgmt.models import ChildConfig, CloudRegion, Collector, CollectorConfiguration
from apps.node_mgmt.utils import permission


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("model", "authorize", "query"),
    [
        (CollectorConfiguration, permission.authorize_collector_configuration_ids, "get_authorized_collector_configuration_queryset"),
        (CollectorConfiguration, permission.authorize_mutable_collector_configuration_ids, "get_mutable_collector_configuration_queryset"),
        (ChildConfig, permission.authorize_child_config_ids, "get_authorized_child_config_queryset"),
        (ChildConfig, permission.authorize_mutable_child_config_ids, "get_mutable_child_config_queryset"),
    ],
)
def test_batch_scope_preserves_duplicates_and_rejects_partial_access(model, authorize, query, mocker):
    region = CloudRegion.objects.create(name="test")
    collector = Collector.objects.create(id="probe", name="probe")
    for key in ("1", "2", "3"):
        config = CollectorConfiguration.objects.create(id=key, name=key, cloud_region=region, collector=collector)
        ChildConfig.objects.create(id=key, collector_config=config, content="private")
    scope = mocker.patch.object(permission, query, return_value=model.objects.filter(id__in=["1", "2"]))

    request = object()
    data, error = authorize(request, [1, "missing"])
    assert data is None and error.status_code == 400
    scope.assert_not_called()
    data, error = authorize(request, [1, 3])
    assert data is None and error.status_code == 403
    data, error = authorize(request, [2, "1", 2])
    assert not error and [item.pk for item in data] == ["2", "1", "2"]
    assert all(not item.get_deferred_fields() for item in data)
