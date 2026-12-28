import React, {
  useEffect,
  useState,
  useMemo,
  useCallback,
} from 'react';
import { Input, Select, DatePicker, Tooltip } from 'antd';
import { SearchOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useTranslation } from '@/utils/i18n';
import {
  WidgetTableFrame,
  type WidgetTableProps,
  type WidgetTableRow,
} from './shared/tableFrame';
import {
  resolveTableLikeColumns,
} from './shared/tableLikeData';
import type {
  TableColumnConfigItem,
  TableFilterFieldConfig,
} from '@/app/ops-analysis/types/dashBoard';
import { useInteractionSurface } from '@/app/ops-analysis/context/interactionSurface';
import { InteractionActionCell, useWidgetDataLink } from '@/app/ops-analysis/components/interactionTitleIcon';
import {
  interactionActionColumnTitle,
  interactionActionLinkText,
  isFirstActionColumn,
  readWidgetInteraction,
  tableRowLinkPoint,
  withInteractionActionColumn,
} from '@/app/ops-analysis/utils/interactionLink';
import { resolveTableCellPresentation } from '@/app/ops-analysis/utils/tableCellStyle';
import {
  formatVisibleChartValue,
  hasValueFormatConfigured,
} from '@/app/ops-analysis/utils/chartValueFormat';
import { useTableServerQuery } from '@/app/ops-analysis/utils/useTableServerQuery';
import {
  applyTableRowFilters,
  buildTableQueryList,
} from '@/app/ops-analysis/utils/tableQueryList';
import {
  opsTableCellTextStyle,
  resolveOpsTableColumnWidth,
} from '@/app/ops-analysis/utils/opsTableColumn';

const { RangePicker } = DatePicker;
const TOOLTIP_MAX_WIDTH = 480;
const TOOLTIP_STYLES = {
  root: { maxWidth: TOOLTIP_MAX_WIDTH },
  body: { whiteSpace: 'pre-line' as const, maxWidth: TOOLTIP_MAX_WIDTH },
};

interface ComTableProps extends WidgetTableProps {
  paginationResetKey?: string;
}

