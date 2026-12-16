'use client';

import React, { useMemo } from 'react';
import { Switch, Tag } from 'antd';
import { useTranslation } from '@/utils/i18n';
import type {
  UnifiedFilterDefinition,
  FilterBindings,
} from '@/app/ops-analysis/types/dashBoard';
import type { ParamItem } from '@/app/ops-analysis/types/dataSource';
import CompactEmptyState from '@/components/compact-empty-state';
import {
  getFilterDefinitionId,
  getBindableFilterParams,
} from '@/app/ops-analysis/utils/widgetDataTransform';
import {
  datasourceFilterId,
  isSceneFilterId,
  parseDatasourceFilterId,
} from '@/app/ops-analysis/utils/filterSourceIdentity';
import { matchFilterDefinitionForParam } from '@/app/ops-analysis/utils/scanUnifiedFilterParams';

interface FilterBindingPanelProps {
  definitions: UnifiedFilterDefinition[];
  dataSourceParams: ParamItem[];
  filterBindings: FilterBindings;
  sourceHandle?: string;
  onChange?: (bindings: FilterBindings) => void;
}

interface BindableParam {
  param: ParamItem;
  matchedDefinition?: UnifiedFilterDefinition;
  canBind: boolean;
  filterId: string;
}

const FilterBindingPanel: React.FC<FilterBindingPanelProps> = ({
  definitions,
  dataSourceParams,
  filterBindings,
  sourceHandle,
  onChange,
}) => {
  const { t } = useTranslation();
  const safeFilterBindings = filterBindings || {};

  const bindableParams = useMemo((): BindableParam[] => {
    const filterParams = getBindableFilterParams(dataSourceParams);

    return filterParams.map((param) => {
      const matchedByIdentity = matchFilterDefinitionForParam(definitions, param, sourceHandle);
      // 临时补的旧写法和别的数据源的拆开行，都不是这一源自己的行。
      // 3D 机房、应用拓扑的场景 id 也不是。自己的行还不存在时开关仍可拨。
      // 自己的行，或未拆开且不是场景筛选的旧行，启用被关掉时继续锁住。
      const legacyRows = sourceHandle
        ? definitions.filter((definition) =>
          definition.key === param.name
          && definition.type === param.type
          && !parseDatasourceFilterId(definition.id)
          && !isSceneFilterId(definition.id))
        : [];
      const disabledLegacy = !matchedByIdentity
        && legacyRows.some((definition) => definition.enabled === false);
      const legacyPreview = legacyRows.length === 1 && !disabledLegacy
        ? legacyRows[0]
        : undefined;
      const matchedDefinition = matchedByIdentity ?? legacyPreview;
      const filterId = matchedByIdentity?.id
        || (sourceHandle
          ? datasourceFilterId(sourceHandle, param.name, param.type)
          : (matchedDefinition?.id || getFilterDefinitionId(param.name, param.type)));
      const canBind = disabledLegacy
        ? false
        : matchedByIdentity
          ? matchedByIdentity.enabled === true
          : true;

      return {
        param,
        matchedDefinition,
        canBind,
        filterId,
      };
    });
  }, [dataSourceParams, definitions, sourceHandle]);

  if (bindableParams.length === 0) {
    return (
      <CompactEmptyState description={t('dashboard.noUnifiedFilters')} />
    );
  }

  const getTypeLabel = (type: string): string => {
    if (type === 'timeRange') return t('dashboard.timeRange');
    if (type === 'dateRange') return t('dashboard.dateRange');
    if (type === 'number') return t('dataSource.paramTypes.number');
    return t('dashboard.string');
  };

  const getTypeTagColor = (type: string) => {
    if (type === 'timeRange') return 'blue';
    if (type === 'dateRange') return 'purple';
    return 'default';
  };

  return (
    <div className="divide-y divide-(--color-border-1) rounded-md border border-(--color-border-1) bg-(--color-bg)">
      {bindableParams.map(({ param, matchedDefinition, canBind, filterId }) => {
        const legacyId = `${param.name}__${param.type}`;
        const followsFilter = filterId in safeFilterBindings
          ? safeFilterBindings[filterId] !== false
          : safeFilterBindings[legacyId] !== false;
        const displayName = matchedDefinition?.name || param.alias_name || param.name;
        const hasCustomName = Boolean(displayName && displayName !== param.name);

        return (
          <div
            key={filterId}
            className={`flex items-center justify-between px-3.5 py-2.5 transition-colors ${
              canBind ? 'hover:bg-(--color-fill-1)/40' : 'opacity-60'
            }`}
          >
            <div className="min-w-0 flex-1">
              <div className="flex min-w-0 items-center gap-2">
                <span className="truncate text-[13px] font-medium text-(--color-text-1)">
                  {displayName}
                </span>
                <Tag
                  bordered={false}
                  color={getTypeTagColor(param.type)}
                  className="m-0 shrink-0 text-[11px] font-normal leading-tight"
                >
                  {getTypeLabel(param.type)}
                </Tag>
                {!canBind ? (
                  <Tag
                    bordered={false}
                    className="m-0 shrink-0 text-[11px] font-normal leading-tight text-(--color-text-4)"
                  >
                    {t('dashboard.filterDisabled')}
                  </Tag>
                ) : null}
              </div>
              {hasCustomName ? (
                <div className="mt-0.5 break-all font-mono text-xs leading-4 text-(--color-text-3)">
                  {param.name}
                </div>
              ) : null}
            </div>
            <div className="ml-3 flex shrink-0 items-center gap-2">
              <span className="text-xs text-(--color-text-3)">
                {canBind && followsFilter
                  ? t('dashboard.filterLinked')
                  : t('dashboard.filterUnlinked')}
              </span>
              <Switch
                size="small"
                checked={canBind && followsFilter}
                disabled={!canBind}
                onChange={(checked) => {
                  if (!onChange || !canBind) return;
                  onChange({
                    ...safeFilterBindings,
                    [filterId]: checked,
                  });
                }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
};

export default FilterBindingPanel;
