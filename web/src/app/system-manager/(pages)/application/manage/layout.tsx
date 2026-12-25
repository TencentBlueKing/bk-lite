'use client';

import React, { useState, useEffect, useMemo } from 'react';
import { Select } from 'antd';
import SideMenu from '@/components/sub-layout/side-menu';
import { MenuItem } from '@/types/index';
import { usePermissions } from '@/context/permissions';
import { useClientData } from '@/context/client';
import { usePathname, useSearchParams } from 'next/navigation';
import { isScreenModeEnabled, useScreenAwareRouter } from '@/console-layout';
import { findSectionMenuChildren } from '@/utils/menuHelpers';
import { useTranslation } from '@/utils/i18n';
import { resolveAppDisplayName } from '@/utils/appDisplayName';
import { enterableManageApps, manageAppSwitchHref } from '@/app/system-manager/utils/manageAppSwitch';
import {
  isRolePermissionEditDirty,
  revertRolePermissionEditIfDirty,
} from '@/app/system-manager/utils/rolePermissionEditDirty';
import useUnsavedConfirm from '@/hooks/useUnsavedConfirm';

const APP_SELECT_ID = 'application-manage-app';

const AppManageLayout = ({ children }: { children: React.ReactNode }) => {
  const pathname = usePathname();
  const { menus } = usePermissions();
  const { clientData } = useClientData();
  const { t } = useTranslation();
  const guardUnsaved = useUnsavedConfirm();
  const router = useScreenAwareRouter();
  const searchParams = useSearchParams();
  const screenMode = isScreenModeEnabled(searchParams);
  const [menuItems, setMenuItems] = useState<MenuItem[]>([]);

  const id = searchParams ? searchParams.get('clientId') : null;
  const switchableApps = useMemo(() => enterableManageApps(clientData), [clientData]);

  const updateMenuItems = useMemo(
    () => findSectionMenuChildren(menus, pathname || ''),
    [menus, pathname],
  );

  useEffect(() => {
    setMenuItems(updateMenuItems);
  }, [updateMenuItems]);

  const handleSwitchApp = (nextClientId: string) => {
    if (!pathname || nextClientId === id) return;
    guardUnsaved(isRolePermissionEditDirty(), () => {
      revertRolePermissionEditIfDirty();
      const nextApp = switchableApps.find((app) => app.name === nextClientId);
      router.replace(manageAppSwitchHref(pathname, searchParams, nextClientId, nextApp?.id));
    });
  };

  return (
    <div className="flex h-[var(--custom-height,calc(100vh-82px))] min-h-0 w-full flex-col overflow-hidden">
      <div className="mb-3 flex shrink-0 items-center gap-3 rounded-md bg-[var(--color-bg)] px-4 py-3">
        <label htmlFor={APP_SELECT_ID} className="shrink-0 text-sm text-[var(--color-text-1)]">
          {t('system.application.title')}
        </label>
        <Select
          id={APP_SELECT_ID}
          className="w-[280px]"
          value={id || undefined}
          showSearch
          optionFilterProp="label"
          popupMatchSelectWidth={false}
          options={switchableApps.map((app) => ({
            value: app.name,
            label: resolveAppDisplayName(app, t) || app.display_name || app.name,
          }))}
          onChange={handleSwitchApp}
        />
      </div>
      <div className="flex min-h-0 flex-1 overflow-hidden rounded-lg bg-[var(--color-bg)]">
        {!screenMode && (
          <SideMenu showBackButton={false} menuItems={menuItems} flush />
        )}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
          {children}
        </div>
      </div>
    </div>
  );
};

export default AppManageLayout;
