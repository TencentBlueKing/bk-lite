'use client';

import { RefreshAction } from '@/components/refresh-icon-button';
import React, { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, Dropdown, Tag, Tooltip } from 'antd';
import type { MenuProps } from 'antd';
import { DownOutlined, FileSyncOutlined, FilterOutlined, ReloadOutlined, StarFilled } from '@ant-design/icons';
import GroupTreeSelector from '@/components/group-tree-select';
import PermissionWrapper from '@/components/permission';
import { organizationLabels, type FilterGroupNode } from './advancedFilter';
import { useAssetDataStore, type FilterItem } from '@/app/cmdb/store';
import type { AttrFieldType, UserItem } from '@/app/cmdb/types/assetManage';
import { useTranslation } from '@/utils/i18n';
import assetDataStyle from '../index.module.scss';
import {
  assetToolbarActionIds,
  assetToolbarClusterWidth,
  fitAssetToolbar,
  readClusterMinWidth,
  readFlexGap,
  type AssetToolbarActionId,
  type AssetToolbarWidths,
} from './assetToolbarFit';
import RelationQuickFilters from './relationQuickFilters';
import type { QuickFilterSlot, RelationFilter } from './relationQuickFilter';
import SearchFilter from './searchFilter';
import { SavedFiltersMenu, useSavedFilterItems } from './savedFilters';

export interface AssetListToolbarProps {
  flushBottom: boolean;
  loading: boolean;
  onRefresh: () => void;
  groups?: FilterGroupNode[];
  organization: number[];
  onOrganizationChange: (value: number | number[] | undefined) => void;
  organizationRootId?: number;
  showConflictFilter: boolean;
  conflictFilterActive: boolean;
  onConflictFilterToggle: () => void;
  modelId: string;
  relationSlots: QuickFilterSlot[];
  onRelationFiltersChange: (filters: RelationFilter[]) => void;
  proxyOptions: { proxy_id: string; proxy_name: string }[];
  userList: UserItem[];
  displayFieldKeys: string[];
  attrList: AttrFieldType[];
  onSearch: (condition: FilterItem | null, value?: unknown) => void;
  onFilterChange: () => void;
  onOpenAdvanced: () => void;
  canExport: boolean;
  exportItems: MenuProps['items'];
  addItems: MenuProps['items'];
  advancedActive: boolean;
  pendingTransfers: number;
  onOpenTransfers: () => void;
  onOpenSubscription: () => void;
}

function sameCollapsed(left: readonly AssetToolbarActionId[], right: readonly AssetToolbarActionId[]) {
  return left.length === right.length && left.every((id, index) => id === right[index]);
}

function readSizerWidths(sizer: HTMLElement): AssetToolbarWidths {
  const widthOf = (id: string) => {
    const node = sizer.querySelector<HTMLElement>(`[data-toolbar-action="${id}"]`);
    return node ? Math.ceil(node.getBoundingClientRect().width) : 0;
  };
  return {
    advanced: widthOf('advanced'),
    advancedIcon: widthOf('advancedIcon'),
    saved: widthOf('saved'),
    refresh: widthOf('refresh'),
    transfer: widthOf('transfer'),
    subscription: widthOf('subscription'),
    export: widthOf('export'),
    create: widthOf('create'),
    more: widthOf('more'),
  };
}

function isToolbarClusterRoot(el: HTMLElement, filters: HTMLElement): boolean {
  return el === filters || el.dataset.toolbarCluster === 'true';
}

function clearManagedToolbarStyles(filters: HTMLElement) {
  filters.style.minWidth = '';
  filters.style.flexShrink = '';
  filters.querySelectorAll<HTMLElement>('[data-toolbar-cluster]').forEach((group) => {
    group.style.minWidth = '';
  });
}

