"""CMDB ↔ 监控对象映射：同步名单与 ingest 共用一张表。

只收能一对一落到现有监控插件对象的模型；无对应对象（WebLogic/存储/云账号等）不进表。
本模块不得 import monitor ingest 或 cmdb services，避免循环依赖。
"""

CMDB_MODEL_TO_MONITOR_OBJECT = {
    "host": "Host",
    "switch": "Switch",
    "router": "Router",
    "firewall": "Firewall",
    "loadbalance": "Loadbalance",
    "physcial_server": "Hardware Server",
    "mysql": "Mysql",
    "postgresql": "Postgres",
    "mssql": "MSSQL",
    "influxdb": "InfluxDB",
    "oracle": "Oracle",
    "redis": "Redis",
    "mongodb": "MongoDB",
    "es": "ElasticSearch",
    "apache": "Apache",
    "tomcat": "Tomcat",
    "nginx": "Nginx",
    "rabbitmq": "RabbitMQ",
    "kafka": "Kafka",
    "zookeeper": "Zookeeper",
    "activemq": "ActiveMQ",
    "minio": "Minio",
    "etcd": "Etcd",
    "haproxy": "Haproxy",
    "docker": "Docker Container",
}

CMDB_MONITOR_SYNC_MODEL_IDS = frozenset(CMDB_MODEL_TO_MONITOR_OBJECT)

MONITOR_OBJECT_TO_CMDB_MODEL = {object_name: model_id for model_id, object_name in CMDB_MODEL_TO_MONITOR_OBJECT.items()}

# 「可联动」目录：监控中心确有对端对象的 CMDB 模型全集。
#
# CMDB_MODEL_TO_MONITOR_OBJECT 只收能自动关联的内置一对一关系（同步名单与 ingest 共用）。
# 本表额外收「监控中心有对端对象、但没有内置身份规则」的模型（weblogic/iis/jetty/nacos/...），
# 它们走任务里手指定监控对象（module_link 的 needs_object 桶）。
#
# 监控中心没有对端对象的模型（应用系统/应用/模块/机柜/磁盘/…）一律不在表里，
# CMDB 侧不出现联动入口，也不在新建后弹「要不要同步到监控」。
# 核对口径：monitor 插件 object_name + monitor/constants/license_catalog.py 的对象目录。
CMDB_MODEL_WITH_MONITOR_OBJECT = {
    **CMDB_MODEL_TO_MONITOR_OBJECT,
    "ad_domain": "Active Directory",
    "bes": "BES",
    "consul": "Consul",
    "db2": "DB2",
    "dameng": "Dameng",
    # 与内置映射同一个对象的重复模型 id（存量模型 id 拼写并存），有对端对象就不能藏入口
    "elasticsearch": "ElasticSearch",
    "hard_server": "Hardware Server",
    "physical_server": "Hardware Server",
    "docker_container": "Docker Container",
    "exchange_server": "Exchange",
    "gbase8a": "GBase8a",
    "greenplum": "Greenplum",
    "ibmmq": "IBMMQ",
    "iis": "IIS",
    "iris": "IRIS",
    "jboss": "JBoss",
    "jetty": "Jetty",
    "kingbase": "KingBase",
    "nacos": "Nacos",
    "oceanbase": "OceanBase",
    "opengauss": "OpenGauss",
    "rocketmq": "RocketMQ",
    "sap_hana": "HANA",
    "storage": "Storage",
    "sybase": "Sybase",
    "tidb": "TiDB",
    "tonglinkq": "TongLinkQ",
    "tongrds": "TongRDS",
    "tongweb": "TongWeb",
    "vastbase": "VastBase",
    "weblogic": "WebLogic",
    "websphere": "WebSphere",
}

CMDB_MODEL_HAS_MONITOR_OBJECT = frozenset(CMDB_MODEL_WITH_MONITOR_OBJECT)


def builtin_model_id(object_name: str | None) -> str | None:
    """倒内置映射。未知对象返回 None，绝不默认 host。"""
    text = str(object_name or "").strip()
    if not text:
        return None
    return MONITOR_OBJECT_TO_CMDB_MODEL.get(text)


def has_monitor_object(model_id: str | None) -> bool:
    """该 CMDB 模型在监控中心是否有对端对象。没有则不参与两边联动。"""
    return str(model_id or "").strip() in CMDB_MODEL_HAS_MONITOR_OBJECT
