'use client';

import React from 'react';
import { Button, Spin } from 'antd';
import { useTranslation } from '@/utils/i18n';
import type { DirectoryEmptyKind } from './directoryQuery';

export function DirectoryRoundNotice(props: {
  kind: DirectoryEmptyKind;
  hiddenCount: number;
  showHidden: boolean;
  onRetry?: () => void;
}) {
  const { t } = useTranslation();
  const text = props.kind === 'noFavorites'
    ? t('monitor.views.favoriteEmpty', '还没有关注的指标，可在卡片上点星关注')
    : props.kind === 'pageMiss'
      ? t('monitor.views.favoritePageMiss', '本页没有已关注的指标，可切换页签或翻页')
      : props.kind === 'noData'
        ? t(
          'monitor.views.filteredNoData',
          '当前时间范围内没有有数据的指标，可调整时间、切换页签、翻页或关闭过滤',
        )
        : props.kind === 'intersection'
          ? t(
            'monitor.views.filterIntersectionEmpty',
            '没有同时满足条件的指标，可切换页签、翻页或调整筛选',
          )
          : props.kind === 'loadFailed'
            ? t('monitor.views.loadFailed', '加载失败')
            : '';

  return (
    <>
      {props.kind === 'loading' ? (
        <div className="flex flex-col items-center justify-center py-[48px] text-[var(--color-text-3)]">
          <Spin />
          <div className="mt-[8px]">{t('monitor.views.metricsLoading', '正在加载')}</div>
        </div>
      ) : null}
      {props.showHidden ? (
        <div className="mb-[8px] text-[13px] text-[var(--color-text-3)]">
          {t(
            'monitor.views.hiddenEmptyCount',
            '已隐藏 {count} 个没有数据的指标',
            { count: props.hiddenCount },
          )}
        </div>
      ) : null}
      {text ? (
        <div className="py-[24px] text-center text-[var(--color-text-3)]">
          {text}
          {props.kind === 'loadFailed' && props.onRetry ? (
            <div className="mt-2">
              <Button size="small" onClick={props.onRetry}>
                {t('common.retry')}
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}
    </>
  );
}
