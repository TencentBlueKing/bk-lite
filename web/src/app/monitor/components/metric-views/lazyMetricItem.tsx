'use client';

import React, {
  useState,
  useRef,
  useEffect,
  useCallback,
  useMemo
} from 'react';
import { Spin, Tooltip } from 'antd';
import { BellOutlined, SearchOutlined, StarFilled, StarOutlined } from '@ant-design/icons';
import LineChart from '@/app/monitor/components/charts/lineChart';
import { TableDataItem, MetricItem, ChartData } from '@/app/monitor/types';
import { useTranslation } from '@/utils/i18n';
import { useUnitTransform } from '@/app/monitor/hooks/useUnitTransform';
import { Dayjs } from 'dayjs';
import Icon from '@/components/icon';
import { areLazyMetricItemPropsEqual } from './lazyMetricItemMemo';

interface LazyMetricItemProps {
  item: MetricItem;
  isLoading: boolean;
  onVisible: (metric: MetricItem) => void;
  onSearchClick: (item: MetricItem) => void;
  onPolicyClick: (item: MetricItem) => void;
  onXRangeChange: (arr: [Dayjs, Dayjs]) => void;
  resetKey?: number;
  isLoaded: boolean;
  isCancelled: boolean;
  onVisibilityChange: (metricId: number, isVisible: boolean) => void;
  isInViewport: boolean;
  xAxisDomain?: [number, number];
  starred?: boolean;
  onToggleStar?: (item: MetricItem) => void;
  queryFailed?: boolean;
  onRetry?: () => void;
}

