import importlib.util
import logging
import sys
import types
import uuid
from pathlib import Path

import pytest
from django.contrib.auth.hashers import make_password
from django.utils import timezone

from apps.job_mgmt.constants import ExecutionStatus, OSType
from apps.job_mgmt.models import JobExecution
from apps.job_mgmt.nats_api import ansible_task_callback
from apps.job_mgmt.services.file_distribution_runner import FileDistributionRunner
from apps.job_mgmt.services.script_execution_runner import ScriptExecutionRunner
from apps.job_mgmt.tests.callback_helpers import authorize_execution, with_callback_identity
from apps.rpc.ansible import AnsibleExecutor
from apps.system_mgmt import nats_api
from apps.system_mgmt.models import User
from apps.system_mgmt.nats_api import get_all_users, get_authorized_groups_scoped, reset_pwd
from apps.system_mgmt.utils.channel_utils import send_email_to_user

logger = logging.getLogger(__name__)


def _install_module(monkeypatch, name, **attrs):
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, name, module)
    return module


def _load_module(module_name, file_path):
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _load_target_view(monkeypatch):
    class AuthViewSet:
        pass

    class Response:
        def __init__(self, data, status=None):
            self.data = data
            self.status_code = status

    class BaseAppException(Exception):
        pass

    def action(*args, **kwargs):
        def decorator(func):
            return func

        return decorator

    def has_permission(*args, **kwargs):
        def decorator(func):
            return func

        return decorator

    class _TargetManager:
        @staticmethod
        def all():
            return []

    class _Target:
        objects = _TargetManager()

    _install_module(monkeypatch, "rest_framework", status=types.SimpleNamespace(HTTP_400_BAD_REQUEST=400, HTTP_500_INTERNAL_SERVER_ERROR=500))
    _install_module(monkeypatch, "rest_framework.decorators", action=action)
    _install_module(monkeypatch, "rest_framework.response", Response=Response)
    _install_module(monkeypatch, "apps.core.decorators.api_permission", HasPermission=has_permission)
    _install_module(monkeypatch, "apps.core.exceptions.base_app_exception", BaseAppException=BaseAppException)
    _install_module(
        monkeypatch,
        "apps.core.logger",
        job_logger=types.SimpleNamespace(exception=lambda *args, **kwargs: None),
        logger=types.SimpleNamespace(warning=lambda *args, **kwargs: None),
        safe_exception_info=lambda error: None,
    )
    _install_module(monkeypatch, "apps.core.utils.viewset_utils", AuthViewSet=AuthViewSet)
    _install_module(
        monkeypatch,
        "apps.job_mgmt.constants",
        OSType=object(),
        CredentialSource=types.SimpleNamespace(MANUAL="manual"),
        SSHCredentialType=object(),
        WinRMTransport=object(),
        DangerousLevel=object(),
        MatchType=object(),
    )
    _install_module(monkeypatch, "apps.job_mgmt.filters.target", TargetFilter=object)
    _install_module(
        monkeypatch, "apps.job_mgmt.models", Target=_Target, TargetTeamConcurrentUpdateError=type("TargetTeamConcurrentUpdateError", (Exception,), {})
    )
    _install_module(
        monkeypatch,
        "apps.job_mgmt.serializers.target",
        TargetBatchDeleteSerializer=object,
        TargetSerializer=object,
        TargetTestConnectionSerializer=object,
    )
    _install_module(monkeypatch, "apps.node_mgmt.models", CloudRegion=object)
    _install_module(monkeypatch, "apps.rpc.executor", Executor=object)
    _install_module(monkeypatch, "apps.rpc.node_mgmt", NodeMgmt=object)
    _install_module(monkeypatch, "apps.rpc.system_mgmt", SystemMgmt=object)

    # 忠实复刻 exception_to_response 对 BaseAppException 的处理：返回 400 + 规范化外壳
    # （生产 CustomRenderer 会把 {"message": ...} 包装为 {"result": False, "message": ...}）
    def _fake_exception_to_response(e, context="", default_message="查询失败", request=None):
        if isinstance(e, BaseAppException):
            return Response({"result": False, "message": str(e)}, status=400)
        return Response({"result": False, "message": str(e)}, status=500)

    _install_module(monkeypatch, "apps.job_mgmt.services.error_response", exception_to_response=_fake_exception_to_response)
    _install_module(monkeypatch, "apps.job_mgmt.services.execution_base_service", ExecutionTaskBaseService=object)
    _install_module(monkeypatch, "apps.job_mgmt.serializers.organization_batch", OrganizationAdjustmentSerializer=object)
    _install_module(
        monkeypatch,
        "apps.job_mgmt.services.manual_target_secret",
        is_unconfigured_manual_message=lambda value: False,
        manual_secret_ready=lambda *args, **kwargs: True,
        manual_unconfigured_message=lambda *args, **kwargs: "",
    )
    _install_module(
        monkeypatch,
        "apps.job_mgmt.services.target_import",
        TargetImportRowError=type("TargetImportRowError", (Exception,), {}),
        import_target_workbook=lambda *args, **kwargs: None,
    )
    _install_module(
        monkeypatch,
        "apps.job_mgmt.services.target_import_excel",
        TEMPLATE_FILENAME="test.xlsx",
        TargetImportFileError=type("TargetImportFileError", (Exception,), {}),
        build_target_import_template=lambda *args, **kwargs: None,
    )
    _install_module(monkeypatch, "apps.job_mgmt.services.target_vault", request_credential_actor=lambda *args, **kwargs: None)
    _install_module(monkeypatch, "apps.job_mgmt.utils.i18n", job_message=lambda *args, **kwargs: "")
    _install_module(monkeypatch, "apps.job_mgmt.views.organization_batch", OrganizationBatchMixin=type("OrganizationBatchMixin", (), {}))
    _install_module(monkeypatch, "apps.system_mgmt.services.instance_rule_cleanup", remove_organization_instance_rules=lambda *args, **kwargs: None)
    _install_module(monkeypatch, "apps.system_mgmt.utils.operation_log_utils", log_operation=lambda *a, **k: None)
    # 使用真实 get_current_team（从 request.COOKIES 读取），不 stub
    # 预置 views 包及 mixins 子模块，避免 from apps.job_mgmt.views.mixins import ...
    # 触发 apps.job_mgmt.views.__init__ 加载全部 viewset（含未 stub 的 dangerous_path）
    _install_module(monkeypatch, "apps.job_mgmt.views", __path__=[])
    _install_module(monkeypatch, "apps.job_mgmt.views.mixins", BatchDeleteMixin=type("BatchDeleteMixin", (), {}))

    return _load_module(
        "job_target_view_test_module",
        Path(__file__).resolve().parents[2] / "job_mgmt" / "views" / "target.py",
    )


def create_test_users():
    """创建测试用户数据"""
    test_users = [
        {
            "user_id": str(uuid.uuid4()),
            "username": "test_user1",
            "display_name": "测试用户1",
            "email": "test1@example.com",
            "password": make_password("password123"),
            "locale": "zh-Hans",
        },
        {
            "user_id": str(uuid.uuid4()),
            "username": "test_user2",
            "display_name": "测试用户2",
            "email": "test2@example.com",
            "password": make_password("password123"),
            "locale": "en-US",
        },
    ]

    # 创建测试用户并返回创建的用户列表
    created_users = []
    for user_data in test_users:
        user = User.objects.create(**user_data)
        created_users.append(user)

    return created_users


