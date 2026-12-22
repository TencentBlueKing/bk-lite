import os
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import override_settings

from apps.core.utils.crypto.aes_crypto import AESCryptor
from apps.node_mgmt.constants.database import CloudRegionConstants, EnvVariableConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models.cloud_region import CloudRegion, SidecarEnv
from apps.node_mgmt.services.cloudregion import RegionService

USER_KEY = NodeConstants.NATS_INSTALLER_USERNAME_KEY
PASSWORD_KEY = NodeConstants.NATS_INSTALLER_PASSWORD_KEY
INSTALLER_USERNAME = "sentinel-installer-user-7f3a91"
INSTALLER_PASSWORD_PLAIN = "sentinel-installer-pass-2c8e04"
LOCMEM_CACHE = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "backfill-proxy-installer",
    }
}


def _cipher():
    return AESCryptor().encode(INSTALLER_PASSWORD_PLAIN)


def _secrets(cipher):
    return (INSTALLER_USERNAME, INSTALLER_PASSWORD_PLAIN, cipher)


def _run(region_id, **kwargs):
    stdout = StringIO()
    stderr = StringIO()
    error = None
    try:
        call_command("backfill_proxy_installer", region_id=region_id, stdout=stdout, stderr=stderr, **kwargs)
    except CommandError as exc:
        error = exc
    return stdout.getvalue(), stderr.getvalue(), error


def _assert_no_secrets(stdout, stderr, cipher, error=None):
    combined = f"{stdout}{stderr}{error or ''}"
    for secret in _secrets(cipher):
        assert secret not in combined


def _installer_rows(region):
    return {
        row.key: (row.pk, row.value, row.type, row.description)
        for row in SidecarEnv.objects.filter(cloud_region=region, key__in=[USER_KEY, PASSWORD_KEY])
    }


def _ensure_default_region():
    region, _ = CloudRegion.objects.update_or_create(
        id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
        defaults={"name": "default", "proxy_address": "127.0.0.1"},
    )
    return region


def _create_custom_region(**kwargs):
    last = CloudRegion.objects.order_by("-id").values_list("id", flat=True).first() or 0
    kwargs.setdefault("id", max(last + 1, CloudRegionConstants.DEFAULT_CLOUD_REGION_ID + 1))
    return CloudRegion.objects.create(**kwargs)


@pytest.fixture
def regions():
    default = _ensure_default_region()
    region = _create_custom_region(name="legacy-proxy-region", proxy_address="10.0.0.2")
    other = _create_custom_region(name="other-proxy-region", proxy_address="10.0.0.3")
    cipher = _cipher()
    SidecarEnv.objects.create(
        cloud_region=default,
        key=USER_KEY,
        value=INSTALLER_USERNAME,
        type=EnvVariableConstants.TYPE_NORMAL,
        description="default-installer-user",
    )
    SidecarEnv.objects.create(
        cloud_region=default,
        key=PASSWORD_KEY,
        value=cipher,
        type=EnvVariableConstants.TYPE_SECRET,
        description="default-installer-password",
    )
    SidecarEnv.objects.create(cloud_region=region, key="NATS_ADMIN_USERNAME", value="region-admin", type="str")
    SidecarEnv.objects.create(cloud_region=region, key="NATS_USERNAME", value="region-monitor", type="str")
    SidecarEnv.objects.create(
        cloud_region=other,
        key=USER_KEY,
        value="other-installer-user",
        type=EnvVariableConstants.TYPE_NORMAL,
    )
    SidecarEnv.objects.create(
        cloud_region=other,
        key=PASSWORD_KEY,
        value=AESCryptor().encode("other-installer-pass"),
        type=EnvVariableConstants.TYPE_SECRET,
    )
    return default, region, other, cipher


