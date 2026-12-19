"""自定义 SQL 模版：查询与列映射生成 SQL Exporter collector，Telegraf 只抓取。"""

import json
import re

from django.db import transaction

from apps.core.exceptions.base_app_exception import BaseAppException, ValidationAppException
from apps.monitor.models import CollectConfig, MonitorPlugin, MonitorPluginConfigTemplate, MonitorPluginUITemplate
from apps.monitor.models.monitor_metrics import Metric, MetricGroup
from apps.monitor.utils.instance_id_keys import resolve_metric_instance_id_keys
from apps.rpc.node_mgmt import NodeMgmt

SQL_TEMPLATE_TYPE = "sql"
SQL_COLLECTOR = "SQL-Exporter"
SQL_DOCUMENT_TYPE = "sql_collect"
SQL_OBJECT_UNSUPPORTED = "自定义 SQL 只支持 MySQL、SQL Server、Oracle 和 PostgreSQL。"

# 监控对象 name（忽略大小写）到 SQL Exporter db_type、collect_type。
_OBJECT_DB = {
    "mysql": ("mysql", "mysql_sql"),
    "mssql": ("mssql", "mssql_sql"),
    "sqlserver": ("mssql", "mssql_sql"),
    "oracle": ("oracle", "oracle_sql"),
    "postgres": ("postgres", "postgres_sql"),
    "postgresql": ("postgres", "postgres_sql"),
}
_UPPERCASE_COLUMNS = {"oracle"}
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
_METRIC_TYPES = {"gauge", "counter"}
# SQL Exporter 自身输出这些指标，同名会在 exporter 注册时冲突。
_RESERVED_METRIC_IDS = {"up", "scrape_duration_seconds", "scrape_errors_total"}

_UP_UNIT = json.dumps(
    [{"name": "异常", "id": 0, "color": "#ff4d4f"}, {"name": "正常", "id": 1, "color": "#1ac44a"}],
    ensure_ascii=False,
)

CHILD_TEMPLATE = """[[inputs.prometheus]]
    startup_error_behavior = "retry"
    urls = ["http://127.0.0.1:${LISTEN_PORT__{{ config_id }}}/metrics"]
    interval = "{{ interval }}s"
    timeout = "{{ ENV_SCRAPE_TIMEOUT | default('10s', true) }}"
    [inputs.prometheus.tags]
        instance_id = "{{ instance_id }}"
        instance_type = "{{ instance_type }}"
        collect_type = "{{ collect_type }}"
        config_type = "{{ type }}"
        plugin_id = "{{ plugin_id }}"
"""


def db_for_object(monitor_object):
    name = str(getattr(monitor_object, "name", "") or "").strip().lower()
    found = _OBJECT_DB.get(name)
    if found is None:
        raise BaseAppException(SQL_OBJECT_UNSUPPORTED)
    return found


def _ident(value, label):
    text = str(value or "").strip()
    if not _IDENT.match(text):
        raise BaseAppException(f"{label}不合法：{text or '空'}")
    return text


def _sql_text(value):
    text = str(value or "").strip()
    if not text:
        raise BaseAppException("查询不能为空")
    body = text[:-1].strip() if text.endswith(";") else text
    if ";" in body:
        raise BaseAppException("一条查询只写一条 SQL")
    if "{{" in text or "{%" in text or "{#" in text:
        raise BaseAppException("查询不能包含模板标记")
    return body


def normalize_collect_document(db_type, payload):
    """校验并规范化采集定义。Oracle 列名转为大写，与未加引号的返回列一致。"""
    if not isinstance(payload, dict):
        raise BaseAppException("采集定义必须是对象")
    raw_queries = payload.get("queries")
    if not isinstance(raw_queries, list):
        raise BaseAppException("queries 必须是数组")
    upper = db_type in _UPPERCASE_COLUMNS
    queries = []
    seen_query = set()
    seen_metric = set()
    for item in raw_queries:
        if not isinstance(item, dict):
            raise BaseAppException("查询必须是对象")
        query_id = _ident(item.get("query_id"), "查询标识")
        if query_id in seen_query:
            raise BaseAppException(f"查询标识重复：{query_id}")
        seen_query.add(query_id)
        labels = []
        for column in item.get("label_columns") or []:
            name = _ident(column, "标签列").upper() if upper else _ident(column, "标签列")
            labels.append(name)
        metrics = []
        for metric in item.get("metrics") or []:
            if not isinstance(metric, dict):
                raise BaseAppException("指标必须是对象")
            metric_id = _ident(metric.get("metric_id"), "指标标识")
            if metric_id in _RESERVED_METRIC_IDS:
                raise BaseAppException(f"指标标识 {metric_id} 是 SQL Exporter 自带指标，请换一个")
            if metric_id in seen_metric:
                raise BaseAppException(f"指标标识重复：{metric_id}")
            seen_metric.add(metric_id)
            metric_type = str(metric.get("metric_type") or "gauge").strip().lower()
            if metric_type not in _METRIC_TYPES:
                raise BaseAppException(f"指标类型只支持 gauge 或 counter：{metric_id}")
            value_column = _ident(metric.get("value_column"), "数值列")
            if upper:
                value_column = value_column.upper()
            display_name = str(metric.get("display_name") or metric_id).strip() or metric_id
            help_text = str(metric.get("help") or display_name).strip() or display_name
            metrics.append(
                {
                    "metric_id": metric_id,
                    "value_column": value_column,
                    "metric_type": metric_type,
                    "display_name": display_name,
                    "help": help_text,
                    "unit": str(metric.get("unit") or "").strip(),
                }
            )
        if not metrics:
            raise BaseAppException(f"查询 {query_id} 至少要有一个指标")
        queries.append(
            {
                "query_id": query_id,
                "sql": _sql_text(item.get("sql")),
                "label_columns": labels,
                "metrics": metrics,
            }
        )
    return {"db_type": db_type, "queries": queries}


