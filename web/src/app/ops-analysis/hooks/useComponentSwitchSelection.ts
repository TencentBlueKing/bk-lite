'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import type { ParamItem } from '@/app/ops-analysis/types/dataSource';
import type { FilterValue, UnifiedFilterDefinition, ValueConfig } from '@/app/ops-analysis/types/dashBoard';
import {
  type ComponentSwitchRuntimeValue,
  reconcileComponentSwitchSelection,
  resolveComponentSwitchRequestGate,
  resolveComponentSwitchRuntime,
  sameParamValue,
} from '@/app/ops-analysis/utils/componentParamSwitch';
import { type ColumnResult, substituteDataVariableUpstream } from '@/app/ops-analysis/utils/dataVariable';
import {
  preferComponentSwitchLiveValue,
  readComponentOptionsQueryUpstream,
} from '@/app/ops-analysis/utils/optionsQueryCandidates';
import { dynamicQueryParamsOf, resolveOptionsQueryParams } from '@/app/ops-analysis/utils/optionsQueryParamRefs';
import { useParamInputOptions } from './useParamInputOptions';

interface SelectionOptions {
  mode: 'widget' | 'slot';
  chartType?: string;
  param?: ParamItem;
  componentParams: ParamItem[];
  multiple: boolean;
  scopeKey: string;
  saved?: ComponentSwitchRuntimeValue;
  filterBindings?: ValueConfig['filterBindings'];
  filterDefinitions?: UnifiedFilterDefinition[];
  unifiedFilterValues?: Record<string, FilterValue>;
  variableColumns?: Record<string, ColumnResult>;
  loaderOptions: Parameters<typeof useParamInputOptions>[1];
  request: Parameters<typeof useParamInputOptions>[2];
}

export const useComponentSwitchSelection = ({
  mode, chartType, param, componentParams, multiple, scopeKey, saved,
  filterBindings, filterDefinitions, unifiedFilterValues, variableColumns, loaderOptions, request,
}: SelectionOptions) => {
  const [picked, setPicked] = useState(() => ({ scopeKey, value: saved }));
  const value = picked.scopeKey === scopeKey ? picked.value : saved;
  const query = useMemo(() => resolveOptionsQueryParams(
    dynamicQueryParamsOf(param?.inputConfig),
    (ref) => preferComponentSwitchLiveValue(
      ref,
      substituteDataVariableUpstream(readComponentOptionsQueryUpstream({
        ref,
        componentParams,
        definitions: filterDefinitions ?? [],
        filterBindings,
        readFilterValue: (id) => (
          unifiedFilterValues && Object.prototype.hasOwnProperty.call(unifiedFilterValues, id)
            ? unifiedFilterValues[id]
            : undefined
        ),
      }), variableColumns),
      param ? { name: param.name, value } : undefined,
    ),
  ), [componentParams, filterDefinitions, param, filterBindings, unifiedFilterValues, value, variableColumns]);
  const optionState = useParamInputOptions(param?.inputConfig, loaderOptions, {
    ...request,
    resolvedQueryParams: query.params,
    optionsBlocked: query.blocked,
    optionsBlockReason: query.blockReason,
  });
  const { status, options } = optionState;

  useEffect(() => {
    setPicked((previous) => previous.scopeKey === scopeKey ? previous : { scopeKey, value: saved });
  }, [saved, scopeKey]);

  // 合成图每一路替换参数时独立校准。普通图仅在选项或作用域变化时校准。
  const slotParam = mode === 'slot' ? param : undefined;
  useEffect(() => {
    if (mode === 'slot' && !slotParam) return;
    if (status !== 'success' && status !== 'blocked' && status !== 'error') return;
    setPicked((previous) => {
      const changed = previous.scopeKey !== scopeKey;
      if (status === 'error' || (changed && mode === 'widget')) {
        return changed ? { scopeKey, value: saved } : previous;
      }
      const next = status === 'blocked'
        ? undefined
        : reconcileComponentSwitchSelection(changed ? saved : previous.value, options, multiple) ?? undefined;
      return !changed && sameParamValue(next, previous.value)
        ? previous
        : { scopeKey, value: next as ComponentSwitchRuntimeValue | undefined };
    });
  }, [mode, slotParam, multiple, options, status, saved, scopeKey]);

  const onChange = useCallback((next: ComponentSwitchRuntimeValue) => {
    setPicked({ scopeKey, value: next });
  }, [scopeKey]);
  const runtime = useMemo(
    () => resolveComponentSwitchRuntime(chartType, param, status === 'success' ? options : [], value),
    [chartType, param, status, options, value],
  );
  const gate = resolveComponentSwitchRequestGate({
    hasComponentSwitchParam: Boolean(param),
    optionStatus: status,
    runtimeParams: runtime.params,
  });
  return { optionState, value, onChange, runtime, gate };
};
