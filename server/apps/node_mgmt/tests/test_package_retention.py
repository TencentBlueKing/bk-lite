"""包初始化命令按组保留最近 N 个系统版本。

JetStream 只 mock upload_file_to_s3 / delete_s3_file。命令入口用 call_command。
"""

import logging
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from apps.node_mgmt.constants.installer import InstallerConstants
from apps.node_mgmt.models import CloudRegion, Collector, PackageVersion
from apps.node_mgmt.models.installer import CollectorTask, ControllerBulkBatch, ControllerManualInstall, ControllerTask, ControllerTaskNode
from apps.node_mgmt.services.package import PackageService

pytestmark = pytest.mark.django_db

COLLECTOR_OBJECT = "retain-collector"
CONTROLLER_OBJECT = "Controller"
FILE_NAME = "pkg.bin"
PLAN_TEMPLATE = (
    "event=package_retention_plan package_type=%s os=%s cpu_architecture=%s object=%s "
    "keep_versions=%s delete_versions=%s protected_count=%s dry_run=%s"
)
RESULT_TEMPLATE = "event=package_retention_result deleted=%s failed=%s"
FAIL_TEMPLATE = "event=package_retention_delete_failed package_id=%s version=%s failed_stage=%s error_type=%s"
DELETE_SENTINEL = "RETENTION_DELETE_SENTINEL_ZzQ9mK2p"


class _ObjectStore:
    def __init__(self):
        self.puts: list[str] = []
        self.deletes: list[str] = []
        self.fail_on_delete = None

    async def put(self, file, path):
        self.puts.append(path)

    async def delete(self, path):
        if self.fail_on_delete and self.fail_on_delete(path):
            raise RuntimeError(DELETE_SENTINEL)
        self.deletes.append(path)


@pytest.fixture
def object_store():
    store = _ObjectStore()
    with (
        patch("apps.node_mgmt.services.package.upload_file_to_s3", store.put),
        patch("apps.node_mgmt.services.package.delete_s3_file", store.delete),
    ):
        yield store


def _pkg_file(tmp_path):
    path = tmp_path / FILE_NAME
    path.write_bytes(b"retention-payload")
    return str(path)


def _create_package(version, **overrides):
    data = {
        "type": "collector",
        "os": "linux",
        "cpu_architecture": "x86_64",
        "object": COLLECTOR_OBJECT,
        "version": version,
        "name": FILE_NAME,
        "created_by": "system",
        "updated_by": "system",
        "status": PackageVersion.STATUS_READY,
    }
    data.update(overrides)
    return PackageVersion.objects.create(**data)


def _group_qs(**overrides):
    filters = {
        "type": "collector",
        "os": "linux",
        "cpu_architecture": "x86_64",
        "object": COLLECTOR_OBJECT,
    }
    filters.update(overrides)
    return PackageVersion.objects.filter(**filters)


def _versions(**overrides):
    return set(_group_qs(**overrides).values_list("version", flat=True))


def _run_collector(tmp_path, version, **extra):
    options = {
        "os": "linux",
        "cpu_architecture": "x86_64",
        "object": COLLECTOR_OBJECT,
        "pk_version": version,
        "file_path": _pkg_file(tmp_path),
    }
    options.update(extra)
    call_command("collector_package_init", **options)


def _run_controller(tmp_path, version, **extra):
    options = {
        "os": "linux",
        "cpu_architecture": "x86_64",
        "object": CONTROLLER_OBJECT,
        "pk_version": version,
        "file_path": _pkg_file(tmp_path),
    }
    options.update(extra)
    call_command("controller_package_init", **options)


def _seed_collector_versions(versions):
    return [_create_package(version) for version in versions]


def _final_path(row):
    return PackageService.build_file_path(row)


def _legacy_path(row):
    return PackageService.build_legacy_file_path(row)


def _region():
    return CloudRegion.objects.create(name="retain-region")


