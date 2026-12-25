'use client';

import React, { useState, useEffect, useMemo } from 'react';
import SideMenu from './side-menu';
import sideMenuStyle from './index.module.scss';
import Icon from '@/components/icon';
import { Segmented } from 'antd';
import { usePathname, useSearchParams } from 'next/navigation';
import { isScreenModeEnabled, useScreenAwareRouter } from '@/console-layout';
import { MenuItem } from '@/types/index';
import { usePermissions } from '@/context/permissions';
import { isConfigFileSupportedModel } from '@/app/cmdb/constants/configFile';
import { isIpamModel } from '@/app/cmdb/constants/ipam';
import { findSectionMenuChildren } from '@/utils/menuHelpers';

export interface WithSideMenuLayoutProps {
  intro?: React.ReactNode;
  showBackButton?: boolean;
  children: React.ReactNode;
  topSection?: React.ReactNode;
  showProgress?: boolean;
  showSideMenu?: boolean;
  layoutType?: 'sideMenu' | 'segmented';
  taskProgressComponent?: React.ReactNode;
  pagePathName?: string;
  relationData?: Array<{
    title: string;
    children: Array<{
      text: string;
      value?: number;
      model_asst_id: string;
    }>;
  }>;
  onBackButtonClick?: () => void;
}

const SideMenuLayout: React.FC<WithSideMenuLayoutProps> = ({
  intro,
  showBackButton,
  children,
  topSection,
  showProgress,
  showSideMenu = true,
  layoutType = 'sideMenu',
  taskProgressComponent,
  pagePathName,
  onBackButtonClick,
}) => {
  const router = useScreenAwareRouter();
  const curRouterName = usePathname();
  const searchParams = useSearchParams();
  const screenMode = isScreenModeEnabled(searchParams);
  const pathname = pagePathName ?? curRouterName;
  const modelId = searchParams.get('model_id');
  const { menus } = usePermissions();
  const [selectedKey, setSelectedKey] = useState<string>(pathname);
  const [menuItems, setMenuItems] = useState<MenuItem[]>([])

  const updateMenuItems = useMemo(
    () => findSectionMenuChildren(menus, pathname),
    [menus, pathname],
  );

  useEffect(() => {
    setMenuItems(updateMenuItems?.filter(menu => (
      !menu.isNotMenuItem
      && (menu.name !== 'asset_k8s_resources' || modelId === 'k8s_cluster')
      && (menu.name !== 'asset_config_files' || isConfigFileSupportedModel(modelId))
      && (menu.name !== 'asset_ip_view' || isIpamModel(modelId))
    )));
  }, [updateMenuItems, modelId]);

  useEffect(() => {
    let urlKey: string | undefined = curRouterName;
    if (pagePathName) {
      urlKey = menuItems.find(
        (menu) => menu.url && curRouterName.startsWith(menu.url)
      )?.url;
    }
    setSelectedKey(urlKey as string);
  }, [curRouterName, menuItems]);


  const handleSegmentChange = (key: string | number) => {
    router.push(key as string);
    setSelectedKey(key as string);
  };

  return (
    <div className={`flex w-full h-full text-sm ${sideMenuStyle.sideMenuLayout} ${(intro && topSection) ? 'grow' : 'flex-col'}`}>
      {layoutType === 'sideMenu' ? (
        <>
          {(!intro && topSection) && (
            <div className="mb-3 w-full rounded-lg">
              {topSection}
            </div>
          )}
          <div className="w-full flex grow flex-1 h-full overflow-hidden rounded-lg bg-[var(--color-bg)]">
            {showSideMenu && menuItems.length > 0 && !screenMode && (
              <SideMenu
                menuItems={menuItems}
                showBackButton={showBackButton}
                showProgress={showProgress}
                taskProgressComponent={taskProgressComponent}
                onBackButtonClick={onBackButtonClick}
              >
                {intro}
              </SideMenu>
            )}
            <section className="flex-1 flex flex-col overflow-hidden min-w-0">
              {(intro && topSection) && (
                <div className={`w-full border-b border-[var(--color-border)] ${sideMenuStyle.sectionContainer}`}>
                  {topSection}
                </div>
              )}
              <div className={`p-4 flex-1 min-h-0 min-w-0 overflow-auto ${sideMenuStyle.sectionContainer} ${sideMenuStyle.sectionContext}`}>
                {children}
              </div>
            </section>
          </div>
        </>
      ) : (
        <div className={`flex flex-col w-full h-full ${sideMenuStyle.segmented}`}>
          {menuItems.length > 0 && !screenMode ? (
            <>
              <div className="mb-3">
                <Segmented
                  options={menuItems.map(item => ({
                    label: (
                      <div className="flex items-center justify-center">
                        {item.icon && (
                          <Icon type={item.icon} className="mr-2 text-sm" />
                        )} {item.title}
                      </div>
                    ),
                    value: item.url,
                  }))}
                  value={selectedKey}
                  onChange={handleSegmentChange}
                />
              </div>
              <div className="flex min-h-0 min-w-0 w-full max-w-full flex-1 flex-col overflow-auto rounded-lg [&>*]:w-full [&>*]:max-w-full [&>*]:min-w-0">
                {children}
              </div>
            </>
          ) : (
            <div className="flex min-h-0 min-w-0 w-full max-w-full flex-1 flex-col overflow-auto rounded-lg [&>*]:w-full [&>*]:max-w-full [&>*]:min-w-0">
              {children}
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default SideMenuLayout;
