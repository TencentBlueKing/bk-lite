import React, { useEffect, useState } from 'react';
import { Form, Input, Segmented, Tag, message } from 'antd';
import { SwapOutlined } from '@ant-design/icons';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import type { NamePath } from 'antd/es/form/interface';
import DataSourceParamsConfig from '@/app/ops-analysis/components/paramsConfig';
import { ValueFormatConfigSection } from '@/app/ops-analysis/components/ops-analysis-config-sections';
import { processDataSourceFormParamsForSubmit } from '@/app/ops-analysis/utils/dataSourceFormParams';
import { resolveWidgetRequest } from '@/app/ops-analysis/utils/widgetDataTransform';
import { requiredParamsMessage } from '@/app/ops-analysis/utils/requiredParams';
import type {
  FilterBindings,
  FilterValue,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';
import { applyParamInputOverrides, pendingFilterParams, prefersCatalogOptionDeps } from '@/app/ops-analysis/utils/componentFilterOptions';
import type { DatasourceItem, ParamItem, ResponseFieldDefinition } from '@/app/ops-analysis/types/dataSource';
import { buildRoleFieldOptions } from '@/app/ops-analysis/components/widgetConfig/utils/chartFieldOptions';
import { buildLineBarValueFieldOptions } from '@/app/ops-analysis/utils/lineBarFieldMapping';
import { ChartDisplayFields } from './chartDisplayFields';
import {
  ChartRoleFieldsSection,
  buildChartRoleFields,
} from './chartRoleFieldsSection';

const sourceId = (value: unknown): number | undefined => {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : undefined;
  }
  return undefined;
};

export const ComposedSourceSwitch: React.FC<{
  t: (key: string) => string;
  slot: 0 | 1;
  onChange: (slot: 0 | 1) => void;
}> = ({ t, slot, onChange }) => {
  const form = Form.useFormInstance();
  const watched = Form.useWatch('sources', form) as Array<{
    chartType?: string;
    mergeTitle?: string;
  }> | undefined;
  const sources = watched ?? form.getFieldValue('sources') as typeof watched;
  return (
    <div className="mb-3" data-testid="composed-source-switch">
      {([0, 1] as const).map((index) => (
        <React.Fragment key={index}>
          <Form.Item name={['sources', index, 'mergeTitle']} hidden><Input /></Form.Item>
          <Form.Item name={['sources', index, 'mergeDescription']} hidden><Input /></Form.Item>
          <Form.Item name={['sources', index, 'chartType']} hidden><Input /></Form.Item>
        </React.Fragment>
      ))}
      <Segmented
        block
        value={slot}
        onChange={(value) => onChange(value === 1 ? 1 : 0)}
        options={([0, 1] as const).map((index) => {
          const source = sources?.[index];
          const title = source?.mergeTitle?.trim() || t('dashboard.configPreviewUntitled');
          const bar = source?.chartType === 'bar';
          return {
            value: index,
            label: (
              <span className="inline-flex max-w-full items-center gap-1">
                <EllipsisWithTooltip
                  text={title}
                  className="max-w-[9rem] truncate text-left"
                />
                <Tag className="m-0 shrink-0">
                  {t(bar ? 'dashboard.composedGeometryBar' : 'dashboard.composedGeometryLine')}
                </Tag>
              </span>
            ),
          };
        })}
      />
    </div>
  );
};

