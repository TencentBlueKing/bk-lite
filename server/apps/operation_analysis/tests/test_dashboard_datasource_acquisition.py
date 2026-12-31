import json

import pytest

from apps.operation_analysis.models.canvas_draft import CanvasDraftCheckpoint
from apps.operation_analysis.models.datasource_models import DataConnection, DataSourceAPIModel, NameSpace
from apps.operation_analysis.models.models import Dashboard, Report, Screen, Topology
from apps.operation_analysis.services.dashboard_datasource_acquisition import resolve_dashboard_data_origin
from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, prepare_dashboard_proposal
from apps.operation_analysis.services.data_connection.config_crypto import decrypt_connection_config

SECRET = "plain-secret-9f3a"
TEAM = 1


@pytest.fixture
def actor(authenticated_user):
    authenticated_user.is_superuser = True
    return authenticated_user


def _resolve(actor, utterance, intent, ledger="", team_id=TEAM, **extra):
    return resolve_dashboard_data_origin(
        utterance=utterance,
        intent=intent,
        ledger=ledger,
        actor=actor,
        team_id=team_id,
        group_ids=[team_id],
        **extra,
    )


def _confirm(actor, utterance, intent):
    staged = _resolve(actor, utterance, intent)
    if staged["action"] == "offer":
        staged = _resolve(actor, "新增", intent, staged["ledger"])
    assert staged["action"] == "confirm", staged
    assert staged["widgets"] == []
    saved = _resolve(actor, "确认", intent, staged["ledger"])
    return staged, saved


def _mysql_intent(queries, **extra):
    body = {
        "source_type": "mysql",
        "address": {"host": "10.1.1.1", "port": 3306, "database": "ops"},
        "username": "reader",
        "password": SECRET,
        "queries": queries,
    }
    body.update(extra)
    return body


def _sql(widget_key, sql, fields=None):
    return {"widget_key": widget_key, "sql": sql, "chart_type": "single", "fields": fields or ["cpu"]}


def _assert_prometheus_params_match_manual_defaults(params):
    """与 createPrometheusDefaultParams 的 name、type、filterType、required 和默认值一致。"""
    by_name = {item["name"]: item for item in params}
    assert set(by_name) == {"query", "query_type", "time_range", "step", "max_series"}
    query = by_name["query"]
    assert query["type"] == "string"
    assert query["filterType"] == "params"
    assert query["required"] is True
    assert query["value"] == ""
    query_type = by_name["query_type"]
    assert query_type["type"] == "string"
    assert query_type["filterType"] == "params"
    assert query_type.get("required") is not True
    assert query_type["value"] == "range"
    options = query_type["inputConfig"]["optionsSource"]["staticItems"]
    assert [item["value"] for item in options] == ["range", "instant"]
    time_range = by_name["time_range"]
    assert time_range["type"] == "timeRange"
    assert time_range["filterType"] == "filter"
    assert time_range.get("required") is not True
    assert time_range["value"] == 60
    step = by_name["step"]
    assert step["type"] == "string"
    assert step["filterType"] == "params"
    assert step.get("required") is not True
    assert step["value"] == "1m"
    max_series = by_name["max_series"]
    assert max_series["type"] == "number"
    assert max_series["filterType"] == "params"
    assert max_series.get("required") is not True
    assert max_series["value"] == 20


def _connection(name, connection_type, config):
    return DataConnection.objects.create(
        name=name,
        connection_type=connection_type,
        groups=[TEAM],
        is_active=True,
        config=config,
        created_by="testuser",
    )


def _source(**kwargs):
    payload = {
        "rest_api": "",
        "groups": [TEAM],
        "chart_type": ["single", "line"],
        "field_schema": [{"key": "cpu", "type": "string", "title": "CPU"}],
        "params": [],
        "query_config": {},
        "connection_config": {},
        "created_by": "testuser",
    }
    payload.update(kwargs)
    return DataSourceAPIModel.objects.create(**payload)


def _briefs():
    rows = []
    for source in DataSourceAPIModel.objects.order_by("id"):
        brief = brief_from_source(
            {
                "id": source.id,
                "name": source.name,
                "desc": source.desc or "",
                "tags": [],
                "chart_type": source.chart_type or [],
                "params": source.params or [],
                "field_schema": source.field_schema or [],
                "rest_api": source.rest_api or "",
                "source_type": source.source_type,
                "query_config": source.query_config or {},
                "connection_overrides": source.connection_overrides or {},
            }
        )
        if brief:
            rows.append(brief)
    return rows


def _proposal(widgets):
    layout = []
    for widget in widgets:
        value = {
            "chartType": widget["chartType"],
            "dataSource": widget["dataSource"],
            "dataSourceParams": widget["dataSourceParams"],
        }
        if widget["chartType"] == "single" and widget["fields"]:
            value["selectedFields"] = [widget["fields"][0]]
        layout.append({"i": widget["widget_key"], "valueConfig": value})
    return {"schemaVersion": "1.0", "layout": layout}


def _assert_secret_hidden(payload):
    encoded = json.dumps(payload, ensure_ascii=False)
    assert SECRET not in encoded
    assert SECRET not in str(payload.get("ledger") or "")


@pytest.mark.django_db
def test_existing_source_builds_the_same_dashboard(actor):
    connection = _connection(
        "orders",
        "mysql",
        {"host": "10.1.1.1", "port": 3306, "database": "ops", "username": "reader", "password": "stored"},
    )
    source = _source(name="订单", source_type="mysql", connection=connection, query_config={"sql": "SELECT cpu FROM host"})
    briefs = _briefs()
    proposal = _proposal([{"widget_key": "cpu", "chartType": "single", "dataSource": source.id, "dataSourceParams": [], "fields": ["cpu"]}])
    before = prepare_dashboard_proposal(proposal, briefs, utterance="用订单")
    source_count = DataSourceAPIModel.objects.count()
    connection_count = DataConnection.objects.count()

    result = _resolve(actor, "用已有的订单库画 CPU", _mysql_intent([_sql("cpu", "SELECT cpu FROM host")], password=""))

    assert result["action"] == "reuse"
    assert result["widgets"][0]["dataSource"] == source.id
    assert DataSourceAPIModel.objects.count() == source_count
    assert DataConnection.objects.count() == connection_count
    after = prepare_dashboard_proposal(proposal, _briefs(), utterance="用订单")
    assert after == before
    assert after["ok"] is True


_AMOUNT_SQL = "SELECT SUM(amount) AS amount FROM orders WHERE city = :city AND created_at >= :window_start AND created_at < :window_end"


def _amount_utterance(kind, port):
    return f"用 {kind} 127.0.0.1:{port} 的 oa_accept 库，SQL 用 {_AMOUNT_SQL}，加一个指标卡"


def _empty_metric_source(name, source_type, port):
    connection = _connection(
        name,
        source_type,
        {"host": "127.0.0.1", "port": port, "database": "oa_accept", "username": "reader", "password": "stored"},
    )
    return _source(
        name=name,
        source_type=source_type,
        connection=connection,
        query_config={"sql": _AMOUNT_SQL},
        chart_type=["single"],
        field_schema=[],
    )


def _metric_proposal(source_id):
    return {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "amount_card",
                "name": "订单金额",
                "valueConfig": {"chartType": "single", "dataSource": source_id, "selectedFields": ["amount"]},
            }
        ],
    }


def _stub_sqlite_org_visibility(monkeypatch, team_id):
    """sqlite 不能做 JSON contains。可见性仍按组织编号在查询前收成主键条件。"""
    from django.db.models import Q

    def expand(membership, include_all_builtins=False):
        del membership
        ids = []
        for row in DataSourceAPIModel.objects.all():
            groups = row.groups or []
            if team_id in groups or (row.is_build_in and (include_all_builtins or not groups)):
                ids.append(row.id)
        return Q(pk__in=ids or [-1])

    monkeypatch.setattr(
        "apps.operation_analysis.common.datasource_visibility.expand_datasource_org_query",
        expand,
    )


@pytest.mark.django_db
def test_visible_mysql_without_fields_can_be_reused_on_a_metric_card(actor, monkeypatch):
    from apps.operation_analysis.services.dashboard_proposal_service import list_visible_briefs, search_briefs

    _stub_sqlite_org_visibility(monkeypatch, TEAM)

    source = _empty_metric_source("MySQL测试", "mysql", 3306)
    utterance = _amount_utterance("MySQL", 3306)
    intent = {
        "source_type": "mysql",
        "address": {"host": "127.0.0.1", "port": 3306, "database": "oa_accept"},
        "username": "reader",
        "password": "",
        "queries": [{"widget_key": "amount_card", "sql": _AMOUNT_SQL, "chart_type": "single"}],
    }
    reused = _resolve(actor, utterance, intent)
    assert reused["action"] == "reuse", reused
    assert reused["widgets"][0]["dataSource"] == source.id
    briefs = list_visible_briefs(TEAM)
    found = search_briefs([{"keyword": "MySQL测试", "purpose": "visualization", "chartType": "single"}], briefs)
    assert source.id not in [item["id"] for item in found]
    prepared = prepare_dashboard_proposal(_metric_proposal(source.id), briefs, utterance=utterance)
    assert prepared["ok"] is True, prepared
    widget = prepared["proposal"]["layout"][0]
    assert widget["i"] == "amount_card"
    assert widget["valueConfig"]["chartType"] == "single"
    assert widget["valueConfig"]["dataSource"] == source.id
    assert widget["valueConfig"]["selectedFields"] == ["amount"]


@pytest.mark.django_db
def test_visible_postgresql_without_fields_can_be_reused_on_a_metric_card(actor, monkeypatch):
    from apps.operation_analysis.services.dashboard_proposal_service import list_visible_briefs

    _stub_sqlite_org_visibility(monkeypatch, TEAM)
    source = _empty_metric_source("PostgreSQL测试", "postgresql", 5432)
    utterance = _amount_utterance("PostgreSQL", 5432)
    intent = {
        "source_type": "postgresql",
        "address": {"host": "127.0.0.1", "port": 5432, "database": "oa_accept"},
        "username": "reader",
        "password": "",
        "queries": [{"widget_key": "amount_card", "sql": _AMOUNT_SQL, "chart_type": "single"}],
    }
    reused = _resolve(actor, utterance, intent)
    assert reused["action"] == "reuse", reused
    assert reused["widgets"][0]["dataSource"] == source.id
    prepared = prepare_dashboard_proposal(_metric_proposal(source.id), list_visible_briefs(TEAM), utterance=utterance)
    assert prepared["ok"] is True, prepared
    assert prepared["proposal"]["layout"][0]["valueConfig"]["dataSource"] == source.id


@pytest.mark.django_db
def test_confirmed_mysql_source_binds_even_when_fields_were_not_declared(actor, monkeypatch):
    from apps.operation_analysis.services.dashboard_proposal_service import list_visible_briefs

    _stub_sqlite_org_visibility(monkeypatch, TEAM)
    sql = "SELECT * FROM orders"
    utterance = f"用 MySQL 10.9.9.9:3306 的 ops 库，SQL 用 {sql}，加一个指标卡"
    incomplete = {
        "source_type": "mysql",
        "address": {"host": "10.9.9.9", "port": 3306, "database": "ops"},
        "username": "reader",
        "password": "",
        "queries": [{"widget_key": "amount_card", "sql": sql, "chart_type": "single"}],
    }
    asked = _resolve(actor, utterance, incomplete)
    assert asked["action"] == "offer", asked
    assert "没有该数据源" in asked["message"]
    assert asked["widgets"] == []
    assert DataSourceAPIModel.objects.count() == 0
    agreed = _resolve(actor, "新增", incomplete, asked["ledger"])
    assert agreed["action"] == "ask", agreed
    assert agreed["missing"] == ["password"]
    _staged, saved = _confirm(actor, utterance, {**incomplete, "password": SECRET})
    assert saved["action"] == "saved", saved
    source_id = saved["widgets"][0]["dataSource"]
    row = DataSourceAPIModel.objects.get(pk=source_id)
    assert row.field_schema == []
    assert "single" in (row.chart_type or [])
    prepared = prepare_dashboard_proposal(_metric_proposal(source_id), list_visible_briefs(TEAM), utterance=utterance)
    assert prepared["ok"] is True, prepared
    widget = prepared["proposal"]["layout"][0]
    assert widget["valueConfig"]["dataSource"] == source_id
    assert widget["valueConfig"]["selectedFields"] == ["amount"]


