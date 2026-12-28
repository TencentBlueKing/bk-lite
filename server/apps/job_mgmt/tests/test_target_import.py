"""目标 Excel 导入与手动缺密硬拦。"""

import re
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch
from urllib.parse import unquote

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models.query import QuerySet
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

from apps.job_mgmt.constants import ExecutionStatus, TargetSource
from apps.job_mgmt.models import JobExecution, ScheduledTask, Target
from apps.job_mgmt.services.execution_base_service import ExecutionTaskBaseService
from apps.job_mgmt.services.manual_target_secret import manual_secret_ready, manual_unconfigured_message
from apps.job_mgmt.services.target_import_excel import (
    FAILURE_REASON_HEADER,
    TARGET_HEADERS,
    TargetImportFileError,
    build_target_import_failures,
    build_target_import_template,
    load_target_import_rows,
)
from apps.node_mgmt.models import CloudRegion
from apps.system_mgmt.models import Credential, CredentialType, Group

pytestmark = [pytest.mark.django_db]

IMPORT_URL = "/api/v1/job_mgmt/api/target/import/"
TEMPLATE_URL = "/api/v1/job_mgmt/api/target/import_template/"
TARGET_URL = "/api/v1/job_mgmt/api/target/"
EXECUTION_URL = "/api/v1/job_mgmt/api/execution/"
SCHEDULE_URL = "/api/v1/job_mgmt/api/scheduled_task/"
SECRET = "目标「裸机」凭据未配置，请先到目标编辑页补齐密码或密钥"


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
    return SimpleUploadedFile(name, content)


def _fill_rgb(cell):
    return str(getattr(cell.fill.fgColor, "rgb", "") or "")[-6:].upper()


def _row_values(sheet, index):
    return [cell.value for cell in sheet[index][: len(TARGET_HEADERS)]]


def _sheet_with_header_at(header_row, data_rows):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "目标"
    for row in range(1, header_row):
        sheet.cell(row, 1, f"导读{row}")
    for column, value in enumerate(TARGET_HEADERS, start=1):
        sheet.cell(header_row, column, value)
    for offset, data in enumerate(data_rows, start=1):
        for column, value in enumerate(data, start=1):
            sheet.cell(header_row + offset, column, value)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _validation_map(sheet):
    return {str(item.sqref).replace("$", ""): item for item in sheet.data_validations.dataValidation}


def _line(
    target_id="",
    name="web-01",
    os_name="Linux",
    region="默认区域",
    ip="10.0.0.8",
    org="运维组",
    driver="Ansible",
    source="手动录入",
    credential="",
    scheme="",
    port="22",
    username="root",
    ssh_type="密码",
):
    return [target_id, name, os_name, region, ip, org, driver, source, credential, scheme, port, username, ssh_type]


def _prepare():
    group = Group.objects.filter(id=1).first()
    if group is None:
        Group.objects.create(id=1, name="运维组", parent_id=0)
    elif group.name != "运维组":
        group.name = "运维组"
        group.save(update_fields=["name"])
    return CloudRegion.objects.create(name="默认区域")


def _credential(name, key="ssh", credential_id="cred-1", disabled=False, builtin=True):
    credential_type, _ = CredentialType.objects.get_or_create(
        key=key,
        defaults={"name": key, "is_builtin": builtin},
    )
    if credential_type.is_builtin != builtin:
        credential_type.is_builtin = builtin
        credential_type.save(update_fields=["is_builtin"])
    return Credential.objects.create(
        credential_id=credential_id,
        name=name,
        type=credential_type,
        group_id=1,
        disabled=disabled,
    )


def _bare_target(**over):
    values = {
        "name": "裸机",
        "ip": "10.9.9.9",
        "os_type": "linux",
        "ssh_user": "root",
        "ssh_credential_type": "password",
        "ssh_password": "",
        "team": [1],
        "cloud_region_id": 1,
        "credential_source": "manual",
    }
    values.update(over)
    return Target.objects.create(**values)


