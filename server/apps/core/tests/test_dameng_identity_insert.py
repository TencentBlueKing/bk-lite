"""达梦 SET IDENTITY_INSERT 必须使用后端 quote_name 的表名。

cw_cornerstone 的 insert 编译器硬编码小写 meta.db_table，达梦表名是大写且不折叠
大小写，于是报 -2104 Invalid table name，整条 INSERT 失败（默认云区域建不出来）。
"""

from types import SimpleNamespace

import pytest

from migrate_patch.patches import dameng_identity

pytestmark = pytest.mark.unit


class _FakeCompiler:
    def __init__(self, sql_list):
        self._sql_list = sql_list

    def as_sql(self):
        return self._sql_list


def _fake_module(sql_list):
    module = SimpleNamespace()
    module.SQLInsertCompiler = type("SQLInsertCompiler", (), {"as_sql": lambda self: sql_list})
    return module


def test_rewrite_identity_insert_uses_quoted_table_name():
    sql_list = [('SET IDENTITY_INSERT "node_mgmt_cloudregion" ON', ()), ("INSERT ...", ("x",))]

    rewritten = dameng_identity.rewrite_identity_insert_table(
        sql_list,
        "node_mgmt_cloudregion",
        lambda name: f'"{name.upper()}"',
    )

    assert rewritten[0][0] == 'SET IDENTITY_INSERT "NODE_MGMT_CLOUDREGION" ON'
    assert rewritten[1][0] == "INSERT ..."


def test_rewrite_identity_insert_keeps_other_statements():
    sql_list = [("INSERT ...", ("x",))]

    rewritten = dameng_identity.rewrite_identity_insert_table(sql_list, "node_mgmt_cloudregion", str.upper)

    assert rewritten == sql_list


def test_rewrite_identity_insert_ignores_empty_sql_list():
    assert dameng_identity.rewrite_identity_insert_table([], "t", str.upper) == []


def test_install_patches_insert_compiler_and_rewrites_table_name(monkeypatch):
    def original_as_sql(self):
        return [('SET IDENTITY_INSERT "node_mgmt_cloudregion" ON', ()), ("INSERT ...", ())]

    module = _fake_module(None)
    module.SQLInsertCompiler.as_sql = original_as_sql
    monkeypatch.setattr(dameng_identity, "_IDENTITY_INSERT_PATCHED", False)

    assert dameng_identity.install_dameng_identity_insert_compat(module) is True

    compiler = SimpleNamespace(
        query=SimpleNamespace(get_meta=lambda: SimpleNamespace(db_table="node_mgmt_cloudregion")),
        connection=SimpleNamespace(ops=SimpleNamespace(quote_name=lambda name: f'"{name.upper()}"')),
    )
    sql_list = module.SQLInsertCompiler.as_sql(compiler)

    assert sql_list[0][0] == 'SET IDENTITY_INSERT "NODE_MGMT_CLOUDREGION" ON'
    assert dameng_identity.install_dameng_identity_insert_compat(module) is True


def test_install_is_skipped_without_dameng_backend(monkeypatch):
    monkeypatch.setattr(dameng_identity, "_IDENTITY_INSERT_PATCHED", False)

    import builtins

    original_import = builtins.__import__

    def _import(name, *args, **kwargs):
        if name.startswith("cw_cornerstone.db.dameng"):
            raise ImportError("no dameng backend")
        return original_import(name, *args, **kwargs)

    with monkeypatch.context() as scoped:
        scoped.setattr("builtins.__import__", _import)
        assert dameng_identity.install_dameng_identity_insert_compat() is False
