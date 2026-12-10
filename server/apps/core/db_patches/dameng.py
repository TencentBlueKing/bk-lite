"""
达梦数据库（DamengDB）兼容性补丁集合。

补丁分为两类：
1. 早期补丁 (apply_early_patches): 必须在 Django 开始使用缓存前应用
   - 在 config/components/database.py 中调用
   - 包括 DatabaseCache 写入禁用、CursorWrapper 错误日志抑制
   - **重要**: 包括 cursor.execute 串行化锁，解决 ASGI 并发死锁问题
2. 常规补丁 (patch): 在 CoreConfig.ready() 中应用
   - 包括 JSONField 反序列化、bulk_create/bulk_update 兼容性、JSON 查询兼容性
3. ASGI 补丁: 直接在 asgi.py 中应用
   - 修复 ASGI 模式下 sync_to_async(thread_sensitive=True) 导致的线程阻塞问题
   - 必须在 Django application 初始化之前应用

并发死锁问题分析：
- 达梦驱动 (dmPython) 在多线程并发访问时可能产生死锁
- Django ASGI 模式下，每个请求的 ORM 操作被 sync_to_async 包装后在线程池执行
- 当多个线程同时执行 cursor.execute 时，驱动内部的锁可能导致相互等待
- 解决方案：使用全局锁串行化所有 cursor.execute 操作
"""

import json
import threading
import time

from django.db import IntegrityError
from django.db.models import Q, QuerySet
from django.db.models.fields.json import JSONField

from apps.core.logger import logger

# 标记早期补丁是否已应用，避免重复
_early_patches_applied = False

# ============================================================
# 达梦数据库全局锁 - 解决 ASGI 并发死锁问题
# ============================================================
# 由于达梦驱动可能不是完全线程安全的，使用全局锁确保
# 同一时间只有一个线程在执行数据库操作
_dameng_global_lock = threading.RLock()

# 锁等待超时时间（秒），超过此时间记录警告
_LOCK_WAIT_WARNING_THRESHOLD = 5.0


def _sanitize_unicode_for_gbk(value):
    """
    将字符串中无法用 GBK 编码的 Unicode 字符转换为可兼容的形式。

    达梦数据库驱动可能使用 GBK 编码，某些 Unicode 字符（如 ⚠ U+26A0）
    无法用 GBK 编码，会导致 UnicodeEncodeError。

    处理策略：
    - 尝试用 GBK 编码字符串
    - 如果失败，将无法编码的字符替换为 '?' 或 Unicode 转义序列
    - 使用 'replace' 错误处理，将无法编码的字符替换为 '?'

    Args:
        value: 要处理的值（可以是字符串、列表、元组或其他类型）

    Returns:
        处理后的值，字符串中的不兼容字符被替换
    """
    if value is None:
        return value

    if isinstance(value, str):
        try:
            # 尝试用 GBK 编码，如果成功说明没有问题
            value.encode("gbk")
            return value
        except UnicodeEncodeError:
            # 有无法编码的字符，使用 replace 策略
            # 将无法用 GBK 编码的字符替换为 '?'
            return value.encode("gbk", errors="replace").decode("gbk")

    if isinstance(value, (list, tuple)):
        # 递归处理列表或元组中的每个元素
        sanitized = [_sanitize_unicode_for_gbk(item) for item in value]
        return type(value)(sanitized)

    # 其他类型直接返回
    return value


def apply_early_patches():
    """
    应用必须在 Django 启动早期执行的补丁。

    这些补丁需要在 Django 开始使用缓存之前应用，
    因此在 config/components/database.py 中调用。

    重要补丁：
    1. _patch_cursor_execute_with_lock: 串行化 cursor.execute，解决 ASGI 并发死锁
    2. _patch_database_cache_set: 禁用 DatabaseCache 写入
    3. _patch_cursor_wrapper_suppress_cache_error: 抑制缓存错误日志
    4. _patch_select_for_update_with_limit: 仅 migrate / batch_init 进程去掉 LIMIT + FOR UPDATE
    """
    global _early_patches_applied
    if _early_patches_applied:
        return
    _early_patches_applied = True

    # 1. 最重要的补丁：串行化 cursor.execute，解决 ASGI 并发死锁
    _patch_cursor_execute_with_lock()

    # 2. 禁用 DatabaseCache 写入
    _patch_database_cache_set()

    # 3. 抑制缓存错误日志
    _patch_cursor_wrapper_suppress_cache_error()

    # 4. 常驻进程按主键重写带 LIMIT 的 select_for_update。编译器去掉 FOR UPDATE 只在
    #    migrate / batch_init，避免 .first() 把行锁静默拿掉。
    _patch_select_for_update_with_limit()
    _patch_select_for_update_window()

    # 5. 显式主键写入时 SET IDENTITY_INSERT 的表名要用后端 quote_name（大写）。
    _patch_dameng_identity_insert()

    logger.info("DamengDB early patches applied (cursor lock, DatabaseCache, CursorWrapper)")


