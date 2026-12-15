'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  Empty,
  Form,
  Input,
  message,
  Modal,
  Radio,
  Select,
  Switch,
  Table,
  Tooltip,
} from 'antd';
import {
  ApartmentOutlined,
  CheckCircleOutlined,
  DatabaseOutlined,
  DeleteOutlined,
  EditOutlined,
  HolderOutlined,
  PlusOutlined,
  ReloadOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';
import {
  DndContext,
  PointerSensor,
  KeyboardSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from '@dnd-kit/core';
import {
  SortableContext,
  arrayMove,
  useSortable,
  verticalListSortingStrategy,
  sortableKeyboardCoordinates,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import type {
  ConditionFieldOption,
  DatasourceItem,
  DynamicOptionsSource,
  InputControlConfig,
  InputOption,
  SourceRef,
} from '@/app/ops-analysis/types/dataSource';
import {
  conditionFieldFromDraft,
  draftFromConditionField,
  type ConditionFieldDraft,
} from '@/app/ops-analysis/utils/conditionFieldSource';
import { useDataSourceApi } from '@/app/ops-analysis/api/dataSource';
import {
  classifyOptionSource,
  extractDataSourceItems,
} from '@/app/ops-analysis/utils/paramInputConfigUtils';
import { useDebouncedOptionsQueryValues } from '@/app/ops-analysis/hooks/useDebouncedOptionsQueryValues';
import { isOptionsQueryTextEmpty } from '@/app/ops-analysis/utils/optionsQueryTextDebounce';
import {
  isOptionsQueryParamRef,
  normalizeOptionsQueryParamValue,
  collectOptionsQueryParamIssues,
  isRejectedQueryParams,
  normalizeQueryParamsForStorage,
  readableQueryPath,
  readableQueryToken,
  stableStringify,
} from '@/app/ops-analysis/utils/optionsQueryParamRefs';
import {
  formatOptionsQueryCandidateLabel,
  canonicalizeOptionsQueryRef,
  listOptionsQueryCandidates,
  resolveOptionsQueryChoice,
  type OptionsQueryEditorContext,
} from '@/app/ops-analysis/utils/optionsQueryCandidates';
import { createDataVariableId, type DataVariable } from '@/app/ops-analysis/utils/dataVariable';
import { useTranslation } from '@/utils/i18n';

interface StaticRow extends InputOption {
  uid: string;
}

interface QueryParamRow {
  uid: string;
  name: string;
  alias?: string;
  type?: string;
  mode: 'literal' | 'ref';
  literalText: string;
  literalRaw?: string | number | boolean | null;
  refName: string;
}

interface ConditionOptionDraft {
  uid: string;
  label: string;
  value: string;
}

interface ConditionFieldRow extends ConditionFieldDraft {
  uid: string;
  options: ConditionOptionDraft[];
}

const emptyConditionRow = (): ConditionFieldRow => ({
  uid: newId(),
  value: '',
  label: '',
  valueMode: 'input',
  options: [],
});

const conditionRowFromField = (field: ConditionFieldOption): ConditionFieldRow => {
  const draft = draftFromConditionField(field);
  return {
    uid: newId(),
    value: draft.value,
    label: draft.label,
    valueMode: draft.valueMode,
    options: draft.options.map((option) => ({ ...option, uid: newId() })),
  };
};

interface ParamInputConfigEditorProps {
  open: boolean;
  /** 条件过滤的字段来源。和字符串下拉共用数据源、取值列、显示列、查询参数。 */
  variant?: 'param' | 'conditionFields';
  value?: InputControlConfig;
  onConfirm: (value: InputControlConfig, resolvedOptions?: InputOption[]) => void;
  onCancel: () => void;
  excludeSourceIds?: number[];
  componentSwitchEnabled?: boolean;
  componentSwitchOwner?: { name: string; label: string };
  editingParamName?: string;
  /** 同名多行时，正在编辑的筛选 id。校验图用它做节点名。 */
  editingNodeId?: string;
  optionsQueryContext?: OptionsQueryEditorContext;
  /** 有数据变量时，控件类型多一项。选中后这个参数提交整列。 */
  dataVariables?: Array<{ id: string; name: string }>;
  /** 打开新建数据变量。保存后这条会出现在下拉里并被选中。 */
  onCreateDataVariable?: (variable: DataVariable) => void;
  /** 内置数据源只展示已有配置，确认不会写回。 */
  readOnly?: boolean;
}

interface SortableStaticTableRowProps extends React.HTMLAttributes<HTMLTableRowElement> {
  'data-row-key'?: string;
  dragDisabled?: boolean;
}

interface StaticDragHandleContextValue {
  attributes: Record<string, any>;
  listeners?: Record<string, any>;
  disabled: boolean;
}

const StaticDragHandleContext = React.createContext<StaticDragHandleContextValue | null>(null);

const CONTROL_TYPE_ICONS: Record<string, React.ReactNode> = {
  input: <EditOutlined aria-hidden />,
  select: <UnorderedListOutlined aria-hidden />,
  radio: <CheckCircleOutlined aria-hidden />,
  organization: <ApartmentOutlined aria-hidden />,
  dataVariable: <DatabaseOutlined aria-hidden />,
};

const newId = () => Math.random().toString(36).slice(2);
const createRow = (): StaticRow => ({ uid: newId(), label: '', value: '' });
const queryRowFromStored = (name: string, raw: unknown): QueryParamRow => {
  const normalized = normalizeOptionsQueryParamValue(raw);
  if (normalized.ok && isOptionsQueryParamRef(normalized.value)) {
    return {
      uid: newId(),
      name,
      mode: 'ref',
      literalText: '',
      refName: normalized.value.ref,
    };
  }
  const literal = normalized.ok ? normalized.value : '';
  return {
    uid: newId(),
    name,
    mode: 'literal',
    literalText: literal == null ? '' : String(literal),
    literalRaw: normalized.ok && !isOptionsQueryParamRef(normalized.value) ? normalized.value : undefined,
    refName: '',
  };
};

/** 只预填可保存的字面量。数组和日期范围不是查询入参字面量，留空让用户另填。 */
const declaredParamLiteral = (
  value: unknown,
): { literalText: string; literalRaw?: string | number | boolean } => {
  if (typeof value === 'number' || typeof value === 'boolean') {
    return { literalText: String(value), literalRaw: value };
  }
  if (typeof value === 'string' && value !== '') {
    return { literalText: value, literalRaw: value };
  }
  return { literalText: '' };
};

const rowLiteralPayload = (row: QueryParamRow): string | number | boolean | null | undefined => {
  if (row.literalText === '' && row.literalRaw === undefined) return undefined;
  if (row.literalRaw !== undefined && String(row.literalRaw ?? '') === row.literalText) {
    return row.literalRaw;
  }
  return row.literalText;
};

const queryParamAliasText = (alias?: string) => alias?.trim() || '—';

interface FieldOption {
  label: string;
  value: string;
}

const DynamicFieldSelect: React.FC<{
  id?: string;
  value?: string;
  onChange?: (value: string) => void;
  options: FieldOption[];
  allowCustom: boolean;
  placeholder: string;
}> = ({
  value,
  onChange,
  options,
  allowCustom,
  placeholder,
  ...rest
}) => {
  const [search, setSearch] = useState('');
  const typed = search.trim();
  const selectOptions = allowCustom && typed && !options.some((item) => item.value === typed)
    ? [{ label: typed, value: typed }, ...options]
    : options;

  return (
    <Select
      {...rest}
      showSearch={allowCustom}
      value={value}
      placeholder={placeholder}
      options={selectOptions}
      optionFilterProp="label"
      filterOption={allowCustom
        ? (input, option) => {
          const needle = input.trim().toLowerCase();
          if (!needle) return true;
          const label = String(option?.label ?? '').toLowerCase();
          const optionValue = String(option?.value ?? '').toLowerCase();
          return label.includes(needle) || optionValue.includes(needle);
        }
        : undefined}
      onSearch={allowCustom ? setSearch : undefined}
      onInputKeyDown={(event) => {
        if (!allowCustom || event.key !== 'Enter') return;
        const typedValue = search.trim();
        if (!typedValue) return;
        event.preventDefault();
        setSearch('');
        onChange?.(typedValue);
      }}
      onChange={(next: string) => {
        setSearch('');
        onChange?.(next);
      }}
    />
  );
};

/** 引用下拉弹出层高度。选项多时在层内滚动，不把表单撑高。 */
const OPTIONS_QUERY_REF_LIST_HEIGHT = 256;

/** 校验提示用显示名。没有显示名时去掉 `__string` 和摘要 id，避免把内部 id 链直接给用户。 */
export const optionsQueryIssueLabels = (
  context?: OptionsQueryEditorContext,
): Map<string, string> => {
  const labels = new Map<string, string>();
  const put = (id?: string, label?: string) => {
    const text = label?.trim();
    if (!id || !text) return;
    labels.set(id, text);
  };
  (context?.componentParams ?? []).forEach((param) => put(param.name, param.label));
  const filters = context?.globalFilters ?? [];
  filters.forEach((filter) => put(filter.id, filter.label));
  const namesByKey = new Map<string, Set<string>>();
  filters.forEach((filter) => {
    const text = filter.label?.trim();
    if (!filter.key || !text) return;
    const names = namesByKey.get(filter.key) ?? new Set<string>();
    names.add(text);
    namesByKey.set(filter.key, names);
  });
  namesByKey.forEach((names, key) => {
    if (names.size === 1) put(key, [...names][0]);
  });
  put(context?.self.id, context?.self.label);
  put(context?.self.key, context?.self.label);
  return labels;
};

export const describeQueryIssue = (
  t: (key: string, _default?: string, values?: Record<string, string>) => string,
  issue: { code: string; param?: string; name?: string; ref?: string; path?: string[] },
  labels?: ReadonlyMap<string, string>,
) => {
  const ref = readableQueryToken(issue.ref || '', labels);
  const path = readableQueryPath(issue.path, labels);
  if (issue.code === 'concat') return t('paramInput.dynamic.concatRejected');
  if (issue.code === 'self') return t('paramInput.dynamic.selfRef');
  if (issue.code === 'missing') {
    return t('paramInput.dynamic.missingRef', undefined, { ref });
  }
  if (issue.code === 'type') {
    return t('paramInput.dynamic.unbindableRef', undefined, { ref });
  }
  if (issue.code === 'ambiguous') return t('paramInput.dynamic.ambiguousRef');
  if (issue.code === 'cycle') return t('paramInput.dynamic.cycle', undefined, { path });
  if (issue.code === 'depth') return t('paramInput.dynamic.depth', undefined, { path });
  return t('paramInput.dynamic.invalidValue');
};
const SortableStaticTableRow: React.FC<SortableStaticTableRowProps> = ({
  dragDisabled = false,
  ...props
}) => {
  const {
    attributes,
    listeners,
    setNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({
    id: String(props['data-row-key'] ?? 'static-measure-row'),
    disabled: dragDisabled,
  });

  const style: React.CSSProperties = {
    ...props.style,
    transform: CSS.Transform.toString(transform),
    transition,
    ...(isDragging
      ? { position: 'relative', zIndex: 9999, background: 'var(--color-fill-1)' }
      : {}),
  };
  const contextValue = useMemo(
    () => ({ attributes, listeners, disabled: dragDisabled }),
    [attributes, listeners, dragDisabled],
  );

  return (
    <StaticDragHandleContext.Provider value={contextValue}>
      <tr {...props} ref={setNodeRef} style={style} />
    </StaticDragHandleContext.Provider>
  );
};

const StaticDragHandle: React.FC<{ label: string }> = ({ label }) => {
  const context = React.useContext(StaticDragHandleContext);
  if (!context || context.disabled) {
    return (
      <HolderOutlined
        aria-label={label}
        aria-disabled="true"
        className="cursor-not-allowed text-(--color-text-4)"
      />
    );
  }
  return (
    <HolderOutlined
      {...context.attributes}
      {...context.listeners}
      aria-label={label}
      className="cursor-grab touch-none text-(--color-text-3)"
    />
  );
};

const EditorSection: React.FC<{
  title?: string;
  divided?: boolean;
  children: React.ReactNode;
}> = ({ title, divided = false, children }) => {
  if (!title) return <>{children}</>;
  return (
    <section className={divided ? 'mt-1 border-t border-(--color-border-2) pt-4' : undefined}>
      <div className="mb-2 flex items-center gap-2 text-sm font-semibold leading-6 text-(--color-text-1)">
        <span className="h-4 w-[3px] shrink-0 rounded-full bg-(--color-primary)" aria-hidden />
        {title}
      </div>
      {children}
    </section>
  );
};

const AlignedControl: React.FC<{
  value?: unknown;
  onChange?: unknown;
  children: React.ReactNode;
}> = ({ children }) => (
  <div className="flex w-full items-center gap-2">{children}</div>
);

const ToggleRow: React.FC<{
  title: string;
  checked: boolean;
  disabled?: boolean;
  disabledReason?: string;
  alignClassName: string;
  onChange: (checked: boolean) => void;
}> = ({ title, checked, disabled, disabledReason, alignClassName, onChange }) => {
  const toggle = (
    <Switch
      aria-label={title}
      checked={checked}
      disabled={disabled}
      onChange={onChange}
    />
  );
  return (
    <Form.Item label={title} className={alignClassName}>
      {disabledReason ? (
        <Tooltip title={disabledReason}>
          <span className="inline-flex">{toggle}</span>
        </Tooltip>
      ) : toggle}
    </Form.Item>
  );
};

export const ParamInputConfigEditor: React.FC<ParamInputConfigEditorProps> = ({
  open,
  variant = 'param',
  value,
  onConfirm,
  onCancel,
  excludeSourceIds = [],
  componentSwitchEnabled = false,
  componentSwitchOwner,
  editingParamName,
  editingNodeId,
  optionsQueryContext,
  dataVariables,
  onCreateDataVariable,
  readOnly = false,
}) => {
  const { t } = useTranslation();
  const { getDataSourceList, getSourceDataByApiId, resolveOptionSource } = useDataSourceApi();
  const [form] = Form.useForm();
  const [control, setControl] = useState<InputControlConfig['control']>('input');
  const [dataVariableId, setDataVariableId] = useState<string | undefined>();
  const [variableSelectOpen, setVariableSelectOpen] = useState(false);
  const [listedVariables, setListedVariables] = useState(dataVariables ?? []);
  const pendingVariableIdRef = useRef<string | null>(null);
  useEffect(() => {
    setListedVariables(dataVariables ?? []);
    const pending = pendingVariableIdRef.current;
    if (!pending) return;
    const created = (dataVariables ?? []).find((item) => item.id === pending && item.name);
    if (!created) return;
    pendingVariableIdRef.current = null;
    setDataVariableId(created.id);
  }, [dataVariables]);
  const [picker, setPicker] = useState<'dropdown' | 'table'>('dropdown');
  const [componentSwitch, setComponentSwitch] = useState(false);
  const [multiple, setMultiple] = useState(false);
  const isOptionsControl = control === 'select' || control === 'radio';
  const editingConditionFields = variant === 'conditionFields' || value?.control === 'conditionFilter';
  const [sourceType, setSourceType] = useState<'static' | 'dynamic'>('static');
  const [conditionRows, setConditionRows] = useState<ConditionFieldRow[]>([emptyConditionRow()]);
  const [externalSourceRef, setExternalSourceRef] = useState<SourceRef | undefined>();
  const [staticRows, setStaticRows] = useState<StaticRow[]>([createRow()]);
  const [dataSourceList, setDataSourceList] = useState<DatasourceItem[]>([]);
  const [dsLoading, setDsLoading] = useState(false);
  const [dynamicSourceId, setDynamicSourceId] = useState<number | undefined>();
  const [legacyIssue, setLegacyIssue] = useState<'ambiguous' | 'missing' | 'forbidden' | 'unavailable' | null>(null);
  const [dynamicValueField, setDynamicValueField] = useState<string | undefined>();
  const [dynamicLabelField, setDynamicLabelField] = useState<string | undefined>();
  const [dynamicPreview, setDynamicPreview] = useState<Record<string, unknown>[]>([]);
  const [previewFieldKeys, setPreviewFieldKeys] = useState<string[]>([]);
  const [dynamicPreviewLoading, setDynamicPreviewLoading] = useState(false);
  const [queryParamRows, setQueryParamRows] = useState<QueryParamRow[]>([]);
  const previewRequestIdRef = useRef(0);
  const staticSensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    }),
  );

  useEffect(() => {
    if (!open) return;
    if (!value) {
      setControl('input');
      setDataVariableId(undefined);
      setPicker('dropdown');
      setComponentSwitch(false);
      setMultiple(false);
      setSourceType('static');
      setStaticRows([createRow()]);
      setDynamicSourceId(undefined);
      setDynamicValueField(undefined);
      setDynamicLabelField(undefined);
      setDynamicPreview([]);
      setPreviewFieldKeys([]);
      setQueryParamRows([]);
      setConditionRows([emptyConditionRow()]);
      setExternalSourceRef(undefined);
      form.resetFields(['dynamicSourceId', 'dynamicValueField', 'dynamicLabelField']);
      return;
    }

    setControl(value.control);
    setDataVariableId(value.control === 'dataVariable' ? value.dataVariableId : undefined);
    setPicker(value.control === 'select' && value.picker === 'table' ? 'table' : 'dropdown');
    setComponentSwitch(
      (value.control === 'select' || value.control === 'radio')
        && Boolean(value.componentSwitch),
    );
    setMultiple(
      value.control === 'select' ? Boolean(value.multiple) : false,
    );
    if (value.control === 'conditionFilter') {
      const fields = value.fields;
      const dynamic = fields.kind === 'dynamic' && fields.valueField && fields.labelField ? fields : null;
      const sourceRef = dynamic?.sourceRef;
      const valueField = dynamic?.valueField;
      const labelField = dynamic?.labelField;
      const queryParams = dynamic?.queryParams;
      if (dynamic?.sourceId && valueField && labelField) {
        setSourceType('dynamic');
        setExternalSourceRef(undefined);
        setLegacyIssue(null);
        setDynamicSourceId(dynamic.sourceId);
        setDynamicValueField(valueField);
        setDynamicLabelField(labelField);
        setQueryParamRows(Object.entries(queryParams ?? {}).map(([name, raw]) => queryRowFromStored(name, raw)));
        setDynamicPreview([]);
        setPreviewFieldKeys([]);
        setConditionRows([emptyConditionRow()]);
        form.setFieldsValue({
          dynamicSourceId: dynamic.sourceId,
          dynamicValueField: valueField,
          dynamicLabelField: labelField,
        });
        return;
      }
      if (sourceRef && valueField && labelField) {
        setSourceType('dynamic');
        setExternalSourceRef(sourceRef);
        setLegacyIssue(null);
        setDynamicSourceId(undefined);
        setDynamicValueField(valueField);
        setDynamicLabelField(labelField);
        setQueryParamRows(Object.entries(queryParams ?? {}).map(([name, raw]) => queryRowFromStored(name, raw)));
        setDynamicPreview([]);
        setPreviewFieldKeys([]);
        setConditionRows([emptyConditionRow()]);
        form.setFieldsValue({
          dynamicSourceId: undefined,
          dynamicValueField: valueField,
          dynamicLabelField: labelField,
        });
        return;
      }
      const items = fields.kind === 'static' ? fields.items || [] : [];
      setSourceType('static');
      setConditionRows(items.length > 0 ? items.map(conditionRowFromField) : [emptyConditionRow()]);
      setExternalSourceRef(undefined);
      setDynamicSourceId(undefined);
      setDynamicValueField(undefined);
      setDynamicLabelField(undefined);
      setDynamicPreview([]);
      setPreviewFieldKeys([]);
      setQueryParamRows([]);
      form.resetFields(['dynamicSourceId', 'dynamicValueField', 'dynamicLabelField']);
      return;
    }
    if (
      value.control === 'input'
      || value.control === 'organization'
      || value.control === 'dataVariable'
    ) {
      setSourceType('static');
      setStaticRows([createRow()]);
      setConditionRows([emptyConditionRow()]);
      setExternalSourceRef(undefined);
      setDynamicSourceId(undefined);
      setDynamicValueField(undefined);
      setDynamicLabelField(undefined);
      setDynamicPreview([]);
      setPreviewFieldKeys([]);
      setQueryParamRows([]);
      form.resetFields(['dynamicSourceId', 'dynamicValueField', 'dynamicLabelField']);
      return;
    }

    if (value.optionsSource.type === 'static') {
      setSourceType('static');
      setStaticRows(
        value.optionsSource.staticItems.length > 0
          ? value.optionsSource.staticItems.map((item) => ({ ...item, uid: newId() }))
          : [createRow()],
      );
      setDynamicSourceId(undefined);
      setDynamicValueField(undefined);
      setDynamicLabelField(undefined);
      setDynamicPreview([]);
      setPreviewFieldKeys([]);
      setQueryParamRows([]);
      form.resetFields(['dynamicSourceId', 'dynamicValueField', 'dynamicLabelField']);
      return;
    }

    const initialSourceId = typeof value.optionsSource.sourceId === 'number'
      ? value.optionsSource.sourceId
      : undefined;
    setLegacyIssue(null);
    setSourceType('dynamic');
    setDynamicSourceId(initialSourceId);
    setDynamicValueField(value.optionsSource.valueField);
    setDynamicLabelField(value.optionsSource.labelField);
    setQueryParamRows(
      Object.entries(value.optionsSource.queryParams ?? {}).map(([name, raw]) => queryRowFromStored(name, raw)),
    );
    setDynamicPreview([]);
    setPreviewFieldKeys([]);
    form.setFieldsValue({
      dynamicSourceId: initialSourceId,
      dynamicValueField: value.optionsSource.valueField,
      dynamicLabelField: value.optionsSource.labelField,
    });
  }, [form, open, value]);

  const filteredDataSourceList = useMemo(() => {
    if (excludeSourceIds.length === 0) return dataSourceList;
    return dataSourceList.filter((item) => !excludeSourceIds.includes(item.id));
  }, [dataSourceList, excludeSourceIds]);

  const selectedDataSource = useMemo(
    () => dataSourceList.find((item) => item.id === dynamicSourceId),
    [dataSourceList, dynamicSourceId],
  );

  useEffect(() => {
    if (!open || sourceType !== 'dynamic' || !selectedDataSource) return;
    if (!Array.isArray(selectedDataSource.params)) return;
    const declared = selectedDataSource.params.filter((param) => param.name);
    setQueryParamRows((prev) => declared.map((param) => {
      const existing = prev.find((row) => row.name === param.name);
      if (existing) {
        return { ...existing, alias: param.alias_name, type: param.type };
      }
      const literal = declaredParamLiteral(param.value);
      return {
        uid: newId(),
        name: param.name,
        alias: param.alias_name,
        type: param.type,
        mode: 'literal' as const,
        literalText: literal.literalText,
        literalRaw: literal.literalRaw,
        refName: '',
      };
    }));
  }, [open, selectedDataSource, sourceType]);

  const hasFieldSchema = (selectedDataSource?.field_schema?.length ?? 0) > 0;

  const availableFields = useMemo(() => {
    const options: FieldOption[] = [];
    const seen = new Set<string>();
    const push = (fieldValue: string, label: string) => {
      if (!fieldValue || seen.has(fieldValue)) return;
      seen.add(fieldValue);
      options.push({ label, value: fieldValue });
    };
    (selectedDataSource?.field_schema || []).forEach((field) => {
      push(field.key, field.title ? `${field.title}（${field.key}）` : field.key);
    });
    previewFieldKeys.forEach((key) => push(key, key));
    if (dynamicValueField) push(dynamicValueField, dynamicValueField);
    if (dynamicLabelField) push(dynamicLabelField, dynamicLabelField);
    return options;
  }, [dynamicLabelField, dynamicValueField, previewFieldKeys, selectedDataSource?.field_schema]);

  const dynamicPreviewColumns = useMemo(() => {
    const first = dynamicPreview[0];
    const fieldKeys = first
      ? Object.keys(first)
      : (selectedDataSource?.field_schema || []).map((field) => field.key);
    const uniqueFieldKeys = Array.from(new Set(fieldKeys));

    return uniqueFieldKeys.map((fieldKey) => ({
      title:
        availableFields.find((field) => field.value === fieldKey)?.label ||
        fieldKey,
      dataIndex: fieldKey,
      key: fieldKey,
      width: 160,
      ellipsis: true,
      render: (text: unknown) => String(text ?? ''),
    }));
  }, [availableFields, dynamicPreview, selectedDataSource?.field_schema]);

  const staticRowIds = useMemo(
    () => staticRows.map((row) => row.uid),
    [staticRows],
  );

  useEffect(() => {
    if (!open || sourceType !== 'dynamic' || (!isOptionsControl && !editingConditionFields)) return;
    setDsLoading(true);
    getDataSourceList({ page_size: -1 })
      .then((response) => {
        const items = Array.isArray(response) ? response : response?.items || [];
        setDataSourceList(items as DatasourceItem[]);
      })
      .catch((error: Error) => {
        message.error(error.message || t('paramInput.dynamic.loadDataSourceFailed'));
      })
      .finally(() => setDsLoading(false));
  }, [control, editingConditionFields, getDataSourceList, open, sourceType, t]);

  useEffect(() => {
    if (
      !open ||
      control === 'input' ||
      control === 'organization' ||
      sourceType !== 'dynamic' ||
      dynamicSourceId ||
      !value ||
      value.control === 'input' ||
      value.control === 'organization' ||
      value.control === 'conditionFilter' ||
      value.control === 'dataVariable' ||
      value.optionsSource.type !== 'dynamic' ||
      !value.optionsSource.sourceRef ||
      dataSourceList.length === 0
    ) {
      return;
    }

    let cancelled = false;
    const apply = (classified: { status: string; id?: number }) => {
      if (cancelled) return;
      if (classified.status === 'resolved' && typeof classified.id === 'number') {
        setDynamicSourceId(classified.id);
        form.setFieldValue('dynamicSourceId', classified.id);
        setLegacyIssue(null);
        return;
      }
      if (classified.status === 'unavailable') {
        setLegacyIssue('unavailable');
        return;
      }
      setLegacyIssue(
        classified.status === 'missing'
          ? 'missing'
          : classified.status === 'forbidden'
            ? 'forbidden'
            : 'ambiguous',
      );
    };
    const source = value.optionsSource;
    // 数字 sourceId 只由解析结果决定。本地目录把任意数字都当成已解析，会把缺失/无权提示清掉。
    if (typeof source.sourceId === 'number') return undefined;
    if (resolveOptionSource) {
      resolveOptionSource({
        builtinKey: source.builtinKey,
        sourceRef: source.sourceRef.value,
      }).then((result) => {
        if (result?.status === 'resolved' && typeof result.id === 'number') {
          apply({ status: 'resolved', id: result.id });
          return;
        }
        if (result?.status === 'ambiguous' || result?.status === 'missing' || result?.status === 'forbidden') {
          apply({ status: result.status });
          return;
        }
        apply({ status: 'unavailable' });
      }).catch(() => {
        apply({ status: 'unavailable' });
      });
      return () => {
        cancelled = true;
      };
    }
    apply(classifyOptionSource(source, dataSourceList));
    return undefined;
  }, [control, dataSourceList, dynamicSourceId, form, open, resolveOptionSource, sourceType, value]);

  useEffect(() => {
    if (!open || sourceType !== 'dynamic' || dynamicSourceId || !externalSourceRef || dataSourceList.length === 0) {
      return;
    }
    let cancelled = false;
    const apply = (classified: { status: string; id?: number }) => {
      if (cancelled) return;
      if (classified.status === 'resolved' && typeof classified.id === 'number') {
        setDynamicSourceId(classified.id);
        setLegacyIssue(null);
        form.setFieldValue('dynamicSourceId', classified.id);
        return;
      }
      if (classified.status === 'unavailable') {
        setLegacyIssue('unavailable');
        return;
      }
      setLegacyIssue(
        classified.status === 'missing'
          ? 'missing'
          : classified.status === 'forbidden'
            ? 'forbidden'
            : 'ambiguous',
      );
    };
    if (resolveOptionSource) {
      resolveOptionSource({ sourceRef: externalSourceRef.value }).then((result) => {
        if (result?.status === 'resolved' && typeof result.id === 'number') {
          apply({ status: 'resolved', id: result.id });
          return;
        }
        if (result?.status === 'ambiguous' || result?.status === 'missing' || result?.status === 'forbidden') {
          apply({ status: result.status });
          return;
        }
        apply({ status: 'unavailable' });
      }).catch(() => {
        apply({ status: 'unavailable' });
      });
      return () => {
        cancelled = true;
      };
    }
    apply(classifyOptionSource({ sourceRef: externalSourceRef }, dataSourceList));
    return undefined;
  }, [
    dataSourceList,
    dynamicSourceId,
    externalSourceRef,
    form,
    open,
    resolveOptionSource,
    sourceType,
  ]);

  useEffect(() => {
    if (
      !open
      || !resolveOptionSource
      || !value
      || value.control === 'input'
      || value.control === 'organization'
      || value.control === 'conditionFilter'
      || value.control === 'dataVariable'
      || value.optionsSource.type !== 'dynamic'
    ) {
      return;
    }
    const optionsSource = value.optionsSource;
    const sourceId = optionsSource.sourceId;
    if (typeof sourceId !== 'number') return;
    let cancelled = false;
    resolveOptionSource({
      sourceId,
      builtinKey: optionsSource.builtinKey,
      sourceRef: optionsSource.sourceRef?.value,
    }).then((result) => {
      if (cancelled) return;
      if (result?.status === 'resolved' && typeof result.id === 'number') {
        if (result.id !== sourceId) {
          setDynamicSourceId(result.id);
          form.setFieldValue('dynamicSourceId', result.id);
          setLegacyIssue(null);
        }
        return;
      }
      if (result?.status !== 'forbidden' && result?.status !== 'missing' && result?.status !== 'ambiguous') {
        setLegacyIssue('unavailable');
        return;
      }
      setDynamicSourceId(undefined);
      form.setFieldValue('dynamicSourceId', undefined);
      setLegacyIssue(result.status === 'missing' ? 'missing' : result.status === 'forbidden' ? 'forbidden' : 'ambiguous');
    }).catch(() => {
      if (cancelled) return;
      setLegacyIssue('unavailable');
    });
    return () => {
      cancelled = true;
    };
  }, [form, open, resolveOptionSource, value]);

  const fetchDynamicPreview = useCallback((sourceId: number, params: Record<string, unknown> = {}) => {
    const requestId = ++previewRequestIdRef.current;
    setDynamicPreviewLoading(true);
    return getSourceDataByApiId(sourceId, params)
      .then(({ data }) => {
        if (requestId !== previewRequestIdRef.current) return;
        const items = extractDataSourceItems(data).slice(0, 5);
        setDynamicPreview(extractDataSourceItems(data).slice(0, 5));
        setPreviewFieldKeys((prev) => {
          const next = new Set(prev);
          items.forEach((item) => {
            if (!item || typeof item !== 'object' || Array.isArray(item)) return;
            Object.keys(item).forEach((key) => next.add(key));
          });
          return Array.from(next);
        });
      })
      .catch((error: any) => {
        if (requestId !== previewRequestIdRef.current) return;
        // 失败只收起样本。已选字段和已发现列名保留。
        setDynamicPreview([]);
        message.error(
          error?.response?.data?.message ||
          error?.message ||
          t('paramInput.dynamic.testFailed'),
        );
      })
      .finally(() => {
        if (requestId === previewRequestIdRef.current) setDynamicPreviewLoading(false);
      });
  }, [getSourceDataByApiId, t]);

  const literalDraft = useMemo(() => {
    const values: Record<string, unknown> = {};
    queryParamRows.forEach((row) => {
      if (row.mode !== 'literal') return;
      const payload = rowLiteralPayload(row);
      values[row.uid] = payload == null || payload === '' ? '' : payload;
    });
    return values;
  }, [queryParamRows]);
  const literalKeys = useMemo(
    () => queryParamRows.filter((row) => row.mode === 'literal').map((row) => row.uid),
    [queryParamRows],
  );
  // 输入框仍绑 queryParamRows。自动预览只看防抖后的固定值。
  const debouncedLiterals = useDebouncedOptionsQueryValues(literalDraft, literalKeys);
  const debouncedLiteralKey = stableStringify(debouncedLiterals);
  const previewStructureKey = queryParamRows
    .map((row) => `${row.uid}\0${row.name}\0${row.mode}`)
    .join('\n');
  const queryParamRowsRef = useRef(queryParamRows);
  const debouncedLiteralsRef = useRef(debouncedLiterals);
  const previousLiteralsRef = useRef<Record<string, unknown>>({});
  const fetchDynamicPreviewRef = useRef(fetchDynamicPreview);
  const lastAutoPreviewKeyRef = useRef('');
  queryParamRowsRef.current = queryParamRows;
  debouncedLiteralsRef.current = debouncedLiterals;
  fetchDynamicPreviewRef.current = fetchDynamicPreview;

  useEffect(() => {
    if (!open || !isOptionsControl || sourceType !== 'dynamic' || !dynamicSourceId) {
      return;
    }
    if (!selectedDataSource || selectedDataSource.id !== dynamicSourceId) return;
    const hasDeclaredParams = Array.isArray(selectedDataSource.params)
      && selectedDataSource.params.some((param) => Boolean(param.name));

    if (!hasDeclaredParams) {
      const undeclaredKey = `undeclared:${dynamicSourceId}`;
      if (lastAutoPreviewKeyRef.current === undeclaredKey) return;
      lastAutoPreviewKeyRef.current = undeclaredKey;
      void fetchDynamicPreviewRef.current(dynamicSourceId);
      return;
    }

    const rows = queryParamRowsRef.current;
    const literals = debouncedLiteralsRef.current;
    const previous = previousLiteralsRef.current;
    const cleared = Object.keys(previous).some((uid) => (
      !isOptionsQueryTextEmpty(previous[uid]) && isOptionsQueryTextEmpty(literals[uid])
    ));
    previousLiteralsRef.current = literals;

    if (rows.length === 0 || rows.some((row) => row.mode !== 'literal')) return;

    const params: Record<string, unknown> = {};
    const ready = rows.every((row) => {
      const name = row.name.trim();
      if (!name) return false;
      const literal = literals[row.uid];
      if (isOptionsQueryTextEmpty(literal)) return false;
      params[name] = literal;
      return true;
    });
    if (!ready) {
      lastAutoPreviewKeyRef.current = '';
      // 用户清空固定值时立刻丢掉在途预览；声明参数补进来的空行不算清空。
      if (cleared) {
        previewRequestIdRef.current += 1;
        setDynamicPreviewLoading(false);
      }
      return;
    }
    const previewKey = `${dynamicSourceId}:${stableStringify(params)}`;
    if (lastAutoPreviewKeyRef.current === previewKey) return;
    lastAutoPreviewKeyRef.current = previewKey;
    void fetchDynamicPreviewRef.current(dynamicSourceId, params);
  }, [
    debouncedLiteralKey,
    dynamicSourceId,
    isOptionsControl,
    open,
    previewStructureKey,
    selectedDataSource,
    sourceType,
  ]);

  const handleStaticChange = (
    uid: string,
    field: 'label' | 'value',
    nextValue: string,
  ) => {
    setStaticRows((prev) =>
      prev.map((row) =>
        row.uid === uid
          ? {
            ...row,
            [field]: nextValue,
          }
          : row,
      ),
    );
  };

  const handleAddStaticRow = () => {
    setStaticRows((prev) => [...prev, createRow()]);
  };

  const handleRemoveStaticRow = (uid: string) => {
    setStaticRows((prev) => prev.filter((row) => row.uid !== uid));
  };

  const handleStaticDragEnd = (event: DragEndEvent) => {
    if (readOnly) return;
    const { active, over } = event;
    if (!over || active.id === over.id) return;

    setStaticRows((prev) => {
      const oldIndex = prev.findIndex((row) => row.uid === active.id);
      const newIndex = prev.findIndex((row) => row.uid === over.id);
      return arrayMove(prev, oldIndex, newIndex);
    });
  };

  const buildOptionControlExtras = (): Pick<
    Extract<InputControlConfig, { control: 'select' | 'radio' }>,
    'multiple' | 'maxCount' | 'picker'
  > => {
    const current = value && (value.control === 'select' || value.control === 'radio')
      ? value
      : undefined;
    return {
      ...(control === 'select' && multiple
        ? { multiple: true as const, maxCount: current?.maxCount }
        : {}),
      ...(control === 'select' && picker === 'table' ? { picker: 'table' as const } : {}),
    };
  };

  const handleConfirm = async () => {
    if (editingConditionFields && sourceType === 'static') {
      const blank = (row: ConditionFieldRow) => (
        !row.value.trim()
        && !row.label.trim()
        && row.options.every((option) => !option.value.trim() && !option.label.trim())
      );
      const touched = conditionRows.filter((row) => !blank(row));
      if (touched.length === 0) {
        message.warning(t('paramInput.conditionFields.emptyError'));
        return;
      }
      for (const row of touched) {
        if (!row.value.trim() || !row.label.trim()) {
          message.warning(t('paramInput.conditionFields.emptyError'));
          return;
        }
        if (row.valueMode === 'options') {
          const options = row.options.filter((option) => option.value.trim() && option.label.trim());
          if (options.length === 0) {
            message.warning(t('paramInput.conditionFields.optionEmpty'));
            return;
          }
          if (new Set(options.map((option) => option.value.trim())).size !== options.length) {
            message.warning(t('paramInput.static.duplicateValueError'));
            return;
          }
        }
      }
      const fieldValues = touched.map((row) => row.value.trim());
      if (new Set(fieldValues).size !== fieldValues.length) {
        message.warning(t('paramInput.static.duplicateValueError'));
        return;
      }
      const items = touched.flatMap((row) => {
        const field = conditionFieldFromDraft({
          value: row.value,
          label: row.label,
          valueMode: row.valueMode,
          options: row.options.map((option) => ({ label: option.label, value: option.value })),
        });
        return field ? [field] : [];
      });
      onConfirm({ control: 'conditionFilter', fields: { kind: 'static', items } });
      return;
    }
    if (!editingConditionFields && control === 'dataVariable') {
      if (!dataVariableId) {
        message.warning(t('dataVariable.selectVariable'));
        return;
      }
      onConfirm({ control: 'dataVariable', dataVariableId });
      return;
    }
    if (!editingConditionFields && control === 'input') {
      onConfirm({ control: 'input' });
      return;
    }
    if (!editingConditionFields && control === 'organization') {
      onConfirm({ control: 'organization' });
      return;
    }
    if (!editingConditionFields && control !== 'select' && control !== 'radio') {
      onConfirm({ control: 'input' });
      return;
    }

    if (!editingConditionFields && sourceType === 'static') {
      const staticItems = staticRows
        .filter((row) => String(row.value).trim() !== '' && row.label.trim() !== '')
        .map(({ label, value }) => ({ label: label.trim(), value }));

      if (staticItems.length === 0) {
        message.warning(t('paramInput.static.emptyError'));
        return;
      }

      const values = new Set(staticItems.map((item) => String(item.value)));
      if (values.size !== staticItems.length) {
        message.warning(t('paramInput.static.duplicateValueError'));
        return;
      }
      if (control !== 'select' && control !== 'radio') {
        return;
      }

      onConfirm(
        {
          control,
          componentSwitch: componentSwitch ? true : undefined,
          ...buildOptionControlExtras(),
          optionsSource: {
            type: 'static',
            staticItems,
          },
        },
        staticItems,
      );
      return;
    }

    let dynamicValues: {
      dynamicSourceId: number;
      dynamicValueField: string;
      dynamicLabelField: string;
    };
    try {
      dynamicValues = await form.validateFields([
        'dynamicSourceId',
        'dynamicValueField',
        'dynamicLabelField',
      ]);
    } catch {
      return;
    }

    const selectedSource = dataSourceList.find(
      (item) => item.id === dynamicValues.dynamicSourceId,
    );
    const sourceBinding = {
      sourceId: dynamicValues.dynamicSourceId,
      ...(selectedSource?.build_in_key ? { builtinKey: selectedSource.build_in_key } : {}),
      sourceSnapshot: {
        name: selectedSource?.name || '',
        restApi: selectedSource?.rest_api || '',
      },
    };
    if (queryParamRows.some((row) => row.name.trim() && row.mode === 'ref' && !row.refName.trim())) {
      message.error(t('paramInput.dynamic.refRequired'));
      return;
    }
    const draftParams: Record<string, unknown> = {};
    queryParamRows.forEach((row) => {
      const name = row.name.trim();
      if (!name) return;
      if (row.mode === 'ref') {
        draftParams[name] = {
          ref: canonicalizeOptionsQueryRef(row.refName.trim(), optionsQueryContext),
        };
        return;
      }
      const literal = rowLiteralPayload(row);
      if (literal === undefined) return;
      draftParams[name] = literal;
    });
    const storedParams = normalizeQueryParamsForStorage(draftParams);
    const scope = optionsQueryContext?.scope ?? 'component';
    const paramName = editingParamName || optionsQueryContext?.self.key || 'current';
    const nodeName = scope === 'globalFilter'
      ? (optionsQueryContext?.self.id || editingNodeId || paramName)
      : (editingParamName || optionsQueryContext?.self.key || 'current');
    const selfAlias = scope === 'globalFilter' ? (optionsQueryContext?.self.key || paramName) : undefined;
    const otherFilters = (optionsQueryContext?.globalFilters ?? []).filter((filter) => (
      filter.id && filter.id !== nodeName && filter.id !== optionsQueryContext?.self.id
    ));
    const otherParams = scope === 'component'
      ? (optionsQueryContext?.componentParams ?? []).filter((param) => param.name && param.name !== nodeName)
      : [];
    // 本卡组件参名含正在编辑的 self。这些 key 不再作全局筛别名，避免 self 与筛别名被看成两条。
    const componentParamNames = new Set<string>();
    if (scope === 'component') {
      (optionsQueryContext?.componentParams ?? []).forEach((param) => {
        if (param.name) componentParamNames.add(param.name);
      });
      if (nodeName) componentParamNames.add(nodeName);
      if (optionsQueryContext?.self.key) componentParamNames.add(optionsQueryContext.self.key);
    }
    const issues = collectOptionsQueryParamIssues(
      [
        ...otherFilters.map((filter) => ({
          name: filter.id,
          aliases: filter.key && filter.key !== filter.id && !componentParamNames.has(filter.key)
            ? [filter.key]
            : undefined,
          queryParams: filter.queryParams,
        })),
        ...otherParams.map((param) => ({
          name: param.name,
          queryParams: param.queryParams,
        })),
        {
          name: nodeName,
          aliases: selfAlias && selfAlias !== nodeName ? [selfAlias] : undefined,
          queryParams: draftParams,
        },
      ],
      [
        { name: nodeName },
        ...(selfAlias && selfAlias !== nodeName ? [{ name: selfAlias }] : []),
        ...otherFilters.flatMap((filter) => [
          { name: filter.id, type: filter.type },
          ...(filter.key ? [{ name: filter.key, type: filter.type }] : []),
        ]),
        ...otherParams.map((param) => ({ name: param.name, type: param.type })),
      ],
    );
    if (issues.length > 0 || isRejectedQueryParams(storedParams)) {
      const labels = optionsQueryIssueLabels(optionsQueryContext);
      const parts = issues.map((issue) => describeQueryIssue(t, issue, labels));
      if (isRejectedQueryParams(storedParams)) {
        const storedText = describeQueryIssue(t, storedParams.issue, labels);
        if (!parts.includes(storedText)) parts.unshift(storedText);
      }
      message.error(parts.join('；'));
      return;
    }

    const optionsSource: DynamicOptionsSource = {
      type: 'dynamic',
      ...sourceBinding,
      valueField: dynamicValues.dynamicValueField,
      labelField: dynamicValues.dynamicLabelField,
      ...(storedParams.queryParams ? { queryParams: storedParams.queryParams } : {}),
    };

    if (editingConditionFields) {
      onConfirm({
        control: 'conditionFilter',
        fields: {
          kind: 'dynamic',
          sourceId: sourceBinding.sourceId,
          ...(sourceBinding.builtinKey ? { builtinKey: sourceBinding.builtinKey } : {}),
          sourceSnapshot: sourceBinding.sourceSnapshot,
          valueField: optionsSource.valueField,
          labelField: optionsSource.labelField,
          ...(optionsSource.queryParams ? { queryParams: optionsSource.queryParams } : {}),
        },
      });
      return;
    }

    if (control !== 'select' && control !== 'radio') {
      return;
    }

    onConfirm({
      control,
      componentSwitch: componentSwitch ? true : undefined,
      ...buildOptionControlExtras(),
      optionsSource,
    });
  };

  const hasRefQueryParam = queryParamRows.some((row) => row.mode === 'ref');
  const horizontal = !editingConditionFields;
  const fieldClass = horizontal
    ? '!mb-3 [&_.ant-form-item-row]:items-center'
    : 'mb-3';
  const fieldTopClass = horizontal
    ? '!mb-3 [&_.ant-form-item-row]:!flex-nowrap [&_.ant-form-item-row]:items-start [&_.ant-form-item-label]:shrink-0 [&_.ant-form-item-label]:pt-1 [&_.ant-form-item-control]:min-w-0 [&_.ant-form-item-control]:flex-1'
    : 'mb-2';
  const showInteraction = horizontal && (
    control === 'select' || (componentSwitchEnabled && isOptionsControl)
  );

  return (
    <Modal
      title={(
        <div className="pr-6">
          <span className="block text-lg font-bold leading-7 text-(--color-text-1)">
            {t('paramInput.title')}
          </span>
          {!editingConditionFields ? (
            <span className="mt-1 block text-xs font-normal leading-5 text-(--color-text-3)">
              {t('paramInput.subtitle')}
            </span>
          ) : null}
        </div>
      )}
      open={open}
      onCancel={onCancel}
      onOk={readOnly ? onCancel : handleConfirm}
      okText={t('common.confirm')}
      okButtonProps={readOnly ? { style: { display: 'none' } } : undefined}
      cancelText={readOnly ? t('common.close') : t('common.cancel')}
      width={760}
      centered
      destroyOnHidden
      styles={{
        body: {
          maxHeight: 'calc(100vh - 240px)',
          overflowY: 'auto',
        },
      }}
    >
      <Form
        form={form}
        disabled={readOnly}
        layout={horizontal ? 'horizontal' : 'vertical'}
        colon={false}
        labelAlign="left"
        labelCol={horizontal ? { flex: '96px' } : undefined}
        wrapperCol={horizontal ? { flex: 'auto' } : undefined}
        className={horizontal ? '[&_.ant-form-item-label>label]:h-auto [&_.ant-form-item-label>label]:text-sm [&_.ant-form-item-label>label]:font-normal [&_.ant-form-item-label>label]:text-(--color-text-1)' : undefined}
      >
        {!editingConditionFields && (
        <EditorSection title={t('paramInput.sections.control')}>
        <Form.Item label={t('paramInput.controlType')} className={fieldClass}>
          <Select
            aria-label={t('paramInput.controlType')}
            className="w-full"
            style={{ width: '100%' }}
            value={control}
            prefix={CONTROL_TYPE_ICONS[control]}
            options={[
              { label: t('paramInput.control.input'), value: 'input' },
              { label: t('paramInput.control.select'), value: 'select' },
              { label: t('paramInput.control.radio'), value: 'radio' },
              { label: t('paramInput.control.organization'), value: 'organization' },
              ...(dataVariables
                ? [{ label: t('paramInput.control.dataVariable'), value: 'dataVariable' as const }]
                : []),
            ]}
            optionRender={(option) => (
              <span className="inline-flex items-center gap-2">
                <span className="text-(--color-text-2)">{CONTROL_TYPE_ICONS[String(option.value)]}</span>
                <span>{option.label}</span>
              </span>
            )}
            onChange={(nextControl: InputControlConfig['control']) => {
              setControl(nextControl);
              if (nextControl !== 'select') {
                setPicker('dropdown');
              }
              if (nextControl === 'input' || nextControl === 'organization') {
                setComponentSwitch(false);
                setDynamicSourceId(undefined);
                setDynamicValueField(undefined);
                setDynamicLabelField(undefined);
                setDynamicPreview([]);
                setPreviewFieldKeys([]);
                form.resetFields(['dynamicSourceId', 'dynamicValueField', 'dynamicLabelField']);
              }
            }}
          />
        </Form.Item>

        {control === 'dataVariable' && !editingConditionFields && (
          <Form.Item label={t('dataVariable.title')} className={fieldClass} required>
            <div className="flex w-full items-center gap-2">
              <Select
                className="min-w-0 flex-1"
                showSearch
                optionFilterProp="label"
                placeholder={t('dataVariable.selectVariable')}
                value={dataVariableId}
                open={onCreateDataVariable ? variableSelectOpen : undefined}
                onOpenChange={onCreateDataVariable ? setVariableSelectOpen : undefined}
                options={(onCreateDataVariable ? listedVariables : (dataVariables ?? [])).map((item) => ({
                  value: item.id,
                  label: item.name || item.id,
                }))}
                onChange={setDataVariableId}
                dropdownRender={onCreateDataVariable ? (menu) => (
                  <div>
                    {menu}
                    <div className="border-t border-[var(--color-border)] px-2 py-1">
                      <Button
                        type="link"
                        size="small"
                        icon={<PlusOutlined />}
                        onMouseDown={(event) => event.preventDefault()}
                        onClick={() => {
                          const created: DataVariable = {
                            id: createDataVariableId(),
                            name: '',
                            dataSourceId: 0,
                            valueField: '',
                            params: {},
                          };
                          pendingVariableIdRef.current = created.id;
                          setVariableSelectOpen(false);
                          onCreateDataVariable(created);
                        }}
                      >
                        {t('dataVariable.add')}
                      </Button>
                    </div>
                  </div>
                ) : undefined}
              />
              {onCreateDataVariable ? (
                <Button
                  icon={<ReloadOutlined />}
                  aria-label={t('common.refresh')}
                  className="shrink-0"
                  onClick={() => setListedVariables(dataVariables ?? [])}
                />
              ) : null}
            </div>
          </Form.Item>
        )}

        {control === 'select' && !editingConditionFields && (
          <Form.Item label={t('paramInput.picker')} className={fieldClass}>
            <Radio.Group
              value={picker}
              onChange={(event) => setPicker(event.target.value)}
              options={[
                { label: t('paramInput.pickerDropdown'), value: 'dropdown' },
                { label: t('paramInput.pickerTable'), value: 'table' },
              ]}
            />
          </Form.Item>
        )}
        </EditorSection>
        )}

        {showInteraction && (
          <EditorSection title={t('paramInput.sections.interaction')} divided>
            {control === 'select' && (
              <ToggleRow
                title={t('paramInput.multiple')}
                alignClassName={fieldClass}
                checked={multiple}
                disabled={readOnly}
                onChange={setMultiple}
              />
            )}
            {componentSwitchEnabled && isOptionsControl && (
              <ToggleRow
                title={t('dashboard.componentSwitch')}
                alignClassName={fieldClass}
                checked={componentSwitch}
                disabled={readOnly || Boolean(
                  componentSwitchOwner &&
                    componentSwitchOwner.name !== editingParamName,
                )}
                disabledReason={
                  componentSwitchOwner &&
                    componentSwitchOwner.name !== editingParamName
                    ? t('dashboard.componentSwitchOccupied', undefined, {
                      label: componentSwitchOwner.label,
                    })
                    : undefined
                }
                onChange={setComponentSwitch}
              />
            )}
          </EditorSection>
        )}

        {(isOptionsControl || editingConditionFields) && (
          <EditorSection
            title={editingConditionFields ? undefined : t('paramInput.sections.options')}
            divided={horizontal}
          >
            <Form.Item
              label={editingConditionFields ? t('paramInput.conditionFields.source') : t('paramInput.sourceType')}
              className={fieldClass}
            >
              <Radio.Group
                value={sourceType}
                onChange={(event) => {
                  setSourceType(event.target.value);
                  setDynamicSourceId(undefined);
                  setDynamicValueField(undefined);
                  setDynamicLabelField(undefined);
                  setDynamicPreview([]);
                  setPreviewFieldKeys([]);
                  form.resetFields(['dynamicSourceId', 'dynamicValueField', 'dynamicLabelField']);
                }}
                options={editingConditionFields
                  ? [
                    { label: t('paramInput.conditionFields.static'), value: 'static' },
                    { label: t('paramInput.conditionFields.dynamic'), value: 'dynamic' },
                  ]
                  : [
                    { label: t('paramInput.source.static'), value: 'static' },
                    { label: t('paramInput.source.dynamic'), value: 'dynamic' },
                  ]}
              />
            </Form.Item>

            {sourceType === 'static' && editingConditionFields ? (
              <Form.Item label={t('paramInput.conditionFields.fields')} className="mb-2">
                <div className="flex flex-col gap-3">
                  {conditionRows.map((row) => (
                    <div
                      key={row.uid}
                      className="rounded-md border border-(--color-border-1) p-3"
                    >
                      <div className="flex items-end gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="mb-1 text-xs text-(--color-text-3)">
                            {t('paramInput.conditionFields.value')}
                          </div>
                          <Input
                            value={row.value}
                            onChange={(event) => {
                              const nextValue = event.target.value;
                              setConditionRows((prev) => prev.map((item) => (
                                item.uid === row.uid ? { ...item, value: nextValue } : item
                              )));
                            }}
                          />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="mb-1 text-xs text-(--color-text-3)">
                            {t('paramInput.conditionFields.label')}
                          </div>
                          <Input
                            value={row.label}
                            onChange={(event) => {
                              const nextLabel = event.target.value;
                              setConditionRows((prev) => prev.map((item) => (
                                item.uid === row.uid ? { ...item, label: nextLabel } : item
                              )));
                            }}
                          />
                        </div>
                        <div className="w-[120px] shrink-0">
                          <div className="mb-1 text-xs text-(--color-text-3)">
                            {t('paramInput.conditionFields.valueMode')}
                          </div>
                          <Select
                            className="w-full"
                            style={{ width: '100%' }}
                            value={row.valueMode}
                            options={[
                              { value: 'input', label: t('paramInput.conditionFields.input') },
                              { value: 'number', label: t('paramInput.conditionFields.number') },
                              { value: 'options', label: t('paramInput.conditionFields.options') },
                            ]}
                            onChange={(valueMode: ConditionFieldRow['valueMode']) => {
                              setConditionRows((prev) => prev.map((item) => (
                                item.uid === row.uid ? { ...item, valueMode } : item
                              )));
                            }}
                          />
                        </div>
                        <Button
                          type="text"
                          size="small"
                          className="shrink-0"
                          aria-label={t('paramInput.conditionFields.deleteField')}
                          icon={<DeleteOutlined />}
                          onClick={() => {
                            setConditionRows((prev) => prev.filter((item) => item.uid !== row.uid));
                          }}
                        />
                      </div>
                      {row.valueMode === 'options' ? (
                        <div className="mt-3 border-t border-(--color-border-1) pt-3">
                          <div className="mb-2 text-xs text-(--color-text-2)">
                            {t('paramInput.conditionFields.optionSection')}
                          </div>
                          {row.options.length > 0 ? (
                            <div className="mb-1 flex gap-2">
                              <span className="min-w-0 flex-1 text-xs text-(--color-text-3)">
                                {t('paramInput.static.value')}
                              </span>
                              <span className="min-w-0 flex-1 text-xs text-(--color-text-3)">
                                {t('paramInput.static.label')}
                              </span>
                              <span className="w-8 shrink-0" />
                            </div>
                          ) : null}
                          <div className="flex flex-col gap-2">
                            {row.options.map((option) => (
                              <div
                                key={option.uid}
                                className="flex items-center gap-2"
                              >
                                <Input
                                  className="min-w-0 flex-1"
                                  value={option.value}
                                  onChange={(event) => {
                                    const nextValue = event.target.value;
                                    setConditionRows((prev) => prev.map((item) => (
                                      item.uid === row.uid
                                        ? {
                                          ...item,
                                          options: item.options.map((entry) => (
                                            entry.uid === option.uid ? { ...entry, value: nextValue } : entry
                                          )),
                                        }
                                        : item
                                    )));
                                  }}
                                />
                                <Input
                                  className="min-w-0 flex-1"
                                  value={option.label}
                                  onChange={(event) => {
                                    const nextLabel = event.target.value;
                                    setConditionRows((prev) => prev.map((item) => (
                                      item.uid === row.uid
                                        ? {
                                          ...item,
                                          options: item.options.map((entry) => (
                                            entry.uid === option.uid ? { ...entry, label: nextLabel } : entry
                                          )),
                                        }
                                        : item
                                    )));
                                  }}
                                />
                                <Button
                                  type="text"
                                  size="small"
                                  aria-label={t('paramInput.conditionFields.deleteOption')}
                                  icon={<DeleteOutlined />}
                                  onClick={() => {
                                    setConditionRows((prev) => prev.map((item) => (
                                      item.uid === row.uid
                                        ? { ...item, options: item.options.filter((entry) => entry.uid !== option.uid) }
                                        : item
                                    )));
                                  }}
                                />
                              </div>
                            ))}
                          </div>
                          <Button
                            type="dashed"
                            className="mt-2"
                            icon={<PlusOutlined />}
                            onClick={() => {
                              setConditionRows((prev) => prev.map((item) => (
                                item.uid === row.uid
                                  ? {
                                    ...item,
                                    options: [...item.options, { uid: newId(), label: '', value: '' }],
                                  }
                                  : item
                              )));
                            }}
                          >
                            {t('paramInput.conditionFields.addOption')}
                          </Button>
                        </div>
                      ) : null}
                    </div>
                  ))}
                  <Button
                    type="dashed"
                    className="self-start"
                    icon={<PlusOutlined />}
                    onClick={() => {
                      setConditionRows((prev) => [...prev, emptyConditionRow()]);
                    }}
                  >
                    {t('paramInput.conditionFields.addField')}
                  </Button>
                </div>
              </Form.Item>
            ) : sourceType === 'static' ? (
              <Form.Item label={t('paramInput.static.options')} className={fieldTopClass}>
                <div className="min-w-0 overflow-hidden rounded-md border border-(--color-border-1)">
                  <DndContext
                    sensors={staticSensors}
                    collisionDetection={closestCenter}
                    onDragEnd={handleStaticDragEnd}
                  >
                    <SortableContext
                      items={staticRowIds}
                      strategy={verticalListSortingStrategy}
                    >
                      <table className="w-full table-fixed border-collapse text-sm">
                        <thead>
                          <tr className="bg-(--color-fill-1) text-left text-(--color-text-2)">
                            <th className="border-b border-(--color-border-1) px-3 py-2 font-normal">
                              {t('paramInput.static.identifier')}
                            </th>
                            <th className="border-b border-(--color-border-1) px-3 py-2 font-normal">
                              {t('paramInput.static.displayName')}
                            </th>
                            <th className="w-16 border-b border-(--color-border-1) px-2 py-2 text-center font-normal">
                              {t('paramInput.static.action')}
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {staticRows.length === 0 ? (
                            <tr>
                              <td
                                colSpan={3}
                                className="border-b border-(--color-border-1) px-3 py-3 text-center text-(--color-text-3)"
                              >
                                {t('paramInput.static.emptyList')}
                              </td>
                            </tr>
                          ) : staticRows.map((row) => (
                            <SortableStaticTableRow key={row.uid} data-row-key={row.uid} dragDisabled={readOnly}>
                              <td className="border-b border-(--color-border-1) px-3 py-2">
                                <div className="flex items-center gap-2">
                                  <StaticDragHandle label={t('paramInput.static.drag')} />
                                  <Input
                                    value={String(row.value)}
                                    onChange={(event) => handleStaticChange(row.uid, 'value', event.target.value)}
                                  />
                                </div>
                              </td>
                              <td className="border-b border-(--color-border-1) px-3 py-2">
                                <Input
                                  value={row.label}
                                  onChange={(event) => handleStaticChange(row.uid, 'label', event.target.value)}
                                />
                              </td>
                              <td className="border-b border-(--color-border-1) px-2 py-2 text-center">
                                <Button
                                  type="text"
                                  size="small"
                                  aria-label={t('paramInput.static.remove')}
                                  icon={<DeleteOutlined />}
                                  className="text-(--color-text-3)"
                                  onClick={() => handleRemoveStaticRow(row.uid)}
                                />
                              </td>
                            </SortableStaticTableRow>
                          ))}
                        </tbody>
                      </table>
                    </SortableContext>
                  </DndContext>
                  <Button
                    type="link"
                    className="h-auto !w-full !justify-start rounded-none px-3 py-2"
                    onClick={handleAddStaticRow}
                  >
                    <PlusOutlined aria-hidden />
                    {t('paramInput.static.add')}
                  </Button>
                </div>
              </Form.Item>
            ) : (
              <>
                <Form.Item
                  name="dynamicSourceId"
                  label={t('paramInput.dynamic.source')}
                  className={fieldClass}
                  extra={legacyIssue === 'ambiguous'
                    ? t('paramInput.dynamic.optionSourceLegacyAmbiguous')
                    : legacyIssue === 'missing'
                      ? t('paramInput.dynamic.optionSourceMissing')
                      : legacyIssue === 'forbidden'
                        ? t('paramInput.dynamic.optionSourceForbidden')
                        : legacyIssue === 'unavailable'
                          ? t('paramInput.dynamic.optionSourceUnavailable')
                          : undefined}
                  rules={[
                    {
                      required: true,
                      message: t('paramInput.dynamic.sourcePlaceholder'),
                    },
                  ]}
                >
                  <AlignedControl>
                    <Select
                      className="min-w-0 flex-1"
                      showSearch
                      loading={dsLoading}
                      value={dynamicSourceId}
                      placeholder={t('paramInput.dynamic.sourcePlaceholder')}
                      optionFilterProp="label"
                      style={{ width: '100%' }}
                      options={filteredDataSourceList.map((item) => ({
                        value: item.id,
                        label: `${item.name}${item.rest_api ? `（${item.rest_api}）` : ''}`,
                      }))}
                      onChange={(sourceId) => {
                        previewRequestIdRef.current += 1;
                        setLegacyIssue(null);
                        setDynamicSourceId(sourceId);
                        setDynamicValueField(undefined);
                        setDynamicLabelField(undefined);
                        setDynamicPreview([]);
                        setPreviewFieldKeys([]);
                        form.setFieldsValue({
                          dynamicSourceId: sourceId,
                          dynamicValueField: undefined,
                          dynamicLabelField: undefined,
                        });
                      }}
                      notFoundContent={
                        dsLoading ? undefined : (
                          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('common.noData')} />
                        )
                      }
                    />
                    <Button
                      icon={<ReloadOutlined />}
                      aria-label={t('paramInput.dynamic.preview')}
                      disabled={readOnly || !dynamicSourceId}
                      loading={dynamicPreviewLoading}
                      title={t('paramInput.dynamic.preview')}
                      className="shrink-0"
                      onClick={() => {
                        if (!dynamicSourceId) return;
                        const params: Record<string, unknown> = {};
                        queryParamRows.forEach((row) => {
                          const name = row.name.trim();
                          if (!name || row.mode === 'ref') return;
                          const literal = rowLiteralPayload(row);
                          if (literal === undefined || literal === null || literal === '') return;
                          params[name] = literal;
                        });
                        void fetchDynamicPreview(dynamicSourceId, params);
                      }}
                    />
                  </AlignedControl>
                </Form.Item>

                <Form.Item
                  name="dynamicValueField"
                  label={t('paramInput.dynamic.valueField')}
                  className={fieldClass}
                  rules={[
                    {
                      required: true,
                      message: t('paramInput.dynamic.valueFieldPlaceholder'),
                    },
                  ]}
                >
                  <DynamicFieldSelect
                    value={dynamicValueField}
                    placeholder={hasFieldSchema
                      ? t('paramInput.dynamic.valueFieldPlaceholder')
                      : t('paramInput.dynamic.fieldNamePlaceholder')}
                    options={availableFields}
                    allowCustom={!hasFieldSchema}
                    onChange={(field) => {
                      setDynamicValueField(field);
                    }}
                  />
                </Form.Item>
                <Form.Item
                  name="dynamicLabelField"
                  label={t('paramInput.dynamic.labelField')}
                  className={fieldClass}
                  rules={[
                    {
                      required: true,
                      message: t('paramInput.dynamic.labelFieldPlaceholder'),
                    },
                  ]}
                >
                  <DynamicFieldSelect
                    value={dynamicLabelField}
                    placeholder={hasFieldSchema
                      ? t('paramInput.dynamic.labelFieldPlaceholder')
                      : t('paramInput.dynamic.fieldNamePlaceholder')}
                    options={availableFields}
                    allowCustom={!hasFieldSchema}
                    onChange={(field) => {
                      setDynamicLabelField(field);
                    }}
                  />
                </Form.Item>
                {queryParamRows.length > 0 ? (
                  <Form.Item label={t('paramInput.dynamic.queryParams')} className={fieldTopClass}>
                    <Table<QueryParamRow>
                      className="w-full"
                      size="small"
                      pagination={false}
                      tableLayout="fixed"
                      rowKey="uid"
                      dataSource={queryParamRows}
                      columns={[
                        {
                          title: t('paramInput.dynamic.queryParamTechnicalName'),
                          dataIndex: 'name',
                          width: 112,
                          ellipsis: true,
                          render: (name: string) => (
                            <span className="block truncate font-mono text-xs" title={name}>
                              {name}
                            </span>
                          ),
                        },
                        {
                          title: t('paramInput.dynamic.queryParamAlias'),
                          dataIndex: 'alias',
                          width: 112,
                          ellipsis: true,
                          render: (_value: string | undefined, row) => {
                            const alias = row.alias?.trim();
                            return (
                              <span className="block truncate text-xs" title={alias || undefined}>
                                {queryParamAliasText(row.alias)}
                              </span>
                            );
                          },
                        },
                        {
                          title: t('paramInput.dynamic.valueMode'),
                          dataIndex: 'mode',
                          width: 112,
                          render: (_value: QueryParamRow['mode'], row) => (
                            <Select
                              value={row.mode}
                              style={{ width: '100%' }}
                              popupMatchSelectWidth={false}
                              options={[
                                { value: 'literal', label: t('paramInput.dynamic.fixedValue') },
                                { value: 'ref', label: t('paramInput.dynamic.dollarRef') },
                              ]}
                              onChange={(mode: 'literal' | 'ref') => {
                                setQueryParamRows((prev) => prev.map((item) => (
                                  item.uid === row.uid ? { ...item, mode } : item
                                )));
                              }}
                            />
                          ),
                        },
                        {
                          title: t('paramInput.dynamic.valueOrRef'),
                          dataIndex: 'literalText',
                          render: (_value: string, row) => {
                            const choices = listOptionsQueryCandidates({
                              context: optionsQueryContext,
                              expectedType: row.type,
                            });
                            if (row.mode === 'ref') {
                              const selected = resolveOptionsQueryChoice(
                                row.refName,
                                choices,
                                optionsQueryContext,
                              );
                              return (
                                <Select
                                  value={selected?.ref ?? (row.refName || undefined)}
                                  style={{ width: '100%' }}
                                  listHeight={OPTIONS_QUERY_REF_LIST_HEIGHT}
                                  placeholder={t('paramInput.dynamic.selectUpstream')}
                                  options={choices.map((choice) => ({
                                    value: choice.ref,
                                    label: formatOptionsQueryCandidateLabel(choice, choices, t),
                                  }))}
                                  notFoundContent={(
                                    <Empty
                                      image={Empty.PRESENTED_IMAGE_SIMPLE}
                                      description={t('paramInput.dynamic.noRefCandidates')}
                                    />
                                  )}
                                  onChange={(refName) => {
                                    setQueryParamRows((prev) => prev.map((item) => (
                                      item.uid === row.uid ? { ...item, refName } : item
                                    )));
                                  }}
                                />
                              );
                            }
                            return (
                              <Input
                                value={row.literalText}
                                placeholder={t('paramInput.dynamic.queryParamValue')}
                                onChange={(event) => {
                                  const literalText = event.target.value;
                                  setQueryParamRows((prev) => prev.map((item) => (
                                    item.uid === row.uid
                                      ? { ...item, literalText, literalRaw: undefined }
                                      : item
                                  )));
                                }}
                              />
                            );
                          },
                        },
                      ]}
                    />
                    {hasRefQueryParam ? (
                      <div className="mt-2 text-xs text-(--color-text-3)">
                        {t('paramInput.dynamic.previewFixedOnly')}
                      </div>
                    ) : null}
                  </Form.Item>
                ) : null}
                <Form.Item label={t('paramInput.dynamic.preview')} className={horizontal ? fieldTopClass : 'mb-0'}>
                  <Table
                    bordered
                    size="small"
                    loading={dynamicPreviewLoading}
                    pagination={false}
                    showHeader={dynamicPreviewColumns.length > 0}
                    dataSource={dynamicPreview}
                    rowKey={(_, index) => String(index)}
                    columns={dynamicPreviewColumns}
                    scroll={{ x: 'max-content' }}
                  />
                </Form.Item>
              </>
            )}
          </EditorSection>
        )}
      </Form>
    </Modal>
  );
};
