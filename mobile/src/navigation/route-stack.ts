export const MOBILE_ROOT_ROUTES = new Set([
  '/',
  '/login',
  '/todo',
  '/monitor',
  '/assets',
  '/workbench',
  '/profile',
]);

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

/** 返回栈按 pathname + query 记账，同页不同 id 才能形成 A -> B -> C。 */
export function reduceMobileRouteStack(
  stack: readonly string[],
  location: string,
  options: { popState: boolean; replace?: boolean },
): string[] {
  const normalizedPathname = mobileRoutePathname(location);
  if (MOBILE_ROOT_ROUTES.has(normalizedPathname)) {
    return [normalizedPathname];
  }

  const previousRoute = stack.at(-2);
  if (options.popState || previousRoute === location) {
    const routeIndex = stack.lastIndexOf(location);
    return routeIndex >= 0 ? stack.slice(0, routeIndex + 1) : [location];
  }
  if (options.replace && stack.length > 0) {
    if (stack.at(-1) === location) return [...stack];
    return [...stack.slice(0, -1), location];
  }
  if (stack.at(-1) !== location) {
    return [...stack, location];
  }
  return [...stack];
}