def _patch_cursor_execute_with_lock():
    """
    串行化达梦数据库的 cursor.execute 操作，解决 ASGI 并发死锁问题。

    问题分析：
    1. 达梦驱动 (dmPython) 在多线程并发执行 SQL 时可能产生死锁
    2. Django ASGI 模式下，ORM 操作被 sync_to_async 包装，在线程池中执行
    3. 当多个线程同时调用 cursor.execute 时，驱动内部可能相互等待
    4. 表现为：第一个请求正常，后续请求全部卡死

    解决方案：
    使用全局 RLock 包装所有 cursor.execute 调用，确保同一时间只有一个线程
    在执行数据库操作。虽然会降低并发性能，但能保证系统稳定运行。

    性能影响：
    - 所有数据库操作变为串行执行
    - 单个请求的性能不受影响
    - 并发请求需要排队等待
    - 对于 IO 密集型应用（如 API 服务），影响相对较小
    """
    try:
        import dmPython
        from cw_cornerstone.db.dameng.backend.wrapper import CursorWrapper
    except ImportError:
        logger.warning("[DAMENG_LOCK] cw_cornerstone dameng wrapper not found, cursor lock patch skipped")
        return

    # 保存原始的父类 execute 方法引用
    from dmDjango.base import CursorWrapper as BaseCursorWrapper

    base_execute = BaseCursorWrapper.execute

    # 保存原始的 replace_sql_params 静态方法。
    # 该方法仅存在于部分 cw_cornerstone 版本，缺失时降级：-70005 不再走参数内联重试，
    # 直接抛出原异常，避免 settings 加载期因 AttributeError 中断启动。
    replace_sql_params = getattr(CursorWrapper, "replace_sql_params", None)
    if replace_sql_params is None:
        logger.warning("[DAMENG_LOCK] CursorWrapper.replace_sql_params not available, -70005 inline-param retry disabled")

    def locked_execute(self, sql, params=None):
        """
        带全局锁的 execute 方法。

        确保同一时间只有一个线程在执行数据库操作，
        避免达梦驱动的并发死锁问题。

        额外处理：
        - 对参数进行 Unicode 字符净化，避免 GBK 编码错误
        """
        start_time = time.time()
        lock_acquired = False
        current_thread = threading.current_thread()
        sql_preview = (sql[:80] + "...") if sql and len(sql) > 80 else sql

        # 预处理参数：将无法用 GBK 编码的 Unicode 字符进行替换
        # 这解决了达梦驱动使用 GBK 编码时的 UnicodeEncodeError 问题
        sanitized_params = _sanitize_unicode_for_gbk(params) if params else params

        logger.debug(
            "[DAMENG_LOCK] Thread=%s(%s) WAITING for lock, sql=%s",
            current_thread.name,
            current_thread.ident,
            sql_preview,
        )

        try:
            lock_acquired = _dameng_global_lock.acquire(blocking=True, timeout=60.0)

            if not lock_acquired:
                logger.error(
                    "[DAMENG_LOCK] Thread=%s(%s) TIMEOUT after 60s, sql=%s",
                    current_thread.name,
                    current_thread.ident,
                    sql_preview,
                )
                raise TimeoutError("Failed to acquire database lock within 60 seconds")

            wait_time = time.time() - start_time
            logger.debug(
                "[DAMENG_LOCK] Thread=%s(%s) ACQUIRED lock after %.3fs, sql=%s",
                current_thread.name,
                current_thread.ident,
                wait_time,
                sql_preview,
            )
            if wait_time > _LOCK_WAIT_WARNING_THRESHOLD:
                logger.warning("[DAMENG_LOCK] Lock wait time %.2fs exceeded threshold", wait_time)

            try:
                exec_start = time.time()
                result = base_execute(self, sql, sanitized_params)
                exec_time = time.time() - exec_start
                logger.debug(
                    "[DAMENG_LOCK] Thread=%s(%s) EXECUTED in %.3fs, sql=%s",
                    current_thread.name,
                    current_thread.ident,
                    exec_time,
                    sql_preview,
                )
                return result

            except dmPython.DatabaseError as e:
                error_code = getattr(e.args[0], "code", None) if e.args else None

                # 处理 -70005 错误（text 字段过长问题，保留原逻辑）
                if sanitized_params and error_code == -70005 and replace_sql_params is not None:
                    new_sql = replace_sql_params(sql)
                    whole_sql = new_sql % tuple(sanitized_params)
                    try:
                        return base_execute(self, whole_sql)
                    except dmPython.DatabaseError as e2:
                        logger.error("dameng execution whole_sql %s error: %s", sql, e2)
                        raise

                # 检查是否是 DJANGO_CACHE 表的唯一约束冲突
                is_cache_table = sql and "DJANGO_CACHE" in sql.upper()
                is_unique_violation = error_code == -6602

                if not (is_cache_table and is_unique_violation):
                    logger.error("dameng execution sql %s error: %s", sql, e)
                raise

        finally:
            if lock_acquired:
                _dameng_global_lock.release()
                logger.debug(
                    "[DAMENG_LOCK] Thread=%s(%s) RELEASED lock, sql=%s",
                    current_thread.name,
                    current_thread.ident,
                    sql_preview,
                )

    CursorWrapper.execute = locked_execute
    logger.info("[DAMENG_LOCK] cursor.execute patched with global lock for ASGI concurrency safety")


