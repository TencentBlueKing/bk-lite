"""RegionService 真实行为测试：环境变量解码/缓存、代理地址同步、初始化复制、部署脚本。

仅 mock 真实外部边界（requests.post webhook、AESCryptor 解密、cache）。
其余断言真实 DB 副作用与返回值。
"""
import json
import logging
from unittest.mock import MagicMock, patch

import pytest
import requests

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.node_mgmt.constants.cloudregion_service import CloudRegionServiceConstants
from apps.node_mgmt.constants.database import CloudRegionConstants, EnvVariableConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models import SidecarEnv
from apps.node_mgmt.models.cloud_region import CloudRegion, CloudRegionService
from apps.node_mgmt.services.cloudregion import RegionService
from config.components.nats import NATS_NAMESPACE


# --------------------------------------------------------------------------- #
# get_region_service_instance_id
# --------------------------------------------------------------------------- #
def test_region_service_instance_id_nats_executor_returns_region_name():
    assert RegionService.get_region_service_instance_id("region-a", CloudRegionServiceConstants.NATS_EXECUTOR_SERVICE_NAME) == "region-a"


def test_region_service_instance_id_stargazer_appends_suffix():
    assert RegionService.get_region_service_instance_id("region-a", CloudRegionServiceConstants.STARGAZER_SERVICE_NAME) == "region-a_stargazer"


def test_region_service_instance_id_unsupported_raises():
    with pytest.raises(BaseAppException) as exc:
        RegionService.get_region_service_instance_id("region-a", "unknown-service")
    assert "Unsupported cloud region service" in str(exc.value)


# --------------------------------------------------------------------------- #
# _decode_env_rows / get_cloud_region_envconfig
# --------------------------------------------------------------------------- #
def test_decode_env_rows_decodes_secret_and_filters_keys():
    rows = [
        {"key": "PLAIN", "value": "v1", "type": "str"},
        {"key": "SECRET", "value": "enc", "type": "secret"},
        {"key": "OTHER", "value": "v3", "type": "str"},
    ]
    with patch("apps.node_mgmt.services.cloudregion.AESCryptor") as aes_cls:
        aes_cls.return_value.decode.return_value = "decoded"
        result = RegionService._decode_env_rows(rows, keys=["PLAIN", "SECRET"])

    assert result == {"PLAIN": "v1", "SECRET": "decoded"}
    assert "OTHER" not in result


def test_decode_env_rows_secret_decode_failure_falls_back_to_raw():
    rows = [{"key": "SECRET", "value": "broken", "type": "secret"}]
    with patch("apps.node_mgmt.services.cloudregion.AESCryptor") as aes_cls:
        aes_cls.return_value.decode.side_effect = ValueError("bad")
        result = RegionService._decode_env_rows(rows)
    assert result == {"SECRET": "broken"}


@pytest.mark.django_db
def test_get_cloud_region_env_rows_reads_db_and_caches():
    region = CloudRegion.objects.create(name="cr-cache")
    SidecarEnv.objects.create(cloud_region=region, key="K1", value="V1", type="str")
    with patch("apps.node_mgmt.services.cloudregion.cache") as cache_mock:
        cache_mock.get.return_value = None
        rows = RegionService._get_cloud_region_env_rows(region.id)
        assert rows == [{"key": "K1", "value": "V1", "type": "str"}]
        cache_mock.set.assert_called_once()


@pytest.mark.django_db
def test_get_cloud_region_env_rows_returns_cached_value():
    with patch("apps.node_mgmt.services.cloudregion.cache") as cache_mock:
        cache_mock.get.return_value = [{"key": "CACHED", "value": "X", "type": "str"}]
        rows = RegionService._get_cloud_region_env_rows(999)
    assert rows == [{"key": "CACHED", "value": "X", "type": "str"}]


@pytest.mark.django_db
def test_get_cloud_region_envconfig_combines_rows_and_decode():
    region = CloudRegion.objects.create(name="cr-envcfg")
    SidecarEnv.objects.create(cloud_region=region, key="A", value="1", type="str")
    with patch("apps.node_mgmt.services.cloudregion.cache") as cache_mock:
        cache_mock.get.return_value = None
        result = RegionService.get_cloud_region_envconfig(region.id)
    assert result == {"A": "1"}


# --------------------------------------------------------------------------- #
# _extract_default_address / _replace_address
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "value,expected",
    [
        ("https://10.10.41.149:443", "10.10.41.149"),
        ("10.10.41.149:4223", "10.10.41.149"),
        ("https://api.example.com:443", "api.example.com"),
        ("https://[2001:db8::1]:443", "[2001:db8::1]"),
    ],
)
def test_extract_default_address(value, expected):
    assert RegionService._extract_default_address(value) == expected


def test_replace_address_basic_and_empty_guards():
    assert RegionService._replace_address("https://10.0.0.1:443", "10.0.0.1", "host.local") == "https://host.local:443"
    # 空地址直接返回原值
    assert RegionService._replace_address("v", "", "new") == "v"
    assert RegionService._replace_address("v", "old", "") == "v"


# --------------------------------------------------------------------------- #
# _sync_proxy_address_env_var
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_sync_proxy_address_env_var_creates_when_missing():
    region = CloudRegion.objects.create(name="cr-proxy-create", proxy_address="1.2.3.4")
    count = RegionService._sync_proxy_address_env_var(region.id, "1.2.3.4")
    assert count == 1
    env = SidecarEnv.objects.get(cloud_region=region, key=EnvVariableConstants.PROXY_ADDRESS_KEY)
    assert env.value == "1.2.3.4"
    assert env.is_pre is False


@pytest.mark.django_db
def test_sync_proxy_address_env_var_updates_changed_value():
    region = CloudRegion.objects.create(name="cr-proxy-update")
    SidecarEnv.objects.create(
        cloud_region=region,
        key=EnvVariableConstants.PROXY_ADDRESS_KEY,
        value="old",
        type="secret",
        is_pre=True,
        description="",
    )
    count = RegionService._sync_proxy_address_env_var(region.id, "new-addr")
    assert count == 1
    env = SidecarEnv.objects.get(cloud_region=region, key=EnvVariableConstants.PROXY_ADDRESS_KEY)
    assert env.value == "new-addr"
    assert env.type == EnvVariableConstants.TYPE_NORMAL
    assert env.is_pre is False
    assert env.description


@pytest.mark.django_db
def test_sync_proxy_address_env_var_no_change_returns_zero():
    region = CloudRegion.objects.create(name="cr-proxy-nochange")
    SidecarEnv.objects.create(
        cloud_region=region,
        key=EnvVariableConstants.PROXY_ADDRESS_KEY,
        value="same",
        type=EnvVariableConstants.TYPE_NORMAL,
        is_pre=False,
        description="云区域代理地址",
    )
    assert RegionService._sync_proxy_address_env_var(region.id, "same") == 0


