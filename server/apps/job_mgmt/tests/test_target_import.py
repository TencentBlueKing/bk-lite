"""目标 Excel 导入与手动缺密硬拦。"""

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
from apps.job_mgmt.services.target_import_excel import TARGET_HEADERS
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
        assert [cell.value for cell in sheet[1]] == list(TARGET_HEADERS)
        assert {"密码", "私钥", "密钥口令"}.isdisjoint(TARGET_HEADERS)
        assert _row_values(sheet, 2) == [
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
        assert _row_values(sheet, 3) == [
            "填写已有编号",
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
        assert sheet["A4"].value is None
        assert sheet["A3"].value == "填写已有编号"
        assert not str(sheet["A3"].value).isdecimal()
        assert _fill_rgb(sheet["A1"]) == "1F4E79"
        assert all(_fill_rgb(cell) == "FFF8E1" for cell in sheet[2][: len(TARGET_HEADERS)])
        assert all(_fill_rgb(cell) == "FFF8E1" for cell in sheet[3][: len(TARGET_HEADERS)])
        assert [sheet.column_dimensions[get_column_letter(index)].width for index in range(1, 14)] == [
            14,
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
        target_text = " ".join(str(value) for value in _row_values(sheet, 1) + _row_values(sheet, 2) + _row_values(sheet, 3) if value is not None)
        assert "私钥" not in target_text
        assert "密钥口令" not in target_text
        assert target_text.count("密码") == 1
        guide = workbook["填写说明"]
        assert guide["A5"].value.startswith("常用端口：Linux 22")
        assert guide["A8"].value.startswith("最多 1000 行")
        assert guide["A9"].value == "「目标」表第 2、3 行是填写示例：第 2 行是新增（目标编号留空），第 3 行是修改（把「填写已有编号」换成列表里的目标编号）。"
        assert guide["A10"].value == "导入前请删除或改写这两行示例。示例里没有密码、私钥、密钥口令，这两项仍要到目标编辑页补。"
        assert guide["A11"].value is None
        formulas = {str(item.sqref): item.formula1 for item in sheet.data_validations.dataValidation}
        assert formulas["C2:C1001"] == '"Linux,Windows"'
        assert formulas["G2:G1001"] == '"Ansible"'
        assert "手动录入" in formulas["H2:H1001"]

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
        reasons = {item["row"]: item["reason"] for item in response.data["failed"]}
        assert reasons == {
            2: "找不到组织「填写组织名称」",
            3: "目标编号必须是正整数",
        }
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
