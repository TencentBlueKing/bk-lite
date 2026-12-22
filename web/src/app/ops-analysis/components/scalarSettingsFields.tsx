import React from 'react';
import { QuestionCircleOutlined } from '@ant-design/icons';
import { Form, Input, InputNumber, Select, Tooltip, TreeSelect, type TreeSelectProps } from 'antd';
import type { TreeNode } from '@/app/ops-analysis/types/topology';
import { ConfigSectionTitle } from '@/app/ops-analysis/components/widgetConfig/configTitles';
import { RefreshFieldsButton } from '@/app/ops-analysis/components/widgetConfig/sections/chartRoleLabel';
import { getUnitCategories } from '@/app/ops-analysis/utils/unitFormat';
import { ThresholdColorConfigSection } from '@/app/ops-analysis/components/thresholdColorConfigSection';
import { ValueMappingsConfigSection } from '@/app/ops-analysis/components/valueMappingsConfigSection';
import {
  ScalarCalcMethodItem,
  ScalarCalcTimeFieldItem,
} from '@/app/ops-analysis/components/widgetConfig/sections/scalarCalcFields';

type ThresholdSettings = Pick<
  React.ComponentProps<typeof ThresholdColorConfigSection>,
  't' | 'thresholdColors' | 'onThresholdChange' | 'onThresholdBlur' | 'onAddThreshold' | 'onRemoveThreshold'
>;

export interface ScalarSettingsProps extends ThresholdSettings {
  sectionTitle?: string;
  selectedDataSource: unknown;
  singleValueTreeData: TreeNode[];
  selectedFields: string[];
  loadingSingleValueData: boolean;
  onFetchSingleValueDataFields: () => void;
  onSingleValueFieldChange: (fields: string[]) => void;
}

const getNodeTitleText = (title: React.ReactNode): string => {
  if (typeof title === 'string' || typeof title === 'number') {
    return String(title);
  }

  if (Array.isArray(title)) {
    return title.map(getNodeTitleText).join('');
  }

  if (React.isValidElement<{ children?: React.ReactNode }>(title)) {
    return getNodeTitleText(title.props.children);
  }

  return '';
};

const buildFieldOptions = (nodes: TreeNode[]): NonNullable<TreeSelectProps['treeData']> => {
  return nodes.map((node) => ({
    title: node.title,
    value: node.key,
    key: node.key,
    selectable: Boolean(node.isLeaf),
    searchText: `${node.key} ${getNodeTitleText(node.title)}`.toLowerCase(),
    children: node.children ? buildFieldOptions(node.children) : undefined,
  }));
};

interface ScalarDataFieldsProps extends ScalarSettingsProps {
  kind: 'single' | 'gauge';
  readonly?: boolean;
  showDescriptionField?: boolean;
}