def render_collector(document) -> str:
    """WeOps 扁平 collector 文件。连接信息不在这里，走 SQL_EXPORTER_* 环境变量。"""
    lines = [f"db_type: {document['db_type']}", "collector_name: custom_sql", "metrics:"]
    if not document["queries"]:
        lines.append("  []")
    for query in document["queries"]:
        for metric in query["metrics"]:
            lines += [
                f"  - metric_name: {metric['metric_id']}",
                f"    type: {metric['metric_type']}",
                f"    help: {json.dumps(metric['help'], ensure_ascii=False)}",
                f"    key_labels: {json.dumps(query['label_columns'], ensure_ascii=False)}",
                f"    values: [{metric['value_column']}]",
                f"    query_ref: {query['query_id']}",
            ]
    lines.append("queries:")
    if not document["queries"]:
        lines.append("  []")
    for query in document["queries"]:
        lines += [f"  - query_name: {query['query_id']}", "    query: |"]
        lines += [f"      {line}" for line in query["sql"].splitlines() or [""]]
    return "\n".join(lines) + "\n"


def _env_on_edit(env_name: str) -> dict:
    return {"origin_path": f"child.env_config.{env_name}__{{{{config_id}}}}"}


_NUMBER_PROPS = {"min": 1, "precision": 0}
_INSTANCE_NAME_FROM_ADDRESS = {
    "type": "combine",
    "source_fields": ["ENV_SQL_EXPORTER_HOST", "ENV_SQL_EXPORTER_PORT"],
    "target_field": "instance_name",
    "separator": ":",
}