function useAssetToolbarFit(measureKey: string, includeExport: boolean) {
  const rowRef = useRef<HTMLDivElement>(null);
  const filtersRef = useRef<HTMLDivElement>(null);
  const actionsRef = useRef<HTMLDivElement>(null);
  const iconsRef = useRef<HTMLDivElement>(null);
  const buttonsRef = useRef<HTMLDivElement>(null);
  const sizerRef = useRef<HTMLDivElement>(null);
  const [collapsed, setCollapsed] = useState<AssetToolbarActionId[]>([]);
  const collapsedRef = useRef(collapsed);
  collapsedRef.current = collapsed;

  useLayoutEffect(() => {
    const row = rowRef.current;
    const filters = filtersRef.current;
    const sizer = sizerRef.current;
    const actions = actionsRef.current;
    const icons = iconsRef.current;
    const buttons = buttonsRef.current;
    if (!row || !filters || !sizer || !actions || !icons || !buttons) return undefined;

    let frame = 0;
    let cancelled = false;
    const fieldObserveOptions: MutationObserverInit = {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['class', 'style'],
    };

    const fields = new MutationObserver((records) => {
      const external = records.some((record) => {
        if (record.type === 'childList') return true;
        const target = record.target;
        if (!(target instanceof HTMLElement)) return true;
        return !isToolbarClusterRoot(target, filters);
      });
      if (external) scheduleUpdate();
    });

    const update = () => {
      if (cancelled) return;
      // 测量和写下限期间断开，自己的 style 不会再排进下一帧。
      fields.disconnect();
      try {
        clearManagedToolbarStyles(filters);
        const actionWidths = readSizerWidths(sizer);
        const advancedCollapsed = collapsedRef.current.includes('advanced');
        const advancedDelta = Math.max(0, actionWidths.advanced - actionWidths.advancedIcon);
        const liveFilterMinWidth = Math.ceil(readClusterMinWidth(filters));
        const liveFilterPreferredWidth = Math.ceil(readClusterMinWidth(filters, true));
        const filterMinWidth = advancedCollapsed
          ? liveFilterMinWidth
          : Math.max(0, liveFilterMinWidth - advancedDelta);
        const filterPreferredWidth = advancedCollapsed
          ? liveFilterPreferredWidth + advancedDelta
          : liveFilterPreferredWidth;
        const clusterGap = readFlexGap(getComputedStyle(row));
        const actionGaps = {
          icons: readFlexGap(getComputedStyle(icons)),
          groups: readFlexGap(getComputedStyle(actions)),
          buttons: readFlexGap(getComputedStyle(buttons)),
        };
        const fit = fitAssetToolbar({
          containerWidth: row.clientWidth,
          filterMinWidth,
          filterPreferredWidth,
          clusterGap,
          actionGaps,
          actionWidths,
          includeExport,
        });
        setCollapsed((prev) => (sameCollapsed(prev, fit.collapsed) ? prev : fit.collapsed));

        const actionWidth = assetToolbarClusterWidth(
          assetToolbarActionIds(includeExport, fit.collapsed, fit.collapsed.length > 0),
          actionWidths,
          actionGaps,
        );
        const needsScroll = row.clientWidth < filterMinWidth + clusterGap + actionWidth;

        // 子簇下限保证控件还能缩；仅整行低于绝对下限时锁宽并横向滚动，否则筛选区继续弹性收缩。
        for (const group of filters.querySelectorAll<HTMLElement>('[data-toolbar-cluster]')) {
          group.style.minWidth = `${readClusterMinWidth(group)}px`;
        }
        if (needsScroll) {
          filters.style.minWidth = `${filterMinWidth}px`;
          filters.style.flexShrink = '0';
        }
        filters.style.flexWrap = 'nowrap';
        row.style.flexWrap = 'nowrap';
      } finally {
        if (!cancelled) fields.observe(filters, fieldObserveOptions);
      }
    };

    const scheduleUpdate = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(update);
    };

    const observer = new ResizeObserver(scheduleUpdate);
    observer.observe(row);
    observer.observe(filters);
    observer.observe(sizer);
    fields.observe(filters, fieldObserveOptions);

    update();
    frame = requestAnimationFrame(update);

    document.fonts?.ready.then(() => {
      if (!cancelled) scheduleUpdate();
    }).catch(() => undefined);

    return () => {
      cancelled = true;
      cancelAnimationFrame(frame);
      fields.disconnect();
      observer.disconnect();
    };
  }, [includeExport, measureKey]);

  return {
    rowRef,
    filtersRef,
    sizerRef,
    actionsRef,
    iconsRef,
    buttonsRef,
    collapsed,
    showMore: collapsed.length > 0,
  };
}