export function ScalarDataFields({
  t,
  kind,
  sectionTitle,
  selectedDataSource,
  singleValueTreeData,
  selectedFields,
  loadingSingleValueData,
  onFetchSingleValueDataFields,
  onSingleValueFieldChange,
  readonly = false,
  showDescriptionField,
}: ScalarDataFieldsProps) {
  const isGauge = kind === 'gauge';
  const resolvedSectionTitle = sectionTitle !== undefined
    ? sectionTitle
    : t(isGauge ? 'dashboard.gaugeSettings' : 'topology.nodeConfig.dataSettings');
  const canSelectField =
    Boolean(selectedDataSource) && singleValueTreeData.length > 0 && !readonly;
  const fieldSelectorDisabled =
    !selectedDataSource || readonly || loadingSingleValueData;
  const hasNestedFieldOptions = singleValueTreeData.some(
    (node) => node.children?.length,
  );
  const fieldSelectorClassName = canSelectField
    ? 'w-full [&_.ant-select-selector]:cursor-pointer'
    : 'w-full';
  const fieldPopupClassName = hasNestedFieldOptions
    ? ''
    : '[&_.ant-select-tree-switcher]:hidden [&_.ant-select-tree-switcher]:!w-0 [&_.ant-select-tree-indent]:hidden';
  const calcMethod = Form.useWatch('scalarCalcMethod');
  const hideValueField = calcMethod === 'count';
  const requireValueField = !calcMethod;

  const fieldTreeData = buildFieldOptions(singleValueTreeData);
  const fieldPlaceholder = (key: string) => {
    if (!selectedDataSource) return t('topology.nodeConfig.selectDataSourceFirst');
    if (loadingSingleValueData) return t('topology.nodeConfig.fetchingDataFields');
    if (!singleValueTreeData.length) return t('topology.nodeConfig.clickRefreshToGetFields');
    return t(key);
  };
  const treeProps: TreeSelectProps<string> = {
    treeData: fieldTreeData,
    treeDefaultExpandAll: true,
    allowClear: true,
    showSearch: true,
    treeNodeFilterProp: 'searchText',
    disabled: fieldSelectorDisabled,
    className: fieldSelectorClassName,
    classNames: fieldPopupClassName ? { popup: { root: fieldPopupClassName } } : undefined,
    styles: { popup: { root: { maxHeight: 360, overflow: 'auto' } } },
  };

  return (
    <>
      {resolvedSectionTitle ? (
        <div className="flex items-center gap-2 mb-2">
          <span className="text-[13px] font-semibold text-(--color-text-2)">
            {resolvedSectionTitle}
          </span>
        </div>
      ) : null}

      <ConfigSectionTitle
        actions={(
          <RefreshFieldsButton
            label={t('dashboard.refreshFields')}
            loading={loadingSingleValueData}
            disabled={!selectedDataSource || readonly}
            onClick={onFetchSingleValueDataFields}
          />
        )}
      >
        {t('dashboard.dataFields')}
      </ConfigSectionTitle>

      <ScalarCalcMethodItem t={t} disabled={readonly} />

      <Form.Item
        hidden={hideValueField}
        preserve
        label={
          <span>
            {calcMethod ? t('dashboard.calcField') : t('topology.nodeConfig.displayField')}
            <Tooltip
              title={calcMethod ? t('dashboard.calcFieldTip') : t('dashboard.displayFieldTip')}
              styles={{ body: { maxWidth: 360 } }}
            >
              <QuestionCircleOutlined className="ml-1 text-(--color-text-3) cursor-help" />
            </Tooltip>
          </span>
        }
        name="selectedFields"
        getValueProps={(stored) => ({
          value: Array.isArray(stored) ? stored[0] : stored || undefined,
        })}
        normalize={(next) => {
          if (Array.isArray(next)) return next;
          if (next === undefined || next === null || next === '') return [];
          return [String(next)];
        }}
        rules={requireValueField ? [
          {
            required: true,
            validator: (_, value) => {
              if (!value || value.length === 0) {
                return Promise.reject(
                  new Error(t(isGauge
                    ? 'topology.nodeConfig.selectDisplayField'
                    : 'topology.nodeConfig.selectAtLeastOneField')),
                );
              }
              return Promise.resolve();
            },
          },
        ] : []}
      >
        <TreeSelect
          {...treeProps}
          value={selectedFields[0]}
          placeholder={fieldPlaceholder(
            calcMethod ? 'dashboard.calcFieldPlaceholder' : 'topology.nodeConfig.selectDisplayField',
          )}
          onChange={(value) => onSingleValueFieldChange(value ? [value] : [])}
        />
      </Form.Item>

      <ScalarCalcTimeFieldItem
        t={t}
        disabled={fieldSelectorDisabled}
        treeData={fieldTreeData}
        className={fieldSelectorClassName}
        popupClassName={fieldPopupClassName}
        placeholder={fieldPlaceholder('dashboard.calcTimeField')}
      />

      {showDescriptionField ? (
        <Form.Item
          label={
            <span>
              {t('dashboard.descriptionField')}
              <Tooltip title={t('dashboard.descriptionFieldTip')}>
                <QuestionCircleOutlined className="ml-1 text-(--color-text-3) cursor-help" />
              </Tooltip>
            </span>
          }
          name="descriptionField"
        >
          <TreeSelect
            {...treeProps}
            placeholder={fieldPlaceholder('dashboard.selectDescriptionField')}
          />
        </Form.Item>
      ) : null}
    </>
  );
}