# --------------------------------------------------------------------------- #
# _get_default_proxy_address
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_get_default_proxy_address_extracts_from_default_region():
    region = CloudRegion.objects.create(id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID, name="default-region-x")
    SidecarEnv.objects.create(
        cloud_region=region,
        key=NodeConstants.SERVER_URL_KEY,
        value="https://10.0.0.9:443",
        type="str",
        is_pre=True,
    )
    assert RegionService._get_default_proxy_address() == "10.0.0.9"


@pytest.mark.django_db
def test_get_default_proxy_address_returns_none_when_no_env():
    SidecarEnv.objects.filter(
        cloud_region_id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
        key=NodeConstants.SERVER_URL_KEY,
    ).delete()
    assert RegionService._get_default_proxy_address() is None


# --------------------------------------------------------------------------- #
# _sync_proxy_address_replace_env_vars
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_sync_proxy_address_replace_env_vars_updates_matching_keys():
    region = CloudRegion.objects.create(name="cr-replace")
    SidecarEnv.objects.create(
        cloud_region=region,
        key=NodeConstants.SERVER_URL_KEY,
        value="https://1.1.1.1:443",
        type="str",
    )
    updated = RegionService._sync_proxy_address_replace_env_vars(
        cloud_region_id=region.id,
        old_proxy_address="1.1.1.1",
        new_proxy_address="2.2.2.2",
        default_proxy_address="0.0.0.0",
    )
    assert updated == 1
    env = SidecarEnv.objects.get(cloud_region=region, key=NodeConstants.SERVER_URL_KEY)
    assert env.value == "https://2.2.2.2:443"


@pytest.mark.django_db
def test_sync_proxy_address_replace_env_vars_same_address_noop():
    region = CloudRegion.objects.create(name="cr-replace-same")
    updated = RegionService._sync_proxy_address_replace_env_vars(
        cloud_region_id=region.id,
        old_proxy_address="x",
        new_proxy_address="x",
        default_proxy_address="d",
    )
    assert updated == 0


@pytest.mark.django_db
def test_sync_proxy_address_replace_env_vars_no_default_returns_zero():
    region = CloudRegion.objects.create(name="cr-replace-nodefault")
    updated = RegionService._sync_proxy_address_replace_env_vars(
        cloud_region_id=region.id,
        old_proxy_address="",
        new_proxy_address="",
        default_proxy_address=None,
    )
    assert updated == 0


# --------------------------------------------------------------------------- #
# init_env_vars
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_init_env_vars_region_not_found_returns_zero():
    assert RegionService.init_env_vars(123456) == 0


@pytest.mark.django_db
def test_init_env_vars_copies_default_and_replaces_addresses(
    django_capture_on_commit_callbacks,
):
    default_region = CloudRegion.objects.create(id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID, name="default-init")
    SidecarEnv.objects.create(
        cloud_region=default_region,
        key=NodeConstants.SERVER_URL_KEY,
        value="https://10.0.0.1:443",
        type="str",
        is_pre=True,
    )
    SidecarEnv.objects.create(
        cloud_region=default_region,
        key="PLAIN_VAR",
        value="plain",
        type="str",
        is_pre=True,
    )
    new_region = CloudRegion.objects.create(name="new-init", proxy_address="9.9.9.9")
    with patch("apps.node_mgmt.services.cloudregion.invalidate_sidecar_env_cache") as inv, django_capture_on_commit_callbacks(execute=True):
        created = RegionService.init_env_vars(new_region.id)
    assert created >= 2
    inv.assert_called_once()
    server_env = SidecarEnv.objects.get(cloud_region=new_region, key=NodeConstants.SERVER_URL_KEY)
    assert server_env.value == "https://9.9.9.9:443"
    assert server_env.is_pre is False


@pytest.mark.django_db
def test_init_env_vars_no_default_vars_only_syncs_proxy():
    SidecarEnv.objects.filter(cloud_region_id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID).delete()
    new_region = CloudRegion.objects.create(name="new-init-empty", proxy_address="3.3.3.3")
    created = RegionService.init_env_vars(new_region.id)
    # 仅创建了 PROXY_ADDRESS 一条
    assert created == 1
    assert SidecarEnv.objects.filter(cloud_region=new_region, key=EnvVariableConstants.PROXY_ADDRESS_KEY).exists()


# --------------------------------------------------------------------------- #
# update_env_vars_on_proxy_change
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_update_env_vars_on_proxy_change_delegates_to_sync():
    region = CloudRegion.objects.create(name="cr-update-proxy")
    with patch.object(RegionService, "sync_proxy_related_env_vars", return_value=5) as m:
        result = RegionService.update_env_vars_on_proxy_change(region.id, "old", "new")
    assert result == 5
    m.assert_called_once()


@pytest.mark.django_db
def test_update_env_vars_on_proxy_change_swallows_exception():
    with patch.object(RegionService, "sync_proxy_related_env_vars", side_effect=RuntimeError("boom")):
        assert RegionService.update_env_vars_on_proxy_change(1, "a", "b") == 0


# --------------------------------------------------------------------------- #
# get_deploy_script
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_get_deploy_script_invalid_cloud_region_id_raises():
    with pytest.raises(BaseAppException) as exc:
        RegionService.get_deploy_script({"cloud_region_id": "not-int"})
    assert "Invalid cloud_region_id" in str(exc.value)


@pytest.mark.django_db
def test_get_deploy_script_region_not_found_raises():
    with pytest.raises(BaseAppException) as exc:
        RegionService.get_deploy_script({"cloud_region_id": 777777})
    assert "Cloud region not found" in str(exc.value)


HUB_NODE_SERVER_URL = "https://hub.example:8443"
HUB_NATS_SERVERS = "tls://hub.example:4222"


def _ensure_hub_env():
    """默认云区域保存平台中心地址；必须先于自定义区域创建，避免抢占 id=1。"""
    region, _ = CloudRegion.objects.update_or_create(
        id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
        defaults={"name": "default", "proxy_address": "127.0.0.1"},
    )
    for key, value in (
        (NodeConstants.SERVER_URL_KEY, HUB_NODE_SERVER_URL),
        (NodeConstants.NATS_SERVERS_KEY, HUB_NATS_SERVERS),
    ):
        SidecarEnv.objects.update_or_create(
            cloud_region=region,
            key=key,
            defaults={"value": value, "type": "str", "is_pre": True},
        )
    return region


def _create_custom_region(**kwargs):
    kwargs.setdefault("id", CloudRegionConstants.DEFAULT_CLOUD_REGION_ID + 1)
    return CloudRegion.objects.create(**kwargs)


def _build_complete_env(region_id):
    base = {
        "WEBHOOK_SERVER_URL": "https://webhook.local",
        "NODE_SERVER_URL": "https://node.local",
        "NATS_SERVERS": "nats://nats.local:4222",
        "NATS_USERNAME": "admin",
        NodeConstants.NATS_PASSWORD_KEY: "natspass",
    }
    for k, v in base.items():
        SidecarEnv.objects.create(cloud_region_id=region_id, key=k, value=v, type="str")