@pytest.mark.django_db
def test_source_outside_the_current_org_cannot_be_bound(actor, monkeypatch):
    from apps.operation_analysis.services.dashboard_proposal_service import list_visible_briefs

    _stub_sqlite_org_visibility(monkeypatch, TEAM)
    source = _empty_metric_source("别的组织", "mysql", 3306)
    source.groups = [9]
    source.save(update_fields=["groups"])
    utterance = _amount_utterance("MySQL", 3306)
    intent = {
        "source_type": "mysql",
        "address": {"host": "127.0.0.1", "port": 3306, "database": "oa_accept"},
        "username": "reader",
        "password": SECRET,
        "queries": [{"widget_key": "amount_card", "sql": _AMOUNT_SQL, "chart_type": "single"}],
    }
    planned = _resolve(actor, utterance, intent)
    assert planned["action"] == "offer", planned
    assert planned["widgets"] == []
    assert "没有该数据源" in planned["message"]
    assert source.id not in [item["id"] for item in list_visible_briefs(TEAM)]
    prepared = prepare_dashboard_proposal(_metric_proposal(source.id), list_visible_briefs(TEAM), utterance=utterance)
    assert prepared["ok"] is False
    assert prepared["pending"][0]["reason"] == "datasource_not_found"
    assert prepared["pending"][0]["dataSource"] == source.id
    assert DataSourceAPIModel.objects.filter(pk=source.id).exists()


def _spoken_address(source_type, address):
    if source_type in {"mysql", "postgresql"}:
        return f"{address['host']}:{address['port']}"
    if source_type == "rest_api":
        return address["base_url"]
    return address["url"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("source_type", "address", "queries", "later"),
    [
        (
            "mysql",
            {"host": "10.1.1.1", "port": 3306, "database": "ops"},
            [_sql("cpu", "SELECT cpu FROM host"), _sql("mem", "SELECT mem FROM host", ["mem"])],
            _sql("disk", "SELECT disk FROM host", ["disk"]),
        ),
        (
            "postgresql",
            {"host": "10.1.1.2", "port": 5432, "database": "ops"},
            [_sql("cpu", "SELECT cpu FROM host"), _sql("mem", "SELECT mem FROM host", ["mem"])],
            _sql("disk", "SELECT disk FROM host", ["disk"]),
        ),
        (
            "rest_api",
            {"base_url": "http://10.2.2.2"},
            [
                {"widget_key": "orders", "path": "/orders", "chart_type": "single", "fields": ["id"]},
                {"widget_key": "users", "path": "/users", "chart_type": "single", "fields": ["id"]},
            ],
            {"widget_key": "hosts", "path": "/hosts", "chart_type": "single", "fields": ["id"]},
        ),
        (
            "elasticsearch",
            {"url": "http://10.0.0.8:9200", "index": "logs"},
            [
                {"widget_key": "all", "body": {"size": 10, "query": {"match_all": {}}}, "chart_type": "single", "fields": ["id"]},
                {"widget_key": "some", "body": {"size": 5, "query": {"match_all": {}}}, "chart_type": "single", "fields": ["id"]},
            ],
            {"widget_key": "one", "body": {"size": 1, "query": {"match_all": {}}}, "chart_type": "single", "fields": ["id"]},
        ),
    ],
)
def test_confirmed_address_creates_one_connection_and_binds_widgets(actor, source_type, address, queries, later):
    intent = {"source_type": source_type, "address": address, "username": "reader", "password": SECRET, "queries": queries}
    spoken = _spoken_address(source_type, address)
    staged, saved = _confirm(actor, f"按这个地址 {spoken} 和查询搭盘", intent)

    _assert_secret_hidden(staged)
    _assert_secret_hidden(saved)
    preview_password = staged["preview"]["connections"][0]["password"]
    if source_type in {"mysql", "postgresql"}:
        assert preview_password == "******"
    else:
        assert preview_password in ("", "******")
    assert saved["action"] == "saved"
    assert DataConnection.objects.filter(connection_type=source_type).count() == 1
    assert len(saved["sources"]) == 2
    assert {item["dataSource"] for item in saved["widgets"]} == {item["id"] for item in saved["sources"]}
    connection_id = saved["connections"][0]["id"]
    assert all(item["connection_id"] == connection_id for item in saved["sources"])
    stored = decrypt_connection_config(DataConnection.objects.get(pk=connection_id).config)
    if source_type in {"mysql", "postgresql"}:
        assert stored["password"] == SECRET
    prepared = prepare_dashboard_proposal(_proposal(saved["widgets"]), _briefs(), utterance="确认")
    assert prepared["ok"] is True, prepared

    again_intent = {**intent, "queries": [later]}
    _staged, again = _confirm(actor, f"再加一个组件，还是 {spoken}", again_intent)
    assert DataConnection.objects.filter(connection_type=source_type).count() == 1
    assert again["widgets"][0]["dataSource"] not in {item["dataSource"] for item in saved["widgets"]}
    assert DataSourceAPIModel.objects.get(pk=again["widgets"][0]["dataSource"]).connection_id == connection_id


@pytest.mark.django_db
def test_same_sql_is_added_once(actor):
    queries = [_sql("left", "SELECT cpu FROM host"), _sql("right", "SELECT cpu FROM host")]
    _staged, saved = _confirm(actor, "左右都用这条 SQL：SELECT cpu FROM host", _mysql_intent(queries))

    assert DataConnection.objects.count() == 1
    assert DataSourceAPIModel.objects.count() == 1
    assert saved["widgets"][0]["dataSource"] == saved["widgets"][1]["dataSource"]


@pytest.mark.django_db
def test_prometheus_query_change_does_not_add_a_source(actor):
    source = _source(
        name="负载",
        source_type="prometheus",
        connection_config={"url": "http://10.11.73.15:9090", "auth_type": "none"},
        params=[{"name": "query", "alias_name": "查询", "type": "string", "filterType": "params", "required": False, "value": "up"}],
        chart_type=["line", "bar"],
        field_schema=[
            {"key": "name", "type": "string", "title": "时间"},
            {"key": "value", "type": "number", "title": "值"},
            {"key": "series", "type": "string", "title": "序列"},
        ],
    )
    before = DataSourceAPIModel.objects.count()
    result = _resolve(
        actor,
        "把查询换成 node_load1",
        {
            "source_type": "prometheus",
            "address": "http://10.11.73.15:9090",
            "queries": [{"widget_key": "load", "query": "node_load1", "chart_type": "line"}],
        },
    )

    assert result["action"] == "reuse"
    assert result["widgets"][0]["dataSource"] == source.id
    assert result["widgets"][0]["dataSourceParams"][0]["value"] == "node_load1"
    source.refresh_from_db()
    assert source.params[0]["value"] == "up"
    assert DataSourceAPIModel.objects.count() == before
    prepared = prepare_dashboard_proposal(_proposal(result["widgets"]), _briefs(), utterance="换成 node_load1")
    assert prepared["ok"] is True, prepared


@pytest.mark.django_db
def test_nothing_usable_is_saved_only_after_confirmation(actor):
    from apps.system_mgmt.models.network_white_list import NetworkWhiteList
    from apps.system_mgmt.utils.network_whitelist_cache import invalidate_network_whitelist_cache

    NetworkWhiteList.objects.create(network="10.11.73.0/24", enabled=True)
    invalidate_network_whitelist_cache()
    intent = {
        "source_type": "prometheus",
        "address": "http://10.11.73.15:9090",
        "queries": [{"widget_key": "load", "query": "node_load1", "chart_type": "line"}],
    }
    offered = _resolve(actor, "用这台 Prometheus http://10.11.73.15:9090 画负载", intent)
    assert offered["action"] == "offer"
    assert offered["preview"] is None
    assert offered["widgets"] == []
    assert DataSourceAPIModel.objects.count() == 0
    declined = _resolve(actor, "确认", intent, offered["ledger"])
    assert declined["action"] != "saved"
    assert DataSourceAPIModel.objects.count() == 0
    staged = _resolve(actor, "新增", intent, offered["ledger"])
    assert staged["action"] == "confirm"
    assert staged["widgets"] == []

    saved = _resolve(actor, "确认", intent, staged["ledger"])
    assert saved["action"] == "saved"
    assert saved["connections"] == []
    source = DataSourceAPIModel.objects.get(pk=saved["widgets"][0]["dataSource"])
    assert source.is_build_in is False
    assert source.query_config in ({}, None)
    assert "node_load1" not in json.dumps(source.query_config or {})
    _assert_prometheus_params_match_manual_defaults(source.params)
    widget_query = next(item for item in saved["widgets"][0]["dataSourceParams"] if item["name"] == "query")
    assert widget_query["value"] == "node_load1"
    prepared = prepare_dashboard_proposal(_proposal(saved["widgets"]), _briefs(), utterance="确认")
    assert prepared["ok"] is True, prepared


@pytest.mark.django_db
def test_builtin_source_is_not_modified_and_namespace_is_not_created(actor):
    connection = _connection(
        "builtin-mysql",
        "mysql",
        {"host": "10.1.1.1", "port": 3306, "database": "ops", "username": "reader", "password": "stored"},
    )
    builtin = _source(
        name="内置订单",
        source_type="mysql",
        connection=connection,
        query_config={"sql": "SELECT old FROM host"},
        is_build_in=True,
        groups=[],
    )
    namespace_count = NameSpace.objects.count()
    _staged, saved = _confirm(actor, "用新 SQL SELECT cpu FROM host", _mysql_intent([_sql("cpu", "SELECT cpu FROM host")]))

    builtin.refresh_from_db()
    assert builtin.query_config["sql"] == "SELECT old FROM host"
    assert builtin.is_build_in is True
    created = DataSourceAPIModel.objects.get(pk=saved["widgets"][0]["dataSource"])
    assert created.is_build_in is False
    assert created.connection_id == connection.id
    assert DataConnection.objects.count() == 1
    assert NameSpace.objects.count() == namespace_count


@pytest.mark.django_db
def test_rejected_address_is_not_saved(actor):
    prometheus = {
        "source_type": "prometheus",
        "address": "http://10.0.0.1:9090",
        "queries": [{"widget_key": "up", "query": "up", "chart_type": "line"}],
    }
    staged, failed = _confirm(actor, "用这台 Prometheus http://10.0.0.1:9090", prometheus)
    assert staged["action"] == "confirm"
    assert failed["action"] == "save_failed"
    assert failed["widgets"] == []
    assert "NETWORK_WHITELIST_REQUIRED" in failed["message"]
    assert DataSourceAPIModel.objects.count() == 0

    elastic = {
        "source_type": "elasticsearch",
        "address": {"url": "http://127.0.0.1:9200", "index": "logs"},
        "queries": [{"widget_key": "all", "body": {"size": 10, "query": {"match_all": {}}}, "chart_type": "single", "fields": ["id"]}],
    }
    _staged, failed = _confirm(actor, "用本机 Elasticsearch http://127.0.0.1:9200", elastic)
    assert failed["action"] == "save_failed"
    assert failed["widgets"] == []
    assert DataConnection.objects.count() == 0
    assert DataSourceAPIModel.objects.count() == 0


