'use client';

import React, { useState, useEffect, useMemo, useRef } from 'react';
import {
  Modal,
  Table,
  Input,
  InputNumber,
  Switch,
  Empty,
  Button,
  Select,
  Space,
  Tag,
  Tooltip,
  message,
} from 'antd';
import {
  HolderOutlined,
  ProfileOutlined,
} from '@ant-design/icons';
import {
  ParamInputConfigEditor,
  describeQueryIssue,
} from '@/app/ops-analysis/components/paramInputConfigEditor';
import { ParamInputControl } from '@/app/ops-analysis/components/paramInputControl';
import GroupTreeSelect from '@/components/group-tree-select';
import { normalizeInputConfig, isOrganizationControl, toSingleOrganizationValue } from '@/app/ops-analysis/utils/paramInputConfigUtils';
import { retainFilterValueInOptions } from '@/app/ops-analysis/utils/optionBackedFilterValue';
import {
  coerceValueForMultiple,
  isMultipleSelectInputConfig,
} from '@/app/ops-analysis/utils/stringParamMultipleMigrate';
import TimeSelector from '@/components/time-selector';
import DateRangeSelector from '@/app/ops-analysis/components/dateRangeSelector';
import {
  normalizeUnifiedFilterInputMode,
  sanitizeUnifiedFilterDefinition,
  type UnifiedFilterInputMode,
} from '@/app/ops-analysis/utils/widgetDataTransform';
import {
  DndContext,
  closestCenter,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors,
  DragEndEvent,
} from '@dnd-kit/core';
import {
  arrayMove,
  SortableContext,
  sortableKeyboardCoordinates,
  verticalListSortingStrategy,
  useSortable,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { useTranslation } from '@/utils/i18n';
import useUnsavedConfirm from '@/hooks/useUnsavedConfirm';
import { getUnifiedFilterTimeSelectorDefaultValue, timeRangeValueFromSelector } from '@/app/ops-analysis/utils/filterValue';
import { hasInvalidDateRangeDefinitions } from '@/app/ops-analysis/utils/unifiedFilterState';
import type {
  UnifiedFilterDefinition,
  FilterValue,
  LayoutItem,
} from '@/app/ops-analysis/types/dashBoard';
import type { DateRangeValue } from '@/app/ops-analysis/types/dateRange';
import type {
  DatasourceItem,
  InputControlConfig,
} from '@/app/ops-analysis/types/dataSource';
import {
  collectUnifiedFilterQueryIssues,
  dynamicQueryParamsOf,
  rewriteBareQueryRefsToDefinitionIds,
} from '@/app/ops-analysis/utils/optionsQueryParamRefs';
import { optionsSourceSummary } from '@/app/ops-analysis/utils/optionsSourceIdentity';
import {
  findReusableFilterDefinition,
  scanDataSourceFilterParams,
} from '@/app/ops-analysis/utils/scanUnifiedFilterParams';
import { filterSourceColumn } from '@/app/ops-analysis/utils/filterSourceIdentity';
import {
  includeRoom3DCanvasFilter,
  layoutDeclaresRoom3D,
} from '@/app/ops-analysis/utils/room3DScreenFilter';
import {
  includeApplicationTopologyCanvasFilter,
  layoutDeclaresApplicationTopology,
} from '@/app/ops-analysis/utils/applicationTopologyCanvasFilter';

interface UnifiedFilterConfigModalProps {
  open: boolean;
  onCancel: () => void;
  onConfirm: (definitions: UnifiedFilterDefinition[]) => void;
  definitions: UnifiedFilterDefinition[];
  layoutItems: LayoutItem[];
  dataSources: DatasourceItem[];
  canRepairOptionSource?: boolean;
}

interface SortableRowProps extends React.HTMLAttributes<HTMLTableRowElement> {
  'data-row-key': string;
}

const PARAM_TYPE_LABEL_KEYS = new Set([
  'string',
  'number',
  'boolean',
  'date',
  'timeRange',
  'dateRange',
]);

const fillCell = () => ({ className: 'max-w-0 overflow-hidden' });

/** 弹窗内容区左右各 24。列宽合计必须小于弹窗宽度减去这份内边距。 */
const FILTER_CONFIG_MODAL_WIDTH = 1040;
/** 标题和底栏留在视口里。参数多时只滚内容区。 */
const FILTER_CONFIG_MODAL_BODY_MAX_HEIGHT = 'calc(100vh - 280px)';

const coerceDefaultValueForInputConfig = (
  defaultValue: FilterValue | undefined,
  inputConfig: InputControlConfig,
): FilterValue | null =>
  coerceValueForMultiple(defaultValue, isMultipleSelectInputConfig(inputConfig));

const SortableRow: React.FC<SortableRowProps> = (props) => {
  const {
    attributes,
    listeners,
    setNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id: props['data-row-key'] });

  const style: React.CSSProperties = {
    ...props.style,
    transform: CSS.Transform.toString(transform),
    transition,
    ...(isDragging ? { zIndex: 9999, position: 'relative' as const, background: 'var(--color-fill-1)' } : {}),
  };

  const contextValue = useMemo(
    () => ({ attributes, listeners }),
    [attributes, listeners],
  );

  return (
    <DragHandleContext.Provider value={contextValue}>
      <tr {...props} ref={setNodeRef} style={style} />
    </DragHandleContext.Provider>
  );
};