@pytest.mark.django_db
def test_get_deploy_script_missing_webhook_url_raises():
    region = _create_custom_region(name="cr-deploy-nowebhook", proxy_address="5.5.5.5")
    with patch("apps.node_mgmt.services.cloudregion.os.getenv", return_value=None):
        with pytest.raises(BaseAppException) as exc:
            RegionService.get_deploy_script({"cloud_region_id": region.id})
    assert "Webhook configuration missing" in str(exc.value)


@pytest.mark.django_db
def test_get_deploy_script_missing_required_vars_raises():
    region = _create_custom_region(name="cr-deploy-incomplete", proxy_address="5.5.5.5")
    SidecarEnv.objects.create(cloud_region=region, key="WEBHOOK_SERVER_URL", value="https://wh", type="str")

    def fake_getenv(key, default=None):
        return {"NATS_ADMIN_USERNAME": "u", "NATS_ADMIN_PASSWORD": "p"}.get(key, default)

    with patch("apps.node_mgmt.services.cloudregion.os.getenv", side_effect=fake_getenv):
        with pytest.raises(BaseAppException) as exc:
            RegionService.get_deploy_script({"cloud_region_id": region.id})
    assert "environment configuration is incomplete" in str(exc.value)


@pytest.mark.django_db
def test_get_deploy_script_success_calls_webhook_and_returns_script():
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-ok", proxy_address="6.6.6.6")
    _build_complete_env(region.id)

    def fake_getenv(key, default=None):
        return {"NATS_ADMIN_USERNAME": "u", "NATS_ADMIN_PASSWORD": "p"}.get(key, default)

    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {"status": "success", "install_script": "echo hello"}

    with patch("apps.node_mgmt.services.cloudregion.os.getenv", side_effect=fake_getenv), patch(
        "apps.node_mgmt.services.cloudregion.requests.post", return_value=response
    ) as post_mock, patch("apps.node_mgmt.services.cloudregion.generate_node_token", return_value="tok"):
        script = RegionService.get_deploy_script({"cloud_region_id": region.id})

    assert script == "echo hello"
    called_url = post_mock.call_args.args[0]
    assert called_url == "https://webhook.local/infra/proxy"
    webhook_payload = post_mock.call_args.kwargs["json"]
    assert webhook_payload["server_url"] == HUB_NODE_SERVER_URL
    assert webhook_payload["nats_url"] == HUB_NATS_SERVERS
    assert webhook_payload["apm_nats_username"] == f"apm_region_{region.id}"
    assert len(webhook_payload["apm_nats_password"]) == 32


@pytest.mark.django_db
def test_get_deploy_script_maps_admin_and_monitor_nats_accounts():
    """管理员槽位取 NATS_ADMIN_*（区域变量优先），监控槽位取区域 NATS_USERNAME/PASSWORD。"""
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-nats-map", proxy_address="6.6.6.8")
    _build_complete_env(region.id)
    SidecarEnv.objects.filter(cloud_region=region, key="NATS_USERNAME").update(value="monitor")
    SidecarEnv.objects.filter(cloud_region=region, key=NodeConstants.NATS_PASSWORD_KEY).update(value="monitorpass")
    SidecarEnv.objects.create(cloud_region=region, key="NATS_ADMIN_USERNAME", value="region-admin", type="str")
    SidecarEnv.objects.create(cloud_region=region, key=NodeConstants.NATS_ADMIN_PASSWORD_KEY, value="region-adminpass", type="str")

    def fake_getenv(key, default=None):
        # 进程环境提供不同的值，验证区域变量优先。
        return {"NATS_ADMIN_USERNAME": "env-admin", "NATS_ADMIN_PASSWORD": "env-adminpass"}.get(key, default)

    response = MagicMock(status_code=200)
    response.json.return_value = {"status": "success", "install_script": "echo ok"}

    with patch("apps.node_mgmt.services.cloudregion.os.getenv", side_effect=fake_getenv), patch(
        "apps.node_mgmt.services.cloudregion.requests.post", return_value=response
    ) as post_mock, patch("apps.node_mgmt.services.cloudregion.generate_node_token", return_value="tok"):
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    webhook_payload = post_mock.call_args.kwargs["json"]
    assert webhook_payload["nats_username"] == "region-admin"
    assert webhook_payload["nats_password"] == "region-adminpass"
    assert webhook_payload["nats_monitor_username"] == "monitor"
    assert webhook_payload["nats_monitor_password"] == "monitorpass"


@pytest.mark.django_db
def test_get_deploy_script_rejects_identical_admin_and_monitor_username():
    """管理员与采集账号同名会让区域 NATS 因 duplicate user 无法启动，必须拒绝。"""
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-nats-dup", proxy_address="6.6.6.9")
    _build_complete_env(region.id)  # NATS_USERNAME = "admin"

    def fake_getenv(key, default=None):
        return {"NATS_ADMIN_USERNAME": "admin", "NATS_ADMIN_PASSWORD": "p"}.get(key, default)

    with patch("apps.node_mgmt.services.cloudregion.os.getenv", side_effect=fake_getenv), patch(
        "apps.node_mgmt.services.cloudregion.requests.post"
    ) as post_mock, pytest.raises(BaseAppException, match="不能相同"):
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    post_mock.assert_not_called()


@pytest.mark.django_db
def test_get_deploy_script_prefers_runtime_webhook_url():
    _ensure_hub_env()
    region = _create_custom_region(
        name="cr-deploy-runtime-webhook",
        proxy_address="6.6.6.7",
    )
    _build_complete_env(region.id)

    def fake_getenv(key, default=None):
        return {
            "WEBHOOK_SERVER_URL": "http://127.0.0.1:18080",
            "NATS_ADMIN_USERNAME": "u",
            "NATS_ADMIN_PASSWORD": "p",
        }.get(key, default)

    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {"status": "success", "install_script": "echo hello"}

    with patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=fake_getenv,
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post",
        return_value=response,
    ) as post_mock, patch(
        "apps.node_mgmt.services.cloudregion.generate_node_token",
        return_value="tok",
    ):
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    called_url = post_mock.call_args.args[0]
    assert called_url == "http://127.0.0.1:18080/infra/proxy"


@pytest.mark.django_db
def test_get_deploy_script_rejects_default_cloud_region():
    region, _ = CloudRegion.objects.update_or_create(
        id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
        defaults={"name": "default", "proxy_address": "127.0.0.1"},
    )

    with pytest.raises(BaseAppException) as exc:
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    assert "平台统一维护" in str(exc.value)


