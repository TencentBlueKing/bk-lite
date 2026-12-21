export type CardPhase = 'queued' | 'sent' | 'data' | 'empty' | 'failed';

export interface StarPageEffect {
  /** 过滤开着且这一页还没画出来：整页作废重等。 */
  rewait: boolean;
  /** 已经画好：另一边灭掉或清掉的只拿掉这些。 */
  dropRemoved: boolean;
  /** 已经画好且过滤开着：另一边新点的只查这一张。 */
  queryAdded: boolean;
}

/**
 * 还没画出来就整页重等，只发生在过滤开着的时候。
 * 过滤关着仍是滚到再查，不因为另一边点了星就整页变成正在加载。
 * 已经画好的，另一边灭掉或清掉的只拿掉这一张。
 */
export function starPageEffect(input: {
  hideEmpty: boolean;
  painted: boolean;
  added: boolean;
  removed: boolean;
}): StarPageEffect {
  if (!input.added && !input.removed) {
    return { rewait: false, dropRemoved: false, queryAdded: false };
  }
  if (!input.hideEmpty) {
    return { rewait: false, dropRemoved: false, queryAdded: false };
  }
  if (!input.painted) {
    return { rewait: true, dropRemoved: false, queryAdded: false };
  }
  return {
    rewait: false,
    dropRemoved: input.removed,
    queryAdded: input.added,
  };
}

/**
 * 大约 5 分钟只结算已经占到槽、发出去的那一张。
 * 先记成失败并放开这一路，页面先不要画。还没发出去的保持排队。
 */
export function applySentHoldTimeout(phase: CardPhase): {
  phase: CardPhase;
  countedFailed: boolean;
  paintNow: boolean;
} {
  if (phase !== 'sent') {
    return { phase, countedFailed: false, paintNow: false };
  }
  return { phase: 'failed', countedFailed: true, paintNow: false };
}

export function pageStillLoading(phases: CardPhase[]): boolean {
  return phases.some((phase) => phase === 'queued' || phase === 'sent');
}

/** 这一页该查的都有结果（含失败）之后，才可以一起画。 */
export function canPaintTogether(phases: CardPhase[]): boolean {
  return phases.length > 0 && !pageStillLoading(phases);
}

/** 过滤这一轮自己排队，不要把整页上百个请求塞进全站槽。 */
export const FILTERED_METRIC_ROUND_CONCURRENCY = 8;

interface RoundGateWaiter {
  still: () => boolean;
  resolve: (granted: boolean) => void;
}

export interface RoundGate {
  inFlight: number;
  waiters: RoundGateWaiter[];
  closed: boolean;
}

export function createRoundGate(): RoundGate {
  return { inFlight: 0, waiters: [], closed: false };
}

export function acquireRoundGate(gate: RoundGate, still: () => boolean): Promise<boolean> {
  if (gate.closed || !still()) {
    return Promise.resolve(false);
  }
  if (gate.inFlight < FILTERED_METRIC_ROUND_CONCURRENCY) {
    gate.inFlight += 1;
    return Promise.resolve(true);
  }
  return new Promise((resolve) => {
    gate.waiters.push({ still, resolve });
  });
}

export function releaseRoundGate(gate: RoundGate): void {
  gate.inFlight = Math.max(0, gate.inFlight - 1);
  grantWaitingRoundGate(gate);
}

export function closeRoundGate(gate: RoundGate): void {
  gate.closed = true;
  const pending = gate.waiters.splice(0);
  pending.forEach((waiter) => waiter.resolve(false));
}

function grantWaitingRoundGate(gate: RoundGate): void {
  while (
    !gate.closed
    && gate.inFlight < FILTERED_METRIC_ROUND_CONCURRENCY
    && gate.waiters.length
  ) {
    const waiter = gate.waiters.shift();
    if (!waiter) {
      return;
    }
    if (!waiter.still()) {
      waiter.resolve(false);
      continue;
    }
    gate.inFlight += 1;
    waiter.resolve(true);
  }
}

/**
 * 过滤轮次的身份。时间范围不放进来：切换时间或刷选只由 resetCounter 驱动一轮，
 * 避免 roundKey 和刷新各发一次。
 */
export function buildFilteredRoundKey(input: {
  activeTab: string;
  favoritePluginId: string;
  metricPage: number;
  metricIds: readonly number[];
  processFilterNames: readonly string[];
  favoritesOn: boolean;
  resetCounter: number;
  instanceId: string;
  monitorObjectId?: string;
}): string {
  const parts = [
    input.activeTab,
    input.favoritePluginId,
    String(input.metricPage),
    input.metricIds.join(','),
    input.processFilterNames.join('\u0001'),
    input.favoritesOn ? '1' : '0',
    String(input.resetCounter),
    input.instanceId,
  ];
  if (input.monitorObjectId != null) {
    parts.push(input.monitorObjectId);
  }
  return parts.join('|');
}
