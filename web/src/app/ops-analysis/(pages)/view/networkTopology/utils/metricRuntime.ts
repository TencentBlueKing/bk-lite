import type {
  NetworkMetricRuntime,
  NetworkTopologyMetric,
  NetworkTopologyNode,
} from '@/app/ops-analysis/types/networkTopology';
import { metricRuntimeRequestId, nodeRef } from './networkTopologyUtils';

// 已保存的节点和编辑中的草稿都按节点批量查询。同一指标可绑定多次，用请求 ID 匹配结果。
export function createMetricBatch(node: NetworkTopologyNode, metrics: NetworkTopologyMetric[]) {
  const metricRequests = metrics.map((metric) => {
    const dimensions = metric.dimensions ?? {};
    const conditionFilter = metric.condition_filter ?? [];
    const hasDimensions = conditionFilter.length > 0 || Object.keys(dimensions).length > 0;
    return {
      request_id: metricRuntimeRequestId(node.id, metric),
      node_ref: nodeRef(node),
      metric_ref: {
        metric_field: metric.metric_field,
        result_table_id: metric.result_table_id,
      },
      dimensions,
      condition_filter: conditionFilter,
      display_mode: metric.display_mode ?? (hasDimensions ? 'dimension' : 'aggregate'),
      aggregate_type: metric.aggregate_type ?? 'sum',
    };
  });

  const project = (lookup: (requestId: string) => Partial<NetworkMetricRuntime> | undefined) =>
    metrics.map((metric, index) => {
      const requestId = metricRequests[index].request_id;
      return toRuntimeMetric(lookup(requestId), metric, requestId);
    });

  return {
    metricRequests,
    loading: () => project(() => ({ status: 'loading' })),
    failed: (message: string) => project(() => ({ status: 'error', error_message: message })),
    resolved(items?: NetworkMetricRuntime[]) {
      const byId = new Map((items ?? []).map((item) => [item.request_id, item]));
      return project((id) => byId.get(id));
    },
  };
}

function toRuntimeMetric(
  item: Partial<NetworkMetricRuntime> | undefined,
  metric: NetworkTopologyMetric,
  requestId: string,
): NetworkMetricRuntime {
  return {
    request_id: item?.request_id ?? requestId,
    node_id: item?.node_id,
    metric_field: metric.metric_field,
    result_table_id: metric.result_table_id,
    sort_order: item?.sort_order ?? metric.sort_order,
    value: item?.value ?? null,
    unit: item?.unit ?? metric.unit,
    status: item?.status ?? (item?.error_code ? 'error' : 'ok'),
    error_code: item?.error_code,
    error_message: item?.error_message,
    sample_time: item?.sample_time,
    stale: item?.stale,
    freshness_window: item?.freshness_window,
    display_mode: item?.display_mode ?? metric.display_mode,
    aggregate_type: item?.aggregate_type ?? metric.aggregate_type,
    condition_filter: item?.condition_filter ?? metric.condition_filter,
  };
}