def _patch_select_for_update_with_limit():
    """Install the LIMIT + FOR UPDATE workaround for migrate and batch_init only."""
    from apps.core.utils.queryset_lock import install_select_for_update_limit_compat_for_schema_init

    if install_select_for_update_limit_compat_for_schema_init():
        logger.info("SQLCompiler.as_sql patched to skip FOR UPDATE when combined with LIMIT during schema init")


def _patch_select_for_update_window():
    """Page select_for_update() by primary key on every Dameng process."""
    from apps.core.utils.queryset_lock import install_select_for_update_window_compat

    install_select_for_update_window_compat()


def _patch_dameng_identity_insert():
    """Use the backend quoted table name for SET IDENTITY_INSERT.

    The frozen insert compiler hardcodes the lowercase ``meta.db_table``. Dameng
    folds no case for object names, so the statement fails with -2104 and the
    whole INSERT is lost.
    """
    from apps.core.utils.queryset_lock import install_dameng_identity_insert_compat

    install_dameng_identity_insert_compat()


def patch():
    """
    应用常规的达梦数据库补丁。

    这些补丁在 CoreConfig.ready() 中调用，
    用于修复 ORM 层面的兼容性问题。
    """
    # 确保早期补丁已应用（以防 database.py 中的调用失败）
    apply_early_patches()

    # 修复 JSONField 双重编码问题（最关键的补丁）
    _patch_adapt_json_value()  # 必须最先应用，修复 adapt_json_value 的双重编码
    _patch_jsonfield_get_prep_value()  # 确保 get_prep_value 也正确处理
    _patch_jsonfield_from_db_value()
    _patch_jsonfield_for_bulk_update()
    _patch_bulk_create_ignore_conflicts()
    _patch_jsonfield_contains_lookup()
    from migrate_patch.patches.compat_ops import install_idempotent_schema_editor

    install_idempotent_schema_editor()
    logger.info("DamengDB ORM patches applied (JSONField, bulk_create, JSON contains)")