@pytest.mark.integration
class TestTargetImport:
    def test_template_headers_and_dropdowns(self, su_client):
        response = su_client.get(TEMPLATE_URL)
        assert response.status_code == 200
        assert "目标导入模板.xlsx" in unquote(response["Content-Disposition"])
        workbook = load_workbook(BytesIO(response.content))
        sheet = workbook["目标"]
        assert sheet["A1"].value == "先看这里：下方黄色行是填写示例，导入前请删除或改写成你的数据。"
        assert sheet["A1"].font.bold is True
        assert sheet["A1"].alignment.wrap_text is True
        assert sheet["A2"].value == (
            "目标编号就是「目标管理」列表最左边那一列的编号。新增：这一格留空。修改：填写列表里已有的那个编号。名称和 IP 不能用来定位要改的目标。"
        )
        assert sheet["A2"].font.bold is not True
        assert sheet["A2"].alignment.wrap_text is True
        assert sheet["A3"].value == "不要在表里填写密码、私钥、密钥口令。更细的规则见本文件的「填写说明」工作表。"
        assert {str(item) for item in sheet.merged_cells.ranges} >= {"A1:M1", "A2:M2", "A3:M3"}
        assert sheet.row_dimensions[1].height >= 24
        assert sheet.row_dimensions[2].height >= 24
        assert sheet.row_dimensions[3].height >= 24
        assert _fill_rgb(sheet["A1"]) == "F0F5FA"
        assert _fill_rgb(sheet["A2"]) == "F0F5FA"
        assert _fill_rgb(sheet["A3"]) == "F0F5FA"
        assert _row_values(sheet, 4) == list(TARGET_HEADERS)
        assert sheet.cell(4, 14).value is None
        assert {"密码", "私钥", "密钥口令"}.isdisjoint(TARGET_HEADERS)
        assert _fill_rgb(sheet["A4"]) == "1F4E79"
        assert str(sheet["A4"].font.color.rgb)[-6:].upper() == "FFFFFF"
        assert sheet["A4"].font.bold is True
        assert sheet.row_dimensions[4].height == 22
        assert sheet.freeze_panes == "A5"
        assert sheet.auto_filter.ref == "A4:M4"
        assert _row_values(sheet, 5) == [
            None,
            "示例-新增-linux",
            "Linux",
            "填写云区域名称",
            "192.168.1.10",
            "填写组织名称",
            "Ansible",
            "手动录入",
            None,
            None,
            22,
            "root",
            "密码",
        ]
        assert _row_values(sheet, 6) == [
            "请填写列表最左列的编号",
            "示例-修改-windows",
            "Windows",
            "填写云区域名称",
            "192.168.1.20",
            "填写组织名称",
            "Ansible",
            "凭据管理",
            "填写凭据名称",
            "HTTPS",
            5986,
            None,
            None,
        ]
        assert sheet["A7"].value is None
        assert sheet["A5"].value is None
        assert sheet["A6"].value == "请填写列表最左列的编号"
        assert sheet["A6"].alignment.wrap_text is True
        assert not str(sheet["A6"].value).isdecimal()
        assert sheet["N4"].value is None
        assert sheet["N5"].value == "← 新增示例：目标编号留空，导入后由系统生成编号"
        assert sheet["N6"].value == "← 修改示例：把左侧改成「目标管理」列表最左列的编号，不要填名称或 IP"
        assert all(_fill_rgb(cell) == "FFF8E1" for cell in sheet[5][: len(TARGET_HEADERS)])
        assert all(_fill_rgb(cell) == "FFF8E1" for cell in sheet[6][: len(TARGET_HEADERS)])
        assert [sheet.column_dimensions[get_column_letter(index)].width for index in range(1, 14)] == [
            28,
            24,
            14,
            18,
            18,
            28,
            14,
            14,
            24,
            12,
            10,
            18,
            16,
        ]
        assert sheet.column_dimensions["N"].width == 64
        example_text = " ".join(str(value) for value in _row_values(sheet, 5) + _row_values(sheet, 6) if value is not None)
        assert "私钥" not in example_text
        assert "密钥口令" not in example_text
        assert example_text.count("密码") == 1
        guide = workbook["填写说明"]
        assert guide["A1"].value == "填写说明"
        assert [guide[f"A{index}"].value for index in range(2, 10)] == [
            "目标编号是「目标管理」列表最左边那一列的编号。新增：目标编号留空。修改：填写列表里已有的编号。名称和 IP 都不是更新键。",
            "「目标」表上方是使用说明，黄色行是示例。导入前请删除或改写说明和示例。修改示例里的「请填写列表最左列的编号」是占位说明，必须换成真实编号后才能更新。",
            "不要填写密码、私钥、密钥口令。手动录入的密码或私钥导入后到目标编辑页补齐，补齐前不能用于执行。",
            "请按表头填写，不要改表头，也不要增加列。",
            "常用端口：Linux 22；Windows HTTP 5985、HTTPS 5986。端口必须在「目标」表填写，不会按协议自动补。",
            "所属组织填组织树上的名称，多个名称用英文逗号分隔。",
            "执行驱动只能填 Ansible。凭据来源只能填「手动录入」或「凭据管理」。",
            "最多 1000 行数据（不含表头、导读和空行），文件不超过 5MB。",
        ]
        assert guide["A10"].value is None
        validations = _validation_map(sheet)
        assert validations["C5:C1004"].formula1 == '"Linux,Windows"'
        assert validations["G5:G1004"].formula1 == '"Ansible"'
        assert "手动录入" in validations["H5:H1004"].formula1
        assert validations["J5:J1004"].formula1 == '"HTTP,HTTPS"'
        assert validations["M5:M1004"].formula1 == '"密码,密钥"'
        prompt = validations["A5:A1004"]
        assert prompt.type == "custom"
        assert str(prompt.formula1).lstrip("=").upper() == "TRUE"
        assert prompt.showInputMessage is True
        assert prompt.showErrorMessage is False
        assert prompt.promptTitle == "目标编号"
        assert prompt.prompt == "这是「目标管理」列表最左边那一列的编号。新增请留空；修改请填写列表里已有的编号。不要填名称或 IP。"
        for ref in validations:
            numbers = [int(number) for number in re.findall(r"\d+", ref)]
            assert numbers and min(numbers) >= 5

    def test_unchanged_template_examples_fail_and_do_not_update_targets(self, su_client):
        region = _prepare()
        existing = _bare_target(
            name="keep-me",
            ip="10.9.9.9",
            ssh_password="keep-secret",
            cloud_region_id=region.id,
        )
        before = (
            existing.name,
            existing.ip,
            existing.ssh_user,
            existing.ssh_password,
            existing.os_type,
            list(existing.team),
            existing.cloud_region_id,
            existing.credential_source,
            existing.updated_at,
        )
        count = Target.objects.count()
        downloaded = su_client.get(TEMPLATE_URL)
        response = su_client.post(
            IMPORT_URL,
            {"file": _upload(downloaded.content, "目标导入模板.xlsx")},
            format="multipart",
        )
        assert response.status_code == 200
        assert response.data["created"] == []
        assert response.data["updated"] == []
        failed = {item["row"]: item for item in response.data["failed"]}
        assert set(failed) == {5, 6}
        assert failed[5]["reason"] == "找不到组织「填写组织名称」"
        assert failed[5]["values"][0] == ""
        assert failed[5]["values"][1] == "示例-新增-linux"
        assert failed[6]["reason"] == "目标编号必须是正整数"
        assert failed[6]["values"][0] == "请填写列表最左列的编号"
        assert failed[6]["values"][1] == "示例-修改-windows"
        existing.refresh_from_db()
        assert (
            existing.name,
            existing.ip,
            existing.ssh_user,
            existing.ssh_password,
            existing.os_type,
            list(existing.team),
            existing.cloud_region_id,
            existing.credential_source,
            existing.updated_at,
        ) == before
        assert Target.objects.count() == count
        assert Target.objects.filter(name__in=["示例-新增-linux", "示例-修改-windows"]).count() == 0

    def test_create_and_update_by_id_not_name_or_ip(self, su_client):
        region = _prepare()
        existing = Target.objects.create(
            name="web-01",
            ip="10.0.0.8",
            ssh_user="root",
            ssh_password="keep-secret",
            ssh_credential_type="password",
            team=[1],
            cloud_region_id=region.id,
            node_id="node-keep",
        )
        content = _sheet(
            [
                _line(name="web-01", ip="10.0.0.8"),
                _line(name="web-01", ip="10.0.0.8"),
                [],
                _line(target_id=existing.id, name="renamed", ip="10.0.0.9"),
                _line(target_id=999999, name="missing", ip="10.0.0.7"),
                _line(target_id=existing.id, name="again", ip="10.0.0.6"),
            ]
        )
        response = su_client.post(IMPORT_URL, {"file": _upload(content)}, format="multipart")
        assert response.status_code == 200
        created = response.data["created"]
        assert len(created) == 2
        assert created[0]["row"] == 2
        assert {item["name"] for item in created} == {"web-01"}
        assert Target.objects.filter(name="web-01", ip="10.0.0.8").count() == 2
        existing.refresh_from_db()
        assert existing.name == "renamed"
        assert existing.ip == "10.0.0.9"
        assert existing.ssh_password == "keep-secret"
        assert existing.node_id == "node-keep"
        reasons = {item["row"]: item["reason"] for item in response.data["failed"]}
        assert reasons[6] == "找不到目标编号"
        assert reasons[7] == "表格内目标编号重复"
        assert Target.objects.filter(name="missing").count() == 0

    def test_windows_create_uses_manual_defaults_and_update_keeps_them(self, su_client):
        region = _prepare()
        created = su_client.post(
            IMPORT_URL,
            {
                "file": _upload(
                    _sheet(
                        [_line(name="win-01", os_name="windows", ip="10.0.0.21", scheme="http", port="5985", username="administrator", ssh_type="")]
                    )
                )
            },
            format="multipart",
        )
        target = Target.objects.get(id=created.data["created"][0]["id"])
        assert target.os_type == "windows"
        assert target.winrm_scheme == "http"
        assert target.winrm_port == 5985
        assert target.winrm_user == "administrator"
        assert target.winrm_cert_validation is False
        assert target.winrm_transport == "ntlm"
        assert target.node_id == ""
        target.winrm_cert_validation = True
        target.winrm_transport = "kerberos"
        target.node_id = "stay"
        target.save()
        su_client.post(
            IMPORT_URL,
            {
                "file": _upload(
                    _sheet(
                        [
                            _line(
                                target_id=target.id,
                                name="win-02",
                                os_name="Windows",
                                ip="10.0.0.22",
                                scheme="HTTPS",
                                port="5986",
                                username="ops",
                                ssh_type="",
                            )
                        ]
                    )
                )
            },
            format="multipart",
        )
        target.refresh_from_db()
        assert target.name == "win-02"
        assert target.winrm_scheme == "https"
        assert target.winrm_cert_validation is True
        assert target.winrm_transport == "kerberos"
        assert target.node_id == "stay"
        assert region.id == target.cloud_region_id

    def test_credential_match_zero_one_and_many(self, su_client):
        _prepare()
        _credential("生产凭据", credential_id="ssh-1")
        _credential("生产凭据", credential_id="ssh-2")
        _credential("停用凭据", credential_id="ssh-off", disabled=True)
        _credential("唯一凭据", credential_id="ssh-only")
        _credential("Windows 凭据", key="winrm", credential_id="win-1")
        response = su_client.post(
            IMPORT_URL,
            {
                "file": _upload(
                    _sheet(
                        [
                            _line(name="many", ip="10.0.1.1", source="凭据管理", credential="生产凭据", username="", ssh_type=""),
                            _line(name="none", ip="10.0.1.2", source="凭据管理", credential="没有这张", username="", ssh_type=""),
                            _line(name="off", ip="10.0.1.3", source="凭据管理", credential="停用凭据", username="", ssh_type=""),
                            _line(name="case", ip="10.0.1.4", source="凭据管理", credential="唯一凭据 ", username="", ssh_type=""),
                            _line(
                                name="wrong-os",
                                ip="10.0.1.5",
                                os_name="Windows",
                                scheme="HTTP",
                                port="5985",
                                source="凭据管理",
                                credential="唯一凭据",
                                username="",
                                ssh_type="",
                            ),
                            _line(name="bound", ip="10.0.1.6", source="凭据管理", credential="唯一凭据", username="", ssh_type=""),
                            _line(
                                name="win",
                                ip="10.0.1.7",
                                os_name="Windows",
                                scheme="HTTPS",
                                port="5986",
                                source="凭据管理",
                                credential="Windows 凭据",
                                username="",
                                ssh_type="",
                            ),
                        ]
                    )
                )
            },
            format="multipart",
        )
        assert response.status_code == 200
        reasons = {item["row"]: item["reason"] for item in response.data["failed"]}
        assert reasons[2] == "凭据名称不唯一，请在凭据管理中改为唯一名称后再导入"
        assert reasons[3] == "找不到匹配的凭据名称，或类型与操作系统不符，或凭据已停用"
        assert reasons[4] == reasons[3]
        assert reasons[6] == reasons[3]
        bound = Target.objects.get(name="bound")
        assert bound.credential_id == "ssh-only"
        assert bound.ssh_password == ""
        assert bound.ssh_user == ""
        windows = Target.objects.get(name="win")
        assert windows.credential_id == "win-1"
        assert "case" not in reasons
        assert Target.objects.filter(name="case", credential_id="ssh-only").exists()

    def test_switching_credential_source_keeps_or_clears_local_secrets(self, su_client):
        region = _prepare()
        _credential("唯一凭据", credential_id="ssh-only")
        manual = Target.objects.create(
            name="manual",
            ip="10.2.0.1",
            ssh_user="root",
            ssh_password="keep-secret",
            team=[1],
            cloud_region_id=region.id,
        )
        vault = Target.objects.create(
            name="vault",
            ip="10.2.0.2",
            credential_source="credential",
            credential_id="old",
            team=[1],
            cloud_region_id=region.id,
        )
        response = su_client.post(
            IMPORT_URL,
            {
                "file": _upload(
                    _sheet(
                        [
                            _line(target_id=manual.id, name="manual", ip="10.2.0.1", source="凭据管理", credential="唯一凭据", username="", ssh_type=""),
                            _line(target_id=vault.id, name="vault", ip="10.2.0.2", username="ops"),
                        ]
                    )
                )
            },
            format="multipart",
        )
        assert response.status_code == 200
        assert response.data["failed"] == []
        manual.refresh_from_db()
        vault.refresh_from_db()
        assert manual.credential_id == "ssh-only"
        assert manual.ssh_password == ""
        assert vault.credential_id == ""
        assert vault.ssh_user == "ops"
        assert vault.ssh_password == ""
        assert manual_secret_ready(vault) is False

    def test_organization_name_collision_and_partial_success(self, su_client):
        _prepare()
        Group.objects.create(name="运维组", parent_id=99)
        response = su_client.post(
            IMPORT_URL,
            {"file": _upload(_sheet([_line(name="ok", ip="10.3.0.1", org="不存在"), _line(name="dup", ip="10.3.0.2")]))},
            format="multipart",
        )
        assert response.status_code == 200
        assert response.data["created"] == []
        assert response.data["failed"][0]["reason"] == "找不到组织「不存在」"
        assert response.data["failed"][1]["reason"] == "组织名称不唯一"
        Group.objects.filter(name="运维组", parent_id=99).delete()
        response = su_client.post(
            IMPORT_URL,
            {"file": _upload(_sheet([_line(name="ok", ip="10.3.0.1"), _line(name="bad", ip="10.3.0.3", region="没有区域")]))},
            format="multipart",
        )
        assert len(response.data["created"]) == 1
        assert response.data["failed"][0] == {
            "row": 3,
            "reason": "云区域对不上",
            "values": _line(name="bad", ip="10.3.0.3", region="没有区域"),
        }
        assert Target.objects.filter(name="ok").exists()
        assert not Target.objects.filter(name="bad").exists()

    def test_file_level_rejections_import_nothing(self, su_client):
        _prepare()
        before = Target.objects.count()
        unknown = _sheet([_line()], headers=[*TARGET_HEADERS, "密码"])
        missing = _sheet([_line()], headers=TARGET_HEADERS[:-1])
        too_many = _sheet([_line(name=f"h{index}", ip=f"10.4.{index // 250}.{index % 250 + 1}") for index in range(1001)])
        oversized = b"x" * (5 * 1024 * 1024 + 1)
        cases = [
            (_upload(unknown), "未知列"),
            (_upload(missing), "表头不正确"),
            (_upload(_sheet([_line()], headers=[*TARGET_HEADERS[:-1], "IP"])), "13 列"),
            (_upload(b"not-excel"), "无法解析 Excel 文件"),
            (_upload(too_many), "1000 行"),
            (_upload(oversized), "5MB"),
            (_upload(b"not-excel", name="targets.xls"), ".xlsx"),
            (_upload(b"a,b", name="targets.csv"), ".xlsx"),
        ]
        for upload, snippet in cases:
            response = su_client.post(IMPORT_URL, {"file": upload}, format="multipart")
            assert response.status_code == 400, snippet
            assert snippet in response.data["message"]
            assert Target.objects.count() == before

    def test_existing_manual_create_still_requires_secret(self, su_client):
        response = su_client.post(
            TARGET_URL,
            {
                "name": "host1",
                "ip": "10.0.0.1",
                "os_type": "linux",
                "cloud_region_id": 1,
                "driver": "ansible",
                "credential_source": "manual",
                "ssh_user": "root",
                "ssh_credential_type": "password",
                "ssh_password": "",
                "team": [1],
            },
            format="json",
        )
        assert response.status_code == 400
        assert not Target.objects.filter(name="host1").exists()

    def test_row_permission_is_independent(self, api_client, authenticated_user):
        _prepare()
        existing = Target.objects.create(name="old", ip="10.5.0.1", ssh_user="root", ssh_password="secret", team=[1], cloud_region_id=1)
        authenticated_user.is_superuser = False
        authenticated_user.roles = []
        authenticated_user.permission = {"job": {"target-Add"}}
        authenticated_user.group_list = [{"id": 1, "name": "运维组"}]
        authenticated_user.group_tree = [{"id": 1, "name": "运维组", "subGroups": []}]
        api_client.cookies["current_team"] = "1"
        content = _sheet([_line(name="created", ip="10.5.0.2"), _line(target_id=existing.id, name="hacked", ip="10.5.0.1")])
        response = api_client.post(IMPORT_URL, {"file": _upload(content)}, format="multipart")
        assert response.status_code == 200
        assert response.data["created"][0]["name"] == "created"
        assert response.data["failed"][0]["reason"] == "无权修改该目标"
        existing.refresh_from_db()
        assert existing.name == "old"

        authenticated_user.permission = {"job": {"target-Edit"}}
        with patch("apps.core.utils.viewset_utils.get_permission_rules", return_value={"team": [1], "instance": []}):
            response = api_client.post(
                IMPORT_URL,
                {"file": _upload(_sheet([_line(name="nope", ip="10.5.0.3"), _line(target_id=existing.id, name="edited", ip="10.5.0.4")]))},
                format="multipart",
            )
        assert response.data["created"] == []
        assert response.data["failed"][0]["reason"] == "无权新增目标"
        assert response.data["updated"][0]["name"] == "edited"
        existing.refresh_from_db()
        assert existing.name == "edited"

    def test_concurrent_update_fails_only_that_row(self, su_client, monkeypatch):
        region = _prepare()
        target = Target.objects.create(name="old", ip="10.6.0.1", ssh_user="root", ssh_password="secret", team=[1], cloud_region_id=region.id)
        original = QuerySet.select_for_update

        def bumped(self, *args, **kwargs):
            if getattr(self.model, "__name__", "") == "Target":
                Target.objects.filter(pk=target.id).update(updated_at=timezone.now() + timedelta(days=1))
                QuerySet.select_for_update = original
            return original(self, *args, **kwargs)

        monkeypatch.setattr(QuerySet, "select_for_update", bumped)
        response = su_client.post(
            IMPORT_URL,
            {"file": _upload(_sheet([_line(name="other", ip="10.6.0.2"), _line(target_id=target.id, name="raced", ip="10.6.0.3")]))},
            format="multipart",
        )
        assert response.data["created"][0]["name"] == "other"
        assert response.data["failed"][0]["reason"] == "目标已变更，请刷新后重试"
        target.refresh_from_db()
        assert target.name == "old"

    def test_import_log_has_counts_and_hides_secrets(self, su_client, caplog):
        _prepare()
        sentinel = "SENTINEL-SECRET"
        with patch("apps.job_mgmt.services.target_import._create_target", side_effect=RuntimeError(sentinel)):
            with caplog.at_level("INFO", logger="job"):
                response = su_client.post(IMPORT_URL, {"file": _upload(_sheet([_line(name=sentinel)]))}, format="multipart")
        assert response.data["failed"][0]["reason"] == "导入失败"
        error_records = [record for record in caplog.records if record.levelname == "ERROR"]
        assert len(error_records) == 1
        assert error_records[0].msg == "event=job_target_import_row_failed row=%s failed_stage=persist error_type=%s"
        assert error_records[0].args == (2, "RuntimeError")
        assert sentinel not in error_records[0].getMessage()
        summary = next(record for record in caplog.records if record.msg == "event=job_target_import created=%s updated=%s failed=%s")
        assert summary.args == (0, 0, 1)
        assert sentinel not in caplog.text


