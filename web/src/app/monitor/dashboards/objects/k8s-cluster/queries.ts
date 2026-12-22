import type { ClusterQuery } from '../common/kubernetes/clusterMetrics';

// Pod/Node 排行卡条数:同时驱动 topk(N) 拉取与前端 buildTopBars 截断。
// 命名空间 Top 用工单原条数，不跟排行卡一起扩。
export const TOP_N = 10;
export const NS_TOP_N = 5;
export const NS_LABEL = ['namespace', 'container_label_io_kubernetes_pod_namespace'];

const L = '{instance_type="k8s",__$labels__}';

// 标量/聚合查询(取 latest);趋势查询(memPct/cpuPct/diskPct)同时用于 hero 饱和度 latest 与趋势图。
export const QUERIES: Record<string, ClusterQuery> = {
  collection: { query: `count(prometheus_remote_write_kube_node_info${L}) by (instance_id)`, unit: 'none' },

  nodesReady: { query: `sum(prometheus_remote_write_kube_node_status_condition{instance_type="k8s",condition="Ready",status="true",__$labels__})`, unit: 'none' },
  nodesTotal: { query: `count(prometheus_remote_write_kube_node_info${L})`, unit: 'none' },

  podPhase: { query: `sum(prometheus_remote_write_kube_pod_status_phase${L}) by (phase)`, unit: 'none' },
  podsTotal: { query: `count(prometheus_remote_write_kube_pod_info${L})`, unit: 'none' },
  namespaces: { query: `count(count(prometheus_remote_write_kube_pod_info${L}) by (namespace))`, unit: 'none' },

  deployTotal: { query: `count(prometheus_remote_write_kube_deployment_spec_replicas${L})`, unit: 'none' },
  deployDegraded: { query: `count(prometheus_remote_write_kube_deployment_status_replicas_unavailable${L} > 0)`, unit: 'none' },
  dsTotal: { query: `count(prometheus_remote_write_kube_daemonset_status_desired_number_scheduled${L})`, unit: 'none' },
  dsDegraded: { query: `count(prometheus_remote_write_kube_daemonset_status_number_unavailable${L} > 0)`, unit: 'none' },
  stsTotal: { query: `count(prometheus_remote_write_kube_statefulset_replicas${L})`, unit: 'none' },
  stsDegraded: { query: `count(prometheus_remote_write_kube_statefulset_status_replicas_ready${L} < prometheus_remote_write_kube_statefulset_replicas${L})`, unit: 'none' },

  crashloop: { query: `count(prometheus_remote_write_kube_pod_container_status_waiting_reason{instance_type="k8s",reason="CrashLoopBackOff",__$labels__} > 0)`, unit: 'none' },
  restarts1h: { query: `sum(increase(prometheus_remote_write_kube_pod_container_status_restarts_total${L}[1h]))`, unit: 'counts' },

  // 用 spec - unavailable：unavailable=0 时 KSM 仍出数，避免 sum(available) 为空导致整式空向量被画成 0.0%。
  deployPct: { query: `100 * clamp_min(sum(prometheus_remote_write_kube_deployment_spec_replicas${L}) - (sum(prometheus_remote_write_kube_deployment_status_replicas_unavailable${L}) or vector(0)), 0) / clamp_min(sum(prometheus_remote_write_kube_deployment_spec_replicas${L}),1)`, unit: 'percent' },
  stsPct: { query: `100 * sum(prometheus_remote_write_kube_statefulset_status_replicas_ready${L}) / clamp_min(sum(prometheus_remote_write_kube_statefulset_replicas${L}),1)`, unit: 'percent' },
  dsPct: { query: `100 * clamp_min(sum(prometheus_remote_write_kube_daemonset_status_desired_number_scheduled${L}) - (sum(prometheus_remote_write_kube_daemonset_status_number_unavailable${L}) or vector(0)), 0) / clamp_min(sum(prometheus_remote_write_kube_daemonset_status_desired_number_scheduled${L}),1)`, unit: 'percent' },

  cpuAllocatable: { query: `sum(prometheus_remote_write_kube_node_status_allocatable{instance_type="k8s",resource="cpu", __$labels__})`, unit: 'none' },
  cpuRequests: { query: `sum(prometheus_remote_write_kube_pod_container_resource_requests{instance_type="k8s",resource="cpu", __$labels__})`, unit: 'none' },
  cpuUsedCores: { query: `sum(irate(prometheus_remote_write_container_cpu_usage_seconds_total{instance_type="k8s", __$labels__}[__$window__]))`, unit: 'none' },
  memAllocatable: { query: `sum(prometheus_remote_write_kube_node_status_allocatable{instance_type="k8s",resource="memory", __$labels__})`, unit: 'bytes' },
  memRequests: { query: `sum(prometheus_remote_write_kube_pod_container_resource_requests{instance_type="k8s",resource="memory", __$labels__})`, unit: 'bytes' },
  memUsedBytes: { query: `sum(prometheus_remote_write_container_memory_working_set_bytes{instance_type="k8s", __$labels__})`, unit: 'bytes' },

  nodeMemTop: { query: `topk(${TOP_N}, prometheus_remote_write_mem_used_percent${L})`, unit: 'percent' },
  restartTop: { query: `topk(${TOP_N}, sum by (pod) (increase(prometheus_remote_write_kube_pod_container_status_restarts_total${L}[1h])))`, unit: 'counts' },

  topPodCpu: { query: `topk(${TOP_N}, sum by (pod) (rate(prometheus_remote_write_container_cpu_usage_seconds_total${L}[__$window__])))`, unit: 'none' },
  topPodMem: { query: `topk(${TOP_N}, sum by (pod) (prometheus_remote_write_container_memory_working_set_bytes${L}))`, unit: 'bytes' },
  // 按 namespace 聚合：relabel 后已有短标签；未滚动采集器时把 docker 长 label 写成 namespace。不用 pod 名 join，避免跨 ns 同名叠在一起。
  topNsMem: { query: `topk(${NS_TOP_N}, sum by (namespace) (label_replace(prometheus_remote_write_container_memory_working_set_bytes${L}, "namespace", "$1", "container_label_io_kubernetes_pod_namespace", "(.+)")))`, unit: 'bytes' },

  memPct: { query: `100 * sum(prometheus_remote_write_mem_used${L}) / sum(prometheus_remote_write_mem_total${L})`, unit: 'percent' },
  cpuPct: { query: `100 - avg(prometheus_remote_write_cpu_usage_idle{instance_type="k8s",cpu="cpu-total",__$labels__})`, unit: 'percent' },
  diskPct: { query: `100 * sum(any(prometheus_remote_write_disk_used${L}) by (instance_id, device)) / sum(any(prometheus_remote_write_disk_total${L}) by (instance_id, device))`, unit: 'percent' }
};
