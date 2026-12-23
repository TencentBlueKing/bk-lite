"""每个范围内采集插件的 probe 只走连通性函数，不拉完整清单。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from core.collection.contracts import AccessProbeStatus


class _Client:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False


@pytest.mark.asyncio
async def test_mysql_probe_reads_version_only():
    from plugins.inputs.mysql.mysql_info import MysqlInfo

    info = MysqlInfo.__new__(MysqlInfo)
    called = []

    async def connect():
        called.append("connect")

    async def sql(query):
        called.append(query)
        return [{"Value": "8.0.36"}]

    async def close():
        called.append("close")

    async def inventory():
        called.append("inventory")

    info._connect = connect
    info._exec_sql = sql
    info.close = close
    info.list_all_resources = inventory

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["connect", "SHOW GLOBAL VARIABLES LIKE 'version'", "close"]


@pytest.mark.asyncio
async def test_postgresql_probe_reads_server_version_only():
    from plugins.inputs.postgresql.postgresql_info import PostgresqlInfo

    info = PostgresqlInfo.__new__(PostgresqlInfo)
    called = []

    async def connect():
        called.append("connect")

    async def sql(query):
        called.append(query)
        return [{"server_version": "16.1"}]

    async def close():
        called.append("close")

    async def inventory():
        called.append("inventory")

    info._connect = connect
    info._exec_sql = sql
    info.close = close
    info.list_all_resources = inventory

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert "SHOW server_version" in called
    assert "inventory" not in called


@pytest.mark.asyncio
async def test_mssql_probe_reads_product_version_only():
    from plugins.inputs.mssql.mssql_info import MSSQLInfo

    info = MSSQLInfo.__new__(MSSQLInfo)
    called = []

    async def connect():
        called.append("connect")

    async def sql(query):
        called.append(query)
        return {"version": "15.0.2000.5"}

    async def close():
        called.append("close")

    async def collect():
        called.append("collect")

    info._connect = connect
    info._exec_sql = sql
    info.close = close
    info._collect = collect

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert "ProductVersion" in called[1]
    assert "collect" not in called


@pytest.mark.asyncio
async def test_influxdb_probe_checks_health_not_buckets():
    from plugins.inputs.influxdb.influxdb_info import InfluxdbInfo

    info = InfluxdbInfo.__new__(InfluxdbInfo)
    info.token = ""
    paths = []

    async def get(_client, path, headers=None):
        paths.append(path)
        return SimpleNamespace(
            status_code=200,
            content=b"{}",
            headers={"X-Influxdb-Version": "2.7.1"},
            json=lambda: {"version": "2.7.1"},
        )

    info._client = lambda: _Client()
    info._get = get

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert paths == ["/health"]


@pytest.mark.asyncio
async def test_aliyun_probe_calls_connection_result_not_inventory():
    from plugins.inputs.aliyun.aliyun_info import CwAliyun

    info = CwAliyun.__new__(CwAliyun)
    called = []

    def connection():
        called.append("regions")
        return {"result": True}

    async def inventory(**_kwargs):
        called.append("inventory")

    info._probe_connection = connection
    info.list_all_resources = inventory

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["regions"]


def test_aliyun_connection_result_keeps_the_failure_message():
    from plugins.inputs.aliyun.aliyun_info import Aliyun

    manager = Aliyun.__new__(Aliyun)
    manager.list_regions = lambda ids=None: {
        "result": False,
        "message": "HTTP Status: 404 Error:InvalidAccessKeyId.NotFound Specified access key is not found.",
    }

    payload = manager.get_connection_result()

    assert payload["result"] is False
    assert "InvalidAccessKeyId" in str(payload.get("message") or "")


@pytest.mark.asyncio
async def test_aliyun_wrong_key_is_authentication_failed():
    from plugins.inputs.aliyun.aliyun_info import CwAliyun

    info = CwAliyun.__new__(CwAliyun)

    def connection():
        return {
            "result": False,
            "message": "HTTP Status: 404 Error:InvalidAccessKeyId.NotFound Specified access key is not found.",
        }

    info._probe_connection = connection

    result = await info.probe()

    assert result.status == AccessProbeStatus.AUTH_FAILED
    assert result.error_code == "authentication_failed"


@pytest.mark.asyncio
async def test_qcloud_probe_calls_test_connection_not_inventory():
    from plugins.inputs.qcloud.qcloud_info import TencentCloudManager

    info = TencentCloudManager.__new__(TencentCloudManager)
    called = []

    def list_regions():
        called.append("regions")
        return ["ap-guangzhou"]

    def exec_script():
        called.append("inventory")

    info.list_regions = list_regions
    info.exec_script = exec_script

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["regions"]


@pytest.mark.asyncio
async def test_hwcloud_probe_calls_connection_result_not_inventory():
    from plugins.inputs.hwcloud.huaweicloud_info import HuaweiCloudManager

    info = HuaweiCloudManager.__new__(HuaweiCloudManager)
    called = []

    def connection():
        called.append("domains")
        return {"result": True}

    def ecs():
        called.append("inventory")

    info._probe_connection = connection
    info.get_ecs = ecs

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["domains"]


@pytest.mark.asyncio
async def test_fusioninsight_probe_logs_in_without_listing_clusters():
    from plugins.inputs.fusioninsight.fusioninsight_info import FusionInsightManager

    info = FusionInsightManager.__new__(FusionInsightManager)
    info._client = None
    info._authed = False
    called = []

    async def login():
        called.append("login")

    async def clusters():
        called.append("inventory")

    info.login = login
    info.exec_script = clusters

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["login"]


@pytest.mark.asyncio
async def test_vcenter_probe_opens_and_closes_a_session():
    from plugins.inputs.vmware_vc.vmware_info import VmwareManage

    info = VmwareManage.__new__(VmwareManage)
    called = []

    def connect():
        called.append("session")

    def disconnect():
        called.append("disconnect")

    def service():
        called.append("inventory")

    info.connect_vc = connect
    info.disconnect_vc = disconnect
    info.service = service

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["session", "disconnect"]


@pytest.mark.asyncio
async def test_hyperv_probe_uses_winrm_login_not_the_discover_script(monkeypatch):
    from plugins.inputs.hyperv_host.hyperv_info import HypervInfo

    async def adhoc(**kwargs):
        assert kwargs["module"] == "win_shell"
        assert kwargs["module_args"] == "Write-Output ok"
        return {"success": True}

    monkeypatch.setattr("plugins.inputs.hyperv_host.hyperv_info.ansible_adhoc", adhoc)
    info = HypervInfo.__new__(HypervInfo)
    info.node_id = "node-1"
    info.host = "10.0.0.8"
    info.username = "ops"
    info.password = "secret-value"
    info.port = 5985
    info.params = {}
    info.execute_timeout = 5

    def read_script():
        raise AssertionError("discover script")

    info._read_script = read_script

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY


@pytest.mark.asyncio
async def test_oceanstor_probe_logs_in_without_fetching_pools(monkeypatch):
    from plugins.inputs.oceanstor.oceanstor_info import OceanStorManager

    info = OceanStorManager.__new__(OceanStorManager)
    info.timeout = 1
    info.verify_tls = False
    info.device_id = None
    called = []

    async def login():
        called.append("login")

    async def logout():
        called.append("logout")

    async def fetch_all(_path):
        called.append("inventory")

    info.login = login
    info.logout = logout
    info._fetch_all = fetch_all

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["login", "logout"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "probe_status", "error_code"),
    [
        (401, AccessProbeStatus.AUTH_FAILED, "credential_user_or_password"),
        (403, AccessProbeStatus.CAPABILITY_DENIED, "capability_denied"),
    ],
)
async def test_oceanstor_probe_separates_forbidden_from_credential(monkeypatch, status_code, probe_status, error_code):
    from plugins.inputs.oceanstor import oceanstor_info

    class _Response:
        def __init__(self, code):
            self.status_code = code

        def json(self):
            return {}

    class _Client:
        def __init__(self, *_args, **_kwargs):
            return None

        async def post(self, *_args, **_kwargs):
            return _Response(status_code)

        async def delete(self, *_args, **_kwargs):
            return _Response(200)

        async def aclose(self):
            return None

    monkeypatch.setattr(oceanstor_info.httpx, "AsyncClient", _Client)
    result = await oceanstor_info.OceanStorManager({"host": "10.0.0.8", "username": "collector", "password": "secret-value"}).probe()

    assert result.status == probe_status
    assert result.error_code == error_code
    assert "secret-value" not in result.detail


def test_batch_size_follows_the_row_count():
    from core.collection.access_check import access_check_batch_size, access_row_count
    from core.collection.runtime import CollectionRequest

    assert access_check_batch_size(20) == 20
    assert access_check_batch_size(49) == 49
    assert access_check_batch_size(50) == 20
    assert access_check_batch_size(99) == 20
    assert access_check_batch_size(100) == 20
    assert access_check_batch_size(160) == 20
    assert access_check_batch_size(400) == 50
    assert access_check_batch_size(1000) == 50

    request = CollectionRequest(
        task_id="check-1",
        plugin_ref="mysql.config",
        targets=tuple(f"10.0.0.{index}" for index in range(40)),
        credentials=(
            {"credential_id": "credential-1", "password": "secret"},
            {"credential_id": "credential-2", "password": "secret", "target_host": "10.0.0.1"},
        ),
        params={"run_purpose": "access_check"},
    )
    assert access_row_count(request) == 41


@pytest.mark.asyncio
async def test_small_checks_return_once():
    from core.collection.access_check import emit_access_check_batches

    async def targets():
        for index in range(40):
            yield (SimpleNamespace(target=str(index)),)

    sent = []

    async def publish(status, rows):
        sent.append((status, len(rows)))
        return True

    await emit_access_check_batches(targets(), publish, total=40)

    assert sent == [("finished", 40)]


@pytest.mark.asyncio
async def test_access_check_returns_every_ten_targets():
    from core.collection.access_check import emit_access_check_batches

    async def targets():
        for index in range(25):
            yield (SimpleNamespace(target=f"10.0.0.{index}"),)

    sent = []

    async def publish(status, rows):
        sent.append((status, tuple(row.target for row in rows)))
        return True

    await emit_access_check_batches(targets(), publish, total=25, batch_size=10)

    assert [item[0] for item in sent] == ["running", "running", "finished"]
    assert len(sent[0][1]) == 10
    assert len(sent[1][1]) == 10
    assert sent[2][1] == tuple(f"10.0.0.{index}" for index in range(20, 25))


@pytest.mark.asyncio
async def test_access_check_keeps_a_batch_when_the_callback_is_not_accepted():
    from core.collection.access_check import emit_access_check_batches

    async def targets():
        for index in range(15):
            yield (SimpleNamespace(target=str(index)),)

    sent = []

    async def publish(status, rows):
        sent.append((status, len(rows)))
        return status == "finished"

    await emit_access_check_batches(targets(), publish, total=15, batch_size=10)

    assert sent == [("running", 10), ("finished", 15)]


@pytest.mark.asyncio
async def test_netapp_probe_reads_cluster_not_storage_objects():
    from plugins.inputs.netapp_ontap.netapp_ontap_info import NetAppOntapManager

    info = NetAppOntapManager.__new__(NetAppOntapManager)
    info.timeout = 1
    info.verify_tls = False
    info._client = None
    called = []

    async def get_json(path, params=None, required=False):
        called.append(path)
        return {"name": "cluster"}

    async def fetch_records(*_args, **_kwargs):
        called.append("inventory")

    info._get_json = get_json
    info._fetch_records = fetch_records

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["cluster"]


def test_mysql_failure_names_the_field_and_keeps_the_secret_out():
    from plugins.inputs.mysql.mysql_info import classify_mysql_failure
    from pymysql.err import OperationalError

    secret = "secret-do-not-return"
    auth = classify_mysql_failure(
        OperationalError(1045, f"Access denied for user 'root' (using password: YES) {secret}"),
        user_present=True,
        password_present=True,
    )
    assert auth is not None
    assert auth.status == AccessProbeStatus.AUTH_FAILED
    assert auth.error_code == "credential_user_or_password"
    assert secret not in auth.error_code
    assert secret not in auth.detail

    missing_user = classify_mysql_failure(OperationalError(1045, "Access denied"), user_present=False, password_present=True)
    assert missing_user is not None
    assert missing_user.error_code == "credential_user"

    empty_password = classify_mysql_failure(
        OperationalError(1045, "Access denied (using password: NO)"),
        user_present=True,
        password_present=False,
    )
    assert empty_password is not None
    assert empty_password.error_code == "credential_password"

    database = classify_mysql_failure(
        OperationalError(1049, f"Unknown database '{secret}'"),
        user_present=True,
        password_present=True,
    )
    assert database is not None
    assert database.error_code == "credential_database"
    assert secret not in database.error_code
    assert secret not in database.detail

    refused = classify_mysql_failure(
        OperationalError(2003, "Can't connect to MySQL server (Connection refused)"),
        user_present=True,
        password_present=True,
    )
    assert refused is not None
    assert refused.status == AccessProbeStatus.TARGET_UNREACHABLE
    assert refused.error_code == "tcp_connection_refused"

    assert classify_mysql_failure(RuntimeError(f"TypeError {secret}"), user_present=True, password_present=True) is None


@pytest.mark.asyncio
async def test_probe_code_error_becomes_system_error_without_the_message():
    from core.collection.contracts import TargetCollectionContext, TargetExecutorSettings
    from core.collection.credential_attempt import CredentialAttemptRunner
    from core.collection.execution_plan import ExecutionPlan
    from core.collection.metrics import CollectionMetrics
    from core.collection.runtime import CollectionRequest

    secret = "secret-do-not-return"

    class _Boom:
        async def probe(self, target, credential, context, *, timeout_seconds):
            raise RuntimeError(f"password={secret}")

    runner = CredentialAttemptRunner(
        access_probe=_Boom(),
        plugin=object(),
        credential_policy=object(),
        settings=TargetExecutorSettings(),
        plan=ExecutionPlan(
            preflight_timeout_seconds=1,
            probe_timeout_seconds=1,
            collection_timeout_seconds=1,
            publish_timeout_seconds=1,
            execution_mode="sync",
            capacity_group="default",
        ),
        metrics=CollectionMetrics(),
    )
    request = CollectionRequest(
        task_id="check-1",
        plugin_ref="mysql.config",
        targets=("127.0.0.1",),
        params={"run_purpose": "access_check"},
    )
    result = await runner.run(
        request,
        "127.0.0.1",
        ({"credential_id": "credential-1", "name": "凭据 1", "password": secret},),
        TargetCollectionContext(
            task_id="check-1",
            plugin_ref="mysql.config",
            fence=0,
            params={"_log_plugin_call_chain": True},
        ),
        target_started_at=0,
    )

    row = result.access_rows[0]
    assert row.conclusion == "system_error"
    assert row.detail_code == "system_error"
    assert secret not in row.detail_code
    assert secret not in row.conclusion
    assert secret not in row.credential_name


@pytest.mark.asyncio
async def test_dell_unity_probe_reads_system_not_inventory(monkeypatch):
    from plugins.inputs.dell_unity import dell_unity_info

    called = []

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            called.append(("client", kwargs.get("verify")))

        async def get(self, url, **kwargs):
            called.append(url)
            if "pool" in url or "lun" in url or "disk" in url:
                raise AssertionError("inventory must not be fetched during probe")
            return SimpleNamespace(status_code=200, headers={}, cookies={})

        async def aclose(self):
            called.append("close")

    monkeypatch.setattr(dell_unity_info.httpx, "AsyncClient", FakeAsyncClient)
    manager = dell_unity_info.DellUnityManager({"host": "10.0.0.20", "username": "collector", "password": "secret", "verify_tls": True})

    result = await manager.probe()

    assert result.status == AccessProbeStatus.READY
    assert any("types/system/instances" in str(item) for item in called)
    assert "close" in called


@pytest.mark.asyncio
async def test_ipmi_probe_reads_power_not_inventory(monkeypatch):
    from plugins.inputs.physcial_server.physcial_server_info import PhyscialServerIPMIInfo

    called = []

    class FakeCommand:
        def __init__(self, **kwargs):
            called.append(("session", kwargs["bmc"]))

        def get_power(self):
            called.append("power")
            return {"powerstate": "on"}

        def get_inventory(self):
            raise AssertionError("inventory must not be fetched during probe")

    monkeypatch.setattr("pyghmi.ipmi.command.Command", FakeCommand)
    info = PhyscialServerIPMIInfo({"host": "10.0.0.30", "username": "admin", "password": "secret"})

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == [("session", "10.0.0.30"), "power"]


def test_ipmi_probe_closes_session_so_later_checks_do_not_hang(monkeypatch):
    from plugins.inputs.physcial_server.physcial_server_info import PhyscialServerIPMIInfo

    seen = []

    class FakeSession:
        def logout(self):
            seen.append("logout")

    class FakeCommand:
        def __init__(self, **kwargs):
            seen.append(("open", kwargs.get("keepalive")))
            self.ipmi_session = FakeSession()

        def get_power(self):
            seen.append("power")
            return {"powerstate": "on"}

    monkeypatch.setattr("pyghmi.ipmi.command.Command", FakeCommand)
    result = PhyscialServerIPMIInfo({"host": "10.0.0.30", "username": "admin", "password": "secret", "privilege": "administrator"})._probe_sync()

    assert result.status == AccessProbeStatus.READY
    assert seen == [("open", False), "power", "logout"]


def test_ipmi_logout_failure_keeps_ready_and_logs_error_type(monkeypatch, caplog):
    import logging

    from plugins.inputs.physcial_server.physcial_server_info import PhyscialServerIPMIInfo

    class FakeSession:
        def logout(self):
            raise RuntimeError("logout-secret-password")

    class FakeCommand:
        def __init__(self, **kwargs):
            self.ipmi_session = FakeSession()

        def get_power(self):
            return {"powerstate": "on"}

    monkeypatch.setattr("pyghmi.ipmi.command.Command", FakeCommand)
    with caplog.at_level(logging.DEBUG):
        result = PhyscialServerIPMIInfo({"host": "10.0.0.30", "username": "admin", "password": "secret", "privilege": "administrator"})._probe_sync()

    assert result.status == AccessProbeStatus.READY
    records = [record for record in caplog.records if record.msg == "event=ipmi_logout_failed error_type=%s"]
    assert len(records) == 1
    assert records[0].args == ("RuntimeError",)
    assert records[0].getMessage() == "event=ipmi_logout_failed error_type=RuntimeError"
    assert "logout-secret-password" not in records[0].getMessage()
    assert "secret" not in records[0].getMessage()


def test_ipmi_probe_discards_failed_login_session(monkeypatch):
    from plugins.inputs.physcial_server.physcial_server_info import PhyscialServerIPMIInfo
    from pyghmi.ipmi.private.session import Session

    leftover = object()
    key = ("10.0.0.30", "admin", "bad-password", 623, None)
    Session.initting_sessions[key] = leftover

    class FakeCommand:
        def __init__(self, **kwargs):
            raise Exception("Incorrect password provided")

    monkeypatch.setattr("pyghmi.ipmi.command.Command", FakeCommand)
    try:
        result = PhyscialServerIPMIInfo({"host": "10.0.0.30", "username": "admin", "password": "bad-password", "port": 623})._probe_sync()
        assert result.status == AccessProbeStatus.AUTH_FAILED
        assert key not in Session.initting_sessions
    finally:
        Session.initting_sessions.pop(key, None)


@pytest.mark.asyncio
async def test_network_config_probe_logs_in_and_enables_without_collect_commands(monkeypatch):
    from plugins.inputs.network_config_file.network_config_file_info import NetworkConfigFileInfo

    commands = []

    class FakeConnect:
        async def open(self):
            commands.append("open")

        async def acquire_priv(self, privilege):
            commands.append(privilege)

        async def send_command(self, command, **kwargs):
            raise AssertionError(f"user collect command must not run: {command}")

        async def close(self):
            commands.append("close")

    monkeypatch.setattr(
        "plugins.inputs.network_config_file.network_config_file_info.AsyncScrapli",
        lambda **kwargs: FakeConnect(),
    )
    plugin = NetworkConfigFileInfo(
        {
            "host": "10.0.0.1",
            "username": "admin",
            "password": "secret",
            "device_type": "cisco_ios",
            "commands": "show running-config",
            "enable_password": "enable-secret",
            "config_name": "running-config",
            "protocol_version": "2",
            "target_instance_uuid": "123e4567-e89b-42d3-a456-426614174000",
        }
    )

    result = await plugin.probe()

    assert result.status == AccessProbeStatus.READY
    assert commands == ["open", "privilege_exec", "close"]
    assert "running-config" not in str(result.evidence or "")
    assert "show running-config" not in str(result.detail or "")


@pytest.mark.asyncio
async def test_oracle_probe_reads_version_not_inventory(monkeypatch):
    from plugins.inputs.oracle import oracle_info

    called = []

    class FakeCursor:
        async def execute(self, query):
            called.append(query)

        async def fetchone(self):
            return ("Oracle Database 19c",)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

    class FakeConnection:
        def cursor(self):
            return FakeCursor()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

    async def connect_async(**kwargs):
        called.append("connect")
        return FakeConnection()

    monkeypatch.setattr(oracle_info.oracledb, "connect_async", connect_async)
    info = oracle_info.OracleInfo({"host": "10.0.0.40", "user": "scott", "password": "secret", "service_name": "orcl"})
    info.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["connect", "SELECT * FROM v$version WHERE rownum=1"]


@pytest.mark.asyncio
async def test_custom_linux_plugin_probe_runs_generic_script_not_user_script(monkeypatch):
    from plugins.inputs.custom_script.collector import CustomScriptCollector

    payloads = []

    async def fake_request(subject, payload=None, timeout=None):
        body = payload.decode() if isinstance(payload, (bytes, bytearray)) else str(payload)
        payloads.append(body)
        if "echo user-mysql-scan" in body:
            raise AssertionError("custom plugin must not run user script or mysql protocol probe")
        return {"success": True, "result": "ok"}

    monkeypatch.setattr("plugins.script_executor.nats_request", fake_request)
    collector = CustomScriptCollector(
        {
            "custom_plugin_id": "custom_mysql_scan",
            "os_type": "linux",
            "script_content": "echo user-mysql-scan",
            "node_id": "node-1",
            "host": "10.0.0.8",
            "username": "root",
            "password": "secret",
            "model_id": "mysql",
        }
    )

    result = await collector.probe()

    assert result.status == AccessProbeStatus.READY
    assert any("true" in item for item in payloads)
    assert all("echo user-mysql-scan" not in item for item in payloads)


@pytest.mark.asyncio
async def test_network_config_enable_failure_is_enable_rejected(monkeypatch):
    from plugins.inputs.network_config_file.network_config_file_info import NetworkConfigFileInfo

    class FakeConnect:
        async def open(self):
            return None

        async def acquire_priv(self, privilege):
            raise RuntimeError("enable failed")

        async def send_command(self, command, **kwargs):
            raise AssertionError(f"user collect command must not run: {command}")

        async def close(self):
            return None

    monkeypatch.setattr(
        "plugins.inputs.network_config_file.network_config_file_info.AsyncScrapli",
        lambda **kwargs: FakeConnect(),
    )
    plugin = NetworkConfigFileInfo(
        {
            "host": "10.0.0.1",
            "username": "admin",
            "password": "secret",
            "device_type": "cisco_ios",
            "commands": "show running-config",
            "enable_password": "wrong-enable",
            "config_name": "running-config",
            "protocol_version": "2",
            "target_instance_uuid": "123e4567-e89b-42d3-a456-426614174000",
        }
    )

    result = await plugin.probe()

    assert result.status == AccessProbeStatus.CAPABILITY_DENIED
    assert result.error_code == "enable_rejected"


@pytest.mark.asyncio
async def test_custom_windows_plugin_probe_uses_winrm_not_user_script(monkeypatch):
    from plugins.inputs.custom_script.collector import CustomScriptCollector

    called = []

    async def fake_adhoc(**kwargs):
        called.append(kwargs)
        assert kwargs["module_args"] == "Write-Output ok"
        assert "Get-User-Inventory" not in str(kwargs)
        return {"success": True, "result": [{"stdout": "ok"}]}

    monkeypatch.setattr("plugins.winrm_probe.ansible_adhoc", fake_adhoc)
    collector = CustomScriptCollector(
        {
            "custom_plugin_id": "custom_windows_scan",
            "os_type": "windows",
            "script_content": "Get-User-Inventory",
            "node_id": "node-1",
            "host": "10.0.0.9",
            "username": "Administrator",
            "password": "secret",
            "model_id": "mysql",
        }
    )

    result = await collector.probe()

    assert result.status == AccessProbeStatus.READY
    assert called[0]["module"] == "win_shell"
    assert called[0]["host_credentials"][0]["connection"] == "winrm"


@pytest.mark.asyncio
async def test_winrm_probe_clamps_timeout(monkeypatch):
    from plugins.winrm_probe import probe_winrm

    called = []

    async def fake_adhoc(**kwargs):
        called.append(kwargs)
        return {"success": True}

    monkeypatch.setattr("plugins.winrm_probe.ansible_adhoc", fake_adhoc)
    await probe_winrm({"host": "10.0.0.9", "node_id": "node-1", "execute_timeout": "99999"})
    await probe_winrm({"host": "10.0.0.9", "node_id": "node-1", "execute_timeout": "bad"})

    assert called[0]["execute_timeout"] == 600
    assert called[1]["execute_timeout"] == 60


@pytest.mark.asyncio
async def test_network_topo_probe_gets_sysname_not_topology(monkeypatch):
    from plugins.inputs.network_topo.snmp_topo import SnmpTopo

    called = []

    class FakeEngine:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

    async def fake_get_cmd(*args, **kwargs):
        called.append(len(args[4:]))
        return (None, 0, 0, [("1.3.6.1.2.1.1.1.0", "linux"), ("1.3.6.1.2.1.1.5.0", "sw1")])

    monkeypatch.setattr("plugins.inputs.network_topo.snmp_topo.hlapi_get_cmd", fake_get_cmd)
    topo = SnmpTopo({"host": "10.0.0.2", "version": "v2c", "community": "public"})
    monkeypatch.setattr(topo, "_shared_engine", lambda: FakeEngine())
    topo.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("topology inventory"))
    topo.bulkCmd = lambda: (_ for _ in ()).throw(AssertionError("bulk walk"))

    result = await topo.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == [2]


@pytest.mark.asyncio
async def test_enterprise_nacos_probe_reads_health_not_inventory(monkeypatch):
    from enterprise.plugins.inputs.nacos.nacos_info import NacosInfo

    called = []
    info = NacosInfo({"host": "10.0.0.11", "username": "nacos", "password": "secret"})

    def login():
        called.append("login")
        info.access_token = "token"

    def get(url, timeout=None):
        called.append(url)
        if "service/list" in url or "config/list" in url or "namespace/list" in url:
            raise AssertionError("inventory must not be fetched during probe")
        return SimpleNamespace(status_code=200)

    info._login = login
    info.session.get = get
    info.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called[0] == "login"
    assert any(item.endswith("/nacos/v1/console/health/readiness") for item in called)


@pytest.mark.asyncio
async def test_enterprise_oceanbase_probe_reads_version_not_inventory(monkeypatch):
    from enterprise.plugins.inputs.oceanbase.oceanbase_info import OceanBaseInfo

    called = []
    info = OceanBaseInfo({"host": "10.0.0.12", "user": "root", "password": "secret"})

    def connect():
        called.append("connect")

    class Cursor:
        def execute(self, query):
            called.append(query)

        def fetchone(self):
            return ("5.7.25",)

    info._connect = connect
    info.cursor = Cursor()
    info.close = lambda: called.append("close")
    info.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["connect", "SELECT VERSION()", "close"]


@pytest.mark.asyncio
async def test_enterprise_server_bmc_probe_reads_redfish_root_not_inventory():
    from enterprise.plugins.inputs.server_bmc.server_bmc_info import ServerBmcInfo

    called = []
    info = ServerBmcInfo({"host": "10.0.0.13", "username": "admin", "password": "secret"})

    def get(url, timeout=None):
        called.append(url)
        if "/Systems" in url or "/Chassis" in url or "/Managers" in url:
            raise AssertionError("inventory must not be fetched during probe")
        return SimpleNamespace(status_code=200)

    info.session.get = get
    info.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["https://10.0.0.13:443/redfish/v1/"]


@pytest.mark.asyncio
async def test_enterprise_aws_probe_reads_caller_identity_not_inventory():
    from enterprise.plugins.inputs.aws.aws_info import AWSManager

    called = []
    manager = AWSManager({"secret_id": "ak", "secret_key": "sk"})

    class FakeSts:
        def get_caller_identity(self):
            called.append("identity")
            return {"Account": "1"}

    manager.get_client = lambda service, region_name=None: FakeSts()
    manager.exec_script = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await manager.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["identity"]


@pytest.mark.asyncio
async def test_dell_unity_timeout_is_network_unreachable(monkeypatch):
    import httpx
    from plugins.inputs.dell_unity import dell_unity_info

    class TimeoutClient:
        def __init__(self, **kwargs):
            del kwargs

        async def get(self, url, **kwargs):
            del url, kwargs
            raise httpx.TimeoutException("timed out")

        async def aclose(self):
            return None

    monkeypatch.setattr(dell_unity_info.httpx, "AsyncClient", TimeoutClient)
    manager = dell_unity_info.DellUnityManager({"host": "10.0.0.20", "username": "collector", "password": "secret"})

    result = await manager.probe()

    assert result.status == AccessProbeStatus.TARGET_UNREACHABLE
    assert result.error_code == "tcp_connect_timeout"


@pytest.mark.asyncio
async def test_network_config_unexpected_cli_is_protocol_mismatch(monkeypatch):
    from plugins.inputs.network_config_file.network_config_file_info import NetworkConfigFileInfo

    class UnexpectedCli:
        async def open(self):
            raise RuntimeError("could not match expected prompt")

        async def close(self):
            return None

    monkeypatch.setattr(
        "plugins.inputs.network_config_file.network_config_file_info.AsyncScrapli",
        lambda **kwargs: UnexpectedCli(),
    )
    plugin = NetworkConfigFileInfo(
        {
            "host": "10.0.0.21",
            "username": "netops",
            "password": "secret",
            "device_type": "cisco_ios",
            "protocol_version": "2",
            "target_instance_uuid": "123e4567-e89b-42d3-a456-426614174000",
        }
    )

    result = await plugin.probe()

    assert result.status == AccessProbeStatus.PROTOCOL_MISMATCH
    assert result.error_code == "protocol_mismatch"


@pytest.mark.asyncio
async def test_community_nacos_probe_reads_health_not_inventory(monkeypatch):
    from plugins.inputs.nacos.nacos_info import NacosInfo

    called = []

    def fake_get(path, params=None):
        called.append(path)
        assert "service/list" not in path
        assert "config/list" not in path
        return SimpleNamespace(status_code=200)

    info = NacosInfo({"host": "10.0.0.31", "port": 8848, "username": "nacos", "password": "secret"})
    info._get = fake_get
    info.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["/nacos/v2/console/server/health"]


@pytest.mark.asyncio
async def test_community_highgo_probe_reads_version_not_inventory(monkeypatch):
    from plugins.inputs.highgo.highgo_info import HighgoInfo

    called = []
    info = HighgoInfo({"host": "10.0.0.32", "user": "highgo", "password": "secret"})

    def fake_query(sql, dbname=None):
        called.append(sql)
        return [{"v": "4.5"}]

    info._query = fake_query
    info.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["SELECT version() AS v"]


@pytest.mark.asyncio
async def test_community_server_bmc_probe_reads_redfish_root_not_inventory():
    from plugins.inputs.server_bmc.server_bmc_info import ServerBmcInfo

    called = []
    info = ServerBmcInfo({"host": "10.0.0.33", "user": "admin", "password": "secret"})

    def fake_get(path):
        called.append(path)
        assert "/Systems" not in path
        return SimpleNamespace(status_code=200)

    info._get = fake_get
    info.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["/redfish/v1/"]


@pytest.mark.asyncio
async def test_ambari_probe_reads_clusters_not_hosts(monkeypatch):
    from plugins.inputs.ambari.ambari_info import AmbariInfo

    called = []

    def fake_get(url, **kwargs):
        called.append(url)
        assert "/hosts" not in url
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr("requests.get", fake_get)
    result = await AmbariInfo({"host": "10.0.0.22", "user": "admin", "password": "secret"}).probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["http://10.0.0.22:8080/api/v1/clusters"]


@pytest.mark.asyncio
async def test_couchbase_probe_reads_pools_not_buckets(monkeypatch):
    from plugins.inputs.couchbase.couchbase_info import CouchbaseInfo

    called = []

    def fake_get(url, **kwargs):
        called.append(url)
        assert "/buckets" not in url
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr("requests.get", fake_get)
    result = await CouchbaseInfo({"host": "10.0.0.23", "user": "admin", "password": "secret"}).probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["http://10.0.0.23:8091/pools"]


@pytest.mark.asyncio
async def test_tdsql_probe_reads_version_only(monkeypatch):
    from plugins.inputs.tdsql.tdsql_info import TdsqlInfo

    called = []

    def fake_query(self, sql):
        called.append(sql)
        return [{"v": "TDSQL"}]

    monkeypatch.setattr(TdsqlInfo, "_query", fake_query)
    result = await TdsqlInfo({"host": "10.0.0.24", "user": "tdsql", "password": "secret"}).probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["SELECT VERSION() AS v"]


@pytest.mark.asyncio
async def test_driverless_protocol_probe_is_unsupported(monkeypatch):
    import builtins

    from plugins.inputs.iris.iris_info import IrisInfo
    from plugins.inputs.sap_hana.sap_hana_info import SapHanaInfo
    from plugins.inputs.tongrds.tongrds_info import TongrdsInfo

    real_import = builtins.__import__

    def missing_driver(name, *args, **kwargs):
        if name in {"iris", "hdbcli"}:
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    class _OpenSocket:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(builtins, "__import__", missing_driver)
    monkeypatch.setattr("socket.create_connection", lambda *args, **kwargs: _OpenSocket())

    from plugins.inputs.oceanbase.oceanbase_info import OceanbaseInfo

    iris_result = await IrisInfo({"host": "10.0.0.25", "user": "iris", "password": "secret"}).probe()
    hana_result = await SapHanaInfo({"host": "10.0.0.26", "user": "SYSTEM", "password": "secret"}).probe()
    tongrds_result = await TongrdsInfo({"host": "10.0.0.27", "user": "rds", "password": "secret"}).probe()
    oceanbase_result = await OceanbaseInfo({"host": "10.0.0.28", "user": "root", "password": "secret"}).probe()

    assert iris_result.status == AccessProbeStatus.NOT_SUPPORTED
    assert hana_result.status == AccessProbeStatus.NOT_SUPPORTED
    assert tongrds_result.status == AccessProbeStatus.NOT_SUPPORTED
    assert oceanbase_result.status == AccessProbeStatus.NOT_SUPPORTED


@pytest.mark.asyncio
async def test_physcial_server_protocol_probe_dispatches_by_collection_protocol(monkeypatch):
    from plugins.inputs.physcial_server.physcial_server_info import PhyscialServerProtocolInfo

    called = []

    class FakeIpmi:
        def __init__(self, kwargs):
            called.append(("ipmi", kwargs.get("collection_protocol")))

        async def probe(self):
            from core.collection.contracts import AccessProbeResult

            return AccessProbeResult(status=AccessProbeStatus.READY)

        async def list_all_resources(self):
            raise AssertionError("inventory")

    class FakeRedfish:
        def __init__(self, kwargs, transport=None):
            called.append(("redfish", kwargs.get("collection_protocol")))

        async def probe(self):
            from core.collection.contracts import AccessProbeResult

            return AccessProbeResult(status=AccessProbeStatus.READY)

        async def list_all_resources(self):
            raise AssertionError("inventory")

    monkeypatch.setattr(
        "plugins.inputs.physcial_server.physcial_server_info.PhyscialServerIPMIInfo",
        FakeIpmi,
    )
    monkeypatch.setattr(
        "plugins.inputs.physcial_server.physcial_server_info.PhyscialServerRedfishInfo",
        FakeRedfish,
    )

    ipmi = await PhyscialServerProtocolInfo({"host": "10.0.0.30", "collection_protocol": "ipmi"}).probe()
    redfish = await PhyscialServerProtocolInfo({"host": "10.0.0.31", "collection_protocol": "redfish"}).probe()

    assert ipmi.status == AccessProbeStatus.READY
    assert redfish.status == AccessProbeStatus.READY
    assert called == [("ipmi", "ipmi"), ("redfish", "redfish")]


@pytest.mark.asyncio
async def test_physcial_server_redfish_probe_reads_root_not_inventory():
    from plugins.inputs.physcial_server.redfish_info import PhyscialServerRedfishInfo

    called = []
    info = PhyscialServerRedfishInfo({"host": "10.0.0.32", "username": "admin", "password": "secret"})

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

    async def get_json(client, path):
        called.append(path)
        if path != "/redfish/v1/":
            raise AssertionError("inventory must not be fetched during probe")
        return {"Systems": {"@odata.id": "/redfish/v1/Systems"}, "RedfishVersion": "1.6.0"}

    info._client = lambda: FakeClient()
    info._get_json = get_json
    info.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["/redfish/v1/"]


def test_probe_timeout_is_network_unreachable():
    from core.collection.minimal_probe import classify_probe_failure

    result = classify_probe_failure(TimeoutError("timed out"))

    assert result.status == AccessProbeStatus.TARGET_UNREACHABLE
    assert result.error_code == "tcp_connect_timeout"


def test_cloud_invalid_access_key_is_authentication_failed():
    from core.collection.minimal_probe import classify_cloud_failure

    result = classify_cloud_failure(
        {
            "result": False,
            "message": "HTTP Status: 404 Error:InvalidAccessKeyId.NotFound Specified access key is not found.",
        }
    )

    assert result.status == AccessProbeStatus.AUTH_FAILED
    assert result.error_code == "authentication_failed"


def test_ipmi_probe_reads_power_and_separates_auth_from_timeout(monkeypatch):
    from plugins.inputs.physcial_server.physcial_server_info import PhyscialServerIPMIInfo

    seen = []

    class FakeCommand:
        def __init__(self, bmc, userid, password, port, privlevel=None, keepalive=True):
            seen.append(privlevel)
            if privlevel is not None and not isinstance(privlevel, int):
                raise AssertionError("pyghmi privlevel must be an integer")
            if keepalive:
                raise AssertionError("IPMI probe must disable pyghmi keepalive")
            self.password = password
            self.port = port

        def get_power(self):
            if self.port == 6231:
                raise Exception(None)
            if self.password != "ok-password":
                raise Exception("Incorrect password provided")
            return {"powerstate": "on"}

    monkeypatch.setattr("pyghmi.ipmi.command.Command", FakeCommand)
    ready = PhyscialServerIPMIInfo(
        {
            "host": "10.0.0.40",
            "username": "admin",
            "password": "ok-password",
            "port": 623,
            "privilege": "administrator",
        }
    )._probe_sync()
    rejected = PhyscialServerIPMIInfo({"host": "10.0.0.40", "username": "admin", "password": "bad-password", "port": 623})._probe_sync()
    silent = PhyscialServerIPMIInfo({"host": "10.0.0.40", "username": "admin", "password": "ok-password", "port": 6231})._probe_sync()

    assert ready.status == AccessProbeStatus.READY
    assert seen[0] == 4
    assert rejected.status == AccessProbeStatus.AUTH_FAILED
    assert rejected.error_code == "authentication_failed"
    assert silent.status == AccessProbeStatus.NO_RESPONSE
    assert silent.error_code == "protocol_probe_no_response"


@pytest.mark.asyncio
async def test_hyperv_probe_maps_winrm_rejected_credentials_to_auth_failed(monkeypatch):
    from plugins.inputs.hyperv_host.hyperv_info import HypervInfo

    async def adhoc(**kwargs):
        assert kwargs["host_credentials"][0]["connection"] == "winrm"
        return {
            "success": False,
            "error": "ansible adhoc failed with exit code 4",
            "result": [
                {
                    "host": "10.0.0.8",
                    "status": "UNREACHABLE",
                    "stderr": "basic: the specified credentials were rejected by the server",
                }
            ],
        }

    monkeypatch.setattr("plugins.inputs.hyperv_host.hyperv_info.ansible_adhoc", adhoc)
    info = HypervInfo.__new__(HypervInfo)
    info.node_id = "node-1"
    info.host = "10.0.0.8"
    info.username = "ops"
    info.password = "bad-password"
    info.port = 5985
    info.params = {"winrm_scheme": "http", "winrm_transport": "basic"}
    info.execute_timeout = 5

    result = await info.probe()

    assert result.status == AccessProbeStatus.AUTH_FAILED
    assert result.error_code == "authentication_failed"