@pytest.mark.django_db
def test_get_all_users():
    # 初始化测试用户数据
    create_test_users()

    # 调用被测函数
    result = get_all_users()
    logger.info(result)

    # 验证结果
    assert result["result"] is True
    assert len(result["data"]) >= 2  # 至少包含我们创建的两个用户

    # 验证返回的用户数据包含我们创建的用户
    usernames = [user["username"] for user in result["data"]]
    assert "test_user1" in usernames
    assert "test_user2" in usernames


@pytest.mark.django_db
def test_get_authorized_groups_scoped_rejects_forged_current_team(monkeypatch):
    user = types.SimpleNamespace(
        username="scope-user",
        domain="domain.com",
        group_list=[1],
        role_list=[],
        is_superuser=False,
    )

    class _UserQuerySet:
        @staticmethod
        def first():
            return user

    class _UserManager:
        @staticmethod
        def filter(**kwargs):
            return _UserQuerySet()

    monkeypatch.setattr(nats_api.User, "objects", _UserManager())

    result = get_authorized_groups_scoped(
        {
            "username": "scope-user",
            "domain": "domain.com",
            "current_team": 2,
            "is_superuser": False,
        },
        include_children=True,
    )

    assert result == {"result": True, "data": [], "is_superuser": False}


@pytest.mark.django_db
def test_get_authorized_groups_scoped_keeps_include_children(monkeypatch):
    user = types.SimpleNamespace(
        username="scope-children-user",
        domain="domain.com",
        group_list=[1],
        role_list=[],
        is_superuser=False,
    )

    class _UserQuerySet:
        @staticmethod
        def first():
            return user

    class _UserManager:
        @staticmethod
        def filter(**kwargs):
            return _UserQuerySet()

    monkeypatch.setattr(nats_api.User, "objects", _UserManager())

    captured = {}

    def fake_get_user_authorized_child_groups(user_group_list, target_group_id, include_children=False):
        captured["user_group_list"] = user_group_list
        captured["target_group_id"] = target_group_id
        captured["include_children"] = include_children
        return [1, 11]

    monkeypatch.setattr(nats_api.GroupUtils, "get_user_authorized_child_groups", fake_get_user_authorized_child_groups)

    result = get_authorized_groups_scoped(
        {
            "username": "scope-children-user",
            "domain": "domain.com",
            "current_team": 1,
            "is_superuser": False,
        },
        include_children=True,
    )

    assert result == {
        "result": True,
        "data": [1, 11],
        "is_superuser": False,
    }
    assert captured == {
        "user_group_list": [1],
        "target_group_id": 1,
        "include_children": True,
    }


def test_send_email_to_user_keeps_ascii_attachment_filename_clean(monkeypatch):
    captured = {}

    class FakeSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def login(self, username, password):
            return None

        def send_message(self, msg):
            captured["message"] = msg

        def quit(self):
            return None

    monkeypatch.setattr("apps.system_mgmt.utils.channel_utils.smtplib.SMTP", FakeSMTP)

    result = send_email_to_user(
        {
            "mail_sender": "sender@example.com",
            "smtp_server": "smtp.example.com",
            "port": 25,
            "smtp_user": "sender",
            "smtp_pwd": "pwd",
            "smtp_usessl": False,
            "smtp_usetls": False,
        },
        "<p>hello</p>",
        ["receiver@example.com"],
        "test",
        attachments=[{"filename": "20260604.md", "content": "aGVsbG8="}],
    )

    attachment_part = captured["message"].get_payload()[1]

    assert result["result"] is True
    assert 'filename="20260604.md"' in attachment_part["Content-Disposition"]
    assert "utf-8''" not in attachment_part["Content-Disposition"]


def test_get_authorized_groups_scoped_rejects_invalid_current_team(monkeypatch):
    user = types.SimpleNamespace(
        username="scope-invalid-user",
        domain="domain.com",
        group_list=[1],
        role_list=[],
        is_superuser=False,
    )

    class _UserQuerySet:
        @staticmethod
        def first():
            return user

    class _UserManager:
        @staticmethod
        def filter(**kwargs):
            return _UserQuerySet()

    monkeypatch.setattr(nats_api.User, "objects", _UserManager())

    result = get_authorized_groups_scoped(
        {
            "username": "scope-invalid-user",
            "domain": "domain.com",
            "current_team": "abc",
            "is_superuser": False,
        },
        include_children=False,
    )

    assert result == {"result": True, "data": [], "is_superuser": False}


def test_target_query_nodes_propagates_authorized_scope_and_include_children(monkeypatch):
    captured = {}

    class NodeMgmt:
        def node_list(self, payload):
            captured["payload"] = payload
            return {"count": 0, "nodes": []}

    class SystemMgmt:
        def get_authorized_groups_scoped(self, actor_context, include_children=False):
            captured["actor_context"] = actor_context
            captured["include_children"] = include_children
            return {"result": True, "data": [3, 5]}

    class CloudRegionQuerySetStub:
        def values(self, *args):
            return []

    class CloudRegionManagerStub:
        def all(self):
            return CloudRegionQuerySetStub()

    class CloudRegionStub:
        objects = CloudRegionManagerStub()

    module = _load_target_view(monkeypatch)
    module.NodeMgmt = NodeMgmt
    module.SystemMgmt = SystemMgmt
    module.CloudRegion = CloudRegionStub

    request = types.SimpleNamespace(
        query_params={"page": "1", "page_size": "20"},
        COOKIES={"current_team": "3", "include_children": "1"},
        user=types.SimpleNamespace(
            username="job-user",
            domain="domain.com",
            is_superuser=False,
        ),
    )

    response = module.TargetViewSet().query_nodes(request)

    assert response.data["result"] is True, response.data
    assert captured["actor_context"] == {
        "username": "job-user",
        "domain": "domain.com",
        "current_team": 3,
        "app": "",
        "include_children": True,
        "is_superuser": False,
    }
    assert captured["include_children"] is True
    assert captured["payload"]["organization_ids"] == [3, 5]
    assert captured["payload"]["permission_data"] == {
        "username": "job-user",
        "domain": "domain.com",
        "current_team": 3,
        "include_children": True,
    }


def test_target_query_nodes_rejects_invalid_current_team_cookie(monkeypatch):
    module = _load_target_view(monkeypatch)

    request = types.SimpleNamespace(
        query_params={"page": "1", "page_size": "20"},
        COOKIES={"current_team": "abc"},
        user=types.SimpleNamespace(
            username="job-user",
            domain="domain.com",
            is_superuser=False,
        ),
    )

    response = module.TargetViewSet().query_nodes(request)

    assert response.status_code == 400
    assert response.data == {"result": False, "message": "current_team 参数非法"}


