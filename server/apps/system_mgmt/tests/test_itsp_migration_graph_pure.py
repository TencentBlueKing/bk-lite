import pytest
from django.apps import apps
from django.db.migrations.loader import MigrationLoader


@pytest.mark.parametrize("enabled", [False, True])
def test_migrations_load_with_or_without_optional_service_portal(enabled):
    if enabled and not apps.is_installed("apps.itsm"):
        pytest.skip("需要启用内置服务台")
    available = [config.name for config in apps.get_app_configs() if enabled or config.name != "apps.itsm"]
    apps.set_available_apps(available)
    try:
        loader = MigrationLoader(None)
        assert not loader.detect_conflicts()
        (console_leaf,) = loader.graph.leaf_nodes("console_mgmt")
        console_plan = loader.graph.forwards_plan(console_leaf)
        assert ("console_mgmt", "0006_user_preference") in console_plan
        assert ("console_mgmt", "0006_sla_notices") in console_plan
        history = ("system_mgmt", "0062_itsp_identity")
        assert history in loader.graph.nodes
        assert all(label != "itsm" for label, _ in loader.graph.forwards_plan(history))
        if enabled:
            (portal_leaf,) = loader.graph.leaf_nodes("itsm")
            assert history in loader.graph.forwards_plan(portal_leaf)
    finally:
        apps.unset_available_apps()
