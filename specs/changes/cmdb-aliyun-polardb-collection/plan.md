# 阿里云 PolarDB 配置采集 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans。按任务顺序实现。不要提交，除非用户要求。

**Goal:** 现有阿里云账号采集任务发现 PolarDB 集群，写入新模型 `aliyun_polardb`，不改 RDS PostgreSQL。

**Architecture:** Stargazer 用 PolarDB `DescribeDBClusters` 拉集群并格式化为与其它阿里云子资源相同的扁平字段；CMDB 阿里云账号插件增加 `aliyun_polardb_info_gauge` 映射。数字空值走 `optional_int`。

**Tech Stack:** `alibabacloud_polardb20170801`；现有 Aliyun 输入与 `AliyunAccountCollectionPlugin`。

规格：`specs/changes/cmdb-aliyun-polardb-collection/spec.md`

---

## 文件边界

| 文件 | 职责 |
|---|---|
| `agents/stargazer/pyproject.toml` | 增加 PolarDB tea SDK |
| `agents/stargazer/plugins/inputs/aliyun/aliyun_info.py` | 客户端、`list_polardb`、`format_aliyun_polardb`、挂进全量清单 |
| `agents/stargazer/tests/test_aliyun_collection_pure.py` | 清单分页、引擎原值、空规格、产品失败隔离 |
| `server/apps/cmdb/collection/plugins/community/cloud/aliyun.py` | 指标名与字段映射 |
| `server/apps/cmdb/collection/constants.py` | `ALIYUN_COLLECT_CLUSTER` |
| `server/apps/cmdb/services/app_topo_layer.py` | 应用服务层 |
| `server/apps/cmdb/services/application_resource_overview.py` | 应用资源视图 |
| `server/apps/cmdb/tests/test_application_connect_dependency_model_config.py` | connect 白名单 |
| `server/apps/cmdb/support-files/model_config.xlsx` | 模型与 `application connect` 种子 |
| `server/apps/cmdb/language/zh-Hans.yaml`、`en.yaml` | 模型与字段文案 |
| `server/apps/cmdb/support-files/plugins_doc/aliyun.md`、`aliyun.en.md`、`aliyun_account.md`、`aliyun_account.en.md` | 采集说明 |
| `server/apps/cmdb/tests/test_aliyun_collection_service.py` | 入库：空 CPU / 到期时间 |
| `server/apps/cmdb/tests/test_app_topo_layer.py` | 层级断言 |
| `server/apps/cmdb/tests/e2e/utils/model_reflection.py` | schema 目录别名 |

不改 `aliyun_pgsql` 清单，不接监控 Exporter，不改 CMP `cw_aliyun.py`（当前账号采集入口是 `plugins/inputs/aliyun`）。

---

## Task 1: 格式化 PolarDB 集群行

**Files:**
- Modify: `agents/stargazer/plugins/inputs/aliyun/aliyun_info.py`
- Test: `agents/stargazer/tests/test_aliyun_collection_pure.py`

- [ ] **Step 1: 写失败测试**

在 `test_aliyun_collection_pure.py` 增加：

```python
def test_polardb_pg_cluster_maps_cluster_id_and_engine():
    actual = Aliyun.format_aliyun_polardb(
        [
            {
                "DBClusterId": "pc-testpg",
                "DBClusterDescription": "order-pg",
                "RegionId": "cn-hangzhou",
                "ZoneId": "cn-hangzhou-i",
                "VpcId": "vpc-test",
                "DBType": "PostgreSQL",
                "DBVersion": "14",
                "DBClusterStatus": "Running",
                "DBNodeClass": "polar.pg.x4.large",
                "DBNodeNumber": 2,
                "CpuCores": "4",
                "MemorySize": "16384",
                "StorageType": "HighPerformance",
                "StorageSpace": 50,
                "DBClusterNetworkType": "VPC",
                "LockMode": "Unlock",
                "PayType": "Prepaid",
                "ServerlessType": None,
                "CreateTime": "2020-08-14T05:58:42Z",
                "ExpireTime": "2020-11-14T16:00:00Z",
            }
        ]
    )[0]
    assert actual["resource_id"] == "pc-testpg"
    assert actual["resource_name"] == "order-pg"
    assert actual["engine"] == "PostgreSQL"
    assert actual["version"] == "14"
    assert actual["status"] == "Running"
    assert actual["class"] == "polar.pg.x4.large"
    assert actual["node_count"] == 2
    assert actual["cpu"] == 4
    assert actual["memory_mb"] == 16384
    assert actual["storage_gb"] == 50
    assert actual["charge_type"] == "Prepaid"
    assert actual["serverless_type"] == ""


def test_polardb_serverless_missing_spec_still_formats():
    actual = Aliyun.format_aliyun_polardb(
        [
            {
                "DBClusterId": "pc-serverless",
                "DBType": "PostgreSQL",
                "DBClusterStatus": "Running",
                "PayType": "Postpaid",
                "ServerlessType": "AgileServerless",
            }
        ]
    )[0]
    assert actual["resource_id"] == "pc-serverless"
    assert actual["resource_name"] == "pc-serverless"
    assert actual["class"] == ""
    assert actual["cpu"] == 0
    assert actual["memory_mb"] == 0
    assert actual["storage_gb"] == 0
    assert actual["node_count"] == 0
    assert actual["serverless_type"] == "AgileServerless"
    assert actual["expire_time"] == ""
```

