K8S_WORKLOAD_REPLICASET = "prometheus_kube_replicaset_created"
K8S_WORKLOAD_REPLICASET_OWNER = "prometheus_kube_replicaset_owner"
K8S_POD_INFO = "prometheus_kube_pod_info"
K8S_POD_CONTAINER_RESOURCE_LIMITS = "prometheus_kube_pod_container_resource_limits"
K8S_POD_CONTAINER_RESOURCE_REQUESTS = "prometheus_kube_pod_container_resource_requests"
K8S_NODE_INFO = "prometheus_kube_node_info"
K8S_NODE_ROLE = "prometheus_kube_node_role"
K8S_NODE_STATUS_CAPACITY = "prometheus_kube_node_status_capacity"

K8S_STATEFULSET_REPLICAS = "prometheus_kube_statefulset_replicas"
K8S_REPLICASET_REPLICAS = "prometheus_kube_replicaset_spec_replicas"
K8S_DEPLOYMENT_REPLICAS = "prometheus_kube_deployment_spec_replicas"

K8S_DEPLOYMENT_ANNOTATIONS = "prometheus_kube_deployment_annotations"
K8S_DAEMONSET_ANNOTATIONS = "prometheus_kube_daemonset_annotations"
K8S_STATEFULSET_ANNOTATIONS = "prometheus_kube_statefulset_annotations"
K8S_JOB_ANNOTATIONS = "prometheus_kube_job_annotations"
K8S_CRONJOB_ANNOTATIONS = "prometheus_kube_cronjob_annotations"
K8S_REPLICASET_ANNOTATIONS = "prometheus_kube_replicaset_annotations"

K8S_POD_LABELS = "prometheus_kube_pod_labels"
K8S_NODE_LABELS = "prometheus_kube_node_labels"
K8S_DEPLOYMENT_LABELS = "prometheus_kube_deployment_labels"
K8S_DAEMONSET_LABELS = "prometheus_kube_daemonset_labels"
K8S_STATEFULSET_LABELS = "prometheus_kube_statefulset_labels"
K8S_JOB_LABELS = "prometheus_kube_job_labels"
K8S_CRONJOB_LABELS = "prometheus_kube_cronjob_labels"
K8S_REPLICASET_LABELS = "prometheus_kube_replicaset_labels"

REPLICAS_METRICS = {K8S_STATEFULSET_REPLICAS, K8S_REPLICASET_REPLICAS, K8S_DEPLOYMENT_REPLICAS}
# workload 注解
ANNOTATIONS_METRICS = [
    K8S_DEPLOYMENT_ANNOTATIONS,
    K8S_DAEMONSET_ANNOTATIONS,
    K8S_STATEFULSET_ANNOTATIONS,
    K8S_JOB_ANNOTATIONS,
    K8S_CRONJOB_ANNOTATIONS,
    K8S_REPLICASET_ANNOTATIONS,
]

COLLECTION_METRICS = {
    "namespace": ["prometheus_kube_namespace_labels"],
    "workload": [
        "prometheus_kube_deployment_created",
        "prometheus_kube_daemonset_created",
        "prometheus_kube_statefulset_created",
        "prometheus_kube_job_info",
        "prometheus_kube_cronjob_info",  # 未获取cronjob信息的指标
        K8S_WORKLOAD_REPLICASET,
        K8S_WORKLOAD_REPLICASET_OWNER,
        # replicas 数量
        # K8S_DEPLOYMENT_REPLICAS,
        # K8S_REPLICASET_REPLICAS,
        # K8S_STATEFULSET_REPLICAS
    ],
    "node": [K8S_NODE_INFO, K8S_NODE_ROLE, K8S_NODE_STATUS_CAPACITY, K8S_NODE_LABELS],
    "pod": [K8S_POD_INFO, K8S_POD_CONTAINER_RESOURCE_LIMITS, K8S_POD_CONTAINER_RESOURCE_REQUESTS, K8S_POD_LABELS],
}
COLLECTION_METRICS["workload"].extend(ANNOTATIONS_METRICS)
COLLECTION_METRICS["workload"].extend(
    [
        K8S_DEPLOYMENT_LABELS,
        K8S_DAEMONSET_LABELS,
        K8S_STATEFULSET_LABELS,
        K8S_JOB_LABELS,
        K8S_CRONJOB_LABELS,
        K8S_REPLICASET_LABELS,
    ]
)