def parse_data(data):
    items = data["data"].get("items", [])
    processed_items = []  # 用于暂存所有处理后的原始数据与计数，便于排序

    for item in items:
        bk_biz_name = item.get("bk_biz_name", "未知业务")
        active_status = item.get("active_status_count", {})

        # 告警相关数量
        warning_count = active_status.get("warning", 0)
        fatal_count = active_status.get("fatal", 0)
        remain_count = active_status.get("remain", 0)

        # 活动告警总数量 = warning + fatal
        active_alert_count = warning_count + fatal_count
        # 决定状态
        if fatal_count > 0:
            status = "danger"
        elif warning_count > 0 or remain_count > 0:
            status = "warned"
        else:
            status = "normal"

        brief = str(active_alert_count)

        # 暂时保存所有必要信息，用于后续排序
        processed_items.append(
            {
                "bk_biz_name": bk_biz_name,
                "fatal_count": fatal_count,
                "warning_count": warning_count,
                "remain_count": remain_count,
                "status": status,
                "brief": brief,
            }
        )

    # 排序：首先按 fatal_count 降序，然后 warning_count 降序，然后 remain_count 降序
    processed_items_sorted = sorted(processed_items, key=lambda x: (-x["fatal_count"], -x["warning_count"], -x["remain_count"]))

    # 构造最终返回的列表
    return_data = []
    for pitem in processed_items_sorted:
        transformed_item = {
            "status": pitem["status"],
            "name": pitem["bk_biz_name"],
            "brief": pitem["brief"],
            "other_url": False,
        }
        return_data.append(transformed_item)

    return True, return_data


@pytest.mark.django_db
def test_ansible_task_callback_records_ansible_failure_payload(monkeypatch):
    # 回调终态经事务性 outbox 投递，此处仅验证 JobExecution 的 DB 副作用。
    execution = JobExecution.objects.create(
        name="ansible failure callback",
        job_type="script",
        status=ExecutionStatus.RUNNING,
        target_list=[{"target_id": 1, "name": "host-1", "ip": "10.10.41.149"}],
        started_at=timezone.now(),
    )
    authorize_execution(execution)
    payload = {
        "task_id": str(execution.id),
        "task_type": "adhoc",
        "status": "failed",
        "success": False,
        "result": [
            {
                "host": "10.10.41.149",
                "status": "failed",
                "raw_status": "FAILED",
                "stdout": "",
                "stderr": "to use the 'ssh' connection type with passwords or pkcs11_provider, you must install the sshpass program",
                "exit_code": 2,
                "error_message": "to use the 'ssh' connection type with passwords or pkcs11_provider, you must install the sshpass program",
            }
        ],
        "error": "ansible adhoc failed with exit code 2",
        "started_at": "2026-03-27T09:50:10.546905+00:00",
        "finished_at": "2026-03-27T09:50:11.536357+00:00",
    }

    result = ansible_task_callback(with_callback_identity(execution, payload))

    execution.refresh_from_db()

    assert result == {"success": True, "message": "回调处理成功"}
    assert execution.status == ExecutionStatus.FAILED
    assert execution.success_count == 0
    assert execution.failed_count == 1
    assert len(execution.execution_results) == 1
    assert execution.execution_results[0]["status"] == ExecutionStatus.FAILED
    assert execution.execution_results[0]["stdout"] == ""
    assert execution.execution_results[0]["stderr"] == payload["result"][0]["stderr"]
    assert execution.execution_results[0]["error_message"] == payload["result"][0]["error_message"]
    assert execution.execution_results[0]["exit_code"] == 2


@pytest.mark.django_db
def test_ansible_task_callback_consumes_per_host_result_array(monkeypatch):
    # 回调终态经事务性 outbox 投递，此处仅验证 JobExecution 的 DB 副作用。
    execution = JobExecution.objects.create(
        name="ansible host array callback",
        job_type="script",
        status=ExecutionStatus.RUNNING,
        target_list=[
            {"target_id": 1, "name": "host-1", "ip": "10.10.41.149"},
            {"target_id": 2, "name": "host-2", "ip": "10.10.41.150"},
        ],
        started_at=timezone.now(),
    )
    authorize_execution(execution)
    payload = {
        "task_id": str(execution.id),
        "task_type": "adhoc",
        "status": "failed",
        "success": False,
        "result": [
            {
                "host": "10.10.41.149",
                "status": "success",
                "raw_status": "CHANGED",
                "stdout": "ok-149",
                "stderr": "",
                "exit_code": 0,
                "error_message": "",
            },
            {
                "host": "10.10.41.150",
                "status": "failed",
                "raw_status": "FAILED",
                "stdout": "",
                "stderr": "boom-150",
                "exit_code": 2,
                "error_message": "boom-150",
            },
        ],
        "error": "ansible adhoc failed with exit code 2",
        "started_at": "2026-03-27T09:50:10.546905+00:00",
        "finished_at": "2026-03-27T09:50:11.536357+00:00",
    }

    result = ansible_task_callback(with_callback_identity(execution, payload))

    execution.refresh_from_db()

    assert result == {"success": True, "message": "回调处理成功"}
    assert execution.status == ExecutionStatus.FAILED
    assert execution.success_count == 1
    assert execution.failed_count == 1
    assert len(execution.execution_results) == 2
    assert execution.execution_results[0]["ip"] == "10.10.41.149"
    assert execution.execution_results[0]["status"] == ExecutionStatus.SUCCESS
    assert execution.execution_results[0]["stdout"] == "ok-149"
    assert execution.execution_results[0]["stderr"] == ""
    assert execution.execution_results[0]["exit_code"] == 0
    assert execution.execution_results[1]["ip"] == "10.10.41.150"
    assert execution.execution_results[1]["status"] == ExecutionStatus.FAILED
    assert execution.execution_results[1]["stdout"] == ""
    assert execution.execution_results[1]["stderr"] == "boom-150"
    assert execution.execution_results[1]["error_message"] == "boom-150"
    assert execution.execution_results[1]["exit_code"] == 2


def test_file_distribution_normalizes_windows_target_path_before_remote_download(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        FileDistributionRunner,
        "get_ssh_credentials",
        classmethod(
            lambda cls, target_id: {
                "host": "10.10.41.149",
                "username": "Administrator",
                "password": "secret",
                "private_key": None,
                "port": 22,
                "node_id": "node-1",
            }
        ),
    )
    monkeypatch.setattr(
        "apps.job_mgmt.services.file_distribution_runner.Target.objects.filter",
        lambda **kwargs: type(
            "QuerySet",
            (),
            {
                "first": staticmethod(
                    lambda: type(
                        "TargetObj",
                        (),
                        {
                            "driver": "executor",
                            "credential_source": "manual",
                            "cloud_region_id": None,
                            "os_type": OSType.WINDOWS,
                            "ip": "10.10.41.149",
                            "winrm_user": "Administrator",
                            "winrm_password": "encrypted-winrm-password",
                            "winrm_port": 5986,
                            "node_id": "node-1",
                        },
                    )()
                )
            },
        )(),
    )
    monkeypatch.setattr(
        FileDistributionRunner,
        "decrypt_password",
        staticmethod(lambda value: f"decrypted::{value}" if value else ""),
    )
    monkeypatch.setattr(
        FileDistributionRunner,
        "download_to_remote",
        staticmethod(
            lambda instance_id, file_item, target_path, ssh_creds, timeout, overwrite: captured.update(
                {
                    "instance_id": instance_id,
                    "file_item": file_item,
                    "target_path": target_path,
                    "ssh_creds": ssh_creds,
                    "timeout": timeout,
                    "overwrite": overwrite,
                }
            )
            or {"success": True}
        ),
    )

    runner = FileDistributionRunner(execution_id=1)
    file_item = {"name": "config.ini", "file_key": "abc"}

    runner.download_to_manual_target(
        file_item=file_item,
        target_id=1,
        target_path=r"C:\temp\nested\config.ini",
        timeout=60,
        overwrite=True,
    )

    assert captured["target_path"] == "C:/temp/nested/config.ini"
    assert captured["ssh_creds"]["username"] == "Administrator"
    assert captured["ssh_creds"]["password"] == "decrypted::encrypted-winrm-password"
    assert captured["ssh_creds"]["port"] == 5986