const ComTable: React.FC<ComTableProps> = ({
  rawData,
  loading = false,
  onReady,
  config,
  dataSource,
  screenRenderContext,
  onQueryChange,
  paginationResetKey = '',
}) => {
  const { t } = useTranslation();
  const surface = useInteractionSurface();
  const { openPoint } = useWidgetDataLink(config);
  const dataLink = readWidgetInteraction(config);
  const dataLinkName = dataLink?.kind === 'data' ? dataLink.name : '';
  const [filters, setFilters] = useState<Record<string, any>>({});
  const [keywordDrafts, setKeywordDrafts] = useState<Record<string, string>>(
    {},
  );
  const [activeKeywordFieldKey, setActiveKeywordFieldKey] =
    useState<string>('');
  const additionalQuery = useMemo(() => {
    const queryList = buildTableQueryList(filters);
    return queryList.length > 0 ? { query_list: queryList } : undefined;
  }, [filters]);
  const query = useTableServerQuery<WidgetTableRow>({
    rawData,
    sourceParams: dataSource?.params,
    savedParams: config?.dataSourceParams,
    onQueryChange,
    additionalQuery,
    paginationResetKey,
  });
  const { rows: tableData, resetToFirstPage } = query;
  const displayedTableData = useMemo(
    () => applyTableRowFilters(tableData, filters),
    [filters, tableData],
  );

  const filterFields = useMemo<TableFilterFieldConfig[]>(() => {
    return config?.tableConfig?.filterFields || [];
  }, [config?.tableConfig?.filterFields]);

  const searchableFilterFields = useMemo<TableFilterFieldConfig[]>(() => {
    return filterFields.filter(
      (field) =>
        (field.inputType === 'keyword' || field.inputType === 'time_range') &&
        !!field.key,
    );
  }, [filterFields]);

  useEffect(() => {
    if (searchableFilterFields.length === 0) {
      if (activeKeywordFieldKey) {
        setActiveKeywordFieldKey('');
      }
      return;
    }

    const exists = searchableFilterFields.some(
      (field) => field.key === activeKeywordFieldKey,
    );
    if (!exists) {
      setActiveKeywordFieldKey(searchableFilterFields[0].key);
    }
  }, [searchableFilterFields, activeKeywordFieldKey]);

  const columnConfigs = useMemo((): TableColumnConfigItem[] => {
    const visible = resolveTableLikeColumns({
      configuredColumns: config?.tableConfig?.columns,
      schemaFields: dataSource?.field_schema,
      rows: tableData,
    }).filter((col) => col.visible);
    return withInteractionActionColumn(visible, dataLink, surface, {
      key: '__interaction',
      title: interactionActionColumnTitle(t),
      columnType: 'actions',
      visible: true,
      order: visible.length,
    });
  }, [config?.tableConfig?.columns, dataLink, dataSource?.field_schema, rawData, surface, t, tableData]);

  const antColumns = useMemo((): ColumnsType<WidgetTableRow> => {
    return columnConfigs.map((col, columnIndex) => {
      const columnWidth = resolveOpsTableColumnWidth(col.width);
      const column: any = {
        title: col.title,
        dataIndex: col.key,
        key: col.key,
        ...(columnWidth !== undefined ? { width: columnWidth } : {}),
        ellipsis: { showTitle: false },
        render: (text: any, record: WidgetTableRow) => {
          if (col.columnType === 'actions') {
            return (
              <InteractionActionCell
                link={dataLink}
                surface={surface}
                isFirst={isFirstActionColumn(columnConfigs, columnIndex)}
                label={interactionActionLinkText(dataLinkName, t)}
                onOpen={() => openPoint(tableRowLinkPoint(record))}
              />
            );
          }

          const presentation = resolveTableCellPresentation(text, col);
          const formattedPresentation =
            presentation.mode === 'text' &&
            col.key === 'value' &&
            hasValueFormatConfigured(config)
              ? {
                ...presentation,
                displayText: formatVisibleChartValue(text, config),
              }
              : presentation;
          if (formattedPresentation.mode === 'colorBackground') {
            return (
              <Tooltip
                placement="topLeft"
                title={formattedPresentation.tooltipText}
                styles={TOOLTIP_STYLES}
              >
                <div
                  role="img"
                  aria-label={formattedPresentation.tooltipText}
                  style={{
                    width: 16,
                    height: 16,
                    borderRadius: 3,
                    background: formattedPresentation.color,
                  }}
                >
                  <span className="sr-only">{formattedPresentation.tooltipText}</span>
                </div>
              </Tooltip>
            );
          }

          return (
            <Tooltip
              placement="topLeft"
              title={formattedPresentation.displayText}
              styles={TOOLTIP_STYLES}
            >
              <div style={opsTableCellTextStyle(formattedPresentation.color)}>
                {formattedPresentation.displayText}
              </div>
            </Tooltip>
          );
        },
      };

      return column;
    });
  }, [columnConfigs, config, dataLink, dataLinkName, openPoint, surface, t]);

  useEffect(() => {
    if (!loading) {
      const hasData = tableData && tableData.length > 0;
      onReady?.(hasData);
    }
  }, [tableData, loading, onReady]);

  const handleKeywordFilterCommit = useCallback(
    (key: string, value: string) => {
      const nextValue = value.trim();
      setFilters((prev) => {
        const nextFilters = { ...prev };
        searchableFilterFields.forEach((field) => {
          if (field.key !== key) {
            delete nextFilters[field.key];
          }
        });

        if (nextValue) {
          nextFilters[key] = nextValue;
        } else {
          delete nextFilters[key];
        }

        if (JSON.stringify(nextFilters) === JSON.stringify(prev)) {
          return prev;
        }

        resetToFirstPage();
        return nextFilters;
      });
    },
    [resetToFirstPage, searchableFilterFields],
  );

  const handleKeywordFieldSwitch = useCallback(
    (nextKey: string) => {
      setActiveKeywordFieldKey(nextKey);
      setFilters((prev) => {
        const nextFilters = { ...prev };
        searchableFilterFields.forEach((field) => {
          if (field.key !== nextKey) {
            delete nextFilters[field.key];
          }
        });

        if (JSON.stringify(nextFilters) === JSON.stringify(prev)) {
          return prev;
        }

        resetToFirstPage();
        return nextFilters;
      });
    },
    [resetToFirstPage, searchableFilterFields],
  );

  const activeSearchField = useMemo(() => {
    return searchableFilterFields.find(
      (field) => field.key === activeKeywordFieldKey,
    );
  }, [searchableFilterFields, activeKeywordFieldKey]);

  const renderFilters = () => {
    if (!filterFields || filterFields.length === 0) {
      return null;
    }

    return (
      <div
        className="mb-3 flex flex-wrap gap-2"
      >
        {searchableFilterFields.length > 0 && (
          <div className="flex items-center">
            <Input.Group compact>
              <Select
                value={activeKeywordFieldKey}
                placeholder={t('common.selectTip')}
                onChange={handleKeywordFieldSwitch}
                style={{ width: 130 }}
                options={searchableFilterFields.map((field) => ({
                  label: field.label || field.key,
                  value: field.key,
                }))}
              />
              {activeSearchField?.inputType === 'time_range' ? (
                <RangePicker
                  placeholder={[t('common.startTime'), t('common.endTime')]}
                  value={
                    activeKeywordFieldKey
                      ? filters[activeKeywordFieldKey]
                      : undefined
                  }
                  onChange={(dates) => {
                    if (!activeKeywordFieldKey) {
                      return;
                    }
                    setFilters((prev) => ({
                      ...prev,
                      [activeKeywordFieldKey]: dates,
                    }));
                    resetToFirstPage();
                  }}
                  showTime
                />
              ) : (
                <Input
                  placeholder={t('dashboard.searchPlaceholder')}
                  suffix={
                    <SearchOutlined
                      className="cursor-pointer"
                      style={{
                        color: 'var(--ops-screen-table-muted, var(--color-text-3))',
                      }}
                      onClick={() => {
                        if (!activeKeywordFieldKey) {
                          return;
                        }
                        handleKeywordFilterCommit(
                          activeKeywordFieldKey,
                          keywordDrafts[activeKeywordFieldKey]
                            ?? filters[activeKeywordFieldKey]
                            ?? '',
                        );
                      }}
                    />
                  }
                  value={
                    activeKeywordFieldKey
                      ? (keywordDrafts[activeKeywordFieldKey] ??
                        filters[activeKeywordFieldKey] ??
                        '')
                      : ''
                  }
                  onPressEnter={(e) => {
                    if (!activeKeywordFieldKey) {
                      return;
                    }
                    handleKeywordFilterCommit(
                      activeKeywordFieldKey,
                      (e.target as HTMLInputElement).value,
                    );
                  }}
                  onChange={(e) => {
                    if (!activeKeywordFieldKey) {
                      return;
                    }
                    const nextValue = e.target.value;
                    setKeywordDrafts((prev) => ({
                      ...prev,
                      [activeKeywordFieldKey]: nextValue,
                    }));

                    if (!nextValue) {
                      handleKeywordFilterCommit(activeKeywordFieldKey, '');
                    }
                  }}
                  onBlur={(e) => {
                    if (!activeKeywordFieldKey) {
                      return;
                    }
                    handleKeywordFilterCommit(
                      activeKeywordFieldKey,
                      e.target.value,
                    );
                  }}
                  style={{ width: 220 }}
                  allowClear
                />
              )}
            </Input.Group>
          </div>
        )}

      </div>
    );
  };

  return (
    <WidgetTableFrame
      config={config}
      screenRenderContext={screenRenderContext}
      query={query}
      rows={displayedTableData}
      columns={antColumns}
      loading={loading}
      rowKey={(row) => {
        if (row.id != null && row.id !== '') return String(row.id);
        if (row.key != null && row.key !== '') return String(row.key);
        try {
          return JSON.stringify(row);
        } catch {
          return 'row';
        }
      }}
    >
      {renderFilters()}
    </WidgetTableFrame>
  );
};

export default ComTable;
