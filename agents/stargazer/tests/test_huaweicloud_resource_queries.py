import ast
from functools import wraps
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

SOURCE = (
    Path(__file__).resolve().parents[1]
    / "common/cmp/cloud_apis/resource_apis/cw_huaweicloud.py"
)


class Request:
    def __init__(self, **values):
        self.__dict__.update(values)


class CloudTypes:
    def __getattr__(self, name):
        return SimpleNamespace(value=name)


class ConnectionException(Exception):
    pass


class RequestTimeoutException(Exception):
    pass


class ServiceResponseException(Exception):
    pass


def load_driver():
    tree = ast.parse(SOURCE.read_text())
    selected = [
        node
        for node in tree.body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef))
        and node.name in ("Huaweicloud", "exception_handler", "_sdk_request", "_query_resource")
    ]
    namespace = {
        node.id: Request
        for node in ast.walk(ast.Module(body=selected, type_ignores=[]))
        if isinstance(node, ast.Name) and node.id[0].isupper()
    }
    namespace.update(
        PublicCloudManage=object,
        CloudResourceType=CloudTypes(),
        wraps=wraps,
        exceptions=SimpleNamespace(
            ConnectionException=ConnectionException,
            RequestTimeoutException=RequestTimeoutException,
            ServiceResponseException=ServiceResponseException,
        ),
        success=lambda data=None: {"result": True, "data": data},
        fail=lambda message=None: {"result": False, "message": message},
        format_resource=lambda kind, rows, region, project: [
            kind,
            rows,
            region,
            project,
        ],
        logger=Mock(),
    )
    exec(  # noqa: S102
        compile(ast.Module(body=selected, type_ignores=[]), str(SOURCE), "exec"),
        namespace,
    )
    return namespace


@pytest.mark.parametrize(
    "method,args,operation,resource,key,error,global_credentials,single",
    [
        (
            "list_projects",
            (),
            "keystone_list_auth_projects",
            "PROJECT",
            "projects",
            "项目列表获取失败",
            True,
            False,
        ),
        (
            "list_instance_types",
            (),
            "list_flavors",
            "INSTANCE_TYPE",
            "flavors",
            "规格列表获取失败",
            False,
            False,
        ),
        (
            "get_vpc_detail",
            ("vpc-1",),
            "show_vpc",
            "VPC",
            "vpc",
            "VPC详情获取失败",
            False,
            True,
        ),
        (
            "get_route_table_spec",
            ("rt-1",),
            "show_route_table",
            "LOAD_BALANCER",
            None,
            "查询路由表详情",
            False,
            True,
        ),
    ],
)
@pytest.mark.parametrize("mode", ["ok", "http", "connection", "timeout", "service"])
def test_query_contract(
    method, args, operation, resource, key, error, global_credentials, single, mode
):
    namespace = load_driver()
    driver = object.__new__(namespace["Huaweicloud"])
    driver.region_id = "cn-test-1"
    driver.project_id = "project-1"
    driver.global_credentials = object()
    calls = []
    payload = {key: {"id": "resource-1"} if single else [{"id": "resource-1"}]}
    if key is None:
        payload = {"id": "resource-1"}

    class Client:
        def __getattr__(self, name):
            def request(value):
                calls.append(("sdk", name, dict(value.__dict__)))
                if mode in ("connection", "timeout", "service"):
                    raise {
                        "connection": ConnectionException,
                        "timeout": RequestTimeoutException,
                        "service": ServiceResponseException,
                    }[mode]("fake error")
                return SimpleNamespace(
                    status_code=400 if mode == "http" else 200,
                    to_str=lambda: "HTTP error",
                    to_dict=lambda: payload,
                )

            return request

    def get_client(client_class, region_class, **kwargs):
        calls.append(("client", kwargs))
        return Client()

    driver.get_client = get_client
    result = getattr(driver, method)(*args)
    assert [call[0] for call in calls] == ["client", "sdk"]
    assert calls[1][1] == operation
    assert ("credentials" in calls[0][1]) is global_credentials
    if global_credentials:
        assert calls[0][1]["credentials"] is driver.global_credentials
    if mode == "ok":
        rows = [payload] if key is None else payload[key]
        if single and key is not None:
            rows = [rows]
        assert result == {
            "result": True,
            "data": [resource, rows, "cn-test-1", "project-1"],
        }
        namespace["logger"].error.assert_not_called()
    else:
        assert result == {"result": False, "message": error}
        namespace["logger"].error.assert_called_once()
        if mode == "http":
            namespace["logger"].error.assert_called_with("HTTP error")
        else:
            namespace["logger"].exception.assert_called_once()