def _create_collector(imported_package_version):
    return Collector.objects.create(
        id="retain-collector-linux",
        name=COLLECTOR_OBJECT,
        service_type="svc",
        node_operating_system="linux",
        cpu_architecture="x86_64",
        executable_path="/bin/collector",
        execute_parameters="",
        imported_package_version=imported_package_version,
    )


def test_t1_without_keep_versions_does_not_delete(object_store, tmp_path):
    _seed_collector_versions(["1.0.1", "1.0.2"])
    _run_collector(tmp_path, "1.0.3")

    assert _versions() == {"1.0.1", "1.0.2", "1.0.3"}
    deleted_old = [path for path in object_store.deletes if "/1.0.1/" in path or "/1.0.2/" in path]
    assert deleted_old == []


def test_t2_keep_two_highest_versions_and_delete_both_paths(object_store, tmp_path):
    rows = {row.version: row for row in _seed_collector_versions(["1.0.1", "1.0.2", "1.0.3", "1.0.4"])}
    _run_collector(tmp_path, "1.0.5", keep_versions=2)

    assert _versions() == {"1.0.4", "1.0.5"}
    for version in ("1.0.1", "1.0.2", "1.0.3"):
        row = rows[version]
        assert _final_path(row) in object_store.deletes
        assert _legacy_path(row) in object_store.deletes


def test_t3_later_uploaded_lower_version_is_deleted(object_store, tmp_path):
    _seed_collector_versions(["2.0.0", "2.1.0"])
    _run_collector(tmp_path, "1.4.9")
    _run_collector(tmp_path, "2.1.0", keep_versions=2)

    assert _versions() == {"2.0.0", "2.1.0"}
    assert "1.4.9" not in _versions()


def test_t4_four_segment_version_keeps_higher_tuple(object_store, tmp_path):
    _seed_collector_versions(["1.0.0.1"])
    _run_collector(tmp_path, "1.0.0.2", keep_versions=1)

    assert _versions() == {"1.0.0.2"}


def test_t5_unparsed_versions_are_kept_and_do_not_occupy_slots(object_store, tmp_path):
    _create_package("latest")
    _create_package("1.0.0-beta")
    _seed_collector_versions(["1.0.1", "1.0.2"])
    _run_collector(tmp_path, "1.0.3", keep_versions=1)

    assert _versions() == {"latest", "1.0.0-beta", "1.0.3"}


def test_t6_page_upload_is_kept_and_does_not_occupy_slots(object_store, tmp_path):
    _create_package("9.9.9", created_by="admin", updated_by="admin")
    _seed_collector_versions(["1.0.1", "1.0.2"])
    _run_collector(tmp_path, "1.0.3", keep_versions=1)

    assert _versions() == {"9.9.9", "1.0.3"}
    assert PackageVersion.objects.get(object=COLLECTOR_OBJECT, version="9.9.9").created_by == "admin"


def test_t7_current_oldest_upload_is_protected(object_store, tmp_path):
    _seed_collector_versions(["1.0.2", "1.0.3"])
    _run_collector(tmp_path, "1.0.1", keep_versions=1)

    assert _versions() == {"1.0.1", "1.0.3"}


def _assert_protected_or_deleted(tmp_path, old_row, *, kept):
    _run_collector(tmp_path, "1.0.3", keep_versions=1)
    remaining = _versions()
    if kept:
        assert old_row.version in remaining
        assert "1.0.3" in remaining
        assert "1.0.2" not in remaining
    else:
        assert remaining == {"1.0.3"}


def test_t8_current_command_row_is_protected(object_store, tmp_path):
    _seed_collector_versions(["1.0.2", "1.0.3"])
    _run_collector(tmp_path, "1.0.1", keep_versions=1)
    assert "1.0.1" in _versions()
    assert "1.0.3" in _versions()


