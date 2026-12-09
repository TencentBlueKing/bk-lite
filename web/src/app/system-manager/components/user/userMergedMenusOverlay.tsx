'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Empty, Spin } from 'antd';
import { CaretRightOutlined, CloseOutlined } from '@ant-design/icons';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import UserRoleMenuGrid from './userRoleMenuGrid';
import { useTranslation } from '@/utils/i18n';
import { useMenus } from '@/context/menus';
import { useRoleApi } from '@/app/system-manager/api/application';
import {
  groupStoredRoleMenus,
  isViewOperation,
  localizePermissionMenus,
  menuTitleIndex,
  permissionOperationLabel,
  splitStoredPermissionMenu,
  type MergedRoleMenuGroup,
} from '@/app/system-manager/utils/permissionMenuTitles';
import { extractTextFromTitle, resolveRoleTreeLabel } from '@/app/system-manager/utils/roleTreeUtils';
import {
  allCheckedKeys,
  flattenMenuRows,
  roleHasImplicitAllMenus,
  storedMenusToCheckedKeys,
  viewOnlyCheckedKeys,
} from '@/app/system-manager/utils/roleMenuCheckedKeys';
import { MODULE_AUDITOR_ROLE } from '@/app/system-manager/utils/moduleRoles';
import type { Menu } from '@/app/system-manager/types/application';
import { USER_EDIT_DRAWER_WIDTH, USER_ROLE_PREVIEW_WIDTH } from './userDrawerVisual';

interface UserMergedMenusOverlayProps {
  open: boolean;
  onClose: () => void;
  roleIds: number[];
  roleTreeData: TreeDataNode[];
  title?: string;
  showHint?: boolean;
}

interface OverlayOp {
  key: string;
  label: string;
  granted: boolean;
}

interface OverlayRow {
  key: string;
  menuTitle: string;
  view: boolean;
  operate: boolean;
  source: string;
  operations: OverlayOp[];
  children?: OverlayRow[];
}

function groupLabel(appNode: TreeDataNode | undefined, t: (key: string, fallback?: string) => string): string {
  if (!appNode) {
    return t('system.user.form.menuAppMissing');
  }
  return extractTextFromTitle(resolveRoleTreeLabel(appNode, t));
}

function menusByName(menus: string[]): Map<string, string[]> {
  const grouped = new Map<string, string[]>();
  menus.forEach((stored) => {
    const { menuName, operation } = splitStoredPermissionMenu(stored);
    if (!operation) {
      return;
    }
    const current = grouped.get(menuName) ?? [];
    if (!current.includes(operation)) {
      current.push(operation);
    }
    grouped.set(menuName, current);
  });
  return grouped;
}

function catalogChildren(
  appKey: string,
  menus: Menu[],
  roleKey: string,
  t: (key: string, fallback?: string, values?: Record<string, string>) => string,
): OverlayRow[] {
  const checked = roleKey === MODULE_AUDITOR_ROLE ? viewOnlyCheckedKeys(menus) : allCheckedKeys(menus);
  return flattenMenuRows(menus).map((row) => {
    const granted = new Set(checked[row.name] || []);
    return {
      key: `${appKey}:${row.name}`,
      menuTitle: row.title,
      view: [...granted].some(isViewOperation),
      operate: [...granted].some((operation) => operation && !isViewOperation(operation)),
      source: '',
      operations: row.operations.map((operation) => ({
        key: operation,
        label: permissionOperationLabel(operation, t),
        granted: granted.has(operation),
      })),
    };
  });
}

function menuChildren(
  appKey: string,
  appMenus: string[],
  titles: Map<string, string>,
  t: (key: string, fallback?: string, values?: Record<string, string>) => string,
): OverlayRow[] {
  return [...menusByName(appMenus).entries()].map(([menuName, operations]) => ({
    key: `${appKey}:${menuName}`,
    menuTitle: titles.get(menuName) || menuName,
    view: operations.some(isViewOperation),
    operate: operations.some((operation) => operation && !isViewOperation(operation)),
    source: '',
    operations: operations.map((operation) => ({
      key: operation,
      label: permissionOperationLabel(operation, t),
      granted: true,
    })),
  }));
}

