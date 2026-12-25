'use client';

import React, { useState, useEffect, useMemo, useCallback } from 'react';
import SideMenu from './side-menu';
import sideMenuStyle from './index.module.scss';
import { Segmented } from 'antd';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { MenuItem } from '@/types/index';
import Icon from '@/components/icon';
import { usePermissions } from '@/context/permissions';
import {
  getDeepestMatchedMenuItems,
  getFirstLayerSiblingMenuItems,
  groupRuleListUrlFromEditor,
  resolveSegmentedSelectedUrl,
} from '@/utils/menuHelpers';
import { isScreenModeEnabled, withScreenQuery } from '@/console-layout';

interface WithSideMenuLayoutProps {
  intro?: React.ReactNode;
  showBackButton?: boolean;
  activeKeyword?: boolean;
  keywordName?: string;
  onBackButtonClick?: () => void;
  children: React.ReactNode;
  topSection?: React.ReactNode;
  showProgress?: boolean;
  showSideMenu?: boolean;
  layoutType?: 'sideMenu' | 'segmented';
  taskProgressComponent?: React.ReactNode;
  pagePathName?: string;
  customMenuItems?: MenuItem[];
  menuLevel?: number;
  renderSideMenu?: (props: {
    menuItems: MenuItem[];
    intro?: React.ReactNode;
    showBackButton?: boolean;
    activeKeyword?: boolean;
    keywordName?: string;
    showProgress?: boolean;
    taskProgressComponent?: React.ReactNode;
    onBackButtonClick?: () => void;
  }) => React.ReactNode;
}

const WithSideMenuLayout: React.FC<WithSideMenuLayoutProps> = ({
  intro,
  showBackButton,
  onBackButtonClick,
  children,
  topSection,
  showProgress,
  showSideMenu = true,
  activeKeyword = false,
  keywordName = '',
  layoutType = 'sideMenu',
  taskProgressComponent,
  pagePathName,
  customMenuItems,
  menuLevel, // 可选参数
  renderSideMenu,
}) => {
  const router = useRouter();
  const curRouterName = usePathname();
  const searchParams = useSearchParams();
  const screenMode = isScreenModeEnabled(searchParams);
  const editorType = searchParams.get('type');
  const pathname = pagePathName ?? curRouterName;
  const { menus } = usePermissions();
  const [selectedKey, setSelectedKey] = useState<string>(pathname ?? '');
  const [menuItems, setMenuItems] = useState<MenuItem[]>([])

  const getMenuItemsForPath = useCallback((menus: MenuItem[], currentPath: string, targetLevel?: number): MenuItem[] => {
    if (!currentPath || menus.length === 0) return [];

    if (targetLevel === undefined) {
      return getDeepestMatchedMenuItems(menus, currentPath);
    }

    if (targetLevel === 1) {
      return getFirstLayerSiblingMenuItems(menus, currentPath);
    }

    return [];
  }, []);

  const updateMenuItems = useMemo(() => {
    if (customMenuItems && customMenuItems.length > 0) {
      return customMenuItems;
    }
    const result = getMenuItemsForPath(menus, pathname ?? '', menuLevel);
    return result;
  }, [pathname, menus, customMenuItems, getMenuItemsForPath, menuLevel]);

  useEffect(() => {
    const filteredItems = updateMenuItems?.filter(menu => {
      const shouldKeep = !menu?.isNotMenuItem;
      return shouldKeep;
    }) || [];
    setMenuItems(filteredItems);

    // Update selectedKey with improved matching logic
    if (filteredItems.length > 0) {
      setSelectedKey(resolveSegmentedSelectedUrl(curRouterName || '', filteredItems, editorType));
    } else {
      setSelectedKey(curRouterName || '');
    }
  }, [updateMenuItems, curRouterName, pagePathName, editorType]);

  const handleSegmentChange = useCallback((key: string | number) => {
    router.push(withScreenQuery(key as string, isScreenModeEnabled(searchParams)));
    setSelectedKey(key as string);
  }, [router, searchParams]);

  const segmentedOptions = useMemo(() => {
    return menuItems.map(item => ({
      label: (
        <div
          className="flex items-center justify-center"
          onClick={() => {
            if (item.url !== selectedKey) return;
            const target = groupRuleListUrlFromEditor(
              curRouterName || '',
              editorType,
              searchParams.get('monitorObjId'),
            );
            if (!target || !item.url || !target.startsWith(item.url)) return;
            router.push(withScreenQuery(target, isScreenModeEnabled(searchParams)));
          }}
        >
          {item.icon && (
            <Icon type={item.icon} className="mr-2 text-sm" />
          )} {item.title}
        </div>
      ),
      value: item.url,
    }));
  }, [menuItems, selectedKey, curRouterName, editorType, searchParams, router]);

  const sideMenuContent = useMemo(() => {
    const sideMenuProps = {
      menuItems,
      intro,
      showBackButton,
      activeKeyword,
      keywordName,
      showProgress,
      taskProgressComponent,
      onBackButtonClick,
    };

    if (renderSideMenu) {
      return renderSideMenu(sideMenuProps);
    }

    return (
      <SideMenu
        menuItems={menuItems}
        showBackButton={showBackButton}
        activeKeyword={activeKeyword}
        keywordName={keywordName}
        showProgress={showProgress}
        taskProgressComponent={taskProgressComponent}
        onBackButtonClick={onBackButtonClick}
        flush
      >
        {intro}
      </SideMenu>
    );
  }, [
    activeKeyword,
    intro,
    keywordName,
    menuItems,
    onBackButtonClick,
    renderSideMenu,
    showBackButton,
    showProgress,
    taskProgressComponent,
  ]);

  return (
    <div className={`flex h-full min-h-0 min-w-0 w-full text-sm ${sideMenuStyle.sideMenuLayout} ${(intro && topSection) ? 'grow' : 'flex-col'}`}>
      {layoutType === 'sideMenu' ? (
        <>
          {(!intro && topSection) && (
            <div className="mb-3 w-full shrink-0 rounded-lg">
              {topSection}
            </div>
          )}
          <div className="flex h-full min-h-0 min-w-0 w-full grow flex-1 overflow-hidden rounded-lg bg-[var(--color-bg)]">
            {showSideMenu && menuItems.length > 0 && !screenMode && (
              sideMenuContent
            )}
            <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
              {(intro && topSection) && (
                <div className={`w-full shrink-0 border-b border-[var(--color-border)] ${sideMenuStyle.sectionContainer}`}>
                  {topSection}
                </div>
              )}
              <div className={`flex-1 min-h-0 min-w-0 overflow-auto p-4 ${sideMenuStyle.sectionContainer} ${sideMenuStyle.sectionContext}`}>
                {children}
              </div>
            </section>
          </div>
        </>
      ) : (
        <div className={`flex h-full min-h-0 min-w-0 w-full flex-col ${sideMenuStyle.segmented}`}>
          {menuItems.length > 0 && !screenMode ? (
            <>
              <div className={sideMenuStyle.segmentedNav}>
                <Segmented
                  className="sub-layout-segmented"
                  options={segmentedOptions}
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

export default WithSideMenuLayout;
