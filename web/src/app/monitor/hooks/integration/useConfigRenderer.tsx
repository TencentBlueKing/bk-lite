import React from 'react';
import {
  Form,
  Input,
  InputNumber,
  Select,
  Checkbox,
  Button,
  Tooltip,
  Switch,
  Segmented,
  Spin,
  Alert,
} from 'antd';
import {
  ExclamationCircleFilled,
  FormatPainterOutlined,
  MinusCircleOutlined,
  PlusOutlined,
  SyncOutlined
} from '@ant-design/icons';
import CodeEditor from '@/components/code-editor';
import {
  ScriptBodyEditor,
  ScriptInterpreterSelect,
  ScriptOsSegmented,
  ScriptRunAsInput,
  ScriptWindowsRunAsBanner
} from '@/app/monitor/(pages)/integration/list/detail/configure/scriptCollectForm';
import Password from '@/components/password';
import {
  COLLECT_INTERVAL_MIN_SECONDS,
  collectIntervalInputMin
} from './collectInterval';
import GroupTreeSelector from '@/components/group-tree-select';
import { useTranslation } from '@/utils/i18n';
import FieldGuideTip from '@/components/field-guide-tip';
import MonitorNodeSelect from './MonitorNodeSelect';
import { resolveCollectionFieldHint } from './collectionFieldHints';
import { useCloudRegionFormState } from './cloudRegionFormContext';
import { applyTableChangeHandler } from './tableChangeHandler';
import { isDependencySatisfied } from './formFieldDependency';
import {
  FILTER_MUTEX_PEERS,
  getSnmpFilterMutexLastKey,
  normalizeIfTypeTags,
  normalizeMutexValues
} from './snmpFilterMutex';

export type FormFieldOptionControls = Record<
  string,
  {
    loading?: boolean;
    onRefresh?: () => void;
    refreshTip?: string;
    /** 云地域：true=腾讯云多选，false=阿里云单选；用来覆盖 UI.json 残留的 mode。 */
    multiple?: boolean;
    isWindows?: boolean;
  }
>;

type SelectWithRefreshProps = React.ComponentProps<typeof Select> & {
  onRefresh: () => void;
  refreshLabel: string;
  refreshTip: string;
  regionLoading?: boolean;
};

// 更新配置弹窗 zIndex=2000。两种挂载都写 2100：在弹窗内容根里只参与弹层堆叠，
// 落到 body 时高于遮罩，避免被盖住。
const CLOUD_REGION_SELECT_POPUP_Z_INDEX = 2100;

// 只给云地域 SelectWithRefresh 用。挂到弹窗内容根，避免窄 inline-flex 把浮层撑出窗外；
// 不在弹窗内（接入页）时落到 body。
function cloudRegionSelectPopupContainer(triggerNode?: HTMLElement | null): HTMLElement {
  const modalContent = triggerNode?.closest?.('.ant-modal-content');
  if (modalContent instanceof HTMLElement) {
    return modalContent;
  }
  return document.body;
}

function withCloudRegionPopupZIndex(
  styles: SelectWithRefreshProps['styles']
): SelectWithRefreshProps['styles'] {
  return {
    ...styles,
    popup: {
      ...styles?.popup,
      root: {
        ...styles?.popup?.root,
        zIndex: CLOUD_REGION_SELECT_POPUP_Z_INDEX,
      },
    },
  };
}

// Form.Item 只把 value/onChange 注入直接子节点。刷新按钮必须放在转发包装里，
// 否则选中地域只改 Select 内部展示，表单仍为空，必填校验会误报。
const SelectWithRefresh = React.forwardRef<any, SelectWithRefreshProps>(
  function SelectWithRefresh(
    { onRefresh, refreshLabel, refreshTip, regionLoading, ...selectProps },
    ref
  ) {
    return (
      <div
        className="mr-[10px] inline-flex items-center gap-1"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <Select
          ref={ref}
          {...selectProps}
          virtual={selectProps.virtual ?? false}
          getPopupContainer={cloudRegionSelectPopupContainer}
          styles={withCloudRegionPopupZIndex(selectProps.styles)}
        />
        <Tooltip title={refreshTip}>
          <Button
            type="text"
            aria-label={refreshLabel}
            disabled={Boolean(regionLoading)}
            className="!inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-[var(--color-text-3)] hover:!bg-[var(--color-fill-2)] hover:!text-[var(--color-primary)]"
            icon={
              <SyncOutlined
                spin={Boolean(regionLoading)}
                className="text-[14px]"
                aria-hidden
              />
            }
            onClick={onRefresh}
          />
        </Tooltip>
      </div>
    );
  }
);

interface CloudRegionOption {
  label?: unknown;
  value?: unknown;
}

interface LiveCloudRegionSelectProps {
  fallbackOptions: CloudRegionOption[];
  fallbackLoading: boolean;
  fallbackOnRefresh: () => void;
  fallbackMultiple?: boolean;
  selectProps: React.ComponentProps<typeof Select>;
  rawMaxTagCount?: React.ComponentProps<typeof Select>['maxTagCount'];
  refreshLabel: string;
  refreshTip: string;
}