export function buildMergedMenuRows(
  roleTreeData: TreeDataNode[],
  grouped: MergedRoleMenuGroup[],
  roleIds: number[],
  titles: Map<string, string>,
  t: (key: string, fallback?: string, values?: Record<string, string>) => string,
  menusByApp: Record<string, Menu[]> = {},
): OverlayRow[] {
  const groupedByApp = new Map(grouped.map((group) => [group.appKey, group]));
  const selected = new Set(roleIds.map(String));
  const rows: OverlayRow[] = [];
  for (const app of roleTreeData) {
    const selectedRoles = (app.children || []).filter((role) => selected.has(String(role.key)));
    const implicitRole = selectedRoles.find((role) => (
      roleHasImplicitAllMenus(extractTextFromTitle(role.title))
    ));
    const appTitle = groupLabel(app, t);
    if (implicitRole) {
      const roleKey = extractTextFromTitle(implicitRole.title);
      const children = catalogChildren(String(app.key), menusByApp[String(app.key)] || [], roleKey, t);
      if (children.length === 0) {
        continue;
      }
      rows.push({
        key: String(app.key),
        menuTitle: appTitle,
        view: children.some((child) => child.view),
        operate: children.some((child) => child.operate),
        source: selectedRoles.length > 0
          ? t('system.user.form.permissionSourceFrom', undefined, {
            roles: selectedRoles.map((role) => extractTextFromTitle(resolveRoleTreeLabel(role, t))).join('、'),
          })
          : '',
        operations: [],
        children,
      });
      continue;
    }
    const group = groupedByApp.get(String(app.key));
    const appMenus = group?.menus ?? [];
    const children = menuChildren(String(app.key), appMenus, titles, t);
    if (children.length === 0) {
      continue;
    }
    rows.push({
      key: String(app.key),
      menuTitle: appTitle,
      view: children.some((child) => child.view)
        || appMenus.some((stored) => isViewOperation(splitStoredPermissionMenu(stored).operation)),
      operate: children.some((child) => child.operate),
      source: selectedRoles.length > 0
        ? t('system.user.form.permissionSourceFrom', undefined, {
          roles: selectedRoles.map((role) => extractTextFromTitle(resolveRoleTreeLabel(role, t))).join('、'),
        })
        : '',
      operations: [],
      children,
    });
  }

  grouped
    .filter((group) => !roleTreeData.some((app) => String(app.key) === group.appKey))
    .forEach((group) => {
      const appKey = group.appKey || 'missing';
      const children = menuChildren(appKey, group.menus, titles, t);
      if (children.length === 0) {
        return;
      }
      rows.push({
        key: appKey,
        menuTitle: groupLabel(group.appNode as TreeDataNode | undefined, t),
        view: children.some((child) => child.view),
        operate: children.some((child) => child.operate),
        source: '',
        operations: [],
        children,
      });
    });

  return rows;
}

interface MergedMenuSection {
  key: string;
  title: string;
  source: string;
  menus: Menu[];
  checkedKeys: Record<string, string[]>;
}

function grantedMenuTree(menus: Menu[], checked: Record<string, string[]>): Menu[] {
  const result: Menu[] = [];
  menus.forEach((menu) => {
    const children = menu.children ? grantedMenuTree(menu.children, checked) : undefined;
    const operation = (menu.operation || []).filter((item) => (checked[menu.name] || []).includes(item));
    if (operation.length === 0 && (!children || children.length === 0)) {
      return;
    }
    result.push({
      ...menu,
      operation: operation.length > 0 ? operation : undefined,
      children: children?.length ? children : undefined,
    });
  });
  return result;
}

function menusFromChecked(checked: Record<string, string[]>, titles: Map<string, string>): Menu[] {
  return Object.entries(checked).map(([name, operation]) => ({
    name,
    display_name: titles.get(name) || name,
    operation,
  }));
}

function sectionSource(
  selectedRoles: TreeDataNode[],
  t: (key: string, fallback?: string, values?: Record<string, string>) => string,
): string {
  if (selectedRoles.length === 0) {
    return '';
  }
  return t('system.user.form.permissionSourceFrom', undefined, {
    roles: selectedRoles.map((role) => extractTextFromTitle(resolveRoleTreeLabel(role, t))).join('、'),
  });
}

