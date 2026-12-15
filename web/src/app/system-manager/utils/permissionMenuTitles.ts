import type { Menu } from '@/app/system-manager/types/application';

export interface AppMenuTitleNode {
  name?: string;
  title?: string;
  url?: string;
  children?: AppMenuTitleNode[];
}

const CLIENT_MENU_APP: Record<string, string> = {
  node: 'node-manager',
  patch: 'patch-manager',
};

function menuAppName(clientId: string): string {
  return CLIENT_MENU_APP[clientId] ?? clientId;
}

function belongsToApp(url: string | undefined, clientId: string): boolean {
  if (!url || !clientId) return false;
  const appName = url.split('/').filter(Boolean)[0];
  return appName === menuAppName(clientId);
}

interface MenuTitleEntry {
  title: string;
  groupTitle: string;
}

function collectAppMenuTitles(menus: AppMenuTitleNode[], clientId: string): Map<string, MenuTitleEntry> {
  const titles = new Map<string, MenuTitleEntry>();

  const visit = (nodes: AppMenuTitleNode[] | undefined, groupTitle: string | null) => {
    for (const node of nodes ?? []) {
      if (node.name && node.title && !titles.has(node.name)) {
        titles.set(node.name, {
          title: node.title,
          groupTitle: groupTitle || node.title,
        });
      }
      if (node.children?.length) {
        visit(node.children, node.title || groupTitle);
      }
    }
  };

  for (const root of menus) {
    if (!belongsToApp(root.url, clientId)) continue;
    visit([root], null);
  }

  return titles;
}

function groupTitleForChildren(node: Menu, titles: Map<string, MenuTitleEntry>): string | undefined {
  let selected: string | undefined;
  for (const child of node.children ?? []) {
    const groupTitle = titles.get(child.name)?.groupTitle;
    if (!groupTitle) continue;
    if (!selected) {
      selected = groupTitle;
      continue;
    }
    if (groupTitle !== selected) return undefined;
  }
  return selected;
}

function applyTitle(node: Menu, titles: Map<string, MenuTitleEntry>): Menu {
  const title = titles.get(node.name)?.title || groupTitleForChildren(node, titles);
  return {
    ...node,
    display_name: title || node.display_name,
    children: node.children?.map((child) => applyTitle(child, titles)),
  };
}

export function localizePermissionMenus(
  permissionMenus: Menu[],
  appMenus: AppMenuTitleNode[],
  clientId: string,
): Menu[] {
  const titles = collectAppMenuTitles(appMenus, clientId);
  return permissionMenus.map((node) => applyTitle(node, titles));
}

export const PERMISSION_OPERATION_I18N_PREFIX = 'system.role.permission.ops';

export function permissionOperationLabel(
  operation: string,
  t: (key: string, fallback?: string) => string,
): string {
  return t(`${PERMISSION_OPERATION_I18N_PREFIX}.${operation}`, operation);
}

export function menuTitleIndex(menus: AppMenuTitleNode[]): Map<string, string> {
  const titles = new Map<string, string>();
  const visit = (nodes?: AppMenuTitleNode[]) => {
    for (const node of nodes ?? []) {
      if (node.name && node.title && !titles.has(node.name)) {
        titles.set(node.name, node.title);
      }
      if (node.children?.length) {
        visit(node.children);
      }
    }
  };
  visit(menus);
  return titles;
}

export function formatStoredPermissionMenu(
  stored: string,
  titles: Map<string, string>,
  t: (key: string, fallback?: string) => string,
): string {
  const [menuName, ...operationParts] = stored.split('-');
  const operation = operationParts.join('-');
  const menuTitle = titles.get(menuName) || menuName;
  if (!operation) {
    return menuTitle;
  }
  return `${menuTitle} / ${permissionOperationLabel(operation, t)}`;
}

export interface StoredRoleMenuRow {
  roleId: number;
  menus: string[];
}

export interface RoleMenuTreeNode {
  key?: string | number;
  title?: unknown;
  display_name?: string;
  children?: Array<{ key?: string | number }>;
}

export interface MergedRoleMenuGroup {
  appKey: string;
  appNode?: RoleMenuTreeNode;
  menus: string[];
  roleIds: number[];
}

export function splitStoredPermissionMenu(stored: string): { menuName: string; operation: string } {
  const [menuName, ...operationParts] = stored.split('-');
  return { menuName, operation: operationParts.join('-') };
}

export function isViewOperation(operation: string): boolean {
  const normalized = operation.trim();
  return normalized === 'View' || normalized === '查看' || normalized === '查看脚本';
}

export function groupStoredRoleMenus(
  rows: StoredRoleMenuRow[],
  roleTree: RoleMenuTreeNode[],
): MergedRoleMenuGroup[] {
  const byApp = new Map<string, MergedRoleMenuGroup>();
  rows.forEach((row) => {
    if (row.menus.length === 0) {
      return;
    }
    const appNode = roleTree.find((app) =>
      (app.children || []).some((child) => Number(child.key) === row.roleId),
    );
    const appKey = appNode ? String(appNode.key) : '';
    const current = byApp.get(appKey) ?? { appKey, appNode, menus: [], roleIds: [] };
    if (!current.roleIds.includes(row.roleId)) {
      current.roleIds.push(row.roleId);
    }
    row.menus.forEach((menu) => {
      if (!current.menus.includes(menu)) {
        current.menus.push(menu);
      }
    });
    byApp.set(appKey, current);
  });
  return [...byApp.values()];
}