def _patch_adapt_json_value():
    """
    修复 Django 默认 adapt_json_value 导致的 JSONField 双重编码问题。

    问题根源：
    Django JSONField.get_db_prep_value 的调用链是：
    1. get_db_prep_value(value, prepared=False)
    2.   -> get_prep_value(value) 返回 JSON 字符串，如 '[1]'
    3.   -> connection.ops.adapt_json_value('[1]', encoder)
    4.   -> json.dumps('[1]') 返回 '"[1]"' <- 双重编码！

    Django 的默认 adapt_json_value 实现是：
        def adapt_json_value(self, value, encoder):
            return json.dumps(value, cls=encoder)

    这个实现假设传入的 value 是原始 Python 对象，但实际上 get_prep_value
    已经返回了 JSON 字符串，导致字符串被再次序列化。

    修复策略：
    覆盖达梦 DatabaseOperations 的 adapt_json_value 方法，
    如果传入的值已经是字符串，直接返回，不再进行 json.dumps。
    """
    try:
        from cw_cornerstone.db.dameng.backend.operations import DatabaseOperations
    except ImportError:
        logger.warning("cw_cornerstone.db.dameng.backend.operations not found, adapt_json_value patch skipped")
        return

    def patched_adapt_json_value(self, value, encoder):
        """
        达梦数据库的 adapt_json_value 补丁。

        如果值已经是字符串（由 get_prep_value 序列化），直接返回。
        否则执行标准的 JSON 序列化。
        """
        if value is None:
            return value

        # 如果已经是字符串，说明 get_prep_value 已经序列化过了，直接返回
        if isinstance(value, str):
            return value

        # 对于原始 Python 对象，执行 JSON 序列化
        return json.dumps(value, cls=encoder, ensure_ascii=False)

    DatabaseOperations.adapt_json_value = patched_adapt_json_value
    logger.debug("DatabaseOperations.adapt_json_value patched to prevent double JSON encoding")


def _patch_jsonfield_get_prep_value():
    """
    修复 cw-cornerstone 达梦后端对 JSONField.get_prep_value 的双重编码问题。

    问题：
    cw-cornerstone 的 patch 会对所有非字符串值执行 json.dumps(value)，
    但 Django 的 JSONField.get_prep_value 本身已经会对值进行 JSON 序列化。
    这导致数据被双重编码：
    - Python [1] -> Django get_prep_value -> "[1]" -> cw-cornerstone json.dumps -> '"[1]"'
    - 最终数据库存储的是 "[1]" 而不是 [1]

    修复策略：
    覆盖 get_prep_value，如果值已经是字符串（说明已经被序列化过），则直接返回。
    只对 dict/list 等原生 Python 对象执行一次 json.dumps。
    """

    def patched_get_prep_value(self, value):
        if value is None:
            return value

        # 如果已经是字符串，说明可能已经被序列化过，直接返回
        # 这样可以防止 cw-cornerstone 再次 json.dumps
        if isinstance(value, str):
            return value

        # 对于 dict/list 等，执行标准的 JSON 序列化
        return json.dumps(value, cls=self.encoder, ensure_ascii=False)

    JSONField.get_prep_value = patched_get_prep_value
    logger.debug("JSONField.get_prep_value patched to prevent double JSON encoding")


def _patch_jsonfield_from_db_value():
    """
    修复达梦数据库 JSONField 读取时不自动反序列化的问题。

    问题：
    达梦数据库将 JSONField 存储为 TEXT/NCLOB 类型，读取时返回的是字符串而非 Python 对象。
    cw-cornerstone 只 patch 了 get_prep_value（写入时序列化），
    但没有 patch from_db_value（读取时反序列化）。

    额外问题：
    由于历史数据可能被双重 JSON 编码（json.dumps 执行了两次），
    导致数据库中存储的是类似 '"[...]"' 的字符串，
    第一次 json.loads 后得到的仍然是字符串而非 list/dict。

    修复策略：
    patch JSONField.from_db_value，递归反序列化直到得到真正的 Python dict/list 对象，
    同时设置最大递归深度防止无限循环。
    """
    original_from_db_value = JSONField.from_db_value

    def patched_from_db_value(self, value, expression, connection):
        if value is None:
            return value

        # 如果已经是 dict 或 list，直接返回（某些情况下可能已经被反序列化）
        if isinstance(value, (dict, list)):
            return value

        # 如果是字符串，尝试 JSON 反序列化
        if isinstance(value, str):
            if value == "":
                # 空字符串返回对应的默认值（根据字段定义）
                return None

            # 递归解码，处理双重 JSON 编码的历史数据
            # 最大递归深度为 3，防止无限循环
            max_depth = 3
            current_value = value
            for _ in range(max_depth):
                try:
                    decoded = json.loads(current_value, cls=self.decoder)
                    # 如果解码后是 dict 或 list，返回结果
                    if isinstance(decoded, (dict, list)):
                        return decoded
                    # 如果解码后仍然是字符串，继续尝试解码（处理双重编码）
                    if isinstance(decoded, str):
                        current_value = decoded
                        continue
                    # 其他类型（int, float, bool, None）直接返回
                    return decoded
                except (json.JSONDecodeError, TypeError):
                    # 解析失败，返回当前值
                    return current_value

            # 超过最大递归深度，返回当前值
            return current_value

        # 其他情况调用原始方法
        return original_from_db_value(self, value, expression, connection)

    JSONField.from_db_value = patched_from_db_value
    logger.debug("JSONField.from_db_value patched for DamengDB TEXT deserialization")


