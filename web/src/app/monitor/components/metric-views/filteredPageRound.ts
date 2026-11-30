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