def _nats_trend_sources():
    namespace = NameSpace.objects.create(name="默认命名空间", namespace="bklite", account="reader", password="ns-secret", domain="nats.example")
    other = NameSpace.objects.create(name="订单空间", namespace="orders", account="reader", password="ns-secret", domain="nats.example")
    recent = _source(name="近7日告警等级趋势", rest_api="alert/get_alert_level_trend", source_type="nats", is_build_in=False)
    recent.namespaces.add(namespace)
    builtin = _source(name="告警等级趋势", rest_api="alert/get_alert_level_trend", source_type="nats", is_build_in=True)
    builtin.namespaces.add(namespace)
    other_space = _source(name="别的空间趋势", rest_api="alert/get_alert_level_trend", source_type="nats")
    other_space.namespaces.add(other)
    return namespace, recent, builtin


@pytest.mark.django_db
def test_nats_interface_in_query_and_named_namespace_lists_existing_sources(actor):
    namespace, recent, builtin = _nats_trend_sources()
    utterance = "加一个折线图，用 NATS，默认命名空间，接口 alert/get_alert_level_trend"
    placements = [
        {"queries": [{"widget_key": "trend", "query": "alert/get_alert_level_trend", "namespace": "default", "chart_type": "line"}]},
        {"namespace_id": namespace.id, "queries": [{"widget_key": "trend", "query": "alert/get_alert_level_trend", "chart_type": "line"}]},
        {"queries": [{"widget_key": "trend", "query": "alert/get_alert_level_trend", "namespace_id": namespace.id, "chart_type": "line"}]},
        {"queries": [{"widget_key": "trend", "query": "alert/get_alert_level_trend", "namespace": "默认命名空间", "chart_type": "line"}]},
        {"queries": [{"widget_key": "trend", "query": "alert/get_alert_level_trend", "namespace": "bklite", "chart_type": "line"}]},
    ]
    for extra in placements:
        found = _resolve(actor, utterance, {"source_type": "nats", **extra})
        assert found["action"] == "choose", found
        assert {item["id"] for item in found["choices"]} == {recent.id, builtin.id}
        assert {item["name"] for item in found["choices"]} == {"近7日告警等级趋势", "告警等级趋势"}
        assert {item["query"] for item in found["choices"]} == {"alert/get_alert_level_trend"}
        assert DataSourceAPIModel.objects.count() == 3
    without_the_name = "加一个折线图，用 NATS，接口 alert/get_alert_level_trend"
    for namespace_value in ("默认命名空间", "bklite"):
        named_on_query = _resolve(
            actor,
            without_the_name,
            {
                "source_type": "nats",
                "queries": [{"widget_key": "trend", "query": "alert/get_alert_level_trend", "namespace": namespace_value, "chart_type": "line"}],
            },
        )
        assert named_on_query["action"] == "choose", named_on_query
        assert {item["id"] for item in named_on_query["choices"]} == {recent.id, builtin.id}


@pytest.mark.django_db
def test_keyword_search_keeps_the_named_interface_on_real_briefs(actor, monkeypatch):
    namespace, recent, builtin = _nats_trend_sources()
    other_id = DataSourceAPIModel.objects.get(name="别的空间趋势").id
    for index in range(6):
        extra = _source(name=f"NATS告警{index}", rest_api=f"alert/other_{index}", source_type="nats")
        extra.namespaces.add(namespace)
    from django.db.models import Q

    from apps.operation_analysis.services.dashboard_proposal_service import list_visible_briefs, search_briefs

    monkeypatch.setattr(
        "apps.operation_analysis.common.datasource_visibility.expand_datasource_org_query",
        lambda membership, include_all_builtins=False: Q(pk__gt=0),
    )
    briefs = list_visible_briefs(TEAM)
    assert "ns-secret" not in json.dumps(briefs, ensure_ascii=False)
    assert any(item["id"] == recent.id and "默认命名空间" in item["namespaces"] and "bklite" in item["namespaces"] for item in briefs)
    found = search_briefs(
        [{"keyword": "NATS", "purpose": "visualization"}],
        briefs,
        utterance="加一个折线图，用 NATS，默认命名空间，接口 alert/get_alert_level_trend",
    )
    ids = [item["id"] for item in found]
    assert recent.id in ids
    assert builtin.id in ids
    assert other_id not in ids


@pytest.mark.django_db
def test_model_default_is_not_the_default_namespace_without_the_user_name(actor):
    _nats_trend_sources()
    found = _resolve(
        actor,
        "加一个折线图，用 NATS，接口 alert/get_alert_level_trend",
        {"source_type": "nats", "queries": [{"widget_key": "trend", "query": "alert/get_alert_level_trend", "namespace": "default"}]},
    )
    assert found["action"] == "ask", found
    assert "namespace" in found["missing"]
    assert {item["name"] for item in found["choices"]} >= {"默认命名空间", "订单空间"}
    assert DataSourceAPIModel.objects.count() == 3


@pytest.mark.django_db
def test_nats_attaches_only_an_existing_namespace(actor):
    namespace = NameSpace.objects.create(name="订单空间", namespace="orders", account="reader", password="ns-secret", domain="nats.example")
    missing = _resolve(
        actor,
        "接 NATS，接口 orders/list_items",
        {"source_type": "nats", "queries": [{"widget_key": "orders", "rest_api": "orders/list_items", "fields": ["id"]}]},
    )
    assert missing["action"] == "ask"
    assert missing["missing"] == ["namespace"]
    assert any(item["name"] == "订单空间" for item in missing["choices"])
    assert NameSpace.objects.count() == 1
    assert DataSourceAPIModel.objects.count() == 0

    unknown = _resolve(
        actor,
        "用一个没有的空间，接口 orders/list_items",
        {"source_type": "nats", "namespace": "不存在", "queries": [{"widget_key": "orders", "rest_api": "orders/list_items", "fields": ["id"]}]},
    )
    assert unknown["action"] == "ask"
    assert unknown["missing"] == ["namespace"]
    assert NameSpace.objects.count() == 1

    _staged, saved = _confirm(
        actor,
        "挂到订单空间，接口 orders/list_items",
        {
            "source_type": "nats",
            "namespace": "订单空间",
            "queries": [{"widget_key": "orders", "rest_api": "orders/list_items", "chart_type": "single", "fields": ["id"]}],
        },
    )
    assert saved["action"] == "saved"
    assert NameSpace.objects.count() == 1
    source = DataSourceAPIModel.objects.get(pk=saved["widgets"][0]["dataSource"])
    assert list(source.namespaces.values_list("id", flat=True)) == [namespace.id]
    assert source.is_build_in is False


@pytest.mark.django_db
def test_excel_without_a_file_is_not_created(actor):
    asked = _resolve(actor, "导入这张表", {"source_type": "excel", "queries": [{"widget_key": "sheet", "fields": ["id"]}]})
    assert asked["action"] == "ask"
    assert asked["missing"] == ["file"]
    assert "Excel" in asked["message"]
    later = _resolve(actor, "确认", {"source_type": "excel"}, asked["ledger"])
    assert later["action"] != "saved"
    assert DataSourceAPIModel.objects.filter(source_type="excel").count() == 0


@pytest.mark.django_db
def test_source_used_only_by_the_current_saved_dashboard_is_updated(actor):
    _staged, saved = _confirm(actor, "先建一条数据源", _mysql_intent([_sql("cpu", "SELECT cpu FROM host")]))
    original_id = saved["widgets"][0]["dataSource"]
    current = Dashboard.objects.create(
        name="正在编辑",
        groups=[TEAM],
        created_by="testuser",
        view_sets=[{"valueConfig": {"dataSource": original_id}}],
    )
    intent = _mysql_intent([_sql("mem", "SELECT mem FROM host", ["mem"])], fetch_failed_source_id=original_id)
    revised = _resolve(actor, "这条查不到，换成内存", intent, saved["ledger"], editing_dashboard_id=current.id)
    assert revised["action"] == "confirm"
    assert "将修改本轮新建" in revised["message"]
    updated = _resolve(actor, "确认", intent, revised["ledger"])
    assert updated["action"] == "saved"
    assert updated["widgets"][0]["dataSource"] == original_id
    assert DataSourceAPIModel.objects.get(pk=original_id).query_config["sql"] == "SELECT mem FROM host"
    assert DataSourceAPIModel.objects.count() == 1


@pytest.mark.django_db
def test_another_saved_canvas_still_forks_beside_the_current_dashboard(actor, canvas_model):
    _staged, saved = _confirm(actor, "先建一条数据源", _mysql_intent([_sql("cpu", "SELECT cpu FROM host")]))
    original = DataSourceAPIModel.objects.get(pk=saved["widgets"][0]["dataSource"])
    current = Dashboard.objects.create(name="正在编辑", groups=[TEAM], created_by="testuser", view_sets=[])
    view = {"valueConfig": {"dataSource": original.id}}
    canvas_model.objects.create(
        name=f"另一张-{canvas_model.__name__}",
        groups=[TEAM],
        created_by="testuser",
        view_sets=[view] if canvas_model is Dashboard else {"nodes": [view]},
    )
    intent = _mysql_intent([_sql("mem", "SELECT mem FROM host", ["mem"])], fetch_failed_source_id=original.id)
    revised = _resolve(actor, "这条查不到，换成内存", intent, saved["ledger"], editing_dashboard_id=current.id)
    assert revised["action"] == "confirm"
    assert revised["message"] == "这条数据源不能原地修改。确认后在同一连接上另建一条，只配到这次的组件。"
    assert "编辑状态过长" not in revised["message"]
    forked = _resolve(actor, "确认", intent, revised["ledger"], editing_dashboard_id=current.id)
    original.refresh_from_db()
    assert original.query_config["sql"] == "SELECT cpu FROM host"
    assert forked["action"] == "saved"
    assert forked["message"] == "已保存。页面取消只恢复画布，不会撤销这些数据源。"
    assert forked["widgets"][0]["dataSource"] != original.id


def _fork_after_fetch_failure(actor, *, edit_state_too_long=False):
    _staged, saved = _confirm(actor, "先建一条数据源", _mysql_intent([_sql("cpu", "SELECT cpu FROM host")]))
    original = DataSourceAPIModel.objects.get(pk=saved["widgets"][0]["dataSource"])
    Dashboard.objects.create(
        name="可能是当前盘",
        groups=[TEAM],
        created_by="testuser",
        view_sets=[{"valueConfig": {"dataSource": original.id}}],
    )
    intent = _mysql_intent([_sql("mem", "SELECT mem FROM host", ["mem"])], fetch_failed_source_id=original.id)
    extra = {"edit_state_too_long": True} if edit_state_too_long else {}
    revised = _resolve(actor, "这条查不到，换成内存", intent, saved["ledger"], **extra)
    saved_again = _resolve(actor, "确认", intent, revised["ledger"])
    return original, revised, saved_again


@pytest.mark.django_db
def test_too_long_edit_state_explains_why_a_new_source_is_forked(actor):
    original, revised, saved = _fork_after_fetch_failure(actor, edit_state_too_long=True)

    assert revised["action"] == "confirm"
    assert "编辑状态过长" in revised["message"]
    assert "无法确认是不是只有当前" in revised["message"]
    assert "不会修改原来的数据源" in revised["message"]
    assert "另建一条" in revised["message"]
    assert saved["action"] == "saved"
    assert saved["widgets"][0]["dataSource"] != original.id
    assert "新数据源已保存" in saved["message"]
    assert "原来的数据源没有修改" in saved["message"]
    assert "编辑状态过长" in saved["message"]
    assert "已经改好" not in saved["message"]
    assert saved["message"] != "已保存。页面取消只恢复画布，不会撤销这些数据源。"
    original.refresh_from_db()
    assert original.query_config["sql"] == "SELECT cpu FROM host"


