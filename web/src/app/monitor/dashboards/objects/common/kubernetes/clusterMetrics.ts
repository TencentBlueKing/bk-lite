import type { MetricUnit } from '../../../shared/types';

// 健康色与阈值(命名常量)
export const HEALTH_GREEN = '#27c274';
export const HEALTH_AMBER = '#faad14';
export const HEALTH_RED = '#ff4d4f';
export const NEUTRAL_BLUE = '#2f6bff';
export const RING_REST = '#e8edf5';
export const RING_DONE = '#dfe5ef';    // 良性终态(Succeeded):更浅的中性
export const NEUTRAL_INK = '#1f2937';  // KPI 数值「健康/中性」深色
export const SATURATION_WARN = 70;
export const SATURATION_CRIT = 85;

export interface ClusterQuery {
  query: string;
  unit: MetricUnit;
}

// 趋势图的三条线 metric 配置(用于 toMetricSeries / buildMetricItem)
export const buildTrendMetrics = (QUERIES: Record<string, ClusterQuery>) => [
  { name: 'memPct', display_name: '内存使用率', description: '集群内存使用率。', unit: 'percent' as MetricUnit, query: QUERIES.memPct.query, color: HEALTH_GREEN },
  { name: 'cpuPct', display_name: 'CPU 使用率', description: '集群 CPU 使用率。', unit: 'percent' as MetricUnit, query: QUERIES.cpuPct.query, color: NEUTRAL_BLUE },
  { name: 'diskPct', display_name: '磁盘使用率', description: '集群磁盘使用率。', unit: 'percent' as MetricUnit, query: QUERIES.diskPct.query, color: '#ff8a1f' }
];

// 并发与分组(hero 先到,面板后到)
export const QUERY_CONCURRENCY = 6;
export const QUERY_GROUPS: Record<string, string[]> = {
  hero: ['collection', 'nodesReady', 'nodesTotal', 'podPhase', 'podsTotal', 'namespaces', 'deployTotal', 'deployDegraded', 'dsTotal', 'dsDegraded', 'stsTotal', 'stsDegraded', 'crashloop', 'restarts1h', 'memPct', 'cpuPct', 'diskPct'],
  panels: ['deployPct', 'stsPct', 'dsPct', 'cpuAllocatable', 'cpuRequests', 'cpuUsedCores', 'memAllocatable', 'memRequests', 'memUsedBytes', 'nodeMemTop', 'restartTop', 'topPodCpu', 'topPodMem', 'topNsMem']
};