# kube-state-metrics *_labels 上的对象身份字段。Prometheus 标签 label_* 才是 Kubernetes Label。
LABEL_OBJECT_KEY = {
    K8S_DEPLOYMENT_LABELS: "deployment",
    K8S_DAEMONSET_LABELS: "daemonset",
    K8S_STATEFULSET_LABELS: "statefulset",
    K8S_JOB_LABELS: "job_name",
    K8S_CRONJOB_LABELS: "cronjob",
    K8S_REPLICASET_LABELS: "replicaset",
}

WORKLOAD_TYPE_DICT = {
    "prometheus_kube_deployment_created": "deployment",
    "prometheus_kube_daemonset_created": "daemonset",
    "prometheus_kube_statefulset_created": "statefulset",
    "prometheus_kube_job_info": "job",
    "prometheus_kube_cronjob_info": "cronjob",
    "prometheus_kube_replicaset_created": "replicaset",
}

# workload name dict
WORKLOAD_NAME_DICT = {
    "prometheus_kube_deployment_created": "deployment",
    "prometheus_kube_daemonset_created": "daemonset",
    "prometheus_kube_statefulset_created": "statefulset",
    "prometheus_kube_job_info": "job_name",
    "prometheus_kube_cronjob_info": "cronjob",
    "prometheus_kube_replicaset_created": "replicaset",
}
# 统计副本数量的对象
REPLICAS_KEY = {"deployment", "replicaset", "statefulset"}
# namespace与cluster的关联关系
NAMESPACE_CLUSTER_RELATION = "k8s_namespace_belong_k8s_cluster"
# NAMESPACE_CLUSTER_RELATION = "k8s_cluster_belong_k8s_namespace"

# host与cluster的关联关系
NODE_CLUSTER_RELATION = "k8s_node_group_k8s_cluster"
# NODE_CLUSTER_RELATION = "k8s_cluster_group_k8s_node"

# workload与namespace的关联关系
WORKLOAD_NAMESPACE_RELATION = "k8s_workload_belong_k8s_namespace"
# WORKLOAD_NAMESPACE_RELATION = "k8s_namespace_belong_k8s_workload"

# workload与workload的关联关系
# WORKLOAD_WORKLOAD_RELATION = "k8s_workload_group_k8s_workload"

# pod与node的关联关系
POD_NODE_RELATION = "k8s_pod_run_k8s_node"
# POD_NODE_RELATION = "k8s_node_run_k8s_pod"

# pod与workload的关联关系
POD_WORKLOAD_RELATION = "k8s_pod_group_k8s_workload"
# POD_WORKLOAD_RELATION = "k8s_workload_group_k8s_pod"

# pod与namespace的关联关系
POD_NAMESPACE_RELATION = "k8s_pod_group_k8s_namespace"
# POD_NAMESPACE_RELATION = "k8s_namespace_group_k8s_pod"


VMWARE_CLUSTER = ["vmware_vc_info_gauge", "vmware_ds_info_gauge", "vmware_esxi_info_gauge", "vmware_vm_info_gauge", "vmware_esxi_cdp_info_gauge"]

VMWARE_COLLECT_MAP = {
    "vmware_vc_info_gauge": "vmware_vc",
    "vmware_ds_info_gauge": "vmware_ds",
    "vmware_vm_info_gauge": "vmware_vm",
    "vmware_esxi_info_gauge": "vmware_esxi",
    "vmware_esxi_cdp_info_gauge": "vmware_esxi_cdp",
}

# "network_interfaces_info_gauge"
NETWORK_COLLECT = [
    "network_system_info_gauge",
    "network_interfaces_info_gauge",
    "network_info_gauge",
]
NETWORK_SN_METRICS = frozenset({"network_sn_info_gauge", "network_sn_info"})
NETWORK_INTERFACES_RELATIONS = "network_topo_info_gauge"
NETWORK_TOPOLOGY_FACTS = "network_topology_facts_info_gauge"

HYPERV_CLUSTER = ["hyperv_host_info_gauge", "hyperv_vm_info_gauge"]

HYPERV_COLLECT_MAP = {
    "hyperv_host_info_gauge": "hyperv_host",
    "hyperv_vm_info_gauge": "hyperv_vm",
    "hyperv_host_info": "hyperv_host",
    "hyperv_vm_info": "hyperv_vm",
}

PROTOCOL_METRIC_MAP = {
    "mysql": ["mysql_info_gauge"],
    "postgresql": ["postgresql_info_gauge"],
    "oracle": ["oracle_info_gauge", "oracle_instance_info_gauge", "oracle_pdb_info_gauge"],
    "mssql": ["mssql_info_gauge"],
}

