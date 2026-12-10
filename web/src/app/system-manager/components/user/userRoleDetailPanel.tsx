'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Button, Checkbox, Tooltip } from 'antd';
import { CloseOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { useMenus } from '@/context/menus';
import { useRoleApi } from '@/app/system-manager/api/application';
import PermissionWrapper from '@/components/permission';
import { localizePermissionMenus } from '@/app/system-manager/utils/permissionMenuTitles';
import UserRoleMenuGrid from './userRoleMenuGrid';
import type { Menu } from '@/app/system-manager/types/application';
import { MODULE_AUDITOR_ROLE } from '@/app/system-manager/utils/moduleRoles';
import {
  allCheckedKeys,
  canEditSharedRoleMenus,
  roleHasImplicitAllMenus,
  storedMenusToCheckedKeys,
  viewOnlyCheckedKeys,
} from '@/app/system-manager/utils/roleMenuCheckedKeys';
import {
  ROLE_MANAGE_PERMISSION_PATH,
  USER_EDIT_DRAWER_WIDTH,
  USER_ROLE_PREVIEW_WIDTH,
} from './userDrawerVisual';

export interface SelectedUserRole {
  id: number;
  name: string;
  roleKey: string;
  appKey: string;
  appLabel: string;
  inherited: boolean;
}

interface UserRoleDetailPanelProps {
  role: SelectedUserRole;
  reloadToken?: number;
  onClose: () => void;
  onEditThisRole: () => void;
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

const UserRoleDetailPanel: React.FC<UserRoleDetailPanelProps> = ({
  role,
  reloadToken = 0,
  onClose,
  onEditThisRole,
}) => {
  const { t } = useTranslation();
  const { configMenus } = useMenus();
  const { getAllMenus, getRoleMenus } = useRoleApi();
  const getAllMenusRef = useRef(getAllMenus);
  const getRoleMenusRef = useRef(getRoleMenus);
  getAllMenusRef.current = getAllMenus;
  getRoleMenusRef.current = getRoleMenus;
  const [loading, setLoading] = useState(false);
  const [onlyGranted, setOnlyGranted] = useState(true);
  const [menuData, setMenuData] = useState<Menu[]>([]);
  const [checkedKeys, setCheckedKeys] = useState<Record<string, string[]>>({});

  const canEdit = canEditSharedRoleMenus(role.roleKey, role.inherited);
  const implicitAll = roleHasImplicitAllMenus(role.roleKey);

  useEffect(() => {
    let cancelled = false;
    setOnlyGranted(true);
    setLoading(true);
    Promise.all([
      getAllMenusRef.current({ params: { client_id: role.appKey } }),
      implicitAll
        ? Promise.resolve([])
        : getRoleMenusRef.current({ params: { role_id: role.id } }),
    ])
      .then(([menus, stored]) => {
        if (cancelled) {
          return;
        }
        const list = Array.isArray(menus) ? menus : [];
        setMenuData(list);
        if (role.roleKey === MODULE_AUDITOR_ROLE) {
          setCheckedKeys(viewOnlyCheckedKeys(list));
        } else if (implicitAll) {
          setCheckedKeys(allCheckedKeys(list));
        } else {
          setCheckedKeys(storedMenusToCheckedKeys(Array.isArray(stored) ? stored.map(String) : []));
        }
      })
      .catch(() => {
        if (!cancelled) {
          setMenuData([]);
          setCheckedKeys({});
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
  }, [implicitAll, reloadToken, role.appKey, role.id, role.roleKey]);

  const localizedMenus = useMemo(
    () => localizePermissionMenus(menuData, configMenus, role.appKey),
    [configMenus, menuData, role.appKey],
  );

  const menuTree = useMemo(() => {
    const source = localizedMenus.length > 0
      ? localizedMenus
      : Object.entries(checkedKeys).map((entry) => ({
        name: entry[0],
        display_name: entry[0],
        operation: entry[1],
      }));
    return onlyGranted ? grantedMenuTree(source, checkedKeys) : source;
  }, [checkedKeys, localizedMenus, onlyGranted]);

  const editButton = canEdit ? (
    <PermissionWrapper
      className="inline-flex items-center"
      requiredPermissions={['Edit Permission']}
      permissionPath={ROLE_MANAGE_PERMISSION_PATH}
    >
      <Button type="link" className="inline-flex items-center !h-auto !px-0 !py-0 text-sm leading-normal" onClick={onEditThisRole}>
        {t('system.user.form.editThisRole')}
      </Button>
    </PermissionWrapper>
  ) : (
    <Tooltip title={t('system.user.form.inheritedRoleCannotEdit')}>
      <Button type="link" className="inline-flex items-center !h-auto !px-0 !py-0 text-sm leading-normal" disabled>
        {t('system.user.form.editThisRole')}
      </Button>
    </Tooltip>
  );

  return createPortal(
    <aside
      className="fixed inset-y-0 z-[1000] flex flex-col border-r border-[var(--color-border-1)] bg-[var(--color-bg)]"
      style={{
        right: USER_EDIT_DRAWER_WIDTH,
        width: `min(${USER_ROLE_PREVIEW_WIDTH}px, calc(100vw - ${USER_EDIT_DRAWER_WIDTH}px))`,
      }}
      data-testid="user-role-detail-panel"
    >
      <div className="flex shrink-0 items-center gap-2 border-b border-[var(--color-border-1)] px-4 py-3">
        <span className="min-w-0 flex-1 truncate text-sm font-medium text-[var(--color-text-1)]">
          {role.appLabel} · {role.name}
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
      <div className="flex shrink-0 items-center gap-6 px-4 py-3">
        <Checkbox
          className="!inline-flex items-center text-sm leading-normal [&_.ant-checkbox]:!top-0"
          checked={onlyGranted}
          onChange={(event) => setOnlyGranted(event.target.checked)}
        >
          {t('system.user.form.grantedMenusOnly')}
        </Checkbox>
        <div className="ml-auto">{editButton}</div>
      </div>
      <div className="min-h-0 flex-1 px-4 pb-4">
        <UserRoleMenuGrid
          menus={menuTree}
          checkedKeys={checkedKeys}
          onChange={setCheckedKeys}
          readOnly
          loading={loading}
          fill
        />
      </div>
    </aside>,
    document.body,
  );
};

export default UserRoleDetailPanel;