def test_file_distribution_uses_winrm_password_for_windows_manual_target(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        FileDistributionRunner,
        "get_ssh_credentials",
        classmethod(
            lambda cls, target_id: {
                "host": "10.10.41.149",
                "username": "",
                "password": "",
                "private_key": None,
                "port": 22,
                "node_id": "node-1",
            }
        ),
    )
    monkeypatch.setattr(
        FileDistributionRunner,
        "decrypt_password",
        staticmethod(lambda value: f"decrypted::{value}" if value else ""),
    )
    monkeypatch.setattr(
        "apps.job_mgmt.services.file_distribution_runner.Target.objects.filter",
        lambda **kwargs: type(
            "QuerySet",
            (),
            {
                "first": staticmethod(
                    lambda: type(
                        "TargetObj",
                        (),
                        {
                            "driver": "executor",
                            "credential_source": "manual",
                            "cloud_region_id": None,
                            "os_type": OSType.WINDOWS,
                            "ip": "10.10.41.149",
                            "winrm_user": "Administrator",
                            "winrm_password": "encrypted-winrm-password",
                            "winrm_port": 5986,
                            "node_id": "node-1",
                        },
                    )()
                )
            },
        )(),
    )
    monkeypatch.setattr(
        FileDistributionRunner,
        "download_to_remote",
        staticmethod(
            lambda instance_id, file_item, target_path, ssh_creds, timeout, overwrite: captured.update(
                {
                    "instance_id": instance_id,
                    "file_item": file_item,
                    "target_path": target_path,
                    "ssh_creds": ssh_creds,
                    "timeout": timeout,
                    "overwrite": overwrite,
                }
            )
            or {"success": True}
        ),
    )

    runner = FileDistributionRunner(execution_id=1)
    file_item = {"name": "vc密码.txt", "file_key": "abc"}

    runner.download_to_manual_target(
        file_item=file_item,
        target_id=1,
        target_path=r"C:\temp\vc密码.txt",
        timeout=60,
        overwrite=True,
    )

    assert captured["ssh_creds"]["host"] == "10.10.41.149"
    assert captured["ssh_creds"]["username"] == "Administrator"
    assert captured["ssh_creds"]["password"] == "decrypted::encrypted-winrm-password"
    assert captured["ssh_creds"]["private_key"] is None
    assert captured["ssh_creds"]["port"] == 5986


@pytest.mark.django_db
def test_manual_windows_script_execution_routes_to_ansible(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        ScriptExecutionRunner,
        "_should_use_ansible",
        staticmethod(lambda target_source, target_list: True),
    )
    monkeypatch.setattr(
        ScriptExecutionRunner,
        "_execute_script_via_ansible",
        classmethod(
            lambda cls, execution, target_list, script_content, script_type, bat_args=None: captured.update(
                {
                    "called": True,
                    "target_list": target_list,
                    "script_content": script_content,
                    "script_type": script_type,
                }
            )
        ),
    )
    monkeypatch.setattr(
        ScriptExecutionRunner,
        "_run_via_sidecar",
        lambda self, execution, target_list, script_content: (_ for _ in ()).throw(AssertionError("sidecar should not be used")),
    )
    monkeypatch.setattr(
        ScriptExecutionRunner,
        "_handle_dangerous_command",
        lambda self, execution, target_list: False,
    )

    execution = JobExecution.objects.create(
        name="windows script ansible route",
        job_type="script",
        status=ExecutionStatus.PENDING,
        target_source="manual",
        target_list=[{"target_id": 1, "name": "win-host", "ip": "10.10.41.149"}],
        script_type="powershell",
        script_content="Write-Host 'hello'",
        timeout=120,
    )

    runner = ScriptExecutionRunner(execution.id)
    runner.run()

    assert captured["called"] is True
    assert captured["target_list"] == execution.target_list
    assert captured["script_type"] == "powershell"
    assert captured["script_content"] == "Write-Host 'hello'"


def test_file_distribution_routes_manual_windows_ansible_target_to_ansible_executor(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        "apps.job_mgmt.services.file_distribution_runner.Target.objects.filter",
        lambda **kwargs: type(
            "QuerySet",
            (),
            {
                "first": staticmethod(
                    lambda: type(
                        "TargetObj",
                        (),
                        {
                            "id": 1,
                            "ip": "10.10.41.149",
                            "os_type": OSType.WINDOWS,
                            "driver": "ansible",
                            "cloud_region_id": 11,
                            "winrm_user": "Administrator",
                            "winrm_password": "encrypted-winrm-password",
                            "winrm_port": 5986,
                            "winrm_scheme": "https",
                            "winrm_transport": "ntlm",
                            "winrm_cert_validation": False,
                            "credential_source": "manual",
                            "credential_id": None,
                        },
                    )()
                )
            },
        )(),
    )
    monkeypatch.setattr(
        FileDistributionRunner,
        "decrypt_password",
        staticmethod(lambda value: f"decrypted::{value}" if value else ""),
    )
    monkeypatch.setattr(
        FileDistributionRunner,
        "_get_ansible_node",
        staticmethod(lambda cloud_region_id: "ansible-node-1"),
    )
    monkeypatch.setattr(
        AnsibleExecutor,
        "playbook",
        lambda self, **kwargs: captured.update({"playbook_kwargs": kwargs})
        or {"accepted": True, "status": "queued", "task_id": "task-123", "duplicate": False},
    )
    monkeypatch.setattr(
        AnsibleExecutor,
        "task_query",
        lambda self, task_id, timeout=10: {
            "task_id": task_id,
            "status": "success",
            "payload": {},
            "callback": {},
            "result": {
                "task_id": task_id,
                "task_type": "playbook",
                "status": "success",
                "success": True,
                "result": [
                    {
                        "host": "10.10.41.149",
                        "status": "success",
                        "raw_status": "CHANGED",
                        "stdout": "copied",
                        "stderr": "",
                        "exit_code": 0,
                        "error_message": "",
                    }
                ],
                "error": "",
            },
            "created_at": "2026-04-03T07:35:53.859291+00:00",
            "updated_at": "2026-04-03T07:35:53.880230+00:00",
        },
    )
    monkeypatch.setattr(
        FileDistributionRunner,
        "download_to_remote",
        staticmethod(lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("scp path should not be used"))),
    )

    runner = FileDistributionRunner(execution_id=42)
    result = runner.download_to_manual_target(
        file_item={"name": "config.ini", "file_key": "abc"},
        target_id=1,
        target_path=r"C:\deploy",
        timeout=60,
        overwrite=True,
    )

    assert captured["playbook_kwargs"]["files"] == [{"name": "config.ini", "file_key": "abc"}]
    assert captured["playbook_kwargs"]["file_distribution"]["target_path"] == "C:/deploy"
    assert captured["playbook_kwargs"]["host_credentials"][0]["connection"] == "winrm"
    assert result["success"] is True
    assert result["error"] == ""
    assert result["result"][0]["host"] == "10.10.41.149"


