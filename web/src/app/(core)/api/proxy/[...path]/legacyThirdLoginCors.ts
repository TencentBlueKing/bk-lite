export const LEGACY_THIRD_LOGIN_EXCHANGE_PATH = '/api/proxy/core/api/legacy_third_login/exchange';
export const LEGACY_THIRD_LOGIN_LOGOUT_PATH = '/api/proxy/core/api/logout';

function normalizedProxyPath(pathname: string): string {
  return pathname.endsWith('/') ? pathname.slice(0, -1) : pathname;
}

export function isLegacyThirdLoginExchangePath(pathname: string): boolean {
  return normalizedProxyPath(pathname) === LEGACY_THIRD_LOGIN_EXCHANGE_PATH;
}

export function isLegacyThirdLoginLogoutPath(pathname: string): boolean {
  return normalizedProxyPath(pathname) === LEGACY_THIRD_LOGIN_LOGOUT_PATH;
}

export function isLegacyThirdLoginCorsPath(pathname: string): boolean {
  return isLegacyThirdLoginExchangePath(pathname) || isLegacyThirdLoginLogoutPath(pathname);
}