def test_t8_controller_task_unfinished_kept_finished_deleted(object_store, tmp_path):
    region = _region()
    old = _create_package("1.0.1", type="controller", object=CONTROLLER_OBJECT)
    _create_package("1.0.2", type="controller", object=CONTROLLER_OBJECT)
    _create_package("1.0.3", type="controller", object=CONTROLLER_OBJECT)
    task = ControllerTask.objects.create(
        cloud_region=region,
        type="install",
        status="waiting",
        package_version_id=old.id,
    )

    _run_controller(tmp_path, "1.0.3", keep_versions=1)
    assert _versions(type="controller", object=CONTROLLER_OBJECT) == {"1.0.1", "1.0.3"}

    task.status = "finished"
    task.save(update_fields=["status"])
    _create_package("1.0.2", type="controller", object=CONTROLLER_OBJECT)
    _run_controller(tmp_path, "1.0.3", keep_versions=1)
    assert _versions(type="controller", object=CONTROLLER_OBJECT) == {"1.0.3"}


def test_t8_controller_task_node_unfinished_kept_finished_deleted(object_store, tmp_path):
    region = _region()
    old = _create_package("1.0.1", type="controller", object=CONTROLLER_OBJECT)
    _create_package("1.0.2", type="controller", object=CONTROLLER_OBJECT)
    _create_package("1.0.3", type="controller", object=CONTROLLER_OBJECT)
    task = ControllerTask.objects.create(
        cloud_region=region,
        type="install",
        status="finished",
        package_version_id=0,
    )
    node = ControllerTaskNode.objects.create(
        task=task,
        ip="10.0.0.8",
        os="linux",
        port=22,
        username="root",
        password="",
        status="running",
        resolved_package_version_id=old.id,
    )

    _run_controller(tmp_path, "1.0.3", keep_versions=1)
    assert _versions(type="controller", object=CONTROLLER_OBJECT) == {"1.0.1", "1.0.3"}

    node.status = "success"
    node.save(update_fields=["status"])
    _create_package("1.0.2", type="controller", object=CONTROLLER_OBJECT)
    _run_controller(tmp_path, "1.0.3", keep_versions=1)
    assert _versions(type="controller", object=CONTROLLER_OBJECT) == {"1.0.3"}


def test_t8_collector_task_unfinished_kept_finished_deleted(object_store, tmp_path):
    old = _create_package("1.0.1")
    _create_package("1.0.2")
    _create_package("1.0.3")
    task = CollectorTask.objects.create(type="install", status="waiting", package_version_id=old.id)

    _assert_protected_or_deleted(tmp_path, old, kept=True)

    task.status = "success"
    task.save(update_fields=["status"])
    _create_package("1.0.2")
    _run_collector(tmp_path, "1.0.3", keep_versions=1)
    assert _versions() == {"1.0.3"}


def test_t8_bulk_batch_active_kept_inactive_deleted(object_store, tmp_path):
    region = _region()
    old = _create_package("1.0.1", type="controller", object=CONTROLLER_OBJECT)
    _create_package("1.0.2", type="controller", object=CONTROLLER_OBJECT)
    _create_package("1.0.3", type="controller", object=CONTROLLER_OBJECT)
    batch = ControllerBulkBatch.objects.create(
        token="retain-bulk-token",
        cloud_region=region,
        organization_id=1,
        package_version_id=old.id,
        max_success_count=1,
        expires_at=timezone.now() + timedelta(days=1),
        status=InstallerConstants.BULK_STATUS_ACTIVE,
    )

    _run_controller(tmp_path, "1.0.3", keep_versions=1)
    assert _versions(type="controller", object=CONTROLLER_OBJECT) == {"1.0.1", "1.0.3"}

    batch.status = InstallerConstants.BULK_STATUS_EXPIRED
    batch.save(update_fields=["status"])
    _create_package("1.0.2", type="controller", object=CONTROLLER_OBJECT)
    _run_controller(tmp_path, "1.0.3", keep_versions=1)
    assert _versions(type="controller", object=CONTROLLER_OBJECT) == {"1.0.3"}