@pytest.mark.django_db
def test_missing_dashboard_id_without_too_long_does_not_claim_the_snapshot_is_too_long(actor):
    original, revised, saved = _fork_after_fetch_failure(actor)

    assert revised["action"] == "confirm"
    assert "编辑状态过长" not in revised["message"]
    assert "无法确认是不是只有当前" in revised["message"]
    assert "不会修改原来的数据源" in revised["message"]
    assert "另建一条" in revised["message"]
    assert saved["action"] == "saved"
    assert "新数据源已保存" in saved["message"]
    assert "原来的数据源没有修改" in saved["message"]
    assert "编辑状态过长" not in saved["message"]
    assert "已经改好" not in saved["message"]
    original.refresh_from_db()
    assert original.query_config["sql"] == "SELECT cpu FROM host"


@pytest.mark.django_db
def test_source_used_by_saved_canvas_is_forked(actor, canvas_model):
    _staged, saved = _confirm(actor, "先建一条数据源", _mysql_intent([_sql("cpu", "SELECT cpu FROM host")]))
    original = DataSourceAPIModel.objects.get(pk=saved["widgets"][0]["dataSource"])
    view = {"valueConfig": {"dataSource": original.id}}
    canvas_model.objects.create(
        name=f"引用-{canvas_model.__name__}",
        groups=[TEAM],
        created_by="testuser",
        view_sets=[view] if canvas_model is Dashboard else {"nodes": [view]},
    )
    revised = _resolve(
        actor,
        "这条查不到，换成内存",
        _mysql_intent([_sql("mem", "SELECT mem FROM host", ["mem"])], fetch_failed_source_id=original.id),
        saved["ledger"],
    )
    assert revised["action"] == "confirm"
    assert revised["widgets"] == []
    forked = _resolve(actor, "确认", _mysql_intent([_sql("mem", "SELECT mem FROM host", ["mem"])]), revised["ledger"])

    original.refresh_from_db()
    assert original.query_config["sql"] == "SELECT cpu FROM host"
    assert forked["action"] == "saved"
    assert forked["widgets"][0]["dataSource"] != original.id
    assert DataSourceAPIModel.objects.get(pk=forked["widgets"][0]["dataSource"]).connection_id == original.connection_id
    assert DataConnection.objects.count() == 1


@pytest.mark.django_db
def test_builtin_fetch_failure_forks_instead_of_updating(actor):
    connection = _connection(
        "builtin-fork",
        "mysql",
        {"host": "10.1.1.1", "port": 3306, "database": "ops", "username": "reader", "password": "stored"},
    )
    builtin = _source(
        name="内置负载",
        source_type="mysql",
        connection=connection,
        query_config={"sql": "SELECT cpu FROM host"},
        is_build_in=True,
        groups=[],
    )
    revised = _resolve(actor, "内置这条查不到", _mysql_intent([_sql("mem", "SELECT mem FROM host", ["mem"])], fetch_failed_source_id=builtin.id))
    assert revised["action"] == "confirm"
    forked = _resolve(actor, "确认", _mysql_intent([_sql("mem", "SELECT mem FROM host", ["mem"])]), revised["ledger"])
    builtin.refresh_from_db()
    assert builtin.query_config["sql"] == "SELECT cpu FROM host"
    assert forked["widgets"][0]["dataSource"] != builtin.id


@pytest.mark.django_db
def test_draft_and_topology_do_not_block_editing_a_new_source(actor):
    _staged, saved = _confirm(actor, "先建一条数据源", _mysql_intent([_sql("cpu", "SELECT cpu FROM host")]))
    original_id = saved["widgets"][0]["dataSource"]
    Topology.objects.create(
        name="拓扑不算",
        groups=[TEAM],
        created_by="testuser",
        view_sets=[{"valueConfig": {"dataSource": original_id}}],
    )
    CanvasDraftCheckpoint.objects.create(
        resource_type="dashboard",
        resource_id=1,
        username="testuser",
        payload={"view_sets": [{"valueConfig": {"dataSource": original_id}}]},
    )
    revised = _resolve(
        actor,
        "换成内存",
        _mysql_intent([_sql("mem", "SELECT mem FROM host", ["mem"])], fetch_failed_source_id=original_id),
        saved["ledger"],
    )
    assert revised["action"] == "confirm"
    updated = _resolve(actor, "确认", _mysql_intent([_sql("mem", "SELECT mem FROM host", ["mem"])]), revised["ledger"])
    assert updated["widgets"][0]["dataSource"] == original_id
    assert DataSourceAPIModel.objects.get(pk=original_id).query_config["sql"] == "SELECT mem FROM host"
    assert DataSourceAPIModel.objects.count() == 1


_LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "dashboard-origin-tests",
    }
}


@pytest.mark.django_db
def test_later_confirmation_uses_this_conversation_when_the_ledger_is_omitted(actor):
    from django.core.cache import cache
    from django.test import override_settings

    intent = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")])
    with override_settings(CACHES=_LOCMEM):
        cache.clear()
        staged = _resolve(actor, "准备新建数据源", intent, conversation_key="conv-a")
        assert staged["action"] == "confirm"
        assert SECRET not in json.dumps(list(getattr(cache, "_cache", {}).values()), default=str)

        other_conversation = _resolve(actor, "确认", intent, ledger="", conversation_key="conv-b")
        assert other_conversation["action"] == "ask"
        assert "没有待确认" in other_conversation["message"]
        assert DataSourceAPIModel.objects.count() == 0

        other_team = _resolve(actor, "确认", intent, ledger="", team_id=TEAM + 1, conversation_key="conv-a")
        assert other_team["action"] != "saved"
        assert DataSourceAPIModel.objects.count() == 0

        saved = _resolve(actor, "确认", intent, ledger="", conversation_key="conv-a")
        assert saved["action"] == "saved"
        source_id = saved["widgets"][0]["dataSource"]
        revised = _resolve(
            actor,
            "换成内存",
            _mysql_intent([_sql("mem", "SELECT mem FROM host", ["mem"])], fetch_failed_source_id=source_id),
            ledger="",
            conversation_key="conv-a",
        )
        assert revised["action"] == "confirm"
        assert "将修改本轮新建" in revised["message"]

        disk = _mysql_intent([_sql("disk", "SELECT disk FROM host")])
        without_key = _resolve(actor, "再新建一条数据源", disk)
        dropped = _resolve(actor, "确认", disk, ledger="")
        assert dropped["action"] == "ask"
        assert DataSourceAPIModel.objects.count() == 1
        kept = _resolve(actor, "确认", disk, without_key["ledger"])
        assert kept["action"] == "saved"

        third = _mysql_intent([_sql("net", "SELECT net FROM host")])
        cancelled_plan = _resolve(actor, "准备新建第三条数据源", third, conversation_key="conv-c")
        assert cancelled_plan["action"] == "confirm"
        cancelled = _resolve(actor, "取消", third, ledger="", conversation_key="conv-c")
        assert cancelled["action"] == "cancelled"
        replay = _resolve(actor, "确认", third, ledger="", conversation_key="conv-c")
        assert replay["action"] != "saved"
        assert DataSourceAPIModel.objects.count() == 2

        fourth = _mysql_intent([_sql("io", "SELECT io FROM host")])
        staged_bad = _resolve(actor, "准备新建第四条数据源", fourth, conversation_key="conv-d")
        assert staged_bad["action"] == "confirm"
        saved_bad = _resolve(actor, "确认", fourth, ledger="not-a-ledger", conversation_key="conv-d")
        assert saved_bad["action"] == "saved"
        assert DataSourceAPIModel.objects.count() == 3
        cache.clear()


@pytest.mark.django_db
def test_conversation_state_wins_over_an_older_valid_ledger(actor):
    from django.core.cache import cache
    from django.test import override_settings

    older_intent = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")])
    newer_intent = _mysql_intent([_sql("mem", "SELECT mem FROM host", ["mem"])])
    with override_settings(CACHES=_LOCMEM):
        cache.clear()
        older = _resolve(actor, "先准备新建旧的数据源", older_intent, conversation_key="conv-a")
        assert older["action"] == "confirm"
        newer = _resolve(actor, "换成新建的较新数据源", newer_intent, conversation_key="conv-a")
        assert newer["action"] == "confirm"

        saved = _resolve(actor, "确认", newer_intent, ledger=older["ledger"], conversation_key="conv-a")
        assert saved["action"] == "saved"
        assert DataSourceAPIModel.objects.get(pk=saved["widgets"][0]["dataSource"]).query_config["sql"] == "SELECT mem FROM host"
        assert SECRET not in saved["message"]

        cancel_intent = _mysql_intent([_sql("disk", "SELECT disk FROM host")])
        staged = _resolve(actor, "准备新建一条待取消的数据源", cancel_intent, conversation_key="conv-b")
        cancelled = _resolve(actor, "取消", cancel_intent, conversation_key="conv-b")
        assert cancelled["action"] == "cancelled"
        replay = _resolve(actor, "确认", cancel_intent, ledger=staged["ledger"], conversation_key="conv-b")
        assert replay["action"] != "saved"
        assert DataSourceAPIModel.objects.count() == 1

        solo = _resolve(actor, "没有会话键也要新建数据源", cancel_intent)
        assert solo["action"] == "confirm"
        kept = _resolve(actor, "确认", cancel_intent, solo["ledger"])
        assert kept["action"] == "saved"
        assert DataSourceAPIModel.objects.get(pk=kept["widgets"][0]["dataSource"]).query_config["sql"] == "SELECT disk FROM host"

        expired = _resolve(actor, "缓存清空后仍要新建数据源", older_intent, conversation_key="conv-e")
        assert expired["action"] == "confirm"
        cache.clear()
        missed = _resolve(actor, "确认", older_intent, ledger=expired["ledger"], conversation_key="conv-e")
        assert missed["action"] != "saved"
        cache.clear()


@pytest.mark.django_db
def test_cancel_or_save_failure_does_not_bind_the_widget(actor):
    intent = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")])
    staged = _resolve(actor, "准备新建数据源", intent)
    cancelled = _resolve(actor, "取消", intent, staged["ledger"])
    assert cancelled["action"] == "cancelled"
    assert cancelled["widgets"] == []
    assert DataSourceAPIModel.objects.count() == 0
    replay = _resolve(actor, "确认", intent, cancelled["ledger"])
    assert replay["action"] != "saved"
    assert DataSourceAPIModel.objects.count() == 0


