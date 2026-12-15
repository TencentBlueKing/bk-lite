from apps.operation_analysis.services.datasource_preview.base import ConnectorError
from apps.operation_analysis.services.datasource_preview.prometheus import PrometheusConnectorExecutor
from apps.operation_analysis.services.datasource_preview.prometheus_template import substitute_promql


def test_substitute_declared_token_and_typed_token():
    query = 'rate(node_cpu_seconds_total{job=~"$job$",instance=~"$instance:string$"}[$interval$])'
    rendered = substitute_promql(
        query,
        {"job": "node", "instance": "10.0.0.11:9100", "interval": "5m"},
    )
    assert rendered == 'rate(node_cpu_seconds_total{job=~"node",instance=~"10.0.0.11:9100"}[5m])'


def test_substitute_keeps_dots_and_escapes_quotes():
    rendered = substitute_promql('up{instance=~"$instance$"}', {"instance": '10.0.0.1"a'})
    assert rendered == 'up{instance=~"10.0.0.1\\"a"}'


def test_blank_value_stays_blank_and_unknown_token_stays():
    assert substitute_promql('up{job=~"$job$"}', {"job": ""}) == 'up{job=~""}'
    assert substitute_promql('up{job=~"$job$"}', {}) == 'up{job=~"$job$"}'
    assert substitute_promql('up{room=~"$room$"}', {"job": "node"}) == 'up{room=~"$room$"}'


def test_escape_and_non_identifier_names_match_widget_title_tokens():
    assert substitute_promql(r'up{job=~"\$job$"}', {"job": "node"}) == 'up{job=~"$job$"}'
    assert substitute_promql('up{job=~"$node-job$"}', {"node-job": "node"}) == 'up{job=~"node"}'
    assert substitute_promql('up{job=~"$主机$"}', {"主机": "web"}) == 'up{job=~"web"}'
    assert substitute_promql('up{job=~"$job:nope$"}', {"job": "node"}) == 'up{job=~"$job:nope$"}'


def test_non_scalar_and_query_token_are_left_alone():
    params = {"time_range": ["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"], "query": "up"}
    assert substitute_promql("up[$time_range$] $query$", params) == "up[$time_range$] $query$"


class _Client:
    def __init__(self):
        self.queries = []

    def query(self, connection_config, query, time=None):
        self.queries.append(query)
        return {"data": {"result": []}}


def test_execute_substitutes_before_instant_query():
    client = _Client()
    executor = PrometheusConnectorExecutor(client=client)
    executor.execute(
        {},
        {"query": 'up{job=~"$job$"}', "query_type": "instant", "job": "node"},
    )
    assert client.queries == ['up{job=~"node"}']


class _RangeClient:
    def __init__(self, fail=None):
        self.queries = []
        self.fail = fail

    def query_range(self, connection_config, query, start, end, step):
        self.queries.append(query)
        if query == self.fail:
            raise ConnectorError("prometheus down", code="prometheus_request_failed", status_code=502)
        if "device" in query:
            return {
                "data": {
                    "result": [
                        {"metric": {"device": "vda"}, "values": [[1, "2"]]},
                        {"metric": {"device": "vdb"}, "values": [[1, "3"]]},
                    ]
                }
            }
        return {"data": {"result": [{"metric": {"__name__": "used"}, "values": [[1, "4"]]}]}}


def test_query_array_is_one_execute_and_isolates_a_failed_row():
    client = _RangeClient(fail="total")
    result = PrometheusConnectorExecutor(client=client).execute(
        {},
        {
            "query_type": "range",
            "time_range": ["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"],
            "step": "30s",
            "job": "node",
            "query": [
                {"legend": "已用", "query": 'used{job=~"$job$"}'},
                {"legend": "总量", "query": "total"},
            ],
        },
    )
    assert sorted(client.queries) == ["total", 'used{job=~"node"}']
    assert result.data == [
        {"name": 1, "value": "4", "series": "已用"},
    ]
    assert result.warnings == ["总量：prometheus down"]


def test_one_query_uses_legend_as_series_field():
    client = _RangeClient()
    result = PrometheusConnectorExecutor(client=client).execute(
        {},
        {
            "query_type": "range",
            "time_range": ["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"],
            "query": [{"legend": "已用", "query": "used"}],
        },
    )
    assert result.data == [
        {"name": 1, "value": "4", "series": "已用"},
    ]


def test_query_array_keeps_labels_when_one_row_returns_many_series():
    client = _RangeClient()
    result = PrometheusConnectorExecutor(client=client).execute(
        {},
        {
            "query_type": "range",
            "time_range": ["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"],
            "query": [
                {"legend": "磁盘", "query": "device"},
                {"legend": "已用", "query": "used"},
            ],
        },
    )
    assert result.data == [
        {"name": 1, "value": "2", "series": '磁盘 {device="vda"}', "device": "vda"},
        {"name": 1, "value": "3", "series": '磁盘 {device="vdb"}', "device": "vdb"},
        {"name": 1, "value": "4", "series": "已用"},
    ]


def test_legend_token_is_replaced_per_series():
    client = _RangeClient()
    result = PrometheusConnectorExecutor(client=client).execute(
        {},
        {
            "query_type": "range",
            "time_range": ["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"],
            "query": [{"legend": "{{device}}_读取", "query": "device"}],
        },
    )
    assert result.data == [
        {"name": 1, "value": "2", "series": "vda_读取", "device": "vda"},
        {"name": 1, "value": "3", "series": "vdb_读取", "device": "vdb"},
    ]