@pytest.mark.django_db
def test_get_deploy_script_uses_pending_address_without_mutating_current_config():
    _ensure_hub_env()
    region = _create_custom_region(
        name="cr-deploy-pending",
        proxy_address="old.proxy.local",
        pending_proxy_address="new.proxy.local",
    )
    _build_complete_env(region.id)
    SidecarEnv.objects.filter(
        cloud_region=region,
        key="NODE_SERVER_URL",
    ).update(value="https://old.proxy.local:443")
    SidecarEnv.objects.filter(
        cloud_region=region,
        key="NATS_SERVERS",
    ).update(value="nats://old.proxy.local:4222")

    def fake_getenv(key, default=None):
        return {"NATS_ADMIN_USERNAME": "u", "NATS_ADMIN_PASSWORD": "p"}.get(key, default)

    response = MagicMock(status_code=200)
    response.json.return_value = {"status": "success", "install_script": "echo pending"}

    with patch("apps.node_mgmt.services.cloudregion.os.getenv", side_effect=fake_getenv), patch(
        "apps.node_mgmt.services.cloudregion.requests.post", return_value=response
    ) as post_mock, patch("apps.node_mgmt.services.cloudregion.generate_node_token", return_value="tok"):
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    webhook_payload = post_mock.call_args.kwargs["json"]
    assert webhook_payload["proxy_ip"] == "new.proxy.local"
    assert webhook_payload["server_url"] == HUB_NODE_SERVER_URL
    assert webhook_payload["nats_url"] == HUB_NATS_SERVERS
    region.refresh_from_db()
    assert region.proxy_address == "old.proxy.local"
    assert SidecarEnv.objects.get(cloud_region=region, key="NODE_SERVER_URL").value == "https://old.proxy.local:443"


@pytest.mark.django_db
def test_get_deploy_script_keeps_hub_upstreams_after_custom_region_address_rewrite(
    django_capture_on_commit_callbacks,
):
    """自定义区域 NODE_SERVER_URL/NATS_SERVERS 会改成代理地址给节点用；
    部署脚本里的 Traefik/NATS leaf 上游必须仍指向平台中心，否则代理会反代自己，
    节点安装控制器时 curl linux_bootstrap 就会收到 500。"""
    _ensure_hub_env()
    region = _create_custom_region(name="cr-edge", proxy_address="10.0.0.9")
    SidecarEnv.objects.create(
        cloud_region_id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
        key="WEBHOOK_SERVER_URL",
        value="https://webhook.local",
        type="str",
        is_pre=True,
    )
    SidecarEnv.objects.create(
        cloud_region_id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
        key="NATS_USERNAME",
        value="admin",
        type="str",
        is_pre=True,
    )
    SidecarEnv.objects.create(
        cloud_region_id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
        key=NodeConstants.NATS_PASSWORD_KEY,
        value="natspass",
        type="str",
        is_pre=True,
    )
    with django_capture_on_commit_callbacks(execute=True):
        RegionService.init_env_vars(region.id)

    rewritten_server = SidecarEnv.objects.get(cloud_region=region, key=NodeConstants.SERVER_URL_KEY).value
    rewritten_nats = SidecarEnv.objects.get(cloud_region=region, key=NodeConstants.NATS_SERVERS_KEY).value
    assert rewritten_server == "https://10.0.0.9:8443"
    assert rewritten_nats == "tls://10.0.0.9:4222"

    def fake_getenv(key, default=None):
        return {"NATS_ADMIN_USERNAME": "u", "NATS_ADMIN_PASSWORD": "p"}.get(key, default)

    response = MagicMock(status_code=200)
    response.json.return_value = {"status": "success", "install_script": "echo ok"}

    with patch("apps.node_mgmt.services.cloudregion.os.getenv", side_effect=fake_getenv), patch(
        "apps.node_mgmt.services.cloudregion.requests.post", return_value=response
    ) as post_mock, patch("apps.node_mgmt.services.cloudregion.generate_node_token", return_value="tok"):
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    webhook_payload = post_mock.call_args.kwargs["json"]
    assert webhook_payload["proxy_ip"] == "10.0.0.9"
    assert webhook_payload["server_url"] == HUB_NODE_SERVER_URL
    assert webhook_payload["nats_url"] == HUB_NATS_SERVERS
    assert webhook_payload["server_url"] != rewritten_server
    assert webhook_payload["nats_url"] != rewritten_nats


@pytest.mark.django_db
def test_pending_deploy_script_rejects_proxy_environment_drift():
    region = _create_custom_region(
        name="cr-pending-drift",
        proxy_address="old.proxy.local",
        pending_proxy_address="new.proxy.local",
    )
    _build_complete_env(region.id)
    SidecarEnv.objects.filter(
        cloud_region=region,
        key=NodeConstants.SERVER_URL_KEY,
    ).update(value="https://unexpected.proxy.local:443")
    SidecarEnv.objects.filter(
        cloud_region=region,
        key=NodeConstants.NATS_SERVERS_KEY,
    ).update(value="nats://unexpected.proxy.local:4222")

    with patch("apps.node_mgmt.services.cloudregion.requests.post") as post_mock, pytest.raises(BaseAppException, match="环境变量"):
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    post_mock.assert_not_called()


@pytest.mark.django_db
def test_stage_and_cancel_proxy_address_do_not_change_current_address():
    region = _create_custom_region(name="cr-stage", proxy_address="old.proxy.local")

    RegionService.stage_proxy_address(region.id, "new.proxy.local")
    region.refresh_from_db()
    assert region.proxy_address == "old.proxy.local"
    assert region.pending_proxy_address == "new.proxy.local"
    assert region.pending_proxy_address_created_at is not None

    RegionService.cancel_pending_proxy_address(region.id)
    region.refresh_from_db()
    assert region.proxy_address == "old.proxy.local"
    assert region.pending_proxy_address is None
    assert region.pending_proxy_address_created_at is None


@pytest.mark.django_db
def test_stage_proxy_address_normalizes_ipv6_for_url_substitution():
    region = _create_custom_region(
        name="cr-stage-ipv6",
        proxy_address="old.proxy.local",
    )

    RegionService.stage_proxy_address(region.id, "2001:db8::8")

    region.refresh_from_db()
    assert region.pending_proxy_address == "[2001:db8::8]"


@pytest.mark.django_db
def test_activate_pending_proxy_address_requires_confirmation_and_healthy_services():
    region = _create_custom_region(
        name="cr-activate-guard",
        proxy_address="old.proxy.local",
        pending_proxy_address="new.proxy.local",
    )
    for service_name in CloudRegionServiceConstants.SERVICES:
        CloudRegionService.objects.create(
            cloud_region=region,
            name=service_name,
            status=CloudRegionServiceConstants.N_ERROR,
            deployed_status=CloudRegionServiceConstants.DEPLOYED,
        )

    with pytest.raises(BaseAppException, match="确认"):
        RegionService.activate_pending_proxy_address(region.id, confirmed=False)
    unhealthy_checks = {
        service_name: lambda _: (
            CloudRegionServiceConstants.N_ERROR,
            "unreachable",
        )
        for service_name in CloudRegionServiceConstants.SERVICES
    }
    with patch.dict(
        "apps.node_mgmt.tasks.services.cloud_service_check_health.SERVICES_FUNC",
        unhealthy_checks,
        clear=True,
    ), pytest.raises(BaseAppException, match="健康检查"):
        RegionService.activate_pending_proxy_address(region.id, confirmed=True)

    region.refresh_from_db()
    assert region.proxy_address == "old.proxy.local"
    assert region.pending_proxy_address == "new.proxy.local"