# aliyun
ALIYUN_COLLECT_CLUSTER = [
    "aliyun_ecs_info_gauge",
    "aliyun_bucket_info_gauge",
    "aliyun_mysql_info_gauge",
    "aliyun_pgsql_info_gauge",
    "aliyun_polardb_info_gauge",
    "aliyun_redis_info_gauge",
    "aliyun_mongodb_info_gauge",
    "aliyun_kafka_info_gauge",
    "aliyun_clb_info_gauge",
]

HOST_COLLECT_METRIC = {
    "host": ["host_info_gauge", "host_proc_usage_info_gauge"],
    "physcial_server": [
        "physcial_server_info_gauge",
        "disk_info_gauge",
        "memory_info_gauge",
        "nic_info_gauge",
        "gpu_info_gauge",
        "storage_controller_info_gauge",
        "psu_info_gauge",
    ],
}

DB_COLLECT_METRIC_MAP = {
    "es": ["es_info_gauge"],
    "redis": ["redis_info_gauge"],
    "mongodb": ["mongodb_info_gauge"],
    "postgresql": ["postgresql_info_gauge"],
    "dameng": ["dameng_info_gauge"],
    "db2": ["db2_info_gauge"],
    "tidb": ["tidb_info_gauge"],
    "hbase": ["hbase_info_gauge"],
}

MIDDLEWARE_METRIC_MAP = {
    "nginx": ["nginx_info_gauge"],
    "zookeeper": ["zookeeper_info_gauge"],
    "kafka": ["kafka_info_gauge"],
    "etcd": ["etcd_info_gauge"],
    "rabbitmq": ["rabbitmq_info_gauge"],
    "tomcat": ["tomcat_info_gauge"],
    "consul": ["consul_info_gauge"],
    "docker": ["docker_info_gauge"],
    "apache": ["apache_info_gauge"],
    "activemq": ["activemq_info_gauge"],
    "ceph": ["ceph_info_gauge"],
    "haproxy": ["haproxy_info_gauge"],
    "iis": ["iis_info_gauge"],
    "jboss": ["jboss_info_gauge"],
    "weblogic": ["weblogic_info_gauge"],
    "keepalived": ["keepalived_info_gauge"],
    "keepalive": ["keepalived_info_gauge"],
    "memcached": ["memcached_info_gauge"],
    "openresty": ["openresty_info_gauge"],
    "rocketmq": ["rocketmq_info_gauge"],
    "spark": ["spark_info_gauge"],
    "squid": ["squid_info_gauge"],
    "tongweb": ["tongweb_info_gauge"],
    "tuxedo": ["tuxedo_info_gauge"],
    "websphere": ["websphere_info_gauge"],
    "jetty": ["jetty_info_gauge"],
}

# Tencent cloud
QCLOUD_COLLECT_CLUSTER = [
    "qcloud_cvm_info_gauge",
    "qcloud_rocketmq_info_gauge",
    "qcloud_mysql_info_gauge",
    "qcloud_redis_info_gauge",
    "qcloud_mongodb_info_gauge",
    "qcloud_pgsql_info_gauge",
    "qcloud_pulsar_cluster_info_gauge",
    "qcloud_cmq_info_gauge",
    "qcloud_cmq_topic_info_gauge",
    "qcloud_clb_info_gauge",
    "qcloud_eip_info_gauge",
    "qcloud_tke_cluster_info_gauge",
    "qcloud_tke_node_info_gauge",
    "qcloud_vpn_gateway_info_gauge",
    "qcloud_customer_gateway_info_gauge",
    "qcloud_vpn_connection_info_gauge",
    "qcloud_nat_gateway_info_gauge",
    "qcloud_bucket_info_gauge",
    "qcloud_filesystem_info_gauge",
    "qcloud_domain_info_gauge",
]

# AWS cloud
AWS_CLOUD_COLLECT_CLUSTER = [
    "aws_ec2_info_gauge",
    "aws_rds_info_gauge",
    "aws_msk_info_gauge",
    "aws_elasticache_info_gauge",
    "aws_eks_info_gauge",
    "aws_cloudfront_info_gauge",
    "aws_elb_info_gauge",
    "aws_s3_bucket_info_gauge",
    "aws_docdb_info_gauge",
    "aws_memdb_info_gauge",
]
