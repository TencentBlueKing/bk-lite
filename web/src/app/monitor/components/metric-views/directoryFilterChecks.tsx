'use client';

import React from 'react';
import { Checkbox } from 'antd';
import { useTranslation } from '@/utils/i18n';

const checkClassName = '!m-0 !inline-flex !h-8 !items-center !leading-none';

export function DirectoryFilterChecks(props: {
  favoritesOn: boolean;
  favoritesDisabled: boolean;
  favoriteCount: number;
  hideEmpty: boolean;
  onFavoritesChange: (on: boolean) => void;
  onHideEmptyChange: (on: boolean) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="inline-flex h-8 shrink-0 items-center gap-4 whitespace-nowrap">
      <Checkbox
        className={checkClassName}
        checked={props.favoritesOn}
        disabled={props.favoritesDisabled}
        onChange={(event) => props.onFavoritesChange(event.target.checked)}
      >
        {props.favoriteCount > 0
          ? t('monitor.views.favoriteMetricsCount', '我关注的指标 ({count})', { count: props.favoriteCount })
          : t('monitor.views.favoriteMetrics', '我关注的指标')}
      </Checkbox>
      <Checkbox
        className={checkClassName}
        checked={props.hideEmpty}
        onChange={(event) => props.onHideEmptyChange(event.target.checked)}
      >
        {t('monitor.views.filterEmpty', '过滤无数据')}
      </Checkbox>
    </div>
  );
}
