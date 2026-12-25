"""Built-in tool packages expose one unambiguous ordered discovery list."""

from importlib import import_module

import pytest


PACKAGES = (
    "alerts",
    "cmdb",
    "elasticsearch",
    "fetch",
    "job_mgmt",
    "kubernetes",
    "log",
    "monitor",
    "mssql",
    "mysql",
    "oracle",
    "postgres",
    "redis",
    "ssh",
)


@pytest.mark.parametrize("package_name", PACKAGES)
def test_exported_tool_names_are_unique_and_resolve(package_name):
    package = import_module(f"apps.opspilot.metis.llm.tools.{package_name}")
    names = [name for name in package.__all__ if name != "CONSTRUCTOR_PARAMS"]

    assert len(names) == len(set(names))
    assert len(names) == len({id(getattr(package, name)) for name in names})


@pytest.mark.parametrize("package_name", ("alerts", "cmdb", "job_mgmt", "log"))
def test_database_cleanup_wraps_exported_tools_once(package_name):
    package = import_module(f"apps.opspilot.metis.llm.tools.{package_name}")
    for name in package.__all__:
        if name == "CONSTRUCTOR_PARAMS":
            continue
        tool = getattr(package, name)
        assert tool.func._db_cleanup_wrapped is True
        assert not getattr(tool.func.__wrapped__, "_db_cleanup_wrapped", False)
