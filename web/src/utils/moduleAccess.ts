import type { Group } from '@/types/index';
import { getClientIdFromRoute, mapClientName } from '@/utils/route';

export const MODULE_ADMIN_ROLE = 'module_admin';
export const MODULE_AUDITOR_ROLE = 'module_auditor';

export function moduleClientIdFromPath(pathname?: string | null): string {
  return mapClientName(getClientIdFromRoute(pathname));
}

const MODULE_PRIVILEGE_EXCLUDED = new Set(['system-manager', 'ops-console']);

export function hasModulePrivilege(roles: string[] | undefined, pathname?: string | null): boolean {
  const clientId = moduleClientIdFromPath(pathname);
  if (!clientId || MODULE_PRIVILEGE_EXCLUDED.has(clientId)) {
    return false;
  }
  const names = roles || [];
  return names.includes(`${clientId}--${MODULE_ADMIN_ROLE}`) || names.includes(`${clientId}--${MODULE_AUDITOR_ROLE}`);
}

export function containsAuthorizedGroup(nodes: Group[], id: string): boolean {
  return nodes.some((node) =>
    (String(node.id) === id && Boolean(node.hasAuth))
    || Boolean(node.subGroups && containsAuthorizedGroup(node.subGroups, id)),
  );
}

export function isModuleReadOnly(roles: string[] | undefined, pathname?: string | null, platformAdmin = false): boolean {
  if (platformAdmin || !hasModulePrivilege(roles, pathname)) return false;
  const names = roles || [];
  const clientId = moduleClientIdFromPath(pathname);
  return names.includes('auditor') || !names.includes(`${clientId}--${MODULE_ADMIN_ROLE}`);
}

export function resolveOperableGroupTree(
  groupTree: Group[] | undefined,
  moduleGroupTree: Group[] | undefined,
  roles: string[] | undefined,
  pathname?: string | null,
): Group[] {
  const moduleTree = moduleGroupTree || [];
  if (hasModulePrivilege(roles, pathname) && moduleTree.length > 0) {
    return moduleTree;
  }
  return groupTree || [];
}

function visitModuleGroups(nodes: Group[], visit: (group: Group) => void): void {
  for (const node of nodes) {
    visit(node);
    if (node.subGroups?.length) visitModuleGroups(node.subGroups, visit);
  }
}

// Display names only: hasAuth controls selection, not whether an existing name can be shown.
export function resolveModuleGroupNameDirectory(
  flatGroups: Group[] | undefined,
  moduleGroupTree: Group[] | undefined,
  roles: string[] | undefined,
  pathname?: string | null,
): Group[] {
  if (!hasModulePrivilege(roles, pathname) || !moduleGroupTree?.length) {
    return flatGroups || [];
  }
  const directory = new Map((flatGroups || []).map((group) => [String(group.id), group]));
  visitModuleGroups(moduleGroupTree, (node) => directory.set(String(node.id), node));
  return Array.from(directory.values());
}

export function resolveOperableFlatGroups(
  flatGroups: Group[] | undefined,
  moduleGroupTree: Group[] | undefined,
  roles: string[] | undefined,
  pathname?: string | null,
): Group[] {
  if (!hasModulePrivilege(roles, pathname) || !moduleGroupTree?.length) {
    return flatGroups || [];
  }
  const groups: Group[] = [];
  visitModuleGroups(moduleGroupTree, (node) => {
    if (node.hasAuth) groups.push(node);
  });
  return groups;
}
