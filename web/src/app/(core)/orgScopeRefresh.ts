import type { Group } from '@/types/index';

/** 多于两段时返回模块根；两段及更浅返回 null，调用方不跳转也不整页刷新。 */
export function moduleRootPath(pathname: string): string | null {
  const segments = pathname.split('/').filter(Boolean);
  if (segments.length > 2) {
    return `/${segments.slice(0, 2).join('/')}`;
  }
  return null;
}

/** 只含选中节点的祖先，不含自身，避免把子节点一并展开。 */
export function ancestorKeys(groups: Group[], selectedId: string): string[] {
  const ancestors: string[] = [];
  const walk = (nodes: Group[], stack: string[]): boolean => {
    for (const node of nodes) {
      if (node.id === selectedId) {
        ancestors.push(...stack);
        return true;
      }
      if (node.subGroups?.length && walk(node.subGroups, [...stack, node.id])) {
        return true;
      }
    }
    return false;
  };
  walk(groups, []);
  return ancestors;
}
