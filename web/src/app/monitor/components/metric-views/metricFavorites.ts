/** 主机「进程」伪页签。关注键禁止用这串，调用方应传入真实插件 id。 */
export const HOST_PROCESS_METRICS_TAB = '__host_process_metrics__';

export const FAVORITE_KEY_SOFT_LIMIT = 200;
export const FAVORITE_VALUE_BYTE_LIMIT = 16 * 1024;

export interface FavoriteHabit {
  version: 1;
  keys: string[];
  favoritesOn: boolean;
}

export function favoriteHabitKey(monitorObjectId: string): string {
  return `metrics.favorites.${monitorObjectId}`;
}

/**
 * 关注稳定键。pluginId 必须是真实插件 id。
 * 进程页传入 processPluginId，不要传 `__host_process_metrics__`。
 */
export function metricFavoriteKey(pluginId: string, metricName: string): string {
  return `${pluginId}:${metricName}`;
}

/** 主机普通页用 Host 的对象 id；进程页用 Process 的对象 id。 */
export function favoriteMonitorObjectId(input: {
  hostMonitorObjectId: string;
  processMonitorObjectId?: string;
  processTab: boolean;
}): string {
  if (input.processTab && input.processMonitorObjectId) {
    return input.processMonitorObjectId;
  }
  return input.hostMonitorObjectId;
}

export function parseFavoriteHabit(raw: unknown): FavoriteHabit {
  const value = unwrapHabitPayload(raw);
  const record = value && typeof value === 'object' ? value as Record<string, unknown> : {};
  const keys = Array.isArray(record.keys)
    ? Array.from(new Set(record.keys.filter((item): item is string => typeof item === 'string')))
    : [];
  return {
    version: 1,
    keys,
    favoritesOn: record.favoritesOn === true,
  };
}

export function favoriteHabitBytes(value: FavoriteHabit): number {
  return new TextEncoder().encode(JSON.stringify({
    version: value.version,
    keys: value.keys,
    favoritesOn: value.favoritesOn,
  })).length;
}

export function isFavoriteOverLimit(value: FavoriteHabit): boolean {
  return value.keys.length > FAVORITE_KEY_SOFT_LIMIT
    || favoriteHabitBytes(value) > FAVORITE_VALUE_BYTE_LIMIT;
}

export function metricNamesByIds(
  groups: ReadonlyArray<{ child?: ReadonlyArray<{ id?: number; name?: string }> | null }>,
  metricIds: readonly number[],
): string[] {
  if (!metricIds.length) {
    return [];
  }
  const selected = new Set(metricIds);
  const names: string[] = [];
  groups.forEach((group) => {
    (group.child || []).forEach((item) => {
      if (item.id != null && selected.has(item.id)) {
        names.push(String(item.name || ''));
      }
    });
  });
  return names;
}

/** 勾选「我关注的指标」时，下拉新选中的名字里只要有未关注项，就要放开筛选。空选择表示回到全部，不在这里放开。 */
export function selectionIncludesUnfavorited(input: {
  pluginId: string;
  favoriteKeys: ReadonlySet<string>;
  names: readonly string[];
}): boolean {
  if (!input.pluginId || !input.names.length) {
    return false;
  }
  return input.names.some((name) => {
    const metricName = name.trim();
    if (!metricName) {
      return false;
    }
    return !input.favoriteKeys.has(metricFavoriteKey(input.pluginId, metricName));
  });
}

export function countEffectiveFavorites(input: {
  groups: ReadonlyArray<{ child?: ReadonlyArray<{ name?: string }> | null }>;
  pluginId: string;
  favoriteKeys: ReadonlySet<string>;
}): number {
  if (!input.pluginId || input.pluginId === HOST_PROCESS_METRICS_TAB) {
    return 0;
  }
  const matched = new Set<string>();
  input.groups.forEach((group) => {
    (group.child || []).forEach((item) => {
      const name = String(item.name || '').trim();
      if (!name) {
        return;
      }
      const key = metricFavoriteKey(input.pluginId, name);
      if (input.favoriteKeys.has(key)) {
        matched.add(key);
      }
    });
  });
  return matched.size;
}

/** 数量为 0 时不带括号，避免空的「(0)」。 */
export function favoriteFilterLabel(label: string, count: number): string {
  if (count <= 0) {
    return label;
  }
  return `${label} (${count})`;
}