@pytest.mark.django_db
def test_cancelling_a_canvas_datasource_task_clears_the_origin_goal(actor):
    intent = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")])
    staged = _resolve(
        actor,
        "给当前仪表盘新建数据源并做成图表",
        intent,
        canvas_id="7",
        surface="dashboard",
        task_seq=3,
    )
    assert staged["goal"]
    assert staged["canvasId"] == "7"
    assert staged["taskSeq"] == 3
    cancelled = _resolve(
        actor,
        "取消",
        intent,
        staged["ledger"],
        canvas_id="7",
        surface="dashboard",
        task_seq=3,
    )
    assert cancelled["action"] == "cancelled"
    assert cancelled["goal"] == ""
    assert cancelled["surface"] == ""
    assert cancelled["canvasId"] == ""
    assert cancelled["taskSeq"] is None

    stopped_stage = _resolve(
        actor,
        "给当前仪表盘新建数据源并做成图表",
        intent,
        canvas_id="7",
        surface="dashboard",
        task_seq=4,
        conversation_key="conv-stop-origin",
    )
    assert stopped_stage["goal"]
    stopped = _resolve(
        actor,
        "停止",
        intent,
        stopped_stage["ledger"],
        canvas_id="7",
        surface="dashboard",
        task_seq=4,
        conversation_key="conv-stop-origin",
    )
    assert stopped["action"] == "cancelled"
    assert stopped["goal"] == ""
    assert stopped["surface"] == ""
    assert stopped["canvasId"] == ""
    assert stopped["taskSeq"] is None

    actor.is_superuser = False
    actor.permission = {}
    denied_stage = _resolve(actor, "再新建一次数据源", intent)
    denied = _resolve(actor, "确认", intent, denied_stage["ledger"])
    assert denied["action"] == "save_failed"
    assert denied["widgets"] == []
    assert denied["message"].strip()
    assert SECRET not in denied["message"]
    assert DataSourceAPIModel.objects.count() == 0
    assert DataConnection.objects.count() == 0


@pytest.mark.django_db
def test_planner_stop_clears_the_origin_ledger_without_prepare_or_origin_tools(actor):
    from django.core.cache import cache
    from django.test import override_settings

    from apps.operation_analysis.services.analysis_ai_harness import (
        ToolExecutionPlan,
        ToolExecutionStep,
        ensure_dashboard_prepare_follows_search,
        remember_analysis_turn,
    )
    from apps.operation_analysis.services.dashboard_datasource_acquisition import _load_ledger, _recall_origin_state

    locmem = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "origin-planner-stop"}}
    intent = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")])
    conversation = "conv-planner-stop-ledger"
    names = {
        "search_data_sources",
        "prepare_dashboard_proposal",
        "request_user_choice",
        "resolve_dashboard_data_origin",
    }
    config = {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {
                "username": actor.username,
                "domain": actor.domain,
                "team_id": TEAM,
                "include_children": False,
            },
            "user_message": "停止",
            "extra_config": {
                "dashboard_canvas": {
                    "dashboardId": "7",
                    "mode": "edit",
                    "widgets": [],
                    "canvasRevision": 1,
                    "sessionEpoch": "e1",
                    "requestTurn": 2,
                }
            },
            "_analysis_request_token": "req-stop",
        }
    }
    with override_settings(CACHES=locmem):
        cache.clear()
        staged = _resolve(
            actor,
            "给当前仪表盘新建数据源并做成图表",
            intent,
            canvas_id="7",
            surface="dashboard",
            task_seq=3,
            conversation_key=conversation,
        )
        assert staged["goal"] == "create_then_canvas"
        token = _recall_origin_state(conversation, actor, TEAM)
        assert token
        loaded = _load_ledger(token, actor, TEAM)
        assert loaded["goal"] == "create_then_canvas"
        assert loaded["surface"] == "dashboard"
        assert loaded["canvasId"] == "7"
        assert loaded["taskSeq"] == 3
        remember_analysis_turn(
            conversation,
            {"username": actor.username, "team_id": TEAM},
            {
                "intent": "build",
                "instruction": "给当前仪表盘新建数据源并做成图表",
                "awaiting": True,
                "surface": "dashboard",
                "targetId": "7",
                "taskSeq": 3,
            },
        )
        plan = ToolExecutionPlan(goal="停止", steps=[ToolExecutionStep(objective="停止", tools=["prepare_dashboard_proposal"])])
        gated = ensure_dashboard_prepare_follows_search(plan, names, max_steps=4, user_message="停止", on_canvas=True, config=config)
        tools = [tool for step in gated.steps for tool in step.tools]
        assert "prepare_dashboard_proposal" not in tools
        assert "resolve_dashboard_data_origin" not in tools
        cleared_token = _recall_origin_state(conversation, actor, TEAM)
        cleared = _load_ledger(cleared_token, actor, TEAM)
        assert cleared["goal"] == ""
        assert cleared["surface"] == ""
        assert cleared["canvasId"] == ""
        assert cleared["taskSeq"] is None
        nxt = _resolve(actor, "继续看看", intent, conversation_key=conversation)
        assert nxt["goal"] == ""
        assert nxt["surface"] == ""
        assert nxt["canvasId"] == ""
        assert nxt["taskSeq"] is None
        cache.clear()


@pytest.mark.django_db
def test_cancelling_the_canvas_keeps_the_saved_source(actor):
    _staged, saved = _confirm(actor, "建一条订单数据源", _mysql_intent([_sql("cpu", "SELECT cpu FROM host")]))
    source_id = saved["widgets"][0]["dataSource"]
    connection_id = saved["connections"][0]["id"]
    dashboard = Dashboard.objects.create(
        name="编辑中的盘",
        groups=[TEAM],
        created_by="testuser",
        view_sets=[{"valueConfig": {"dataSource": source_id}}],
    )
    dashboard.view_sets = []
    dashboard.save(update_fields=["view_sets"])

    assert DataSourceAPIModel.objects.filter(pk=source_id).exists()
    assert DataConnection.objects.filter(pk=connection_id).exists()


def _minimal_line(source_id):
    return {"schemaVersion": "1.0", "layout": [{"valueConfig": {"chartType": "line", "dataSource": source_id}}], "filters": []}


@pytest.mark.django_db
def test_visible_briefs_carry_address_path_and_index_without_secrets(actor, monkeypatch):
    from django.db.models import Q

    from apps.operation_analysis.services.dashboard_proposal_service import list_visible_briefs, origin_decision

    password = "db-secret-must-stay-out"
    connection = _connection(
        "app",
        "postgresql",
        {"host": "db.local", "port": 5432, "database": "app", "username": "reader", "password": password},
    )
    orders = _source(name="订单表", source_type="postgresql", connection=connection, query_config={"sql": "select id from orders"}, chart_type=["line"])
    _source(name="用户表", source_type="postgresql", connection=connection, query_config={"sql": "select id from users"}, chart_type=["line"])
    first_rest = _source(
        name="告警甲",
        source_type="rest_api",
        connection_overrides={"path": "/api/alerts/trend"},
        connection_config={"base_url": "http://alerts.example"},
        chart_type=["line"],
    )
    _source(
        name="告警乙",
        source_type="rest_api",
        connection_overrides={"path": "/api/alerts/trend"},
        connection_config={"base_url": "http://alerts.example"},
        chart_type=["line"],
    )
    first_index = _source(
        name="日志甲",
        source_type="elasticsearch",
        connection_overrides={"index": "logs-alert"},
        query_config={"body": {"query": {"match_all": {}}}},
        chart_type=["line"],
    )
    _source(
        name="日志乙",
        source_type="elasticsearch",
        connection_overrides={"index": "logs-alert"},
        query_config={"body": {"query": {"match_all": {}}}},
        chart_type=["line"],
    )
    monkeypatch.setattr(
        "apps.operation_analysis.common.datasource_visibility.expand_datasource_org_query",
        lambda membership, include_all_builtins=False: Q(pk__gt=0),
    )
    briefs = list_visible_briefs(TEAM)
    encoded = json.dumps(briefs, ensure_ascii=False)
    assert password not in encoded
    assert "reader" not in encoded
    by_id = {item["id"]: item for item in briefs}
    assert by_id[orders.id]["address"] == "db.local:5432/app"
    assert by_id[first_rest.id]["query"] == "/api/alerts/trend"
    assert by_id[first_index.id]["index"] == "logs-alert"
    vague = "用 PostgreSQL 的数据加一个表格"
    assert origin_decision(vague, vague, briefs)["status"] == "vague"
    for utterance, source_id in (
        ("用 db.local:5432/app 加一个表格", orders.id),
        ("用 /api/alerts/trend 加一个折线图", first_rest.id),
        ('用 logs-alert 的查询 {"match_all":{}} 加一个折线图', first_index.id),
    ):
        blocked = prepare_dashboard_proposal(_minimal_line(source_id), briefs, utterance=utterance)
        assert blocked["reason"] == "awaiting_choice", utterance
        assert "proposal" not in blocked


@pytest.mark.django_db
def test_one_matching_nats_source_is_reused(actor):
    namespace = NameSpace.objects.create(name="默认命名空间", namespace="bklite", account="reader", password="ns-secret", domain="nats.example")
    only = _source(name="告警等级趋势", rest_api="alert/get_alert_level_trend", source_type="nats", is_build_in=True)
    only.namespaces.add(namespace)
    found = _resolve(
        actor,
        "加一个折线图，用 NATS，默认命名空间，接口 alert/get_alert_level_trend",
        {"source_type": "nats", "namespace": "默认命名空间", "queries": [{"rest_api": "alert/get_alert_level_trend", "chart_type": "line"}]},
    )
    assert found["action"] == "reuse", found
    assert found["widgets"][0]["dataSource"] == only.id


@pytest.mark.django_db
def test_model_selected_source_id_does_not_count_before_the_user_chooses(actor):
    _namespace, recent, builtin = _nats_trend_sources()
    utterance = "加一个折线图，用 NATS，默认命名空间，接口 alert/get_alert_level_trend"
    found = _resolve(
        actor,
        utterance,
        {
            "source_type": "nats",
            "namespace": "默认命名空间",
            "selected_source_id": builtin.id,
            "queries": [{"widget_key": "trend", "rest_api": "alert/get_alert_level_trend", "chart_type": "line"}],
        },
    )
    assert found["action"] == "choose", found
    assert found["widgets"] == []
    assert {item["id"] for item in found["choices"]} == {recent.id, builtin.id}
    assert DataSourceAPIModel.objects.count() == 3


@pytest.mark.django_db
def test_vague_request_configures_several_related_sources_without_asking(actor):
    _namespace, recent, builtin = _nats_trend_sources()
    intent = {
        "source_type": "nats",
        "namespace": "默认命名空间",
        "selected_source_id": builtin.id,
        "queries": [{"widget_key": "trend", "rest_api": "alert/get_alert_level_trend", "chart_type": "line"}],
    }
    for utterance in ("搭建一个监控主机实例、状态、告警的仪表盘", "用 PostgreSQL 的数据加一个表格"):
        found = _resolve(actor, utterance, intent)
        assert found["action"] == "configure", found
        assert found["widgets"] == []
        assert {item["id"] for item in found["choices"]} == {recent.id, builtin.id}
        assert DataSourceAPIModel.objects.count() == 3

    offered = _resolve(actor, "按这个地址 10.1.1.1:3306 和查询 SELECT cpu FROM host 搭盘", _mysql_intent([_sql("cpu", "SELECT cpu FROM host")]))
    assert offered["action"] == "offer", offered
    after_offer = _resolve(actor, "用 PostgreSQL 的数据加一个表格", intent, offered["ledger"])
    assert after_offer["action"] == "configure", after_offer
    assert {item["id"] for item in after_offer["choices"]} == {recent.id, builtin.id}


@pytest.mark.django_db
def test_several_sources_list_name_and_query_until_one_is_chosen(actor):
    first = _source(
        name="负载一",
        source_type="prometheus",
        connection_config={"url": "http://10.11.73.15:9090", "auth_type": "none"},
        params=[{"name": "query", "type": "string", "value": "up"}],
        chart_type=["line"],
    )
    second = _source(
        name="负载二",
        source_type="prometheus",
        connection_config={"url": "http://10.11.73.15:9090/", "auth_type": "none"},
        params=[{"name": "query", "type": "string", "value": "node_load1"}],
        chart_type=["line"],
    )
    intent = {
        "source_type": "prometheus",
        "address": "http://10.11.73.15:9090",
        "queries": [{"widget_key": "load", "query": "node_cpu", "chart_type": "line"}],
    }
    listed = _resolve(actor, "用 http://10.11.73.15:9090 画负载", intent)
    assert listed["action"] == "choose"
    assert listed["widgets"] == []
    assert {(item["name"], item["query"]) for item in listed["choices"]} == {("负载一", "up"), ("负载二", "node_load1")}
    assert DataSourceAPIModel.objects.count() == 2

    chosen = _resolve(actor, "用负载二", {**intent, "selected_source_id": second.id})
    assert chosen["action"] == "reuse"
    assert chosen["widgets"][0]["dataSource"] == second.id
    assert first.id != chosen["widgets"][0]["dataSource"]


