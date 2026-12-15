"""CMDB ↔ 监控对象映射：同步名单与 ingest 共用一张表。"""

from pathlib import Path

from apps.cmdb.constants.monitor_link import (
    CMDB_MODEL_HAS_MONITOR_OBJECT,
    CMDB_MODEL_TO_MONITOR_OBJECT,
    CMDB_MODEL_WITH_MONITOR_OBJECT,
    CMDB_MONITOR_SYNC_MODEL_IDS,
    builtin_model_id,
    has_monitor_object,
)

# 监控中心没有对端对象的 CMDB 模型：应用系统 / 应用 / 模块 / 台账类
CMDB_ONLY_MODEL_IDS = (
    "system",
    "application",
    "biz",
    "module",
    "rack",
    "server_room",
    "subnet",
    "ip",
    "interface",
    "nic",
    "gpu",
    "disk",
    "memory",
    "datacenter",
    "pc",
    "office",
    "ssl_cer",
    "memcached",
    "squid",
    "spark",
    "hbase",
)

# 监控中心确有对端对象的模型（部分没有内置一对一映射，走任务里手指定对象）
MONITOR_BACKED_MODEL_IDS = (
    "host",
    "switch",
    "mysql",
    "weblogic",
    "websphere",
    "iis",
    "jetty",
    "jboss",
    "nacos",
    "tongweb",
    "consul",
    "db2",
    "dameng",
    "tidb",
    "storage",
    "docker_container",
)


def test_cmdb_monitor_sync_model_ids_match_mapping_keys():
    assert CMDB_MONITOR_SYNC_MODEL_IDS == frozenset(CMDB_MODEL_TO_MONITOR_OBJECT)


def test_builtin_model_id_inverts_mapping_without_default_host():
    assert builtin_model_id("Host") == "host"
    assert builtin_model_id("Switch") == "switch"
    assert builtin_model_id("Docker Container") == "docker"
    assert builtin_model_id("Weblogic") is None
    assert builtin_model_id("主机") is None
    assert builtin_model_id("") is None
    assert builtin_model_id(None) is None
    assert CMDB_MODEL_TO_MONITOR_OBJECT["host"] == "Host"


def test_linkable_catalog_keeps_all_builtin_mapped_models():
    """可联动目录必须覆盖全部内置一对一模型，否则入口会比后端映射更窄。"""
    assert CMDB_MONITOR_SYNC_MODEL_IDS <= CMDB_MODEL_HAS_MONITOR_OBJECT


def test_linkable_catalog_excludes_cmdb_only_models():
    """监控中心没有对端对象的模型不参与联动。"""
    for model_id in CMDB_ONLY_MODEL_IDS:
        assert not has_monitor_object(model_id), model_id
        assert model_id not in CMDB_MODEL_WITH_MONITOR_OBJECT, model_id


def test_linkable_catalog_covers_models_with_monitor_object():
    for model_id in MONITOR_BACKED_MODEL_IDS:
        assert has_monitor_object(model_id), model_id


def test_has_monitor_object_tolerates_empty_input():
    assert has_monitor_object(None) is False
    assert has_monitor_object("") is False
    assert has_monitor_object("  ") is False


def test_frontend_mirror_matches_backend_catalog():
    """前端镜像目录必须与后端一致，否则入口口径会漂移。"""
    web_file = Path(__file__).resolve().parents[4] / "web" / "src" / "app" / "cmdb" / "utils" / "systemLinkage.ts"
    if not web_file.exists():
        # 纯后端发布没有前端源码，跳过镜像校验
        return
    text = web_file.read_text(encoding="utf-8")
    marker = "export const MONITOR_LINKABLE_MODEL_IDS = new Set(["
    assert marker in text, "前端缺少 MONITOR_LINKABLE_MODEL_IDS 目录"
    block = text.split(marker, 1)[1].split("]);", 1)[0]
    frontend_ids = {line.strip().rstrip(",").strip("'\"") for line in block.splitlines() if line.strip().startswith("'")}
    assert frontend_ids == set(CMDB_MODEL_HAS_MONITOR_OBJECT)