@pytest.mark.django_db
def test_precheck_does_not_write_and_apply_copies_default_ciphertext(regions, tmp_path):
    default, region, other, cipher = regions
    other_before = _installer_rows(other)
    stdout, stderr, error = _run(region.pk)
    assert error is None
    assert "可以补齐，尚未写入" in stdout
    assert _installer_rows(region) == {}
    _assert_no_secrets(stdout, stderr, cipher)

    rollback_file = tmp_path / "region.record"
    stdout, stderr, error = _run(region.pk, apply=True, rollback_file=rollback_file)
    assert error is None
    assert "需重新生成并升级该区域 Proxy" in stdout
    username = SidecarEnv.objects.get(cloud_region=region, key=USER_KEY)
    password = SidecarEnv.objects.get(cloud_region=region, key=PASSWORD_KEY)
    default_username = SidecarEnv.objects.get(cloud_region=default, key=USER_KEY)
    default_password = SidecarEnv.objects.get(cloud_region=default, key=PASSWORD_KEY)
    assert username.value == default_username.value
    assert password.value == default_password.value == cipher
    assert password.type == default_password.type
    assert password.value != INSTALLER_PASSWORD_PLAIN
    _assert_no_secrets(stdout, stderr, cipher)

    stdout, stderr, error = _run(region.pk, apply=True, rollback_file=tmp_path / "rerun.record")
    assert error is None
    assert "无需修改" in stdout
    assert SidecarEnv.objects.get(cloud_region=region, key=PASSWORD_KEY).value == cipher
    assert _installer_rows(other) == other_before
    _assert_no_secrets(stdout, stderr, cipher)


@pytest.mark.django_db
def test_reject_default_region_without_writing(regions):
    default, _, _, cipher = regions
    before = _installer_rows(default)
    stdout, stderr, error = _run(default.pk, apply=True)
    assert error is not None
    assert _installer_rows(default) == before
    _assert_no_secrets(stdout, stderr, cipher, error)


@pytest.mark.django_db
def test_reject_region_without_proxy_address_without_writing(regions):
    _, _, _, cipher = regions
    region = _create_custom_region(name="no-proxy-region")
    stdout, stderr, error = _run(region.pk, apply=True)
    assert error is not None
    assert _installer_rows(region) == {}
    _assert_no_secrets(stdout, stderr, cipher, error)


@pytest.mark.django_db
@pytest.mark.parametrize("filled_key", [USER_KEY, PASSWORD_KEY])
def test_reject_partial_installer_account_without_writing(regions, filled_key):
    _, region, _, cipher = regions
    value = INSTALLER_USERNAME if filled_key == USER_KEY else cipher
    row_type = EnvVariableConstants.TYPE_NORMAL if filled_key == USER_KEY else EnvVariableConstants.TYPE_SECRET
    SidecarEnv.objects.create(cloud_region=region, key=filled_key, value=value, type=row_type)
    before = _installer_rows(region)
    stdout, stderr, error = _run(region.pk, apply=True)
    assert error is not None
    assert "不完整" in str(error)
    assert _installer_rows(region) == before
    _assert_no_secrets(stdout, stderr, cipher, error)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "mutate",
    ["missing_username", "missing_password", "password_not_secret", "password_undecodable"],
)
def test_reject_invalid_default_installer_source_without_writing(regions, mutate):
    default, region, _, cipher = regions
    if mutate == "missing_username":
        SidecarEnv.objects.filter(cloud_region=default, key=USER_KEY).delete()
    elif mutate == "missing_password":
        SidecarEnv.objects.filter(cloud_region=default, key=PASSWORD_KEY).delete()
    elif mutate == "password_not_secret":
        row = SidecarEnv.objects.get(cloud_region=default, key=PASSWORD_KEY)
        row.type = EnvVariableConstants.TYPE_NORMAL
        row.save(update_fields=["type"])
    else:
        row = SidecarEnv.objects.get(cloud_region=default, key=PASSWORD_KEY)
        row.value = "undecodable-installer-cipher"
        row.save(update_fields=["value"])
    stdout, stderr, error = _run(region.pk, apply=True)
    assert error is not None
    assert _installer_rows(region) == {}
    _assert_no_secrets(stdout, stderr, cipher, error)