@pytest.mark.django_db
def test_several_express_matches_wait_even_when_the_wording_misses_the_stored_query(actor):
    connection = _connection(
        "orders",
        "mysql",
        {"host": "10.1.1.1", "port": 3306, "database": "ops", "username": "reader", "password": "stored"},
    )
    first = _source(name="订单甲", source_type="mysql", connection=connection, query_config={"sql": "SELECT cpu FROM host"})
    second = _source(name="订单乙", source_type="mysql", connection=connection, query_config={"sql": "SELECT cpu FROM host"})
    intent = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")])
    found = _resolve(actor, "SELECT memory FROM host 放到 10.9.9.9", intent)
    assert found["action"] == "choose", found
    assert found["widgets"] == []
    assert "没有该数据源" not in found["message"]
    assert "要新增" not in found["message"]
    assert {item["id"] for item in found["choices"]} == {first.id, second.id}
    assert DataSourceAPIModel.objects.count() == 2


@pytest.mark.django_db
def test_explicit_new_source_discloses_reusable_ones_first(actor):
    connection = _connection(
        "orders",
        "mysql",
        {"host": "10.1.1.1", "port": 3306, "database": "ops", "username": "reader", "password": "stored"},
    )
    existing = _source(name="可复用订单", source_type="mysql", connection=connection, query_config={"sql": "SELECT cpu FROM host"})
    intent = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")], force_new=True)
    disclosed = _resolve(actor, "单独建一条数据源", intent)
    assert disclosed["action"] == "disclose"
    assert disclosed["choices"][0]["name"] == existing.name
    assert "SELECT cpu FROM host" in disclosed["choices"][0]["query"]
    assert DataSourceAPIModel.objects.count() == 1

    staged = _resolve(actor, "仍然要新建", intent, disclosed["ledger"])
    assert staged["action"] == "confirm"
    saved = _resolve(actor, "确认", intent, staged["ledger"])
    assert saved["action"] == "saved"
    assert saved["widgets"][0]["dataSource"] != existing.id
    existing.refresh_from_db()
    assert existing.query_config["sql"] == "SELECT cpu FROM host"
    assert DataConnection.objects.count() == 1


@pytest.mark.django_db
def test_missing_pieces_are_asked_without_guessing(actor):
    no_password = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")], password="")
    asked = _resolve(actor, "连这台库 10.1.1.1:3306", no_password)
    assert asked["action"] == "offer", asked
    assert asked["missing"] == []
    assert "没有该数据源" in asked["message"]
    assert DataSourceAPIModel.objects.count() == 0
    agreed = _resolve(actor, "新增", no_password, asked["ledger"])
    assert agreed["action"] == "ask", agreed
    assert agreed["missing"] == ["password"]

    no_sql = _mysql_intent([{"widget_key": "cpu", "chart_type": "single", "fields": ["cpu"]}])
    asked = _resolve(actor, "连这台库 10.1.1.1:3306，但没说 SQL", no_sql)
    assert asked["missing"] == ["sql"]

    no_host = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")])
    no_host["address"] = {}
    asked = _resolve(actor, "查 CPU，SQL 是 SELECT cpu FROM host", no_host)
    assert "host" in asked["missing"]
    assert "port" in asked["missing"]
    assert "password" not in asked["missing"]


@pytest.mark.django_db
def test_catalog_includes_the_displayable_query(actor):
    connection = _connection(
        "orders",
        "mysql",
        {"host": "10.1.1.1", "port": 3306, "database": "ops", "username": "reader", "password": SECRET},
    )
    source = _source(name="订单", source_type="mysql", connection=connection, query_config={"sql": "SELECT cpu FROM host"})
    brief = brief_from_source(
        {
            "id": source.id,
            "name": source.name,
            "desc": source.desc,
            "tags": [],
            "chart_type": source.chart_type,
            "params": source.params,
            "field_schema": source.field_schema,
            "rest_api": source.rest_api,
            "source_type": source.source_type,
            "query_config": source.query_config,
            "connection_overrides": source.connection_overrides,
        }
    )
    assert brief["query"] == "SELECT cpu FROM host"
    assert SECRET not in json.dumps(brief, ensure_ascii=False)


def test_bound_origin_facts_describe_the_source_without_secrets(actor):
    from apps.operation_analysis.services.dashboard_datasource_acquisition import bound_origin_facts
    from apps.operation_analysis.services.data_connection.config_crypto import encrypt_connection_config

    postgres = _connection(
        "pg-origin",
        "postgresql",
        encrypt_connection_config({"host": "localhost", "port": 5432, "database": "bk_lite", "username": "reader", "password": SECRET}),
    )
    source = _source(
        name="叠加图验收",
        source_type="postgresql",
        connection=postgres,
        connection_overrides={"database": "other_db"},
        query_config={"sql": "SELECT month FROM oa_accept_overlay_chart"},
    )
    hidden = _source(name="别的组织", source_type="postgresql", connection=postgres, groups=[99], query_config={"sql": "SELECT secret FROM hidden"})
    prometheus = _source(
        name="prom-origin",
        source_type="prometheus",
        connection_config={"url": "http://127.0.0.1:9090", "password": SECRET},
        params=[{"name": "query", "value": "up"}],
    )
    rest = _connection(
        "rest-origin",
        "rest_api",
        encrypt_connection_config({"base_url": "https://api.example.com", "password": SECRET}),
    )
    rest_source = _source(
        name="rest-origin",
        source_type="rest_api",
        connection=rest,
        connection_overrides={"path": "/orders"},
    )
    elastic = _connection(
        "es-origin",
        "elasticsearch",
        encrypt_connection_config({"url": "http://es.internal:9200", "password": SECRET}),
    )
    elastic_source = _source(
        name="es-origin",
        source_type="elasticsearch",
        connection=elastic,
        connection_overrides={"index": "logs"},
        query_config={"body": {"query": {"match_all": {}}}},
    )
    namespace = NameSpace.objects.create(name="订单空间", namespace="orders", account="reader", password=SECRET, domain="nats.example")
    nats = _source(name="nats-origin", desc="按区域汇总的销售额", source_type="nats", rest_api="orders.list")
    nats.namespaces.add(namespace)
    facts = bound_origin_facts([source.id, hidden.id, prometheus.id, rest_source.id, elastic_source.id, nats.id], [TEAM])

    assert [item.pop("name") for item in facts] == [s.name for s in (source, prometheus, rest_source, elastic_source, nats)]
    assert facts[-1].pop("desc") == nats.desc
    assert facts == [
        {
            "id": source.id,
            "source_type": "postgresql",
            "address": "localhost:5432/other_db",
            "sql": "SELECT month FROM oa_accept_overlay_chart",
        },
        {"id": prometheus.id, "source_type": "prometheus", "address": "http://127.0.0.1:9090"},
        {"id": rest_source.id, "source_type": "rest_api", "address": "https://api.example.com", "path": "/orders"},
        {
            "id": elastic_source.id,
            "source_type": "elasticsearch",
            "address": "http://es.internal:9200",
            "index": "logs",
            "body": '{"query":{"match_all":{}}}',
        },
        {"id": nats.id, "source_type": "nats", "rest_api": "orders.list", "namespaces": ["订单空间", "orders"]},
    ]
    rendered = json.dumps(facts, ensure_ascii=False)
    assert SECRET not in rendered
    assert "hidden" not in rendered
    assert "up" not in rendered


@pytest.mark.django_db
def test_agreeing_after_the_offer_previews_the_save_and_confirmation_saves(actor):
    intent = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")])
    offered = _resolve(actor, "按这个地址 10.1.1.1:3306 和查询 SELECT cpu FROM host 搭盘", intent)
    assert offered["action"] == "offer"
    blocked = _resolve(actor, "确认", intent, offered["ledger"])
    assert blocked["action"] == "ask", blocked
    assert "没有待确认" in blocked["message"]
    assert DataSourceAPIModel.objects.count() == 0
    agreed = _resolve(actor, "同意", intent, offered["ledger"])
    assert agreed["action"] == "confirm", agreed
    assert agreed["widgets"] == []
    assert agreed["preview"]["organization"] == TEAM
    assert agreed["preview"]["sources"][0]["name"]
    assert "name" not in agreed["missing"]
    assert DataSourceAPIModel.objects.count() == 0
    saved = _resolve(actor, "确认", intent, agreed["ledger"])
    assert saved["action"] == "saved"
    row = DataSourceAPIModel.objects.get(pk=saved["widgets"][0]["dataSource"])
    assert row.groups == [TEAM]
    assert list(row.tag.all()) == []


@pytest.mark.django_db
def test_exact_same_source_can_be_kept_when_the_user_still_says_use_existing(actor):
    connection = _connection(
        "orders",
        "mysql",
        {"host": "10.1.1.1", "port": 3306, "database": "ops", "username": "reader", "password": "stored"},
    )
    existing = _source(name="可复用订单", source_type="mysql", connection=connection, query_config={"sql": "SELECT cpu FROM host"})
    intent = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")], force_new=True)
    disclosed = _resolve(actor, "单独建一条数据源", intent)
    assert disclosed["action"] == "disclose", disclosed
    assert disclosed["choices"][0]["id"] == existing.id
    assert "完全相同" in disclosed["message"]
    kept = _resolve(actor, "用已有的", intent, disclosed["ledger"])
    assert kept["action"] == "reuse", kept
    assert kept["widgets"][0]["dataSource"] == existing.id
    assert DataSourceAPIModel.objects.count() == 1
    assert DataConnection.objects.count() == 1


@pytest.mark.django_db
def test_missing_port_is_asked_before_claiming_the_source_is_absent(actor):
    intent = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")])
    intent["address"] = {"host": "10.1.1.1", "database": "ops"}
    asked = _resolve(actor, "用 10.1.1.1 的 ops 库，SQL 是 SELECT cpu FROM host", intent)
    assert asked["action"] == "ask", asked
    assert asked["missing"] == ["port"]
    assert "没有该数据源" not in asked["message"]
    assert "要新增" not in asked["message"]
    assert "3306" not in json.dumps(asked, ensure_ascii=False)
    assert asked["preview"] is None
    assert DataConnection.objects.count() == 0


@pytest.mark.django_db
def test_add_without_source_facts_keeps_asking_until_the_facts_arrive(actor):
    asked = _resolve(actor, "新增数据源", {})
    assert asked["action"] == "ask", asked
    assert asked["missing"] == ["source_type"]
    assert "没有该数据源" not in asked["message"]
    partial = {
        "source_type": "mysql",
        "address": {"host": "10.1.1.1", "database": "ops"},
        "username": "reader",
        "password": SECRET,
        "queries": [{"widget_key": "cpu", "sql": "SELECT cpu FROM host", "chart_type": "single"}],
    }
    later = _resolve(actor, "主机 10.1.1.1，库 ops，SQL 是 SELECT cpu FROM host", partial, asked["ledger"])
    assert later["action"] == "ask", later
    assert later["missing"] == ["port"]
    assert "没有该数据源" not in later["message"]
    complete = {
        **partial,
        "address": {"host": "10.1.1.1", "port": 3306, "database": "ops"},
    }
    ready = _resolve(actor, "端口 3306", complete, later["ledger"])
    assert ready["action"] == "confirm", ready
    assert ready["preview"]["organization"] == TEAM
    assert DataSourceAPIModel.objects.count() == 0


