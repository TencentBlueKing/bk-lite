export const TODO_PAGE_SIZE = 20;
export const ACTIVE_ALERT_STATUSES = ['unassigned', 'pending', 'processing'] as const;

/** 与 Web `useNotifiedStateMap` 对齐：空值视为未通知 */
export function alertNotifyStatusKey(status: string | null | undefined): 'not_notified' | 'success' | 'failed' | 'partial_success' | string {
  const normalized = (status || '').trim();
  if (!normalized) return 'not_notified';
  return normalized;
}

export type TodoViewKey = 'mine' | 'open' | 'high';
export type AlertStatus = typeof ACTIVE_ALERT_STATUSES[number] | 'closed' | string;
export type AlertAction = 'assign' | 'acknowledge' | 'reassign' | 'close';
export type AlertSearchField = 'title' | 'content' | 'alert_id';

export interface AlertLevel {
  id: number;
  levelId: number;
  displayName: string;
  color: string;
  icon: string;
}

/** Server 告警等级 ID：0 是合法最高等级，空值不得被 Number() 误转为 0。 */
export function parseAlertLevelId(value: unknown): number | null {
  if (typeof value !== 'number' && typeof value !== 'string') return null;
  if (typeof value === 'string' && !value.trim()) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export interface TodoAlert {
  id: number;
  alertId: string;
  title: string;
  content: string;
  status: AlertStatus;
  levelId: string;
  duration: string;
  operators: string[];
  operatorDisplay: string;
  sourceName: string;
  sourceNames: string[];
  pushSourceIds: string[];
  owners: string[];
  resourceId: string;
  resourceName: string;
  resourceType: string;
  monitorObjects: AlertMonitorObject[];
  notifyStatus: string;
  notifyTotal: number;
  createdAt: string;
  updatedAt: string;
  firstEventTime: string;
  lastEventTime: string;
  eventCount: number;
}

export interface AlertMonitorObject {
  monitorId: string;
  resourceType: string;
  resourceName: string;
}

export const RELATED_ALERTS_TIME_WINDOW = 60;
export const RELATED_ALERTS_LIMIT = 20;
export const RELATED_ALERT_CLEAR_THRESHOLD = 50;

export const RELATED_MATCH_REASON_KEYS = {
  关键事件: 'keyEvent',
  相同服务: 'sameService',
  相同位置: 'sameLocation',
  相同资源: 'sameResource',
  相关指标: 'relatedMetric',
  相关告警: 'relatedAlert',
} as const;

export type RelatedMatchReasonKey = typeof RELATED_MATCH_REASON_KEYS[keyof typeof RELATED_MATCH_REASON_KEYS];

export interface RelatedAlertItem {
  id: number;
  alertId: string;
  title: string;
  levelId: string;
  status: string;
  similarityScore: number;
  matchReason: string;
}

export interface RelatedAlertsResult {
  items: RelatedAlertItem[];
}

export interface RelatedAlertGroups {
  clearlyRelated: RelatedAlertItem[];
  maybeRelated: RelatedAlertItem[];
}

export interface AlertObjectDisplay {
  hideObjectType: boolean;
  objectType: string;
  objectLines: string[];
}

export interface AlertEvent {
  id: number;
  eventId: string;
  title: string;
  description: string;
  levelId: string;
  status: string;
  sourceName: string;
  resourceName: string;
  receivedAt: string;
  startTime: string;
  endTime: string;
}

export interface AlertChange {
  id: number;
  action: string;
  operator: string;
  operatorObject: string;
  overview: string;
  createdAt: string;
}

export interface AlertAssignee {
  id: string;
  username: string;
  displayName: string;
}

export interface PageResult<T> {
  count: number;
  items: T[];
}

export type AlertEventPaginationStatus = 'idle' | 'loading' | 'ready' | 'error';

export interface AlertEventPaginationState {
  items: AlertEvent[];
  count: number;
  page: number;
  generation: number;
  status: AlertEventPaginationStatus;
  loadingMore: boolean;
  failedPage: number | null;
}

export type AlertEventPaginationAction =
  | { type: 'reset'; generation: number }
  | { type: 'load-started'; generation: number; page: number; append: boolean }
  | { type: 'load-succeeded'; generation: number; page: number; append: boolean; result: PageResult<AlertEvent> }
  | { type: 'load-failed'; generation: number; page: number; append: boolean };

export const INITIAL_ALERT_EVENT_PAGINATION_STATE: AlertEventPaginationState = {
  items: [],
  count: 0,
  page: 0,
  generation: 0,
  status: 'idle',
  loadingMore: false,
  failedPage: null,
};

/** 事件列表首屏失败可整区重试；追加失败必须保留已加载页和失败页码。 */
export function reduceAlertEventPagination(
  state: AlertEventPaginationState,
  action: AlertEventPaginationAction,
): AlertEventPaginationState {
  if (action.type === 'reset') {
    return { ...INITIAL_ALERT_EVENT_PAGINATION_STATE, items: [], generation: action.generation };
  }
  if (action.generation !== state.generation) return state;
  if (action.type === 'load-started') {
    return action.append
      ? { ...state, loadingMore: true }
      : { ...state, status: 'loading', loadingMore: false, failedPage: null };
  }
  if (action.type === 'load-succeeded') {
    return {
      items: action.append
        ? mergePage(state.items, action.result.items, (item) => item.id)
        : action.result.items,
      count: action.result.count,
      page: action.page,
      generation: state.generation,
      status: 'ready',
      loadingMore: false,
      failedPage: null,
    };
  }
  return action.append
    ? { ...state, status: 'ready', loadingMore: false, failedPage: action.page }
    : { ...state, status: 'error', loadingMore: false, failedPage: action.page };
}

export interface AlertListQuery {
  page: number;
  page_size: number;
  activate?: string;
  my_alert?: string;
  level?: string;
  title?: string;
  content?: string;
  alert_id?: string;
}

export function buildPresetQuery(
  view: TodoViewKey,
  page: number,
  highestLevelId?: number | null,
): AlertListQuery | null {
  const base: AlertListQuery = { page, page_size: TODO_PAGE_SIZE, activate: 'true' };
  if (view === 'mine') return { ...base, my_alert: 'true' };
  if (view === 'open') return base;
  if (highestLevelId === null || highestLevelId === undefined) return null;
  return { ...base, level: String(highestLevelId) };
}

export function buildSearchQuery(
  field: AlertSearchField,
  keyword: string,
  page: number,
): AlertListQuery | null {
  const value = keyword.trim();
  if (!value) return null;
  return {
    page,
    page_size: TODO_PAGE_SIZE,
    [field]: value,
  };
}

export function selectHighestLevel(levels: readonly AlertLevel[]): AlertLevel | null {
  return levels
    .filter((level) => Number.isFinite(level.levelId))
    .slice()
    .sort((left, right) => left.levelId - right.levelId)[0] ?? null;
}

export function mergePage<T>(current: readonly T[], next: readonly T[], keyOf: (item: T) => string | number) {
  const merged = new Map(current.map((item) => [keyOf(item), item]));
  for (const item of next) merged.set(keyOf(item), item);
  return Array.from(merged.values());
}

export function availableAlertActions(
  alert: Pick<TodoAlert, 'status' | 'operators'>,
  username: string,
  canEdit: boolean,
): AlertAction[] {
  if (!canEdit) return [];
  if (alert.status === 'unassigned') return ['assign'];
  const isOperator = alert.operators.includes(username);
  if (alert.status === 'pending' && isOperator) return ['acknowledge'];
  if (alert.status === 'processing' && isOperator) return ['reassign', 'close'];
  return [];
}

const PRIMARY_ACTION_ORDER: AlertAction[] = ['acknowledge', 'assign', 'close', 'reassign'];

/** 在可用动作中选出唯一主操作，其余作为次要操作展示。 */
export function primaryAlertAction(actions: readonly AlertAction[]): AlertAction | null {
  return PRIMARY_ACTION_ORDER.find((action) => actions.includes(action)) ?? null;
}

export function formatAlertCount(count: number): string {
  if (!Number.isFinite(count) || count <= 0) return '';
  return count > 99 ? '99+' : String(count);
}

export function alertRequestErrorKind(error: unknown): 'forbidden' | 'missing' | 'error' {
  if (!(error instanceof Error)) return 'error';
  if (/API Error:\s*403\b/.test(error.message)) return 'forbidden';
  if (/API Error:\s*404\b/.test(error.message)) return 'missing';
  return 'error';
}

export function isPermissionDenied(error: unknown) {
  return alertRequestErrorKind(error) === 'forbidden';
}

function asRecord(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null ? value as Record<string, unknown> : {};
}

function asText(value: unknown) {
  return value === null || value === undefined ? '' : String(value);
}

function asNumber(value: unknown) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function asStringList(value: unknown) {
  return Array.isArray(value) ? value.map(asText).map((item) => item.trim()).filter(Boolean) : [];
}

export function isEnglishLocale(locale: string | null | undefined) {
  return (locale || '').toLowerCase().startsWith('en');
}

export function displayPlaceholder(value: string | null | undefined) {
  const normalized = (value || '').trim();
  return normalized || '--';
}

export function joinDisplayList(values: readonly string[], locale: string | null | undefined) {
  const items = values.map((item) => item.trim()).filter(Boolean);
  if (!items.length) return '--';
  return items.join(isEnglishLocale(locale) ? ', ' : '、');
}

export function mapMonitorObjects(value: unknown): AlertMonitorObject[] {
  if (!Array.isArray(value)) return [];
  return value.map((entry) => {
    const item = asRecord(entry);
    return {
      monitorId: asText(item.monitor_id),
      resourceType: asText(item.resource_type),
      resourceName: asText(item.resource_name),
    };
  });
}

export function mapTodoAlert(value: unknown): TodoAlert {
  const item = asRecord(value);
  return {
    id: asNumber(item.id),
    alertId: asText(item.alert_id),
    title: asText(item.title),
    content: asText(item.content),
    status: asText(item.status),
    levelId: asText(item.level),
    duration: asText(item.duration),
    operators: asStringList(item.operator),
    operatorDisplay: asText(item.operator_user),
    sourceName: asText(item.source_name),
    sourceNames: asStringList(item.source_names),
    pushSourceIds: asStringList(item.push_source_ids),
    owners: asStringList(item.owners),
    resourceId: asText(item.resource_id),
    resourceName: asText(item.resource_name),
    resourceType: asText(item.resource_type),
    monitorObjects: mapMonitorObjects(item.monitor_objects),
    notifyStatus: asText(item.notify_status),
    notifyTotal: asNumber(item.notify_total),
    createdAt: asText(item.created_at),
    updatedAt: asText(item.updated_at),
    firstEventTime: asText(item.first_event_time),
    lastEventTime: asText(item.last_event_time),
    eventCount: asNumber(item.event_count),
  };
}

export function formatAlertNotifyLabel(
  status: string | null | undefined,
  total: number,
  translate: (key: string, fallback?: string) => string,
  countSuffix: (count: number) => string,
) {
  const notifyKey = alertNotifyStatusKey(status);
  const label = translate(`todo.notifyStatus.${notifyKey}`, status || translate('todo.notifyStatus.not_notified'));
  if (notifyKey === 'not_notified' || !(total > 0)) return label;
  return `${label}${countSuffix(total)}`;
}

export function formatMonitorObjectLine(
  object: Pick<AlertMonitorObject, 'resourceType' | 'resourceName'>,
  locale: string | null | undefined,
) {
  const separator = isEnglishLocale(locale) ? ': ' : '：';
  return `${displayPlaceholder(object.resourceType)}${separator}${displayPlaceholder(object.resourceName)}`;
}

/** 口径 1A：有 monitor_objects 时隐藏对象类型，对象逐条展示；否则分开展示且空值 `--`，不回退 resourceId/sourceName。 */
export function formatAlertObjectDisplay(
  alert: Pick<TodoAlert, 'monitorObjects' | 'resourceType' | 'resourceName'>,
  locale: string | null | undefined,
): AlertObjectDisplay {
  if (alert.monitorObjects.length > 0) {
    return {
      hideObjectType: true,
      objectType: '--',
      objectLines: alert.monitorObjects.map((object) => formatMonitorObjectLine(object, locale)),
    };
  }
  return {
    hideObjectType: false,
    objectType: displayPlaceholder(alert.resourceType),
    objectLines: [displayPlaceholder(alert.resourceName)],
  };
}

export function relatedMatchReasonKey(reason: string): RelatedMatchReasonKey | null {
  return RELATED_MATCH_REASON_KEYS[reason as keyof typeof RELATED_MATCH_REASON_KEYS] ?? null;
}

export function isAlertPrimaryKey(id: unknown): id is number {
  return typeof id === 'number' && Number.isInteger(id) && id > 0;
}

export function mapRelatedAlertItem(value: unknown): RelatedAlertItem {
  const item = asRecord(value);
  return {
    id: asNumber(item.id),
    alertId: asText(item.alert_id),
    title: asText(item.title),
    levelId: asText(item.level),
    status: asText(item.status),
    similarityScore: asNumber(item.similarity_score),
    matchReason: asText(item.match_reason),
  };
}

export function mapRelatedAlertsResult(value: unknown): RelatedAlertsResult {
  const item = asRecord(value);
  const items = Array.isArray(item.items)
    ? item.items.map(mapRelatedAlertItem).filter((entry) => isAlertPrimaryKey(entry.id))
    : [];
  return { items };
}

export function groupRelatedAlerts(items: readonly RelatedAlertItem[]): RelatedAlertGroups {
  return {
    clearlyRelated: items.filter((item) => item.similarityScore >= RELATED_ALERT_CLEAR_THRESHOLD),
    maybeRelated: items.filter((item) => item.similarityScore < RELATED_ALERT_CLEAR_THRESHOLD),
  };
}

/** 详情已成功加载后，related 的 403 显示无权限，404 显示不存在；result=false 与其它错误可重试。 */
export function relatedAlertSectionErrorKind(error: unknown): 'forbidden' | 'missing' | 'error' {
  const kind = alertRequestErrorKind(error);
  if (kind === 'forbidden' || kind === 'missing') return kind;
  return 'error';
}

export function isStaleAlertScopedResponse(
  request: { aborted: boolean; generation: number; alertPk: number },
  current: { generation: number; alertPk: number },
) {
  return request.aborted
    || request.generation !== current.generation
    || request.alertPk !== current.alertPk;
}