@pytest.mark.django_db
def test_activate_rechecks_live_health_instead_of_trusting_stored_status():
    region = _create_custom_region(
        name="cr-live-health",
        proxy_address="old.proxy.local",
        pending_proxy_address="new.proxy.local",
    )
    for service_name in CloudRegionServiceConstants.SERVICES:
        CloudRegionService.objects.create(
            cloud_region=region,
            name=service_name,
            status=CloudRegionServiceConstants.N_ERROR,
            deployed_status=CloudRegionServiceConstants.NOT_DEPLOYED_STATUS,
        )
    SidecarEnv.objects.create(
        cloud_region=region,
        key=NodeConstants.SERVER_URL_KEY,
        value="https://old.proxy.local:443",
        type="str",
    )
    SidecarEnv.objects.create(
        cloud_region=region,
        key=NodeConstants.NATS_SERVERS_KEY,
        value="nats://old.proxy.local:4222",
        type="str",
    )
    live_checks = {
        CloudRegionServiceConstants.STARGAZER_SERVICE_NAME: lambda _: (
            CloudRegionServiceConstants.NORMAL,
            "ok",
        ),
        CloudRegionServiceConstants.NATS_EXECUTOR_SERVICE_NAME: lambda _: (
            CloudRegionServiceConstants.N_ERROR,
            "unreachable",
        ),
    }

    with patch.dict(
        "apps.node_mgmt.tasks.services.cloud_service_check_health.SERVICES_FUNC",
        live_checks,
        clear=True,
    ), pytest.raises(BaseAppException, match="健康检查"):
        RegionService.activate_pending_proxy_address(region.id, confirmed=True)

    region.refresh_from_db()
    assert region.proxy_address == "old.proxy.local"
    assert region.pending_proxy_address == "new.proxy.local"


@pytest.mark.django_db
def test_activate_rolls_back_when_proxy_related_environment_has_drifted():
    region = _create_custom_region(
        name="cr-env-drift",
        proxy_address="old.proxy.local",
        pending_proxy_address="new.proxy.local",
    )
    for service_name in CloudRegionServiceConstants.SERVICES:
        CloudRegionService.objects.create(
            cloud_region=region,
            name=service_name,
            status=CloudRegionServiceConstants.N_ERROR,
            deployed_status=CloudRegionServiceConstants.NOT_DEPLOYED_STATUS,
        )
    SidecarEnv.objects.create(
        cloud_region=region,
        key=NodeConstants.SERVER_URL_KEY,
        value="https://unexpected.proxy.local:443",
        type="str",
    )
    SidecarEnv.objects.create(
        cloud_region=region,
        key=NodeConstants.NATS_SERVERS_KEY,
        value="nats://unexpected.proxy.local:4222",
        type="str",
    )
    healthy_checks = {service_name: lambda _: (CloudRegionServiceConstants.NORMAL, "ok") for service_name in CloudRegionServiceConstants.SERVICES}

    with patch.dict(
        "apps.node_mgmt.tasks.services.cloud_service_check_health.SERVICES_FUNC",
        healthy_checks,
        clear=True,
    ), pytest.raises(BaseAppException, match="环境变量"):
        RegionService.activate_pending_proxy_address(region.id, confirmed=True)

    region.refresh_from_db()
    assert region.proxy_address == "old.proxy.local"
    assert region.pending_proxy_address == "new.proxy.local"
    assert (
        SidecarEnv.objects.get(
            cloud_region=region,
            key=NodeConstants.SERVER_URL_KEY,
        ).value
        == "https://unexpected.proxy.local:443"
    )


@pytest.mark.django_db
def test_activate_pending_proxy_address_updates_current_address_and_env_vars(
    django_capture_on_commit_callbacks,
):
    region = _create_custom_region(
        name="cr-activate",
        proxy_address="old.proxy.local",
        pending_proxy_address="new.proxy.local",
    )
    SidecarEnv.objects.create(
        cloud_region=region,
        key="NODE_SERVER_URL",
        value="https://old.proxy.local:443",
        type="str",
    )
    SidecarEnv.objects.create(
        cloud_region=region,
        key="NATS_SERVERS",
        value="nats://old.proxy.local:4222",
        type="str",
    )
    for service_name in CloudRegionServiceConstants.SERVICES:
        CloudRegionService.objects.create(
            cloud_region=region,
            name=service_name,
            status=CloudRegionServiceConstants.N_ERROR,
            deployed_status=CloudRegionServiceConstants.NOT_DEPLOYED_STATUS,
        )

    healthy_checks = {service_name: lambda _: (CloudRegionServiceConstants.NORMAL, "ok") for service_name in CloudRegionServiceConstants.SERVICES}
    with patch.object(
        RegionService,
        "_get_default_proxy_address",
        return_value="default.local",
    ), patch.dict(
        "apps.node_mgmt.tasks.services.cloud_service_check_health.SERVICES_FUNC",
        healthy_checks,
        clear=True,
    ), patch("apps.node_mgmt.services.cloudregion.invalidate_sidecar_env_cache") as invalidate_cache, django_capture_on_commit_callbacks(
        execute=True
    ):
        RegionService.activate_pending_proxy_address(region.id, confirmed=True)

    region.refresh_from_db()
    invalidate_cache.assert_called_once_with([region.id])
    assert region.proxy_address == "new.proxy.local"
    assert region.pending_proxy_address is None
    assert not region.cloudregionservice_set.exclude(
        status=CloudRegionServiceConstants.NORMAL,
        deployed_status=CloudRegionServiceConstants.DEPLOYED,
    ).exists()
    assert SidecarEnv.objects.get(cloud_region=region, key="NODE_SERVER_URL").value == "https://new.proxy.local:443"
    assert SidecarEnv.objects.get(cloud_region=region, key="NATS_SERVERS").value == "nats://new.proxy.local:4222"


@pytest.mark.django_db
def test_get_deploy_script_webhook_non_200_raises(caplog):
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-500", proxy_address="6.6.6.6")
    _build_complete_env(region.id)

    def fake_getenv(key, default=None):
        return {"NATS_ADMIN_USERNAME": "u", "NATS_ADMIN_PASSWORD": "p"}.get(key, default)

    sentinel = "SENTINEL_WH_5953_ZzQ9mK2p"
    response = MagicMock()
    response.status_code = 500
    response.text = ("Y" * 200) + f"\n{sentinel}\nmore"
    response.json.side_effect = ValueError("not json")

    with caplog.at_level(logging.ERROR, logger="node"), patch("apps.node_mgmt.services.cloudregion.os.getenv", side_effect=fake_getenv), patch(
        "apps.node_mgmt.services.cloudregion.requests.post", return_value=response
    ), patch("apps.node_mgmt.services.cloudregion.generate_node_token", return_value="tok"):
        with pytest.raises(BaseAppException) as exc:
            RegionService.get_deploy_script({"cloud_region_id": region.id})
    assert "Failed to generate deploy script" in str(exc.value)
    assert sentinel not in caplog.text
    failure_records = [record for record in caplog.records if record.name == "node" and record.levelno >= logging.ERROR]
    assert failure_records
    assert all("\n" not in record.getMessage() for record in failure_records)
    assert any("failed_stage=" in record.getMessage() and "error_type=" in record.getMessage() for record in failure_records)
    assert "body_len=" in caplog.text