@pytest.mark.django_db
def test_vague_dashboard_does_not_ask_for_a_source_type(actor):
    utterance = "搭建一个监控主机实例、状态、告警的仪表盘"
    first = _resolve(actor, utterance, {})
    assert first["action"] == "search", first
    assert first["missing"] == []
    assert first["widgets"] == []
    assert "数据源类型" not in first["message"]
    again = _resolve(actor, utterance, {"source_type": "mysql"}, first["ledger"])
    assert again["action"] == "search", again
    assert again["missing"] == []
    typed = _resolve(actor, "用 PostgreSQL 的数据加一个表格", {"source_type": "postgresql"})
    assert typed["action"] == "search", typed
    assert DataSourceAPIModel.objects.count() == 0


@pytest.mark.django_db
def test_new_source_keeps_the_requested_chart_sql_fields_and_skips_unspecified_options(actor):
    from apps.system_mgmt.models.network_white_list import NetworkWhiteList
    from apps.system_mgmt.utils.network_whitelist_cache import invalidate_network_whitelist_cache

    star = _mysql_intent([{"widget_key": "all", "sql": "SELECT * FROM host", "chart_type": "single"}])
    _staged, saved_star = _confirm(actor, "新建一条数据源", star)
    star_row = DataSourceAPIModel.objects.get(pk=saved_star["widgets"][0]["dataSource"])
    assert star_row.chart_type == ["single"]
    assert star_row.field_schema == []
    assert list(star_row.tag.all()) == []
    star_config = decrypt_connection_config(star_row.connection.config)
    assert star_config["port"] == 3306
    assert set(star_config) == {"host", "port", "database", "username", "password"}

    named = _mysql_intent([{"widget_key": "cpu", "sql": "SELECT cpu, mem FROM host", "chart_type": "single"}])
    preview, saved_named = _confirm(actor, "再建一条数据源", named)
    named_row = DataSourceAPIModel.objects.get(pk=saved_named["widgets"][0]["dataSource"])
    assert named_row.chart_type == ["single"]
    assert [item["key"] for item in named_row.field_schema] == ["cpu", "mem"]
    assert preview["preview"]["organization"] == TEAM
    assert preview["preview"]["sources"][0]["chart_type"] == ["single"]
    assert "line" not in named_row.chart_type

    rest = {
        "source_type": "rest_api",
        "address": {"base_url": "http://10.2.2.2"},
        "queries": [{"widget_key": "orders", "path": "/orders", "chart_type": "single"}],
    }
    _rest_preview, saved_rest = _confirm(actor, "新建一条数据源", rest)
    rest_row = DataSourceAPIModel.objects.get(pk=saved_rest["widgets"][0]["dataSource"])
    assert rest_row.chart_type == ["single"]
    assert rest_row.connection_overrides == {"path": "/orders"}
    rest_config = decrypt_connection_config(rest_row.connection.config)
    assert "method" not in rest_config
    assert "timeout" not in rest_config

    NetworkWhiteList.objects.create(network="10.11.73.0/24", enabled=True)
    invalidate_network_whitelist_cache()
    prometheus = {
        "source_type": "prometheus",
        "address": "http://10.11.73.15:9090",
        "queries": [{"widget_key": "load", "query": "node_load1", "chart_type": "gauge"}],
    }
    _prom_preview, saved_prom = _confirm(actor, "新建一条数据源", prometheus)
    prom_row = DataSourceAPIModel.objects.get(pk=saved_prom["widgets"][0]["dataSource"])
    assert prom_row.chart_type == ["gauge"]
    _assert_prometheus_params_match_manual_defaults(prom_row.params)
    assert prom_row.query_config in ({}, None)


@pytest.mark.django_db
def test_adding_a_chart_is_not_a_request_to_create_a_datasource(actor):
    intent = {"source_type": "mysql", "queries": [{"widget_key": "trend", "chart_type": "line"}]}
    for utterance in ("新增一个折线图", "再新增一个表格组件", "新增一个用于展示主机状态的折线图", "这个数据源新增一个折线图"):
        found = _resolve(actor, utterance, intent)
        assert found["action"] == "search", found
        assert found["missing"] == []
        assert "地址" not in found["message"]
        assert "端口" not in found["message"]
        assert "SQL" not in found["message"]
    filled = _mysql_intent([_sql("trend", "SELECT cpu FROM host", fields=["cpu"])])
    filled["queries"][0]["chart_type"] = "line"
    offered = _resolve(actor, "新增一个折线图", filled)
    assert offered["action"] == "search", offered
    assert "要新增" not in offered["message"]
    assert DataSourceAPIModel.objects.count() == 0


@pytest.mark.django_db
def test_model_filled_origin_does_not_pull_a_vague_request_into_adding(actor):
    utterance = "搭建一个监控主机实例、状态、告警的仪表盘"
    sql_only = {
        "source_type": "mysql",
        "queries": [{"widget_key": "cpu", "sql": "SELECT cpu FROM host", "chart_type": "line"}],
    }
    missing_address = _resolve(actor, utterance, sql_only)
    assert missing_address["action"] == "search", missing_address
    assert "地址" not in missing_address["message"]
    assert "要新增" not in missing_address["message"]

    offered = _resolve(actor, utterance, _mysql_intent([_sql("cpu", "SELECT cpu FROM host")]))
    assert offered["action"] == "search", offered
    assert "要新增" not in offered["message"]
    assert offered["preview"] is None

    query_only = {"queries": [{"widget_key": "load", "query": "node_load1", "chart_type": "line"}]}
    missing_type = _resolve(actor, utterance, query_only)
    assert missing_type["action"] == "search", missing_type
    assert missing_type["missing"] == []
    assert "数据源类型" not in missing_type["message"]
    assert DataSourceAPIModel.objects.count() == 0


@pytest.mark.django_db
def test_plain_word_pairs_are_not_treated_as_a_datasource_address(actor):
    filled = _mysql_intent([_sql("rank", "SELECT cpu FROM host")])
    for utterance in ("展示 top/N 排名的仪表盘", "做一个 CPU/Memory 的仪表盘"):
        found = _resolve(actor, utterance, {})
        assert found["action"] == "search", found
        assert found["missing"] == []
        assert "数据源类型" not in found["message"]
        stuffed = _resolve(actor, utterance, filled)
        assert stuffed["action"] == "search", stuffed
        assert "要新增" not in stuffed["message"]
        assert "地址" not in stuffed["message"]
    assert DataSourceAPIModel.objects.count() == 0


@pytest.mark.django_db
def test_unspecified_auth_is_not_stored_for_prometheus_or_elasticsearch(actor):
    from apps.system_mgmt.models.network_white_list import NetworkWhiteList
    from apps.system_mgmt.utils.network_whitelist_cache import invalidate_network_whitelist_cache

    NetworkWhiteList.objects.create(network="10.11.73.0/24", enabled=True)
    invalidate_network_whitelist_cache()
    prometheus = {
        "source_type": "prometheus",
        "address": "http://10.11.73.15:9090",
        "queries": [{"widget_key": "load", "query": "node_load1", "chart_type": "gauge"}],
    }
    _preview, saved_prom = _confirm(actor, "新建一条数据源", prometheus)
    prom_row = DataSourceAPIModel.objects.get(pk=saved_prom["widgets"][0]["dataSource"])
    assert "auth_type" not in (prom_row.connection_config or {})

    elastic = {
        "source_type": "elasticsearch",
        "address": {"url": "http://10.11.73.16:9200", "index": "logs"},
        "queries": [{"widget_key": "all", "body": {"size": 1, "query": {"match_all": {}}}, "chart_type": "single"}],
    }
    _elastic_preview, saved_elastic = _confirm(actor, "再建一条数据源", elastic)
    assert saved_elastic["action"] == "saved", saved_elastic
    elastic_row = DataSourceAPIModel.objects.get(pk=saved_elastic["widgets"][0]["dataSource"])
    elastic_config = decrypt_connection_config(elastic_row.connection.config)
    assert "auth_type" not in elastic_config
    assert elastic_config["url"].startswith("http://10.11.73.16:9200")
    assert elastic_config["index"] == "logs"


@pytest.mark.django_db
def test_explicit_create_follows_the_object_and_the_previous_question(actor):
    filled = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")])
    for utterance in ("新增一个主机状态", "新建一个告警趋势", "新增", "新建"):
        found = _resolve(actor, utterance, filled)
        assert found["action"] == "search", found
        assert found["preview"] is None
        assert "要新增" not in found["message"]
        assert DataSourceAPIModel.objects.count() == 0

    named = _resolve(actor, "新增一条数据源", filled)
    assert named["action"] == "confirm", named
    assert named["widgets"] == []
    linked = _resolve(actor, "新建一个连接", filled)
    assert linked["action"] == "confirm", linked
    mysql = _resolve(actor, "帮我新增一个 MySQL 数据源", filled)
    assert mysql["action"] == "confirm", mysql
    assert DataSourceAPIModel.objects.count() == 0

    offered = _resolve(actor, "按这个地址 10.1.1.1:3306 和查询 SELECT cpu FROM host 搭盘", filled)
    assert offered["action"] == "offer", offered
    assert "要新增吗" in offered["message"]
    for answer in ("新增", "要", "好的"):
        again = _resolve(actor, "按这个地址 10.1.1.1:3306 和查询 SELECT cpu FROM host 搭盘", filled)
        agreed = _resolve(actor, answer, filled, again["ledger"])
        assert agreed["action"] == "confirm", agreed
        assert agreed["widgets"] == []
    alone = _resolve(actor, "要", filled)
    assert alone["action"] == "search", alone
    assert DataSourceAPIModel.objects.count() == 0


@pytest.mark.django_db
def test_restated_separate_create_after_disclosure_does_not_reuse(actor):
    connection = _connection(
        "orders",
        "mysql",
        {"host": "10.1.1.1", "port": 3306, "database": "ops", "username": "reader", "password": "stored"},
    )
    existing = _source(name="可复用订单", source_type="mysql", connection=connection, query_config={"sql": "SELECT cpu FROM host"})
    intent = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")])
    disclosed = _resolve(actor, "单独建一条数据源", intent)
    assert disclosed["action"] == "disclose", disclosed
    for utterance in ("另建一条", "单独建一条", "单独建", "仍然要新建", "新建", "新增", "单独新建"):
        again = _resolve(actor, utterance, intent, disclosed["ledger"])
        assert again["action"] == "confirm", again
        assert again["widgets"] == []
        assert DataSourceAPIModel.objects.count() == 1
    kept = _resolve(actor, "用已有的", intent, disclosed["ledger"])
    assert kept["action"] == "reuse", kept
    assert kept["widgets"][0]["dataSource"] == existing.id