function buildMergedMenuSections(
  roleTreeData: TreeDataNode[],
  grouped: MergedRoleMenuGroup[],
  roleIds: number[],
  titles: Map<string, string>,
  t: (key: string, fallback?: string, values?: Record<string, string>) => string,
  menusByApp: Record<string, Menu[]>,
): MergedMenuSection[] {
  const groupedByApp = new Map(grouped.map((group) => [group.appKey, group]));
  const selected = new Set(roleIds.map(String));
  const sections: MergedMenuSection[] = [];

  const pushSection = (
    appKey: string,
    appNode: TreeDataNode | undefined,
    storedMenus: string[],
    selectedRoles: TreeDataNode[],
  ) => {
    const implicit = selectedRoles.find((role) => roleHasImplicitAllMenus(extractTextFromTitle(role.title)));
    const catalog = menusByApp[appKey] || [];
    const checkedKeys = implicit
      ? (extractTextFromTitle(implicit.title) === MODULE_AUDITOR_ROLE
        ? viewOnlyCheckedKeys(catalog)
        : allCheckedKeys(catalog))
      : storedMenusToCheckedKeys(storedMenus);
    const tree = catalog.length > 0 ? grantedMenuTree(catalog, checkedKeys) : [];
    const menus = tree.length > 0 ? tree : menusFromChecked(checkedKeys, titles);
    if (menus.length === 0) {
      return;
    }
    sections.push({
      key: appKey,
      title: groupLabel(appNode, t),
      source: sectionSource(selectedRoles, t),
      menus,
      checkedKeys,
    });
  };

  for (const app of roleTreeData) {
    const selectedRoles = (app.children || []).filter((role) => selected.has(String(role.key)));
    const group = groupedByApp.get(String(app.key));
    const implicit = selectedRoles.some((role) => roleHasImplicitAllMenus(extractTextFromTitle(role.title)));
    const storedMenus = group?.menus ?? [];
    if (!implicit && storedMenus.length === 0) {
      continue;
    }
    pushSection(String(app.key), app, storedMenus, selectedRoles);
  }

  grouped
    .filter((group) => !roleTreeData.some((app) => String(app.key) === group.appKey))
    .forEach((group) => {
      pushSection(group.appKey || 'missing', group.appNode as TreeDataNode | undefined, group.menus, []);
    });

  return sections;
}