const AssetListToolbar: React.FC<AssetListToolbarProps> = ({
  flushBottom,
  loading,
  onRefresh,
  groups,
  organization,
  onOrganizationChange,
  organizationRootId,
  showConflictFilter,
  conflictFilterActive,
  onConflictFilterToggle,
  modelId,
  relationSlots,
  onRelationFiltersChange,
  proxyOptions,
  userList,
  displayFieldKeys,
  attrList,
  onSearch,
  onFilterChange,
  onOpenAdvanced,
  canExport,
  exportItems,
  addItems,
  advancedActive,
  pendingTransfers,
  onOpenTransfers,
  onOpenSubscription,
}) => {
  const { t } = useTranslation();
  const groupPaths = useMemo(() => new Map(
    organizationLabels(groups).map(({ key, label }) => [key, label]),
  ), [groups]);
  const transferLabel = `${t('Transfer.title')}${pendingTransfers ? ` (${pendingTransfers})` : ''}`;
  const searchAttr = useAssetDataStore((state) => state.searchAttr);
  const measureKey = [
    modelId,
    searchAttr,
    t('subscription.dataSubscription'),
    t('export'),
    t('common.new'),
    t('more'),
    relationSlots.length,
    showConflictFilter ? 1 : 0,
    attrList.length,
  ].join('|');
  const fit = useAssetToolbarFit(measureKey, canExport);
  const collapsed = new Set(fit.collapsed);

  const savedItems = useSavedFilterItems(modelId);
  const moreItems = useMemo<MenuProps['items']>(() => {
    const hidden: NonNullable<MenuProps['items']> = [];
    if (fit.collapsed.includes('transfer')) {
      hidden.push({
        key: 'transfers',
        label: transferLabel,
        onClick: onOpenTransfers,
      });
    }
    if (fit.collapsed.includes('subscription')) {
      hidden.push({
        key: 'subscription',
        label: t('subscription.dataSubscription'),
        onClick: onOpenSubscription,
      });
    }
    if (fit.collapsed.includes('export') && canExport) {
      hidden.push({ key: 'export', label: t('export'), children: exportItems });
    }
    if (fit.collapsed.includes('saved')) {
      hidden.push({ key: 'saved', label: t('FilterBar.savedFilters'), children: savedItems });
    }
    return hidden;
  }, [savedItems, canExport, exportItems, fit.collapsed, onOpenSubscription, onOpenTransfers, t, transferLabel]);

  const actionButtonClass = 'shrink-0 px-3! gap-1.5! @max-[1200px]/asset-toolbar:px-2.5! @max-[1200px]/asset-toolbar:gap-1!';
  const advancedLabel = t('AdvancedFilter.title');
  const renderAdvanced = (compact: boolean) => (
    <Button
      className={`${compact ? 'shrink-0 size-8! p-0!' : actionButtonClass} ${
        advancedActive
          ? 'border-[var(--color-primary-bg-active)]! bg-[color-mix(in_srgb,var(--color-primary-bg-active)_60%,var(--color-primary-bg))]! text-[var(--color-primary)]! hover:border-[var(--color-primary)]! hover:bg-[var(--color-primary-bg-active)]!'
          : ''
      }`}
      icon={<FilterOutlined />}
      aria-label={advancedLabel}
      aria-pressed={advancedActive}
      onClick={onOpenAdvanced}
    >
      {!compact && advancedLabel}
    </Button>
  );

  const renderTransferButton = () => (
    <Button
      className="size-8! shrink-0"
      icon={<FileSyncOutlined className="text-base" />}
      aria-label={transferLabel}
      onClick={onOpenTransfers}
    />
  );
  const renderSubscriptionButton = () => (
    <Button className={actionButtonClass} onClick={onOpenSubscription}>
      {t('subscription.dataSubscription')}
    </Button>
  );
  const renderExportButton = () => (
    <Button className={actionButtonClass}>
      <span>{t('export')}</span>
      <DownOutlined className="text-xs" />
    </Button>
  );
  const renderMoreButton = () => (
    <Button className={actionButtonClass}>
      <span>{t('more')}</span>
      <DownOutlined className="text-xs" />
    </Button>
  );
  const renderCreateButton = () => (
    <Button type="primary" className={actionButtonClass}>
      <span>{t('common.new')}</span>
      <DownOutlined className="text-xs" />
    </Button>
  );

  return (
    <div className={`@container/asset-toolbar relative ${flushBottom ? '' : 'mb-4'}`}>
      <div ref={fit.rowRef} role="toolbar" aria-label={t('common.listToolbar')} className="flex w-full min-w-0 flex-nowrap items-center justify-between gap-x-4 overflow-x-auto">
        <div ref={fit.filtersRef} className="flex min-w-0 shrink items-center gap-2 @max-[1200px]/asset-toolbar:gap-x-1.5">
          <Tooltip title={organization.length ? organization.map((id) => (
            <div key={id}>{groupPaths.get(String(id)) ?? id}</div>
          )) : undefined}>
            <div
              className={`${assetDataStyle.toolbarOrganization} w-[168px] min-w-[140px] max-w-[168px] shrink whitespace-nowrap`}
              style={{ flex: '0 1 168px', '--org-extra': organization.length > 1 ? `"+${organization.length - 1}"` : 'none' } as React.CSSProperties}
            >
              <GroupTreeSelector
                placeholder={t('FilterBar.organization')}
                value={organization}
                onChange={onOrganizationChange}
                filterByRootId={organizationRootId}
              />
            </div>
          </Tooltip>
          {showConflictFilter ? (
            <button
              type="button"
              className="shrink-0"
              aria-pressed={conflictFilterActive}
              onClick={onConflictFilterToggle}
            >
              <Tag
                className="me-0!"
                color={conflictFilterActive ? 'error' : 'default'}
              >
                {t('IPAM.conflictFilter')}
              </Tag>
            </button>
          ) : null}
          <RelationQuickFilters
            key={`relation-quick-${modelId}`}
            slots={relationSlots}
            onChange={onRelationFiltersChange}
          />
          <SearchFilter
            key={`search-${modelId}`}
            allowShrink
            proxyOptions={proxyOptions}
            userList={userList}
            modelId={modelId}
            displayFieldKeys={displayFieldKeys}
            attrList={attrList}
            onSearch={onSearch}
            onChange={onFilterChange}
            onFilterChange={onFilterChange}
          />
          <Tooltip trigger={['hover', 'focus']} title={collapsed.has('advanced') ? advancedLabel : undefined}>
            {renderAdvanced(collapsed.has('advanced'))}
          </Tooltip>
        </div>
        <div ref={fit.actionsRef} className="flex shrink-0 items-center gap-4">
          <div
            ref={fit.iconsRef}
            className="flex shrink-0 items-center gap-2"
          >
            <RefreshAction
              label={t('common.refresh')}
              trigger={['hover', 'focus']}
              type="text"
              className="size-8! shrink-0 [&_.anticon]:text-base"
              aria-label={t('common.refresh')}
              loading={loading}
              disabled={loading}
              onClick={onRefresh}
            />
            {!collapsed.has('saved') && <SavedFiltersMenu items={savedItems} />}
          </div>
          <div ref={fit.buttonsRef} className="flex shrink-0 items-center gap-2 @max-[1200px]/asset-toolbar:gap-1.5">
            {!collapsed.has('transfer') && (
              <Badge count={pendingTransfers} size="small" color="var(--color-primary)" offset={[-3, 7]}>
                <Tooltip title={transferLabel} trigger={['hover', 'focus']}>
                  {renderTransferButton()}
                </Tooltip>
              </Badge>
            )}
            {collapsed.has('subscription') ? null : renderSubscriptionButton()}
            {canExport && !collapsed.has('export') ? (
              <Dropdown menu={{ items: exportItems }} placement="bottom">{renderExportButton()}</Dropdown>
            ) : null}
            {fit.showMore ? (
              <Dropdown menu={{ items: moreItems }} placement="bottom">{renderMoreButton()}</Dropdown>
            ) : null}
            <PermissionWrapper requiredPermissions={['Add']}>
              <Dropdown menu={{ items: addItems }} placement="bottom">{renderCreateButton()}</Dropdown>
            </PermissionWrapper>
          </div>
        </div>
      </div>
      <div ref={fit.sizerRef} className={`${assetDataStyle.actionSizer} inline-flex`} aria-hidden inert>
        <span data-toolbar-action="advanced" className="inline-flex">{renderAdvanced(false)}</span>
        <span data-toolbar-action="advancedIcon" className="inline-flex">{renderAdvanced(true)}</span>
        <span data-toolbar-action="saved" className="inline-flex"><Button type="text" className="size-8!" icon={<StarFilled />} /></span>
        <span data-toolbar-action="refresh" className="inline-flex"><Button type="text" className="size-8!" icon={<ReloadOutlined className="text-base" />} /></span>
        <span data-toolbar-action="transfer" className="inline-flex">{renderTransferButton()}</span>
        <span data-toolbar-action="subscription" className="inline-flex">{renderSubscriptionButton()}</span>
        {canExport ? (
          <span data-toolbar-action="export" className="inline-flex">{renderExportButton()}</span>
        ) : null}
        <span data-toolbar-action="more" className="inline-flex">{renderMoreButton()}</span>
        <span data-toolbar-action="create" className="inline-flex">
          <PermissionWrapper requiredPermissions={['Add']}>{renderCreateButton()}</PermissionWrapper>
        </span>
      </div>
    </div>
  );
};

export default AssetListToolbar;