/**
 * 勾选状态下，当前目录里已经没有有效关注时关掉筛选，回到全量。
 * 调用方仍在手动取消后的停留期内时，不要再把筛选自动勾回去。
 */
export function favoritesOnAfterCatalogChange(input: {
  favoritesOn: boolean;
  effectiveCount: number;
}): boolean {
  if (input.favoritesOn && input.effectiveCount <= 0) {
    return false;
  }
  return input.favoritesOn;
}

/** 关注名单和目录都到齐之前，不能开始指标曲线查询。 */
export function canQueryDirectoryMetrics(input: {
  favoriteObjectId: string;
  favoritesReady: boolean;
  bootstrapReady: boolean;
}): boolean {
  if (!input.favoriteObjectId) {
    return true;
  }
  return input.favoritesReady && input.bootstrapReady;
}

export type FavoriteToggleDecision =
  | { type: 'ignore' }
  | { type: 'over-limit' }
  | { type: 'confirm-remove'; key: string }
  | { type: 'apply'; habit: FavoriteHabit };

/**
 * 空心星要点亮，实心星要取消。
 * `remove=true` 才是取消；调用方不能把「当前未关注」直接当成 remove。
 */
export function resolveFavoriteToggle(input: {
  ready: boolean;
  loadFailed: boolean;
  pluginId: string;
  metricName: string;
  keys: readonly string[];
  favoritesOn: boolean;
}): FavoriteToggleDecision {
  const metricName = input.metricName.trim();
  if (!input.ready || input.loadFailed || !input.pluginId || !metricName) {
    return { type: 'ignore' };
  }
  if (input.pluginId === HOST_PROCESS_METRICS_TAB) {
    return { type: 'ignore' };
  }
  const key = metricFavoriteKey(input.pluginId, metricName);
  const starred = input.keys.includes(key);
  if (starred && input.favoritesOn) {
    return { type: 'confirm-remove', key };
  }
  const keys = starred
    ? input.keys.filter((item) => item !== key)
    : input.keys.concat(key);
  const habit: FavoriteHabit = {
    version: 1,
    keys,
    favoritesOn: input.favoritesOn,
  };
  if (isFavoriteOverLimit(habit)) {
    return { type: 'over-limit' };
  }
  return { type: 'apply', habit };
}

export const FAVORITE_HABIT_EVENT = 'bk-lite-favorite-habit';

export interface FavoriteHabitMessage {
  monitorObjectId: string;
  habit: FavoriteHabit;
}

let favoriteChannel: BroadcastChannel | null | undefined;

function habitChannel(): BroadcastChannel | null {
  if (typeof window === 'undefined' || typeof BroadcastChannel === 'undefined') {
    return null;
  }
  if (favoriteChannel === undefined) {
    favoriteChannel = new BroadcastChannel('bk-lite-metric-favorites');
  }
  return favoriteChannel;
}

export function publishFavoriteHabit(monitorObjectId: string, habit: FavoriteHabit): void {
  const detail: FavoriteHabitMessage = {
    monitorObjectId,
    habit: {
      version: 1,
      keys: habit.keys.slice(),
      favoritesOn: habit.favoritesOn,
    },
  };
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(FAVORITE_HABIT_EVENT, { detail }));
  }
  habitChannel()?.postMessage(detail);
}

export function subscribeFavoriteHabit(
  listener: (message: FavoriteHabitMessage) => void,
): () => void {
  if (typeof window === 'undefined') {
    return () => undefined;
  }
  const onEvent = (event: Event) => {
    const detail = (event as CustomEvent<FavoriteHabitMessage>).detail;
    if (detail?.monitorObjectId) {
      listener(detail);
    }
  };
  window.addEventListener(FAVORITE_HABIT_EVENT, onEvent);
  const channel = habitChannel();
  const onMessage = (event: MessageEvent<FavoriteHabitMessage>) => {
    if (event.data?.monitorObjectId) {
      listener(event.data);
    }
  };
  channel?.addEventListener('message', onMessage);
  return () => {
    window.removeEventListener(FAVORITE_HABIT_EVENT, onEvent);
    channel?.removeEventListener('message', onMessage);
  };
}

function unwrapHabitPayload(raw: unknown): unknown {
  if (!raw || typeof raw !== 'object') {
    return raw;
  }
  const record = raw as Record<string, unknown>;
  if ('keys' in record || 'favoritesOn' in record || 'version' in record) {
    return raw;
  }
  if ('data' in record) {
    return unwrapHabitPayload(record.data);
  }
  return raw;
}
