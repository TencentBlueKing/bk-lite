'use client';

import React, { useMemo, useEffect, useCallback, useState } from 'react';
import sideMenuStyle from './index.module.scss';
import { useModelApi, useInstanceApi } from '@/app/cmdb/api';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { usePathname, useSearchParams, useRouter } from 'next/navigation';
import { SubLayoutSideMenu } from '@/components/layout';
import {
  ApartmentOutlined, AppstoreOutlined, HddOutlined,
} from '@ant-design/icons';
import { MenuItem } from '@/types/index';
import { useRelationships } from '@/app/cmdb/context/relationships';
import { useTranslation } from '@/utils/i18n';

interface SideMenuProps {
  menuItems: MenuItem[];
  children?: React.ReactNode;
  showBackButton?: boolean;
  showProgress?: boolean;
  taskProgressComponent?: React.ReactNode;
  onBackButtonClick?: () => void;
}

interface ListItem {
  text: string;
  value?: number;
  model_asst_id: string;
}

interface RelationSection {
  title: string;
  children: ListItem[];
}
interface ModelAssociation {
  _id: number;
  _label: string;
  is_pre: boolean;
  mapping: string;
  model_asst_id: string;
  asst_id: string;
  src_id: number;
  src_model_id: string;
  src_model_name?: string;
  dst_id: number;
  dst_model_id: string;
  dst_model_name?: string;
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

  const { getModelAssociations } = useModelApi();

  const pathname = usePathname();
  const searchParams = useSearchParams();
  const router = useRouter();
  const modelId = searchParams.get('model_id');
  const { setSelectedAssoId, assoInstances, assoTypes } =
    useRelationships();
  const [allAssociations, setAllAssociations] = useState<ModelAssociation[]>(
    []
  );

  // 左侧快捷入口：网络拓扑 / 机房视图 / 机柜视图，直达关联关系页对应子视图（缩短操作路径）
  const { getTopoThemes } = useInstanceApi();
  const { t } = useTranslation();
  const [themes, setThemes] = useState<string[]>([]);
  const currentTab = searchParams.get('tab') || '';

  useEffect(() => {
    if (!modelId) return;
    let cancelled = false;
    getTopoThemes(modelId)
      .then((res: { themes: string[] }) => {
        if (!cancelled) setThemes(res?.themes || []);
      })
      .catch(() => {
        if (!cancelled) setThemes([]);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [modelId]);

  const relItem = menuItems.find((m) => m.name === ASSET_NAME);
  const shortcuts = useMemo(() => {
    const list: { tab: string; title: string; icon: React.ReactNode }[] = [];
    if (themes.includes('network')) {
      list.push({ tab: 'network', title: t('Model.networkTopo'), icon: <ApartmentOutlined /> });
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
    if (!isActive(item.url)) {
      const newUrl = buildUrlWithParams(item.url);
      router.push(newUrl);
    }
    setSelectedAssoId(modelAsstId);
  };

  const buildUrlWithParams = (path: string) => {
    const params = new URLSearchParams(searchParams);
    return `${path}?${params.toString()}`;
  };

  const isActive = (path: string): boolean => {
    if (pathname === null) return false;
    return pathname.startsWith(path);
  };

  useEffect(() => {
    fetchAllAssociations(modelId || '');
  }, []);

  const fetchAllAssociations = useCallback(
    async (modelId: string) => {
      if (!modelId) return;
      try {
        const data = await getModelAssociations(modelId);
        setAllAssociations(Array.isArray(data) ? data : []);
      } catch {
        setAllAssociations([]);
      }
    },
    [getModelAssociations]
  );

  const relationData = useMemo<RelationSection[]>(() => {
    if (!assoInstances?.length) return [];

    const filterAssoList: any = allAssociations.filter((item) => {
      return assoInstances.every(
        (asso) => asso.model_asst_id !== item.model_asst_id
      );
    });
    const groupedData = assoInstances
      .concat(filterAssoList)
      .reduce((acc, item) => {
        const title =
          assoTypes.find((type) => type.asst_id === item.asst_id)?.asst_name ||
          '--';
        if (!acc.has(title)) {
          acc.set(title, []);
        }

        const text =
          item.dst_model_id === modelId
            ? item.src_model_name || item.src_model_id
            : item.dst_model_name || item.dst_model_id;

        acc.get(title)?.push({
          model_asst_id: item.model_asst_id,
          text,
          value: item.inst_list?.length || 0,
        });

        return acc;
      }, new Map());

    return Array.from(groupedData.entries()).map(([title, children]) => {
      const dedupedMap = new Map<string, ListItem>();

      children.forEach((child: ListItem) => {
        const dedupKey = child.model_asst_id;
        const existing = dedupedMap.get(dedupKey);

        if (!existing) {
          dedupedMap.set(dedupKey, child);
          return;
        }

        const existingValue = existing.value || 0;
        const currentValue = child.value || 0;

        if (currentValue > existingValue) {
          dedupedMap.set(dedupKey, child);
        }
      });

      return {
        title,
        children: Array.from(dedupedMap.values()),
      };
    });
  }, [assoInstances, assoTypes, allAssociations]);

  return (
    <SubLayoutSideMenu
      menuItems={menuItems}
      showBackButton={showBackButton}
      showProgress={showProgress}
      taskProgressComponent={taskProgressComponent}
      onBackButtonClick={onBackButtonClick}
      flush
      className={sideMenuStyle.sideMenu}
      introClassName={sideMenuStyle.introduction}
      navClassName={`${sideMenuStyle.nav} flex overflow-hidden`}
      listClassName="p-3 flex-1"
      itemClassName="rounded-md mb-1"
      activeItemClassName={sideMenuStyle.active}
      renderBeforeItem={(item) => {
        if (item.name !== ASSET_NAME) return null;

        return shortcuts.map((shortcut) => {
          const active = isActive(item.url) && currentTab === shortcut.tab;

          return (
            <li
              key={`sc-${shortcut.tab}`}
              className={`rounded-md mb-1 ${active ? sideMenuStyle.active : ''}`}
            >
              <a
                className="group flex h-8 cursor-pointer items-center rounded-md px-3 py-1.5 text-[14.5px] font-normal leading-[22px]"
                onClick={() => goShortcut(shortcut.tab)}
              >
                <span className="inline-flex items-center pr-1.5 text-base leading-none">
                  {shortcut.icon}
                </span>
                {shortcut.title}
              </a>
            </li>
          );
        });
      }}
      renderAfterItem={(item) => {
        if (item.name !== ASSET_NAME || !relationData?.length) return null;

        return (
          <div
            className={`ml-4 mt-2 mb-2 pb-1 border-b border-[var(--color-border-2)] ${sideMenuStyle.relationList}`}
          >
            {relationData.map((section, index) => (
              <div key={section.title + index} className="mb-2">
                <div className="text-[var(--color-text-4)] text-xs mb-2">
                  {section.title}
                </div>
                <div className="ml-3">
                  {section.children.map(
                    (subItem: ListItem, itemIndex: number) => (
                      <button
                        type="button"
                        key={itemIndex}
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
                    )
                  )}
                </div>
              </div>
            ))}
          </div>
        );
      }}
    >
      {children}
    </SubLayoutSideMenu>
  );
};

export default SideMenu;