@pytest.mark.django_db
def test_empty_search_records_the_add_question(actor):
    from django.core.cache import cache
    from django.test import override_settings

    from apps.operation_analysis.services.dashboard_datasource_acquisition import note_unusable_datasource_search

    vague = "搭建一个监控主机实例、状态、告警的仪表盘"
    filled = _mysql_intent([_sql("cpu", "SELECT cpu FROM host")])
    with override_settings(CACHES=_LOCMEM):
        cache.clear()
        searched = _resolve(actor, vague, {}, conversation_key="conv-miss")
        assert searched["action"] == "search", searched
        untouched = _resolve(actor, "新增", {}, searched["ledger"])
        assert untouched["action"] == "search", untouched

        def ask(utterance, intent):
            note_unusable_datasource_search(actor=actor, team_id=TEAM, ledger=searched["ledger"], conversation_key="conv-miss")
            return _resolve(actor, utterance, intent, ledger="ignored", conversation_key="conv-miss")

        for utterance in ("新增", "是的，新增", "要"):
            asked = ask(utterance, {})
            assert asked["action"] == "ask", asked
            assert asked["missing"] == ["source_type"]
            assert "数据源类型" in asked["message"]
            assert "要新增" not in asked["message"]
        spoken = "新增，用 10.1.1.1:3306 的 ops 库，SQL 是 SELECT cpu FROM host"
        agreed = ask(spoken, filled)
        assert agreed["action"] == "confirm", agreed
        assert "要新增" not in agreed["message"]
        assert agreed["widgets"] == []
        assert DataSourceAPIModel.objects.count() == 0
        cache.clear()


_MYSQL_SPOKEN = "新增一个 MySQL 数据源，地址 127.0.0.1:3306，数据库 oa_accept，用户名 accept，SQL：" + _AMOUNT_SQL


def _amount_query(**extra):
    return {"widget_key": "amount", "sql": _AMOUNT_SQL, "chart_type": "single", **extra}


@pytest.mark.django_db
def test_mysql_address_shapes_keep_a_stated_port(actor):
    source = _empty_metric_source("MySQL测试", "mysql", 3306)
    shapes = [
        {"source_type": "mysql", "address": "127.0.0.1:3306", "database": "oa_accept", "username": "accept", "queries": [_amount_query()]},
        {"source_type": "mysql", "address": "127.0.0.1", "port": "3306", "database": "oa_accept", "username": "accept", "queries": [_amount_query()]},
        {
            "source_type": "mysql",
            "address": "127.0.0.1:3306",
            "port": 3306,
            "database": "oa_accept",
            "username": "accept",
            "queries": [_amount_query()],
        },
        {
            "source_type": "mysql",
            "host": "127.0.0.1",
            "port": 3306,
            "queries": [_amount_query(database="oa_accept", user="accept")],
        },
        {
            "source_type": "mysql",
            "address": {"host": "127.0.0.1", "port": 3306, "database": "oa_accept"},
            "username": "accept",
            "queries": [_amount_query()],
        },
        {
            "source_type": "mysql",
            "address": "127.0.0.1:3306/oa_accept",
            "username": "accept",
            "queries": [_amount_query()],
        },
    ]
    for intent in shapes:
        found = _resolve(actor, _MYSQL_SPOKEN, intent)
        assert found["action"] == "disclose", found
        assert found["missing"] == []
        assert found["choices"][0]["id"] == source.id
        assert found["choices"][0]["name"] == "MySQL测试"
        assert "port" not in found["missing"]

    postgres = _empty_metric_source("PostgreSQL测试", "postgresql", 5432)
    spoken_pg = "新增一个 PostgreSQL 数据源，地址 127.0.0.1:5432，数据库 oa_accept，用户名 accept，SQL：" + _AMOUNT_SQL
    found_pg = _resolve(
        actor,
        spoken_pg,
        {"source_type": "postgresql", "address": "127.0.0.1:5432", "database": "oa_accept", "username": "accept", "queries": [_amount_query()]},
    )
    assert found_pg["action"] == "disclose", found_pg
    assert found_pg["missing"] == []
    assert found_pg["choices"][0]["id"] == postgres.id
    assert found_pg["choices"][0]["name"] == "PostgreSQL测试"


@pytest.mark.django_db
def test_string_host_port_reaches_confirm_and_a_missing_port_is_still_asked(actor):
    spoken = "新增一个 MySQL 数据源，地址 10.2.2.2:3306，数据库 app，用户名 reader，SQL：SELECT cpu FROM host"
    intent = {
        "source_type": "mysql",
        "address": "10.2.2.2:3306",
        "database": "app",
        "username": "reader",
        "password": SECRET,
        "queries": [_sql("cpu", "SELECT cpu FROM host")],
    }
    staged = _resolve(actor, spoken, intent)
    assert staged["action"] == "confirm", staged
    assert staged["preview"]["connections"][0]["address"] == "10.2.2.2:3306/app"
    assert staged["preview"]["connections"][0]["username"] == "reader"
    other_user = _sql("cpu", "SELECT cpu FROM host")
    other_user["user"] = "other"
    preferred = _resolve(actor, spoken, {**intent, "queries": [other_user]})
    assert preferred["action"] == "confirm", preferred
    assert preferred["preview"]["connections"][0]["username"] == "reader"
    query = _sql("cpu", "SELECT id FROM events")
    query["user"] = "accept"
    query["database"] = "events"
    from_query = _resolve(
        actor,
        "新增一个 MySQL 数据源，地址 10.4.4.4:3306，数据库 events，用户名 accept，SQL：SELECT id FROM events",
        {"source_type": "mysql", "address": "10.4.4.4:3306", "password": SECRET, "queries": [query]},
    )
    assert from_query["action"] == "confirm", from_query
    assert from_query["preview"]["connections"][0]["address"] == "10.4.4.4:3306/events"
    assert from_query["preview"]["connections"][0]["username"] == "accept"
    assert DataSourceAPIModel.objects.count() == 0

    missing_port = _resolve(
        actor,
        "用 10.1.1.1 的 ops 库，SQL 是 SELECT cpu FROM host",
        {
            "source_type": "mysql",
            "address": "10.1.1.1",
            "database": "ops",
            "username": "reader",
            "password": SECRET,
            "queries": [_sql("cpu", "SELECT cpu FROM host")],
        },
    )
    assert missing_port["action"] == "ask", missing_port
    assert missing_port["missing"] == ["port"]
    assert "3306" not in missing_port["message"]
    assert "5432" not in missing_port["message"]


@pytest.mark.django_db
def test_named_type_and_chart_override_model_parameters(actor):
    NameSpace.objects.create(name="默认命名空间", namespace="bklite", account="reader", password="ns-secret", domain="nats.example")
    spoken = "新增一个 NATS 数据源，默认命名空间，接口 demo/not_exists_probe，加一个折线图"
    found = _resolve(
        actor,
        spoken,
        {
            "source_type": "rest_api",
            "queries": [
                {"widget_key": "one", "chart_type": "single", "path": "/wrong"},
                {"widget_key": "two", "chart_type": "line", "path": "/wrong"},
                {"widget_key": "three", "chart_type": "bar", "path": "/wrong"},
            ],
        },
    )
    assert found["action"] == "confirm", found
    assert found["missing"] == []
    source = found["preview"]["sources"][0]
    assert source["source_type"] == "nats"
    assert source["chart_type"] == ["line"]
    assert "demo/not_exists_probe" in source["query"]
    assert DataSourceAPIModel.objects.count() == 0

    corrected = _resolve(actor, "我要的是折线图", {"source_type": "NATS"}, found["ledger"])
    assert corrected["action"] == "confirm", corrected
    assert corrected["missing"] == []
    assert corrected["preview"]["sources"][0]["source_type"] == "nats"
    assert corrected["preview"]["sources"][0]["chart_type"] == ["line"]
    assert "demo/not_exists_probe" in corrected["preview"]["sources"][0]["query"]
    assert "数据源类型" not in corrected["message"]


@pytest.mark.django_db
def test_follow_up_keeps_mysql_facts_already_given(actor):
    spoken = "新增一个 MySQL 数据源，地址 10.9.9.9:3306，数据库 ops，用户名 reader，SQL：SELECT cpu FROM host"
    asked = _resolve(
        actor,
        spoken,
        {
            "source_type": "MySQL",
            "address": "10.9.9.9:3306",
            "database": "ops",
            "username": "reader",
            "queries": [{"widget_key": "cpu", "sql": "SELECT cpu FROM host"}],
        },
    )
    assert asked["action"] == "ask", asked
    assert asked["missing"] == ["password"]
    assert DataSourceAPIModel.objects.count() == 0

    staged = _resolve(actor, "密码是 " + SECRET, {"password": SECRET}, asked["ledger"])
    assert staged["action"] == "confirm", staged
    assert staged["preview"]["connections"][0]["address"] == "10.9.9.9:3306/ops"
    assert staged["preview"]["connections"][0]["username"] == "reader"
    assert "SELECT cpu FROM host" in staged["preview"]["sources"][0]["query"]
    assert DataSourceAPIModel.objects.count() == 0

    saved = _resolve(actor, "是", {}, staged["ledger"])
    assert saved["action"] == "saved", saved
    row = DataSourceAPIModel.objects.get()
    config = decrypt_connection_config(row.connection.config)
    assert config["host"] == "10.9.9.9"
    assert config["port"] == 3306
    assert config["database"] == "ops"


@pytest.mark.django_db
def test_confirm_turn_saves_when_only_the_choice_reply_is_yes(actor, monkeypatch):
    from django.core.cache import cache
    from django.test import override_settings

    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import apply_dashboard_origin_turn

    NameSpace.objects.create(name="默认命名空间", namespace="bklite", account="reader", password="ns-secret", domain="nats.example")
    spoken = "新增一个 NATS 数据源，默认命名空间，接口 demo/not_exists_probe，加一个折线图"

    def bridge(method, **kwargs):
        assert method == "resolve_dashboard_data_origin"
        return _resolve(
            actor,
            kwargs.get("utterance") or "",
            kwargs.get("intent") or {},
            ledger=kwargs.get("ledger") or "",
            conversation_key=kwargs.get("conversation_key") or "",
        )

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", bridge)

    class Request:
        def __init__(self, current):
            self.graph_user_message = spoken
            self.user_message = spoken
            self.extra_config = {"choice_reply_text": current}

    def config_for(current):
        request = Request(current)
        return {
            "configurable": {
                "caller_identity": {
                    "username": actor.username,
                    "domain": actor.domain,
                    "team_id": TEAM,
                    "include_children": False,
                },
                "conversation_key": "conv-confirm-turn",
                "graph_request": request,
                "user_message": spoken,
            }
        }

    with override_settings(CACHES=_LOCMEM):
        cache.clear()
        staged = apply_dashboard_origin_turn(config_for(spoken))
        assert staged["action"] == "confirm", staged
        assert staged["preview"]["sources"][0]["chart_type"] == ["line"]
        assert DataSourceAPIModel.objects.count() == 0

        saved = apply_dashboard_origin_turn(config_for("是"))
        assert saved["action"] == "saved", saved
        assert DataSourceAPIModel.objects.get().source_type == "nats"


def test_origin_turn_strips_prepare_until_the_plan_is_saved():
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import origin_turn_plan_tools

    assert origin_turn_plan_tools([["prepare_dashboard_proposal"]], "confirm") == [["resolve_dashboard_data_origin"]]
    assert origin_turn_plan_tools([["search_data_sources"]], "saved") == [
        ["resolve_dashboard_data_origin"],
        ["search_data_sources"],
        ["prepare_dashboard_proposal"],
    ]
    assert origin_turn_plan_tools([["resolve_dashboard_data_origin"], ["prepare_dashboard_proposal"]], "saved") == [
        ["resolve_dashboard_data_origin"],
        ["prepare_dashboard_proposal"],
    ]
    assert origin_turn_plan_tools(
        [["describe_screen_capability", "prepare_screen_proposal"]],
        "saved",
        prepare_tool="prepare_screen_proposal",
    ) == [
        ["resolve_dashboard_data_origin"],
        ["describe_screen_capability"],
        ["describe_screen_capability", "prepare_screen_proposal"],
    ]


def pytest_generate_tests(metafunc):
    if "canvas_model" in metafunc.fixturenames:
        metafunc.parametrize("canvas_model", [Dashboard, Screen, Report])