- [ ] **Step 2: 跑测试确认失败**

```bash
cd agents/stargazer && PYTHONPATH=. uv run pytest tests/test_aliyun_collection_pure.py::test_polardb_pg_cluster_maps_cluster_id_and_engine tests/test_aliyun_collection_pure.py::test_polardb_serverless_missing_spec_still_formats -q
```

Expected: `format_aliyun_polardb` 不存在或断言失败。

- [ ] **Step 3: 最小实现**

在 `Aliyun` 上增加 `format_aliyun_polardb`，字段按 spec 映射。空数字用与 Kafka 相同的「缺省 0」逻辑（可复用模块内已有 `_kafka_first` 或写 PolarDB 专用 helper，不要对空串 `int("")`）。时间走现有 `utc_to_dts`。无描述时 `resource_name = DBClusterId`。挂进 `format_funcs["aliyun_polardb"]`。

- [ ] **Step 4: 跑测试确认通过**

同一条 pytest 命令，Expected: 2 passed。

---

## Task 2: 列表分页与产品失败

**Files:**
- Modify: `agents/stargazer/pyproject.toml`（`aliyun` extra 增加 `alibabacloud_polardb20170801`，版本以 `uv add` 当时解析为准）
- Modify: `agents/stargazer/plugins/inputs/aliyun/aliyun_info.py`
- Test: `agents/stargazer/tests/test_aliyun_collection_pure.py`

- [ ] **Step 1: 写失败测试**

```python
def test_list_polardb_pages_until_empty_and_keeps_pg_and_mysql():
    plugin = Aliyun.__new__(Aliyun)
    plugin.RegionId, plugin.custom_endpoint, plugin.collection_task_id = "cn-hangzhou", None, "audit"
    plugin._overlay_service_tags = Mock()
    pages = [
        [{"DBClusterId": "pc-mysql", "DBType": "MySQL"}],
        [{"DBClusterId": "pc-pg", "DBType": "PostgreSQL"}],
        [],
    ]
    seen = []

    def list_page(request, *_args):
        seen.append(request.page_number)
        assert request.page_size == 100
        assert not getattr(request, "dbtype", None) and not getattr(request, "db_type", None)
        body = SimpleNamespace(
            Items=SimpleNamespace(DBCluster=pages[request.page_number - 1]),
            TotalRecordCount=2,
        )
        # 实现应 TeaCore.to_map(resp.body)；测试侧返回已是 map 或真实 ResponseBody
        return SimpleNamespace(body=_polardb_list_body(pages[request.page_number - 1]))

    plugin.polardb_client = SimpleNamespace(describe_dbclusters_with_options=list_page)
    result = plugin.list_polardb()
    assert result["result"] is True
    ids = [row["DBClusterId"] for row in result["data"]]
    assert ids == ["pc-mysql", "pc-pg"]
    assert seen == [1, 2, 3]


def test_list_polardb_failure_is_product_error():
    plugin = Aliyun.__new__(Aliyun)
    plugin.RegionId, plugin.custom_endpoint, plugin.collection_task_id = "cn-hangzhou", None, "audit"
    plugin.polardb_client = SimpleNamespace(
        describe_dbclusters_with_options=Mock(side_effect=RuntimeError("NoPermission"))
    )
    result = plugin.list_polardb()
    assert result["result"] is False
    assert "NoPermission" in result["message"]
```