def test_ansible_playbook_allows_file_distribution_without_playbook():
    captured = {}

    class DummyClient:
        def run(self, instance_id, request_data, _timeout=None):
            captured["instance_id"] = instance_id
            captured["request_data"] = request_data
            captured["timeout"] = _timeout
            return {"success": True, "result": {"accepted": True}}

    executor = AnsibleExecutor("ansible-node-1")
    executor.playbook_client = DummyClient()

    result = executor.playbook(
        host_credentials=[{"host": "10.0.0.1", "user": "Administrator", "password": "secret", "connection": "winrm"}],
        files=[{"name": "channel_add.txt", "file_key": "file-key-1"}],
        file_distribution={"bucket_name": "test-bucket", "target_path": "C:/deploy", "overwrite": True},
        task_id="task-1",
        timeout=30,
    )

    assert result == {"success": True, "result": {"accepted": True}}
    assert captured["instance_id"] == "ansible-node-1"
    assert captured["timeout"] == 30
    assert captured["request_data"]["playbook_path"] == ""
    assert captured["request_data"]["playbook_content"] is None
    assert captured["request_data"]["files"] == [{"name": "channel_add.txt", "file_key": "file-key-1"}]
    assert captured["request_data"]["file_distribution"] == {"bucket_name": "test-bucket", "target_path": "C:/deploy", "overwrite": True}


def test_file_distribution_polls_until_ansible_task_finishes(monkeypatch):
    monkeypatch.setattr(
        "apps.job_mgmt.services.file_distribution_runner.Target.objects.filter",
        lambda **kwargs: type(
            "QuerySet",
            (),
            {
                "first": staticmethod(
                    lambda: type(
                        "TargetObj",
                        (),
                        {
                            "id": 1,
                            "ip": "10.10.41.149",
                            "os_type": OSType.WINDOWS,
                            "driver": "ansible",
                            "cloud_region_id": 11,
                            "winrm_user": "Administrator",
                            "winrm_password": "encrypted-winrm-password",
                            "winrm_port": 5986,
                            "winrm_scheme": "https",
                            "winrm_transport": "ntlm",
                            "winrm_cert_validation": False,
                            "credential_source": "manual",
                            "credential_id": None,
                        },
                    )()
                )
            },
        )(),
    )
    monkeypatch.setattr(
        FileDistributionRunner,
        "decrypt_password",
        staticmethod(lambda value: f"decrypted::{value}" if value else ""),
    )
    monkeypatch.setattr(
        FileDistributionRunner,
        "_get_ansible_node",
        staticmethod(lambda cloud_region_id: "ansible-node-1"),
    )
    monkeypatch.setattr(
        AnsibleExecutor,
        "playbook",
        lambda self, **kwargs: {"accepted": True, "status": "queued", "task_id": "task-running", "duplicate": False},
    )
    query_results = iter(
        [
            {
                "task_id": "task-running",
                "status": "running",
                "payload": {},
                "callback": {},
                "result": {"started_at": "2026-04-07T10:44:08.910000+00:00"},
            },
            {
                "task_id": "task-running",
                "status": "success",
                "payload": {},
                "callback": {},
                "result": {
                    "task_id": "task-running",
                    "task_type": "playbook",
                    "status": "success",
                    "success": True,
                    "result": [
                        {
                            "host": "10.10.41.149",
                            "status": "success",
                            "raw_status": "CHANGED",
                            "stdout": "copied",
                            "stderr": "",
                            "exit_code": 0,
                            "error_message": "",
                        }
                    ],
                    "error": "",
                },
            },
        ]
    )
    monkeypatch.setattr(
        AnsibleExecutor,
        "task_query",
        lambda self, task_id, timeout=10: next(query_results),
    )
    monkeypatch.setattr("apps.job_mgmt.services.file_distribution_runner.time.sleep", lambda _: None)

    runner = FileDistributionRunner(execution_id=42)
    result = runner.download_to_manual_target(
        file_item={"name": "config.ini", "file_key": "abc"},
        target_id=1,
        target_path=r"C:\deploy",
        timeout=60,
        overwrite=True,
    )

    assert result["success"] is True
    assert result["error"] == ""
    assert result["result"][0]["host"] == "10.10.41.149"


def test_file_distribution_raises_when_ansible_task_query_stays_running(monkeypatch):
    monkeypatch.setattr(
        "apps.job_mgmt.services.file_distribution_runner.Target.objects.filter",
        lambda **kwargs: type(
            "QuerySet",
            (),
            {
                "first": staticmethod(
                    lambda: type(
                        "TargetObj",
                        (),
                        {
                            "id": 1,
                            "ip": "10.10.41.149",
                            "os_type": OSType.WINDOWS,
                            "driver": "ansible",
                            "cloud_region_id": 11,
                            "winrm_user": "Administrator",
                            "winrm_password": "encrypted-winrm-password",
                            "winrm_port": 5986,
                            "winrm_scheme": "https",
                            "winrm_transport": "ntlm",
                            "winrm_cert_validation": False,
                            "credential_source": "manual",
                            "credential_id": None,
                        },
                    )()
                )
            },
        )(),
    )
    monkeypatch.setattr(
        FileDistributionRunner,
        "decrypt_password",
        staticmethod(lambda value: f"decrypted::{value}" if value else ""),
    )
    monkeypatch.setattr(
        FileDistributionRunner,
        "_get_ansible_node",
        staticmethod(lambda cloud_region_id: "ansible-node-1"),
    )
    monkeypatch.setattr(
        AnsibleExecutor,
        "playbook",
        lambda self, **kwargs: {"accepted": True, "status": "queued", "task_id": "task-running", "duplicate": False},
    )
    monkeypatch.setattr(
        AnsibleExecutor,
        "task_query",
        lambda self, task_id, timeout=10: {
            "task_id": task_id,
            "status": "running",
            "payload": {},
            "callback": {},
            "result": {"started_at": "2026-04-07T10:44:08.910000+00:00"},
        },
    )
    monkeypatch.setattr("apps.job_mgmt.services.file_distribution_runner.time.sleep", lambda _: None)

    runner = FileDistributionRunner(execution_id=42)

    with pytest.raises(ValueError, match="Ansible 文件分发任务未完成: status=running"):
        runner.download_to_manual_target(
            file_item={"name": "config.ini", "file_key": "abc"},
            target_id=1,
            target_path=r"C:\deploy",
            timeout=2,
            overwrite=True,
        )