// 缓存的 formItems 只保留控件骨架。options / loading / 多选 / 刷新回调从 Context 现读，
// 这样地域下拉能更新，又不会把 CodeEditor 一起重挂载。
const LiveCloudRegionSelect = React.forwardRef<any, LiveCloudRegionSelectProps>(
  function LiveCloudRegionSelect(
    {
      fallbackOptions,
      fallbackLoading,
      fallbackOnRefresh,
      fallbackMultiple,
      selectProps,
      rawMaxTagCount,
      refreshLabel,
      refreshTip,
      ...formControlProps
    },
    ref
  ) {
    const { t } = useTranslation();
    const live = useCloudRegionFormState();
    const multiple = live ? live.multiple : fallbackMultiple;
    const mode =
      typeof multiple === 'boolean'
        ? multiple
          ? ('multiple' as const)
          : undefined
        : selectProps.mode;
    const loading = live ? live.loadingRegions : fallbackLoading;
    const onRefresh = live ? live.refreshRegions : fallbackOnRefresh;
    const optionList = live ? live.regionOptions : fallbackOptions;
    const maxTagCount =
      mode === 'multiple' ? rawMaxTagCount || 'responsive' : rawMaxTagCount;

    return (
      <SelectWithRefresh
        {...selectProps}
        {...formControlProps}
        ref={ref}
        mode={mode}
        loading={loading}
        maxTagCount={maxTagCount}
        placeholder={
          selectProps.placeholder ||
          t('monitor.integrations.selectCloudRegion', '请选择地域')
        }
        notFoundContent={
          loading ? (
            <div className="flex items-center justify-center gap-2 py-3 text-[var(--color-text-3)]">
              <Spin size="small" />
              <span>
                {t('monitor.integrations.fetchingCloudRegions', '正在获取地域…')}
              </span>
            </div>
          ) : (
            t(
              'monitor.integrations.cloudRegionNoOptions',
              '暂无地域，请先填写密钥后点击刷新'
            )
          )
        }
        onRefresh={() => {
          void onRefresh();
        }}
        refreshLabel={refreshLabel}
        refreshTip={refreshTip}
        regionLoading={loading}
      >
        {optionList.map((option) => (
          <Select.Option
            key={String(option.value)}
            value={option.value as string | number}
            label={option.label as string}
          >
            {String(option.label ?? option.value ?? '')}
          </Select.Option>
        ))}
      </SelectWithRefresh>
    );
  }
);

const mutexValuesEqual = (left: any, right: any) => {
  if (left === right) return true;
  if (Array.isArray(left) || Array.isArray(right)) {
    const leftList = Array.isArray(left) ? left : left == null || left === '' ? [] : [left];
    const rightList = Array.isArray(right)
      ? right
      : right == null || right === ''
        ? []
        : [right];
    if (leftList.length !== rightList.length) return false;
    return leftList.every((item, index) => String(item) === String(rightList[index]));
  }
  return false;
};

// 接入表单控件统一宽度（COMPONENT_GOVERNANCE §4）：单点常量 + style，勿再散落 w-[300px]。
// Select 的 antd 默认 width:100% 也会盖掉 Tailwind class，必须走 style。
// 导出给同一表单里的自定义控件（如「凭据」下拉）复用，保持宽度一致。
export const FORM_WIDGET_WIDTH = 300;

/** 悬浮提示已经承载说明时，不再在控件右侧重复展示同一段 description。 */
export const fieldShowsInlineDescription = (field: {
  name?: string;
  description?: unknown;
  guide_short?: unknown;
  tooltip?: unknown;
}) => {
  const guideTip = field.guide_short || field.tooltip || field.description;
  return Boolean(
    (field.description && field.description !== guideTip) || field.name === 'run_as'
  );
};