`_polardb_list_body` 用 SDK `DescribeDBClustersResponseBody` 构造，对齐 Kafka 测试用真实 `to_map`。

- [ ] **Step 2: 跑测试确认失败**

```bash
cd agents/stargazer && PYTHONPATH=. uv run pytest tests/test_aliyun_collection_pure.py::test_list_polardb_pages_until_empty_and_keeps_pg_and_mysql tests/test_aliyun_collection_pure.py::test_list_polardb_failure_is_product_error -q
```

- [ ] **Step 3: 实现 `list_polardb`**

`Aliyun.__init__` 创建 `polardb_client`，endpoint `polardb.{region}.aliyuncs.com`（有 `custom_endpoint` 则用它）。`list_polardb`：`DescribeDBClustersRequest` 只设 `region_id`、`page_size=100`、`page_number` 递增；不设 `DBType`。异常记 `event=aliyun_list_polardb_failed`，返回 `{"result": False, "message": repr(e)}`。成功后可调用 `_overlay_service_tags(..., "polardb", "DBClusterId")`；若 ARN 模板没有 `polardb` 键，本期只保留列表自带 `Tags`，不要因 overlay 失败把 tag 清空。

- [ ] **Step 4: pytest 两条通过**

---

## Task 3: 挂进全量阿里云清单

**Files:**
- Modify: `agents/stargazer/plugins/inputs/aliyun/aliyun_info.py`
- Test: `agents/stargazer/tests/test_aliyun_collection_pure.py`

- [ ] **Step 1: 扩展现有 formatter 失败隔离测试**

`test_formatter_failure_preserves_other_successful_resources` 与 `test_format_failure_owns_safe_traceback_and_preserves_other_resources` 里对 `list_kafka` 等同级 mock 增加 `list_polardb`，返回 `{"result": True, "data": []}`，避免新方法未 mock 时整轮失败。

另增：

```python
def test_list_all_resources_keeps_rds_when_polardb_fails():
    plugin = Aliyun.__new__(Aliyun)
    plugin.RegionId, plugin.custom_endpoint, plugin.collection_task_id = "cn-shenzhen", None, "audit"
    for method in ["list_vms", "list_redis", "list_mongodb", "list_kafka", "list_clb", "list_buckets"]:
        setattr(plugin, method, Mock(return_value={"result": True, "data": []}))
    plugin.list_rds = Mock(return_value={"result": True, "data": [{"DBInstanceId": "rds-test", "DBInstanceDescription": "test"}]})
    plugin.list_polardb = Mock(return_value={"result": False, "message": "NoPermission"})
    result = plugin._list_all_resources_sync()
    assert result["result"].get("aliyun_mysql")
    polardb = result["result"]["aliyun_polardb"]
    assert polardb and "cmdb_collect_error" in polardb[0]
```

- [ ] **Step 2: 跑测试确认失败**（`list_polardb` 未接入 `_list_all_resources_sync`）

- [ ] **Step 3: 在 `resources` 列表增加 `(self.list_polardb, "aliyun_polardb")`**

- [ ] **Step 4: 相关 pytest 通过**

```bash
cd agents/stargazer && PYTHONPATH=. uv run pytest tests/test_aliyun_collection_pure.py -q
```

Expected: 全文件 passed。

---

## Task 4: CMDB 入库映射

**Files:**
- Modify: `server/apps/cmdb/collection/plugins/community/cloud/aliyun.py`
- Modify: `server/apps/cmdb/collection/constants.py`
- Test: `server/apps/cmdb/tests/test_aliyun_collection_service.py`

- [ ] **Step 1: 写失败测试**

```python
def test_polardb_serverless_missing_numbers_still_ingests():
    runner = _runner()
    runner.format_data(
        _vector(
            "aliyun_polardb",
            {
                "engine": "PostgreSQL",
                "status": "Running",
                "class": "",
                "cpu": "",
                "memory_mb": "",
                "storage_gb": "",
                "node_count": "",
                "serverless_type": "AgileServerless",
                "charge_type": "Postpaid",
            },
        )
    )
    runner.format_metrics()
    resource = runner.result["aliyun_polardb"][0]
    assert resource["resource_id"] == "resource-test"
    assert resource["engine"] == "PostgreSQL"
    assert resource["cpu"] == 0
    assert resource["memory_mb"] == 0
    assert resource["storage_gb"] == 0
    assert resource["node_count"] == 0
    assert resource["expire_time"] == ""
    assert resource["assos"][0]["model_id"] == "aliyun_account"
```

