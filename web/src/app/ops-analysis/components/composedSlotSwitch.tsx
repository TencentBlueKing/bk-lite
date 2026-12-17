'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

import ComponentParamSwitchControl from '@/app/ops-analysis/components/componentParamSwitchControl';
import { getScreenWidgetScale } from '@/app/ops-analysis/components/widgets/shared/screenMetrics';
import { useDataVariableRuntime } from '@/app/ops-analysis/context/dataVariableRuntime';
import { useParamInputOptions } from '@/app/ops-analysis/hooks/useParamInputOptions';
import type { DatasourceItem, ParamItem } from '@/app/ops-analysis/types/dataSource';
import type {
  FilterValue,
  ScreenRenderContext,
  UnifiedFilterDefinition,
  ValueConfig,
} from '@/app/ops-analysis/types/dashBoard';
import type { WidgetQuerySource } from '@/app/ops-analysis/composedLineBar/querySources';
import { substituteDataVariableUpstream } from '@/app/ops-analysis/utils/dataVariable';
import { datasourceSourceHandle } from '@/app/ops-analysis/utils/filterSourceIdentity';
import {
  readSourceSwitchParam,
  reconcileComponentSwitchSelection,
  resolveComponentSwitchRequestGate,
  resolveComponentSwitchRuntime,
  sameParamValue,
} from '@/app/ops-analysis/utils/componentParamSwitch';
import {
  preferComponentSwitchLiveValue,
  readComponentOptionsQueryUpstream,
} from '@/app/ops-analysis/utils/optionsQueryCandidates';
import {
  dynamicQueryParamsOf,
  resolveOptionsQueryParams,
} from '@/app/ops-analysis/utils/optionsQueryParamRefs';
import { isMultipleSelectInputConfig } from '@/app/ops-analysis/utils/stringParamMultipleMigrate';

export interface ComposedSlotSwitchReport {
  gate: 'ready' | 'pending' | 'blocked';
  runtimeParams: Record<string, unknown>;
}

const READY_REPORT: ComposedSlotSwitchReport = { gate: 'ready', runtimeParams: {} };

const savedSwitchValue = (
  param: ParamItem | undefined,
  multiple: boolean,
): ParamItem['value'] | undefined => {
  const raw = param?.value;
  if (!param) return undefined;
  if (multiple) {
    if (Array.isArray(raw)) {
      const items = raw.filter(
        (item): item is string | number => typeof item === 'string' || typeof item === 'number',
      );
      return items.length > 0 && items.length === raw.length ? items : undefined;
    }
    if (typeof raw === 'string' || typeof raw === 'number') return [raw];
    return undefined;
  }
  return typeof raw === 'string' || typeof raw === 'number' ? raw : undefined;
};

/**
 * 合成图某一路自己的对象切换。
 * 没有这个参数时立刻报告 ready，不挡住另一路取数。
 */