def test_t8_manual_install_token_window_kept_expired_deleted(object_store, tmp_path):
    region = _region()
    old = _create_package("1.0.1", type="controller", object=CONTROLLER_OBJECT)
    _create_package("1.0.2", type="controller", object=CONTROLLER_OBJECT)
    _create_package("1.0.3", type="controller", object=CONTROLLER_OBJECT)
    record = ControllerManualInstall.objects.create(
        cloud_region=region,
        organization_id=1,
        package_version_id=old.id,
        os="linux",
        cpu_architecture="x86_64",
    )

    _run_controller(tmp_path, "1.0.3", keep_versions=1)
    assert _versions(type="controller", object=CONTROLLER_OBJECT) == {"1.0.1", "1.0.3"}

    ControllerManualInstall.objects.filter(pk=record.pk).update(
        created_at=timezone.now() - timedelta(seconds=InstallerConstants.INSTALL_TOKEN_EXPIRE_TIME + 5)
    )
    _create_package("1.0.2", type="controller", object=CONTROLLER_OBJECT)
    _run_controller(tmp_path, "1.0.3", keep_versions=1)
    assert _versions(type="controller", object=CONTROLLER_OBJECT) == {"1.0.3"}


def test_t8_collector_imported_version_is_protected(object_store, tmp_path):
    old = _create_package("1.0.1")
    _create_package("1.0.2")
    _create_package("1.0.3")
    collector = _create_collector("1.0.1")

    _assert_protected_or_deleted(tmp_path, old, kept=True)

    collector.imported_package_version = ""
    collector.save(update_fields=["imported_package_version"])
    _create_package("1.0.2")
    _run_collector(tmp_path, "1.0.3", keep_versions=1)
    assert _versions() == {"1.0.3"}


def test_t9_unknown_task_status_is_protected(object_store, tmp_path):
    old = _create_package("1.0.1")
    _create_package("1.0.2")
    _create_package("1.0.3")
    CollectorTask.objects.create(type="install", status="mystery", package_version_id=old.id)

    _run_collector(tmp_path, "1.0.3", keep_versions=1)
    assert _versions() == {"1.0.1", "1.0.3"}


def test_t10_other_groups_are_untouched(object_store, tmp_path):
    _seed_collector_versions(["1.0.1", "1.0.2", "1.0.3"])
    other_arch = _create_package("1.0.1", cpu_architecture="arm64")
    other_object = _create_package("1.0.1", object="other-collector")
    other_type = _create_package("1.0.1", type="controller", object=CONTROLLER_OBJECT)

    _run_collector(tmp_path, "1.0.3", keep_versions=1)

    assert _versions() == {"1.0.3"}
    assert PackageVersion.objects.filter(pk=other_arch.pk).exists()
    assert PackageVersion.objects.filter(pk=other_object.pk).exists()
    assert PackageVersion.objects.filter(pk=other_type.pk).exists()
    assert _final_path(other_arch) not in object_store.deletes
    assert _final_path(other_object) not in object_store.deletes
    assert _final_path(other_type) not in object_store.deletes


def test_t11_dry_run_prints_plan_without_deleting(object_store, tmp_path, caplog):
    _seed_collector_versions(["1.0.1", "1.0.2", "1.0.3", "1.0.4"])
    with caplog.at_level(logging.INFO, logger="node"):
        _run_collector(tmp_path, "1.0.5", keep_versions=2, dry_run=True)

    assert _versions() == {"1.0.1", "1.0.2", "1.0.3", "1.0.4", "1.0.5"}
    deleted_old = [path for path in object_store.deletes if any(f"/{version}/" in path for version in ("1.0.1", "1.0.2", "1.0.3"))]
    assert deleted_old == []
    plan_records = [record for record in caplog.records if record.name == "node" and record.msg == PLAN_TEMPLATE]
    assert len(plan_records) == 1
    formatted = plan_records[0].getMessage()
    assert "1.0.1" in formatted
    assert "1.0.2" in formatted
    assert "1.0.3" in formatted
    assert "dry_run=True" in formatted


