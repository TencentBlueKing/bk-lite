"""补丁目标 Excel 导入。"""

from io import BytesIO
from unittest.mock import patch
from urllib.parse import unquote

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook, load_workbook

from apps.node_mgmt.models import CloudRegion
from apps.patch_mgmt.constants import ConnectivityStatus, PatchTargetSource
from apps.patch_mgmt.models import PatchTarget
from apps.patch_mgmt.services.target_import import NODE_IMPORT_LOCKED, _targets_for_id
from apps.patch_mgmt.services.target_import_excel import (
    FAILURE_REASON_HEADER,
    TARGET_HEADERS,
    TargetImportFileError,
    build_target_import_failures,
    build_target_import_template,
    load_target_import_rows,
)
from apps.system_mgmt.models import Group

pytestmark = [pytest.mark.django_db]

IMPORT_URL = "/api/v1/patch_mgmt/api/patch_target/import/"
TEMPLATE_URL = "/api/v1/patch_mgmt/api/patch_target/import_template/"
BATCH_URL = "/api/v1/patch_mgmt/api/patch_target/batch_check_connectivity/"
SECRET_COLUMNS = {"密码", "私钥", "密钥口令", "SSH 私钥"}


def _sheet(rows, headers=None, sheet_name="目标"):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    sheet.append(list(headers if headers is not None else TARGET_HEADERS))
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _upload(content, name="targets.xlsx"):
    return SimpleUploadedFile(name, content, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _line(
    target_id="",
    name="web-01",
    os_name="Linux",
    region="默认区域",
    ip="10.0.0.8",
    org="运维组",
    port="22",
    scheme="",
    username="root",
    ssh_type="密码",
):
    return [target_id, name, os_name, region, ip, org, port, scheme, username, ssh_type]


def _windows(**kwargs):
    values = {"os_name": "Windows", "port": "5986", "scheme": "HTTPS", "username": "Administrator", "ssh_type": ""}
    values.update(kwargs)
    return _line(**values)


def _prepare():
    group = Group.objects.filter(id=1).first()
    if group is None:
        Group.objects.create(id=1, name="运维组", parent_id=0)
    elif group.name != "运维组":
        group.name = "运维组"
        group.save(update_fields=["name"])
    return CloudRegion.objects.create(name="默认区域")


def _reasons(response):
    return {item["row"]: item["reason"] for item in response.data["failed"]}


def _post(client, rows):
    return client.post(IMPORT_URL, {"file": _upload(_sheet(rows))}, format="multipart")


class TestPatchTargetImport:
    def test_template_download_has_patch_columns_and_no_secret_columns(self, su_client):
        response = su_client.get(TEMPLATE_URL)
        assert response.status_code == 200
        assert "目标导入模板.xlsx" in unquote(response["Content-Disposition"])
        workbook = load_workbook(BytesIO(response.content))
        sheet = workbook["目标"]
        header = [cell.value for cell in sheet[4][: len(TARGET_HEADERS)]]
        assert header == list(TARGET_HEADERS)
        assert SECRET_COLUMNS.isdisjoint(TARGET_HEADERS)
        assert "执行驱动" not in TARGET_HEADERS
        assert "凭据名称" not in TARGET_HEADERS
        joined = " ".join(TARGET_HEADERS)
        assert "密码" not in joined
        assert "私钥" not in joined
        assert "密钥口令" not in joined
        assert sheet["A5"].value is None
        assert sheet["B5"].value == "示例-新增-linux"
        assert sheet["C6"].value == "Windows"
        assert sheet["H5"].value is None
        assert sheet["J6"].value is None
        guide = "\n".join(str(workbook["填写说明"][f"A{index}"].value or "") for index in range(1, 12))
        assert "密码" in guide
        assert "私钥" in guide
        sheet_guide = "\n".join(str(sheet.cell(index, 1).value or "") for index in range(1, 4))
        prompt = next(item.prompt for item in sheet.data_validations.dataValidation if item.promptTitle == "目标编号")
        joined_copy = "\n".join([guide, sheet_guide, prompt, str(sheet.cell(5, 11).value or ""), str(sheet.cell(6, 11).value or "")])
        assert "目标编号" in joined_copy
        assert "名称和 IP" in joined_copy
        assert "留空时，同一组织下的名称或相同 IP" not in joined_copy
        assert "整批不写入" not in joined_copy

    def test_unchanged_template_creates_nothing(self, su_client):
        region = _prepare()
        existing = PatchTarget.objects.create(name="keep", ip="10.9.0.1", team=[1], cloud_region_id=region.id, ssh_password="keep-secret")
        before = (existing.name, existing.ip, existing.ssh_password, existing.updated_at)
        downloaded = su_client.get(TEMPLATE_URL)
        response = su_client.post(IMPORT_URL, {"file": _upload(downloaded.content, "目标导入模板.xlsx")}, format="multipart")
        assert response.status_code == 200
        assert response.data["created"] == []
        assert response.data["updated"] == []
        reasons = _reasons(response)
        assert "找不到组织" in reasons[5]
        assert "目标编号必须是正整数" in reasons[6]
        existing.refresh_from_db()
        assert (existing.name, existing.ip, existing.ssh_password, existing.updated_at) == before

    def test_create_update_unknown_duplicate_and_same_ip_is_not_the_key(self, su_client):
        region = _prepare()
        existing = PatchTarget.objects.create(
            name="web-01",
            ip="10.0.0.8",
            ssh_user="root",
            ssh_password="keep-secret",
            ssh_credential_type="password",
            team=[1],
            cloud_region_id=region.id,
            connectivity_status=ConnectivityStatus.CONNECTED,
        )
        response = _post(
            su_client,
            [
                _line(name="web-01", ip="10.0.0.8"),
                _line(name="web-02", ip="10.0.0.8"),
                _line(target_id=existing.id, name="renamed", ip="10.0.0.9", username="ops"),
                _line(target_id=999999, name="missing", ip="10.0.0.7"),
                _line(target_id=existing.id, name="again", ip="10.0.0.6"),
            ],
        )
        assert response.status_code == 200
        assert [item["name"] for item in response.data["created"]] == ["web-02"]
        assert response.data["updated"][0]["id"] == existing.id
        assert response.data["updated"][0]["name"] == "renamed"
        reasons = _reasons(response)
        assert reasons[2] == "「目标名称」同组织下已存在同名目标"
        assert reasons[5] == "「目标编号」找不到目标编号"
        assert reasons[6] == "「目标编号」表格内目标编号重复"
        assert not PatchTarget.objects.filter(name="missing").exists()
        created = PatchTarget.objects.get(name="web-02")
        assert created.ip == "10.0.0.8"
        assert created.ssh_password == ""
        assert created.source_type == PatchTargetSource.MANUAL
        assert created.node_id == ""
        existing.refresh_from_db()
        assert existing.name == "renamed"
        assert existing.ip == "10.0.0.9"
        assert existing.ssh_user == "ops"
        assert existing.ssh_password == "keep-secret"
        assert existing.connectivity_status == ConnectivityStatus.UNKNOWN
        assert PatchTarget.objects.filter(name="web-01").count() == 0

    def test_duplicate_target_id_writes_nothing(self, su_client):
        region = _prepare()
        existing = PatchTarget.objects.create(name="web-01", ip="10.0.0.8", team=[1], cloud_region_id=region.id, ssh_password="keep")
        response = _post(
            su_client,
            [
                _line(target_id=existing.id, name="first", ip="10.0.0.8"),
                _line(name="fresh", ip="10.0.0.10"),
                _line(target_id=existing.id, name="again", ip="10.0.0.6"),
            ],
        )
        assert [item["name"] for item in response.data["created"]] == ["fresh"]
        assert [item["id"] for item in response.data["updated"]] == [existing.id]
        assert response.data["updated"][0]["name"] == "first"
        assert _reasons(response)[4] == "「目标编号」表格内目标编号重复"
        existing.refresh_from_db()
        assert existing.name == "first"
        assert PatchTarget.objects.filter(name="fresh").exists()
        assert not PatchTarget.objects.filter(name="again").exists()

    def test_multiple_target_matches_fail_only_that_row(self, su_client, monkeypatch):
        _prepare()
        first = PatchTarget(name="one")
        second = PatchTarget(name="two")

        def many(target_id):
            if target_id == 42:
                return [first, second]
            return _targets_for_id(target_id)

        monkeypatch.setattr("apps.patch_mgmt.services.target_import._targets_for_id", many)
        response = _post(
            su_client,
            [
                _line(name="created", ip="10.1.0.1"),
                _line(target_id=42, name="ambiguous", ip="10.1.0.2"),
            ],
        )
        assert response.status_code == 200
        assert response.data["created"][0]["name"] == "created"
        assert _reasons(response)[3] == "「目标编号」匹配到多个目标"
        assert not PatchTarget.objects.filter(name="ambiguous").exists()

    def test_validation_error_writes_nothing_and_names_the_column(self, su_client):
        _prepare()
        response = _post(
            su_client,
            [
                _line(name="", ip="10.2.0.1"),
                _line(name="bad-ip", ip="10.2.0"),
                _line(name="bad-os", ip="10.2.0.3", os_name="Unix"),
                _line(name="linux-scheme", ip="10.2.0.4", scheme="HTTP"),
                _line(name="linux-type", ip="10.2.0.5", ssh_type=""),
                _windows(name="win-type", ip="10.2.0.6", ssh_type="密码"),
                _windows(name="win-scheme", ip="10.2.0.7", scheme=""),
                _line(name="no-user", ip="10.2.0.8", username=""),
                _line(name="no-port", ip="10.2.0.9", port=""),
                _line(name="good-linux", ip="10.2.0.10"),
                _windows(name="good-windows", ip="10.2.0.11"),
            ],
        )
        assert response.status_code == 200
        reasons = _reasons(response)
        assert reasons[2] == "「目标名称」目标名称必填"
        assert reasons[3] == "「IP」IP 地址不合法"
        assert reasons[4] == "「操作系统」操作系统只能填写 Linux 或 Windows"
        assert reasons[5] == "「协议」Linux 目标的协议必须留空"
        assert reasons[6] == "「SSH 凭据类型」Linux 目标必须填写 SSH 凭据类型"
        assert reasons[7] == "「SSH 凭据类型」SSH 凭据类型必须留空"
        assert reasons[8] == "「协议」Windows 目标必须填写协议"
        assert reasons[9] == "「用户名」用户名必填"
        assert reasons[10] == "「端口」端口必须是 1 到 65535 的整数"
        created = {item["name"]: item["id"] for item in response.data["created"]}
        assert set(created) == {"good-linux", "good-windows"}
        linux = PatchTarget.objects.get(id=created["good-linux"])
        assert linux.os_type == "linux"
        assert linux.ssh_port == 22
        assert linux.ssh_user == "root"
        assert linux.ssh_credential_type == "password"
        assert linux.ssh_password == ""
        assert linux.winrm_user == ""
        windows = PatchTarget.objects.get(id=created["good-windows"])
        assert windows.os_type == "windows"
        assert windows.winrm_port == 5986
        assert windows.winrm_scheme == "https"
        assert windows.winrm_user == "Administrator"
        assert windows.winrm_password == ""
        assert windows.ssh_user == ""
        assert not PatchTarget.objects.filter(name__in=["bad-ip", "bad-os", "linux-scheme", "win-type"]).exists()

    def test_missing_region_or_org_writes_nothing(self, su_client):
        _prepare()
        Group.objects.create(name="运维组", parent_id=99)
        Group.objects.create(name="平台组", parent_id=0)
        response = _post(
            su_client,
            [
                _line(name="dup-org", ip="10.3.0.1"),
                _line(name="missing-region", ip="10.3.0.2", region="没有区域", org="平台组"),
                _line(name="blank-org", ip="10.3.0.3", org=""),
            ],
        )
        assert response.data["created"] == []
        reasons = _reasons(response)
        assert reasons[2] == "「所属组织」组织名称不唯一"
        assert reasons[3] == "「云区域」云区域对不上"
        assert reasons[4] == "「所属组织」所属组织必填"
        Group.objects.filter(name="运维组", parent_id=99).delete()
        response = _post(su_client, [_line(name="ok", ip="10.3.1.1"), _line(name="bad", ip="10.3.1.2", region="没有区域")])
        assert [item["name"] for item in response.data["created"]] == ["ok"]
        assert _reasons(response)[3] == "「云区域」云区域对不上"

    def test_permission_rows_fail_without_blocking_allowed_rows(self, api_client, authenticated_user, monkeypatch):
        region = _prepare()
        security = Group.objects.create(name="安全组", parent_id=0)
        existing = PatchTarget.objects.create(name="old", ip="10.5.0.1", ssh_user="root", ssh_password="secret", team=[1], cloud_region_id=region.id)
        foreign = PatchTarget.objects.create(
            name="foreign", ip="10.5.0.9", team=[security.id], cloud_region_id=region.id, ssh_password="foreign-secret"
        )
        authenticated_user.is_superuser = False
        authenticated_user.roles = []
        authenticated_user.permission = {"patch": {"patch_target-Add"}}
        authenticated_user.group_list = [{"id": 1, "name": "运维组"}]
        authenticated_user.group_tree = [
            {"id": 1, "name": "运维组", "subGroups": []},
            {"id": security.id, "name": "安全组", "subGroups": []},
        ]
        api_client.cookies["current_team"] = "1"
        monkeypatch.setattr(
            "apps.core.utils.viewset_utils.get_permission_rules",
            lambda *_args, **_kwargs: {"team": [1], "instance": []},
        )
        response = _post(
            api_client,
            [
                _line(name="created", ip="10.5.0.2"),
                _line(target_id=existing.id, name="hacked", ip="10.5.0.1"),
                _line(name="outside", ip="10.5.0.3", org="安全组"),
            ],
        )
        assert response.status_code == 200
        assert response.data["created"][0]["name"] == "created"
        reasons = _reasons(response)
        assert reasons[3] == "无权修改该目标"
        assert reasons[4] == "「所属组织」无权使用组织「安全组」"
        existing.refresh_from_db()
        assert existing.name == "old"

        authenticated_user.permission = {"patch": {"patch_target-Edit"}}
        response = _post(
            api_client,
            [
                _line(name="nope", ip="10.5.0.4"),
                _line(target_id=existing.id, name="edited", ip="10.5.0.5", username="ops"),
                _line(target_id=foreign.id, name="stolen", ip="10.5.0.9"),
            ],
        )
        assert response.data["created"] == []
        reasons = _reasons(response)
        assert reasons[2] == "无权新增目标"
        assert response.data["updated"][0]["name"] == "edited"
        assert reasons[4] == "无权修改该目标"
        existing.refresh_from_db()
        foreign.refresh_from_db()
        assert existing.name == "edited"
        assert existing.ssh_password == "secret"
        assert foreign.name == "foreign"
        assert foreign.ssh_password == "foreign-secret"

    def test_node_synced_basic_info_is_not_rewritten(self, su_client):
        region = _prepare()
        node = PatchTarget.objects.create(
            name="node-host",
            ip="10.8.0.1",
            os_type="linux",
            source_type=PatchTargetSource.NODE_MGMT,
            node_id="node-1",
            arch="x86_64",
            cloud_region_id=region.id,
            team=[1],
            ssh_user="root",
            ssh_password="keep-secret",
        )
        before = (
            node.name,
            node.ip,
            node.os_type,
            node.cloud_region_id,
            node.node_id,
            node.arch,
            node.source_type,
            list(node.team),
            node.ssh_user,
            node.ssh_password,
            node.updated_at,
        )
        response = _post(
            su_client,
            [
                _line(name="manual-ok", ip="10.8.0.2"),
                _line(
                    target_id=node.id,
                    name="rewritten",
                    ip="10.8.0.3",
                    os_name="Windows",
                    port="5986",
                    scheme="HTTPS",
                    username="Administrator",
                    ssh_type="",
                ),
            ],
        )
        assert [item["name"] for item in response.data["created"]] == ["manual-ok"]
        assert response.data["updated"] == []
        assert _reasons(response)[3] == f"「目标编号」{NODE_IMPORT_LOCKED}"
        node.refresh_from_db()
        assert (
            node.name,
            node.ip,
            node.os_type,
            node.cloud_region_id,
            node.node_id,
            node.arch,
            node.source_type,
            list(node.team),
            node.ssh_user,
            node.ssh_password,
            node.updated_at,
        ) == before

    def test_file_level_rejection_writes_nothing(self, su_client):
        _prepare()
        before = PatchTarget.objects.count()
        response = su_client.post(
            IMPORT_URL,
            {"file": _upload(_sheet([_line()], headers=[*TARGET_HEADERS, "密码"]))},
            format="multipart",
        )
        assert response.status_code == 400
        assert "未知列" in response.data["message"]
        assert PatchTarget.objects.count() == before
        rejected = su_client.post(IMPORT_URL, {"file": _upload(b"not-excel", name="targets.xls")}, format="multipart")
        assert rejected.status_code == 400
        assert ".xlsx" in rejected.data["message"]
        assert PatchTarget.objects.count() == before

    def test_batch_connectivity_uses_existing_probe_task(self, su_client, monkeypatch):
        _prepare()
        calls = []
        monkeypatch.setattr("apps.patch_mgmt.tasks.probe_target_connectivity.delay", lambda target_id: calls.append(target_id))
        imported = _post(su_client, [_line(name="probe-a", ip="10.7.0.1"), _line(name="probe-b", ip="10.7.0.2")])
        assert calls == []
        ids = [item["id"] for item in imported.data["created"]]
        PatchTarget.objects.filter(id=ids[0]).update(connectivity_status=ConnectivityStatus.CONNECTED)
        response = su_client.post(BATCH_URL, {"target_ids": [*ids, 999999, ids[0]]}, format="json")
        assert response.status_code == 200
        assert [item["target_id"] for item in response.data["queued"]] == ids
        failed = {item["target_id"]: item["reason"] for item in response.data["failed"]}
        assert failed[999999] == "无权检测该目标"
        assert failed[ids[0]] == "目标编号重复"
        assert calls == ids
        assert set(PatchTarget.objects.filter(id__in=ids).values_list("connectivity_status", flat=True)) == {ConnectivityStatus.UNKNOWN}

    def test_batch_connectivity_skips_targets_outside_permission(self, api_client, authenticated_user, monkeypatch):
        region = _prepare()
        allowed = PatchTarget.objects.create(name="allowed", ip="10.7.1.1", team=[1], cloud_region_id=region.id)
        denied = PatchTarget.objects.create(
            name="denied",
            ip="10.7.1.2",
            team=[2],
            cloud_region_id=region.id,
            ssh_password="denied-secret",
            connectivity_status=ConnectivityStatus.CONNECTED,
        )
        authenticated_user.is_superuser = False
        authenticated_user.roles = []
        authenticated_user.permission = {"patch": {"patch_target-Edit"}}
        authenticated_user.group_list = [{"id": 1, "name": "运维组"}]
        api_client.cookies["current_team"] = "1"
        monkeypatch.setattr(
            "apps.core.utils.viewset_utils.get_permission_rules",
            lambda *_args, **_kwargs: {"team": [1], "instance": []},
        )
        calls = []
        monkeypatch.setattr("apps.patch_mgmt.tasks.probe_target_connectivity.delay", lambda target_id: calls.append(target_id))
        response = api_client.post(BATCH_URL, {"target_ids": [allowed.id, denied.id]}, format="json")
        assert response.status_code == 200
        assert calls == [allowed.id]
        assert response.data["failed"] == [{"target_id": denied.id, "reason": "无权检测该目标"}]
        denied.refresh_from_db()
        assert denied.ssh_password == "denied-secret"
        assert denied.connectivity_status == ConnectivityStatus.CONNECTED
        allowed.refresh_from_db()
        assert allowed.connectivity_status == ConnectivityStatus.UNKNOWN

    def test_import_log_has_counts_and_hides_secrets(self, su_client, caplog):
        _prepare()
        sentinel = "SENTINEL-SECRET"
        with patch("apps.patch_mgmt.services.target_import._create_target", side_effect=RuntimeError(sentinel)):
            with caplog.at_level("INFO", logger="patch-mgmt"):
                response = _post(su_client, [_line(name=sentinel)])
        assert response.data["failed"][0]["reason"] == "导入失败"
        assert not PatchTarget.objects.filter(name=sentinel).exists()
        error_records = [record for record in caplog.records if record.levelname == "ERROR"]
        assert len(error_records) == 1
        assert error_records[0].msg == "event=patch_target_import_row_failed row=%s failed_stage=persist error_type=%s"
        assert error_records[0].args == (2, "RuntimeError")
        assert sentinel not in error_records[0].getMessage()
        summary = next(record for record in caplog.records if record.msg == "event=patch_target_import created=%s updated=%s failed=%s")
        assert summary.args == (0, 0, 1)
        assert sentinel not in caplog.text

    def test_failure_workbook_keeps_row_values_and_reason(self):
        content = build_target_import_failures([{"values": _line(name="bad", ip="999"), "reason": "「IP」IP 地址不合法"}])
        sheet = load_workbook(BytesIO(content))["目标"]
        assert [cell.value for cell in sheet[1][: len(TARGET_HEADERS)]] == list(TARGET_HEADERS)
        assert sheet.cell(1, len(TARGET_HEADERS) + 1).value == FAILURE_REASON_HEADER
        assert sheet["B2"].value == "bad"
        assert "IP 地址不合法" in sheet.cell(2, len(TARGET_HEADERS) + 1).value
        with pytest.raises(TargetImportFileError, match="10 列"):
            load_target_import_rows(content)

    def test_failure_reason_stays_in_column_k_for_short_and_long_rows(self):
        content = build_target_import_failures([{"values": [0], "reason": "缺列"}, {"values": [*_line(), "备注"], "reason": "多列"}])
        sheet = load_workbook(BytesIO(content))["目标"]
        assert sheet["A2"].value == 0
        assert sheet["K2"].value == "缺列"
        assert sheet["K3"].value == "多列"
        assert sheet.max_column == 11

    def test_template_parser_skips_guide_rows(self):
        rows = load_target_import_rows(build_target_import_template())
        assert [number for number, _values in rows] == [5, 6]
        assert rows[0][1][1] == "示例-新增-linux"
        assert "密码" not in TARGET_HEADERS

    def test_bad_header_is_a_file_error(self):
        with pytest.raises(TargetImportFileError, match="10 列"):
            load_target_import_rows(_sheet([_line()], headers=[*TARGET_HEADERS, "SSH 私钥"]))
        with pytest.raises(TargetImportFileError, match="10 列"):
            load_target_import_rows(_sheet([_line()], headers=[*TARGET_HEADERS[:-1], "IP"]))

    def test_data_row_limit_counts_only_nonempty_target_cells(self):
        rows = [[None] * 10 + ["备注"], [], *([[0]] * 1000)]
        assert load_target_import_rows(_sheet(rows))[-1] == (1003, ["0"] + [""] * 9)
        with pytest.raises(TargetImportFileError, match="1000 行"):
            load_target_import_rows(_sheet([*rows, [1]]))
