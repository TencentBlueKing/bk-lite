from types import SimpleNamespace

import pytest
import toml

from apps.cmdb.node_configs.base import BaseNodeParams
from apps.cmdb.node_configs.config_factory import NodeParamsFactory


@pytest.mark.unit
@pytest.mark.parametrize(
    ("model_id", "class_name", "plugin_name"),
    [
        ("activemq", "ActiveMQNodeParams", "activemq_info"),
        ("apache", "ApacheNodeParams", "apache_info"),
        ("consul", "ConsulNodeParams", "consul_info"),
        ("docker", "DockerNodeParams", "docker_info"),
        ("es", "ESNodeParams", "es_info"),
        ("etcd", "EtcdNodeParams", "etcd_info"),
        ("haproxy", "HaproxyNodeParams", "haproxy_info"),
        ("iis", "IisNodeParams", "iis_info"),
        ("kafka", "KafkaNodeParams", "kafka_info"),
        ("keepalive", "KeepalivedNodeParams", "keepalived_info"),
        ("memcached", "MemcachedNodeParams", "memcached_info"),
        ("minio", "MinioNodeParams", "minio_info"),
        ("openresty", "OpenrestyNodeParams", "openresty_info"),
        ("rabbitmq", "RabbitMQNodeParams", "rabbitmq_info"),
        ("rocketmq", "RocketmqNodeParams", "rocketmq_info"),
        ("spark", "SparkNodeParams", "spark_info"),
        ("squid", "SquidNodeParams", "squid_info"),
        ("tuxedo", "TuxedoNodeParams", "tuxedo_info"),
        ("zookeeper", "ZookeeperNodeParams", "zookeeper_info"),
    ],
)
def test_registered_job_params_render_expected_config(model_id, class_name, plugin_name):
    task = SimpleNamespace(
        id=42,
        model_id=model_id,
        driver_type="job",
        decrypt_credentials={"username": "collector", "password": "test-only"},
        timeout=60,
        params={},
        instances=[{"ip_addr": "192.0.2.42"}],
        ip_range="",
        access_point=[{"id": "node-1"}],
        cycle_value_type="cycle",
        cycle_value="5",
    )

    params_class = NodeParamsFactory.get_params_class(model_id, "job")
    assert params_class.__name__ == class_name
    assert BaseNodeParams._registry[(model_id, None)] is params_class
    assert BaseNodeParams.PLUGIN_MAP[(model_id, None)] == plugin_name

    params = NodeParamsFactory.get_node_params(task, resolve_credentials=False)
    (config,) = params.main()
    (source,) = toml.loads(config["content"])["inputs"]["prometheus"]
    assert source["http_headers"]["cmdbplugin_name"] == plugin_name
    assert source["http_headers"]["cmdbmodel_id"] == model_id
    assert source["http_headers"]["cmdbhosts"] == "192.0.2.42"
    assert config["env_config"] == {"PASSWORD_password_cmdb_42": "test-only"}
    assert params.main(operator="delete") == ["cmdb_42"]