export function ScalarCompareMode({
  t,
  readonly,
}: { t: ScalarSettingsProps['t']; readonly?: boolean }) {
  return (
    <Form.Item
      noStyle
      shouldUpdate={(prev, current) => prev.compare !== current.compare}
    >
      {({ getFieldValue }) =>
        getFieldValue('compare') ? (
          <Form.Item
            className="min-w-0"
            label={t('dashboard.compareMode')}
            name="compareMode"
            initialValue="percent"
          >
            <Select
              disabled={readonly}
              className="w-full"
              options={[
                { value: 'percent', label: t('dashboard.compareModePercent') },
                { value: 'value', label: t('dashboard.compareModeValue') },
              ]}
            />
          </Form.Item>
        ) : (
          <div aria-hidden className="col-span-1" />
        )
      }
    </Form.Item>
  );
}

export function ScalarNumberSettings({
  t,
  thresholdColors,
  onThresholdChange,
  onThresholdBlur,
  onAddThreshold,
  onRemoveThreshold,
  readonly,
  children,
}: React.PropsWithChildren<ThresholdSettings & { readonly?: boolean }>) {
  return (
    <>
      <ConfigSectionTitle>{t('dashboard.numericSettings')}</ConfigSectionTitle>

      <div className="grid grid-cols-2 gap-x-4 gap-y-4 [&_.ant-form-item]:!mb-0">
        {children}
        <Form.Item
          className="min-w-0"
          label={t('topology.nodeConfig.conversionFactor')}
          name="conversionFactor"
        >
          <InputNumber
            min={0}
            max={100000}
            step={0.01}
            placeholder={t('common.inputMsg')}
            disabled={readonly}
            className="w-full"
          />
        </Form.Item>

        <Form.Item
          className="min-w-0"
          label={t('topology.nodeConfig.decimalPlaces')}
          name="decimalPlaces"
        >
          <InputNumber
            min={0}
            max={10}
            step={1}
            placeholder={t('common.inputMsg')}
            disabled={readonly}
            className="w-full"
          />
        </Form.Item>

        <Form.Item
          className="min-w-0"
          label={t('topology.nodeConfig.unit')}
          name="unitId"
        >
          <Select
            allowClear
            placeholder={t('common.selectMsg')}
            disabled={readonly}
            className="w-full"
            options={[
              { value: '', label: t('topology.nodeConfig.customSuffix') },
              ...getUnitCategories(t).map((cat) => ({
                label: cat.label,
                options: cat.units.map((u) => ({ value: u.id, label: u.label })),
              })),
            ]}
          />
        </Form.Item>

        <Form.Item
          noStyle
          shouldUpdate={(prev, current) => prev.unitId !== current.unitId}
        >
          {({ getFieldValue }) =>
            !getFieldValue('unitId') ? (
              <Form.Item
                className="min-w-0"
                label={t('topology.nodeConfig.customSuffix')}
                name="unit"
              >
                <Input
                  placeholder={t('common.inputMsg')}
                  disabled={readonly}
                  className="w-full"
                />
              </Form.Item>
            ) : null
          }
        </Form.Item>
      </div>

      <ThresholdColorConfigSection
        t={t}
        thresholdColors={thresholdColors}
        onThresholdChange={onThresholdChange}
        onThresholdBlur={onThresholdBlur}
        onAddThreshold={onAddThreshold}
        onRemoveThreshold={onRemoveThreshold}
        readonly={readonly}
      />

      <Form.Item
        label={t('topology.nodeConfig.valueMappings')}
        name="valueMappings"
      >
        <ValueMappingsConfigSection t={t} readonly={readonly} />
      </Form.Item>
    </>
  );
}