# ---------------------------------------------------------------------------
# Task 1: NATS alert trigger – send_msg_with_channel / send_nats_message
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_send_msg_with_channel_nats_rejects_invalid_content(monkeypatch):
    """NATS channel must reject malformed content before trying to send."""
    from apps.system_mgmt.models import Channel, ChannelChoices
    from apps.system_mgmt.nats_api import send_msg_with_channel

    channel = Channel.objects.create(
        name="test-nats-validation",
        channel_type=ChannelChoices.NATS,
        description="",
        config={"namespace": "opspilot", "method_name": "trigger_workflow_by_nats", "bot_id": 1, "node_id": "node-1"},
    )

    monkeypatch.setattr(
        "apps.system_mgmt.nats_api.send_nats_message",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("send_nats_message should not be called")),
    )

    # missing 'message' key entirely
    result = send_msg_with_channel(channel.id, "title", {"team": [1], "user_ids": ["alice"]}, [])
    assert result["result"] is False, "Expected rejection when message key is missing"
    assert "message" in result["message"]

    # empty string message
    result2 = send_msg_with_channel(channel.id, "title", {"message": "", "team": [1], "user_ids": ["alice"]}, [])
    assert result2["result"] is False, "Expected rejection when message is empty string"
    assert "message" in result2["message"]

    # team is not a valid integer
    result3 = send_msg_with_channel(channel.id, "title", {"message": "alert", "team": "bad", "user_ids": ["alice"]}, [])
    assert result3["result"] is False, "Expected rejection when team is not a valid integer"
    assert "team" in result3["message"]

    # more than one team id (only a single team is allowed now)
    result4 = send_msg_with_channel(channel.id, "title", {"message": "alert", "team": [1, 2], "user_ids": ["alice"]}, [])
    assert result4["result"] is False, "Expected rejection when more than one team is provided"
    assert "team" in result4["message"]


@pytest.mark.django_db
def test_send_msg_with_channel_nats_normalizes_valid_content(monkeypatch):
    """NATS content should be normalized before it is forwarded downstream."""
    from apps.system_mgmt.models import Channel, ChannelChoices
    from apps.system_mgmt.nats_api import send_msg_with_channel

    channel = Channel.objects.create(
        name="test-nats-normalization",
        channel_type=ChannelChoices.NATS,
        description="",
        config={"namespace": "opspilot", "method_name": "trigger_alert", "bot_id": 1, "node_id": "node-1"},
    )

    captured = {}

    def fake_send_nats_message(channel_obj, normalized_content):
        captured["channel_id"] = channel_obj.id
        captured["content"] = normalized_content
        return {"result": True}

    monkeypatch.setattr("apps.system_mgmt.nats_api.send_nats_message", fake_send_nats_message)

    result = send_msg_with_channel(
        channel.id,
        "title",
        {"message": "  alert  ", "team": "2", "user_ids": [0, " alice ", "", None]},
        [],
    )

    assert result == {"result": True}
    assert captured["channel_id"] == channel.id
    assert captured["content"] == {"message": "alert", "team": 2, "user_ids": ["0", "alice"]}


@pytest.mark.django_db
def test_send_msg_with_channel_nats_passthrough_for_alert_center(monkeypatch):
    """告警中心通道（receive_alert_events）应原样透传 content，不做 message/team/user_ids 规范化。"""
    from apps.system_mgmt.models import Channel, ChannelChoices
    from apps.system_mgmt.nats_api import send_msg_with_channel

    channel = Channel.objects.create(
        name="告警中心",
        channel_type=ChannelChoices.NATS,
        description="",
        config={"namespace": "bklite", "method_name": "receive_alert_events", "timeout": 60},
    )

    captured = {}

    def fake_send_nats_message(channel_obj, content):
        captured["channel_id"] = channel_obj.id
        captured["content"] = content
        return {"result": True}

    # 若误走 normalize 这里会被调用并抛错，从而暴露回归
    monkeypatch.setattr(
        "apps.system_mgmt.nats_api._normalize_nats_content",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("alert center content must not be normalized")),
    )
    monkeypatch.setattr("apps.system_mgmt.nats_api.send_nats_message", fake_send_nats_message)

    payload = {"source_id": "nats", "pusher": "test-producer", "events": [{"title": "x", "organizations": [3]}]}
    result = send_msg_with_channel(channel.id, "", payload, [])

    assert result == {"result": True}
    assert captured["channel_id"] == channel.id
    # content 原样透传，source_id / pusher / events 一个不丢
    assert captured["content"] == payload


def test_send_nats_message_merges_bot_id_and_node_id_from_config(monkeypatch):
    """send_nats_message must inject bot_id and node_id from channel config into the NATS payload."""
    import types as _types

    from apps.system_mgmt.utils.channel_utils import send_nats_message

    captured = {}

    def fake_request_sync(namespace, method_name, _timeout=None, _raw=False, **kwargs):
        captured["namespace"] = namespace
        captured["method_name"] = method_name
        captured["kwargs"] = kwargs
        return {"result": True}

    monkeypatch.setattr("apps.system_mgmt.utils.channel_utils.nats_client.request_sync", fake_request_sync)

    channel_obj = _types.SimpleNamespace(
        config={
            "namespace": "opspilot",
            "method_name": "trigger_workflow_by_nats",
            "bot_id": 42,
            "node_id": "node-xyz",
            "timeout": 30,
        }
    )

    result = send_nats_message(channel_obj, {"message": "alert!", "team": 2, "user_ids": ["alice"]})

    assert result["result"] is True
    assert captured["kwargs"]["bot_id"] == 42, "bot_id must be injected from channel config"
    assert captured["kwargs"]["node_id"] == "node-xyz", "node_id must be injected from channel config"
    assert captured["kwargs"]["message"] == "alert!"
    assert captured["kwargs"]["team"] == 2
    assert captured["kwargs"]["user_ids"] == ["alice"]


def test_send_nats_message_requires_bot_id_and_node_id_in_config(monkeypatch):
    """send_nats_message must return error when bot_id or node_id is absent from config."""
    import types as _types

    from apps.system_mgmt.utils.channel_utils import send_nats_message

    # Ensure nats_client is never reached
    monkeypatch.setattr(
        "apps.system_mgmt.utils.channel_utils.nats_client.request_sync",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("should not be called")),
    )

    channel_obj = _types.SimpleNamespace(
        config={
            "namespace": "opspilot",
            "method_name": "trigger_workflow_by_nats",
            # bot_id and node_id intentionally missing
        }
    )

    result = send_nats_message(channel_obj, {"message": "alert!", "team": 2, "user_ids": ["alice"]})
    assert result["result"] is False
    assert "bot_id" in result["message"] or "node_id" in result["message"]


def test_send_nats_message_allows_non_workflow_methods_without_bot_context(monkeypatch):
    """Non-workflow NATS methods should not require or inject bot_id/node_id."""
    import types as _types

    from apps.system_mgmt.utils.channel_utils import send_nats_message

    captured = {}

    def fake_request_sync(namespace, method_name, _timeout=None, _raw=False, **kwargs):
        captured["namespace"] = namespace
        captured["method_name"] = method_name
        captured["kwargs"] = kwargs
        return {"result": True}

    monkeypatch.setattr("apps.system_mgmt.utils.channel_utils.nats_client.request_sync", fake_request_sync)

    channel_obj = _types.SimpleNamespace(
        config={
            "namespace": "system_mgmt",
            "method_name": "get_all_users",
            "timeout": 30,
        }
    )

    result = send_nats_message(channel_obj, {"scope": "all"})

    assert result == {"result": True}
    assert captured["namespace"] == "system_mgmt"
    assert captured["method_name"] == "get_all_users"
    assert captured["kwargs"] == {"scope": "all"}


