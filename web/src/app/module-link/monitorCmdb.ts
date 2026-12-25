import type { ClientData } from '@/types';
import { hasAppAccess } from '@/context/appCapabilities/access';

const MONITOR_OBJECT_TO_CMDB_MODEL: Record<string, string> = {
  Host: 'host',
  Switch: 'switch',
  Router: 'router',
  Firewall: 'firewall',
  Loadbalance: 'loadbalance',
  'Hardware Server': 'physcial_server',
  Mysql: 'mysql',
  Postgres: 'postgresql',
  MSSQL: 'mssql',
  InfluxDB: 'influxdb',
  Oracle: 'oracle',
  Redis: 'redis',
  MongoDB: 'mongodb',
  ElasticSearch: 'es',
  Apache: 'apache',
  Tomcat: 'tomcat',
  Nginx: 'nginx',
  RabbitMQ: 'rabbitmq',
  Kafka: 'kafka',
  Zookeeper: 'zookeeper',
  ActiveMQ: 'activemq',
  Minio: 'minio',
  Etcd: 'etcd',
  Haproxy: 'haproxy',
  'Docker Container': 'docker',
};

export const MONITOR_SYNC_MODEL_IDS = new Set(Object.values(MONITOR_OBJECT_TO_CMDB_MODEL));

export const hasMonitorCmdbAccess = (
  clientData: ClientData[] | undefined | null,
  clientLoading: boolean,
) => !clientLoading && hasAppAccess(clientData, 'cmdb') && hasAppAccess(clientData, 'monitor');

const PLATFORM_MODEL_PREFIXES = [
  'k8s_',
  'aliyun',
  'qcloud',
  'hwcloud',
  'vmware_',
  'fusioninsight',
  'volcengine',
];

export const isPlatformTreeModel = (modelId: string) => {
  const text = String(modelId || '').trim();
  return PLATFORM_MODEL_PREFIXES.some((prefix) => text.startsWith(prefix));
};

export const builtinCmdbModelId = (objectName: string) => {
  const text = String(objectName || '').trim();
  if (!text) return null;
  return MONITOR_OBJECT_TO_CMDB_MODEL[text] || null;
};

export const canOpenCmdbLink = (
  clientData: ClientData[] | undefined | null,
  clientLoading: boolean,
  objectName: string,
) => {
  if (!hasMonitorCmdbAccess(clientData, clientLoading)) return false;
  const modelId = builtinCmdbModelId(objectName);
  if (!modelId) return false;
  return !isPlatformTreeModel(modelId);
};

export const LINK_FOLLOW_UP_LIMIT = 100;

export type LinkFollowUpSource = 'selection' | 'created';

export const monitorToCmdbFollowUpTitleKey = (
  source: LinkFollowUpSource,
  overflow: boolean,
) => {
  if (source === 'created' && overflow) return 'monitor.integrations.syncToCmdbFollowUpOverflow';
  if (source === 'created') return 'monitor.integrations.syncToCmdbFollowUpConfirm';
  return 'monitor.integrations.syncToCmdbConfirm';
};

export interface LinkFollowUpOffer {
  ids: string[];
  overflow: number;
}

export const buildLinkFollowUpOffer = (
  rawIds: unknown[] | undefined | null,
  createdCount?: number,
): LinkFollowUpOffer | null => {
  const seen = new Set<string>();
  for (const value of rawIds || []) {
    const id = String(value ?? '').trim();
    if (id) seen.add(id);
  }
  if (!seen.size) return null;
  const ids = Array.from(seen).slice(0, LINK_FOLLOW_UP_LIMIT);
  const counted = Number(createdCount);
  const total = Number.isFinite(counted) && counted > seen.size ? counted : seen.size;
  return { ids, overflow: Math.max(0, total - ids.length) };
};

export const buildMonitorToCmdbFollowUp = (
  clientData: ClientData[] | undefined | null,
  clientLoading: boolean,
  objectName: string,
  rawIds: unknown[] | undefined | null,
  createdCount?: number,
) => {
  if (!canOpenCmdbLink(clientData, clientLoading, objectName)) return null;
  return buildLinkFollowUpOffer(rawIds, createdCount);
};
