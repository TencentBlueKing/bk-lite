import { useCallback } from 'react';
import { useTranslation } from '@/utils/i18n';

import type {
  DashboardLayoutItem,
  FilterBindings,
  FilterValue,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import {
  bindDiscoveredQueryRefs,
  dataVariableFilterSources,
  discoverFollowedFilterParams,
} from '@/app/ops-analysis/utils/widgetDataTransform';
import { canvasFilterSource, createCanvasFilterSync } from '@/app/ops-analysis/utils/canvasFilterSource';
import { buildCanvasFilterDefinitions } from '@/app/ops-analysis/utils/buildCanvasFilterDefinitions';
import {
  syncFilterValuesWithDefinitions as syncFilterValuesForDefinitions,
} from '@/app/ops-analysis/utils/unifiedFilterState';
import {
  collectDashboardNamespaceIds,
} from '@/app/ops-analysis/utils/canvasResources';
import {
  isDashboardWidgetItem,
} from '@/app/ops-analysis/utils/dashboardGroups';
import type { DataVariable } from '@/app/ops-analysis/utils/dataVariable';
import {
  ensureApplicationTopologyCanvasFilter,
  relabelApplicationTopologyFilters,
  withApplicationTopologyFilterBinding,
} from '@/app/ops-analysis/utils/applicationTopologyCanvasFilter';
import {
  applyQuerySourcePatch,
  readWidgetQuerySources,
} from '@/app/ops-analysis/composedLineBar/querySources';

interface UseDashboardLayoutSyncOptions {
  dataSources: DatasourceItem[];
  namespaceDraftId: number | undefined;
  appliedNamespaceId: number | undefined;
  applyQueryState: (
    nextDefinitions: UnifiedFilterDefinition[],
    nextValues: Record<string, FilterValue>,
    nextNamespaceId: number | undefined,
  ) => void;
  setDefinitions: (definitions: UnifiedFilterDefinition[]) => void;
  setFilterValues: (values: Record<string, FilterValue>) => void;
  dataVariables?: DataVariable[];
}

export const buildFiltersFromDashboardLayout = ({
  layout,
  previousDefinitions,
  dataSources,
  dataVariables = [],
  confirmedWidgetId,
}: {
  confirmedWidgetId?: string;
  layout: DashboardLayoutItem[];
  previousDefinitions: UnifiedFilterDefinition[];
  dataSources: DatasourceItem[];
  dataVariables?: DataVariable[];
}): UnifiedFilterDefinition[] => {
  const discoveredParams = discoverFollowedFilterParams(
    [
      ...layout.filter(isDashboardWidgetItem).flatMap((item) => (
        readWidgetQuerySources(item.valueConfig).map((source) =>
          canvasFilterSource('dashboard', source, dataSources, item.i === confirmedWidgetId),
        )
      )),
      ...dataVariableFilterSources(dataVariables, dataSources),
    ],
    previousDefinitions,
  );

  return bindDiscoveredQueryRefs(
    ensureApplicationTopologyCanvasFilter(
      buildCanvasFilterDefinitions(discoveredParams, previousDefinitions),
      layout as Parameters<typeof ensureApplicationTopologyCanvasFilter>[1],
      previousDefinitions,
    ),
    discoveredParams,
  );
};

export const syncDashboardLayoutFilterBindings = (
  nextLayout: DashboardLayoutItem[],
  definitions: UnifiedFilterDefinition[],
  dataSources: DatasourceItem[],
): DashboardLayoutItem[] => {
  const sync = createCanvasFilterSync('dashboard', definitions, dataSources);
  const topologyBinding = (chartType?: string, sceneType?: string) =>
    (bindings: FilterBindings | undefined) => bindings && withApplicationTopologyFilterBinding(
      chartType,
      sceneType,
      Object.keys(bindings).length ? bindings : undefined,
      definitions,
    );

  return nextLayout.map((item) => {
    if (!isDashboardWidgetItem(item)) return item;
    const config = item.valueConfig;
    const sources = readWidgetQuerySources(config);
    if (sources.some((source) => source.slot !== 'only')) {
      const patches = sources.map((source) => sync(source, topologyBinding(source.chartType)));
      return { ...item, valueConfig: applyQuerySourcePatch(config, patches) };
    }
    const valueConfig = sync(config, topologyBinding(config?.chartType, config?.sceneWidgetType));
    return valueConfig === config ? item : { ...item, valueConfig };
  });
};

export const useDashboardLayoutSync = ({
  dataSources,
  namespaceDraftId,
  appliedNamespaceId,
  applyQueryState,
  setDefinitions,
  setFilterValues,
  dataVariables = [],
}: UseDashboardLayoutSyncOptions) => {
  const { t } = useTranslation();
  const buildFiltersFromLayout = useCallback(
    (
      nextLayout: DashboardLayoutItem[],
      previousDefinitions: UnifiedFilterDefinition[],
      confirmedWidgetId?: string,
    ): UnifiedFilterDefinition[] =>
      relabelApplicationTopologyFilters({
        filters: buildFiltersFromDashboardLayout({
          layout: nextLayout,
          confirmedWidgetId,
          previousDefinitions,
          dataSources,
          dataVariables,
        }),
      }, {
        system: t('dashboard.applicationTopologyFilterName'),
        depth: t('dashboard.applicationTopologyDepth'),
      }).filters ?? [],
    [dataSources, dataVariables, t],
  );

  const syncLayoutFilterBindings = useCallback(
    (
      nextLayout: DashboardLayoutItem[],
      definitions: UnifiedFilterDefinition[],
    ) => syncDashboardLayoutFilterBindings(nextLayout, definitions, dataSources),
    [dataSources],
  );

  const syncFilterValuesWithDefinitions = useCallback(
    (
      nextDefinitions: UnifiedFilterDefinition[],
      currentValues: Record<string, FilterValue>,
    ): Record<string, FilterValue> =>
      syncFilterValuesForDefinitions(nextDefinitions, currentValues),
    [],
  );

  const resolveLayoutNamespaceId = useCallback(
    (
      nextLayout: DashboardLayoutItem[],
      canvasDataSources: DatasourceItem[],
    ) => {
      const nextWidgetLayout = nextLayout.filter(isDashboardWidgetItem);

      if (namespaceDraftId !== undefined) {
        return namespaceDraftId;
      }
      if (appliedNamespaceId !== undefined) {
        return appliedNamespaceId;
      }

      const namespaceIds = Array.from(
        collectDashboardNamespaceIds(nextWidgetLayout, canvasDataSources),
      );
      return namespaceIds[0];
    },
    [appliedNamespaceId, namespaceDraftId],
  );

  const syncFilterStateAfterLayoutChange = useCallback(
    (
      nextDefinitions: UnifiedFilterDefinition[],
      nextDraftValues: Record<string, FilterValue>,
      nextAppliedValues: Record<string, FilterValue>,
    ) => {
      setDefinitions(nextDefinitions);
      setFilterValues(nextDraftValues);
      applyQueryState(nextDefinitions, nextAppliedValues, appliedNamespaceId);
    },
    [appliedNamespaceId, applyQueryState, setDefinitions, setFilterValues],
  );

  return {
    buildFiltersFromLayout,
    resolveLayoutNamespaceId,
    syncFilterStateAfterLayoutChange,
    syncFilterValuesWithDefinitions,
    syncLayoutFilterBindings,
  };
};
