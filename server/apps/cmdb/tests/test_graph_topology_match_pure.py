import pytest

from apps.cmdb.graph.falkordb import FalkorDBClient
from apps.cmdb.graph.neo4j import Neo4jClient
from apps.core.exceptions.base_app_exception import BaseAppException


@pytest.mark.parametrize("client_type", [Neo4jClient, FalkorDBClient])
@pytest.mark.parametrize(
    ("dst", "where_clause"),
    [
        (False, "WHERE 1=1 AND ID(v0) = $iv0st_id"),
        (True, "WHERE 1=1 AND ID(v2) = $iv2st_id"),
    ],
)
def test_configured_topology_match_preserves_query(client_type, dst, where_clause):
    client = client_type.__new__(client_type)
    edges = [
        {"self_obj": "host", "target_obj": "rack", "assoc": "linked"},
        {"self_obj": "rack", "target_obj": "site", "assoc": "placed"},
    ]
    client.get_topo_config = lambda: {"host": {"src": edges, "dst": edges}}

    expected = (
        "MATCH p=(v0:instance {model_id: 'host'})"
        "-[:linked]->(v1:instance {model_id: 'rack'})"
        "-[:placed]->(v2:instance {model_id: 'site'})\n"
        f"{where_clause}\nRETURN p"
    )
    assert client.convert_to_cypher_match(":instance", "host", "AND ID(n) = $inst_id", dst=dst) == expected


def test_falkordb_topology_rejects_invalid_config_relation():
    client = FalkorDBClient.__new__(FalkorDBClient)
    client.get_topo_config = lambda: {"host": {"dst": [{"self_obj": "host", "target_obj": "rack", "assoc": "linked) RETURN n"}]}}

    with pytest.raises(BaseAppException):
        client.convert_to_cypher_match(":instance", "host", "", dst=True)