把 `("aliyun_polardb", "expire_time", {"cpu": "2", "memory_mb": "4096", "storage_gb": "50", "node_count": "2"})` 加入现有 optional time 参数化。

- [ ] **Step 2: 跑测试确认失败**

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/cmdb/tests/test_aliyun_collection_service.py::test_polardb_serverless_missing_numbers_still_ingests --no-cov -q
```

- [ ] **Step 3: 映射**

`metric_names` 增加 `aliyun_polardb_info_gauge`。`field_mappings["aliyun_polardb"]` 对齐 spec 字段；`cpu` / `memory_mb` / `storage_gb` / `node_count` 用 `optional_int`，**不要**抄 `aliyun_pgsql` 的 `(int, "cpu")`。`expire_time` / `create_time` 用 `convert_datetime_format`。`ALIYUN_COLLECT_CLUSTER` 增加 `aliyun_polardb_info_gauge`。

- [ ] **Step 4: 该文件 pytest 通过**

---

## Task 5: 模型种子、层级、文案

**Files:**
- Modify: `server/apps/cmdb/support-files/model_config.xlsx`（`models` 增加 `aliyun_polardb`；`asso-application` 增加 `application connect aliyun_polardb` n:n）
- Modify: `server/apps/cmdb/tests/test_application_connect_dependency_model_config.py`（`APPLICATION_CONNECT_TARGETS` 加 `aliyun_polardb`）
- Modify: `server/apps/cmdb/services/app_topo_layer.py`（`_CLOUD_APP_SERVICE_MODELS`）
- Modify: `server/apps/cmdb/services/application_resource_overview.py`
- Modify: `server/apps/cmdb/tests/test_app_topo_layer.py`（`assert default_app_topo_layer("aliyun_polardb") == "appService"`）
- Modify: `server/apps/cmdb/tests/e2e/utils/model_reflection.py`（`"aliyun_polardb": "aliyun"`）
- Modify: `server/apps/cmdb/language/zh-Hans.yaml`、`en.yaml`（模型名 + 字段，照 `aliyun_pgsql` 块补 `node_count`、`serverless_type`、`vpc`、`storage_gb`）
- Modify: `server/apps/cmdb/support-files/plugins_doc/aliyun.md`、`aliyun.en.md`、`aliyun_account.md`、`aliyun_account.en.md`

- [ ] **Step 1: 先改测试白名单与层级断言，跑红**

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/cmdb/tests/test_application_connect_dependency_model_config.py apps/cmdb/tests/test_app_topo_layer.py --no-cov -q
```

- [ ] **Step 2: 改 xlsx / 层级 / 总览 / 文案 / 文档**

xlsx 用现有编辑方式（pandas 或表格工具），不要手改 XML。`models` 行字段类型与 `aliyun_pgsql` 同类；多出的 `node_count`（int）、`serverless_type`（str）、`vpc`、`storage_gb` 按 spec。

- [ ] **Step 3: 上列测试变绿**

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/cmdb/tests/test_application_connect_dependency_model_config.py apps/cmdb/tests/test_app_topo_layer.py apps/cmdb/tests/test_aliyun_collection_service.py --no-cov -q
```

---

## Task 6: 全量回归（本变更相关）

- [ ] **Stargazer**

```bash
cd agents/stargazer && PYTHONPATH=. uv run pytest tests/test_aliyun_collection_pure.py -q
```

Expected: passed。

- [ ] **Server**

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/cmdb/tests/test_aliyun_collection_service.py apps/cmdb/tests/test_application_connect_dependency_model_config.py apps/cmdb/tests/test_app_topo_layer.py --no-cov -q
```

Expected: passed。

- [ ] **规格状态**

实现完成后把 `specs/changes/cmdb-aliyun-polardb-collection/spec.md` 的 `Status` 改为 `implemented`，并补 Completion evidence（命令与 passed 数）。不要做 archive 仪式。

现场验收（有 PolarDB 的 AK 时）：账号采集一轮后 CMDB 出现 `pc-` 实例；纯 PolarDB PG 账号允许 `aliyun_pgsql` 为空。
