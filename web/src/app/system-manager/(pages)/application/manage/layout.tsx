'use client';

import React, { useState, useEffect, useMemo } from 'react';
import { Button, Dropdown } from 'antd';
import { DownOutlined } from '@ant-design/icons';
import SideMenu from '@/components/sub-layout/side-menu';
import TopSection from '@/components/top-section';
import { useUserApi } from '@/app/system-manager/api/user';
import { MenuItem } from '@/types/index';
import { usePermissions } from '@/context/permissions';
import { useClientData } from '@/context/client';
import { usePathname, useSearchParams } from 'next/navigation';
import { isScreenModeEnabled, useScreenAwareRouter } from '@/console-layout';
import { findSectionMenuChildren } from '@/utils/menuHelpers';
import { useTranslation } from '@/utils/i18n';
import { resolveAppDisplayName } from '@/utils/appDisplayName';
import { enterableManageApps, manageAppSwitchHref } from '@/app/system-manager/utils/manageAppSwitch';

const AppManageLayout = ({ children }: { children: React.ReactNode }) => {
  const pathname = usePathname();
  const { menus } = usePermissions();
  const { clientData } = useClientData();
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const searchParams = useSearchParams();
  const screenMode = isScreenModeEnabled(searchParams);
  const [clientName, setClientName] = useState('');
  const [clientDescription, setClientDescription] = useState('');
  const [menuItems, setMenuItems] = useState<MenuItem[]>([]);

  const id = searchParams ? searchParams.get('clientId') : null;
  const { getClientDetail } = useUserApi();
  const switchableApps = useMemo(() => enterableManageApps(clientData), [clientData]);

  const updateMenuItems = useMemo(
    () => findSectionMenuChildren(menus, pathname || ''),
    [menus, pathname],
  );

  useEffect(() => {
    setMenuItems(updateMenuItems);
  }, [updateMenuItems]);

  useEffect(() => {
    if (!id) return;
    fetchClientDetail();
  }, [id]);

  const fetchClientDetail = async () => {
    const client = await getClientDetail({ params: { name: id } });
    setClientName(client.display_name || client.name);
    setClientDescription(client.description);
  };

  const handleSwitchApp = (nextClientId: string) => {
    if (!pathname || nextClientId === id) return;
    const nextApp = switchableApps.find((app) => app.name === nextClientId);
    router.replace(manageAppSwitchHref(pathname, searchParams, nextClientId, nextApp?.id));
  };

  return (
    <div className="flex h-[var(--custom-height,calc(100vh-90px))] min-h-0 w-full flex-col overflow-hidden">
      <div className="shrink-0">
        <TopSection
          title={
            <span className="inline-flex items-center gap-2">
              <span>{clientName}</span>
              <Dropdown
                trigger={['click']}
                menu={{
                  items: switchableApps.map((app) => ({
                    key: app.name,
                    label: resolveAppDisplayName(app, t) || app.display_name || app.name,
                  })),
                  selectedKeys: id ? [id] : [],
                  onClick: ({ key }) => handleSwitchApp(String(key)),
                }}
              >
                <Button type="link" className="h-auto p-0 text-[13px]">
                  <span className="inline-flex items-center gap-0.5">
                    {t('system.application.switchApp')}
                    <DownOutlined className="text-[10px]" />
                  </span>
                </Button>
              </Dropdown>
            </span>
          }
          content={clientDescription}
        />
      </div>
      <div className="mt-4 flex min-h-0 flex-1 overflow-hidden">
        {!screenMode && (
          <SideMenu showBackButton={false} menuItems={menuItems} />
        )}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
          {children}
        </div>
      </div>
    </div>
  );
};

export default AppManageLayout;
