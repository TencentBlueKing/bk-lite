"""升级平台后，旧版商品在初始化或首个联动请求中仍会加载这些路径。"""

from importlib import import_module

import pytest


@pytest.mark.parametrize(
    ("previous", "owner", "names"),
    [
        ("cmdb.constants.monitor_link", "module_link.monitor_catalog", ("CMDB_MODEL_TO_MONITOR_OBJECT", "CMDB_MONITOR_SYNC_MODEL_IDS", "builtin_model_id")),
        ("cmdb.services.monitored_host", "module_link.monitored_host", ("build_monitored_host_row", "normalize_zombie_whitelist")),
        ("job_mgmt.utils.callback_signer", "rpc.job_callback", ("verify_callback_signature",)),
        ("operation_analysis.nats.auth", "rpc.operation_analysis_auth", ("sign_dashboard_request", "sign_module_data_request")),
        ("workflow.services.nats_contracts", "rpc.workflow", ("build_nats_trigger_subject",)),
    ],
)
def test_previous_product_imports_share_current_contract(previous, owner, names):
    old = import_module(f"apps.{previous}")
    current = import_module(f"apps.{owner}")
    for name in names:
        assert getattr(old, name) is getattr(current, name)
