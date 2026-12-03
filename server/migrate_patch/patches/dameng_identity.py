"""达梦显式主键写入：SET IDENTITY_INSERT 必须用后端 quote_name 的表名。

``cw_cornerstone`` 的 insert 编译器在给自增列显式赋值时，会先插一条
``SET IDENTITY_INSERT "<meta.db_table>" ON``。它用的是模型里的小写表名，而达梦
建表时表名是大写且不做大小写折叠，于是报 ``-2104 Invalid table name``，整条
INSERT 失败。

达梦后端的 ``connection.ops.quote_name()`` 会把表名转成大写，ORM 生成的其它
SQL 都走它。这里把这条 SET 语句也改成同一个来源。

本文件不依赖 Django 配置和其它 migrate_patch 模块，可单独部署到冻结镜像。
"""

import logging

logger = logging.getLogger("app")

_IDENTITY_INSERT_PATCHED = False


def rewrite_identity_insert_table(sql_list, db_table, quote_name):
    """把 SET IDENTITY_INSERT 的表名换成后端 quote_name 的结果。"""
    if not sql_list:
        return sql_list
    statement = str(sql_list[0][0])
    if not statement.lstrip().upper().startswith("SET IDENTITY_INSERT"):
        return sql_list
    quoted = quote_name(db_table)
    rewritten = (f"SET IDENTITY_INSERT {quoted} ON", sql_list[0][1])
    return [rewritten, *list(sql_list[1:])]


def install_dameng_identity_insert_compat(compiler_module=None) -> bool:
    """让达梦 insert 编译器的 SET IDENTITY_INSERT 使用正确大小写的表名。

    只影响达梦后端，其它引擎的 insert 编译器不受影响。
    """
    global _IDENTITY_INSERT_PATCHED
    if _IDENTITY_INSERT_PATCHED:
        return True

    if compiler_module is None:
        try:
            from cw_cornerstone.db.dameng.backend import compiler as compiler_module
        except Exception as error:  # noqa: BLE001 - 缺少达梦后端时跳过，不阻断启动
            logger.warning(
                "event=dameng_identity_insert_compat_skipped failed_stage=import error_type=%s",
                type(error).__name__,
            )
            return False

    original_as_sql = compiler_module.SQLInsertCompiler.as_sql
    if getattr(original_as_sql, "_dameng_identity_insert_compat", False):
        _IDENTITY_INSERT_PATCHED = True
        return True

    def as_sql(self):
        sql_list = original_as_sql(self)
        meta = self.query.get_meta()
        return rewrite_identity_insert_table(sql_list, meta.db_table, self.connection.ops.quote_name)

    as_sql._dameng_identity_insert_compat = True
    compiler_module.SQLInsertCompiler.as_sql = as_sql
    _IDENTITY_INSERT_PATCHED = True
    logger.info("Dameng SET IDENTITY_INSERT patched to use the quoted table name")
    return True
