import { PORTAL_HOME_PATH } from '@/utils/route';

export interface HomepageLandingResolution {
  dashboard_id?: number | string | null;
  fallback?: string | null;
}

export interface EffectiveHomepageEntry {
  dashboardId?: number | null;
}

const dashboardHref = (id: string | number) =>
  `${PORTAL_HOME_PATH}?dashboard_id=${encodeURIComponent(String(id))}`;

export const effectiveHomepageHref = (entry: EffectiveHomepageEntry | null | undefined): string =>
  entry?.dashboardId ? dashboardHref(entry.dashboardId) : PORTAL_HOME_PATH;

// 接口返回的 0 是有效值。Logo 和偏好里的数字 0 仍按未配置处理。
export const hrefAfterOrgInit = (
  resolution: HomepageLandingResolution | null | undefined,
): string | null => {
  const id = resolution?.dashboard_id;
  return id != null && String(id).trim() ? dashboardHref(id) : null;
};

const FALLBACK_QUERY = 'homepage_fallback';

const normalizePathname = (pathname: string) => {
  if (pathname.length > 1 && pathname.endsWith('/')) {
    return pathname.replace(/\/+$/, '');
  }
  return pathname || '/';
};

const parseTarget = (targetUrl: string, origin?: string): URL | null => {
  try {
    if (/^[a-z][a-z0-9+.-]*:/i.test(targetUrl)) {
      const absolute = new URL(targetUrl);
      if (!origin) {
        return null;
      }
      if (absolute.origin !== new URL(origin).origin) {
        return null;
      }
      return absolute;
    }
    return new URL(targetUrl, origin || 'http://localhost');
  } catch {
    return null;
  }
};

export const isBarePortalHomeTarget = (targetUrl: string, origin?: string): boolean => {
  const url = parseTarget(targetUrl, origin);
  return !!url && isPortalHomePath(url.pathname) && !url.searchParams.get('dashboard_id')?.trim();
};

export const homepageLandingHref = (
  targetUrl: string,
  resolution: HomepageLandingResolution | null | undefined,
  origin?: string,
): string => {
  if (!isBarePortalHomeTarget(targetUrl, origin)) {
    return targetUrl;
  }
  const dashboard = hrefAfterOrgInit(resolution);
  if (dashboard) return dashboard;
  if (resolution?.fallback === 'missing' || resolution?.fallback === 'org') {
    return `${PORTAL_HOME_PATH}?${FALLBACK_QUERY}=${resolution.fallback}`;
  }
  return targetUrl;
};

export const isDashboardHomepagePath = (
  pathname: string | null | undefined,
  search: string | { get: (name: string) => string | null } | null | undefined,
): boolean => {
  if (normalizePathname(pathname || '') !== PORTAL_HOME_PATH) {
    return false;
  }
  const dashboardId = typeof search === 'string'
    ? new URLSearchParams(search.replace(/^\?/, '')).get('dashboard_id')
    : search?.get('dashboard_id');
  return Boolean(dashboardId && dashboardId.trim());
};

/** 是否在门户首页落地路径（含裸工作台与带 dashboard_id 的仪表盘首页）。 */
export const isPortalHomePath = (pathname: string | null | undefined): boolean => {
  const path = normalizePathname(pathname || '');
  return path === PORTAL_HOME_PATH || path === '/';
};

export interface PreferenceLandingState {
  personal_mode: 'follow' | 'workbench' | 'dashboard';
  personal_dashboard_id?: number | null;
  global_mode: 'workbench' | 'dashboard';
  global_dashboard_id?: number | null;
}

/** 根据已保存的偏好算出门户首页落地 URL。 */
export const preferenceLandingHref = (
  state: PreferenceLandingState | null | undefined,
): string => {
  if (!state || state.personal_mode === 'workbench') return PORTAL_HOME_PATH;
  if (state.personal_mode === 'dashboard' && state.personal_dashboard_id) {
    return dashboardHref(state.personal_dashboard_id);
  }
  return state.global_mode === 'dashboard' && state.global_dashboard_id
    ? dashboardHref(state.global_dashboard_id)
    : PORTAL_HOME_PATH;
};

const normalizeLocationKey = (pathname: string, search: string): string => {
  const path = normalizePathname(pathname || '');
  const params = new URLSearchParams(search.replace(/^\?/, ''));
  const dashboardId = params.get('dashboard_id')?.trim();
  if (dashboardId) {
    return `${path}?dashboard_id=${dashboardId}`;
  }
  return path;
};

/**
 * 当前已在门户首页时，若新偏好落地 URL 与当前不一致则返回目标；
 * 不在首页、或已在目标上则返回 null（不导航）。
 */
export const homepagePreferenceNavigationTarget = (
  pathname: string | null | undefined,
  search: string | null | undefined,
  state: PreferenceLandingState | null | undefined,
): string | null => {
  if (!isPortalHomePath(pathname)) {
    return null;
  }
  const target = preferenceLandingHref(state);
  const current = normalizeLocationKey(pathname || '', search || '');
  const [path, query = ''] = target.split('?');
  const next = normalizeLocationKey(path, query);
  return current === next ? null : target;
};

const readLandingPayload = (payload: unknown): HomepageLandingResolution | null => {
  if (!payload || typeof payload !== 'object') {
    return null;
  }
  const body = payload as { result?: boolean; data?: HomepageLandingResolution };
  if (body.result === false) {
    return null;
  }
  if (body.data && typeof body.data === 'object') {
    return body.data;
  }
  if ('dashboard_id' in body || 'fallback' in body) {
    return body as HomepageLandingResolution;
  }
  return null;
};

/** 仅当登录目标是裸工作台时查询首页配置。失败时保持原目标，避免登录中断。 */
export const resolvePostLoginHref = async (
  targetUrl: string,
  token: string | undefined,
  origin?: string,
): Promise<string> => {
  if (!token || !isBarePortalHomeTarget(targetUrl, origin)) {
    return targetUrl;
  }
  try {
    const response = await fetch('/api/proxy/operation_analysis/api/homepage/landing/', {
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/json',
      },
      credentials: 'include',
    });
    if (!response.ok) {
      return targetUrl;
    }
    const resolution = readLandingPayload(await response.json());
    if (!resolution) {
      return targetUrl;
    }
    return homepageLandingHref(targetUrl, resolution, origin);
  } catch {
    return targetUrl;
  }
};
