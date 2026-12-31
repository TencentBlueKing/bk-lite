'use client';

import useLatestRef from '@/hooks/useLatestRef';
import React, { useEffect, useMemo } from 'react';
import { createPortal } from 'react-dom';

import ComponentParamSwitchControl from '@/app/ops-analysis/components/componentParamSwitchControl';
import { getScreenWidgetScale } from '@/app/ops-analysis/components/widgets/shared/screenMetrics';
import { useDataVariableRuntime } from '@/app/ops-analysis/context/dataVariableRuntime';
import { useComponentSwitchSelection } from '@/app/ops-analysis/hooks/useComponentSwitchSelection';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import type {
  FilterValue,
  ScreenRenderContext,
  UnifiedFilterDefinition,
  ValueConfig,
} from '@/app/ops-analysis/types/dashBoard';
import type { WidgetQuerySource } from '@/app/ops-analysis/composedLineBar/querySources';
import {
  mergeSavedDataSourceParams,
  readSavedSwitchValue,
  readSourceSwitchParam,
} from '@/app/ops-analysis/utils/componentParamSwitch';
import { prefersCatalogOptionDeps } from '@/app/ops-analysis/utils/componentFilterOptions';
import { isMultipleSelectInputConfig } from '@/app/ops-analysis/utils/stringParamMultipleMigrate';

export interface ComposedSlotSwitchReport {
  gate: 'ready' | 'pending' | 'blocked';
  runtimeParams: Record<string, unknown>;
}

const READY_REPORT: ComposedSlotSwitchReport = { gate: 'ready', runtimeParams: {} };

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
  const componentParams = useMemo(
    () => mergeSavedDataSourceParams(dataSource?.params, source.dataSourceParams, {
      preferCatalogOptionDeps: prefersCatalogOptionDeps(dataSource),
    }),
    [dataSource, source.dataSourceParams],
  );
  const param = useMemo(
    () => readSourceSwitchParam(source.chartType, dataSource?.params, source.dataSourceParams, {
      preferCatalogOptionDeps: prefersCatalogOptionDeps(dataSource),
    }),
    [dataSource, source.chartType, source.dataSourceParams],
  );
  const multiple = isMultipleSelectInputConfig(param?.inputConfig);
  const saved = useMemo(() => readSavedSwitchValue(param?.value, multiple), [multiple, param]);
  const scopeKey = useMemo(() => JSON.stringify({
    dataSource: source.dataSource ?? null,
    param: param?.name ?? null,
    saved: saved ?? null,
  }), [param?.name, saved, source.dataSource]);
  const variableColumns = useDataVariableRuntime()?.columns;
  const { optionState, runtime, gate, onChange } = useComponentSwitchSelection({
    mode: 'slot',
    chartType: source.chartType,
    param,
    componentParams,
    multiple,
    scopeKey,
    saved,
    filterBindings: source.filterBindings,
    filterDefinitions,
    unifiedFilterValues,
    variableColumns,
    loaderOptions: {
      suppressErrorNotification: true,
      fallbackErrorMessage: '',
      knownDataSources,
    },
    request: { enabled: enabled && Boolean(param), reloadKey },
  });
  const paramsKey = JSON.stringify(gate === 'ready' ? runtime.params : {});
  const paramsRef = useLatestRef(runtime.params);
  const onReportRef = useLatestRef(onReport);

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
      onChange={onChange}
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
