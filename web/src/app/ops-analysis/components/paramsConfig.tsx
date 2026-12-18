import React, { useState, useEffect, useMemo, useRef } from 'react';
import { useDebouncedOptionsQueryValues } from '@/app/ops-analysis/hooks/useDebouncedOptionsQueryValues';
import { isFreeTextOptionsParam } from '@/app/ops-analysis/utils/optionsQueryTextDebounce';
import TimeSelector from '@/components/time-selector';
import { Form, Input, Select, DatePicker, InputNumber, Switch, Tooltip } from 'antd';
import type { FormInstance } from 'antd';
import { QuestionCircleOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import type {
  FilterBindings,
  FilterValue,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';
import type {
  DatasourceItem,
  InputControlConfig,
  InputOption,
  ParamItem,
} from '@/app/ops-analysis/types/dataSource';
import CompactEmptyState from '@/components/compact-empty-state';
import { FilterTokenInput } from '@/app/ops-analysis/components/filterTokenInput';
import { PromqlQueryInput } from '@/app/ops-analysis/components/promqlQueryInput';
import { ParamInputControl } from '@/app/ops-analysis/components/paramInputControl';
import { normalizeInputConfig } from '@/app/ops-analysis/utils/paramInputConfigUtils';
import { getDataSourceFormParamInitialValue } from '@/app/ops-analysis/utils/dataSourceFormParams';
import { isValidRequiredParamValue } from '@/app/ops-analysis/utils/requiredParams';
import { isBindableDataSourceParamType } from '@/app/ops-analysis/utils/dataSourceParamContract';
import { getUnifiedFilterTimeSelectorDefaultValue } from '@/app/ops-analysis/utils/filterValue';
import { matchFilterDefinitionForParam } from '@/app/ops-analysis/utils/scanUnifiedFilterParams';
import { coerceValueForMultiple, isMultipleSelectInputConfig } from '@/app/ops-analysis/utils/stringParamMultipleMigrate';
import { getFilterDefinitionId } from '@/app/ops-analysis/utils/widgetDataTransform';
import { appendPromqlQuery } from '@/app/ops-analysis/utils/promqlRows';
import { useDataVariableRuntime } from '@/app/ops-analysis/context/dataVariableRuntime';
import {
  isDataVariableRef,
  substituteDataVariableUpstream,
  type ColumnResult,
  type DataVariable,
} from '@/app/ops-analysis/utils/dataVariable';
import { ParamInputConfigEditor } from './paramInputConfigEditor';
import { pendingFilterOptions } from '../utils/componentFilterOptions';
import { reconcileComponentParamValue } from '../utils/componentParamSwitch';
import { optionQueryEditorContext, readComponentOptionsQueryUpstream } from '@/app/ops-analysis/utils/optionsQueryCandidates';
import {
  dynamicQueryParamsOf,
  resolveOptionsQueryParams,
  stableStringify,
  type ResolvedOptionsQuery,
} from '@/app/ops-analysis/utils/optionsQueryParamRefs';
import ConditionFilterControl from '@/app/ops-analysis/components/conditionFilterControl';
import DateRangeSelector from './dateRangeSelector';
import { ConfigSectionTitle } from './widgetConfig/configTitles';
import {
  getTimeSelectorDefaultValue,
  getTimeSelectorKey,
  type TimeValue,
} from './paramsConfigTimeRange';

const isPrometheusQueryParam = (param: ParamItem, sourceType?: string) =>
  param.name === 'query' && sourceType === 'prometheus';

const FormTimeSelector: React.FC<{
  value?: TimeValue | null;
  disabled?: boolean;
  onChange?: (value: TimeValue | null) => void;
}> = ({ value, disabled = false, onChange }) => {
  const handleChange = (range: number[], originValue: number | null) => {
    if (originValue == null) {
      onChange?.(null);
    } else if (originValue === 0 && range.length === 2) {
      const tupleRange: [number, number] = [range[0], range[1]];
      onChange?.(tupleRange);
    } else {
      onChange?.(originValue);
    }
  };

  const defaultValue = getTimeSelectorDefaultValue(value);

  return (
    <div className={disabled ? 'w-full opacity-60' : 'w-full'} inert={disabled}>
      <TimeSelector
        key={getTimeSelectorKey(value)}
        onlyTimeSelect
        clearable={!disabled}
        className="w-full"
        defaultValue={defaultValue}
        onChange={handleChange}
      />
    </div>
  );
};

const NullableBooleanSelect: React.FC<{
  value?: boolean | null;
  disabled?: boolean;
  yesLabel: string;
  noLabel: string;
  onChange?: (value: boolean | null) => void;
}> = ({ value, disabled = false, yesLabel, noLabel, onChange }) => (
  <Select<number>
    value={value == null ? undefined : value ? 1 : 0}
    disabled={disabled}
    allowClear={!disabled}
    placeholder="--"
    className="w-full"
    options={[
      { label: yesLabel, value: 1 },
      { label: noLabel, value: 0 },
    ]}
    onChange={(nextValue) =>
      onChange?.(nextValue == null ? null : nextValue === 1)
    }
  />
);

interface DataSourceParamsConfigProps {
  selectedDataSource?: DatasourceItem;
  readonly?: boolean;
  includeFilterTypes?: string[];
  fieldPrefix?: string | Array<string | number>;
  form?: FormInstance;
  preserveValues?: boolean;
  /** 传入后按组件配置表单解析选项查询引用；缺省则保持原请求。 */
  globalFilters?: UnifiedFilterDefinition[];
  filterBindings?: FilterBindings | null;
  globalFilterValues?: Record<string, FilterValue>;
  onFilterBindingsChange?: (bindings: FilterBindings) => void;
  siblingFilters?: ParamItem[];
  onFilterConfigChange?: (param: ParamItem) => void;
  onEditInputConfig?: (param: ParamItem) => void;
  onParamOptionsResolved?: (param: ParamItem, options: InputOption[]) => void;
  /** 当前用户能否修好选项来源。文案不授予保存权限。 */
  canRepairOptionSource?: boolean;
  /** 用来回显「数据变量 · 名称」。引用本身在参数输入设置里选。 */
  dataVariables?: DataVariable[];
}

const DataVariableEcho: React.FC<{
  value?: unknown;
  variables?: DataVariable[];
}> = ({ value, variables }) => {
  const { t } = useTranslation();
  const id = isDataVariableRef(value) ? value.dataVariableId : '';
  const name = variables?.find((item) => item.id === id)?.name || id;
  return (
    <Input
      disabled
      value={t('dataVariable.referenceLabel', '数据变量 · {name}', { name })}
    />
  );
};

const formParamValue = (
  formParams: Record<string, unknown> | undefined,
  name: string,
  fallback: ParamItem['value'],
) => (
  formParams && Object.prototype.hasOwnProperty.call(formParams, name)
    ? formParams[name]
    : fallback
);

const resolveParamOptionsQuery = ({
  inputConfig,
  enabled,
  formParams,
  sourceParams,
  globalFilters,
  filterBindings,
  globalFilterValues,
  dataVariableColumns,
}: {
  inputConfig?: InputControlConfig;
  enabled: boolean;
  formParams: Record<string, unknown> | undefined;
  sourceParams: ParamItem[];
  globalFilters?: UnifiedFilterDefinition[];
  filterBindings?: FilterBindings | null;
  globalFilterValues?: Record<string, FilterValue>;
  dataVariableColumns?: Record<string, ColumnResult>;
}): { resolution: ResolvedOptionsQuery; signature: string } | undefined => {
  if (!enabled) return undefined;
  const resolution = resolveOptionsQueryParams(
    dynamicQueryParamsOf(inputConfig),
    (ref) => substituteDataVariableUpstream(readComponentOptionsQueryUpstream({
      ref,
      componentParams: sourceParams.map((param) => ({
        name: param.name,
        type: param.type,
        filterType: param.filterType,
        inputConfig: param.inputConfig,
        inputMode: param.inputMode,
        value: formParamValue(formParams, param.name, param.value),
      })),
      definitions: globalFilters ?? [],
      filterBindings,
      readFilterValue: (id) => (
        globalFilterValues && Object.prototype.hasOwnProperty.call(globalFilterValues, id)
          ? globalFilterValues[id]
          : undefined
      ),
    }), dataVariableColumns),
  );
  return {
    resolution,
    signature: stableStringify({
      blocked: resolution.blocked,
      blockReason: resolution.blockReason ?? null,
      params: resolution.params,
    }),
  };
};

const filterValueForForm = (definition: UnifiedFilterDefinition, value?: FilterValue) => {
  if (definition.type !== 'timeRange' || Array.isArray(value)) return value ?? null;
  const { selectValue, rangePickerVaule } = getUnifiedFilterTimeSelectorDefaultValue(value);
  return rangePickerVaule ? rangePickerVaule.map((date) => date.valueOf()) : selectValue;
};

const DataSourceParamsConfig: React.FC<DataSourceParamsConfigProps> = ({
  selectedDataSource,
  readonly = false,
  includeFilterTypes = ['params', 'fixed', 'filter'],
  fieldPrefix = 'params',
  preserveValues = false,
  globalFilters,
  filterBindings,
  globalFilterValues,
  onFilterBindingsChange,
  onFilterConfigChange,
  siblingFilters,
  onEditInputConfig,
  onParamOptionsResolved,
  canRepairOptionSource = false,
  dataVariables,
}) => {
  const { t } = useTranslation();
  const [mounted, setMounted] = useState(false);
  const dataVariableColumns = useDataVariableRuntime()?.columns;
  const form = Form.useFormInstance();
  // useWatch 负责在未注册字段变化时重渲染；当次渲染读 store，避免订阅值晚一拍。
  const prefixPath: Array<string | number> = Array.isArray(fieldPrefix) ? fieldPrefix : [fieldPrefix];
  const watchedParams = Form.useWatch(prefixPath, { form, preserve: true }) as Record<string, unknown> | undefined;
  const storedParams = prefixPath.reduce<unknown>((cursor, key) => (
    cursor && typeof cursor === 'object' ? (cursor as Record<string, unknown>)[String(key)] : undefined
  ), form.getFieldsValue(true)) as Record<string, unknown> | undefined;
  const formParams = storedParams ?? watchedParams;
  const resolveOptionsQuery = globalFilters !== undefined;

  useEffect(() => {
    setMounted(true);
  }, []);

  const [editingFilter, setEditingFilter] = useState<ParamItem | null>(null);
  const independentValues = useRef(new Set<string>());
  useEffect(() => {
    independentValues.current.clear();
    setEditingFilter(null);
  }, [selectedDataSource?.id]);

  const sourceParams = useMemo(
    () => (Array.isArray(selectedDataSource?.params) ? selectedDataSource.params : []),
    [selectedDataSource?.params],
  );
  const { pending, candidates, available, invalid } = useMemo(
    () => pendingFilterOptions(sourceParams, globalFilters ?? [], filterBindings, siblingFilters),
    [sourceParams, globalFilters, filterBindings, siblingFilters],
  );
  const creatingFilter = pending.some((param) => param.name === editingFilter?.name);
  const typedParamNames = useMemo(
    () => sourceParams.filter(isFreeTextOptionsParam).map((param) => param.name),
    [sourceParams],
  );
  // 表单控件仍读 form 的即时值。选项查询只吃防抖后的文本/数字。
  const optionsQueryFormParams = useDebouncedOptionsQueryValues(formParams ?? {}, typedParamNames);
  const configParams = sourceParams.filter(
    (param: ParamItem) => includeFilterTypes.includes(param.filterType || 'fixed'),
  );

  if (configParams.length === 0) {
    return (
      <CompactEmptyState description={t('dashboard.noParamSettings')} />
    );
  }

  const setFilterValue = (param: ParamItem, value: unknown) => {
    if (fieldPrefix === 'params') {
      form.setFieldsValue({ params: { [param.name]: value } });
    } else {
      form.setFieldValue([...prefixPath, param.name], value);
    }
  };

  const updateFilterConfig = (param: ParamItem, inputConfig: InputControlConfig) => {
    onFilterConfigChange?.({
      ...param, inputConfig, options: undefined, inputMode: undefined, filterInputCustomized: true,
    });
  };

  const renderParamInput = (param: ParamItem, linked?: UnifiedFilterDefinition) => {
    const { type = 'string', filterType, options } = param;
    const isDisabled = readonly || filterType === 'fixed' || Boolean(linked);
    const inputConfig = normalizeInputConfig(linked ?? param);

    const fallbackInput = (() => {
      if (!linked && !inputConfig && options && options.length > 0) {
        return (
          <Select
            placeholder={t('common.selectTip')}
            className="w-full"
            disabled={isDisabled}
            allowClear={!isDisabled}
            options={options}
          />
        );
      }

      switch (type) {
        case 'timeRange':
          return <FormTimeSelector disabled={isDisabled} />;
        case 'dateRange':
          return <DateRangeSelector disabled={isDisabled} allowClear className="w-full" />;
        case 'date':
          return (
            <DatePicker
              showTime
              placeholder={t('common.selectTip')}
              className="w-full"
              format="YYYY-MM-DD HH:mm:ss"
              disabled={isDisabled}
            />
          );
        case 'boolean':
          return (
            <NullableBooleanSelect
              disabled={isDisabled}
              yesLabel={t('common.yes')}
              noLabel={t('common.no')}
            />
          );
        case 'number':
          return (
            <InputNumber
              placeholder={t('common.inputTip')}
              className="!w-full"
              disabled={isDisabled}
            />
          );
        case 'string':
        default:
          if (isPrometheusQueryParam(param, selectedDataSource?.source_type)) {
            return (
              <PromqlQueryInput
                t={t}
                disabled={isDisabled}
              />
            );
          }
          if (param.name === 'query') {
            return (
              <FilterTokenInput
                t={t}
                multiline
                rows={4}
                placeholder={t('common.inputTip')}
                className="w-full"
                disabled={isDisabled}
              />
            );
          }
          return (
            <Input
              placeholder={t('common.inputTip')}
              className="w-full"
              disabled={isDisabled}
            />
          );
      }
    })();

    if (inputConfig?.control === 'conditionFilter') {
      const fieldQuery = inputConfig.fields.kind === 'dynamic'
        ? resolveParamOptionsQuery({
          inputConfig,
          enabled: resolveOptionsQuery,
          formParams: optionsQueryFormParams,
          sourceParams,
          globalFilters,
          filterBindings,
          globalFilterValues,
          dataVariableColumns,
        })
        : undefined;
      return (
        <ConditionFilterControl
          source={inputConfig.fields}
          formParams={formParams}
          resolvedFieldQuery={fieldQuery?.resolution}
          fieldQuerySignature={fieldQuery?.signature}
          disabled={isDisabled}
          canRepairOptionSource={canRepairOptionSource}
        />
      );
    }

    if (!inputConfig || (filterType === 'filter' && inputConfig.control === 'input')) {
      return fallbackInput;
    }
    if (
      inputConfig.control !== 'select'
      && inputConfig.control !== 'radio'
      && inputConfig.control !== 'input'
      && inputConfig.control !== 'organization'
    ) {
      return fallbackInput;
    }

    const pendingOptions = onFilterBindingsChange && pending.some((item) => item.name === param.name);
    const optionsQuery = resolveParamOptionsQuery({
      inputConfig,
      enabled: resolveOptionsQuery,
      formParams: optionsQueryFormParams,
      sourceParams: pendingOptions ? candidates : sourceParams,
      globalFilters,
      filterBindings,
      globalFilterValues,
      dataVariableColumns,
    });

    return (
      <ParamInputControl
        inputConfig={inputConfig}
        fallback={fallbackInput}
        disabled={isDisabled}
        placeholder={t('common.selectTip')}
        resolvedQueryParams={optionsQuery?.resolution.params}
        optionsBlocked={optionsQuery?.resolution.blocked}
        optionsBlockReason={optionsQuery?.resolution.blockReason}
        optionsQuerySignature={optionsQuery?.signature}
        canRepairOptionSource={canRepairOptionSource}
        onOptionsResolved={linked ? undefined : (options) => onParamOptionsResolved?.(param, options)}
      />
    );
  };

  const renderSection = (title: string, params: ParamItem[]) => params.length > 0 && (
    <section>
      <ConfigSectionTitle>{title}</ConfigSectionTitle>
      {params.map((param) => {
        const fieldName = [...prefixPath, param.name];
        const initialValue = getDataSourceFormParamInitialValue(param);
        const bindable = onFilterBindingsChange && param.filterType === 'filter'
          && isBindableDataSourceParamType(param.type) ? param.type : undefined;
        const definition = bindable ? matchFilterDefinitionForParam(globalFilters ?? [], param) : undefined;
        const filterId = bindable ? definition?.id ?? getFilterDefinitionId(param.name, bindable) : undefined;
        const follows = Boolean(filterId && definition?.enabled !== false && filterBindings?.[filterId] !== false);
        const linked = follows ? definition : undefined;
        const globalValue = linked && filterValueForForm(linked, globalFilterValues?.[linked.id]);
        const labelText = param.alias_name || param.name;
        const invalidOptions = filterId && follows && !definition && invalid.has(filterId);
        const linkageLabel = t('dashboard.unifiedFilterLinkage');
        const linkageTip = definition?.enabled === false
          ? t('dashboard.filterDisabledTip')
          : definition
            ? t('dashboard.unifiedFilterBindingTip')
            : t('dashboard.createFilterOnConfirm', '确认添加组件后创建全局筛选项，并将当前值设为默认值');
        const isVeryLongText = labelText.length > 30;
        const isConditionFilter = param.type === 'conditionFilter'
          || param.inputConfig?.control === 'conditionFilter';
        const variableValue = !linked && isDataVariableRef(formParams?.[param.name]);
        const isPromqlQuery = isPrometheusQueryParam(param, selectedDataSource?.source_type)
          && !variableValue;
        const promqlHelp = isPromqlQuery
          ? t(
            'dashboard.promqlHelp',
            "用 $name$ 引用已声明参数或全局筛选。\n图例用 '{{标签名}}' 显示该序列的标签，例如 '{{instance}}'。",
          )
          : '';
        const helpText = [promqlHelp, param.desc].filter(Boolean).join('\n');
        const showInputConfigButton =
          !isPromqlQuery &&
          onEditInputConfig &&
          ((param.type || 'string') === 'string' || isConditionFilter) &&
          param.filterType !== 'fixed' && !bindable &&
          !readonly;

        return (
          <Form.Item
            key={`${selectedDataSource?.id || 'default'}-${param.name}`}
            className="[&_.ant-form-item-label>label]:flex [&_.ant-form-item-label>label]:h-auto [&_.ant-form-item-label>label]:w-full"
            label={
              <div className="flex min-w-0 flex-1 items-center justify-between gap-2">
                <span className="flex min-w-0 items-center gap-1">
                  <span
                    className={isVeryLongText
                      ? 'min-w-0 whitespace-normal break-words text-left leading-snug'
                      : 'min-w-0 truncate text-left leading-snug'}
                    title={labelText}
                  >
                    {labelText}
                  </span>
                  {helpText ? (
                    <Tooltip title={<span className="whitespace-pre-line">{helpText}</span>}>
                      <QuestionCircleOutlined
                        aria-label={isPromqlQuery
                          ? t('dashboard.promqlHelpLabel', 'PromQL 说明')
                          : param.desc}
                        className="shrink-0 cursor-help text-sm text-(--color-text-3)"
                      />
                    </Tooltip>
                  ) : null}
                </span>
                {filterId && onFilterBindingsChange && (
                  <span className="flex shrink-0 items-center gap-2 text-xs text-(--color-text-3)">
                    {bindable === 'string' && !linked && !readonly && onFilterConfigChange && (
                      <button
                        type="button"
                        className="mr-1 cursor-pointer border-0 bg-transparent p-0 text-sm leading-5 text-(--color-primary)"
                        onClick={(event) => {
                          event.preventDefault();
                          event.stopPropagation();
                          setEditingFilter(param);
                        }}
                      >
                        {t('paramInput.editButton')}
                      </button>
                    )}
                    <Tooltip title={linkageTip}>
                      <span>{definition?.enabled === false ? t('dashboard.filterDisabledTip') : linkageLabel}</span>
                    </Tooltip>
                    <Switch
                      size="small"
                      aria-label={`${labelText} ${linkageLabel}`}
                      checked={follows}
                      disabled={readonly || definition?.enabled === false}
                      onChange={(checked) => {
                        if (!checked && linked && !independentValues.current.has(filterId)) {
                          if (param.type === 'string') {
                            const inputConfig = normalizeInputConfig(linked) ?? { control: 'input' };
                            updateFilterConfig(param, inputConfig);
                            setFilterValue(param, coerceValueForMultiple(globalValue, isMultipleSelectInputConfig(inputConfig)));
                          } else {
                            setFilterValue(param, globalValue);
                          }
                        }
                        independentValues.current.add(filterId);
                        if (form.getFieldError(fieldName).length) {
                          form.setFields([{ name: fieldName, errors: [] }]);
                        }
                        onFilterBindingsChange({ ...filterBindings, [filterId]: checked });
                      }}
                    />
                  </span>
                )}
                {isPromqlQuery && !readonly ? (
                  <button
                    type="button"
                    className="shrink-0 cursor-pointer border-0 bg-transparent p-0 text-sm leading-5 text-(--color-primary)"
                    onClick={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      form.setFieldValue(fieldName, appendPromqlQuery(form.getFieldValue(fieldName)));
                    }}
                  >
                    {t('dashboard.promqlAdd', '添加一条')}
                  </button>
                ) : null}
                {showInputConfigButton && (
                  <button
                    type="button"
                    className="shrink-0 cursor-pointer border-0 bg-transparent p-0 text-sm leading-5 text-(--color-primary)"
                    onClick={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      onEditInputConfig!(param);
                    }}
                  >
                    {t('paramInput.editButton')}
                  </button>
                )}
              </div>
            }
            name={fieldName}
            getValueProps={linked ? () => ({ value: globalValue }) : undefined}
            preserve
            initialValue={!preserveValues && mounted ? initialValue : undefined}
            style={{ marginBottom: isVeryLongText ? 20 : 16 }}
            required={Boolean(param.required)}
            rules={!invalidOptions && (!param.required || variableValue) ? [] : [{
              validator: async (_, value) => {
                if (invalidOptions && filterId) {
                  const dependency = invalid.get(filterId);
                  if (dependency) {
                    throw new Error(t('dashboard.filterDependencyMissing',
                      '{label}依赖的「{dependency}」未参与全局筛选，请修改配置或关闭联动',
                      { label: labelText, dependency }));
                  }
                  throw new Error(t('dashboard.filterOptionsUnavailable', '{label}的选项依赖不可用，请修改配置或关闭联动', { label: labelText }));
                }
                if (!isValidRequiredParamValue(param, linked ? globalValue : value)) {
                  throw new Error(linked
                    ? t('dashboard.filterLinkedRequired', '请选择{label}', { label: linked.name })
                    : t('dataSource.paramRequired', '请配置{label}', { label: labelText }));
                }
              },
            }]}
          >
            {variableValue ? (
              <DataVariableEcho variables={dataVariables} />
            ) : renderParamInput(param, linked)}
          </Form.Item>
        );
      })}
    </section>
  );

  return (
    <div className="space-y-6">
      {renderSection(t('dashboard.queryParams'), configParams.filter((param) => param.filterType !== 'filter'))}
      {renderSection(t('dashboard.filterParams'), configParams.filter((param) => param.filterType === 'filter'))}
      {editingFilter && (
        <ParamInputConfigEditor
          open
          value={normalizeInputConfig(editingFilter)}
          editingParamName={editingFilter.name}
          excludeSourceIds={selectedDataSource ? [selectedDataSource.id] : []}
          {...optionQueryEditorContext(creatingFilter ? candidates : sourceParams, available, editingFilter.name)}
          onCancel={() => setEditingFilter(null)}
          onConfirm={(config, options) => {
            const current = form.getFieldValue([...prefixPath, editingFilter.name]);
            const next = coerceValueForMultiple(current, isMultipleSelectInputConfig(config));
            updateFilterConfig(editingFilter, config);
            setFilterValue(editingFilter, options?.length
              ? reconcileComponentParamValue(next as ParamItem['value'], options)
              : next);
            setEditingFilter(null);
          }}
        />
      )}
    </div>
  );
};

export default DataSourceParamsConfig;
