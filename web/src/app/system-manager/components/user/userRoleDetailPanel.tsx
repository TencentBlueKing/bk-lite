'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Checkbox, Tooltip } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useMenus } from '@/context/menus';
import { useRoleApi } from '@/app/system-manager/api/application';
import PermissionWrapper from '@/components/permission';
import { localizePermissionMenus } from '@/app/system-manager/utils/permissionMenuTitles';
import UserRoleMenuGrid from './userRoleMenuGrid';
import type { Menu } from '@/app/system-manager/types/application';
import {
  canEditSharedRoleMenus,
  flattenMenuRows,
  implicitRoleAccessTip,
  restrictRowsToGranted,
  roleHasImplicitAllMenus,
  storedMenusToCheckedKeys,
} from '@/app/system-manager/utils/roleMenuCheckedKeys';
import {
  ROLE_MANAGE_PERMISSION_PATH,
  USER_ROLE_DETAIL_TABLE_BODY_HEIGHT,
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
  onEditThisRole: () => void;
  onCreateFromTemplate: () => void;
}

const UserRoleDetailPanel: React.FC<UserRoleDetailPanelProps> = ({
  role,
  reloadToken = 0,
  onEditThisRole,
  onCreateFromTemplate,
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
  const implicitTip = implicitRoleAccessTip(role.roleKey, role.appLabel, t);

  useEffect(() => {
    if (implicitAll) {
      setMenuData([]);
      setCheckedKeys({});
      setLoading(false);
      return;
    }
    let cancelled = false;
    setOnlyGranted(true);
    setLoading(true);
    Promise.all([
      getAllMenusRef.current({ params: { client_id: role.appKey } }),
      getRoleMenusRef.current({ params: { role_id: role.id } }),
    ])
      .then(([menus, stored]) => {
        if (cancelled) {
          return;
        }
        setMenuData(Array.isArray(menus) ? menus : []);
        setCheckedKeys(storedMenusToCheckedKeys(Array.isArray(stored) ? stored.map(String) : []));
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
  }, [implicitAll, reloadToken, role.appKey, role.id]);

  const localizedMenus = useMemo(
    () => localizePermissionMenus(menuData, configMenus, role.appKey),
    [configMenus, menuData, role.appKey],
  );

  const menuRows = useMemo(() => {
    const fromTree = flattenMenuRows(localizedMenus);
    const rows = fromTree.length > 0
      ? fromTree
      : Object.entries(checkedKeys).map(([name, operations]) => ({
        name,
        title: name,
        operations,
      }));
    if (!onlyGranted) {
      return rows;
    }
    return restrictRowsToGranted(rows, checkedKeys);
  }, [checkedKeys, localizedMenus, onlyGranted]);

  const editButton = canEdit ? (
    <PermissionWrapper
      requiredPermissions={['Edit Permission']}
      permissionPath={ROLE_MANAGE_PERMISSION_PATH}
    >
      <Button type="link" size="small" className="h-auto p-0" onClick={onEditThisRole}>
        {t('system.user.form.editThisRole')}
      </Button>
    </PermissionWrapper>
  ) : (
    <Tooltip title={t('system.user.form.inheritedRoleCannotEdit')}>
      <Button type="link" size="small" className="h-auto p-0" disabled>
        {t('system.user.form.editThisRole')}
      </Button>
    </Tooltip>
  );

  return (
    <div
      className="overflow-hidden rounded-md border border-[var(--color-border-2)] bg-[var(--color-bg)]"
      data-testid="user-role-detail-panel"
    >
      <div className="flex flex-wrap items-center gap-2 bg-[var(--color-fill-1)] px-3 py-2">
        <span className="truncate text-[13px] font-medium text-[var(--color-text-1)]">
          {role.appLabel} · {role.name}
        </span>
        {implicitAll ? null : (
          <Checkbox
            className="text-xs"
            checked={onlyGranted}
            onChange={(event) => setOnlyGranted(event.target.checked)}
          >
            {t('system.user.form.grantedMenusOnly')}
          </Checkbox>
        )}
        <span className="flex-1" />
        {editButton}
        <PermissionWrapper requiredPermissions={['Add']} permissionPath={ROLE_MANAGE_PERMISSION_PATH}>
          <Button type="link" size="small" className="h-auto p-0" onClick={onCreateFromTemplate}>
            {t('system.user.form.createFromRoleTemplate')}
          </Button>
        </PermissionWrapper>
      </div>
      <div className="border-t border-[var(--color-border-2)] px-2.5 pb-2.5 pt-2">
        {implicitAll ? (
          <p className="m-0 px-1 py-2 text-xs leading-5 text-[var(--color-text-3)]">
            {implicitTip}
          </p>
        ) : (
          <UserRoleMenuGrid
            rows={menuRows}
            checkedKeys={checkedKeys}
            onChange={setCheckedKeys}
            readOnly
            loading={loading}
            maxHeight={USER_ROLE_DETAIL_TABLE_BODY_HEIGHT}
          />
        )}
      </div>
    </div>
  );
};

export default UserRoleDetailPanel;