@pytest.mark.unit
class TestLoadTargetImportRows:
    def test_template_with_guide_parses_only_rows_below_header(self):
        rows = load_target_import_rows(build_target_import_template())
        assert [number for number, _values in rows] == [5, 6]
        assert rows[0][1][0] == ""
        assert rows[0][1][1] == "示例-新增-linux"
        assert rows[1][1][0] == "请填写列表最左列的编号"
        assert rows[1][1][1] == "示例-修改-windows"
        flat = " ".join(value for _number, values in rows for value in values)
        assert "先看这里" not in flat
        assert "←" not in flat
        assert "私钥" not in flat
        assert "密钥口令" not in flat
        assert len(rows[0][1]) == len(TARGET_HEADERS)

    def test_legacy_header_on_row_1_still_parses(self):
        rows = load_target_import_rows(_sheet([_line(name="legacy", ip="10.1.1.1")]))
        assert len(rows) == 1
        assert rows[0][0] == 2
        assert rows[0][1][1] == "legacy"
        assert rows[0][1][4] == "10.1.1.1"

    def test_header_on_tenth_row_skips_preamble(self):
        rows = load_target_import_rows(_sheet_with_header_at(10, [_line(name="kept")]))
        assert [number for number, _values in rows] == [11]
        assert rows[0][1][1] == "kept"
        assert all("导读" not in value for value in rows[0][1])

    def test_header_past_scan_window_uses_existing_error(self):
        content = _sheet_with_header_at(11, [_line()])
        with pytest.raises(TargetImportFileError, match="导入文件表头不正确：必须与模板的 13 列完全一致，不能缺少列，也不能包含未知列"):
            load_target_import_rows(content)

    def test_missing_or_extra_header_uses_existing_error(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "目标"
        sheet.append(list(TARGET_HEADERS))
        sheet.cell(1, 15, "多余")
        buffer = BytesIO()
        workbook.save(buffer)
        cases = [
            _sheet([_line()], headers=list(TARGET_HEADERS[:-1])),
            _sheet([_line()], headers=[*TARGET_HEADERS, "密码"]),
            _sheet([_line()], headers=["坏表头"] * 13),
            buffer.getvalue(),
        ]
        for content in cases:
            with pytest.raises(TargetImportFileError, match="导入文件表头不正确：必须与模板的 13 列完全一致，不能缺少列，也不能包含未知列"):
                load_target_import_rows(content)

    def test_column_n_note_is_not_a_data_cell(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "目标"
        sheet.append(list(TARGET_HEADERS))
        sheet.append([*_line(name="noted"), "← 这是说明不是数据"])
        buffer = BytesIO()
        workbook.save(buffer)
        rows = load_target_import_rows(buffer.getvalue())
        assert rows[0][0] == 2
        assert len(rows[0][1]) == 13
        assert "说明" not in "".join(rows[0][1])
        assert rows[0][1][1] == "noted"

    def test_blank_rows_below_header_are_skipped(self):
        rows = load_target_import_rows(_sheet([[], _line(name="after-blank")]))
        assert [number for number, _values in rows] == [3]
        assert rows[0][1][1] == "after-blank"

    def test_legacy_first_sheet_preserves_zero_and_formula_text(self):
        rows = load_target_import_rows(_sheet([[" "], [0, False, "=1+1"]], sheet_name="旧模板"))
        assert rows == [(3, ["0", "False", "=1+1"] + [""] * 10)]

    def test_failure_workbook_has_no_guide_above_header(self):
        content = build_target_import_failures([{"values": _line(name="bad"), "reason": "云区域对不上"}])
        sheet = load_workbook(BytesIO(content))["目标"]
        assert [cell.value for cell in sheet[1][: len(TARGET_HEADERS)]] == list(TARGET_HEADERS)
        assert sheet.cell(1, 14).value == FAILURE_REASON_HEADER
        assert sheet["B2"].value == "bad"
        assert sheet["N2"].value == "云区域对不上"
        assert sheet["A3"].value is None
        with pytest.raises(TargetImportFileError, match="13 列"):
            load_target_import_rows(content)


@pytest.mark.integration
class TestUnconfiguredManualSecretBlock:
    def test_import_allows_missing_secret_but_execution_paths_block(self, su_client):
        region = _prepare()
        imported = su_client.post(IMPORT_URL, {"file": _upload(_sheet([_line(name="裸机", ip="10.9.9.9")]))}, format="multipart")
        target = Target.objects.get(id=imported.data["created"][0]["id"])
        assert target.ssh_password == ""
        assert manual_secret_ready(target) is False
        payload = {
            "name": "run",
            "target_source": TargetSource.MANUAL,
            "target_list": [{"target_id": target.id, "name": target.name, "ip": target.ip}],
            "script_content": "echo hi",
            "script_type": "shell",
            "team": [1],
        }
        quick = su_client.post(f"{EXECUTION_URL}quick_execute/", payload, format="json")
        assert quick.status_code == 400
        assert quick.data["error"] == SECRET
        assert quick.data["message"] == SECRET
        assert JobExecution.objects.count() == 0

        distributed = su_client.post(
            f"{EXECUTION_URL}file_distribution/",
            {**payload, "file_ids": [999], "target_path": "/tmp"},
            format="json",
        )
        assert distributed.status_code == 400
        assert distributed.data["message"] == SECRET

        scheduled = su_client.post(
            SCHEDULE_URL,
            {
                "name": "cron",
                "job_type": "script",
                "schedule_type": "cron",
                "cron_expression": "0 0 * * *",
                "script_content": "echo hi",
                "script_type": "shell",
                "target_source": "manual",
                "target_list": payload["target_list"],
                "team": [1],
            },
            format="json",
        )
        assert scheduled.status_code == 400
        assert SECRET in str(scheduled.data)
        assert ScheduledTask.objects.count() == 0

        task = ScheduledTask.objects.create(
            name="cron",
            job_type="script",
            schedule_type="cron",
            cron_expression="0 0 * * *",
            script_content="echo hi",
            script_type="shell",
            target_source="manual",
            target_list=payload["target_list"],
            team=[1],
            is_enabled=True,
        )
        run_now = su_client.post(f"{SCHEDULE_URL}{task.id}/run_now/", {}, format="json")
        assert run_now.status_code == 400
        assert run_now.data["message"] == SECRET

        with patch("apps.job_mgmt.tasks._dispatch_execution_job") as dispatch:
            from apps.job_mgmt import tasks

            tasks.execute_scheduled_task(task.id)
        dispatch.assert_not_called()
        failed = JobExecution.objects.get(scheduled_task=task)
        assert failed.status == ExecutionStatus.FAILED
        assert failed.execution_results[0]["error_message"] == SECRET

        execution = JobExecution.objects.create(
            name="again",
            job_type="script",
            status=ExecutionStatus.SUCCESS,
            script_content="echo",
            script_type="shell",
            target_source=TargetSource.MANUAL,
            target_list=payload["target_list"],
            team=[1],
        )
        again = su_client.post(f"{EXECUTION_URL}{execution.id}/re_execute/", {}, format="json")
        assert again.status_code == 400
        assert again.data["message"] == SECRET

        with patch("apps.job_mgmt.views.target.Executor") as executor:
            probed = su_client.post(
                f"{TARGET_URL}{target.id}/test_connection/",
                {"ip": target.ip, "os_type": "linux", "cloud_region_id": region.id, "ssh_user": "root", "ssh_credential_type": "password"},
                format="json",
            )
        assert probed.status_code == 200
        assert probed.data == {"success": False, "message": SECRET}
        executor.assert_not_called()

    def test_credential_builder_does_not_connect_with_empty_secret(self):
        _prepare()
        target = _bare_target()
        with pytest.raises(ValueError, match="凭据未配置"):
            ExecutionTaskBaseService._build_host_credentials([target])
        assert ExecutionTaskBaseService.format_error_message(ValueError(manual_unconfigured_message(target.name))) == SECRET
        target.ssh_credential_type = "key"
        target.ssh_key_file = None
        with patch.object(ExecutionTaskBaseService, "_read_ssh_key_file", return_value="PRIVATE"):
            creds = ExecutionTaskBaseService._build_host_credentials([target])
        assert creds[0]["private_key_content"] == "PRIVATE"
        with patch.object(ExecutionTaskBaseService, "_read_ssh_key_file", return_value=None):
            with pytest.raises(ValueError, match="凭据未配置"):
                ExecutionTaskBaseService._build_host_credentials([target])
