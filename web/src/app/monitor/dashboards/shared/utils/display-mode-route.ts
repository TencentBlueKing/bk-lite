export type DashboardDisplayMode = 'dashboard' | 'metrics' | 'interfaces';

const DISPLAY_MODE_PARAM = 'view';

export const getDashboardDisplayModeFromParams = (
  params: URLSearchParams
): DashboardDisplayMode => {
  const view = params.get(DISPLAY_MODE_PARAM);
  if (view === 'metrics') return 'metrics';
  if (view === 'interfaces') return 'interfaces';
  return 'dashboard';
};

export const setDashboardDisplayModeInParams = (
  params: URLSearchParams,
  mode: DashboardDisplayMode
) => {
  const next = new URLSearchParams(params.toString());
  if (mode === 'metrics' || mode === 'interfaces') {
    next.set(DISPLAY_MODE_PARAM, mode);
  } else {
    next.delete(DISPLAY_MODE_PARAM);
  }
  return next;
};

export const preserveDashboardDisplayMode = (
  nextParams: URLSearchParams,
  currentParams: URLSearchParams
) => setDashboardDisplayModeInParams(
  nextParams,
  getDashboardDisplayModeFromParams(currentParams)
);