const ComposedSlotSwitch: React.FC<{
  source: WidgetQuerySource;
  dataSource?: DatasourceItem;
  enabled: boolean;
  reloadKey: string;
  filterDefinitions?: UnifiedFilterDefinition[];
  unifiedFilterValues?: Record<string, FilterValue>;
  knownDataSources: DatasourceItem[];
  portalTarget: HTMLElement | null;
  screenRenderContext?: ScreenRenderContext;
  chartThemeMode?: ValueConfig['chartThemeMode'];
  onReport: (report: ComposedSlotSwitchReport) => void;
}> = ({
  source,
  dataSource,
  enabled,
  reloadKey,
  filterDefinitions,
  unifiedFilterValues,
  knownDataSources,
  portalTarget,
  screenRenderContext,
  chartThemeMode,
  onReport,
}) => {
  const param = useMemo(
    () => readSourceSwitchParam(source.chartType, dataSource?.params, source.dataSourceParams),
    [dataSource?.params, source.chartType, source.dataSourceParams],
  );
  const multiple = isMultipleSelectInputConfig(param?.inputConfig);
  const saved = useMemo(() => savedSwitchValue(param, multiple), [multiple, param]);
  const scopeKey = useMemo(() => JSON.stringify({
    dataSource: source.dataSource ?? null,
    param: param?.name ?? null,
    saved: saved ?? null,
  }), [param?.name, saved, source.dataSource]);
  const [picked, setPicked] = useState<{
    scopeKey: string;
    value?: string | number | Array<string | number>;
  }>(() => ({
    scopeKey,
    value: saved as string | number | Array<string | number> | undefined,
  }));
  const value = picked.scopeKey === scopeKey
    ? picked.value
    : saved as string | number | Array<string | number> | undefined;
  const variableColumns = useDataVariableRuntime()?.columns;
  const componentParams = useMemo(
    () => (dataSource?.params?.length
      ? dataSource.params.map((item) => {
        const override = source.dataSourceParams?.find((savedParam) => savedParam.name === item.name);
        return override ? { ...item, ...override } : item;
      })
      : (source.dataSourceParams ?? [])),
    [dataSource?.params, source.dataSourceParams],
  );
  const query = useMemo(() => resolveOptionsQueryParams(
    dynamicQueryParamsOf(param?.inputConfig),
    (ref) => preferComponentSwitchLiveValue(
      ref,
      substituteDataVariableUpstream(readComponentOptionsQueryUpstream({
        ref,
        componentParams,
        definitions: filterDefinitions ?? [],
        filterBindings: source.filterBindings,
        sourceHandle: datasourceSourceHandle(dataSource ?? {}),
        readFilterValue: (id) => (
          unifiedFilterValues && Object.prototype.hasOwnProperty.call(unifiedFilterValues, id)
            ? unifiedFilterValues[id]
            : undefined
        ),
      }), variableColumns),
      param ? { name: param.name, value } : undefined,
    ),
  ), [
    componentParams,
    dataSource,
    filterDefinitions,
    param,
    source.filterBindings,
    unifiedFilterValues,
    value,
    variableColumns,
  ]);
  const optionState = useParamInputOptions(
    param?.inputConfig,
    {
      suppressErrorNotification: true,
      fallbackErrorMessage: '',
      knownDataSources,
    },
    {
      enabled: enabled && Boolean(param),
      reloadKey,
      resolvedQueryParams: query.params,
      optionsBlocked: query.blocked,
      optionsBlockReason: query.blockReason,
    },
  );

  useEffect(() => {
    setPicked((previous) => (
      previous.scopeKey === scopeKey
        ? previous
        : {
          scopeKey,
          value: saved as string | number | Array<string | number> | undefined,
        }
    ));
  }, [saved, scopeKey]);

  useEffect(() => {
    if (!param) return;
    if (
      optionState.status !== 'success'
      && optionState.status !== 'blocked'
      && optionState.status !== 'error'
    ) return;
    setPicked((previous) => {
      const current = previous.scopeKey === scopeKey ? previous.value : saved;
      if (optionState.status === 'error') {
        return previous.scopeKey === scopeKey
          ? previous
          : {
            scopeKey,
            value: saved as string | number | Array<string | number> | undefined,
          };
      }
      const reconciled = optionState.status === 'blocked'
        ? null
        : reconcileComponentSwitchSelection(current, optionState.options, multiple);
      const nextValue = reconciled == null
        ? undefined
        : reconciled as string | number | Array<string | number>;
      if (previous.scopeKey === scopeKey && sameParamValue(nextValue, previous.value)) {
        return previous;
      }
      return { scopeKey, value: nextValue };
    });
  }, [multiple, optionState.options, optionState.status, param, saved, scopeKey]);

  const runtime = param
    ? resolveComponentSwitchRuntime(
      source.chartType,
      param,
      optionState.status === 'success' ? optionState.options : [],
      value,
    )
    : { value: undefined, params: {} as Record<string, unknown> };
  const gate = resolveComponentSwitchRequestGate({
    hasComponentSwitchParam: Boolean(param),
    optionStatus: param ? optionState.status : 'success',
    runtimeParams: runtime.params,
  });
  const paramsKey = JSON.stringify(gate === 'ready' ? runtime.params : {});
  const paramsRef = useRef(runtime.params);
  paramsRef.current = runtime.params;
  const onReportRef = useRef(onReport);
  onReportRef.current = onReport;

  useEffect(() => {
    if (!param) {
      onReportRef.current(READY_REPORT);
      return;
    }
    onReportRef.current({
      gate,
      runtimeParams: gate === 'ready' ? paramsRef.current : {},
    });
  }, [gate, param, paramsKey]);

  if (!param || !portalTarget || optionState.status !== 'success' || optionState.options.length === 0) {
    return null;
  }

  return createPortal(
    <ComponentParamSwitchControl
      inputConfig={param.inputConfig}
      options={optionState.options}
      value={runtime.value}
      onChange={(next) => setPicked({ scopeKey, value: next })}
      chartThemeMode={chartThemeMode}
      scale={getScreenWidgetScale(screenRenderContext)}
      screenDensity={screenRenderContext?.enabled ? screenRenderContext.screenDensity : undefined}
      layoutMode={screenRenderContext?.enabled ? screenRenderContext.layoutMode : undefined}
      fitScale={screenRenderContext?.enabled ? screenRenderContext.fitScale : undefined}
    />,
    portalTarget,
  );
};

export default ComposedSlotSwitch;
