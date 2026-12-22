/**
 * 本 Tab 内的监控查询槽位。
 * 弹窗 / 看板 / 列表合计最多 N 路（默认 8），避免一人叠请求打满 PG。
 */

export const SITE_METRIC_REQUEST_SLOT_HARD_CAP = 16;
export const SITE_METRIC_REQUEST_SLOT_LIMIT = readSlotLimit(
  process.env.NEXT_PUBLIC_MONITOR_METRIC_SLOT_LIMIT,
  8
);
export const SITE_METRIC_REQUEST_SLOT_HOLD_TIMEOUT_MS = 60_000;
type SlotRelease = () => void;

/** Axios GenericAbortSignal 与 DOM AbortSignal 的最小交集。 */
interface SlotAbortSignal {
  readonly aborted: boolean;
  addEventListener?: (type: 'abort', listener: () => void) => void;
  removeEventListener?: (type: 'abort', listener: () => void) => void;
}

interface LocalWaiter {
  resolve: (release: SlotRelease) => void;
  reject: (error: unknown) => void;
  signal?: SlotAbortSignal;
  onAbort?: () => void;
  holdTimeoutMs?: number;
  onHoldTimeout?: () => void;
}

let localInFlight = 0;
const localWaiters: LocalWaiter[] = [];
let acquiredTotal = 0;
let recycledTotal = 0;
let busyTotal = 0;
let elevationCount = 0;

export function getActiveSiteMetricSlotLimit(): number {
  return elevationCount > 0 ? SITE_METRIC_REQUEST_SLOT_HARD_CAP : SITE_METRIC_REQUEST_SLOT_LIMIT;
}

/** 过滤开着查这一页时，把全站同时张数临时用到现有上限 16，查完恢复。 */
export function elevateSiteMetricSlotLimitToHardCap(): () => void {
  elevationCount += 1;
  pumpLocal();
  let released = false;
  return () => {
    if (released) {
      return;
    }
    released = true;
    elevationCount = Math.max(0, elevationCount - 1);
  };
}

function readSlotLimit(raw: string | undefined, fallback: number): number {
  const parsed = raw == null || raw === '' ? fallback : Number(raw);
  if (!Number.isFinite(parsed)) {
    return fallback;
  }
  return Math.min(SITE_METRIC_REQUEST_SLOT_HARD_CAP, Math.max(1, Math.floor(parsed)));
}

function abortError(): DOMException {
  return new DOMException('The operation was aborted.', 'AbortError');
}

export function getSiteMetricInFlightCount(): number {
  return localInFlight;
}

export function getSiteMetricRequestSlotStats() {
  return {
    limit: SITE_METRIC_REQUEST_SLOT_LIMIT,
    inFlight: localInFlight,
    queued: localWaiters.length,
    acquiredTotal,
    recycledTotal,
    busyTotal,
  };
}

export function shouldLimitMonitorQueryUrl(url?: string): boolean {
  if (!url) {
    return false;
  }
  const path = url.split('?')[0];
  return (
    /\/monitor\/api\/metrics_instance\/query_by_metric(_range)?\/?$/.test(path) ||
    /\/monitor\/api\/monitor_instance\/[^/]+\/(list|search|effective_plugins|display_metrics|chain_status|chain|chain\/diagnose)\/?$/.test(
      path
    ) ||
    /\/monitor\/api\/metrics\/[^/]+\/vm-fields\/?$/.test(path) ||
    /\/monitor\/api\/metrics\/?$/.test(path) ||
    /\/monitor\/api\/monitor_plugin\/?$/.test(path)
  );
}

function grantLocal(waiter: LocalWaiter): void {
  localInFlight += 1;
  acquiredTotal += 1;
  let released = false;
  const holdTimeoutMs = waiter.holdTimeoutMs ?? SITE_METRIC_REQUEST_SLOT_HOLD_TIMEOUT_MS;
  const timer = setTimeout(() => {
    recycledTotal += 1;
    waiter.onHoldTimeout?.();
    release();
  }, holdTimeoutMs);
  const release = () => {
    if (released) {
      return;
    }
    released = true;
    clearTimeout(timer);
    localInFlight = Math.max(0, localInFlight - 1);
    pumpLocal();
  };
  waiter.resolve(release);
}

function pumpLocal() {
  while (localInFlight < getActiveSiteMetricSlotLimit() && localWaiters.length) {
    const next = localWaiters.shift();
    if (!next) {
      break;
    }
    if (next.signal?.aborted) {
      next.reject(abortError());
      continue;
    }
    if (next.onAbort) {
      next.signal?.removeEventListener?.('abort', next.onAbort);
    }
    grantLocal(next);
  }
}

function acquireLocalSlot(
  signal?: SlotAbortSignal,
  holdTimeoutMs?: number,
  onHoldTimeout?: () => void,
): Promise<SlotRelease> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(abortError());
      return;
    }
    const waiter: LocalWaiter = { resolve, reject, signal, holdTimeoutMs, onHoldTimeout };
    waiter.onAbort = () => {
      const index = localWaiters.indexOf(waiter);
      if (index >= 0) {
        localWaiters.splice(index, 1);
      }
      reject(abortError());
    };
    signal?.addEventListener?.('abort', waiter.onAbort);
    if (localInFlight < getActiveSiteMetricSlotLimit()) {
      signal?.removeEventListener?.('abort', waiter.onAbort);
      grantLocal(waiter);
      return;
    }
    busyTotal += 1;
    localWaiters.push(waiter);
  });
}

export async function acquireMetricRequestSlot(options?: {
  signal?: SlotAbortSignal;
  holdTimeoutMs?: number;
  onHoldTimeout?: () => void;
}): Promise<SlotRelease> {
  if (options?.signal?.aborted) {
    throw abortError();
  }
  return acquireLocalSlot(options?.signal, options?.holdTimeoutMs, options?.onHoldTimeout);
}

export async function waitForSiteMetricSlot(
  isCurrentGeneration: () => boolean,
  options?: { intervalMs?: number; sleep?: (ms: number) => Promise<void>; signal?: SlotAbortSignal }
): Promise<boolean> {
  const intervalMs = options?.intervalMs ?? 30;
  const sleep =
    options?.sleep ??
    ((ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)));
  while (getSiteMetricInFlightCount() >= getActiveSiteMetricSlotLimit()) {
    if (options?.signal?.aborted || !isCurrentGeneration()) {
      return false;
    }
    await sleep(intervalMs);
  }
  return isCurrentGeneration() && !options?.signal?.aborted;
}
