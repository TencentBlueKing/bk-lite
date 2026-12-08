'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Checkbox, Empty, Modal, Spin } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import CustomTable from '@/components/custom-table';
import { useTranslation } from '@/utils/i18n';
import { useMenus } from '@/context/menus';
import { useRoleApi } from '@/app/system-manager/api/application';
import {
  groupStoredRoleMenus,
  isViewOperation,
  menuTitleIndex,
  permissionOperationLabel,
  splitStoredPermissionMenu,
  type MergedRoleMenuGroup,
} from '@/app/system-manager/utils/permissionMenuTitles';
import { extractTextFromTitle, resolveRoleTreeLabel } from '@/app/system-manager/utils/roleTreeUtils';
import { implicitRoleAccessTip, roleHasImplicitAllMenus } from '@/app/system-manager/utils/roleMenuCheckedKeys';
import { USER_MERGED_MENUS_TABLE_BODY_HEIGHT } from './userDrawerVisual';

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
  implicitAll?: boolean;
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
      rows.push({
        key: String(app.key),
        menuTitle: appTitle,
        view: true,
        operate: extractTextFromTitle(implicitRole.title) !== 'module_auditor',
        source: implicitRoleAccessTip(extractTextFromTitle(implicitRole.title), appTitle, t) || '',
        operations: [],
        implicitAll: true,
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
  const menuTitles = menuTitleIndex(configMenus);
  const { getRoleMenus } = useRoleApi();
  const getRoleMenusRef = useRef(getRoleMenus);
  getRoleMenusRef.current = getRoleMenus;
  const [loading, setLoading] = useState(false);
  const [grouped, setGrouped] = useState<MergedRoleMenuGroup[]>([]);

  const roleIdsKey = roleIds.map(String).slice().sort().join(',');

  useEffect(() => {
    if (!open) {
      return;
    }
    const ids = roleIdsKey ? roleIdsKey.split(',').map(Number) : [];
    let cancelled = false;
    setLoading(true);
    Promise.all(
      ids.map(async (roleId) => {
        const menus = await getRoleMenusRef.current({ params: { role_id: roleId } });
        return { roleId, menus: Array.isArray(menus) ? menus.map(String) : [] };
      }),
    )
      .then((rows) => {
        if (cancelled) {
          return;
        }
        setGrouped(groupStoredRoleMenus(rows, roleTreeData as Parameters<typeof groupStoredRoleMenus>[1]));
      })
      .catch(() => {
        if (!cancelled) {
          setGrouped([]);
        }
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

  const dataSource = useMemo(
    () => buildMergedMenuRows(roleTreeData, grouped, roleIds, menuTitles, t),
    [grouped, menuTitles, roleIds, roleTreeData, t],
  );

  const columns: ColumnsType<OverlayRow> = [
    {
      title: t('system.role.permission.menu'),
      dataIndex: 'menuTitle',
      width: 200,
      render: (text: string) => (
        <span className="text-[13px] text-[var(--color-text-1)]">{text}</span>
      ),
    },
    {
      title: t('system.role.permission.operation'),
      key: 'operation',
      width: 640,
      render: (_: unknown, record: OverlayRow) => {
        if (record.implicitAll) {
          return (
            <span className="text-xs leading-5 text-[var(--color-text-3)]">{record.source}</span>
          );
        }
        if (record.children) {
          return (
            <div className="flex min-w-0 flex-wrap items-center gap-x-3.5 gap-y-1">
              <Checkbox disabled checked={record.view}>{t('system.permission.view')}</Checkbox>
              <Checkbox disabled checked={record.operate}>{t('system.permission.operate')}</Checkbox>
              <span className="ml-auto text-xs text-[var(--color-text-3)]">{record.source}</span>
            </div>
          );
        }
        return (
          <div className="flex min-w-0 flex-wrap items-center gap-x-3.5 gap-y-1">
            {record.operations.map((operation) => (
              <Checkbox key={operation.key} disabled checked={operation.granted}>
                {operation.label}
              </Checkbox>
            ))}
          </div>
        );
      },
    },
  ];

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      title={title || t('system.user.form.viewSelectedRoleMenus')}
      width={860}
    >
      <div data-testid="merged-role-menus">
        {showHint ? (
          <p className="mb-3 text-xs leading-5 text-[var(--color-text-3)]">
            {t('system.user.form.mergedRoleMenusHint')}
          </p>
        ) : null}
        <Spin spinning={loading}>
          {dataSource.length === 0 ? (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : (
            <CustomTable
              size="small"
              pagination={false}
              autoScrollX={false}
              columns={columns}
              dataSource={dataSource}
              rowKey="key"
              scroll={{ y: USER_MERGED_MENUS_TABLE_BODY_HEIGHT }}
              expandable={{
                childrenColumnName: 'children',
                rowExpandable: (record) => (record.children || []).length > 0,
                defaultExpandAllRows: false,
              }}
            />
          )}
        </Spin>
      </div>
    </Modal>
  );
};

export default UserMergedMenusOverlay;
