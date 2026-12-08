import type { ClientData } from '@/types/index';

export function canEnterAppManage(app: Pick<ClientData, 'name' | 'is_build_in'>): boolean {
  return Boolean(app.is_build_in) && app.name !== 'ops-console';
}

export function enterableManageApps(apps: ClientData[]): ClientData[] {
  return apps.filter(canEnterAppManage);
}

export function manageAppSwitchHref(
  pathname: string,
  search: string | URLSearchParams | null | undefined,
  nextClientId: string,
  nextAppId?: string,
): string {
  const params = new URLSearchParams(
    typeof search === 'string'
      ? (search.startsWith('?') ? search.slice(1) : search)
      : (search ?? undefined),
  );
  params.set('clientId', nextClientId);
  if (nextAppId) {
    params.set('id', nextAppId);
  }
  const query = params.toString();
  return query ? `${pathname}?${query}` : pathname;
}