@pytest.mark.django_db
def test_get_deploy_script_webhook_timeout_raises():
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-timeout", proxy_address="6.6.6.6")
    _build_complete_env(region.id)

    def fake_getenv(key, default=None):
        return {"NATS_ADMIN_USERNAME": "u", "NATS_ADMIN_PASSWORD": "p"}.get(key, default)

    with patch("apps.node_mgmt.services.cloudregion.os.getenv", side_effect=fake_getenv), patch(
        "apps.node_mgmt.services.cloudregion.requests.post", side_effect=requests.Timeout()
    ), patch("apps.node_mgmt.services.cloudregion.generate_node_token", return_value="tok"):
        with pytest.raises(BaseAppException) as exc:
            RegionService.get_deploy_script({"cloud_region_id": region.id})
    assert "timeout" in str(exc.value).lower()


@pytest.mark.django_db
def test_get_deploy_script_webhook_error_status_in_body_raises():
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-bodyerr", proxy_address="6.6.6.6")
    _build_complete_env(region.id)

    def fake_getenv(key, default=None):
        return {"NATS_ADMIN_USERNAME": "u", "NATS_ADMIN_PASSWORD": "p"}.get(key, default)

    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {"status": "error", "message": "bad config"}

    with patch("apps.node_mgmt.services.cloudregion.os.getenv", side_effect=fake_getenv), patch(
        "apps.node_mgmt.services.cloudregion.requests.post", return_value=response
    ), patch("apps.node_mgmt.services.cloudregion.generate_node_token", return_value="tok"):
        with pytest.raises(BaseAppException) as exc:
            RegionService.get_deploy_script({"cloud_region_id": region.id})
    assert "bad config" in str(exc.value)


# --------------------------------------------------------------------------- #
# get_deploy_script v1/v2 出包契约
# --------------------------------------------------------------------------- #
V1_WEBHOOK_KEYS = {
    "node_id",
    "zone_id",
    "zone_name",
    "server_url",
    "nats_url",
    "nats_username",
    "nats_password",
    "api_token",
    "redis_password",
    "proxy_ip",
    "nats_monitor_username",
    "nats_monitor_password",
    "apm_nats_username",
    "apm_nats_password",
    "traefik_web_port",
}
V2_LEAF_ENV = {
    "PROXY_NATS_LEAF_URL": "tls://hub.example:7422",
    "PROXY_NATS_LEAF_USERNAME": "proxy-leaf",
    "PROXY_NATS_LEAF_PASSWORD": "leaf-secret",
    "PROXY_NATS_SOURCE_DOMAIN": "bklite_primary",
}
V2_NEW_PAYLOAD_KEYS = {
    "proxy_package_version",
    "nats_leaf_url",
    "nats_leaf_username",
    "nats_leaf_password",
    "nats_source_domain",
    "nats_bucket",
    "nats_installer_username",
    "nats_installer_password",
}
INCOMPATIBLE_VERSION_MESSAGE = "webhookd 出包协议版本不兼容，请核对中心配置与 webhookd 版本"
LEAF_PASSWORD_SENTINEL = "SENTINEL_LEAF_PASS_9f3a"
INSTALLER_PASSWORD_SENTINEL = "SENTINEL_INSTALLER_PASS_7c1b"
RESPONSE_BODY_SENTINEL = "SENTINEL_WEBHOOK_BODY_4d2e"


def _admin_getenv(extra=None):
    values = {"NATS_ADMIN_USERNAME": "u", "NATS_ADMIN_PASSWORD": "p"}
    if extra:
        values.update(extra)

    def fake_getenv(key, default=None):
        return values.get(key, default)

    return fake_getenv


def _success_response(script, version=None):
    body = {"status": "success", "install_script": script}
    if version is not None:
        body["proxy_package_version"] = version
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = body
    response.text = ""
    return response


def _add_installer_env(region_id, username="installer", password=INSTALLER_PASSWORD_SENTINEL):
    SidecarEnv.objects.create(
        cloud_region_id=region_id,
        key=NodeConstants.NATS_INSTALLER_USERNAME_KEY,
        value=username,
        type="str",
    )
    SidecarEnv.objects.create(
        cloud_region_id=region_id,
        key=NodeConstants.NATS_INSTALLER_PASSWORD_KEY,
        value=password,
        type="str",
    )


def _formatted_caplog(caplog):
    formatter = logging.Formatter()
    return "\n".join(formatter.format(record) for record in caplog.records)


@pytest.mark.django_db
def test_get_deploy_script_v1_payload_matches_current_keys():
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-v1-keys", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    response = _success_response("echo v1")

    with patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post",
        return_value=response,
    ) as post_mock, patch(
        "apps.node_mgmt.services.cloudregion.generate_node_token",
        return_value="tok",
    ):
        script = RegionService.get_deploy_script({"cloud_region_id": region.id})

    assert script == "echo v1"
    payload = post_mock.call_args.kwargs["json"]
    assert set(payload) == V1_WEBHOOK_KEYS
    assert list(payload) == [
        "node_id",
        "zone_id",
        "zone_name",
        "server_url",
        "nats_url",
        "nats_username",
        "nats_password",
        "api_token",
        "redis_password",
        "proxy_ip",
        "nats_monitor_username",
        "nats_monitor_password",
        "apm_nats_username",
        "apm_nats_password",
        "traefik_web_port",
    ]
    assert payload["nats_url"] == HUB_NATS_SERVERS
    assert payload["server_url"] == HUB_NODE_SERVER_URL
    assert "proxy_package_version" not in payload
    assert not any(key.startswith(("nats_leaf_", "nats_installer_")) for key in payload)
    assert "nats_source_domain" not in payload
    assert "nats_bucket" not in payload