@pytest.mark.django_db
def test_send_msg_with_channel_email_accepts_username_receivers(monkeypatch):
    """Email channel must accept a list of usernames (non-numeric strings) as receivers."""
    from apps.system_mgmt.models import Channel, ChannelChoices
    from apps.system_mgmt.nats_api import send_msg_with_channel

    User.objects.create(
        username="alice_nats_test",
        display_name="Alice",
        email="alice_nats@example.com",
        password=make_password("password"),
    )

    channel = Channel.objects.create(
        name="test-email-username-recv",
        channel_type=ChannelChoices.EMAIL,
        description="",
        config={
            "mail_sender": "no-reply@example.com",
            "smtp_server": "smtp.example.com",
            "port": 25,
            "smtp_user": "smtp",
            "smtp_pwd": "pwd",
            "smtp_usessl": False,
            "smtp_usetls": False,
        },
    )

    sent_to = []

    class FakeSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def login(self, u, p):
            pass

        def send_message(self, msg):
            sent_to.append(msg["To"])

        def quit(self):
            pass

    monkeypatch.setattr("apps.system_mgmt.utils.channel_utils.smtplib.SMTP", FakeSMTP)

    result = send_msg_with_channel(channel.id, "Test Alert", "<p>alert</p>", ["alice_nats_test"])

    assert result["result"] is True, f"Expected success but got: {result}"
    assert len(sent_to) == 1
    assert "alice_nats@example.com" in sent_to[0]


@pytest.mark.django_db
def test_sync_opspilot_nats_channels_create_update_delete():
    """OpsPilot 通道对账：新增、改名/换组、对账删除已移除节点。"""
    from apps.system_mgmt.models import Channel, ChannelChoices
    from apps.system_mgmt.nats_api import OPSPILOT_NATS_NAMESPACE, sync_opspilot_nats_channels

    res = sync_opspilot_nats_channels(
        bot_id=7,
        bot_name="K8sBot",
        team=[2],
        nodes=[{"node_id": "n1", "name": "NATS触发"}, {"node_id": "n2", "name": "NATS触发 1"}],
    )
    assert res["result"] is True
    assert res["data"] == {"created": 2, "updated": 0, "deleted": 0}

    def _bot_channels(bot_id=7):
        return [
            c
            for c in Channel.objects.filter(channel_type=ChannelChoices.NATS)
            if (c.config or {}).get("source") == "opspilot" and (c.config or {}).get("bot_id") == bot_id
        ]

    chans = _bot_channels()
    assert len(chans) == 2
    c1 = next(c for c in chans if c.config["node_id"] == "n1")
    assert c1.name == "K8sBot - NATS触发"
    assert c1.config["source"] == "opspilot"
    assert c1.config["bot_id"] == 7
    assert c1.config["namespace"] == OPSPILOT_NATS_NAMESPACE
    assert c1.config["method_name"] == "trigger_workflow_by_nats"
    assert c1.team == [2]

    # 再次发布：n1 改名换组、删除 n2、新增 n3
    res2 = sync_opspilot_nats_channels(
        bot_id=7,
        bot_name="K8sBot",
        team=[3],
        nodes=[{"node_id": "n1", "name": "改名后"}, {"node_id": "n3", "name": "新节点"}],
    )
    assert res2["data"] == {"created": 1, "updated": 1, "deleted": 1}

    chans2 = {c.config["node_id"]: c for c in _bot_channels()}
    assert set(chans2.keys()) == {"n1", "n3"}
    assert chans2["n1"].name == "K8sBot - 改名后"
    assert chans2["n1"].team == [3]


@pytest.mark.django_db
def test_delete_opspilot_nats_channels_keeps_manual_channels():
    """删除 bot 名下托管通道，但不动用户手建的 NATS 通道。"""
    from apps.system_mgmt.models import Channel, ChannelChoices
    from apps.system_mgmt.nats_api import delete_opspilot_nats_channels, sync_opspilot_nats_channels

    sync_opspilot_nats_channels(bot_id=7, bot_name="B", team=[1], nodes=[{"node_id": "n1", "name": "x"}])
    Channel.objects.create(name="manual", channel_type=ChannelChoices.NATS, config={"namespace": "x"}, team=[1], description="")

    res = delete_opspilot_nats_channels(bot_id=7)
    assert res["data"]["deleted"] == 1
    assert Channel.objects.filter(name="manual").exists()
    assert not Channel.objects.filter(config__node_id="n1").exists()


def test_channel_viewset_rejects_opspilot_managed_channel():
    """ChannelViewSet 拒绝编辑/删除 OpsPilot 托管的 NATS 通道。"""
    import types as _types

    from apps.system_mgmt.models import Channel, ChannelChoices
    from apps.system_mgmt.viewset.channel_viewset import ChannelViewSet

    viewset = ChannelViewSet()
    request = _types.SimpleNamespace(user=_types.SimpleNamespace(locale="en"))

    managed = Channel(
        name="m",
        channel_type=ChannelChoices.NATS,
        config={"source": "opspilot", "bot_id": 1, "node_id": "n1"},
        team=[1],
        description="",
    )
    resp = viewset._reject_if_opspilot_managed(request, managed)
    assert resp is not None and resp.status_code == 403

    normal = Channel(name="m2", channel_type=ChannelChoices.NATS, config={"namespace": "x"}, team=[1], description="")
    assert viewset._reject_if_opspilot_managed(request, normal) is None


# ── reset_pwd 调用方身份校验测试（Issue #3441）─────────────────────────────────


def _make_caller(username, domain="domain.com"):
    """构造一个伪调用方用户对象（用于 _verify_token 返回值）。"""
    return types.SimpleNamespace(username=username, domain=domain)


def test_reset_pwd_无caller_token时拒绝请求(monkeypatch):
    """caller_token 缺失时应直接拒绝，不执行任何 DB 写入。"""
    monkeypatch.setattr(nats_api, "_verify_token", lambda token: _make_caller("alice"))
    result = reset_pwd("alice", "domain.com", "NewPass123!", caller_token="")
    assert result["result"] is False
    assert "caller_token" in result["message"]


def test_reset_pwd_caller_token无效时拒绝请求(monkeypatch):
    """_verify_token 抛异常（token 过期/篡改）时应返回 Unauthorized。"""

    def _raise(token):
        raise Exception("Token is invalid")

    monkeypatch.setattr(nats_api, "_verify_token", _raise)
    result = reset_pwd("alice", "domain.com", "NewPass123!", caller_token="bad.token")
    assert result["result"] is False
    assert "Unauthorized" in result["message"]


def test_reset_pwd_caller与目标用户不一致时拒绝(monkeypatch):
    """token 属于 bob，却要重置 alice 的密码——应拒绝（防止跨账号密码覆盖）。"""
    monkeypatch.setattr(nats_api, "_verify_token", lambda token: _make_caller("bob"))
    result = reset_pwd("alice", "domain.com", "NewPass123!", caller_token="bob.token")
    assert result["result"] is False
    assert "Unauthorized" in result["message"]


@pytest.mark.django_db
def test_reset_pwd_caller与目标用户一致时允许执行(monkeypatch):
    """token 属于 alice，重置 alice 自己的密码——应通过校验并更新密码。"""
    caller = _make_caller("alice", "domain.com")
    monkeypatch.setattr(nats_api, "_verify_token", lambda token: caller)

    saved = {}

    class _FakeUser:
        id = 1
        username = "alice"
        domain = "domain.com"
        temporary_pwd = True

        def save(self):
            saved["password"] = self.password
            saved["temporary_pwd"] = self.temporary_pwd

    class _FakeQS:
        def first(self):
            return _FakeUser()

    class _FakeManager:
        def filter(self, **kwargs):
            return _FakeQS()

    monkeypatch.setattr(nats_api.User, "objects", _FakeManager())

    # 使用真实的 PasswordValidator（不 mock，确保测试覆盖完整路径）
    result = reset_pwd("alice", "domain.com", "ValidPass1!", caller_token="alice.token")
    assert result["result"] is True
    assert "password" in saved  # 密码已被写入
    assert saved["temporary_pwd"] is False


