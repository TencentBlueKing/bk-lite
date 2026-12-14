import {
  alertCreatedRangeParams,
  appendAlertCreatedRange,
  type AlertCreatedWindow
} from '@/app/monitor/utils/alertCreatedRange';

/** 概览告警抽屉与 KPI 计数共用的活跃告警查询。只查当前实例，不放宽到全租户。 */
export const HOST_ALERT_PAGE_SIZE = 50;

/** 概览事件轨原来的条数。计数与事件同一次请求，不再另打 page_size=1。 */
export const HOST_OVERVIEW_ALERT_PAGE_SIZE = 20;

export type { AlertCreatedWindow };

export interface HostAlertQueryOptions {
  /** 创建时间窗。不传时不带 created_at_after / created_at_before。 */
  window?: AlertCreatedWindow | null;
  /** 为 true 时不带 status_in。默认仍只查 new。 */
  allStatuses?: boolean;
}

export const activeHostAlertParams = (
  instanceId: string,
  page: number,
  pageSize: number,
  options?: HostAlertQueryOptions
) => {
  const range = alertCreatedRangeParams(options?.window);
  if (options?.allStatuses) {
    return {
      monitor_instance_id: instanceId,
      page,
      page_size: pageSize,
      ...range
    };
  }
  return {
    monitor_instance_id: instanceId,
    status_in: 'new' as unknown as string[],
    page,
    page_size: pageSize,
    ...range
  };
};

/**
 * 概览只打这一次：KPI 用 count，事件轨用 results。
 * 不传 options 时 status_in 仍是 new，计数不会混入已恢复/关闭。
 */
export const overviewHostAlertParams = (
  instanceId: string,
  options?: HostAlertQueryOptions
) => (
  activeHostAlertParams(instanceId, 1, HOST_OVERVIEW_ALERT_PAGE_SIZE, options)
);

/**
 * 告警抽屉「首次」时间。当天只写钟点，跨天补月日，跨年补年份。
 * 各专业盘共用 HostAlertDrawer。
 */
export const alertFirstSeenClock = (
  value: string | null | undefined,
  now: Date,
  format: (iso: string, pattern: string) => string
) => {
  if (!value || !Number.isFinite(Date.parse(value))) return '';
  const day = format(value, 'YYYY-MM-DD');
  const today = format(now.toISOString(), 'YYYY-MM-DD');
  if (!day || day === 'Invalid Date' || !today || today === 'Invalid Date') return '';
  const pattern = day.slice(0, 4) !== today.slice(0, 4)
    ? 'YYYY-MM-DD HH:mm'
    : day !== today
      ? 'MM-DD HH:mm'
      : 'HH:mm';
  const formatted = format(value, pattern);
  if (!formatted || formatted === 'Invalid Date') return '';
  return formatted;
};

/** new 未恢复；closed 已关闭；recovered 以及其他状态算已恢复。只给 Nginx 全状态路径用。 */
export const hostAlertRecoveryLabel = (status: string) => {
  if (status === 'new') return '未恢复';
  if (status === 'closed') return '已关闭';
  return '已恢复';
};

export const buildHostAlertCenterHref = (
  objectId: string,
  instanceId: string,
  window?: AlertCreatedWindow | null
) => {
  const params = new URLSearchParams();
  if (objectId) params.set('objId', objectId);
  if (instanceId) params.set('instanceId', instanceId);
  appendAlertCreatedRange(params, window);
  const query = params.toString();
  return query ? `/monitor/event/alert?${query}` : '/monitor/event/alert';
};

export interface HostAlertRecord {
  id: string | number;
  level: string;
  content: string;
  status: string;
  created_at?: string;
  updated_at?: string;
  start_event_time?: string | null;
  end_event_time?: string | null;
  policy?: { name?: string | null } | null;
}

const LEVEL_RANK: Record<string, number> = {
  critical: 0,
  error: 1,
  warning: 2
};

const textField = (value: unknown) => (typeof value === 'string' ? value : '');

export const hostAlertRecency = (row: HostAlertRecord) => {
  const raw = row.updated_at || row.end_event_time || row.created_at || row.start_event_time || '';
  const time = Date.parse(String(raw));
  return Number.isFinite(time) ? time : 0;
};

/** 高严重度在前；同级较新的在前。未知级别沉底。 */
export const compareHostAlerts = (left: HostAlertRecord, right: HostAlertRecord) => {
  const rankDelta = (LEVEL_RANK[left.level] ?? 99) - (LEVEL_RANK[right.level] ?? 99);
  if (rankDelta !== 0) return rankDelta;
  return hostAlertRecency(right) - hostAlertRecency(left);
};

export const sortHostAlerts = (rows: HostAlertRecord[]) => [...rows].sort(compareHostAlerts);

export const normalizeHostAlerts = (results: unknown): HostAlertRecord[] => {
  if (!Array.isArray(results)) return [];
  const rows: HostAlertRecord[] = [];
  for (const item of results) {
    if (!item || typeof item !== 'object') continue;
    const row = item as Record<string, unknown>;
    if (row.id == null || row.id === '') continue;
    const policyRaw = row.policy;
    const policy = policyRaw && typeof policyRaw === 'object'
      ? { name: textField((policyRaw as { name?: unknown }).name) }
      : null;
    rows.push({
      id: row.id as string | number,
      level: textField(row.level),
      content: textField(row.content),
      status: textField(row.status),
      created_at: textField(row.created_at) || undefined,
      updated_at: textField(row.updated_at) || undefined,
      start_event_time: textField(row.start_event_time) || null,
      end_event_time: textField(row.end_event_time) || null,
      policy
    });
  }
  return rows;
};

export const mergeHostAlerts = (current: HostAlertRecord[], incoming: HostAlertRecord[]) => {
  const seen = new Set(current.map((row) => String(row.id)));
  const next = [...current];
  for (const row of incoming) {
    const key = String(row.id);
    if (seen.has(key)) continue;
    seen.add(key);
    next.push(row);
  }
  return sortHostAlerts(next);
};

export const readAlertCount = (payload: { count?: unknown } | null | undefined, fallback: number) => (
  typeof payload?.count === 'number' ? payload.count : fallback
);

export const isCanceledRequest = (error: unknown) => {
  if (!error || typeof error !== 'object') return false;
  const name = 'name' in error ? String(error.name) : '';
  const code = 'code' in error ? String(error.code) : '';
  return name === 'CanceledError' || name === 'AbortError' || code === 'ERR_CANCELED';
};