@pytest.mark.django_db
@pytest.mark.parametrize("conflict", ["admin", "monitor", "apm"])
def test_reject_installer_username_conflict_without_writing(regions, conflict, monkeypatch):
    _, region, _, cipher = regions
    monkeypatch.delenv("NATS_ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("DEFAULT_ZONE_VAR_NATS_ADMIN_USERNAME", raising=False)
    if conflict == "admin":
        row = SidecarEnv.objects.get(cloud_region=region, key="NATS_ADMIN_USERNAME")
        row.value = INSTALLER_USERNAME
        row.save(update_fields=["value"])
    elif conflict == "monitor":
        row = SidecarEnv.objects.get(cloud_region=region, key="NATS_USERNAME")
        row.value = INSTALLER_USERNAME
        row.save(update_fields=["value"])
    else:
        region.name = f"apm-conflict-{region.pk}"
        region.save(update_fields=["name"])
        SidecarEnv.objects.filter(cloud_region=region, key=USER_KEY).delete()
        # apm_region_<id> 由区域 id 决定，把默认安装用户名改成该保留名。
        default_user = SidecarEnv.objects.get(cloud_region_id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID, key=USER_KEY)
        default_user.value = f"apm_region_{region.pk}"
        default_user.save(update_fields=["value"])
    stdout, stderr, error = _run(region.pk, apply=True)
    assert error is not None
    assert "不冲突的安装账号" in str(error)
    assert _installer_rows(region) == {}
    _assert_no_secrets(stdout, stderr, cipher, error)


@pytest.mark.django_db
def test_reject_installer_username_conflict_with_admin_env_fallback(regions, monkeypatch):
    _, region, _, cipher = regions
    SidecarEnv.objects.filter(cloud_region=region, key="NATS_ADMIN_USERNAME").delete()
    monkeypatch.setenv("NATS_ADMIN_USERNAME", INSTALLER_USERNAME)
    stdout, stderr, error = _run(region.pk, apply=True)
    assert error is not None
    assert _installer_rows(region) == {}
    _assert_no_secrets(stdout, stderr, cipher, error)


@pytest.mark.django_db
def test_rollback_file_mode_is_0600(regions, tmp_path):
    _, region, _, cipher = regions
    rollback_file = tmp_path / "mode.record"
    stdout, stderr, error = _run(region.pk, apply=True, rollback_file=rollback_file)
    assert error is None
    assert rollback_file.stat().st_mode & 0o777 == 0o600
    _assert_no_secrets(stdout, stderr, cipher)
    assert INSTALLER_PASSWORD_PLAIN not in rollback_file.read_text()
    assert cipher not in rollback_file.read_text()


@pytest.mark.django_db
def test_existing_rollback_file_is_not_overwritten_and_db_unchanged(regions, tmp_path):
    _, region, _, cipher = regions
    rollback_file = tmp_path / "existing.record"
    rollback_file.write_text("keep-existing-rollback")
    stdout, stderr, error = _run(region.pk, apply=True, rollback_file=rollback_file)
    assert error is not None
    assert rollback_file.read_text() == "keep-existing-rollback"
    assert _installer_rows(region) == {}
    _assert_no_secrets(stdout, stderr, cipher, error)


@pytest.mark.django_db
def test_rollback_write_failure_rolls_back_database(regions, tmp_path):
    _, region, _, cipher = regions
    rollback_file = tmp_path / "fail.record"
    before = _installer_rows(region)
    real_open = os.open

    def fail_exclusive_create(path, flags, mode=0o777):
        if flags & os.O_EXCL:
            raise OSError("simulated rollback write failure")
        return real_open(path, flags, mode)

    with patch("apps.node_mgmt.management.commands.backfill_proxy_installer.os.open", side_effect=fail_exclusive_create):
        stdout, stderr, error = _run(region.pk, apply=True, rollback_file=rollback_file)
    assert error is not None
    assert _installer_rows(region) == before
    assert not rollback_file.exists()
    _assert_no_secrets(stdout, stderr, cipher, error)


@pytest.mark.django_db
def test_apply_requires_rollback_file_without_writing(regions):
    _, region, _, cipher = regions
    stdout, stderr, error = _run(region.pk, apply=True)
    assert error is not None
    assert _installer_rows(region) == {}
    _assert_no_secrets(stdout, stderr, cipher, error)


@pytest.mark.django_db
def test_backfill_and_restore_existing_empty_rows(regions, tmp_path):
    default, region, _, cipher = regions
    empty_user = SidecarEnv.objects.create(
        cloud_region=region,
        key=USER_KEY,
        value="",
        type=EnvVariableConstants.TYPE_NORMAL,
        description="empty-user",
    )
    empty_password = SidecarEnv.objects.create(
        cloud_region=region,
        key=PASSWORD_KEY,
        value="",
        type=EnvVariableConstants.TYPE_SECRET,
        description="empty-password",
    )
    rollback_file = tmp_path / "empty.record"
    stdout, stderr, error = _run(region.pk, apply=True, rollback_file=rollback_file)
    assert error is None
    filled_user = SidecarEnv.objects.get(pk=empty_user.pk)
    filled_password = SidecarEnv.objects.get(pk=empty_password.pk)
    assert filled_user.value == SidecarEnv.objects.get(cloud_region=default, key=USER_KEY).value
    assert filled_password.value == cipher
    _assert_no_secrets(stdout, stderr, cipher)

    stdout, stderr, error = _run(region.pk, restore=True, rollback_file=rollback_file)
    assert error is None
    assert "可以恢复，尚未写入" in stdout
    assert SidecarEnv.objects.get(pk=empty_user.pk).value == INSTALLER_USERNAME
    _assert_no_secrets(stdout, stderr, cipher)

    stdout, stderr, error = _run(region.pk, restore=True, apply=True, rollback_file=rollback_file)
    assert error is None
    restored_user = SidecarEnv.objects.get(pk=empty_user.pk)
    restored_password = SidecarEnv.objects.get(pk=empty_password.pk)
    assert restored_user.value == ""
    assert restored_user.description == "empty-user"
    assert restored_password.value == ""
    assert restored_password.description == "empty-password"
    _assert_no_secrets(stdout, stderr, cipher)


@pytest.mark.django_db
def test_backfill_and_restore_missing_rows_deletes_created_rows(regions, tmp_path):
    _, region, _, cipher = regions
    rollback_file = tmp_path / "missing.record"
    stdout, stderr, error = _run(region.pk, apply=True, rollback_file=rollback_file)
    assert error is None
    created_ids = list(SidecarEnv.objects.filter(cloud_region=region, key__in=[USER_KEY, PASSWORD_KEY]).values_list("pk", flat=True))
    assert len(created_ids) == 2
    _assert_no_secrets(stdout, stderr, cipher)

    stdout, stderr, error = _run(region.pk, restore=True, apply=True, rollback_file=rollback_file)
    assert error is None
    assert not SidecarEnv.objects.filter(pk__in=created_ids).exists()
    assert _installer_rows(region) == {}
    _assert_no_secrets(stdout, stderr, cipher)


@pytest.mark.django_db
def test_restore_precheck_apply_and_idempotent(regions, tmp_path):
    _, region, _, cipher = regions
    rollback_file = tmp_path / "restore.record"
    stdout, stderr, error = _run(region.pk, apply=True, rollback_file=rollback_file)
    assert error is None
    filled = _installer_rows(region)

    stdout, stderr, error = _run(region.pk, restore=True, rollback_file=rollback_file)
    assert error is None
    assert "可以恢复，尚未写入" in stdout
    assert _installer_rows(region) == filled
    _assert_no_secrets(stdout, stderr, cipher)

    stdout, stderr, error = _run(region.pk, restore=True, apply=True, rollback_file=rollback_file)
    assert error is None
    assert _installer_rows(region) == {}
    _assert_no_secrets(stdout, stderr, cipher)

    stdout, stderr, error = _run(region.pk, restore=True, apply=True, rollback_file=rollback_file)
    assert error is None
    assert "已处于补齐前状态" in stdout
    assert _installer_rows(region) == {}
    _assert_no_secrets(stdout, stderr, cipher)


@pytest.mark.django_db
def test_restore_rejects_tampered_record(regions, tmp_path):
    _, region, _, cipher = regions
    rollback_file = tmp_path / "tampered.record"
    stdout, stderr, error = _run(region.pk, apply=True, rollback_file=rollback_file)
    assert error is None
    filled = _installer_rows(region)
    payload = rollback_file.read_text()
    rollback_file.write_text(payload[:-2] + "xx")
    stdout, stderr, error = _run(region.pk, restore=True, apply=True, rollback_file=rollback_file)
    assert error is not None
    assert _installer_rows(region) == filled
    _assert_no_secrets(stdout, stderr, cipher, error)


@pytest.mark.django_db
def test_restore_rejects_cross_region_record(regions, tmp_path):
    _, region, other, cipher = regions
    rollback_file = tmp_path / "cross.record"
    stdout, stderr, error = _run(region.pk, apply=True, rollback_file=rollback_file)
    assert error is None
    other_before = _installer_rows(other)
    stdout, stderr, error = _run(other.pk, restore=True, apply=True, rollback_file=rollback_file)
    assert error is not None
    assert "不匹配" in str(error)
    assert _installer_rows(other) == other_before
    _assert_no_secrets(stdout, stderr, cipher, error)


@pytest.mark.django_db
def test_restore_rejects_modified_rows_without_writing(regions, tmp_path):
    _, region, _, cipher = regions
    rollback_file = tmp_path / "modified.record"
    stdout, stderr, error = _run(region.pk, apply=True, rollback_file=rollback_file)
    assert error is None
    row = SidecarEnv.objects.get(cloud_region=region, key=USER_KEY)
    row.value = "replacement-installer-user"
    row.save(update_fields=["value"])
    modified = _installer_rows(region)
    stdout, stderr, error = _run(region.pk, restore=True, apply=True, rollback_file=rollback_file)
    assert error is not None
    assert "已变化" in str(error)
    assert _installer_rows(region) == modified
    _assert_no_secrets(stdout, stderr, cipher, error)


@pytest.mark.django_db
def test_backfill_and_restore_refresh_envconfig_cache(regions, tmp_path, django_capture_on_commit_callbacks):
    _, region, _, cipher = regions
    rollback_file = tmp_path / "cache.record"
    with override_settings(CACHES=LOCMEM_CACHE):
        cache.clear()
        primed = RegionService.get_cloud_region_envconfig(region.pk)
        assert USER_KEY not in primed
        with django_capture_on_commit_callbacks(execute=True):
            stdout, stderr, error = _run(region.pk, apply=True, rollback_file=rollback_file)
        assert error is None
        filled = RegionService.get_cloud_region_envconfig(region.pk)
        assert filled[USER_KEY] == INSTALLER_USERNAME
        assert filled[PASSWORD_KEY] == INSTALLER_PASSWORD_PLAIN
        _assert_no_secrets(stdout, stderr, cipher)

        with django_capture_on_commit_callbacks(execute=True):
            stdout, stderr, error = _run(region.pk, restore=True, apply=True, rollback_file=rollback_file)
        assert error is None
        restored = RegionService.get_cloud_region_envconfig(region.pk)
        assert USER_KEY not in restored
        assert PASSWORD_KEY not in restored
        _assert_no_secrets(stdout, stderr, cipher)