def _patch_jsonfield_for_bulk_update():
    """
    修复 cw-cornerstone 达梦后端对 JSONField.get_prep_value 的 patch 缺陷。

    问题链：
    1. Django bulk_update 生成 Case(When(pk=x, then=Value([...]))) 表达式
    2. JSONField.get_db_prep_value 调用 get_prep_value(value)，此时 value 是 Case 表达式
    3. cw-cornerstone patch 后的 get_prep_value 对所有非字符串值做 json.dumps(value)
    4. json.dumps(Case(...)) → TypeError: Object of type Case is not JSON serializable

    修复策略：
    patch get_db_prep_value（cw-cornerstone 未触及此方法），
    在调用 get_prep_value 之前拦截 Expression 对象（Case/When 等有 resolve_expression
    的对象），直接返回，交由后续的 SQL 编译流程处理。
    """
    original_get_db_prep_value = JSONField.get_db_prep_value

    def patched_get_db_prep_value(self, value, connection, prepared=False):
        # 拦截 Expression 对象，避免进入 get_prep_value 被 json.dumps 序列化
        if hasattr(value, "resolve_expression"):
            return value
        return original_get_db_prep_value(self, value, connection, prepared)

    JSONField.get_db_prep_value = patched_get_db_prep_value
    logger.debug("JSONField.get_db_prep_value patched for DamengDB bulk_update compatibility")


def _iter_bulk_create_batches(objs, batch_size):
    if not batch_size:
        yield objs
        return

    for start in range(0, len(objs), batch_size):
        yield objs[start : start + batch_size]


def _get_bulk_create_conflict_field_sets(model):
    opts = model._meta
    field_sets = []

    if opts.pk:
        field_sets.append((opts.pk.attname,))

    for field in opts.concrete_fields:
        if getattr(field, "unique", False):
            field_sets.append((field.attname,))

    for unique_together in opts.unique_together:
        field_sets.append(tuple(opts.get_field(field_name).attname for field_name in unique_together))

    for constraint in opts.constraints:
        if (
            constraint.__class__.__name__ == "UniqueConstraint"
            and getattr(constraint, "fields", None)
            and getattr(constraint, "condition", None) is None
            and not getattr(constraint, "expressions", None)
        ):
            field_sets.append(tuple(opts.get_field(field_name).attname for field_name in constraint.fields))

    return tuple(dict.fromkeys(field_sets))


def _get_obj_conflict_key(obj, field_names):
    values = []
    for field_name in field_names:
        value = getattr(obj, field_name)
        if value is None:
            return None
        values.append(value)
    return tuple(values)


def _get_existing_conflict_keys(queryset, objs, field_names):
    keys = {_get_obj_conflict_key(obj, field_names) for obj in objs}
    keys.discard(None)
    if not keys:
        return set()

    query = Q()
    for key in keys:
        query |= Q(**dict(zip(field_names, key)))

    return set(queryset.filter(query).values_list(*field_names))


