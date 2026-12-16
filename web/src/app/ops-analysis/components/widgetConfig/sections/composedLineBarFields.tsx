import React, { useEffect, useState } from 'react';
import { Form, Input, Segmented, Tag } from 'antd';
import { SwapOutlined } from '@ant-design/icons';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import type { NamePath } from 'antd/es/form/interface';
import DataSourceParamsConfig from '@/app/ops-analysis/components/paramsConfig';
import { ValueFormatConfigSection } from '@/app/ops-analysis/components/ops-analysis-config-sections';
import { FilterBindingPanel } from '@/app/ops-analysis/components/unifiedFilter';
import { datasourceSourceHandle } from '@/app/ops-analysis/utils/filterSourceIdentity';
import type {
  FilterBindings,
  FilterValue,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';
import type { DatasourceItem, ResponseFieldDefinition } from '@/app/ops-analysis/types/dataSource';
import { buildRoleFieldOptions } from '@/app/ops-analysis/components/widgetConfig/utils/chartFieldOptions';
import { buildLineBarValueFieldOptions } from '@/app/ops-analysis/utils/lineBarFieldMapping';
import { computePreviewDefinitions } from '@/app/ops-analysis/components/widgetConfig/utils/widgetConfigFormState';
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
}> = ({
  t,
  slot,
  dataSources,
  filterDefinitions,
  globalFilterValues,
  ensureDataSource,
  onPickDataSource,
}) => {
  const form = Form.useFormInstance();
  const sources = Form.useWatch('sources', form) as Array<{
    chartType?: string;
    dataSource?: string | number;
    dimensionField?: string;
    valueFields?: string[];
    valueField?: string;
    seriesField?: string;
    filterBindings?: FilterBindings;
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
  const dataSource = id == null
    ? undefined
    : dataSources.find((item) => item.id === id);
  const schema = id == null ? [] : (schemas[id] || dataSource?.field_schema || []);
  const fieldOptions = buildRoleFieldOptions(schema);
  const valueOptions = buildLineBarValueFieldOptions(schema, fieldOptions);
  const definitions = computePreviewDefinitions(filterDefinitions, dataSource);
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
                selectedDataSource={dataSource}
                includeFilterTypes={['params', 'fixed']}
                fieldPrefix={[...prefix, 'params']}
                globalFilters={filterDefinitions}
                filterBindings={bindings}
                globalFilterValues={globalFilterValues}
              />
            ) : null}
            {definitions.length > 0 && dataSource?.params ? (
              <FilterBindingPanel
                definitions={definitions}
                dataSourceParams={dataSource.params}
                filterBindings={bindings}
                sourceHandle={datasourceSourceHandle(dataSource)}
                onChange={(next) => form.setFieldValue([...prefix, 'filterBindings'], next)}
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