@pytest.mark.django_db
def test_get_deploy_script_v2_payload_omits_nats_url():
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-v2-keys", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    _add_installer_env(region.id, password="installer-secret")
    response = _success_response("echo v2", version=2)

    with patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(V2_LEAF_ENV),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post",
        return_value=response,
    ) as post_mock, patch(
        "apps.node_mgmt.services.cloudregion.generate_node_token",
        return_value="tok",
    ):
        script = RegionService.get_deploy_script({"cloud_region_id": region.id})

    assert script == "echo v2"
    payload = post_mock.call_args.kwargs["json"]
    assert "nats_url" not in payload
    assert set(payload) == (V1_WEBHOOK_KEYS - {"nats_url"}) | V2_NEW_PAYLOAD_KEYS
    assert payload["proxy_package_version"] == 2
    assert payload["nats_leaf_url"] == V2_LEAF_ENV["PROXY_NATS_LEAF_URL"]
    assert payload["nats_leaf_username"] == V2_LEAF_ENV["PROXY_NATS_LEAF_USERNAME"]
    assert payload["nats_leaf_password"] == V2_LEAF_ENV["PROXY_NATS_LEAF_PASSWORD"]
    assert payload["nats_source_domain"] == V2_LEAF_ENV["PROXY_NATS_SOURCE_DOMAIN"]
    assert payload["nats_bucket"] == NATS_NAMESPACE
    assert payload["nats_installer_username"] == "installer"
    assert payload["nats_installer_password"] == "installer-secret"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "missing_field",
    [
        "PROXY_NATS_LEAF_URL",
        "PROXY_NATS_LEAF_USERNAME",
        "PROXY_NATS_LEAF_PASSWORD",
        "PROXY_NATS_SOURCE_DOMAIN",
        "NATS_INSTALLER_USERNAME",
        "NATS_INSTALLER_PASSWORD",
    ],
)
def test_get_deploy_script_v2_missing_field_lists_name_and_skips_webhook(missing_field):
    _ensure_hub_env()
    region = _create_custom_region(name=f"cr-deploy-miss-{missing_field.lower()}", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    _add_installer_env(region.id, password="installer-secret")
    leaf_env = dict(V2_LEAF_ENV)
    if missing_field.startswith("PROXY_"):
        leaf_env[missing_field] = ""
        if not any(leaf_env.values()):
            leaf_env["PROXY_NATS_LEAF_USERNAME"] = "proxy-leaf"
    else:
        SidecarEnv.objects.filter(cloud_region=region, key=missing_field).delete()

    with patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(leaf_env),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post"
    ) as post_mock, pytest.raises(BaseAppException, match=missing_field):
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    post_mock.assert_not_called()


@pytest.mark.django_db
def test_get_deploy_script_v2_rejects_leaf_username_equal_to_hub_admin():
    hub = _ensure_hub_env()
    SidecarEnv.objects.update_or_create(
        cloud_region=hub,
        key="NATS_ADMIN_USERNAME",
        defaults={"value": "hub-admin", "type": "str", "is_pre": True},
    )
    region = _create_custom_region(name="cr-deploy-leaf-admin", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    _add_installer_env(region.id, password="installer-secret")
    leaf_env = dict(V2_LEAF_ENV)
    leaf_env["PROXY_NATS_LEAF_USERNAME"] = "hub-admin"

    with patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(leaf_env),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post"
    ) as post_mock, pytest.raises(BaseAppException):
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    post_mock.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize("conflict_with", ["admin", "monitor", "apm"])
def test_get_deploy_script_v2_rejects_installer_username_conflict(conflict_with):
    _ensure_hub_env()
    region = _create_custom_region(name=f"cr-deploy-installer-{conflict_with}", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    if conflict_with == "admin":
        installer_username = "u"
    elif conflict_with == "monitor":
        installer_username = "admin"
    else:
        installer_username = f"apm_region_{region.id}"
    _add_installer_env(region.id, username=installer_username, password="installer-secret")

    with patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(V2_LEAF_ENV),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post"
    ) as post_mock, pytest.raises(BaseAppException):
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    post_mock.assert_not_called()


@pytest.mark.django_db
def test_get_deploy_script_v2_receipt_missing_version_is_incompatible():
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-v2-no-ver", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    _add_installer_env(region.id, password="installer-secret")
    response = _success_response("echo v2")

    with patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(V2_LEAF_ENV),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post",
        return_value=response,
    ), patch(
        "apps.node_mgmt.services.cloudregion.generate_node_token",
        return_value="tok",
    ), pytest.raises(
        BaseAppException, match=INCOMPATIBLE_VERSION_MESSAGE
    ):
        RegionService.get_deploy_script({"cloud_region_id": region.id})


@pytest.mark.django_db
def test_get_deploy_script_v1_receipt_with_version_is_incompatible():
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-v1-with-ver", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    response = _success_response("echo v1", version=2)

    with patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post",
        return_value=response,
    ), patch(
        "apps.node_mgmt.services.cloudregion.generate_node_token",
        return_value="tok",
    ), pytest.raises(
        BaseAppException, match=INCOMPATIBLE_VERSION_MESSAGE
    ):
        RegionService.get_deploy_script({"cloud_region_id": region.id})


@pytest.mark.django_db
def test_get_deploy_script_webhook_error_safe_message_is_passthrough():
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-safe-err", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    response = MagicMock()
    response.status_code = 500
    response.json.return_value = {"status": "error", "message": "invalid nats_leaf_url"}
    response.text = "invalid nats_leaf_url"

    with patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post",
        return_value=response,
    ), patch(
        "apps.node_mgmt.services.cloudregion.generate_node_token",
        return_value="tok",
    ), pytest.raises(
        BaseAppException, match="Webhook error: invalid nats_leaf_url"
    ):
        RegionService.get_deploy_script({"cloud_region_id": region.id})


@pytest.mark.django_db
@pytest.mark.parametrize(
    "unsafe_message",
    ["bad\nconfig", "x" * 121, "bad;config", ""],
)
def test_get_deploy_script_webhook_error_unsafe_message_is_generic(unsafe_message):
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-unsafe-err", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {"status": "error", "message": unsafe_message}
    response.text = unsafe_message

    with patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post",
        return_value=response,
    ), patch("apps.node_mgmt.services.cloudregion.generate_node_token", return_value="tok",), pytest.raises(BaseAppException) as exc:
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    assert "Webhook error:" not in str(exc.value)
    if unsafe_message:
        assert unsafe_message not in str(exc.value)


@pytest.mark.django_db
@pytest.mark.parametrize("failure_mode", ["non_200", "timeout", "unexpected"])
def test_get_deploy_script_failures_do_not_leak_sentinels(failure_mode, caplog):
    _ensure_hub_env()
    region = _create_custom_region(name=f"cr-deploy-leak-{failure_mode}", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    _add_installer_env(region.id)
    leaf_env = dict(V2_LEAF_ENV)
    leaf_env["PROXY_NATS_LEAF_PASSWORD"] = LEAF_PASSWORD_SENTINEL
    response = MagicMock()
    response.status_code = 500
    response.text = RESPONSE_BODY_SENTINEL
    response.json.return_value = {"status": "success", "install_script": RESPONSE_BODY_SENTINEL}

    if failure_mode == "timeout":
        post_kwargs = {"side_effect": requests.Timeout(RESPONSE_BODY_SENTINEL)}
    elif failure_mode == "unexpected":
        response.status_code = 200
        response.json.side_effect = RuntimeError(f"{LEAF_PASSWORD_SENTINEL} {INSTALLER_PASSWORD_SENTINEL} {RESPONSE_BODY_SENTINEL}")
        post_kwargs = {"return_value": response}
    else:
        post_kwargs = {"return_value": response}

    with caplog.at_level(logging.DEBUG, logger="node"), patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(leaf_env),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post",
        **post_kwargs,
    ), patch(
        "apps.node_mgmt.services.cloudregion.generate_node_token",
        return_value="tok",
    ), pytest.raises(
        BaseAppException
    ):
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    formatted = _formatted_caplog(caplog)
    for sentinel in (LEAF_PASSWORD_SENTINEL, INSTALLER_PASSWORD_SENTINEL, RESPONSE_BODY_SENTINEL):
        assert sentinel not in caplog.text
        assert sentinel not in formatted
        assert all(sentinel not in record.getMessage() for record in caplog.records)
        assert all(sentinel not in str(record.args) for record in caplog.records)


