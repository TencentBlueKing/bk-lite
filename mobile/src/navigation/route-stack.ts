export const MOBILE_ROOT_ROUTES = new Set([
  '/',
  '/login',
  '/todo',
  '/monitor',
  '/assets',
  '/workbench',
  '/profile',
]);

export interface MobileRouteHistory {
  entries: readonly string[];
  index: number;
}

export const EMPTY_MOBILE_ROUTE_HISTORY: MobileRouteHistory = {
  entries: [],
  index: -1,
};

export type MobileRoutePopDirection = 'back' | 'forward';

export function normalizeMobilePathname(pathname: string) {
  return pathname.replace(/\/+$/, '') || '/';
}

export function mobileRouteLocation(pathname: string, search = '') {
  const normalizedPathname = normalizeMobilePathname(pathname.split(/[?#]/, 1)[0] || '/');
  if (!search || search === '?') return normalizedPathname;
  return `${normalizedPathname}${search.startsWith('?') ? search : `?${search}`}`;
}

export function mobileRoutePathname(location: string) {
  return normalizeMobilePathname(location.split(/[?#]/, 1)[0] || '/');
}

export function canMobileRouteHistoryGoBack(history: MobileRouteHistory) {
  return history.index > 0;
}

function routeHistoryEntry(location: string) {
  const pathname = mobileRoutePathname(location);
  return MOBILE_ROOT_ROUTES.has(pathname) ? pathname : location;
}

function findHistoryIndex(
  entries: readonly string[],
  location: string,
  from: number,
  step: -1 | 1,
) {
  const entry = routeHistoryEntry(location);
  for (let index = from; index >= 0 && index < entries.length; index += step) {
    if (entries[index] === entry) return index;
  }
  return -1;
}

function moveHistoryIndex(
  history: MobileRouteHistory,
  location: string,
  direction: MobileRoutePopDirection,
) {
  const step = direction === 'back' ? -1 : 1;
  const nextIndex = findHistoryIndex(history.entries, location, history.index + step, step);
  return nextIndex >= 0 ? { entries: [...history.entries], index: nextIndex } : null;
}

/** 用 entries + index 记账，popState 才能区分后退和前进，重复地址也不会截断前进项。 */
export function reduceMobileRouteHistory(
  history: MobileRouteHistory,
  location: string,
  options: {
    popState: boolean;
    replace?: boolean;
    popDirection?: MobileRoutePopDirection;
    popIndex?: number | null;
  },
): MobileRouteHistory {
  const entry = routeHistoryEntry(location);
  const entries = [...history.entries];
  const { index } = history;

  if (options.popState) {
    if (
      typeof options.popIndex === 'number'
      && options.popIndex >= 0
      && options.popIndex < entries.length
      && entries[options.popIndex] === entry
    ) {
      return { entries, index: options.popIndex };
    }
    if (options.popDirection) {
      return moveHistoryIndex(history, location, options.popDirection)
        ?? { entries: [entry], index: 0 };
    }
    const previousMatches = index > 0 && entries[index - 1] === entry;
    const nextMatches = index >= 0 && index < entries.length - 1 && entries[index + 1] === entry;
    if (previousMatches && !nextMatches) return { entries, index: index - 1 };
    if (nextMatches && !previousMatches) return { entries, index: index + 1 };
    if (previousMatches) return { entries, index: index - 1 };
    const backIndex = findHistoryIndex(entries, location, index - 1, -1);
    if (backIndex >= 0) return { entries, index: backIndex };
    const forwardIndex = findHistoryIndex(entries, location, index + 1, 1);
    if (forwardIndex >= 0) return { entries, index: forwardIndex };
    return { entries: [entry], index: 0 };
  }

  const normalizedPathname = mobileRoutePathname(location);
  if (MOBILE_ROOT_ROUTES.has(normalizedPathname)) {
    return { entries: [entry], index: 0 };
  }

  if (options.replace && index >= 0) {
    if (entries[index] === entry) return { entries, index };
    const nextEntries = [...entries];
    nextEntries[index] = entry;
    return { entries: nextEntries, index };
  }

  if (index >= 0 && entries[index] === entry) {
    return { entries, index };
  }

  const nextEntries = index >= 0 ? entries.slice(0, index + 1) : [];
  nextEntries.push(entry);
  return { entries: nextEntries, index: nextEntries.length - 1 };
}