export const ComposedLineBarFields: React.FC<{
  t: (key: string) => string;
  slot: 0 | 1;
  dataSources: DatasourceItem[];
  filterDefinitions: UnifiedFilterDefinition[];
  globalFilterValues?: Record<string, FilterValue>;
  ensureDataSource: (id: number) => Promise<DatasourceItem | undefined>;
  onPickDataSource: (slot: 0 | 1) => void;
  onFilterChange?: () => void;
}> = ({
  t,
  slot,
  dataSources,
  filterDefinitions,
  globalFilterValues,
  ensureDataSource,
  onPickDataSource,
  onFilterChange,
}) => {
  const form = Form.useFormInstance();
  const sources = Form.useWatch('sources', { form, preserve: true }) as Array<{
    chartType?: string;
    dataSource?: string | number;
    dimensionField?: string;
    valueFields?: string[];
    valueField?: string;
    seriesField?: string;
    filterBindings?: FilterBindings;
    dataSourceParams?: ParamItem[];
    params?: Record<string, unknown>;
  }> | undefined;
  const [schemas, setSchemas] = useState<Record<number, ResponseFieldDefinition[]>>({});

  const sourceKey = (sources || [])
    .map((source) => sourceId(source?.dataSource) ?? '')
    .join(',');
  const dataSourcesRef = React.useRef(dataSources);
  const ensureRef = React.useRef(ensureDataSource);
  dataSourcesRef.current = dataSources;
  ensureRef.current = ensureDataSource;

  useEffect(() => {
    let cancelled = false;
    sourceKey.split(',').forEach((raw) => {
      if (!raw) return;
      const id = Number(raw);
      const known = dataSourcesRef.current.find((item) => item.id === id);
      if (known?.field_schema?.length) {
        setSchemas((current) => (
          current[id] === known.field_schema ? current : { ...current, [id]: known.field_schema }
        ));
        return;
      }
      void ensureRef.current(id).then((loaded) => {
        if (cancelled || !loaded?.field_schema) return;
        setSchemas((current) => ({ ...current, [id]: loaded.field_schema }));
      });
    });
    return () => {
      cancelled = true;
    };
  }, [sourceKey]);

  const source = sources?.[slot];
  const chartType = source?.chartType === 'bar' ? 'bar' : 'line';
  const prefix: NamePath = ['sources', slot];
  const id = sourceId(source?.dataSource);
  const catalog = id == null
    ? undefined
    : dataSources.find((item) => item.id === id);
  const dataSource = catalog?.params?.length && source?.dataSourceParams
    ? {
      ...catalog,
      params: applyParamInputOverrides(catalog.params, source.dataSourceParams, {
        preferCatalogOptionDeps: prefersCatalogOptionDeps(catalog),
      }),
    }
    : catalog;
  const sibling = sources?.[1 - slot];
  const siblingCatalog = dataSources.find((item) => item.id === sourceId(sibling?.dataSource));
  const siblingFilters = pendingFilterParams(
    applyParamInputOverrides(siblingCatalog?.params ?? [], sibling?.dataSourceParams, {
      preferCatalogOptionDeps: prefersCatalogOptionDeps(siblingCatalog),
    }),
    filterDefinitions,
    sibling?.filterBindings,
  ).map((param) => ({
    ...param,
    value: sibling?.params && Object.hasOwn(sibling.params, param.name)
      ? sibling.params[param.name] as ParamItem['value'] : param.value,
  }));
  const schema = id == null ? [] : (schemas[id] || dataSource?.field_schema || []);
  const fieldOptions = buildRoleFieldOptions(schema);
  const valueOptions = buildLineBarValueFieldOptions(schema, fieldOptions);
  const bindings = source?.filterBindings || {};
  const sourceLabel = dataSource
    ? `${dataSource.name}${dataSource.rest_api ? `（${dataSource.rest_api}）` : ''}`
    : '';

  return (
    <div className="space-y-4">
            <Form.Item name={[...prefix, 'chartType']} hidden>
              <Input />
            </Form.Item>
            <Form.Item
              label={t('dashboard.dataSource')}
              name={[...prefix, 'dataSource']}
              rules={[{ required: true, message: t('common.selectTip') }]}
              getValueProps={() => ({ value: sourceLabel })}
            >
              <Input
                readOnly
                placeholder={t('common.selectTip')}
                suffix={(
                  <SwapOutlined
                    className="cursor-pointer text-(--color-primary)"
                    onClick={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      onPickDataSource(slot);
                    }}
                  />
                )}
                onClick={() => onPickDataSource(slot)}
                className="cursor-pointer"
              />
            </Form.Item>
            {dataSource?.params?.length ? (
              <DataSourceParamsConfig
                key={slot}
                selectedDataSource={dataSource}
                siblingFilters={siblingFilters}
                onFilterBindingsChange={(next) => {
                  form.setFieldValue([...prefix, 'filterBindings'], next);
                  onFilterChange?.();
                }}
                onFilterConfigChange={(updated) => {
                  form.setFieldValue(
                    [...prefix, 'dataSourceParams'],
                    dataSource.params.map((item) => item.name === updated.name ? updated : item),
                  );
                  onFilterChange?.();
                }}
                fieldPrefix={[...prefix, 'params']}
                globalFilters={filterDefinitions}
                filterBindings={bindings}
                globalFilterValues={globalFilterValues}
              />
            ) : null}
            <ChartRoleFieldsSection
              t={t}
              selectedDataSource={dataSource}
              options={fieldOptions}
              valueOptions={valueOptions}
              roles={buildChartRoleFields(chartType, t, false)}
              namePrefix={prefix}
              onRefreshFields={() => {
                if (id == null) return;
                const dataSourceParams = processDataSourceFormParamsForSubmit(
                  form.getFieldValue([...prefix, 'params']) ?? {},
                  dataSource?.params ?? [],
                );
                const { missing } = resolveWidgetRequest({
                  config: { dataSourceParams, filterBindings: bindings },
                  dataSource,
                  filterDefinitions,
                  unifiedFilterValues: globalFilterValues,
                  t,
                });
                if (missing.length) {
                  message.warning(requiredParamsMessage(missing, t, filterDefinitions, bindings));
                  return;
                }
                void ensureDataSource(id).then((loaded) => {
                  if (!loaded?.field_schema) return;
                  setSchemas((current) => ({ ...current, [id]: loaded.field_schema }));
                });
              }}
            />
            <ValueFormatConfigSection t={t} namePrefix={prefix} />
            <ChartDisplayFields t={t} chartType={chartType} namePrefix={prefix} />
    </div>
  );
};