export const useConfigRenderer = () => {
  const { t } = useTranslation();
  const formWidgetWidthStyle = (style?: React.CSSProperties) => ({
    ...(style && typeof style === 'object' ? style : {}),
    width: FORM_WIDGET_WIDTH,
  });
  const fieldGuideTitle = t('monitor.integrations.fieldGuideTip');
  const collectionHintCopy = () => ({
    intervalIntro: t(
      'monitor.integrations.intervalEmptyIntro',
      '监控数据的采集时间间隔，单位为秒。'
    ),
    intervalSupplement: t(
      'monitor.integrations.intervalRelationSupplement',
      '指标采集的时间间隔。建议不大于告警策略的汇聚周期，否则单个汇聚窗口内的样本可能不足。该参数与告警策略的检测频率相互独立。'
    ),
    timeoutSupplement: t(
      'monitor.integrations.timeoutShorterThanInterval',
      '超时时间须小于采集间隔。'
    ),
    nodeHint: t(
      'monitor.integrations.nodeIdsColumnTip',
      '执行采集任务的监控节点，并非被监控对象本身。'
    )
  });

  const renderFormField = (
    fieldConfig: any,
    mode?: string,
    externalOptions?: Record<string, any[]>,
    optionControls?: FormFieldOptionControls
  ) => {
    const {
      name,
      label,
      type,
      required = false,
      default_value,
      widget_props = {},
      options: staticOptions = [],
      options_key,
      dependency,
      rules = [],
      description,
      editable,
      guide_short,
      tooltip
    } = fieldConfig;
    let options = staticOptions || [];
    const resolvedOptionsKey =
      options_key || (name === 'region' ? 'region_option' : undefined);
    // 空数组 [] 在 JS 中为 falsy，必须用 `in` 判断，否则动态 options 永远回落静态列表。
    if (
      resolvedOptionsKey &&
      externalOptions &&
      Object.prototype.hasOwnProperty.call(externalOptions, resolvedOptionsKey)
    ) {
      options = externalOptions[resolvedOptionsKey] || [];
    }
    const optionControl = resolvedOptionsKey
      ? optionControls?.[resolvedOptionsKey]
      : undefined;
    const isWindows = Boolean(
      optionControl?.isWindows ||
      optionControls?.run_as?.isWindows
    );
    // 帮助文案只使用当前插件字段自身的 description/tooltip/guide_short，
    // 禁止按 name === "username" 去套 monitor.integrations.usernameDes 或 WMI 文案。
    // interval / timeout / node_ids 是例外：在字段自己的说明后面补统一提示，没有说明时才用默认引言。
    const rawGuideTip = guide_short || tooltip || description;
    const collectionHint = resolveCollectionFieldHint(
      name,
      { guideShort: guide_short, tooltip, description },
      collectionHintCopy()
    );
    const usesCollectionHint =
      name === 'interval' || name === 'timeout' || name === 'node_ids';
    const guideTip = usesCollectionHint ? collectionHint.guideTip : rawGuideTip;
    const inlineHintText = usesCollectionHint ? collectionHint.inlineDescription : '';
    const hasGuideTip = Boolean(guideTip);
    // 悬浮提示已承载说明时，不再在控件旁重复展示同一段 description；run_as 保留内联灰字说明
    const showInlineDescription = usesCollectionHint
      ? Boolean(inlineHintText)
      : fieldShowsInlineDescription({
        name,
        description,
        guide_short,
        tooltip
      });

    if (type === 'hidden') {
      return (
        <Form.Item key={name} name={name} initialValue={default_value} hidden>
          <Input type="hidden" />
        </Form.Item>
      );
    }

    if (type === 'key_value_list') {
      const tipText = guideTip || description;
      const addLabel =
        name === 'request_params'
          ? t('monitor.integrations.addRequestParam')
          : name === 'request_headers'
            ? t('monitor.integrations.addRequestHeader')
            : t('common.add');

      return (
        <Form.Item
          key={name}
          className="mb-3"
        >
          <Form.List name={name}>
            {(fields, { add, remove }) => (
              <div className="w-full max-w-[640px] overflow-hidden rounded-md border border-[var(--color-border)] bg-[var(--color-bg)]">
                <div className="flex items-center justify-between gap-3 border-b border-[var(--color-border)] bg-[var(--color-fill-1)] px-3 py-2">
                  <div className="inline-flex min-w-0 items-center text-[13px] font-medium leading-5 text-[var(--color-text-1)]">
                    <span className="truncate">{label}</span>
                    {tipText ? <FieldGuideTip short={tipText} title={fieldGuideTitle} /> : null}
                  </div>
                  <div className="shrink-0 text-[12px] leading-[18px] text-[var(--color-text-3)]">
                    {t('common.name')} / {t('common.value')}
                  </div>
                </div>
                <div className="space-y-2 px-3 py-2.5">
                  {fields.length === 0 && (
                    <div className="px-1 py-2 text-[12px] leading-[18px] text-[var(--color-text-3)]">
                      {t('monitor.integrations.keyValueEmpty')}
                    </div>
                  )}
                  {fields.map((field) => (
                    <div
                      key={field.key}
                      className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.35fr)_28px] items-start gap-2"
                    >
                      <Form.Item
                        {...field}
                        name={[field.name, 'key']}
                        className="mb-0"
                        rules={[
                          ({ getFieldValue }) => ({
                            validator: async (_, value) => {
                              const key = String(value ?? '').trim();
                              const rowValue = String(
                                getFieldValue([name, field.name, 'value']) ?? ''
                              ).trim();
                              if (!key && rowValue) {
                                throw new Error(t('common.name') + t('common.required'));
                              }
                            },
                          }),
                        ]}
                      >
                        <Input placeholder={t('common.name')} className="w-full" />
                      </Form.Item>
                      <Form.Item {...field} name={[field.name, 'value']} className="mb-0">
                        <Input placeholder={t('common.value')} className="w-full" />
                      </Form.Item>
                      <button
                        type="button"
                        aria-label={t('common.delete')}
                        className="mt-[6px] inline-flex h-5 w-5 cursor-pointer items-center justify-center rounded text-[var(--color-text-3)] transition-colors duration-150 hover:bg-[var(--color-fill-2)] hover:text-[var(--color-fail)]"
                        onClick={() => remove(field.name)}
                      >
                        <MinusCircleOutlined />
                      </button>
                    </div>
                  ))}
                  <Button
                    type="link"
                    size="small"
                    icon={<PlusOutlined />}
                    className="!px-0"
                    onClick={() => add({ key: '', value: '' })}
                  >
                    {addLabel}
                  </Button>
                </div>
              </div>
            )}
          </Form.List>
        </Form.Item>
      );
    }

    const ltPeerFields = (rules || [])
      .filter((rule: any) => rule?.type === 'lt_field' && rule.field)
      .map((rule: any) => rule.field as string);
    const mutexPeerField = (FILTER_MUTEX_PEERS[name] ||
      (rules || []).find((rule: any) => rule?.type === 'mutex_with' && rule.field)?.field) as
      | string
      | undefined;
    const mutexPeerFields = mutexPeerField ? [mutexPeerField] : [];
    const mutexLastKey = mutexPeerField ? getSnmpFilterMutexLastKey(name) : undefined;
    const mutexPeerLabel = mutexPeerField
      ? t(`monitor.integrations.filterMutexFields.${mutexPeerField}`)
      : '';
    // react-intl 使用 ICU `{peer}`，不是 `{{peer}}`
    const mutexPeerOccupiedTip = mutexPeerLabel
      ? t('monitor.integrations.filterMutexPeerOccupied', '', { peer: mutexPeerLabel })
      : '';
    const isIfTypeFilterField =
      name === 'iftype_exclude' || name === 'iftype_include';

    const warningOnlyRules = (rules || []).filter(
      (rule: any) => rule?.warningOnly && rule?.type === 'pattern' && rule.pattern
    );

    const formRules = [
      ...(required ? [{ required: true, message: t('common.required') }] : []),
      ...(isIfTypeFilterField
        ? [
          {
            validator: async (_: unknown, value: unknown) => {
              const { rejected } = normalizeIfTypeTags(value);
              if (rejected.length) {
                throw new Error(
                  t('monitor.integrations.filterIfTypeInvalid', '', {
                    values: rejected.join(', ')
                  })
                );
              }
            }
          }
        ]
        : []),
      ...(name === 'interval'
        ? [
          {
            validator: async (_: unknown, value: unknown) => {
              if (value !== undefined && value !== null && value !== '') {
                const num = Number(value);
                if (Number.isFinite(num) && num < COLLECT_INTERVAL_MIN_SECONDS) {
                  throw new Error(
                    t(
                      'monitor.integrations.intervalMin60',
                      '采集间隔不能小于 10 秒'
                    )
                  );
                }
              }
            }
          }
        ]
        : []),
      ...rules.flatMap((rule: any) => {
        if (rule?.type === 'mutex_with') {
          return [];
        }
        if (rule?.type === 'lt_field' && rule.field) {
          return [
            ({ getFieldValue }: { getFieldValue: (name: string) => unknown }) => ({
              validator: async (_: unknown, value: unknown) => {
                if (value === undefined || value === null || value === '') {
                  return;
                }
                const peer = getFieldValue(rule.field);
                if (peer === undefined || peer === null || peer === '') {
                  return;
                }
                const left = Number(value);
                const right = Number(peer);
                if (!Number.isFinite(left) || !Number.isFinite(right)) {
                  return;
                }
                if (left >= right) {
                  throw new Error(
                    rule.message || t('monitor.integrations.timeoutMustLtInterval')
                  );
                }
              }
            })
          ];
        }
        if (rule?.type === 'pattern' && rule.pattern) {
          if (rule.warningOnly) {
            return [];
          }
          return [
            {
              pattern: new RegExp(rule.pattern),
              message: rule.message || t('common.required')
            }
          ];
        }
        return [rule];
      })
      // 冲突仅在后填写侧右侧红字提示；保存仍由后端校验
    ];
    const watchField = dependency?.field;

    const shouldUpdate = (prevValues: any, currentValues: any) => {
      if (warningOnlyRules.length && prevValues[name] !== currentValues[name]) {
        return true;
      }
      if (mutexPeerField) {
        if (!mutexValuesEqual(prevValues[mutexPeerField], currentValues[mutexPeerField])) {
          return true;
        }
        if (!mutexValuesEqual(prevValues[name], currentValues[name])) {
          return true;
        }
        if (
          mutexLastKey &&
          prevValues[mutexLastKey] !== currentValues[mutexLastKey]
        ) {
          return true;
        }
      }
      if (!watchField) return false;
      if (typeof watchField === 'string') {
        return prevValues[watchField] !== currentValues[watchField];
      }
      if (Array.isArray(watchField)) {
        return watchField.some(
          (field: string) => prevValues[field] !== currentValues[field]
        );
      }
      return false;
    };

    const isFieldVisible = (getFieldValue: any) =>
      isDependencySatisfied(dependency, getFieldValue);

    const renderValueWarning = (getFieldValue: any) => {
      if (!warningOnlyRules.length) return null;
      const value = getFieldValue(name);
      if (value === undefined || value === null || value === '') return null;
      const text = String(value);
      const hit = warningOnlyRules.find(
        (rule: any) => !new RegExp(rule.pattern).test(text)
      );
      if (!hit) return null;
      return (
        <span className="align-middle text-[12px] leading-[18px] text-[var(--color-warning)]">
          {hit.message}
        </span>
      );
    };

    const locked = mode === 'edit' && editable === false;

    const renderLabel = () =>
      hasGuideTip ? (
        <span className="inline-flex items-center">
          {label}
          <FieldGuideTip
            short={guideTip}
            title={name === 'run_as' ? label : fieldGuideTitle}
          />
        </span>
      ) : (
        label
      );

    const renderWidget = () => {
      switch (type) {
        case 'input':
          if (name === 'run_as' && fieldConfig.os_driven) {
            return (
              <ScriptRunAsInput
                disabled={Boolean(locked || widget_props.disabled)}
                placeholder={widget_props.placeholder || label}
                style={formWidgetWidthStyle(widget_props.style)}
              />
            );
          }
          return (
            <Input
              {...widget_props}
              disabled={Boolean(locked || widget_props.disabled)}
              placeholder={widget_props.placeholder || label}
              className="mr-[10px]"
              style={formWidgetWidthStyle(widget_props.style)}
            />
          );

        case 'password':
          return (
            <Password
              {...widget_props}
              clickToEdit={mode === 'edit' && editable !== false}
              trimOuterWhitespace
              placeholder={widget_props.placeholder || label}
              className="mr-[10px]"
              style={formWidgetWidthStyle(widget_props.style)}
            />
          );

        case 'inputNumber': {
          const { addonAfter, style: widgetStyle, ...restProps } = widget_props;
          return (
            <InputNumber
              {...restProps}
              placeholder={widget_props.placeholder || label}
              className="mr-[10px] align-middle"
              style={formWidgetWidthStyle(widgetStyle)}
              min={
                name === 'interval'
                  ? collectIntervalInputMin(widget_props.min)
                  : // 显式 0 要保留。|| 会把 0 当成没写，空闲连接就无法填 0。
                  (widget_props.min ?? 1)
              }
              precision={
                widget_props.precision !== undefined
                  ? widget_props.precision
                  : 0
              }
              addonAfter={addonAfter ? addonAfter : undefined}
            />
          );
        }

        case 'select': {
          if (fieldConfig.options_by_os) {
            return (
              <ScriptInterpreterSelect
                disabled={Boolean(locked || widget_props.disabled)}
                style={formWidgetWidthStyle(widget_props.style)}
                placeholder={widget_props.placeholder || label}
              />
            );
          }
          const allowCustomTags =
            name === 'iftype_exclude' || name === 'iftype_include';
          const {
            style: widgetStyle,
            show_refresh: showRefresh,
            ...restSelectProps
          } = widget_props;
          // 腾讯云地域：即使 UI.json 未带 show_refresh / options_key，也展示刷新按钮。
          const shouldShowRegionRefresh =
            Boolean(optionControl?.onRefresh) &&
            (Boolean(showRefresh) ||
              resolvedOptionsKey === 'region_option' ||
              name === 'region');
          const regionMultiple = optionControl?.multiple;
          const selectMode = allowCustomTags
            ? ('tags' as const)
            : typeof regionMultiple === 'boolean'
              ? regionMultiple
                ? ('multiple' as const)
                : undefined
              : widget_props.mode;
          const selectProps = {
            ...restSelectProps,
            mode: selectMode,
            tokenSeparators: allowCustomTags
              ? widget_props.tokenSeparators || [',']
              : widget_props.tokenSeparators,
            disabled: Boolean(locked || widget_props.disabled),
            loading: Boolean(optionControl?.loading),
            placeholder: allowCustomTags
              ? widget_props.placeholder ||
                t('monitor.integrations.filterIfTypeTagsPlaceholder')
              : widget_props.placeholder || label,
            showSearch: true as const,
            optionFilterProp: 'label' as const,
            maxTagCount:
              selectMode === 'multiple'
                ? widget_props.maxTagCount || 'responsive'
                : widget_props.maxTagCount,
            style: formWidgetWidthStyle(widgetStyle),
          };
          if (shouldShowRegionRefresh && optionControl?.onRefresh) {
            return (
              <LiveCloudRegionSelect
                fallbackOptions={options}
                fallbackLoading={Boolean(optionControl.loading)}
                fallbackOnRefresh={optionControl.onRefresh}
                fallbackMultiple={regionMultiple}
                selectProps={selectProps}
                rawMaxTagCount={widget_props.maxTagCount}
                refreshLabel={t(
                  'monitor.integrations.fetchCloudRegions',
                  '获取地域'
                )}
                refreshTip={
                  optionControl.refreshTip ||
                  t(
                    'monitor.integrations.refreshCloudRegionsTip',
                    '根据已填密钥刷新可用地域'
                  )
                }
              />
            );
          }
          const optionNodes = options.map((option: any) => (
            <Select.Option key={option.value} value={option.value} label={option.label}>
              {option.label}
            </Select.Option>
          ));
          return (
            <Select {...selectProps} className="mr-[10px]">
              {optionNodes}
            </Select>
          );
        }

        case 'code_editor':
        case 'codeEditor':
          return (
            <div style={{ maxWidth: 640 }} className="w-full">
              <CodeEditor
                mode={widget_props.mode || 'sh'}
                theme={widget_props.theme || 'monokai'}
                height={widget_props.height || '200px'}
                width="100%"
                placeholder={widget_props.placeholder || t('monitor.integrations.scriptPlaceholder', '粘贴或输入脚本内容')}
                headerOptions={{ copy: true, fullscreen: true }}
                readOnly={Boolean(locked || widget_props.disabled || widget_props.readOnly)}
                {...widget_props}
              />
            </div>
          );

        case 'textarea':
          if (name === 'script') {
            return (
              <ScriptBodyEditor
                height={widget_props.height || '200px'}
                placeholder={widget_props.placeholder || t('monitor.integrations.scriptPlaceholder', '粘贴或输入脚本内容')}
                readOnly={Boolean(locked || widget_props.disabled || widget_props.readOnly)}
              />
            );
          }
          return (
            <Input.TextArea
              {...widget_props}
              placeholder={widget_props.placeholder || label}
              style={formWidgetWidthStyle(widget_props.style)}
              autoSize={{ minRows: 3, maxRows: 6 }}
            />
          );

        case 'checkbox':
          return (
            <Checkbox {...widget_props}>{widget_props.label || ''}</Checkbox>
          );

        case 'switch':
          return <Switch {...widget_props} className="mr-[10px]" />;

        case 'segmented':
          if (name === 'script_os') {
            return (
              <ScriptOsSegmented
                disabled={Boolean(locked || widget_props.disabled)}
                options={options}
              />
            );
          }
          return (
            <Segmented
              {...widget_props}
              disabled={Boolean(locked || widget_props.disabled)}
              options={options.map((option: { label: string; value: string | number }) => ({
                label: option.label,
                value: option.value
              }))}
              className="mr-[10px]"
            />
          );

        case 'checkbox_group':
          return (
            <Checkbox.Group {...widget_props} className="w-full">
              <div className="flex flex-col gap-3">
                {options.map((option: any) => (
                  <Checkbox key={option.value} value={option.value}>
                    <span>
                      <span className="inline-block min-w-[80px] whitespace-nowrap pr-2">
                        {option.label}
                      </span>
                      {option.description && (
                        <span className="text-[12px] text-[var(--color-text-3)]">
                          {option.description}
                        </span>
                      )}
                    </span>
                  </Checkbox>
                ))}
              </div>
            </Checkbox.Group>
          );

        case 'inputNumber_with_unit':
          return (
            <Input.Group compact>
              <InputNumber
                {...widget_props}
                placeholder={widget_props.placeholder || label}
                className="w-[calc(100%-80px)]"
              />
              <Select
                defaultValue={widget_props.unit_options?.[0]?.value}
                className="w-20"
              >
                {(widget_props.unit_options || []).map((option: any) => (
                  <Select.Option key={option.value} value={option.value}>
                    {option.label}
                  </Select.Option>
                ))}
              </Select>
            </Input.Group>
          );

        default:
          return (
            <Input
              {...widget_props}
              disabled={Boolean(locked || widget_props.disabled || (name === 'run_as' && isWindows))}
              placeholder={widget_props.placeholder || label}
              className="mr-[10px]"
              style={formWidgetWidthStyle(widget_props.style)}
            />
          );
      }
    };

    const renderNamedControl = () => (
      <Form.Item
        noStyle
        name={name}
        preserve
        rules={formRules}
        dependencies={[
          ...mutexPeerFields,
          ...ltPeerFields
        ]}
        initialValue={default_value}
        valuePropName={type === 'switch' ? 'checked' : 'value'}
      >
        {renderWidget()}
      </Form.Item>
    );

    const renderFieldBody = () => (
      <>
        {name === 'run_as' && fieldConfig.os_driven && <ScriptWindowsRunAsBanner />}
        {name === 'run_as' && !fieldConfig.os_driven && isWindows && (
          <Alert
            message={t('monitor.integrations.runAsWindowsHelper', 'Windows 以服务账号运行，执行用户不可修改')}
            type="info"
            showIcon={false}
            className="mb-2 max-w-[640px] !border-[var(--color-border-2)] !bg-[var(--color-fill-2)] !text-[var(--color-text-1)] text-xs"
          />
        )}
        {renderNamedControl()}
      </>
    );

    if (name === 'run_as') {
      return (
        <Form.Item
          noStyle
          shouldUpdate={(prev, curr) => prev.script_os !== curr.script_os}
          key={name}
        >
          {({ getFieldValue }) => {
            const scriptOs = getFieldValue('script_os');
            const isWindowsHost = scriptOs === 'windows' || (scriptOs == null && isWindows);
            return (
              <Form.Item
                key={name}
                required={required}
                hidden={isWindowsHost}
                label={renderLabel()}
              >
                {renderNamedControl()}
                {showInlineDescription && !isWindowsHost && (
                  <div className="mt-2 text-[12px] text-[var(--color-text-3)] leading-[18px]">
                    {description}
                  </div>
                )}
              </Form.Item>
            );
          }}
        </Form.Item>
      );
    }

    if (dependency?.field || mutexPeerField || warningOnlyRules.length) {
      return (
        <Form.Item noStyle shouldUpdate={shouldUpdate} key={name}>
          {({ getFieldValue }) => {
            if (dependency?.field && !isFieldVisible(getFieldValue)) {
              return null;
            }
            const selfOccupied = normalizeMutexValues(getFieldValue(name)).length > 0;
            const peerOccupied = mutexPeerField
              ? normalizeMutexValues(getFieldValue(mutexPeerField)).length > 0
              : false;
            const lastChanged = mutexLastKey
              ? getFieldValue(mutexLastKey)
              : undefined;
            // 仅后填写的一侧展示提示
            const showMutexConflict = Boolean(
              mutexPeerField &&
                selfOccupied &&
                peerOccupied &&
                lastChanged === name
            );
            return (
              <Form.Item required={required} label={renderLabel()}>
                {renderFieldBody()}
                {showMutexConflict ? (
                  <span className="align-middle text-[12px] leading-[18px] text-[var(--color-fail)]">
                    {mutexPeerOccupiedTip}
                  </span>
                ) : null}
                {!showMutexConflict ? renderValueWarning(getFieldValue) : null}
                {showInlineDescription && !showMutexConflict && (
                  name === 'interval' || name === 'timeout' ? (
                    <div className="mt-1 max-w-[640px] whitespace-pre-line text-[12px] leading-[18px] text-[var(--color-text-3)]">
                      {inlineHintText}
                    </div>
                  ) : (
                    <span className="align-middle text-[12px] text-[var(--color-text-3)]">
                      {description}
                    </span>
                  )
                )}
              </Form.Item>
            );
          }}
        </Form.Item>
      );
    }

    return (
      <Form.Item key={name} required={required} label={renderLabel()}>
        {renderFieldBody()}
        {showInlineDescription && (
          name === 'run_as' ? (
            <div className="mt-2 text-[12px] text-[var(--color-text-3)] leading-[18px]">
              {description}
            </div>
          ) : name === 'interval' || name === 'timeout' ? (
            <div className="mt-1 max-w-[640px] whitespace-pre-line text-[12px] leading-[18px] text-[var(--color-text-3)]">
              {inlineHintText}
            </div>
          ) : (
            <span className="align-middle text-[12px] text-[var(--color-text-3)]">
              {description}
            </span>
          )
        )}
      </Form.Item>
    );
  };

  const getFilteredOptionsForRow = (
    options: any[],
    enable_row_filter: boolean,
    mode: string | undefined,
    dataSource: any[],
    currentIndex: number,
    fieldName: string
  ) => {
    if (!enable_row_filter) {
      return options;
    }
    const selectedValues = new Set<any>();
    dataSource.forEach((row, i) => {
      if (i !== currentIndex) {
        const value = row[fieldName];
        if (mode === 'multiple') {
          if (Array.isArray(value)) {
            value.forEach((v) => selectedValues.add(v));
          }
        } else {
          value && selectedValues.add(value);
        }
      }
    });
    return options.filter((opt: any) => !selectedValues.has(opt.value));
  };

  const renderTableColumn = (
    columnConfig: any,
    dataSource: any[],
    onTableDataChange: (data: any[]) => void,
    externalOptions?: Record<string, any[]>,
    columnExtras?: {
      onApplyNodeToEmptyRows?: (nodeIds: unknown) => void;
      loadMonitorNodes?: (query: {
        page: number;
        pageSize: number;
        keyword: string;
      }) => Promise<{ count?: number; nodes?: any[] }>;
      monitorNodeCacheScope?: string;
      onMonitorNodesLoaded?: (nodes: any[]) => void;
    }
  ) => {
    const {
      name,
      label,
      type,
      widget_props = {},
      change_handler,
      options_key,
      enable_row_filter = false,
      rules = [],
      required = false,
      description,
      guide_short,
      tooltip
    } = columnConfig;
    const { width: columnWidth, ...componentProps } = widget_props;
    const rawGuideTip = guide_short || tooltip || description;
    const collectionHint = resolveCollectionFieldHint(
      name,
      { guideShort: guide_short, tooltip, description },
      collectionHintCopy()
    );
    const guideTip =
      name === 'node_ids' || name === 'interval' || name === 'timeout'
        ? collectionHint.guideTip
        : rawGuideTip;
    const showBatchApply =
      name === 'node_ids' &&
      !enable_row_filter &&
      typeof columnExtras?.onApplyNodeToEmptyRows === 'function';
    const batchApplyLabel = t('monitor.integrations.batchApplyNode', '批量生效');

    let options = columnConfig.options || [];
    if (!options?.length && externalOptions) {
      let finalOptionsKey = options_key;
      if (!finalOptionsKey && ['node_ids', 'group_ids'].includes(name)) {
        finalOptionsKey = `${name}_option`;
      }
      if (finalOptionsKey) {
        options = externalOptions[finalOptionsKey] || [];
      }
    }

    const column: any = {
      title: guideTip ? (
        <span className="inline-flex items-center">
          <span>{label}</span>
          <FieldGuideTip short={guideTip} title={fieldGuideTitle} />
        </span>
      ) : (
        label
      ),
      dataIndex: name,
      key: name,
      ellipsis: false,
      width: columnWidth || (showBatchApply ? 280 : 200)
    };

    // 验证函数
    const validateField = (value: any): { error: string | null; warning: string | null } => {
      let warningMsg: string | null = null;
      // 如果字段标记为required，进行必填验证
      if (required) {
        if (
          value === undefined ||
          value === null ||
          value === '' ||
          (typeof value === 'string' && !value.trim()) ||
          (Array.isArray(value) && value.length === 0)
        ) {
          return { error: t('common.required'), warning: null };
        }
      }
      // 如果有rules配置，按照rules验证（只支持pattern类型）
      if (rules.length > 0) {
        for (const rule of rules) {
          // 正则验证（只在有值时验证）
          if (rule.type === 'pattern') {
            if (value !== undefined && value !== null && value !== '') {
              const regex = new RegExp(rule.pattern);
              if (!regex.test(String(value))) {
                const msg = rule.message || t('common.required');
                if (rule.warningOnly) {
                  warningMsg = warningMsg || msg;
                } else {
                  return { error: msg, warning: warningMsg };
                }
              }
            }
          }
        }
      }
      return { error: null, warning: warningMsg };
    };

    const handleChange = (value: any, record: any, index: number) => {
      const newData = [...dataSource];
      newData[index] = { ...newData[index], [name]: value };
      // 验证当前字段
      const { error: errorMsg, warning: warningMsg } = validateField(value);
      newData[index][`${name}_error`] = errorMsg;
      newData[index][`${name}_warning`] = warningMsg;
      if (change_handler) {
        const changedRow = applyTableChangeHandler(
          newData[index],
          value,
          options,
          change_handler
        );
        if (changedRow !== newData[index]) {
          newData[index] = changedRow;
          // 清除目标字段的错误状态（因为值已经被更新了）
          newData[index][`${change_handler.target_field}_error`] = null;
          newData[index][`${change_handler.target_field}_warning`] = null;
        }
      }
      onTableDataChange(newData);
    };

    switch (type) {
      case 'input':
        column.render = (text: any, record: any, index: number) => {
          const live = validateField(text);
          const errorMsg = record[`${name}_error`] || live.error;
          const warningMsg = record[`${name}_warning`] || live.warning;
          return (
            <div className="flex items-center gap-2">
              <Input
                value={text}
                onChange={(e) => handleChange(e.target.value, record, index)}
                placeholder={componentProps.placeholder || label}
                status={errorMsg ? 'error' : warningMsg ? 'warning' : ''}
                className="flex-1"
                {...componentProps}
              />
              {errorMsg && (
                <Tooltip title={errorMsg}>
                  <ExclamationCircleFilled className="text-[14px] text-[var(--color-fail)]" />
                </Tooltip>
              )}
              {!errorMsg && warningMsg && (
                <Tooltip title={warningMsg}>
                  <ExclamationCircleFilled className="text-[14px] text-[var(--color-warning)]" />
                </Tooltip>
              )}
            </div>
          );
        };
        break;

      case 'inputNumber':
        column.render = (text: any, record: any, index: number) => {
          const errorMsg = record[`${name}_error`];
          return (
            <div className="flex items-center gap-2">
              <InputNumber
                value={text}
                onChange={(value) => handleChange(value, record, index)}
                placeholder={componentProps.placeholder || label}
                className="flex-1"
                status={errorMsg ? 'error' : ''}
                {...componentProps}
              />
              {errorMsg && (
                <Tooltip title={errorMsg}>
                  <ExclamationCircleFilled className="text-[14px] text-[var(--color-fail)]" />
                </Tooltip>
              )}
            </div>
          );
        };
        break;

      case 'select':
        column.render = (text: any, record: any, index: number) => {
          const errorMsg = record[`${name}_error`];
          const filteredOptions = getFilteredOptionsForRow(
            options,
            enable_row_filter,
            componentProps.mode,
            dataSource,
            index,
            name
          );

          const hasSelectedNode = !(
            text === undefined ||
            text === null ||
            text === '' ||
            (Array.isArray(text) && text.length === 0)
          );
          const selectedOption = (options || []).find((option: any) => {
            if (Array.isArray(text)) {
              return text.some((item) => String(item) === String(option.value));
            }
            return String(option.value) === String(text);
          });
          const selectedLabel = selectedOption?.label || selectedOption?.name;

          if (name === 'node_ids' && columnExtras?.loadMonitorNodes) {
            const excludedValues = enable_row_filter
              ? dataSource.flatMap((row, rowIndex) => {
                if (rowIndex === index) return [];
                const rowValue = row[name];
                return Array.isArray(rowValue) ? rowValue : rowValue ? [rowValue] : [];
              })
              : [];
            return (
              <div className="flex w-full min-w-0 items-center gap-1">
                <div className="min-w-0 flex-1 overflow-hidden">
                  <MonitorNodeSelect
                    value={text}
                    onChange={(next) => handleChange(next, record, index)}
                    placeholder={componentProps.placeholder || label}
                    status={errorMsg ? 'error' : ''}
                    cacheScope={columnExtras.monitorNodeCacheScope}
                    loadNodes={columnExtras.loadMonitorNodes}
                    onNodesLoaded={columnExtras.onMonitorNodesLoaded}
                    excludeValues={excludedValues}
                    pinnedNodes={
                      record?.collector_node?.id &&
                      String(record.collector_node.id) === String(Array.isArray(text) ? text[0] : text)
                        ? [{
                          id: String(record.collector_node.id),
                          value: String(record.collector_node.id),
                          label: String(record.collector_node.name || record.collector_node.id)
                        }]
                        : []
                    }
                    componentProps={componentProps}
                  />
                </div>
                {showBatchApply && (
                  <Tooltip title={batchApplyLabel}>
                    <span className="inline-flex shrink-0">
                      <Button
                        type="text"
                        size="small"
                        className="px-1 text-[var(--color-text-3)]"
                        disabled={!hasSelectedNode}
                        aria-label={batchApplyLabel}
                        icon={<FormatPainterOutlined />}
                        onClick={() => columnExtras?.onApplyNodeToEmptyRows?.(text)}
                      />
                    </span>
                  </Tooltip>
                )}
                {errorMsg && (
                  <Tooltip title={errorMsg}>
                    <ExclamationCircleFilled className="text-[14px] text-[var(--color-fail)]" />
                  </Tooltip>
                )}
              </div>
            );
          }

          return (
            <div className="flex w-full min-w-0 items-center gap-1">
              <Tooltip title={hasSelectedNode ? selectedLabel : undefined}>
                <div className="min-w-0 flex-1 overflow-hidden">
                  <Select
                    {...componentProps}
                    value={text}
                    onChange={(value) => handleChange(value, record, index)}
                    placeholder={componentProps.placeholder || label}
                    className="w-full"
                    status={errorMsg ? 'error' : ''}
                    showSearch
                    optionFilterProp="label"
                  >
                    {filteredOptions.map((option: any) => (
                      <Select.Option
                        key={option.value}
                        value={option.value}
                        label={option.label}
                        disabled={option.disabled}
                      >
                        <Tooltip
                          title={
                            option.disabledReason
                              ? `${option.label} · ${option.disabledReason}`
                              : option.label
                          }
                        >
                          <span className="flex w-full min-w-0 items-center justify-between gap-2">
                            <span className="min-w-0 truncate">{option.label}</span>
                            {option.disabledReason && (
                              <span className="shrink-0 text-[12px] text-[var(--color-text-3)]">
                                {option.disabledReason}
                              </span>
                            )}
                          </span>
                        </Tooltip>
                      </Select.Option>
                    ))}
                  </Select>
                </div>
              </Tooltip>
              {showBatchApply && (
                <Tooltip title={batchApplyLabel}>
                  <span className="inline-flex shrink-0">
                    <Button
                      type="text"
                      size="small"
                      className="px-1 text-[var(--color-text-3)]"
                      disabled={!hasSelectedNode}
                      aria-label={batchApplyLabel}
                      icon={<FormatPainterOutlined />}
                      onClick={() => columnExtras?.onApplyNodeToEmptyRows?.(text)}
                    />
                  </span>
                </Tooltip>
              )}
              {errorMsg && (
                <Tooltip title={errorMsg}>
                  <ExclamationCircleFilled className="text-[14px] text-[var(--color-fail)]" />
                </Tooltip>
              )}
            </div>
          );
        };
        break;

      case 'group_select':
        column.render = (text: any, record: any, index: number) => {
          const errorMsg = record[`${name}_error`];
          const handleGroupChange = (val: number | number[] | undefined) => {
            const groupArray = Array.isArray(val) ? val : val ? [val] : [];
            handleChange(groupArray, record, index);
          };

          return (
            <div className="flex items-center gap-2">
              <div className="min-w-0 flex-1">
                <GroupTreeSelector
                  value={text}
                  onChange={handleGroupChange}
                  status={errorMsg ? 'error' : ''}
                  {...componentProps}
                />
              </div>
              {errorMsg && (
                <Tooltip title={errorMsg}>
                  <ExclamationCircleFilled className="text-[14px] text-[var(--color-fail)]" />
                </Tooltip>
              )}
            </div>
          );
        };
        break;

      case 'password':
        column.render = (text: any, record: any, index: number) => {
          const errorMsg = record[`${name}_error`];
          return (
            <div className="flex items-center gap-2">
              <Password
                value={text}
                clickToEdit={false}
                trimOuterWhitespace
                trimmedHintMode="tooltip"
                onChange={(value) => handleChange(value, record, index)}
                placeholder={componentProps.placeholder || label}
                status={errorMsg ? 'error' : ''}
                className="flex-1"
                {...componentProps}
              />
              {errorMsg && (
                <Tooltip title={errorMsg}>
                  <ExclamationCircleFilled className="text-[14px] text-[var(--color-fail)]" />
                </Tooltip>
              )}
            </div>
          );
        };
        break;

      case 'switch':
        column.render = (text: any, record: any, index: number) => (
          <div className="flex min-h-8 items-center">
            <Switch
              checked={Boolean(text)}
              onChange={(checked) => handleChange(checked, record, index)}
              {...componentProps}
            />
          </div>
        );
        break;

      default:
        column.render = (text: any) => text;
    }

    return column;
  };

  return {
    renderFormField,
    renderTableColumn
  };
};