def test_rating_uses_global_credentials_and_billing_region():
    namespace = load_driver()
    driver = object.__new__(namespace["Huaweicloud"])
    driver.project_id = "project-1"
    driver.region_id = "cn-test-1"
    driver.global_credentials = object()
    driver.get_client = Mock()
    rate = driver.get_client.return_value.list_on_demand_resource_ratings
    rate.return_value.status_code = 200
    rate.return_value.to_dict.return_value = {
        "product_rating_results": [{"id": "1", "official_website_amount": 3}]
    }
    assert driver.get_spec_price(spec="test") == {"result": True, "data": 3}
    assert driver.get_client.call_args.kwargs == {
        "credentials": driver.global_credentials,
        "region_id": "cn-north-1",
    }
    assert rate.call_args.args[0].body.product_infos[0].region == "cn-test-1"


def test_client_construction_error_uses_original_route_operation_name():
    namespace = load_driver()
    driver = object.__new__(namespace["Huaweicloud"])
    driver.get_client = Mock(side_effect=RequestTimeoutException())
    assert driver.modify_route_table("route-1") == {
        "result": False,
        "message": "修改路由表属性失败",
    }
    namespace["logger"].error.assert_called_once_with("modify_route_table：响应超时")


@pytest.mark.parametrize("name", ["_query_resource", "_sdk_request"])
def test_unknown_query_name_does_not_create_a_client(name):
    namespace = load_driver()
    driver = object.__new__(namespace["Huaweicloud"])
    driver.name = name
    driver.get_client = Mock()
    assert driver() == {"result": True, "data": []}
    driver.get_client.assert_not_called()


@pytest.mark.parametrize("load", [False, True])
def test_vm_queries_preserve_period_type_series_and_failure_order(load):
    from datetime import datetime

    from common.cmp.cloud_apis.resource_apis.cw_huaweicloud import Huaweicloud

    driver = Huaweicloud.__new__(Huaweicloud)
    query = driver.get_load_monitor_data if load else driver.get_monitor_data
    start = datetime(2026, 4, 1) if load else "2026-04-01 00:00:00"
    params = dict(resourceId=["vm", "vm"] if load else "vm,vm", StartTime=start, EndTime=start)
    points = [[1, "3.25"], [2, 0]]
    driver.monitor_data = Mock(return_value={"result": True, "data": points})
    result = query(**params)
    expected = ["cpu_usage", "mem_usedPercent"]
    if load:
        expected.append("load_average5")
    assert [c.kwargs["MetricName"] for c in driver.monitor_data.call_args_list] == expected
    assert all(c.kwargs["Period"] == (300 if load else "300") for c in driver.monitor_data.call_args_list)
    series = result["data"]["vm"]
    assert series["cpu_data"] == series["memory_data"] == ([3.25, 0.0] if load else points)
    assert series["load_data" if load else "disk_data"] == ([3.25, 0.0] if load else [])

    driver.monitor_data = Mock(side_effect=[{"result": True, "data": points}, {"result": False}])
    assert query(**params) == {"result": False, "message": "内存监控信息获取失败"}
    assert driver.monitor_data.call_count == 2
