/** 多于两段时返回模块根；两段及更浅返回 null，调用方不跳转也不整页刷新。 */
export function moduleRootPath(pathname: string): string | null {
  const segments = pathname.split('/').filter(Boolean);
  if (segments.length > 2) {
    return `/${segments.slice(0, 2).join('/')}`;
  }
  return null;
}