const LazyMetricItem: React.FC<LazyMetricItemProps> = ({
  item,
  isLoading,
  onVisible,
  onSearchClick,
  onPolicyClick,
  onXRangeChange,
  resetKey = 0,
  isLoaded,
  isCancelled,
  onVisibilityChange,
  isInViewport,
  xAxisDomain,
  starred = false,
  onToggleStar,
  queryFailed = false,
  onRetry,
}) => {
  const ref = useRef<HTMLDivElement>(null);
  const observerRef = useRef<IntersectionObserver | null>(null);
  const [hasBeenVisible, setHasBeenVisible] = useState(false);
  const { t } = useTranslation();
  const { findUnitNameById } = useUnitTransform();

  // 缓存 observer 配置
  const observerOptions = useMemo(
    () => ({
      threshold: 0.1,
      // 两列卡片高度约 220px；预取下一行，避免滚动到卡片后才开始等待请求。
      rootMargin: '240px 0px'
    }),
    []
  );

  // 重置可见状态
  useEffect(() => {
    setHasBeenVisible(false);
  }, [resetKey]);

  // IntersectionObserver 懒加载逻辑
  useEffect(() => {
    const element = ref.current;
    if (!element) return;

    // 创建 observer
    const observer = new IntersectionObserver(([entry]) => {
      const isCurrentlyVisible = entry.isIntersecting;
      onVisibilityChange(item.id, isCurrentlyVisible);

      if (
        isCurrentlyVisible &&
        (!hasBeenVisible || (isCancelled && !isLoading))
      ) {
        setHasBeenVisible(true);
        onVisible(item);
      }
    }, observerOptions);

    observerRef.current = observer;
    observer.observe(element);

    // Cleanup
    return () => {
      if (observerRef.current && element) {
        observerRef.current.unobserve(element);
        observerRef.current.disconnect();
        observerRef.current = null;
      }
    };
  }, [item.id, hasBeenVisible, isCancelled, isLoading, observerOptions]);

  const getUnit = useCallback(
    (item: TableDataItem) => {
      const unitName = findUnitNameById(item.displayUnit);
      return unitName ? `（${unitName}）` : '\u00A0\u00A0';
    },
    [findUnitNameById]
  );

  return (
    <div
      ref={ref}
      className={`w-[49%] border p-[10px] mb-[10px] ${
        starred
          ? 'border-[#93c5fd] shadow-[0_1px_4px_rgba(37,99,235,0.08)]'
          : 'border-[var(--color-border-1)]'
      }`}
    >
      <div className="relative z-20 flex justify-between items-center gap-[8px]">
        <div className="min-w-0 flex-1 text-[14px]">
          <div className="flex items-center min-w-0">
            <span
              className="font-[600] overflow-hidden text-ellipsis whitespace-nowrap"
              title={`${item.display_name || ''}${item.name ? ` (${item.name})` : ''}`}
            >
              {item.display_name}
            </span>
            <span className="text-[var(--color-text-3)] text-[12px] shrink-0 ml-[2px]">
              {getUnit(item)}
            </span>
            <Tooltip placement="topLeft" title={item.display_description}>
              <span className="inline-flex items-center shrink-0 ml-[2px] cursor-pointer text-[var(--color-text-3)] leading-none">
                <Icon type="a-shuoming2" className="text-[14px]" />
              </span>
            </Tooltip>
            {item.seriesBudget?.truncated ? (
              <Tooltip
                placement="top"
                title={t('monitor.views.seriesTruncated', '', {
                  limit: item.seriesBudget.limit
                })}
              >
                <span className="ml-[8px] shrink-0 text-[12px] text-[var(--color-primary)] cursor-default whitespace-nowrap">
                  {t('monitor.views.seriesTruncatedShort', '', {
                    limit: item.seriesBudget.limit
                  })}
                </span>
              </Tooltip>
            ) : null}
          </div>
          {item.name ? (
            <div
              className="mt-[2px] text-[12px] leading-[18px] text-[var(--color-text-3)] overflow-hidden text-ellipsis whitespace-nowrap"
              title={item.name}
            >
              {item.name}
            </div>
          ) : null}
        </div>
        <div className="shrink-0 text-[var(--color-text-3)] leading-none flex items-center">
          <button
            type="button"
            className={`relative z-20 inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-[2px] text-[12px] leading-none cursor-pointer ${
              starred
                ? 'border-[#bfdbfe] bg-[#eff6ff] text-[#2563eb]'
                : 'border-[var(--color-border-1)] bg-[var(--color-fill-1)] text-[var(--color-text-3)]'
            }`}
            aria-pressed={starred}
            aria-label={starred
              ? t('monitor.views.favorited', '已关注')
              : t('monitor.views.favorite', '关注')}
            onPointerDown={(event) => event.stopPropagation()}
            onClick={(event) => {
              event.stopPropagation();
              onToggleStar?.(item);
            }}
          >
            <span aria-hidden="true">{starred ? <StarFilled /> : <StarOutlined />}</span>
            <span>
              {starred
                ? t('monitor.views.favorited', '已关注')
                : t('monitor.views.favorite', '关注')}
            </span>
          </button>
          <Tooltip placement="topRight" title={t('monitor.views.quickSearch')}>
            <button
              type="button"
              className="ml-[6px] cursor-pointer text-[12px] hover:text-[var(--color-primary)] inline-flex items-center"
              onClick={() => onSearchClick(item)}
            >
              <SearchOutlined />
            </button>
          </Tooltip>
          <Tooltip
            placement="topRight"
            title={t('monitor.events.createPolicy')}
          >
            <BellOutlined
              className="ml-[6px] cursor-pointer"
              onClick={() => onPolicyClick(item)}
            />
          </Tooltip>
        </div>
      </div>
      <div className="h-[200px] mt-[10px] relative">
        {isLoading ? (
          <div className="flex items-center justify-center h-full">
            <Spin />
          </div>
        ) : queryFailed ? (
          <div className="flex h-full flex-col items-center justify-center gap-[8px] text-[var(--color-text-3)]">
            <span>{t('monitor.views.loadFailed', '加载失败')}</span>
            {onRetry ? (
              <button
                type="button"
                className="text-[var(--color-primary)]"
                onClick={onRetry}
              >
                {t('common.retry', '重试')}
              </button>
            ) : null}
          </div>
        ) : (
          <>
            <LineChart
              metric={item}
              data={
                isInViewport && isLoaded
                  ? (item.viewData as ChartData[]) || []
                  : []
              }
              unit={item.displayUnit}
              onXRangeChange={onXRangeChange}
              xAxisDomain={xAxisDomain}
            />
          </>
        )}
      </div>
    </div>
  );
};

const MemoizedLazyMetricItem = React.memo(LazyMetricItem, (prev, next) => (
  areLazyMetricItemPropsEqual(prev, next)
  && prev.item.name === next.item.name
  && prev.starred === next.starred
  && prev.queryFailed === next.queryFailed
));

function LazyMetricItemBridge(props: LazyMetricItemProps) {
  const toggleRef = useRef(props.onToggleStar);
  toggleRef.current = props.onToggleStar;
  const onToggleStar = useCallback((item: MetricItem) => {
    toggleRef.current?.(item);
  }, []);
  return <MemoizedLazyMetricItem {...props} onToggleStar={onToggleStar} />;
}

export default LazyMetricItemBridge;
