"""企业版对象没有真实目标时，探测仍要有单元测试。只证明最小读取，不拉完整清单。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from core.collection.contracts import AccessProbeStatus

PARAMS = {
    "host": "10.0.0.8",
    "username": "admin",
    "user": "admin",
    "password": "secret",
    "port": 443,
    "https_port": 443,
    "verify_tls": True,
    "verify_ssl": "true",
    "scheme": "https",
    "base_url": "https://10.0.0.8",
    "engine_url": "https://10.0.0.8",
    "organization": "org",
    "api_version": "38.0",
    "auth_source": "local",
    "tenant_id": "tenant",
    "client_id": "client",
    "client_secret": "secret",
    "subscription_id": "sub",
    "resource_group": "rg",
    "cluster_name": "cluster",
    "resource_uri": "https://management.azure.com",
}


def _forbid_inventory(obj):
    if hasattr(obj, "list_all_resources"):
        obj.list_all_resources = lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("inventory"))


@pytest.mark.asyncio
async def test_emc_symmetrix_probe_reads_unisphere_version_not_inventory(monkeypatch):
    from enterprise.plugins.inputs.emc_symmetrix.emc_symmetrix_info import EmcSymmetrixInfo

    called = []

    def fake_get(url, auth=None, timeout=None, verify=None):
        called.append(url)
        return SimpleNamespace(status_code=200, json=lambda: {"version": "10.0"}, headers={})

    monkeypatch.setattr("requests.get", fake_get)
    info = EmcSymmetrixInfo(PARAMS)
    _forbid_inventory(info)

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["https://10.0.0.8:443/univmax/restapi/version"]


@pytest.mark.asyncio
async def test_ibm_storwize_probe_reads_lssystem_not_root(monkeypatch):
    from enterprise.plugins.inputs.ibm_storwize.ibm_storwize_info import IbmStorwizeInfo

    called = []

    def fake_post(url, headers=None, json=None, timeout=None, verify=None):
        called.append(url)
        if url.endswith("/rest/v1/auth"):
            return SimpleNamespace(status_code=200, json=lambda: {"token": "tok"}, headers={})
        return SimpleNamespace(status_code=200, json=lambda: [{"id": "1"}], headers={})

    monkeypatch.setattr("requests.post", fake_post)
    info = IbmStorwizeInfo({**PARAMS, "port": 7443})
    _forbid_inventory(info)

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == [
        "https://10.0.0.8:7443/rest/v1/auth",
        "https://10.0.0.8:7443/rest/v1/lssystem",
    ]


@pytest.mark.asyncio
async def test_highgo_probe_reuses_postgresql_version_read():
    from enterprise.plugins.inputs.highgo.highgo_info import HighGoInfo

    info = HighGoInfo.__new__(HighGoInfo)
    called = []

    async def connect():
        called.append("connect")

    async def sql(query):
        called.append(query)
        return [{"server_version": "4.5"}]

    async def close():
        called.append("close")

    info._connect = connect
    info._exec_sql = sql
    info.close = close
    info.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["connect", "SHOW server_version", "close"]


@pytest.mark.asyncio
async def test_highgo_collect_awaits_postgresql_inventory(monkeypatch):
    from enterprise.plugins.inputs.highgo.highgo_info import HighGoInfo
    from plugins.inputs.postgresql.postgresql_info import PostgresqlInfo

    async def fake_pg_collect(self):
        return {
            "success": True,
            "result": {"postgresql": [{"inst_name": "10.0.0.32-pg-5866", "ip_addr": "10.0.0.32", "port": 5866}]},
        }

    monkeypatch.setattr(PostgresqlInfo, "list_all_resources", fake_pg_collect)
    info = HighGoInfo({"host": "10.0.0.32", "port": 5866, "user": "highgo", "password": "secret"})

    data = await info.list_all_resources()

    assert data["result"]["highgo"][0]["inst_name"] == "10.0.0.32-highgo-5866"
    assert "postgresql" not in data["result"]


@pytest.mark.asyncio
async def test_kingbase_probe_reuses_postgresql_version_read():
    from plugins.inputs.kingbase.kingbase_info import KingbaseInfo

    info = KingbaseInfo.__new__(KingbaseInfo)
    called = []

    async def connect():
        called.append("connect")

    async def sql(query):
        called.append(query)
        return [{"server_version": "12.1"}]

    async def close():
        called.append("close")

    info._connect = connect
    info._exec_sql = sql
    info.close = close
    info.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["connect", "SHOW server_version", "close"]


@pytest.mark.asyncio
async def test_macrosan_probe_uses_snmp_get_not_inventory(monkeypatch):
    from enterprise.plugins.inputs.macrosan.macrosan_info import MacrosanInfo

    called = []

    class FakeOid:
        def prettyPrint(self):
            return "1.3.6.1.2.1.1.5.0"

    class FakeVal:
        def prettyPrint(self):
            return "macrosan-a"

    async def fake_get_cmd(*_args, **_kwargs):
        called.append("get")
        return (None, 0, 0, [(FakeOid(), FakeVal())])

    class FakeEngine:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

    monkeypatch.setattr("plugins.inputs.network.snmp_facts.getCmd", fake_get_cmd)
    monkeypatch.setattr("plugins.inputs.network.snmp_facts.shared_snmp_engine", lambda *_args, **_kwargs: FakeEngine())
    info = MacrosanInfo({"host": "10.0.0.9", "version": "v2", "community": "public", "snmp_port": 161, "timeout": 1, "retries": 0})
    info.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["get"]


@pytest.mark.asyncio
async def test_winrm_enterprise_probe_uses_generic_winrm(monkeypatch):
    from enterprise.plugins.inputs.exchange.exchange_info import ExchangeInfo

    called = []

    async def fake_probe(params):
        called.append((params.get("host"), params.get("winrm_scheme"), params.get("port")))
        from core.collection.contracts import AccessProbeResult

        return AccessProbeResult(status=AccessProbeStatus.READY)

    monkeypatch.setattr("plugins.winrm_probe.probe_winrm", fake_probe)
    info = ExchangeInfo.__new__(ExchangeInfo)
    info.params = {**PARAMS, "port": 5985}
    _forbid_inventory(info)

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == [("10.0.0.8", "http", 5985)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "module_name,class_name,patch_target",
    [
        ("enterprise.plugins.inputs.ibm_ds.ibm_ds_info", "IbmDsInfo", "requests.get"),
        ("enterprise.plugins.inputs.xsky.xsky_info", "XskyInfo", "requests.get"),
        ("enterprise.plugins.inputs.zstack.zstack_info", "ZstackInfo", "requests.get"),
    ],
)
async def test_http_root_enterprise_probe_does_not_collect(monkeypatch, module_name, class_name, patch_target):
    module = __import__(module_name, fromlist=[class_name])
    cls = getattr(module, class_name)
    called = []

    def fake_get(url, auth=None, timeout=None, verify=None):
        called.append((url, verify))
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr(patch_target, fake_get)
    info = cls(PARAMS)
    _forbid_inventory(info)

    result = await info.probe()

    assert result.status == AccessProbeStatus.NOT_SUPPORTED
    assert called and called[0][0].startswith("https://10.0.0.8")
    assert called[0][1] is True


@pytest.mark.asyncio
async def test_azure_probe_reads_token_not_inventory():
    from enterprise.plugins.inputs.azure.azure_info import AzureManager

    called = []
    manager = AzureManager({"username": "client", "password": "secret", "subscription_id": "sub"})
    manager.get_access_token = lambda: called.append("token") or "token"
    manager.list_all_resources = lambda: (_ for _ in ()).throw(AssertionError("inventory"))

    result = await manager.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["token"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "module_name,class_name,login_attr",
    [
        ("enterprise.plugins.inputs.fusioncompute.fusioncompute_info", "FusionComputeManager", "login"),
        ("enterprise.plugins.inputs.openstack.openstack_info", "OpenStackManager", "login"),
        ("enterprise.plugins.inputs.inspurincloudrail.inspurincloudrail_info", "InspurInCloudRailManager", "login"),
        ("enterprise.plugins.inputs.smartx.smartx_info", "SmartXManager", "_ensure_auth"),
    ],
)
async def test_login_enterprise_probe_does_not_collect(module_name, class_name, login_attr):
    module = __import__(module_name, fromlist=[class_name])
    cls = getattr(module, class_name)
    called = []
    manager = cls(PARAMS)
    setattr(manager, login_attr, lambda: called.append(login_attr) or "token")
    _forbid_inventory(manager)

    result = await manager.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == [login_attr]


@pytest.mark.asyncio
async def test_nutanix_probe_reads_cluster_not_inventory():
    from enterprise.plugins.inputs.nutanixhci.nutanixhci_info import NutanixhciManager

    called = []
    manager = NutanixhciManager(PARAMS)
    manager._get = lambda path: called.append(path) or {"entities": []}
    _forbid_inventory(manager)

    result = await manager.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["/PrismGateway/services/rest/v2.0/cluster"]


@pytest.mark.asyncio
async def test_powerstore_probe_reads_cluster_not_inventory(monkeypatch):
    from enterprise.plugins.inputs.dell_powerstore.dell_powerstore_info import PowerStoreManager

    called = []

    class FakeResponse:
        status_code = 200
        headers = {}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def get(self, url, headers=None, auth=None):
            called.append(url)
            if any(token in url for token in ("/volume", "/hardware", "/appliance")):
                raise AssertionError("inventory must not be fetched during probe")
            return FakeResponse()

        async def aclose(self):
            called.append("close")

    monkeypatch.setattr("httpx.AsyncClient", FakeClient)
    manager = PowerStoreManager(PARAMS)
    _forbid_inventory(manager)

    result = await manager.probe()

    assert result.status == AccessProbeStatus.READY
    assert called[0].endswith("/api/rest/cluster")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "module_name,class_name",
    [
        ("enterprise.plugins.inputs.pure_array.pure_array_info", "PureArrayManager"),
        ("enterprise.plugins.inputs.hp_3par.hp_3par_info", "Hp3parManager"),
        ("enterprise.plugins.inputs.hds_vsp.hds_vsp_info", "HdsVspManager"),
    ],
)
async def test_storage_session_probe_logs_in_without_inventory(monkeypatch, module_name, class_name):
    module = __import__(module_name, fromlist=[class_name])
    cls = getattr(module, class_name)
    called = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def aclose(self):
            called.append("close")

    monkeypatch.setattr("httpx.AsyncClient", FakeClient)
    manager = cls(PARAMS)

    async def login(*args, **kwargs):
        called.append("login")

    async def logout(*args, **kwargs):
        called.append("logout")

    async def fetch_list(*args, **kwargs):
        called.append("storages")
        return [{"storageDeviceId": "dev-1"}]

    manager._login = login
    manager._logout = logout
    if hasattr(manager, "_fetch_list"):
        manager._fetch_list = fetch_list
        manager._pick_storage = lambda storages: storages[0]
    _forbid_inventory(manager)

    result = await manager.probe()

    assert result.status == AccessProbeStatus.READY
    assert "login" in called
    assert "inventory" not in called


@pytest.mark.asyncio
async def test_sangfor_hci_probe_logs_in_without_inventory():
    from enterprise.plugins.inputs.sangforhci.sangforhci_info import SangforHCIManager

    called = []
    manager = SangforHCIManager(PARAMS)

    async def ensure_auth():
        called.append("auth")

    async def close():
        called.append("close")

    manager._ensure_auth = ensure_auth
    manager._client = SimpleNamespace(aclose=close)
    _forbid_inventory(manager)

    result = await manager.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["auth", "close"]


@pytest.mark.asyncio
async def test_sangfor_scp_probe_logs_in_without_inventory():
    from enterprise.plugins.inputs.sangforscp.sangforscp_info import SangforSCPManager

    called = []
    manager = SangforSCPManager(PARAMS)

    async def prepare():
        called.append("prepare")

    class FakeClient:
        async def __aenter__(self):
            called.append("client")
            return self

        async def __aexit__(self, *_args):
            return False

    async def login(client):
        called.append("login")

    manager._prepare_outbound_target = prepare
    manager._client = lambda: FakeClient()
    manager.login = login
    _forbid_inventory(manager)

    result = await manager.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["prepare", "client", "login"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "module_name,class_name,client_path,client_name",
    [
        ("enterprise.plugins.inputs.ariaops.ariaops_info", "AriaopsInfo", "enterprise.cmp_plugins.ariaops.client", "AriaopsClient"),
        ("enterprise.plugins.inputs.ovirt.ovirt_info", "OvirtInfo", "enterprise.cmp_plugins.ovirt.client", "OvirtEngineClient"),
        ("enterprise.plugins.inputs.vcd.vcd_info", "VcdInfo", "enterprise.cmp_plugins.vcd.client", "VcdClient"),
        ("enterprise.plugins.inputs.azurelocal.azurelocal_info", "AzurelocalInfo", "enterprise.cmp_plugins.azurelocal.client", "AzurelocalClient"),
    ],
)
async def test_client_token_enterprise_probe_does_not_collect(monkeypatch, module_name, class_name, client_path, client_name):
    module = __import__(module_name, fromlist=[class_name])
    cls = getattr(module, class_name)
    called = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def fetch_token(self):
            called.append("token")

        def collect(self, *args, **kwargs):
            raise AssertionError("inventory")

        def list_vms(self):
            raise AssertionError("inventory")

    monkeypatch.setattr(f"{client_path}.{client_name}", FakeClient)
    info = cls(PARAMS)
    _forbid_inventory(info)

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["token"]


@pytest.mark.asyncio
async def test_azurelocal_cmdb_probe_fetches_token_not_inventory():
    from enterprise.plugins.inputs.azurelocal_cmdb.azurelocal_cmdb_info import AzurelocalCmdbInfo

    called = []

    class FakeClient:
        def fetch_token(self):
            called.append("token")

    info = AzurelocalCmdbInfo(PARAMS, client_factory=lambda **kwargs: FakeClient())
    _forbid_inventory(info)

    result = await info.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["token"]


@pytest.mark.asyncio
async def test_winsphere_and_h3c_probe_login_not_inventory():
    from enterprise.plugins.inputs.h3c_cas.h3c_cas_info import H3cCasInfo
    from enterprise.plugins.inputs.winsphere.winsphere_info import WinSphereInfo

    called = []
    winsphere = WinSphereInfo(PARAMS)
    winsphere.client.login = lambda: called.append("winsphere")
    _forbid_inventory(winsphere)
    h3c = H3cCasInfo(PARAMS)
    h3c.client.login = lambda: called.append("h3c")
    _forbid_inventory(h3c)

    winsphere_result = await winsphere.probe()
    h3c_result = await h3c.probe()

    assert winsphere_result.status == AccessProbeStatus.READY
    assert h3c_result.status == AccessProbeStatus.READY
    assert called == ["winsphere", "h3c"]


@pytest.mark.asyncio
async def test_manageone_probe_fetches_token_not_inventory():
    from enterprise.plugins.inputs.manageone.manageone_info import ManageOneManager

    called = []
    manager = ManageOneManager(PARAMS)

    class Driver:
        def fetch_token(self):
            called.append("token")

    manager._driver = lambda: Driver()
    manager.get_platform = lambda: (_ for _ in ()).throw(AssertionError("inventory"))
    _forbid_inventory(manager)

    result = await manager.probe()

    assert result.status == AccessProbeStatus.READY
    assert called == ["token"]