def _filter_bulk_create_conflicts(queryset, objs):
    conflict_field_sets = _get_bulk_create_conflict_field_sets(queryset.model)
    if not conflict_field_sets:
        return objs

    existing_keys = {field_names: _get_existing_conflict_keys(queryset, objs, field_names) for field_names in conflict_field_sets}
    seen_keys = {field_names: set() for field_names in conflict_field_sets}
    filtered = []

    for obj in objs:
        duplicate = False
        obj_keys = {}
        for field_names in conflict_field_sets:
            key = _get_obj_conflict_key(obj, field_names)
            if key is None:
                continue
            obj_keys[field_names] = key
            if key in existing_keys[field_names] or key in seen_keys[field_names]:
                duplicate = True
                break

        if duplicate:
            continue

        for field_names, key in obj_keys.items():
            seen_keys[field_names].add(key)
        filtered.append(obj)

    return filtered


def _save_ignore_conflicts_one_by_one(queryset, objs):
    created = []
    for obj in objs:
        try:
            obj.save(using=queryset.db)
            created.append(obj)
        except IntegrityError:
            logger.debug(
                "bulk_create ignore_conflicts fallback: skipped duplicate %s(pk=%s)",
                type(obj).__name__,
                obj.pk,
            )
    return created


def _patch_bulk_create_ignore_conflicts():
    """
    修复达梦数据库不支持 bulk_create(ignore_conflicts=True) 的问题。

    达梦不支持 PostgreSQL 的 ON CONFLICT DO NOTHING 语法，
    dmDjango 设置了 supports_ignore_conflicts = False，
    导致 Django 直接抛出 NotSupportedError。

    修复策略：
    monkey-patch QuerySet.bulk_create，当 ignore_conflicts=True 时，先按模型唯一键
    预查并过滤已存在/本批重复对象，再调用原始 bulk_create 保持批量写入语义。
    只有并发竞争导致批量插入仍触发 IntegrityError 时，才退回逐条 save() 兜底。
    """
    original_bulk_create = QuerySet.bulk_create

    def patched_bulk_create(
        self,
        objs,
        batch_size=None,
        ignore_conflicts=False,
        update_conflicts=False,
        update_fields=None,
        unique_fields=None,
    ):
        if not ignore_conflicts:
            return original_bulk_create(
                self,
                objs,
                batch_size=batch_size,
                ignore_conflicts=ignore_conflicts,
                update_conflicts=update_conflicts,
                update_fields=update_fields,
                unique_fields=unique_fields,
            )

        objs = list(objs)
        created = []

        for batch in _iter_bulk_create_batches(objs, batch_size):
            bulk_objs = _filter_bulk_create_conflicts(self, batch)
            if not bulk_objs:
                continue

            try:
                created.extend(
                    original_bulk_create(
                        self,
                        bulk_objs,
                        batch_size=batch_size,
                        ignore_conflicts=False,
                        update_conflicts=update_conflicts,
                        update_fields=update_fields,
                        unique_fields=unique_fields,
                    )
                )
            except IntegrityError:
                created.extend(_save_ignore_conflicts_one_by_one(self, bulk_objs))

        return created

    QuerySet.bulk_create = patched_bulk_create
    logger.debug("QuerySet.bulk_create patched for DamengDB ignore_conflicts compatibility")


def _escape_like_fragment(fragment):
    return fragment.replace("%", r"\%").replace("_", r"\_")


def _json_array_element_like_patterns(value):
    """LIKE fragments for one JSON array element, with and without spaces."""
    json_value = _escape_like_fragment(json.dumps(value, ensure_ascii=False))
    return [
        f"[{json_value}]",
        f"[{json_value}, %",
        f"[{json_value},%",
        f"%, {json_value}, %",
        f"%,{json_value},%",
        f"%, {json_value}]",
        f"%,{json_value}]",
    ]


def _like_any(lhs, lhs_params, patterns):
    conditions = " OR ".join(f"{lhs} LIKE %s" for _ in patterns)
    return f"({conditions})", lhs_params * len(patterns) + list(patterns)


