import { listNodeHostedCollectors } from '@/app/node-manager/utils/collectorConfig';
import type { ImmediateRun, ImmediateTaskView } from './immediateCollectionProgress';

export type DependencyTone = 'normal' | 'abnormal' | 'warning' | 'muted';

const TELEGRAF_STATUS_KEY: Record<string, { labelKey: string; tone: DependencyTone }> = {
  '0': { labelKey: 'node-manager.cloudregion.node.normal', tone: 'normal' },
  '1': { labelKey: 'node-manager.cloudregion.node.unknown', tone: 'muted' },
  '2': { labelKey: 'node-manager.cloudregion.node.error', tone: 'abnormal' },
  '3': { labelKey: 'node-manager.cloudregion.node.stopped', tone: 'warning' },
  '4': { labelKey: 'node-manager.cloudregion.node.notStarted', tone: 'muted' },
  '10': { labelKey: 'node-manager.cloudregion.node.installing', tone: 'warning' },
  '11': { labelKey: 'node-manager.cloudregion.node.notStarted', tone: 'muted' },
  '12': { labelKey: 'node-manager.cloudregion.node.failInstall', tone: 'warning' },
};

export function showsDependencyStatus(run: ImmediateRun | null) {
  if (!run || run.stage !== 'failed') return false;
  const stage = run.error_stage || 'dispatch';
  return stage === 'dispatch' || stage === 'collect';
}

export function dependencyNodeId(task: ImmediateTaskView | null) {
  const id = task?.access_point?.[0]?.id;
  return id == null ? '' : String(id).trim();
}

export function positiveRegionId(value: unknown): number | null {
  if (typeof value === 'number' && Number.isInteger(value) && value > 0) return value;
  if (typeof value === 'string' && /^[1-9]\d*$/.test(value)) return Number(value);
  if (value && typeof value === 'object' && 'id' in value) {
    return positiveRegionId((value as { id?: unknown }).id);
  }
  return null;
}

export function hintedCloudRegion(task: ImmediateTaskView | null) {
  const point = task?.access_point?.[0] as { cloud_region_id?: unknown; cloud_region?: unknown; cloud?: unknown } | undefined;
  return positiveRegionId(point?.cloud_region_id ?? point?.cloud_region ?? point?.cloud);
}

export function nodeCloudRegion(node: unknown) {
  if (!node || typeof node !== 'object') return null;
  const record = node as { cloud_region_id?: unknown; cloud_region?: unknown };
  return positiveRegionId(record.cloud_region_id ?? record.cloud_region);
}

export function firstNodeItem(payload: unknown) {
  if (!payload || typeof payload !== 'object') return null;
  const items = (payload as { items?: unknown }).items;
  if (!Array.isArray(items) || !items.length || typeof items[0] !== 'object') return null;
  return items[0] as Record<string, unknown>;
}

export function telegrafStatus(node: unknown) {
  const collectors = listNodeHostedCollectors(node as { status?: { collectors?: unknown; collectors_install?: unknown } } | null);
  const match = collectors.find((item) => String(item.collector_name || item.name || '').trim().toLowerCase() === 'telegraf');
  if (!match) return TELEGRAF_STATUS_KEY['1'];
  return TELEGRAF_STATUS_KEY[String(match.status ?? '')] || TELEGRAF_STATUS_KEY['1'];
}

export function stargazerStatus(detail: unknown) {
  const services = detail && typeof detail === 'object' ? (detail as { services?: unknown }).services : null;
  const service = Array.isArray(services)
    ? services.find((item) => item && typeof item === 'object' && String((item as { name?: unknown }).name || '').toLowerCase() === 'stargazer')
    : null;
  if (!service || typeof service !== 'object') {
    return { labelKey: 'node-manager.cloudregion.node.unknown', tone: 'muted' as const };
  }
  const record = service as { deployment_status?: unknown; health_status?: unknown; status?: unknown };
  if (record.deployment_status === 'not_deployed' || record.status === 'not_deployed') {
    return { labelKey: 'node-manager.cloudregion.environment.notDeployed', tone: 'muted' as const };
  }
  if (record.health_status === 'normal' || record.status === 'normal') {
    return { labelKey: 'node-manager.cloudregion.environment.normal', tone: 'normal' as const };
  }
  if (record.health_status === 'abnormal' || record.status === 'error') {
    return { labelKey: 'node-manager.cloudregion.environment.abnormal', tone: 'abnormal' as const };
  }
  return { labelKey: 'node-manager.cloudregion.node.unknown', tone: 'muted' as const };
}

export function telegrafNodeHref(nodeId: string, cloudRegionId: number, ip = '') {
  const params = new URLSearchParams({
    cloud_region_id: String(cloudRegionId),
    node_id: nodeId,
    panel: 'status',
  });
  const address = ip.trim();
  if (address) params.set('node_ip', address);
  return `/node-manager/cloudregion/node?${params.toString()}`;
}

export function stargazerHref(cloudRegionId: number) {
  return `/node-manager/cloudregion/environment?cloud_region_id=${cloudRegionId}`;
}