const UserMergedMenusOverlay: React.FC<UserMergedMenusOverlayProps> = ({
  open,
  onClose,
  roleIds,
  roleTreeData,
  title,
  showHint = true,
}) => {
  const { t } = useTranslation();
  const { configMenus } = useMenus();
  const menuTitles = useMemo(() => menuTitleIndex(configMenus), [configMenus]);
  const { getRoleMenus, getAllMenus } = useRoleApi();
  const getRoleMenusRef = useRef(getRoleMenus);
  const getAllMenusRef = useRef(getAllMenus);
  getRoleMenusRef.current = getRoleMenus;
  getAllMenusRef.current = getAllMenus;
  const [loading, setLoading] = useState(false);
  const [grouped, setGrouped] = useState<MergedRoleMenuGroup[]>([]);
  const [menusByApp, setMenusByApp] = useState<Record<string, Menu[]>>({});
  const [collapsedKeys, setCollapsedKeys] = useState<string[]>([]);

  const roleIdsKey = roleIds.map(String).slice().sort().join(',');

  useEffect(() => {
    if (!open) {
      setCollapsedKeys([]);
    }
  }, [open]);

  useEffect(() => {
    if (!open) {
      return;
    }
    const ids = roleIdsKey ? roleIdsKey.split(',').map(Number) : [];
    const selected = new Set(roleIdsKey ? roleIdsKey.split(',') : []);
    const selectedAppKeys = roleTreeData.flatMap((app) => {
      const hit = (app.children || []).some((role) => selected.has(String(role.key)));
      return hit ? [String(app.key)] : [];
    });
    let cancelled = false;
    setLoading(true);
    Promise.all([
      Promise.all(
        ids.map(async (roleId) => {
          try {
            const menus = await getRoleMenusRef.current({ params: { role_id: roleId } });
            return { roleId, menus: Array.isArray(menus) ? menus.map(String) : [] };
          } catch {
            return { roleId, menus: [] as string[] };
          }
        }),
      ),
      Promise.all(
        selectedAppKeys.map(async (appKey) => {
          try {
            const menus = await getAllMenusRef.current({ params: { client_id: appKey } });
            return [appKey, Array.isArray(menus) ? menus as Menu[] : []] as const;
          } catch {
            return [appKey, [] as Menu[]] as const;
          }
        }),
      ),
    ])
      .then(([rows, menuPairs]) => {
        if (cancelled) {
          return;
        }
        setGrouped(groupStoredRoleMenus(rows, roleTreeData as Parameters<typeof groupStoredRoleMenus>[1]));
        setMenusByApp(Object.fromEntries(menuPairs));
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [open, roleIdsKey, roleTreeData]);

  const localizedMenusByApp = useMemo(
    () => Object.fromEntries(
      Object.entries(menusByApp).map(([appKey, menus]) => [
        appKey,
        localizePermissionMenus(menus, configMenus, appKey),
      ]),
    ),
    [configMenus, menusByApp],
  );

  const sections = useMemo(
    () => buildMergedMenuSections(roleTreeData, grouped, roleIds, menuTitles, t, localizedMenusByApp),
    [grouped, localizedMenusByApp, menuTitles, roleIds, roleTreeData, t],
  );

  if (!open) {
    return null;
  }

  const panelTitle = title || t('system.user.form.viewSelectedRoleMenus');

  return createPortal(
    <aside
      className="fixed inset-y-0 z-[1000] flex flex-col border-r border-[var(--color-border-1)] bg-[var(--color-bg)]"
      style={{
        right: USER_EDIT_DRAWER_WIDTH,
        width: `min(${USER_ROLE_PREVIEW_WIDTH}px, calc(100vw - ${USER_EDIT_DRAWER_WIDTH}px))`,
      }}
      data-testid="merged-role-menus"
    >
      <div className="flex shrink-0 items-center gap-2 border-b border-[var(--color-border-1)] px-4 py-3">
        <span className="min-w-0 flex-1 truncate text-sm font-medium text-[var(--color-text-1)]">
          {panelTitle}
        </span>
        <button
          type="button"
          className="inline-flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center border-0 bg-transparent p-0 text-[var(--color-text-3)] hover:text-[var(--color-text-1)]"
          aria-label={t('common.close')}
          onClick={onClose}
        >
          <CloseOutlined />
        </button>
      </div>
      {showHint ? (
        <p className="m-0 shrink-0 px-4 pb-4 pt-2 text-xs leading-5 text-[var(--color-text-3)]">
          {t('system.user.form.mergedRoleMenusHint')}
        </p>
      ) : null}
      <div className="min-h-0 flex-1 overflow-auto px-4 pb-4">
        <Spin spinning={loading}>
          {sections.length === 0 ? (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : (
            <div className="flex flex-col gap-4">
              {sections.map((section) => {
                const expanded = !collapsedKeys.includes(section.key);
                return (
                  <section key={section.key}>
                    <button
                      type="button"
                      aria-expanded={expanded}
                      className="mb-2 flex w-full min-w-0 cursor-pointer items-center gap-2 border-0 bg-transparent p-0 text-left"
                      onClick={() => {
                        setCollapsedKeys((prev) => (
                          prev.includes(section.key)
                            ? prev.filter((key) => key !== section.key)
                            : [...prev, section.key]
                        ));
                      }}
                    >
                      <CaretRightOutlined
                        aria-hidden
                        className={`text-[10px] text-[var(--color-text-2)] transition-transform duration-100 ease-out ${expanded ? 'rotate-90' : ''}`}
                      />
                      <span className="truncate text-sm font-medium text-[var(--color-text-1)]">{section.title}</span>
                      {section.source ? (
                        <span className="ml-auto shrink-0 text-xs text-[var(--color-text-3)]">{section.source}</span>
                      ) : null}
                    </button>
                    <div
                      className={`grid transition-[grid-template-rows] duration-100 ease-out ${expanded ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]'}`}
                    >
                      <div className={`min-h-0 overflow-hidden transition-opacity duration-100 ease-out ${expanded ? 'opacity-100' : 'opacity-0'}`}>
                        <UserRoleMenuGrid
                          menus={section.menus}
                          checkedKeys={section.checkedKeys}
                          onChange={() => undefined}
                          readOnly
                        />
                      </div>
                    </div>
                  </section>
                );
              })}
            </div>
          )}
        </Spin>
      </div>
    </aside>,
    document.body,
  );
};

export default UserMergedMenusOverlay;