def _ui_template(monitor_object, collect_type, db_type) -> dict:
    """接入页按 table_columns 生成实例行（含节点），form_fields 是整批共用的表单；编辑页只渲染 form_fields。"""
    db_label, db_label_en = ("服务名", "Service Name") if db_type == "oracle" else ("数据库", "Database")
    instance_fields = [
        {"name": "ENV_SQL_EXPORTER_HOST", "label": "主机", "label_en": "Host", "type": "input", "required": True},
        {
            "name": "ENV_SQL_EXPORTER_PORT",
            "label": "端口",
            "label_en": "Port",
            "type": "inputNumber",
            "required": True,
            "widget_props": _NUMBER_PROPS,
        },
        {"name": "ENV_SQL_EXPORTER_DB_NAME", "label": db_label, "label_en": db_label_en, "type": "input", "required": True},
        {
            "name": "ENV_LISTEN_PORT",
            "label": "监听端口",
            "label_en": "Listen Port",
            "type": "inputNumber",
            "required": True,
            "description": "SQL Exporter 在采集节点上的本地端口，与数据库端口不同，同一节点上的实例不能共用。",
            "description_en": "Local SQL Exporter port on the collector node. It differs from the database port and must be unique per node.",
            "widget_props": _NUMBER_PROPS,
        },
    ]
    form_fields = [
        {
            "name": "ENV_SQL_EXPORTER_USER",
            "label": "用户名",
            "label_en": "Username",
            "type": "input",
            "required": True,
            "description": "建议使用只读账号，只授予查询用到的对象的读权限。",
            "description_en": "Use a read-only account limited to the objects your queries read.",
            "transform_on_edit": _env_on_edit("SQL_EXPORTER_USER"),
        },
        {
            "name": "ENV_SQL_EXPORTER_PASS",
            "label": "密码",
            "label_en": "Password",
            "type": "password",
            "required": True,
            "transform_on_edit": _env_on_edit("SQL_EXPORTER_PASS"),
        },
        {
            "name": "ENV_SCRAPE_TIMEOUT",
            "label": "查询超时",
            "label_en": "Query Timeout",
            "type": "inputNumber",
            "required": True,
            "default_value": 10,
            "description": "一次采集中全部查询的超时时间（秒）。",
            "description_en": "Timeout for all queries in one collection, in seconds.",
            "widget_props": {**_NUMBER_PROPS, "addonAfter": "s"},
            "transform_on_create": {"suffix": "s"},
            "transform_on_edit": {
                **_env_on_edit("SCRAPE_TIMEOUT"),
                "to_form": {"regex": "^(\\d+)s$", "type": "number"},
                "to_api": {"suffix": "s"},
            },
        },
        {
            "name": "interval",
            "label": "采集间隔",
            "label_en": "Interval",
            "type": "inputNumber",
            "required": True,
            "default_value": 60,
            "widget_props": {**_NUMBER_PROPS, "addonAfter": "s"},
            "transform_on_edit": {
                "origin_path": "child.content.config.interval",
                "to_form": {"regex": "^(\\d+)s$"},
                "to_api": {"suffix": "s"},
            },
        },
        *[{**field, "visible_in": "edit", "transform_on_edit": _env_on_edit(field["name"].removeprefix("ENV_"))} for field in instance_fields],
    ]
    table_columns = [
        {"name": "node_ids", "label": "节点", "label_en": "Node", "type": "select", "required": True, "enable_row_filter": False},
        *[
            {**field, "change_handler": _INSTANCE_NAME_FROM_ADDRESS} if field["name"] in _INSTANCE_NAME_FROM_ADDRESS["source_fields"] else field
            for field in instance_fields
        ],
        {"name": "instance_name", "label": "实例名称", "label_en": "Instance Name", "type": "input", "required": True},
        {"name": "group_ids", "label": "组", "label_en": "Group", "type": "group_select", "required": False},
    ]
    return {
        "object_name": monitor_object.name,
        "instance_type": monitor_object.name,
        "collect_type": collect_type,
        "config_type": [collect_type],
        "collector": SQL_COLLECTOR,
        "instance_id": "{{cloud_region}}_{{ENV_SQL_EXPORTER_HOST}}_{{ENV_SQL_EXPORTER_PORT}}",
        "form_fields": form_fields,
        "table_columns": table_columns,
    }


class CustomSqlPluginService:
    @staticmethod
    def document_for(plugin: MonitorPlugin) -> dict:
        row = MonitorPluginConfigTemplate.objects.filter(plugin=plugin, type=SQL_DOCUMENT_TYPE, config_type="document", file_type="json").first()
        if row is None or not (row.content or "").strip():
            db_type, _collect_type = db_for_object(plugin.monitor_object.order_by("id").first())
            return {"db_type": db_type, "queries": []}
        return json.loads(row.content)

    @staticmethod
    def render_collector_for_plugin(plugin: MonitorPlugin) -> str:
        document = CustomSqlPluginService.document_for(plugin)
        if not document.get("queries"):
            raise ValidationAppException("自定义 SQL 还没有查询，请先在采集页保存")
        return render_collector(document)

    @staticmethod
    def initialize_templates(plugin: MonitorPlugin):
        monitor_object = plugin.monitor_object.all().order_by("id").first()
        if monitor_object is None:
            raise BaseAppException("自定义 SQL 模板必须绑定一个监控对象")
        db_type, collect_type = db_for_object(monitor_object)
        document = {"db_type": db_type, "queries": []}
        with transaction.atomic():
            plugin.collect_type = collect_type
            plugin.collector = SQL_COLLECTOR
            plugin.support_collect_detect = False
            if not (plugin.status_query or "").strip():
                plugin.status_query = f"up_gauge{{plugin_id='{plugin.template_id}'}}"
            plugin.save(update_fields=["collect_type", "collector", "support_collect_detect", "status_query", "updated_at"])
            MonitorPluginConfigTemplate.objects.update_or_create(
                plugin=plugin,
                type=collect_type,
                config_type="child",
                file_type="toml",
                defaults={"content": CHILD_TEMPLATE},
            )
            MonitorPluginConfigTemplate.objects.update_or_create(
                plugin=plugin,
                type=collect_type,
                config_type="base",
                file_type="yaml",
                defaults={"content": render_collector(document)},
            )
            MonitorPluginConfigTemplate.objects.update_or_create(
                plugin=plugin,
                type=SQL_DOCUMENT_TYPE,
                config_type="document",
                file_type="json",
                defaults={"content": json.dumps(document, ensure_ascii=False)},
            )
            MonitorPluginUITemplate.objects.update_or_create(plugin=plugin, defaults={"content": _ui_template(monitor_object, collect_type, db_type)})
            _sync_metrics(plugin, monitor_object, document)

    @staticmethod
    def update_collect(plugin: MonitorPlugin, payload) -> dict:
        monitor_object = plugin.monitor_object.all().order_by("id").first()
        if monitor_object is None:
            raise BaseAppException("自定义 SQL 模板必须绑定一个监控对象")
        db_type, collect_type = db_for_object(monitor_object)
        document = normalize_collect_document(db_type, payload or {})
        rendered = render_collector(document)
        configs = list(CollectConfig.objects.filter(monitor_plugin=plugin, is_child=False, config_type=collect_type).order_by("id"))
        if configs and not document["queries"]:
            raise BaseAppException("已有实例在使用这个模版，至少保留一条查询")
        node_mgmt = NodeMgmt()
        originals = _deployed_contents(node_mgmt, configs)
        applied = []
        try:
            for config in configs:
                node_mgmt.update_config_content(config.id, rendered)
                applied.append(config.id)
            with transaction.atomic():
                MonitorPluginConfigTemplate.objects.update_or_create(
                    plugin=plugin,
                    type=SQL_DOCUMENT_TYPE,
                    config_type="document",
                    file_type="json",
                    defaults={"content": json.dumps(document, ensure_ascii=False)},
                )
                MonitorPluginConfigTemplate.objects.update_or_create(
                    plugin=plugin,
                    type=collect_type,
                    config_type="base",
                    file_type="yaml",
                    defaults={"content": rendered},
                )
                _sync_metrics(plugin, monitor_object, document)
                _stamp_applied(plugin, configs, rendered)
        except Exception as exc:
            failed = _restore_deployed(node_mgmt, applied, originals)
            tip = f"；以下配置回滚可能未完成：{', '.join(failed)}" if failed else ""
            raise BaseAppException(f"采集定义同步到实例失败：{exc}{tip}") from exc
        return document


