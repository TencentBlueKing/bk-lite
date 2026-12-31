'use client';

import React, { useMemo, useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import Link from 'next/link';
import Icon from '@/components/icon';
import sideMenuStyle from './index.module.scss';
import { useInstanceApi } from '@/app/cmdb/api';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { usePathname, useSearchParams, useRouter } from 'next/navigation';
import {
  ArrowLeftOutlined, ApartmentOutlined, AppstoreOutlined, BranchesOutlined, HddOutlined,
} from '@ant-design/icons';
import { MenuItem } from '@/types/index';
import { useTranslation } from '@/utils/i18n';
import { useRelationships } from '@/app/cmdb/context/relationships';
import {
  buildRelationshipTabHref,
  DEFAULT_RELATIONSHIP_TAB,
  isRelationshipMenuActive,
} from '../../relationshipViewNavigation';
import { buildRelationshipMenuSections } from '../../relationshipMenuData';
import { useCmdbPublicMenuItems } from '@/app/cmdb/hooks/useCmdbPublicMenuItems';

interface SideMenuProps {
  menuItems: MenuItem[];
  children?: React.ReactNode;
  showBackButton?: boolean;
  showProgress?: boolean;
  taskProgressComponent?: React.ReactNode;
  onBackButtonClick?: () => void;
}

const SideMenu: React.FC<SideMenuProps> = ({
  menuItems,
  children,
  showBackButton = true,
  showProgress = false,
  taskProgressComponent,
  onBackButtonClick,
}) => {
  const ASSET_NAME = 'asset_relationships';
  const IP_VIEW_NAME = 'asset_ip_view';

  const pathname = usePathname();
  const searchParams = useSearchParams();
  const router = useRouter();
  const modelId = searchParams.get('model_id');
  const { setSelectedAssoId, assoInstances, assoTypes } = useRelationships();

  // 左侧快捷入口：网络拓扑 / 应用拓扑 / 服务树 / 机房视图 / 机柜视图，直达关联关系页对应子视图（缩短操作路径）
  const { getTopoThemes } = useInstanceApi();
  const { t } = useTranslation();
  const [themes, setThemes] = useState<string[]>([]);
  const currentTab = searchParams.get('tab') || '';
  const publicItems = useCmdbPublicMenuItems();

  useCurrentEffect(({ guard }) => {
    if (!modelId) return;
    getTopoThemes(modelId)
      .then(guard((res: { themes: string[] }) => {
        setThemes(res?.themes || []);
      }))
      .catch(guard(() => { setThemes([]); }));
  }, [modelId]);

  const relItem = menuItems.find((m) => m.name === ASSET_NAME);
  const shortcuts = useMemo(() => {
    const list: { tab: string; title: string; icon: React.ReactNode }[] = [];
    if (themes.includes('network')) {
      list.push({ tab: 'network', title: t('Model.networkTopo'), icon: <ApartmentOutlined /> });
    }
    if (themes.includes('app_overview')) {
      list.push({ tab: 'appOverview', title: t('Model.applicationResourceOverview'), icon: <ApartmentOutlined /> });
    }
    if (themes.includes('service_tree') && modelId === 'system') {
      list.push({ tab: 'serviceTree', title: t('Model.serviceTree'), icon: <BranchesOutlined /> });
    }
    if (modelId === 'server_room') {
      list.push({ tab: 'roomView', title: t('Model.roomLayout'), icon: <AppstoreOutlined /> });
    }
    if (modelId === 'rack') {
      list.push({ tab: 'rackView', title: t('Model.rackElevation'), icon: <HddOutlined /> });
    }
    return list;
  }, [themes, modelId, t]);

  const goShortcut = (tab: string) => {
    if (!relItem?.url) return;
    const params = new URLSearchParams(searchParams);
    params.set('tab', tab);
    router.push(`${relItem.url}?${params.toString()}`);
  };

  const handleItemClick = (modelAsstId: string, item: MenuItem) => {
    if (!isActive(item.url) || currentTab !== DEFAULT_RELATIONSHIP_TAB) {
      router.push(
        buildRelationshipTabHref(
          item.url,
          searchParams,
          DEFAULT_RELATIONSHIP_TAB
        )
      );
    }
    setSelectedAssoId(modelAsstId);
  };

  const buildUrlWithParams = (path: string) => {
    const params = new URLSearchParams(searchParams);
    return `${path}?${params.toString()}`;
  };

  const shortcutTabs = shortcuts.map((shortcut) => shortcut.tab);

  const isActive = (path: string): boolean => {
    if (pathname === null) return false;
    return pathname.startsWith(path);
  };

  const isMenuItemActive = (item: MenuItem): boolean => {
    const pathMatches = isActive(item.url);
    if (item.name !== ASSET_NAME) return pathMatches;
    return isRelationshipMenuActive(pathMatches, currentTab, shortcutTabs);
  };

  const orderedMenuItems = useMemo(() => {
    const items = [...menuItems];
    const ipViewIndex = items.findIndex((item) => item.name === IP_VIEW_NAME);
    const relationIndex = items.findIndex((item) => item.name === ASSET_NAME);
    if (ipViewIndex === -1 || relationIndex === -1 || ipViewIndex < relationIndex) {
      return items;
    }
    const [ipViewItem] = items.splice(ipViewIndex, 1);
    items.splice(relationIndex, 0, ipViewItem);
    return items;
  }, [menuItems]);

  const relationData = useMemo(
    () => buildRelationshipMenuSections({
      instances: assoInstances || [],
      assoTypes,
      modelId: modelId || '',
    }),
    [assoInstances, assoTypes, modelId]
  );

  return (
    <aside
      className={`w-[216px] pr-3 flex flex-shrink-0 flex-col h-full ${sideMenuStyle.sideMenu}`}
    >
      {children && (
        <div
          className={`p-3 rounded-lg mb-3 min-h-[80px] ${sideMenuStyle.introduction}`}
        >
          {children}
        </div>
      )}
      <nav
        className={`flex flex-1 overflow-hidden relative rounded-lg ${sideMenuStyle.nav}`}
      >
        <ul className="p-3 flex-1">
          {orderedMenuItems.map((item) => (
            <React.Fragment key={item.url}>
              {item.name === ASSET_NAME && shortcuts.map((s) => {
                const active = isActive(item.url) && currentTab === s.tab;
                return (
                  <li
                    key={`sc-${s.tab}`}
                    className={`rounded-md mb-1 ${active ? sideMenuStyle.active : ''}`}
                  >
                    <button
                      type="button"
                      className={`group flex h-8 w-full cursor-pointer items-center rounded-md border-0 bg-transparent px-3 py-1.5 text-left text-[14.5px] leading-[22px] ${
                        active ? 'font-medium' : 'font-normal'
                      }`}
                      onClick={() => goShortcut(s.tab)}
                    >
                      <span className="inline-flex items-center pr-1.5 text-base leading-none">
                        {s.icon}
                      </span>
                      {s.title}
                    </button>
                  </li>
                );
              })}
              <li
                className={`rounded-md mb-1 ${isMenuItemActive(item) ? sideMenuStyle.active : ''}`}
              >
                <Link
                  href={item.name === ASSET_NAME
                    ? buildRelationshipTabHref(
                      item.url,
                      searchParams,
                      DEFAULT_RELATIONSHIP_TAB
                    )
                    : buildUrlWithParams(item.url)}
                  className={`group flex h-8 items-center rounded-md px-3 py-1.5 text-[14.5px] leading-[22px] ${
                    isMenuItemActive(item) ? 'font-medium' : 'font-normal'
                  }`}
                >
                  {item.icon && (
                    <Icon type={item.icon} className="pr-1.5 text-base leading-none" />
                  )}
                  {item.title}
                </Link>
              </li>
              {item.name === ASSET_NAME && !!relationData.length && (
                <div
                  className={`ml-4 mt-2 mb-2 pb-1 border-b border-[var(--color-border-2)] ${sideMenuStyle.relationList}`}
                >
                  {relationData.map((section, index) => (
                    <div key={section.title + index} className="mb-2">
                      <div className="text-[var(--color-text-4)] text-xs mb-2">
                        {section.title}
                      </div>
                      <div className="ml-3">
                        {section.children.map((subItem) => (
                          <button
                            type="button"
                            key={subItem.model_asst_id}
                            className="flex w-full justify-between items-center p-1 rounded-md text-left hover:bg-[var(--color-fill-1)]"
                            onClick={() =>
                              handleItemClick(subItem.model_asst_id, item)
                            }
                          >
                            <EllipsisWithTooltip
                              text={subItem.text}
                              className="w-[100px] overflow-hidden text-ellipsis whitespace-nowrap"
                            />
                            <span className="bg-[var(--color-fill-1)] px-2 py-0.5 rounded text-xs text-[var(--color-text-2)]">
                              {subItem.value}
                            </span>
                          </button>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </React.Fragment>
          ))}
          {publicItems.map((item) => (
            <li
              key={item.key}
              className={`rounded-md mb-1 ${isActive(item.url) ? sideMenuStyle.active : ''}`}
            >
              <Link
                href={buildUrlWithParams(item.url)}
                className={`group flex h-8 items-center rounded-md px-3 py-1.5 text-[14.5px] leading-[22px] ${
                  isActive(item.url) ? 'font-medium' : 'font-normal'
                }`}
              >
                <ApartmentOutlined className="pr-1.5 text-base leading-none" />
                {t(item.titleKey)}
              </Link>
            </li>
          ))}
        </ul>
        {showProgress && <>{taskProgressComponent}</>}
        {showBackButton && (
          <button
            type="button"
            className="absolute bottom-4 left-4 flex items-center py-2 rounded-md text-sm"
            onClick={onBackButtonClick}
            aria-label={t('common.back')}
          >
            <ArrowLeftOutlined className="mr-2" />
          </button>
        )}
      </nav>
    </aside>
  );
};

export default SideMenu;