WEBHOOKD_BUFFERED_ERROR_TRAILER = "error: exit status 1"
WEBHOOKD_BUFFERED_SAFE_ERROR_BODY = '{"status":"error","message":"invalid nats_leaf_url"}\nerror: exit status 1'


def _webhookd_buffered_error_response(message):
    first_line = json.dumps({"status": "error", "message": message}, separators=(",", ":"), ensure_ascii=True)
    body = f"{first_line}\n{WEBHOOKD_BUFFERED_ERROR_TRAILER}"
    response = MagicMock()
    response.status_code = 500
    response.text = body
    response.json.side_effect = ValueError("Expecting value")
    return response, body


@pytest.mark.django_db
def test_get_deploy_script_webhookd_buffered_error_first_line_passthrough(caplog):
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-buffered-err", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    response = MagicMock()
    response.status_code = 500
    response.text = WEBHOOKD_BUFFERED_SAFE_ERROR_BODY
    response.json.side_effect = ValueError("Expecting value")
    body = WEBHOOKD_BUFFERED_SAFE_ERROR_BODY

    with caplog.at_level(logging.DEBUG, logger="node"), patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post",
        return_value=response,
    ), patch("apps.node_mgmt.services.cloudregion.generate_node_token", return_value="tok",), pytest.raises(BaseAppException) as exc:
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    assert "Webhook error: invalid nats_leaf_url" in str(exc.value)
    formatted = _formatted_caplog(caplog)
    node_records = [record for record in caplog.records if record.name == "node"]
    for leaked in (body, '{"status":"error","message":"invalid nats_leaf_url"}', WEBHOOKD_BUFFERED_ERROR_TRAILER):
        assert leaked not in caplog.text
        assert leaked not in formatted
        assert all(leaked not in record.getMessage() for record in node_records)
        assert all(leaked not in str(record.args) for record in node_records)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "unsafe_message",
    ["bad\nconfig", "x" * 121, "bad;config", ""],
)
def test_get_deploy_script_webhookd_buffered_unsafe_error_is_generic(unsafe_message, caplog):
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-buffered-unsafe", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    response, body = _webhookd_buffered_error_response(unsafe_message)

    with caplog.at_level(logging.DEBUG, logger="node"), patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post",
        return_value=response,
    ), patch("apps.node_mgmt.services.cloudregion.generate_node_token", return_value="tok",), pytest.raises(BaseAppException) as exc:
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    assert "Failed to generate deploy script" in str(exc.value)
    assert "Webhook error:" not in str(exc.value)
    if unsafe_message:
        assert unsafe_message not in str(exc.value)
    formatted = _formatted_caplog(caplog)
    node_records = [record for record in caplog.records if record.name == "node"]
    for leaked in (body, WEBHOOKD_BUFFERED_ERROR_TRAILER):
        assert leaked not in caplog.text
        assert leaked not in formatted
        assert all(leaked not in record.getMessage() for record in node_records)
        assert all(leaked not in str(record.args) for record in node_records)
    if unsafe_message:
        assert unsafe_message not in caplog.text
        assert unsafe_message not in formatted


@pytest.mark.django_db
def test_get_deploy_script_http200_invalid_body_first_line_success_is_rejected():
    _ensure_hub_env()
    region = _create_custom_region(name="cr-deploy-200-partial-json", proxy_address="6.6.6.6")
    _build_complete_env(region.id)
    first_line = '{"status": "success", "install_script": "echo hello"}'
    response = MagicMock()
    response.status_code = 200
    response.text = f"{first_line}\n{WEBHOOKD_BUFFERED_ERROR_TRAILER}"
    response.json.side_effect = ValueError("Expecting value")

    with patch(
        "apps.node_mgmt.services.cloudregion.os.getenv",
        side_effect=_admin_getenv(),
    ), patch(
        "apps.node_mgmt.services.cloudregion.requests.post",
        return_value=response,
    ), patch("apps.node_mgmt.services.cloudregion.generate_node_token", return_value="tok",), pytest.raises(BaseAppException) as exc:
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    assert "echo hello" not in str(exc.value)
    assert "Invalid response from webhook API" in str(exc.value)


@pytest.mark.django_db
def test_partial_leaf_configuration_reports_all_missing_fields_in_order_before_issuing_token(caplog):
    region = _create_custom_region(name="cr-partial-leaf", proxy_address="6.6.6.6")
    runtime = {"WEBHOOK_SERVER_URL": "https://example.invalid", "PROXY_NATS_LEAF_PASSWORD": LEAF_PASSWORD_SENTINEL}
    expected = (
        "NODE_SERVER_URL, PROXY_NATS_LEAF_URL, PROXY_NATS_LEAF_USERNAME, PROXY_NATS_SOURCE_DOMAIN, "
        "NATS_INSTALLER_USERNAME, NATS_INSTALLER_PASSWORD, NATS_ADMIN_USERNAME, NATS_ADMIN_PASSWORD, NATS_USERNAME, NATS_PASSWORD"
    )
    with (
        caplog.at_level(logging.ERROR, logger="node"),
        patch("apps.node_mgmt.services.cloudregion.os.getenv", side_effect=runtime.get),
        patch("apps.node_mgmt.services.cloudregion.generate_node_token") as issue,
        patch("apps.node_mgmt.services.cloudregion.requests.post") as post,
        pytest.raises(BaseAppException) as error,
    ):
        RegionService.get_deploy_script({"cloud_region_id": region.id})

    assert error.value.message == f"Cloud region environment configuration is incomplete: {expected}"
    issue.assert_not_called()
    post.assert_not_called()
    [record] = [entry for entry in caplog.records if entry.name == "node"]
    assert record.msg == "event=proxy_package_failed region=%s failed_stage=%s error_type=%s fields=%s"
    assert record.args == (region.id, "config", "MissingConfiguration", expected)
    assert record.getMessage() == f"event=proxy_package_failed region={region.id} failed_stage=config error_type=MissingConfiguration fields={expected}"
    assert record.exc_info is None
    assert LEAF_PASSWORD_SENTINEL not in _formatted_caplog(caplog)