const DragHandle: React.FC = () => {
  const context = React.useContext(DragHandleContext);
  if (!context) return <HolderOutlined style={{ color: 'var(--color-text-3)' }} />;
  
  return (
    <HolderOutlined
      {...context.attributes}
      {...context.listeners}
      style={{ cursor: 'grab', color: 'var(--color-text-3)' }}
    />
  );
};

const DragHandleContext = React.createContext<{
  attributes: Record<string, any>;
  listeners: Record<string, any> | undefined;
} | null>(null);

const toFilterValue = (value: number | number[] | undefined): FilterValue => {
  if (Array.isArray(value)) return value[0] ?? null;
  return value ?? null;
};

const toNumberFilterValue = (value: number | string | null): FilterValue => {
  if (value === null || value === undefined || value === '') return null;
  const numeric = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(numeric) ? numeric : null;
};

const UnifiedFilterConfigModal: React.FC<UnifiedFilterConfigModalProps> = ({
  open,
  onCancel,
  onConfirm,
  definitions: initialDefinitions,
  layoutItems,
  dataSources,
  canRepairOptionSource = false,
}) => {
  const { t } = useTranslation();
  const guardClose = useUnsavedConfirm();
  const [definitions, setDefinitions] = useState<UnifiedFilterDefinition[]>([]);
  const [inputConfigModalOpen, setInputConfigModalOpen] = useState(false);
  const [editingFilterId, setEditingFilterId] = useState<string | null>(null);
  const hasInitializedRef = useRef(false);
  const initialSnapshotRef = useRef<string>('');

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    }),
  );

  const scannedParams = useMemo(
    () => scanDataSourceFilterParams(layoutItems, dataSources, initialDefinitions, {
      onlyFollowed: true,
    }),
    [initialDefinitions, layoutItems, dataSources],
  );

  const getFilterInputConfig = (
    definition?: UnifiedFilterDefinition,
  ): InputControlConfig | undefined => {
    if (!definition) return undefined;
    const normalized = normalizeInputConfig(definition);
    const inputMode = normalizeUnifiedFilterInputMode(definition.inputMode);
    if (normalized) {
      if (normalized.control === 'organization') {
        return normalized;
      }
      if (inputMode === 'select' || inputMode === 'radio') {
        if (normalized.control === 'input') {
          return {
            control: inputMode,
            optionsSource: {
              type: 'static',
              staticItems: [],
            },
          };
        }
        if (normalized.control === 'select' || normalized.control === 'radio') {
          if (normalized.control === inputMode) {
            return normalized;
          }
          return { ...normalized, control: inputMode };
        }
        return normalized;
      }
      return normalized;
    }
    if (inputMode === 'select' || inputMode === 'radio') {
      return {
        control: inputMode,
        optionsSource: {
          type: 'static',
          staticItems: [],
        },
      };
    }
    return { control: 'input' };
  };

  useEffect(() => {
    if (!open) {
      hasInitializedRef.current = false;
      return;
    }

    if (hasInitializedRef.current) return;
    hasInitializedRef.current = true;

    const merged = scannedParams.map((param, index) => {
      const existing = findReusableFilterDefinition(initialDefinitions, param);
      if (existing) return existing;

      return {
        id: param.id,
        key: param.key,
        name: param.suggestedName,
        type: param.type,
        defaultValue: param.sampleDefaultValue,
        order: initialDefinitions.length + index,
        enabled: true,
        inputConfig: param.sampleInputConfig,
        inputMode:
          param.sampleInputConfig?.control === 'select' || param.sampleInputConfig?.control === 'radio'
            ? param.sampleInputConfig.control
            : undefined,
      };
    });

    merged.sort((a, b) => a.order - b.order);
    const withRoomFilter = includeRoom3DCanvasFilter(
      merged,
      layoutDeclaresRoom3D(layoutItems),
      initialDefinitions,
      t('dashboard.room3DFilterName'),
    );
    const withSystemFilter = includeApplicationTopologyCanvasFilter(
      withRoomFilter,
      layoutDeclaresApplicationTopology(layoutItems),
      initialDefinitions,
      {
        system: t('dashboard.applicationTopologyFilterName'),
        depth: t('dashboard.applicationTopologyDepth'),
      },
    );
    setDefinitions(withSystemFilter);
    initialSnapshotRef.current = JSON.stringify(withSystemFilter);
  }, [open, initialDefinitions, layoutItems, scannedParams, t]);

  const handleCancel = () =>
    guardClose(
      JSON.stringify(definitions) !== initialSnapshotRef.current,
      onCancel,
    );

  const handleFieldChange = <K extends keyof UnifiedFilterDefinition>(
    id: string,
    field: K,
    value: UnifiedFilterDefinition[K],
  ) => {
    setDefinitions(
      definitions.map((d) => (d.id === id ? { ...d, [field]: value } : d)),
    );
  };

  const handleDragEnd = (event: DragEndEvent) => {
    const { active, over } = event;
    if (!over || active.id === over.id) return;

    const oldIndex = definitions.findIndex((d) => d.id === active.id);
    const newIndex = definitions.findIndex((d) => d.id === over.id);

    const newDefinitions = arrayMove(definitions, oldIndex, newIndex).map(
      (d, idx) => ({ ...d, order: idx }),
    );
    setDefinitions(newDefinitions);
  };

  const handleConfirm = () => {
    if (hasInvalidDateRangeDefinitions(definitions)) return;
    const healed = rewriteBareQueryRefsToDefinitionIds(definitions);
    const queryIssues = collectUnifiedFilterQueryIssues(healed);
    if (queryIssues.length > 0) {
      const labels = new Map<string, string>();
      const namesByKey = new Map<string, Set<string>>();
      definitions.forEach((item) => {
        const name = item.name?.trim();
        if (!name) return;
        labels.set(item.id, name);
        if (!item.key) return;
        const names = namesByKey.get(item.key) ?? new Set<string>();
        names.add(name);
        namesByKey.set(item.key, names);
      });
      namesByKey.forEach((names, key) => {
        if (names.size === 1) labels.set(key, [...names][0]);
      });
      message.error(queryIssues.map((issue) => describeQueryIssue(t, issue, labels)).join('；'));
      return;
    }
    onConfirm(healed.map(sanitizeUnifiedFilterDefinition));
    onCancel();
  };

  const handleOpenInputConfigModal = (filterId: string) => {
    setEditingFilterId(filterId);
    setInputConfigModalOpen(true);
  };

  const handleControlTypeChange = (
    filterId: string,
    nextMode: UnifiedFilterInputMode,
  ) => {
    setDefinitions(
      definitions.map((definition) => {
        if (definition.id !== filterId) return definition;

        if (nextMode === 'input') {
          const inputConfig: InputControlConfig = { control: 'input' };
          return sanitizeUnifiedFilterDefinition({
            ...definition,
            inputMode: 'input',
            inputConfig,
            defaultValue: coerceDefaultValueForInputConfig(
              definition.defaultValue,
              inputConfig,
            ),
          });
        }

        if (nextMode === 'organization') {
          return sanitizeUnifiedFilterDefinition({
            ...definition,
            inputConfig: { control: 'organization' },
            defaultValue: coerceDefaultValueForInputConfig(
              definition.defaultValue,
              { control: 'organization' },
            ),
          });
        }

        const currentConfig = getFilterInputConfig(definition);
        const inputConfig: InputControlConfig =
          currentConfig && (currentConfig.control === 'select' || currentConfig.control === 'radio')
            ? {
              ...currentConfig,
              control: nextMode,
              ...(nextMode === 'radio'
                ? { multiple: undefined, picker: undefined }
                : {}),
            }
            : {
              control: nextMode,
              optionsSource: {
                type: 'static',
                staticItems: [],
              },
            };

        return sanitizeUnifiedFilterDefinition({
          ...definition,
          inputMode: nextMode,
          inputConfig,
          defaultValue: coerceDefaultValueForInputConfig(
            definition.defaultValue,
            inputConfig,
          ),
        });
      }),
    );
  };

  const getStringControlMode = (
    definition: UnifiedFilterDefinition,
  ): UnifiedFilterInputMode => {
    if (isOrganizationControl(definition)) return 'organization';
    const inputMode = normalizeUnifiedFilterInputMode(definition.inputMode);
    const inputConfig = getFilterInputConfig(definition);
    if (inputConfig?.control === 'select' || inputConfig?.control === 'radio') {
      return inputConfig.control;
    }
    if (inputMode === 'organization') return 'organization';
    return 'input';
  };

  const handleInputConfigConfirm = (inputConfig: InputControlConfig) => {
    if (!editingFilterId) return;
    setDefinitions(
      definitions.map((definition) =>
        definition.id === editingFilterId
          ? sanitizeUnifiedFilterDefinition({
            ...definition,
            inputConfig,
            inputMode:
              inputConfig.control === 'select' || inputConfig.control === 'radio'
                ? inputConfig.control
                : undefined,
            options: undefined,
            defaultValue: coerceDefaultValueForInputConfig(
              definition.defaultValue,
              inputConfig,
            ),
          })
          : definition,
      ),
    );
    setEditingFilterId(null);
    setInputConfigModalOpen(false);
  };

  const getEditingFilterInputConfig = (): InputControlConfig | undefined => {
    if (!editingFilterId) return undefined;
    return getFilterInputConfig(definitions.find((d) => d.id === editingFilterId));
  };

  const columns = [
    {
      title: '',
      dataIndex: 'drag',
      width: 28,
      render: () => <DragHandle />,
    },
    {
      title: t('dashboard.filterKey'),
      dataIndex: 'key',
      width: 140,
      onCell: fillCell,
      render: (value: string, record: UnifiedFilterDefinition) => (
        <div className="flex min-w-0 flex-col items-start gap-1.5">
          <span className="max-w-full truncate font-mono text-xs text-(--color-text-1)">{value}</span>
          <Tag className="m-0 !inline-flex h-[18px] items-center px-1.5 !py-0 !text-[11px] !leading-none">
            {PARAM_TYPE_LABEL_KEYS.has(record.type)
              ? t(`dataSource.paramTypes.${record.type}`)
              : record.type}
          </Tag>
        </div>
      ),
    },
    {
      title: t('dashboard.filterName'),
      dataIndex: 'name',
      width: 140,
      onCell: fillCell,
      render: (value: string, record: UnifiedFilterDefinition) => (
        <Input
          className="w-full"
          value={value}
          onChange={(e) => handleFieldChange(record.id, 'name', e.target.value)}
          placeholder={t('common.inputTip')}
        />
      ),
    },
    {
      title: t('dashboard.filterSource'),
      dataIndex: 'source',
      width: 140,
      onCell: fillCell,
      render: (_: unknown, record: UnifiedFilterDefinition) => {
        const source = filterSourceColumn(record, definitions, dataSources, {
          room: t('dataSource.room3D'),
          topology: t('dashboard.applicationTopology'),
        });
        if (!source.label) return <span className="text-(--color-text-4)">—</span>;
        return (
          <div className="flex min-w-0 flex-col">
            <span className="truncate text-(--color-text-1)">{source.label}</span>
            {source.path ? (
              <span className="truncate font-mono text-xs text-(--color-text-3)">{source.path}</span>
            ) : null}
          </div>
        );
      },
    },
    {
      title: t('paramInput.controlType'),
      dataIndex: 'inputMode',
      width: 160,
      onCell: fillCell,
      render: (_: unknown, record: UnifiedFilterDefinition) => {
        const renderControlCombo = (
          select: React.ReactNode,
          onConfigure?: () => void,
        ) => (
          onConfigure ? (
            <Space.Compact block className="w-full min-w-0">
              {select}
              <Tooltip title={t('dashboard.configOptions')}>
                <Button
                  icon={<ProfileOutlined />}
                  aria-label={t('dashboard.configOptions')}
                  onClick={onConfigure}
                />
              </Tooltip>
            </Space.Compact>
          ) : (
            select
          )
        );

        if (record.type === 'timeRange' || record.type === 'dateRange' || record.type === 'number') {
          return renderControlCombo(
            <Select
              disabled
              value={record.type}
              options={[
                {
                  value: record.type,
                  label:
                    record.type === 'timeRange'
                      ? t('dashboard.timeRange')
                      : record.type === 'dateRange'
                        ? t('dashboard.dateRange')
                        : t('dataSource.paramTypes.number'),
                },
              ]}
              className="w-full"
            />,
          );
        }

        const currentMode = getStringControlMode(record);
        const controlTypeOptions = [
          { value: 'input', label: t('paramInput.control.input') },
          { value: 'select', label: t('paramInput.control.select') },
          { value: 'radio', label: t('paramInput.control.radio') },
          { value: 'organization', label: t('paramInput.control.organization') },
        ];
        const canConfigure = currentMode === 'select' || currentMode === 'radio';

        return renderControlCombo(
          <Select
            value={currentMode}
            options={controlTypeOptions}
            onChange={(value) =>
              handleControlTypeChange(
                record.id,
                value as UnifiedFilterInputMode,
              )
            }
            className="w-full"
          />,
          canConfigure ? () => handleOpenInputConfigModal(record.id) : undefined,
        );
      },
    },
    {
      title: t('dashboard.defaultValue'),
      dataIndex: 'defaultValue',
      width: 240,
      onCell: fillCell,
      render: (value: FilterValue, record: UnifiedFilterDefinition) => {
        if (record.type === 'timeRange') {
          return (
            <TimeSelector
              key={`${record.id}-${JSON.stringify(value)}`}
              onlyTimeSelect
              clearable
              className="w-full"
              defaultValue={getUnifiedFilterTimeSelectorDefaultValue(value)}
              onChange={(range, originValue) => {
                handleFieldChange(
                  record.id,
                  'defaultValue',
                  timeRangeValueFromSelector(range, originValue),
                );
              }}
            />
          );
        }

        if (record.type === 'dateRange') {
          return (
            <DateRangeSelector
              className="w-full"
              value={value as DateRangeValue | null | undefined}
              onChange={(nextValue) =>
                handleFieldChange(record.id, 'defaultValue', nextValue)
              }
            />
          );
        }

        if (record.type === 'number') {
          return (
            <InputNumber
              value={typeof value === 'number' ? value : null}
              onChange={(nextValue) =>
                handleFieldChange(
                  record.id,
                  'defaultValue',
                  toNumberFilterValue(nextValue),
                )
              }
              placeholder={t('common.inputTip')}
              className="w-full"
            />
          );
        }

        const currentMode = getStringControlMode(record);

        if (currentMode !== 'organization') {
          const inputConfig = getFilterInputConfig(record);
          const isMultiple = isMultipleSelectInputConfig(inputConfig);
          const controlValue = Array.isArray(value)
            ? value
            : typeof value === 'string' || typeof value === 'number'
              ? value
              : undefined;
          const fallbackInput = (
            <Input
              value={
                Array.isArray(value)
                  ? value.map(String).join(', ')
                  : typeof value === 'string' || typeof value === 'number'
                    ? String(value)
                    : ''
              }
              onChange={(e) =>
                handleFieldChange(
                  record.id,
                  'defaultValue',
                  e.target.value || null,
                )
              }
              placeholder={t('common.inputTip')}
              allowClear
            />
          );

          return (
            <ParamInputControl
              valuePicker
              inputConfig={inputConfig}
              fallback={fallbackInput}
              value={controlValue}
              canRepairOptionSource={canRepairOptionSource}
              onOptionsFailed={() => undefined}
              onOptionsResolved={(options) => {
                const next = retainFilterValueInOptions(value ?? null, options);
                const unchanged = Array.isArray(next) && Array.isArray(value)
                  ? next.length === value.length && next.every((item, index) => item === value[index])
                  : (next ?? null) === (value ?? null);
                if (!unchanged) {
                  handleFieldChange(record.id, 'defaultValue', next);
                }
              }}
              onChange={(nextValue) => {
                if (isMultiple) {
                  if (Array.isArray(nextValue)) {
                    handleFieldChange(record.id, 'defaultValue', nextValue);
                    return;
                  }
                  if (
                    typeof nextValue === 'string' ||
                    typeof nextValue === 'number'
                  ) {
                    handleFieldChange(record.id, 'defaultValue', [nextValue]);
                    return;
                  }
                  handleFieldChange(record.id, 'defaultValue', null);
                  return;
                }
                handleFieldChange(record.id, 'defaultValue', nextValue ?? null);
              }}
              placeholder={record.name}
            />
          );
        }

        if (currentMode === 'organization') {
          return (
            <GroupTreeSelect
              value={toSingleOrganizationValue(value)}
              onChange={(nextValue) =>
                handleFieldChange(
                  record.id,
                  'defaultValue',
                  toFilterValue(nextValue),
                )
              }
              multiple={false}
              mode="ownership"
              allowClear
              placeholder=" "
            />
          );
        }

        return (
          <Input
            value={
              typeof value === 'string' || typeof value === 'number'
                ? String(value)
                : ''
            }
            onChange={(e) =>
              handleFieldChange(
                record.id,
                'defaultValue',
                e.target.value || null,
              )
            }
            placeholder={t('common.inputTip')}
            allowClear
          />
        );
      },
    },
    {
      title: t('dashboard.enabled'),
      dataIndex: 'enabled',
      width: 72,
      render: (value: boolean, record: UnifiedFilterDefinition) => (
        <Switch
          size="small"
          checked={value}
          onChange={(checked) =>
            handleFieldChange(record.id, 'enabled', checked)
          }
        />
      ),
    },
  ];

  return (
    <Modal
      title={(
        <div className="pr-6">
          <span className="block text-base font-semibold leading-6 text-[var(--color-text-1)]">
            {t('dashboard.unifiedFilterConfig')}
          </span>
          <span className="mt-2 block text-xs font-normal leading-5 text-[var(--color-text-3)]">
            {t('dashboard.unifiedFilterIntro')}
          </span>
        </div>
      )}
      open={open}
      onCancel={handleCancel}
      onOk={handleConfirm}
      okText={t('common.confirm')}
      cancelText={t('common.cancel')}
      width={FILTER_CONFIG_MODAL_WIDTH}
      maskClosable={false}
      centered
      destroyOnHidden
      styles={{
        body: {
          paddingTop: 20,
          minHeight: 168,
          maxHeight: FILTER_CONFIG_MODAL_BODY_MAX_HEIGHT,
          overflowY: 'auto',
        },
      }}
    >
      <DndContext
        sensors={sensors}
        collisionDetection={closestCenter}
        onDragEnd={handleDragEnd}
      >
        <SortableContext
          items={definitions.map((d) => d.id)}
          strategy={verticalListSortingStrategy}
        >
          <Table
            rowKey="id"
            columns={columns}
            dataSource={definitions}
            pagination={false}
            size="small"
            tableLayout="fixed"
            components={{
              body: {
                row: SortableRow,
              },
            }}
            locale={{
              emptyText: (
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={t('dashboard.noFiltersConfigured')}
                />
              ),
            }}
          />
        </SortableContext>
      </DndContext>
      <ParamInputConfigEditor
        key={editingFilterId ?? 'closed'}
        open={inputConfigModalOpen}
        value={getEditingFilterInputConfig()}
        editingParamName={definitions.find((item) => item.id === editingFilterId)?.key}
        editingNodeId={editingFilterId ?? undefined}
        optionsQueryContext={{
          scope: 'globalFilter',
          self: {
            id: editingFilterId ?? undefined,
            key: definitions.find((item) => item.id === editingFilterId)?.key || '',
            label: definitions.find((item) => item.id === editingFilterId)?.name,
          },
          globalFilters: definitions
            .filter((item) => item.id !== editingFilterId)
            .map((item) => ({
              id: item.id,
              key: item.key,
              label: item.name,
              type: item.type,
              enabled: item.enabled,
              sourceHint: optionsSourceSummary(item.inputConfig),
              queryParams: dynamicQueryParamsOf(item.inputConfig),
              inputConfig: item.inputConfig,
            })),
        }}
        onConfirm={handleInputConfigConfirm}
        onCancel={() => {
          setInputConfigModalOpen(false);
          setEditingFilterId(null);
        }}
      />
    </Modal>
  );
};

export default UnifiedFilterConfigModal;