def _coerce_json_contains_value(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return value
    return value


def _dameng_json_contains_sql(lhs, lhs_params, value):
    """Compile JSON __contains for Dameng TEXT storage.

    A list of scalars is PostgreSQL ``@>`` array containment: every element must
    occur in the stored array, in any position. Matching the whole serialized
    list as one substring drops rows such as ``["network", "storage"]`` when the
    query is ``["network"]``. Objects and nested arrays stay on a single
    substring match because Dameng TEXT has no JSON containment operator.
    """
    value = _coerce_json_contains_value(value)
    if isinstance(value, list) and value and all(not isinstance(item, (dict, list)) for item in value):
        clauses = []
        params = []
        for item in value:
            clause, item_params = _like_any(lhs, lhs_params, _json_array_element_like_patterns(item))
            clauses.append(clause)
            params.extend(item_params)
        return " AND ".join(clauses), params
    if isinstance(value, (dict, list)):
        pattern = f"%{_escape_like_fragment(json.dumps(value, ensure_ascii=False))}%"
        return f"{lhs} LIKE %s", list(lhs_params) + [pattern]
    return _like_any(lhs, lhs_params, _json_array_element_like_patterns(value))


def _patch_jsonfield_contains_lookup():
    """
    修复达梦数据库 JSONField 的 __contains 查询问题。

    问题：
    在 PostgreSQL 中，JSONField 使用 @> 操作符进行 JSON 包含查询，
    例如 team__contains=1，或 categories__contains=["network"]，
    都会命中数组里含有该元素的记录。

    在达梦中，JSONField 存储为 TEXT 类型，没有 @>，需要用 LIKE 按元素匹配。
    不能把整个查询数组序列化后做一次子串匹配，否则
    ["network", "storage"] 匹配不到 ["network"]。

    数据库存储格式示例：
    - [1] - 单元素数组
    - [1, 2, 3] - 带空格的多元素数组（Python json.dumps 默认格式）
    - [1,2,3] - 不带空格的多元素数组（紧凑格式）
    """
    from django.db.models import Lookup
    from django.db.models.fields.json import JSONField

    class DamengJSONContains(Lookup):
        """达梦数据库的 JSON 包含查询 Lookup。"""

        lookup_name = "contains"

        def as_sql(self, compiler, connection):
            lhs, lhs_params = self.process_lhs(compiler, connection)
            # 不调用 process_rhs。self.rhs 可能仍是 Python 值，也可能已被序列化成 JSON 字符串。
            return _dameng_json_contains_sql(lhs, lhs_params, self.rhs)

    JSONField.register_lookup(DamengJSONContains)
    logger.debug("JSONField.contains lookup patched for DamengDB")


def _patch_database_cache_set():
    """
    达梦数据库下禁用 DatabaseCache 的写入操作。

    问题：
    达梦数据库的 DatabaseCache 在并发写入时会触发唯一约束冲突（CODE:-6602），
    且异常处理后会导致数据库连接处于不可用状态，造成整个服务卡死。

    修复策略：
    在达梦数据库环境下，将 DatabaseCache 的写入操作（set/add）降级为空操作，
    仅保留读取功能。这样可以避免并发写入问题，同时缓存读取仍然可用。

    注意：
    这意味着 db 缓存在达梦环境下实际上变成了"只读缓存"。
    如果需要完整的缓存功能，建议配置 Redis 作为缓存后端。
    """
    from django.core.cache.backends.db import DatabaseCache

    def noop_base_set(self, mode, key, value, timeout=None):
        """空操作：跳过写入，直接返回成功"""
        logger.debug(
            "[DAMENG_CACHE] DatabaseCache write skipped (noop), key=%s",
            key,
        )
        return True

    DatabaseCache._base_set = noop_base_set
    logger.info("DatabaseCache writes disabled for DamengDB compatibility (reads still work)")


def _patch_cursor_wrapper_suppress_cache_error():
    """
    修复达梦 CursorWrapper 在发生错误后连接状态异常的问题。

    注意：此补丁的功能已合并到 _patch_cursor_execute_with_lock 中，
    保留此函数是为了向后兼容。

    如果 _patch_cursor_execute_with_lock 已成功应用，此函数不做任何操作。
    如果 _patch_cursor_execute_with_lock 失败（如达梦驱动未安装），
    此函数也不做任何操作，因为没有达梦驱动的环境不需要此补丁。
    """
    # 功能已合并到 _patch_cursor_execute_with_lock，此处保留为空操作
    logger.debug("CursorWrapper.execute error handling merged into _patch_cursor_execute_with_lock")
