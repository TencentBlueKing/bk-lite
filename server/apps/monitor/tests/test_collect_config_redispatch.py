"""托管行按组加锁、逐行回滚，普通行维持原有异常边界。"""

import pytest

from apps.monitor.models import CollectConfig, MonitorInstance, MonitorObject, MonitorPlugin
from apps.monitor.services import collect_config_update as update
from apps.monitor.services.collect_config_update import CollectConfigUpdateService as Service

pytestmark = pytest.mark.django_db


@pytest.fixture
def dispatch(mocker):
    obj = MonitorObject.objects.create(name="test")
    instance = MonitorInstance.objects.create(id="instance", name="sample", monitor_object=obj)
    plugin = MonitorPlugin.objects.create(name="agent", pack_content_sha256="current")
    mocker.patch.object(update, "NodeMgmt")
    mocker.patch.object(Service, "authorized_instance_ids", return_value={instance.id})
    mocker.patch.object(Service, "_ensure_missing_rows", return_value=[])
    mocker.patch.object(Service, "_restart_failed_process")
    mocker.patch.object(Service, "_rerender_one")

    def add(key, *, managed=False, edited=False):
        return CollectConfig.objects.create(
            id=key,
            config_type=key,
            monitor_instance=instance,
            monitor_plugin=plugin,
            content_hand_edited=edited,
            vault_credential_id="stored" if managed else "",
        )

    def run(**options):
        return Service._update_instances_for_plugin([instance.id], plugin, {"username": "operator"}, **options)

    return add, run


def test_managed_write_failure_rolls_back_only_its_row(dispatch, mocker):
    add, run = dispatch
    add("plain")
    add("failed", managed=True)
    add("saved", managed=True)
    logger = mocker.patch.object(update, "logger")
    calls = []

    def render(client, row, fingerprint, *, discard_hand_edited):
        calls.append(row.id)
        CollectConfig.objects.filter(id=row.id).update(applied_pack_version="touched")
        if row.id == "failed":
            raise RuntimeError("LOG_SENTINEL")

    Service._rerender_one.side_effect = render
    result = run()
    assert result == {"updated": [], "skipped": [], "failed": [{"instance_id": "instance", "config_id": "failed", "error_type": "RuntimeError"}]}
    assert set(calls[:2]) == {"failed", "saved"}
    assert calls[2:] == ["plain"]
    assert set(CollectConfig.objects.filter(applied_pack_version="touched").values_list("id", flat=True)) == {"plain", "saved"}
    Service._restart_failed_process.assert_called_once()
    logger.warning.assert_called_once_with(
        "event=collect_config_update_item_failed config_id=%s instance_id=%s failed_stage=rerender error_type=%s",
        "failed",
        "instance",
        "RuntimeError",
    )
    template, *args = logger.warning.call_args.args
    assert (
        template % tuple(args)
        == "event=collect_config_update_item_failed config_id=failed instance_id=instance failed_stage=rerender error_type=RuntimeError"
    )
    assert "LOG_SENTINEL" not in str(logger.method_calls)
    logger.exception.assert_not_called()


@pytest.mark.parametrize("managed", [False, True])
def test_edited_requires_explicit_overwrite(dispatch, managed):
    add, run = dispatch
    add("edited", managed=managed, edited=True)
    assert run()["skipped"] == [{"instance_id": "instance", "reason": "hand_edited"}]
    Service._rerender_one.assert_not_called()
    assert run(force_redispatch=True)["updated"] == ["instance"]
    assert Service._rerender_one.call_args.kwargs == {"discard_hand_edited": True}
    Service._rerender_one.side_effect = update.HandEditedCollectConfigError()
    assert run(discard_hand_edited=True)["skipped"] == [{"instance_id": "instance", "reason": "hand_edited"}]


@pytest.mark.parametrize("managed", [False, True])
def test_validation_exception_boundary(dispatch, managed, mocker):
    add, run = dispatch
    add("row", managed=managed)
    error = ValueError("invalid")
    mocker.patch.object(update, "is_config_hand_edited", side_effect=error)
    if managed:
        assert run()["failed"] == [{"instance_id": "instance", "config_id": "row", "error_type": "ValueError"}]
    else:
        with pytest.raises(ValueError) as caught:
            run()
        assert caught.value is error
    Service._rerender_one.assert_not_called()
    Service._restart_failed_process.assert_not_called()
