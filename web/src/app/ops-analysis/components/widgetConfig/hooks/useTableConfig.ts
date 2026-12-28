import { useState, useCallback } from 'react';
import { message } from 'antd';
import type { FormInstance } from 'antd';
import type {
  TableFilterFieldConfig,
  TableColumnConfigItem,
  FilterBindings,
  UnifiedFilterDefinition,
  FilterValue,
} from '@/app/ops-analysis/types/dashBoard';
import type { DatasourceItem, ParamItem } from '@/app/ops-analysis/types/dataSource';
import { resolveWidgetRequest } from '@/app/ops-analysis/utils/widgetDataTransform';
import { requiredParamsMessage } from '@/app/ops-analysis/utils/requiredParams';
import {
  DisplayColumnRow,
  buildDisplayColumnsFromSchema,
  extractFirstRecordFromSourceData,
  mergeDetectedFieldsWithSchema,
  createDefaultDisplayColumn as createDefaultColumn,
} from '../utils/columnProbing';

export type FilterFieldRow = TableFilterFieldConfig & { id: string };

interface UseTableConfigProps {
  form: FormInstance;
  chartType: string;
  selectedDataSource: DatasourceItem | undefined;
  availableFields: import('@/app/ops-analysis/types/dataSource').ResponseFieldDefinition[];
  getSourceDataByApiId: (
    id: number,
    params: Record<string, any>,
  ) => Promise<any>;
  processFormParamsForSubmit: (
    formParams: Record<string, any>,
    sourceParams: ParamItem[],
  ) => ParamItem[];
  unifiedFilterValues?: Record<string, FilterValue>;
  filterBindings?: FilterBindings;
  filterDefinitions?: UnifiedFilterDefinition[];
  builtinNamespaceId?: number;
  t: (key: string) => string;
  markConfigEdit?: MarkConfigEdit;
}

export interface FilterFieldOption {
  label: string;
  value: string;
}

export interface TableSettingsSectionActions {
  onAddFilterField: (index: number) => void;
  onDeleteFilterField: (id: string) => void;
  onFilterFieldChange: (
    id: string,
    fieldName: keyof TableFilterFieldConfig,
    value: string,
    options: FilterFieldOption[],
  ) => void;
  onAddDisplayColumn: (index: number) => void;
  onDeleteDisplayColumn: (id: string) => void;
  onDisplayColumnChange: (
    id: string,
    fieldName: keyof TableColumnConfigItem,
    value: TableColumnConfigItem[keyof TableColumnConfigItem],
  ) => void;
  onDisplayColumnStyleChange: (
    id: string,
    style: Pick<
      TableColumnConfigItem,
      'cellType' | 'valueMappings' | 'cellThresholdColors'
    >,
  ) => void;
  onDisplayColumnKeyBlur: (id: string) => void;
  onDisplayColumnDragEnd: (targetTableData: DisplayColumnRow[]) => void;
  onReProbeColumns: () => void;
  onAddNewFilterField: () => void;
  onAddNewDisplayColumn: (columnType: 'data') => void;
}

type MarkConfigEdit = <Args extends unknown[]>(
  handler: (...args: Args) => void,
) => (...args: Args) => void;

function orderedColumns(rows: DisplayColumnRow[]) {
  return rows.map((column, order) => ({ ...column, order }));
}