def _deployed_contents(node_mgmt, configs) -> dict:
    if not configs:
        return {}
    rows = node_mgmt.get_configs_by_ids([config.id for config in configs]) or []
    contents = {row["id"]: row.get("content") or row.get("config_template") or "" for row in rows}
    missing = [config.id for config in configs if config.id not in contents]
    if missing:
        raise BaseAppException(f"未找到实例的已下发采集配置：{', '.join(missing)}")
    return contents


def _restore_deployed(node_mgmt, applied, originals) -> list:
    failed = []
    for config_id in reversed(applied):
        try:
            node_mgmt.update_config_content(config_id, originals[config_id])
        except Exception:
            failed.append(config_id)
    return failed


def _stamp_applied(plugin, configs, rendered):
    from apps.monitor.services.collect_config_update import plugin_content_fingerprint, stamp_applied

    for config in configs:
        stamp_applied(config, plugin_fp=plugin_content_fingerprint(plugin), rendered_content=rendered, hand_edited=False)
        config.save(update_fields=["applied_content_sha256", "applied_rendered_sha256", "applied_pack_version", "content_hand_edited", "updated_at"])


def _series_name(metric) -> str:
    return f"{metric['metric_id']}_{metric['metric_type']}"


def _sync_metrics(plugin, monitor_object, document):
    group, _created = MetricGroup.objects.get_or_create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="SQL",
        defaults={"description": "自定义 SQL", "is_pre": False, "sort_order": 0},
    )
    instance_id_keys = resolve_metric_instance_id_keys([], monitor_object.instance_id_keys, strict=False) or ["instance_id"]
    kept = {"up_gauge"}
    Metric.objects.update_or_create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="up_gauge",
        defaults={
            "metric_group": group,
            "display_name": "采集状态",
            "query": "up_gauge{__$labels__}",
            "unit": _UP_UNIT,
            "data_type": "Enum",
            "description": "SQL Exporter 与数据库的探测状态，0 表示失败，1 表示成功。",
            "dimensions": [],
            "instance_id_keys": instance_id_keys,
            "is_pre": False,
            "sort_order": 0,
        },
    )
    order = 1
    for query in document["queries"]:
        for metric in query["metrics"]:
            name = _series_name(metric)
            kept.add(name)
            Metric.objects.update_or_create(
                monitor_object=monitor_object,
                monitor_plugin=plugin,
                name=name,
                defaults={
                    "metric_group": group,
                    "display_name": metric["display_name"],
                    "query": f"{name}{{__$labels__}}",
                    "unit": metric["unit"],
                    "data_type": "Number",
                    "description": metric["help"],
                    "dimensions": [{"name": column, "description": column} for column in query["label_columns"]],
                    "instance_id_keys": instance_id_keys,
                    "is_pre": False,
                    "sort_order": order,
                },
            )
            order += 1
    Metric.objects.filter(monitor_plugin=plugin, monitor_object=monitor_object).exclude(name__in=kept).delete()