@pytest.mark.django_db
def test_reset_pwd_空domain与default_domain等价_不被跨domain绕过(monkeypatch):
    """caller.domain='domain.com' 与 target domain='' 应被视为同一域，不应误拒或被绕过。"""
    # caller domain 为 domain.com（默认域），目标 domain 为空（等价 domain.com）
    caller = _make_caller("alice", "domain.com")
    monkeypatch.setattr(nats_api, "_verify_token", lambda token: caller)

    saved = {}

    class _FakeUser:
        id = 1
        username = "alice"
        domain = "domain.com"
        temporary_pwd = True

        def save(self):
            saved["password"] = self.password
            saved["temporary_pwd"] = self.temporary_pwd

    class _FakeQS:
        def first(self):
            return _FakeUser()

    class _FakeManager:
        def filter(self, **kwargs):
            return _FakeQS()

    monkeypatch.setattr(nats_api.User, "objects", _FakeManager())
    # domain="" should normalise to "domain.com" on both sides → allowed
    result = reset_pwd("alice", "", "ValidPass1!", caller_token="alice.token")
    assert result["result"] is True


def test_reset_pwd_不同domain时拒绝(monkeypatch):
    """caller 属于 domain.com，target domain 为 corp.com——应拒绝跨域改密。"""
    caller = _make_caller("alice", "domain.com")
    monkeypatch.setattr(nats_api, "_verify_token", lambda token: caller)
    result = reset_pwd("alice", "corp.com", "ValidPass1!", caller_token="alice.token")
    assert result["result"] is False
    assert "Unauthorized" in result["message"]


@pytest.mark.django_db
def test_search_opspilot_nats_channels_filters_by_source_and_bot():
    """新增接口：只返回 opspilot 托管的 NATS 通道，支持按 bot_id 过滤、全局列举，带 bot_id/node_id。"""
    from apps.system_mgmt.models import Channel, ChannelChoices
    from apps.system_mgmt.nats_api import search_opspilot_nats_channels, sync_opspilot_nats_channels

    # bot 7 两个托管通道
    sync_opspilot_nats_channels(
        bot_id=7,
        bot_name="BotA",
        team=[2],
        nodes=[{"node_id": "n1", "name": "NATS触发"}, {"node_id": "n2", "name": "NATS触发 1"}],
    )
    # bot 8 一个托管通道
    sync_opspilot_nats_channels(bot_id=8, bot_name="BotB", team=[3], nodes=[{"node_id": "m1", "name": "入口"}])
    # 一个用户手建的普通 NATS 通道（无 source），不应出现
    Channel.objects.create(
        name="manual", channel_type=ChannelChoices.NATS, config={"namespace": "bklite", "method_name": "x"}, team=[2], description=""
    )

    # 全局列举：只含 opspilot 托管（3 条），不含手建
    all_res = search_opspilot_nats_channels()
    assert all_res["result"] is True
    names = {c["name"] for c in all_res["data"]}
    assert "manual" not in names
    assert len(all_res["data"]) == 3
    sample = all_res["data"][0]
    assert set(sample.keys()) >= {"id", "name", "description", "team", "bot_id", "node_id", "supports_notify_person"}
    assert sample["supports_notify_person"] is False
    assert "config" not in sample
    # 按 bot_id 过滤
    bot7 = search_opspilot_nats_channels(bot_id=7)
    assert {c["node_id"] for c in bot7["data"]} == {"n1", "n2"}
    assert all(c["bot_id"] == 7 for c in bot7["data"])

    # 按 teams 过滤（team 3 → 只 bot8）
    team3 = search_opspilot_nats_channels(teams=[3])
    assert {c["node_id"] for c in team3["data"]} == {"m1"}


@pytest.mark.django_db
def test_search_opspilot_nats_channels_projects_strict_notify_person():
    from apps.system_mgmt.models import Channel, ChannelChoices
    from apps.system_mgmt.nats_api import search_opspilot_nats_channels

    Channel.objects.create(
        name="managed-enabled",
        channel_type=ChannelChoices.NATS,
        config={"source": "opspilot", "supports_notify_person": True, "bot_id": 10, "node_id": "enabled"},
        team=[4],
        description="d",
    )
    Channel.objects.create(
        name="managed-disabled",
        channel_type=ChannelChoices.NATS,
        config={"source": "opspilot", "supports_notify_person": 1, "bot_id": 10, "node_id": "disabled"},
        team=[4],
        description="d",
    )

    result = search_opspilot_nats_channels()
    by_name = {item["name"]: item for item in result["data"]}
    assert by_name["managed-enabled"]["supports_notify_person"] is True
    assert by_name["managed-disabled"]["supports_notify_person"] is False
    assert "config" not in by_name["managed-enabled"]


@pytest.mark.django_db(transaction=True)
def test_wechat_user_register_uses_select_for_update_inside_transaction(monkeypatch):
    """
    验证 wechat_user_register 的 RMW 操作受 select_for_update 保护。
    若将修复代码 revert（去掉 transaction.atomic + select_for_update），本测试必须失败。
    """
    import threading
    from unittest.mock import MagicMock

    from apps.system_mgmt.nats_api import wechat_user_register

    select_for_update_called = threading.Event()

    class _SFUQuerSet:
        """模拟 select_for_update() 返回的 queryset，支持 get_or_create"""

        def get_or_create(self, username, defaults=None):
            select_for_update_called.set()
            # 构造最小 User 对象
            user = MagicMock()
            user.group_list = []
            user.role_list = []
            user.last_login = None
            user.id = 1
            user.username = username
            user.display_name = defaults.get("display_name", "") if defaults else ""
            user.locale = "zh-Hans"
            user.timezone = "Asia/Shanghai"
            return user, True

    class _FakeUserObjects:
        def select_for_update(self):
            return _SFUQuerSet()

        def get_or_create(self, *args, **kwargs):
            # 未经 select_for_update 直接调用——不应发生
            return MagicMock(group_list=[], role_list=[]), True

    monkeypatch.setattr(nats_api.User, "objects", _FakeUserObjects())

    # 让 Group / Role 查询返回空，简化测试
    monkeypatch.setattr(
        nats_api.Group,
        "objects",
        MagicMock(
            **{
                "filter.return_value.first.return_value": None,
            }
        ),
    )
    monkeypatch.setattr(
        nats_api.Role,
        "objects",
        MagicMock(
            **{
                "filter.return_value.values_list.return_value": [],
            }
        ),
    )

    # 屏蔽 JWT 签名
    monkeypatch.setattr(nats_api, "_build_jwt_payload", lambda user_id: {})
    import jwt as _jwt

    monkeypatch.setattr(_jwt, "encode", lambda **kwargs: "fake-token")

    result = wechat_user_register("wx_test_race", "测试用户")

    assert result["result"] is True, "wechat_user_register 应返回 result=True"
    assert select_for_update_called.is_set(), "select_for_update() 未被调用——RMW 操作缺少悲观锁，并发时会丢失更新（issue #3460）"