export function useTableConfig({
  form,
  chartType,
  selectedDataSource,
  availableFields,
  getSourceDataByApiId,
  processFormParamsForSubmit,
  unifiedFilterValues,
  filterBindings,
  filterDefinitions,
  builtinNamespaceId,
  t,
  markConfigEdit = (handler) => handler,
}: UseTableConfigProps) {
  const isTableLikeChartType =
    chartType === 'table' || chartType === 'eventTable';
  const [filterFields, setFilterFields] = useState<FilterFieldRow[]>([]);
  const [displayColumns, setDisplayColumns] = useState<DisplayColumnRow[]>([]);
  const [detectedDisplayColumns, setDetectedDisplayColumns] = useState<
    DisplayColumnRow[]
  >([]);
  const [isProbingColumns, setIsProbingColumns] = useState(false);
  const [paramsChangedAfterProbe, setParamsChangedAfterProbe] = useState(false);
  const [displayColumnsError, setDisplayColumnsError] = useState('');

  const createDefaultFilterField = (): FilterFieldRow => ({
    id: `filter_${Date.now()}`,
    key: '',
    label: '',
    inputType: 'keyword',
  });

  const getDisplayColumnTitle = (key: string) => {
    const normalizedKey = key.trim();
    if (!normalizedKey) return '';
    const field =
      availableFields.find((item) => item.key === normalizedKey) ||
      detectedDisplayColumns.find((column) => column.key === normalizedKey);
    return (field?.title || '').trim() || normalizedKey;
  };

  const buildProbeParams = useCallback(
    (
      targetDataSource: DatasourceItem,
      formParams: Record<string, any>,
      chartTypeOverride?: string,
      bindings = filterBindings,
    ): Record<string, unknown> | null => {
      const { params: payload, missing } = resolveWidgetRequest({
        config: { dataSourceParams: processFormParamsForSubmit(formParams, targetDataSource.params || []) },
        dataSource: targetDataSource,
        unifiedFilterValues,
        filterBindings: bindings,
        filterDefinitions,
        chartType: chartTypeOverride || chartType,
        t,
      });
      if (missing.length) {
        message.warning(requiredParamsMessage(missing, t, filterDefinitions, bindings));
      }
      if (!payload) return null;

      if (
        builtinNamespaceId !== undefined &&
        Array.isArray(targetDataSource.namespaces) &&
        targetDataSource.namespaces.length > 0
      ) {
        payload.namespace_id = builtinNamespaceId;
      }

      return payload;
    },
    [
      chartType,
      processFormParamsForSubmit,
      unifiedFilterValues,
      filterBindings,
      filterDefinitions,
      builtinNamespaceId,
      t,
    ],
  );

  const probeDefaultDisplayColumns = useCallback(
    async (
      targetDataSource: DatasourceItem,
      formParams: Record<string, any>,
      chartTypeOverride?: string,
      bindings?: FilterBindings,
    ): Promise<DisplayColumnRow[] | null> => {
      try {
        const payload = buildProbeParams(targetDataSource, formParams, chartTypeOverride, bindings);
        if (!payload) return null;
        const { data: sourceData } = await getSourceDataByApiId(targetDataSource.id, payload);
        const firstRecord = extractFirstRecordFromSourceData(sourceData);
        if (!firstRecord || Object.keys(firstRecord).length === 0) {
          return [];
        }

        const detectedKeys = Object.keys(firstRecord);

        return mergeDetectedFieldsWithSchema(
          detectedKeys,
          targetDataSource?.field_schema || [],
        );
      } catch (error) {
        console.error('Failed to probe default display columns:', error);
        return [];
      }
    },
    [buildProbeParams, getSourceDataByApiId],
  );

  const handleReProbeColumns = useCallback(async () => {
    if (!selectedDataSource || !isTableLikeChartType) return;

    try {
      setIsProbingColumns(true);
      const currentParams = (form.getFieldValue('params') || {}) as Record<string, any>;
      const probedColumns = await probeDefaultDisplayColumns(
        selectedDataSource,
        currentParams,
        chartType,
      );
      if (!probedColumns) return;

      if (probedColumns.length > 0) {
        setDetectedDisplayColumns(probedColumns);
        // 关键:把探测结果写入 displayColumns(实际渲染数组)
        // 同时保留用户自定义列(isDefault !== true 的列),与 tooltip 文案一致
        setDisplayColumns((prev) => {
          const customCols = prev.filter((c) => !c.isDefault);
          const customKeys = new Set(customCols.map((c) => c.key).filter(Boolean));
          const newDefaults = probedColumns.filter((c) => !customKeys.has(c.key));
          return [...customCols, ...newDefaults];
        });
        setParamsChangedAfterProbe(false);
        message.success(t('dashboard.reProbeSuccess'));
        return;
      }

      message.warning(t('dashboard.reProbeNoFields'));
    } finally {
      setIsProbingColumns(false);
    }
  }, [
    chartType,
    selectedDataSource,
    isTableLikeChartType,
    form,
    probeDefaultDisplayColumns,
    t,
  ]);

  const handleChartTypeChange = useCallback(
    async (newChartType: string) => {
      if (
        (newChartType === 'table' || newChartType === 'eventTable') &&
        selectedDataSource
      ) {
        const currentParams = (form.getFieldValue('params') || {}) as Record<string, any>;
        const schemaColumns = buildDisplayColumnsFromSchema(availableFields);

        if (schemaColumns.length > 0) {
          setDetectedDisplayColumns(schemaColumns);
          return;
        }

        const probedColumns = await probeDefaultDisplayColumns(
          selectedDataSource,
          currentParams,
          newChartType,
        );
        setDetectedDisplayColumns(probedColumns ?? []);
      }
    },
    [selectedDataSource, form, probeDefaultDisplayColumns, availableFields],
  );

  const resetTableConfig = useCallback(() => {
    setFilterFields([]);
    setDisplayColumns([]);
    setDetectedDisplayColumns([]);
    setIsProbingColumns(false);
    setParamsChangedAfterProbe(false);
    setDisplayColumnsError('');
  }, []);

  const updateColumn = (
    id: string,
    edit: (column: DisplayColumnRow) => DisplayColumnRow,
  ) => {
    setDisplayColumns((rows) => rows.map((row) => row.id === id ? edit(row) : row));
  };

  const sectionActions: TableSettingsSectionActions = {
    onAddFilterField: markConfigEdit((index) => {
      const newField = createDefaultFilterField();
      const newFields = [...filterFields];
      newFields.splice(index + 1, 0, newField);
      setFilterFields(newFields);
    }),
    onDeleteFilterField: markConfigEdit((id) => {
      setFilterFields((prev) => prev.filter((f) => f.id !== id));
    }),
    onFilterFieldChange: markConfigEdit((id, fieldName, value, filterFieldOptions) => {
      setFilterFields((prev) =>
        prev.map((f) => {
          if (f.id !== id) return f;
          if (fieldName === 'key') {
            const selectedField = filterFieldOptions.find(
              (option) => option.value === value,
            );
            return {
              ...f,
              key: value,
              label: selectedField?.label || value,
            };
          }
          return { ...f, [fieldName]: value };
        }),
      );
    }),
    onAddDisplayColumn: markConfigEdit((index) => {
      const newColumn = createDefaultColumn(displayColumns.length);
      setDisplayColumns((prev) => {
        const nextColumns = [...prev];
        nextColumns.splice(index + 1, 0, newColumn);
        return orderedColumns(nextColumns);
      });
    }),
    onDeleteDisplayColumn: markConfigEdit((id) => {
      setDisplayColumns((prev) => {
        const nextColumns = prev.filter((col) => col.id !== id);
        return orderedColumns(nextColumns);
      });
    }),
    onDisplayColumnChange: markConfigEdit((id, fieldName, value) => {
      updateColumn(id, (col) => {
        if (fieldName === 'key' && typeof value === 'string') {
          const nextKey = value;
          const currentTitle = (col.title || '').trim();
          const currentKey = (col.key || '').trim();
          const shouldSyncTitle = !currentTitle || currentTitle === currentKey;
          const keyChanged = nextKey.trim() !== currentKey;
          const next: DisplayColumnRow = {
            ...col,
            key: nextKey,
            title: shouldSyncTitle
              ? getDisplayColumnTitle(nextKey)
              : col.title,
          };

          if (keyChanged) {
            delete next.cellType;
            delete next.valueMappings;
            delete next.cellThresholdColors;
          }

          return next;
        }
        if (value === undefined) {
          const next = { ...col };
          delete next[fieldName];
          return next;
        }
        return { ...col, [fieldName]: value };
      });
    }),
    onDisplayColumnStyleChange: markConfigEdit((id, style) => {
      updateColumn(id, (col) => {
        const next: DisplayColumnRow = { ...col };
        delete next.cellType;
        delete next.valueMappings;
        delete next.cellThresholdColors;
        if (style.cellType) {
          next.cellType = style.cellType;
        }
        if (style.valueMappings?.length) {
          next.valueMappings = style.valueMappings;
        }
        if (style.cellThresholdColors?.length) {
          next.cellThresholdColors = style.cellThresholdColors;
        }
        return next;
      });
    }),
    onDisplayColumnKeyBlur: markConfigEdit((id) => {
      updateColumn(id, (col) => {
        const keyValue = (col.key || '').trim();
        const titleValue = (col.title || '').trim();
        if (!keyValue || titleValue) return col;
        return { ...col, title: getDisplayColumnTitle(keyValue) };
      });
    }),
    onDisplayColumnDragEnd: markConfigEdit((targetTableData) => {
      setDisplayColumns(orderedColumns(targetTableData || []));
    }),
    onReProbeColumns: markConfigEdit(handleReProbeColumns),
    onAddNewFilterField: markConfigEdit(() =>
      setFilterFields([...filterFields, createDefaultFilterField()])
    ),
    onAddNewDisplayColumn: markConfigEdit(() =>
      setDisplayColumns([...displayColumns, createDefaultColumn(displayColumns.length)])
    ),
  };

  return {
    sectionActions,
    filterFields,
    setFilterFields,
    displayColumns,
    setDisplayColumns,
    detectedDisplayColumns,
    setDetectedDisplayColumns,
    isProbingColumns,
    paramsChangedAfterProbe,
    setParamsChangedAfterProbe,
    displayColumnsError,
    setDisplayColumnsError,
    handleChartTypeChange,
    probeDefaultDisplayColumns,
    resetTableConfig,
  };
}
