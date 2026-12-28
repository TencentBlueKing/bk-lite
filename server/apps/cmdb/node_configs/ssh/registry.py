from apps.cmdb.node_configs.base import BaseNodeParams
from apps.cmdb.node_configs.ssh.base import SSHNodeParamsMixin


class ActiveMQNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "activemq"
    plugin_name = "activemq_info"


class ApacheNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "apache"
    plugin_name = "apache_info"


class ConsulNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "consul"
    plugin_name = "consul_info"


class DockerNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "docker"
    plugin_name = "docker_info"


class ESNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "es"
    plugin_name = "es_info"


class EtcdNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "etcd"
    plugin_name = "etcd_info"


class HaproxyNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "haproxy"
    plugin_name = "haproxy_info"


class IisNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "iis"
    plugin_name = "iis_info"


class KafkaNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "kafka"
    plugin_name = "kafka_info"


class KeepalivedNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "keepalive"
    plugin_name = "keepalived_info"


class MemcachedNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "memcached"
    plugin_name = "memcached_info"


class MinioNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "minio"
    plugin_name = "minio_info"


class OpenrestyNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "openresty"
    plugin_name = "openresty_info"


class RabbitMQNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "rabbitmq"
    plugin_name = "rabbitmq_info"


class RocketmqNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "rocketmq"
    plugin_name = "rocketmq_info"


class SparkNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "spark"
    plugin_name = "spark_info"


class SquidNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "squid"
    plugin_name = "squid_info"


class TuxedoNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "tuxedo"
    plugin_name = "tuxedo_info"


class ZookeeperNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "zookeeper"
    plugin_name = "zookeeper_info"
