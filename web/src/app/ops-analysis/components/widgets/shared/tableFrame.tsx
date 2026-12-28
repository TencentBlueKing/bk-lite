import React, { useCallback, useEffect, useMemo, useRef } from 'react';
import type { TableProps } from 'antd';
import CustomTable from '@/components/custom-table';
import { useTranslation } from '@/utils/i18n';
import { fullscreenPopupContainer } from '@/utils/fullscreenPopupContainer';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import type { ScreenRenderContext, ValueConfig } from '@/app/ops-analysis/types/dashBoard';
import {
  getOpsChartThemeByMode,
  isScreenChartThemeMode,
} from '@/app/ops-analysis/utils/chartTheme';
import { rowScrollRead, watchTableAutoScroll } from '@/app/ops-analysis/utils/rowAutoScroll';
import type { useTableServerQuery } from '@/app/ops-analysis/utils/useTableServerQuery';
import { getScreenWidgetScale } from './screenMetrics';
import { useTableBodyScrollY } from './useTableBodyScrollY';
import styles from '../comTable.module.scss';

export interface WidgetTableProps {
  rawData: unknown;
  loading?: boolean;
  onReady?: (ready: boolean) => void;
  config?: ValueConfig;
  dataSource?: DatasourceItem;
  screenRenderContext?: ScreenRenderContext;
  onQueryChange?: (params: Record<string, any>) => void;
}

export interface WidgetTableRow {
  [key: string]: any;
}

type FrameProps = Pick<WidgetTableProps, 'config' | 'loading' | 'screenRenderContext'>
  & Pick<TableProps<WidgetTableRow>, 'columns' | 'rowKey' | 'expandable' | 'className'>
  & {
    rows: WidgetTableRow[];
    query: ReturnType<typeof useTableServerQuery<WidgetTableRow>>;
    placeholder?: React.ReactElement;
    children?: React.ReactNode;
  };

export const WidgetTableFrame = ({
  config,
  loading,
  screenRenderContext,
  query: { pagination, isPaginated, handleTableChange },
  rows,
  columns,
  rowKey,
  expandable,
  className,
  placeholder,
  children,
}: FrameProps) => {
  const { t } = useTranslation();
  const usesScreenTheme = isScreenChartThemeMode(config?.chartThemeMode);
  const screenTableTheme = getOpsChartThemeByMode(config?.chartThemeMode);
  const widgetScale = getScreenWidgetScale(screenRenderContext);
  const screenTableStyle = useMemo(() => {
    if (!usesScreenTheme) return undefined;

    return {
      '--ops-screen-table-bg': screenTableTheme.panelBg,
      '--ops-screen-table-subtle-bg': screenTableTheme.panelSubtleBg,
      '--ops-screen-table-border': screenTableTheme.panelBorderColor,
      '--ops-screen-table-text': screenTableTheme.axisLabelColor,
      '--ops-screen-table-heading': screenTableTheme.panelTitleColor,
      '--ops-screen-table-muted': screenTableTheme.singleValueMetaColor,
      '--ops-screen-table-accent': screenTableTheme.pieValueColor,
      '--ops-screen-table-row-bg': screenTableTheme.panelBg,
      '--ops-screen-table-row-alt-bg': screenTableTheme.panelSubtleBg,
      '--ops-screen-table-row-hover-bg': screenTableTheme.legendHoverBg,
      '--ops-screen-table-control-bg': screenTableTheme.panelBg,
      '--ops-screen-table-scrollbar-thumb': screenTableTheme.axisPointerColor,
      '--ops-screen-table-scrollbar-track': screenTableTheme.panelSubtleBg,
      '--ops-screen-table-header-font-size': `${Math.round(14 * widgetScale)}px`,
      '--ops-screen-table-body-font-size': `${Math.round(13 * widgetScale)}px`,
      '--ops-screen-table-line-height': `${Math.round(20 * widgetScale)}px`,
      '--ops-screen-table-cell-padding-y': `${Math.round(7 * widgetScale)}px`,
      '--ops-screen-table-cell-padding-x': `${Math.round(10 * widgetScale)}px`,
      '--ops-screen-table-pagination-font-size': `${Math.round(12 * widgetScale)}px`,
      '--ops-screen-table-pagination-gap': `${Math.round(6 * widgetScale)}px`,
      '--ops-screen-table-scrollbar-size': `${Math.round(8 * widgetScale)}px`,
    } as React.CSSProperties;
  }, [screenTableTheme, usesScreenTheme, widgetScale]);

  // 槽位挂上之后才测量。数字 y 用表头和分页的真实高度，不再乘 widgetUiScale。
  const tableSlotNodeRef = useRef<HTMLDivElement | null>(null);
  const { slotRef: setTableSlot, tableScrollY } = useTableBodyScrollY({
    hasPagination: isPaginated,
  });
  const tableSlotRef = useCallback((node: HTMLDivElement | null) => {
    tableSlotNodeRef.current = node;
    setTableSlot(node);
  }, [setTableSlot]);

  // 槽位 ref 是回调，函数上没有 current。表体要等 scroll.y 量完才出现，所以按高度重绑。
  // 暂停挂在整张表上，表头和分页也算在里面。
  useEffect(() => {
    return watchTableAutoScroll(
      tableSlotNodeRef.current,
      () => rowScrollRead(config, screenRenderContext?.enabled === true),
    );
  }, [config, rows, screenRenderContext?.enabled, tableScrollY]);

  if (placeholder) return placeholder;

  return (
    <div
      // 间距放在 h-full 内。外边距会把分页器顶到卡片裁剪区域。
      className={`${className ? className + ' ' : ''}flex h-full min-h-0 flex-col pt-2 ${usesScreenTheme ? styles.screenDarkRoot : ''}`}
      style={screenTableStyle}
    >
      {children}
      <div
        ref={tableSlotRef}
        className={`${styles.opsTableScroll} flex-1 min-h-0 overflow-hidden ${
          usesScreenTheme ? styles.screenDarkTableWrap : ''
        }`}
      >
        <CustomTable
          className={usesScreenTheme ? styles.screenDarkTable : undefined}
          columns={columns}
          dataSource={rows}
          loading={loading}
          rowKey={rowKey}
          expandable={expandable}
          size="small"
          pagination={
            isPaginated
              ? {
                current: pagination.current,
                pageSize: pagination.pageSize,
                total: pagination.total,
                showSizeChanger: {
                  getPopupContainer: fullscreenPopupContainer,
                },
                showQuickJumper: true,
                showTotal: (total) =>
                  `${t('common.total')} ${total} ${t('common.items')}`,
              }
              : false
          }
          onChange={isPaginated ? handleTableChange : undefined}
          // y 是槽位减去当时表头和分页后的像素，未乘 widgetUiScale。
          // 省略时无分页表格按内容撑高，会被卡片 overflow:hidden 裁掉且没有滚动条。
          measuredScrollY
          scroll={{
            x: 'max-content',
            y: tableScrollY,
          }}
        />
      </div>
    </div>
  );
};
