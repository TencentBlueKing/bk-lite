import React, { useCallback, useEffect, useState } from 'react';
import { Form, Switch } from 'antd';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import { ValueFormatConfigSection } from '@/app/ops-analysis/components/ops-analysis-config-sections';
import {
  normalizeLineBarFieldList,
  trimLineBarField,
} from '@/app/ops-analysis/utils/lineBarFieldMapping';
import { ConfigSectionTitle } from '../configTitles';
import { BarSideDisplayRow } from './chartDisplayFields';
import { ChartRoleFieldsSection, type ChartRoleField } from './chartRoleFieldsSection';
import { ChartRoleLabel } from './chartRoleLabel';
import { FieldControl, OptionalGroup } from '@/app/ops-analysis/components/ops-analysis-config-sections/optional-config-group';

export const numericSettingsLabelKey = (
  chartType: string | undefined,
  rightAxis: boolean,
) => (
  (chartType === 'line' || chartType === 'bar') && rightAxis
    ? 'dashboard.leftAxisNumericSettings'
    : 'dashboard.numericSettings'
);

const overlayValueNames = {
  conversionFactor: 'overlayConversionFactor',
  decimalPlaces: 'overlayDecimalPlaces',
  unitId: 'overlayUnitId',
  unit: 'overlayUnit',
} as const;

interface LineBarOverlayFieldsProps {
  t: (key: string) => string;
  chartType: 'line' | 'bar';
  selectedDataSource?: DatasourceItem;
  options: Array<{ label: React.ReactNode; value: string }>;
  /** 系列候选。缺省时与数值候选相同。 */
  fieldOptions?: Array<{ label: React.ReactNode; value: string }>;
  loadingFields?: boolean;
  /** 关闭再打开或换一条配置时变化。用来回到默认收起，不按已选字段自动展开。 */
  resetToken?: string;
}

const overlayFieldLabel = (
  field: string,
  options: ReadonlyArray<{ label: React.ReactNode; value: string }>,
) => {
  const option = options.find((item) => item.value === field);
  const label = typeof option?.label === 'string' ? option.label.trim() : '';
  const prefix = `${field} (`;
  if (label.startsWith(prefix) && label.endsWith(')')) {
    const display = label.slice(prefix.length, -1).trim();
    if (display) return display;
  }
  return label || field;
};

const overlayFieldSummary = (
  fields: readonly string[],
  seriesField: string,
  options: ReadonlyArray<{ label: React.ReactNode; value: string }>,
) => [...fields, ...(seriesField ? [seriesField] : [])]
  .map((field) => overlayFieldLabel(field, options))
  .join(' · ');

const overlayRoles = (t: (key: string) => string): ChartRoleField[] => [
  {
    name: 'overlayFields',
    label: t('dashboard.lineBarValueFields'),
    tip: t('dashboard.lineBarValueFieldsTip'),
    multiple: true,
    optionScope: 'values',
  },
  {
    name: 'overlaySeriesField',
    label: t('dashboard.lineBarSeriesField'),
    tip: t('dashboard.lineBarSeriesFieldTip'),
    optionScope: 'series',
  },
];

export const LineBarOverlayFields: React.FC<LineBarOverlayFieldsProps> = ({
  t,
  chartType,
  selectedDataSource,
  options,
  fieldOptions,
  loadingFields = false,
  resetToken,
}) => {
  const form = Form.useFormInstance();
  const [open, setOpen] = useState(false);
  const revealError = useCallback(() => {
    setOpen(true);
  }, []);
  const dimensionValue = Form.useWatch('dimensionField', form);
  const watchedOverlay = Form.useWatch('overlayFields', form);
  const watchedOverlaySeries = Form.useWatch('overlaySeriesField', form);
  const rightAxis = Form.useWatch('overlayRightAxis', form) === true;
  const dimension = trimLineBarField(
    typeof dimensionValue === 'string' ? dimensionValue : undefined,
  );
  const overlayFields = normalizeLineBarFieldList(
    Array.isArray(watchedOverlay) ? watchedOverlay : [],
  );
  const overlaySeries = trimLineBarField(
    typeof watchedOverlaySeries === 'string' ? watchedOverlaySeries : undefined,
  );
  const selectedKey = `${overlayFields.join('\0')}\0${overlaySeries}`;
  const seriesOptions = fieldOptions ?? options;
  const valueOptions = options.filter((option) => option.value !== dimension);
  const overlayConflict = overlayFields.length >= 2 && Boolean(overlaySeries);
  const title = chartType === 'line'
    ? t('dashboard.overlayBarTitle')
    : t('dashboard.overlayLineTitle');
  const showSettings = overlayFields.length > 0 && !overlayConflict;
  const showBarSide = chartType === 'line' && showSettings;
  const reveal = {
    open,
    onInvalid: revealError,
  };

  useEffect(() => {
    setOpen(false);
  }, [resetToken]);

  useEffect(() => {
    const current = normalizeLineBarFieldList(
      Array.isArray(form.getFieldValue('overlayFields'))
        ? form.getFieldValue('overlayFields')
        : [],
    );
    const allowed = new Set(options.map((option) => String(option.value)));
    const next = current.filter((field) => (
      field !== dimension && (options.length === 0 || allowed.has(field))
    ));
    if (next.length !== current.length) {
      form.setFieldValue('overlayFields', next);
    }
    const series = trimLineBarField(form.getFieldValue('overlaySeriesField'));
    if (series && (series === dimension || next.includes(series))) {
      form.setFieldValue('overlaySeriesField', undefined);
    }
  }, [dimension, form, options, selectedKey]);

  return (
    <div className="mb-6 mt-4">
      <OptionalGroup
        title={title}
        summary={overlayFieldSummary(overlayFields, overlaySeries, seriesOptions)}
        open={open}
        testId="line-bar-overlay"
        onToggle={() => setOpen((current) => !current)}
      >
        <ChartRoleFieldsSection
          t={t}
          selectedDataSource={selectedDataSource}
          options={seriesOptions}
          valueOptions={valueOptions}
          roles={overlayRoles(t)}
          loadingFields={loadingFields}
          showHeading={false}
          reveal={reveal}
        />
        {showSettings ? (
          <Form.Item
            label={(
              <ChartRoleLabel
                text={t('dashboard.overlayRightAxis')}
                tip={t('dashboard.overlayRightAxisTip')}
              />
            )}
            name="overlayRightAxis"
            valuePropName="checked"
          >
            <FieldControl reveal={{ ...reveal, name: 'overlayRightAxis' }}>
              <Switch />
            </FieldControl>
          </Form.Item>
        ) : null}
        {showSettings && rightAxis ? (
          <div className="mb-4">
            <ConfigSectionTitle>
              {t('dashboard.rightAxisNumericSettings')}
            </ConfigSectionTitle>
            <ValueFormatConfigSection
              t={t}
              names={overlayValueNames}
              revealClosed={reveal}
            />
          </div>
        ) : null}
        {showBarSide ? (
          <div className={rightAxis
            ? 'mt-4 border-t border-(--color-border-2) pt-4'
            : 'mt-4'}
          >
            <BarSideDisplayRow t={t} countTip reveal={reveal} />
          </div>
        ) : null}
      </OptionalGroup>
    </div>
  );
};