def test_t12_single_delete_failure_continues_and_rerun_converges(object_store, tmp_path):
    rows = {row.version: row for row in _seed_collector_versions(["1.0.1", "1.0.2", "1.0.3", "1.0.4"])}
    fail_version = {"value": "1.0.1"}

    def fail_old(path):
        return fail_version["value"] is not None and f"/{fail_version['value']}/" in path

    object_store.fail_on_delete = fail_old
    _run_collector(tmp_path, "1.0.5", keep_versions=2)

    remaining = {row.version: row.status for row in _group_qs()}
    assert remaining["1.0.4"] == PackageVersion.STATUS_READY
    assert remaining["1.0.5"] == PackageVersion.STATUS_READY
    assert remaining["1.0.1"] == PackageVersion.STATUS_DELETING
    assert "1.0.2" not in remaining
    assert "1.0.3" not in remaining

    fail_version["value"] = None
    _run_collector(tmp_path, "1.0.5", keep_versions=2)
    assert _versions() == {"1.0.4", "1.0.5"}
    assert not PackageVersion.objects.filter(pk=rows["1.0.1"].pk).exists()


def test_t13_existing_version_skip_still_runs_retention(object_store, tmp_path):
    _seed_collector_versions(["1.0.1", "1.0.2", "1.0.3", "1.0.4"])
    puts_before = list(object_store.puts)
    _run_collector(tmp_path, "1.0.4", keep_versions=2)

    assert object_store.puts == puts_before
    assert _versions() == {"1.0.3", "1.0.4"}


def test_t14_invalid_retention_flags_raise_before_upload(object_store, tmp_path):
    file_path = _pkg_file(tmp_path)
    with pytest.raises(CommandError):
        call_command(
            "collector_package_init",
            os="linux",
            cpu_architecture="x86_64",
            object=COLLECTOR_OBJECT,
            pk_version="1.0.1",
            file_path=file_path,
            keep_versions=0,
        )
    with pytest.raises(CommandError):
        call_command(
            "controller_package_init",
            os="linux",
            cpu_architecture="x86_64",
            object=CONTROLLER_OBJECT,
            pk_version="1.0.1",
            file_path=file_path,
            dry_run=True,
        )

    assert object_store.puts == []
    assert object_store.deletes == []
    assert PackageVersion.objects.filter(object__in=[COLLECTOR_OBJECT, CONTROLLER_OBJECT]).count() == 0


def test_t15_retention_logs_keep_template_and_omit_exception_body(object_store, tmp_path, caplog):
    old = _create_package("1.0.1")
    _create_package("1.0.2")
    _create_package("1.0.3")
    object_store.fail_on_delete = lambda path: "/1.0.1/" in path

    with caplog.at_level(logging.DEBUG, logger="node"):
        _run_collector(tmp_path, "1.0.3", keep_versions=1)

    plan_records = [record for record in caplog.records if record.msg == PLAN_TEMPLATE]
    result_records = [record for record in caplog.records if record.msg == RESULT_TEMPLATE]
    fail_records = [record for record in caplog.records if record.msg == FAIL_TEMPLATE]
    assert len(plan_records) == 1
    assert plan_records[0].args[0] == "collector"
    assert isinstance(plan_records[0].args, tuple)
    assert len(result_records) == 1
    assert result_records[0].args == (1, 1)
    formatted_result = result_records[0].getMessage()
    assert "deleted=1" in formatted_result
    assert "failed=1" in formatted_result

    assert len(fail_records) == 1
    warning = fail_records[0]
    assert warning.levelno == logging.WARNING
    assert warning.exc_info is None
    assert warning.args[0] == old.id
    assert warning.args[1] == "1.0.1"
    assert warning.args[2] == "delete_object"
    assert warning.args[3] == "RuntimeError"
    formatted_warning = warning.getMessage()
    full_output = "\n".join(logging.Formatter().format(record) for record in caplog.records)
    assert DELETE_SENTINEL not in formatted_warning
    assert DELETE_SENTINEL not in full_output
    assert "Traceback" not in full_output

    old.refresh_from_db()
    assert old.status == PackageVersion.STATUS_DELETING
    assert _versions() == {"1.0.1", "1.0.3"}
