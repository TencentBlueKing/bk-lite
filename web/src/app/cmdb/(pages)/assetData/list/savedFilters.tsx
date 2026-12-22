'use client';

import React, { useState } from 'react';
import { Button, Dropdown, Modal, Tooltip, message, type MenuProps } from 'antd';
import { StarFilled, CloseOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { useAssetDataStore, type SavedFilter } from '@/app/cmdb/store';
import { useSavedFiltersApi } from '@/app/cmdb/api/userConfig';
import searchFilterStyle from './searchFilter.module.scss';

const SAVED_FILTERS_CONFIG_KEY = 'cmdb_saved_filters';

function useModelFilters(modelId: string) {
  const all = useAssetDataStore((state) => state.user_configs.cmdb_saved_filters);
  const updateUserConfig = useAssetDataStore((state) => state.updateUserConfig);
  const { saveFilters } = useSavedFiltersApi();

  const replace = async (filters: SavedFilter[]) => {
    const updated = { ...all, [modelId]: filters };
    await saveFilters(SAVED_FILTERS_CONFIG_KEY, updated, !all);
    updateUserConfig(SAVED_FILTERS_CONFIG_KEY, updated);
  };

  return { savedFilters: all?.[modelId] || [], replace };
}

export function useSaveFilter(modelId: string) {
  const { t } = useTranslation();
  const { savedFilters, replace } = useModelFilters(modelId);
  const [saving, setSaving] = useState(false);

  const saveFilter = async (name: string, build: (name: string) => SavedFilter) => {
    const trimmed = name.trim();
    if (!trimmed) {
      message.warning(t('FilterBar.filterNameRequired'));
      return false;
    }
    setSaving(true);
    try {
      await replace([...savedFilters, build(trimmed)]);
      message.success(t('FilterBar.saveSuccess'));
      return true;
    } catch {
      message.error(t('FilterBar.saveFailed'));
      return false;
    } finally {
      setSaving(false);
    }
  };

  return { saving, saveFilter };
}

export function useSavedFilterItems(modelId: string) {
  const { t } = useTranslation();
  const { savedFilters, replace } = useModelFilters(modelId);
  const applySavedFilter = useAssetDataStore((state) => state.applySavedFilter);

  const handleDeleteSavedFilter = (filter: SavedFilter, event: React.MouseEvent) => {
    event.preventDefault();
    event.stopPropagation();
    Modal.confirm({
      title: t('common.confirm'),
      content: t('common.delConfirmCxt'),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      centered: true,
      onOk: async () => {
        await replace(savedFilters.filter((item) => item.id !== filter.id));
        message.success(t('FilterBar.deleteSuccess'));
      },
    });
  };

  const items: MenuProps['items'] = savedFilters.length
    ? savedFilters.map((filter) => ({
      key: filter.id,
      label: (
        <div className="flex min-w-[180px] items-center justify-between gap-3">
          <span className="min-w-0 flex-1 truncate" onClick={() => applySavedFilter(filter)}>{filter.name}</span>
          <CloseOutlined
            className="shrink-0 text-[10px] text-[var(--color-text-3)]"
            onClick={(event) => handleDeleteSavedFilter(filter, event)}
          />
        </div>
      ),
    }))
    : [{ key: 'empty', disabled: true, label: t('FilterBar.noSavedFilters', '暂无已收藏条件') }];

  return items;
}

export function SavedFiltersMenu({ items }: { items: MenuProps['items'] }) {
  const { t } = useTranslation();
  return (
    <Dropdown menu={{ items }} trigger={['hover', 'click']}>
      <Tooltip title={t('FilterBar.savedFilters')} trigger={['hover', 'focus']}>
        <Button
          type="text"
          className="size-7! shrink-0 hover:bg-[var(--color-fill-1)]!"
          aria-label={t('FilterBar.savedFilters')}
          icon={<StarFilled className={searchFilterStyle.starIcon} />}
        />
      </Tooltip>
    </Dropdown>
  );
}
