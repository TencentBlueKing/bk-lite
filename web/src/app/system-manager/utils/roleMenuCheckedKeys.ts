import type { Menu } from '@/app/system-manager/types/application';
import { isModuleBuiltinRole, moduleRoleDescription } from '@/app/system-manager/utils/moduleRoles';
import { isViewOperation, splitStoredPermissionMenu } from '@/app/system-manager/utils/permissionMenuTitles';

export function storedMenusToCheckedKeys(menus: string[]): Record<string, string[]> {
  return menus.reduce<Record<string, string[]>>((acc, item) => {
    const { menuName, operation } = splitStoredPermissionMenu(item);
    if (!menuName || !operation) {
      return acc;
    }
    const current = acc[menuName] || [];
    if (!current.includes(operation)) {
      current.push(operation);
    }
    acc[menuName] = current;
    return acc;
  }, {});
}

export function permissionSelectionSignature(checked: Record<string, string[]> | null | undefined): string {
  if (!checked) {
    return '';
  }
  return Object.keys(checked)
    .sort()
    .flatMap((menuName) => {
      const operations = [...new Set((checked[menuName] || []).filter(Boolean))].sort();
      return operations.map((operation) => `${menuName}-${operation}`);
    })
    .join('\n');
}

export function checkedKeysToStoredMenus(checked: Record<string, string[]>): string[] {
  return Object.entries(checked).flatMap(([menuName, operations]) =>
    operations.filter(Boolean).map((operation) => `${menuName}-${operation}`),
  );
}

export function collectMenuOperations(menus: Menu[]): Record<string, string[]> {
  const acc: Record<string, string[]> = {};
  const visit = (nodes: Menu[]) => {
    nodes.forEach((node) => {
      if (node.operation?.length) {
        acc[node.name] = [...node.operation];
      }
      if (node.children?.length) {
        visit(node.children);
      }
    });
  };
  visit(menus);
  return acc;
}

export function allCheckedKeys(menus: Menu[]): Record<string, string[]> {
  return collectMenuOperations(menus);
}

export function descendantOperationRefs(node: Menu): Array<{ name: string; operation: string }> {
  const own = (node.operation || []).map((operation) => ({ name: node.name, operation }));
  return [...own, ...(node.children || []).flatMap(descendantOperationRefs)];
}

export function menuNodeCheckState(
  node: Menu,
  checked: Record<string, string[]>,
): { checked: boolean; indeterminate: boolean } {
  const operations = descendantOperationRefs(node);
  const selected = operations.filter((item) => (checked[item.name] || []).includes(item.operation)).length;
  return {
    checked: operations.length > 0 && selected === operations.length,
    indeterminate: selected > 0 && selected < operations.length,
  };
}

export function applyMenuOperationToggle(
  checked: Record<string, string[]>,
  menuName: string,
  operation: string,
  nextChecked: boolean,
  menuOperations: string[],
): Record<string, string[]> {
  const current = checked[menuName] || [];
  if (!nextChecked) {
    return {
      ...checked,
      [menuName]: isViewOperation(operation) ? [] : current.filter((item) => item !== operation),
    };
  }
  const next = current.includes(operation) ? [...current] : [...current, operation];
  if (!isViewOperation(operation) && !next.some(isViewOperation)) {
    const viewOp = menuOperations.find((item) => item === 'View') ?? menuOperations.find(isViewOperation);
    if (viewOp && !next.includes(viewOp)) {
      next.push(viewOp);
    }
  }
  return { ...checked, [menuName]: next };
}

export function viewOnlyCheckedKeys(menus: Menu[]): Record<string, string[]> {
  const next: Record<string, string[]> = {};
  Object.entries(collectMenuOperations(menus)).forEach(([name, operations]) => {
    const views = operations.filter(isViewOperation);
    if (views.length > 0) {
      next[name] = views;
    }
  });
  return next;
}

export function filterMenusWithGrants(menus: Menu[], checked: Record<string, string[]>): Menu[] {
  const result: Menu[] = [];
  menus.forEach((menu) => {
    const children = menu.children ? filterMenusWithGrants(menu.children, checked) : undefined;
    const granted = (checked[menu.name] || []).length > 0;
    if (!granted && (!children || children.length === 0)) {
      return;
    }
    result.push({
      ...menu,
      children,
    });
  });
  return result;
}

export interface FlatMenuRow {
  name: string;
  title: string;
  operations: string[];
}

export function flattenMenuRows(menus: Menu[]): FlatMenuRow[] {
  const rows: FlatMenuRow[] = [];
  const visit = (nodes: Menu[]) => {
    nodes.forEach((node) => {
      if (node.operation?.length) {
        rows.push({
          name: node.name,
          title: node.display_name || node.name,
          operations: [...node.operation],
        });
      }
      if (node.children?.length) {
        visit(node.children);
      }
    });
  };
  visit(menus);
  return rows;
}

export function restrictRowsToGranted(
  rows: FlatMenuRow[],
  checked: Record<string, string[]>,
): FlatMenuRow[] {
  return rows.flatMap((row) => {
    const granted = new Set(checked[row.name] || []);
    const operations = row.operations.filter((operation) => granted.has(operation));
    return operations.length > 0 ? [{ ...row, operations }] : [];
  });
}

export function roleHasImplicitAllMenus(roleName?: string | null): boolean {
  return roleName === 'admin' || isModuleBuiltinRole(roleName);
}

export function implicitRoleAccessTip(
  roleKey: string | null | undefined,
  appLabel: string,
  t: (key: string, fallback?: string, values?: { app: string }) => string,
): string | null {
  if (roleKey === 'admin') {
    return t(
      'system.user.form.appAdminTip',
      '{app} 管理员拥有该应用全部菜单和操作，权限不在应用管理中配置。',
      { app: appLabel },
    );
  }
  const moduleTip = moduleRoleDescription(roleKey, appLabel, t);
  return moduleTip || null;
}

export function copiedRoleCheckedKeys(
  roleName: string | undefined,
  menus: Menu[],
  stored: string[],
): Record<string, string[]> {
  if (roleHasImplicitAllMenus(roleName)) {
    return allCheckedKeys(menus);
  }
  return storedMenusToCheckedKeys(stored);
}

export function canEditSharedRoleMenus(roleName: string, inherited: boolean): boolean {
  if (inherited || roleHasImplicitAllMenus(roleName)) {
    return false;
  }
  return true;
}
