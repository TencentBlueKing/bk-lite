/** 告警列表按创建时间过滤。参数名与 MonitorAlertFilter.created_at 一致。 */
export const ALERT_CREATED_AFTER = 'created_at_after';
export const ALERT_CREATED_BEFORE = 'created_at_before';

export interface AlertCreatedWindow {
  startMs: number;
  endMs: number;
}

const finiteWindow = (window?: AlertCreatedWindow | null): AlertCreatedWindow | null => {
  if (!window) return null;
  const startMs = Number(window.startMs);
  const endMs = Number(window.endMs);
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs <= startMs) return null;
  return { startMs, endMs };
};

/** 不传或窗口无效时返回空对象，调用方原有字段保持不变。 */
export const alertCreatedRangeParams = (window?: AlertCreatedWindow | null) => {
  const range = finiteWindow(window);
  if (!range) return {};
  return {
    [ALERT_CREATED_AFTER]: new Date(range.startMs).toISOString(),
    [ALERT_CREATED_BEFORE]: new Date(range.endMs).toISOString()
  };
};

export const appendAlertCreatedRange = (
  params: URLSearchParams,
  window?: AlertCreatedWindow | null
) => {
  const range = alertCreatedRangeParams(window);
  const after = range[ALERT_CREATED_AFTER];
  const before = range[ALERT_CREATED_BEFORE];
  if (after) params.set(ALERT_CREATED_AFTER, after);
  if (before) params.set(ALERT_CREATED_BEFORE, before);
  return params;
};

/** 告警中心页从 URL 读同一对参数。缺一个或顺序颠倒则忽略，页面保持原口径。 */
export const readAlertCreatedRange = (
  params: { get: (name: string) => string | null } | null | undefined
): AlertCreatedWindow | null => {
  const after = String(params?.get(ALERT_CREATED_AFTER) || '').trim();
  const before = String(params?.get(ALERT_CREATED_BEFORE) || '').trim();
  if (!after || !before) return null;
  return finiteWindow({ startMs: Date.parse(after), endMs: Date.parse(before) });
};
