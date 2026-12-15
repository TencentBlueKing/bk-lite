import { useCallback, useEffect } from 'react';
import type React from 'react';
import type { Graph } from '@antv/x6';
import { buildDefaultFilterBindings } from '@/app/ops-analysis/utils/widgetDataTransform';
import { datasourceSourceHandle } from '@/app/ops-analysis/utils/filterSourceIdentity';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import type {
  FilterValue,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';
import type { TopologyNodeData } from '@/app/ops-analysis/types/topology';
import { collectTopologyNamespaceIds } from '@/app/ops-analysis/utils/canvasResources';
import {
  buildFiltersFromNodes,
  syncFilterValuesWithDefinitions,
} from '../utils/namespaceUtils';
import {
  buildFilterConfigConfirmSnapshot,
  fillMissingOrganizationFilterValues,
} from '@/app/ops-analysis/utils/unifiedFilterState';

type RefreshScope =
  | 'filter-search'
  | 'namespace-search'
  | 'combined-search'
  | 'reload'
  | 'periodic'
  | 'visibility';

interface NamespaceOption {
  value: number;
}

interface PostMutationPayload {
  definitions: UnifiedFilterDefinition[];
  appliedValues: Record<string, FilterValue>;
  dataSources: DatasourceItem[];
  namespaceId: number | undefined;
}

interface UseTopologyRefreshControllerParams {
  graphInstance: Graph | null;
  namespaceOptions: NamespaceOption[];
  refreshTimerRef: React.MutableRefObject<NodeJS.Timeout | null>;
  dataSources: DatasourceItem[];
  definitions: UnifiedFilterDefinition[];
  filterValues: Record<string, FilterValue>;
  appliedFilterValues: Record<string, FilterValue>;
  appliedNamespaceId: number | undefined;
  namespaceDraftId: number | undefined;
  setAppliedFilterValues: React.Dispatch<
    React.SetStateAction<Record<string, FilterValue>>
  >;
  setAppliedNamespaceId: (value: number | undefined) => void;
  setDefinitions: (definitions: UnifiedFilterDefinition[]) => void;
  setFilterValues: (values: Record<string, FilterValue>) => void;
  setNamespaceDraftId: (value: number | undefined) => void;
  setNodeChangeKey: React.Dispatch<React.SetStateAction<number>>;
  syncTopologyCanvasResources: () => Promise<DatasourceItem[] | null>;
  refreshAllSingleValueNodes: (
    values?: Record<string, FilterValue>,
    definitions?: UnifiedFilterDefinition[],
    namespaceId?: number,
    dataSources?: DatasourceItem[],
    shouldRefreshNode?: (
      nodeData: TopologyNodeData,
      dataSource?: DatasourceItem,
    ) => boolean,
    options?: { silent?: boolean },
  ) => void;
  refreshAllChartNodes: (
    values?: Record<string, FilterValue>,
    definitions?: UnifiedFilterDefinition[],
    dataSources?: DatasourceItem[],
    namespaceId?: number,
    shouldRefreshNode?: (
      nodeData: TopologyNodeData,
      dataSource?: DatasourceItem,
    ) => boolean,
    options?: { silent?: boolean },
  ) => void;
  updateDefinitions: (definitions: UnifiedFilterDefinition[]) => void;
  organizationId?: string | number | null;
}

export const useTopologyRefresh = ({
  graphInstance,
  namespaceOptions,
  refreshTimerRef,
  dataSources,
  definitions,
  filterValues,
  appliedFilterValues,
  appliedNamespaceId,
  namespaceDraftId,
  setAppliedFilterValues,
  setAppliedNamespaceId,
  setDefinitions,
  setFilterValues,
  setNamespaceDraftId,
  setNodeChangeKey,
  syncTopologyCanvasResources,
  refreshAllSingleValueNodes,
  refreshAllChartNodes,
  updateDefinitions,
  organizationId,
}: UseTopologyRefreshControllerParams) => {
  const refreshTopologyNodes = useCallback(
    (
      scope: RefreshScope,
      nextValues = appliedFilterValues,
      nextDefinitions = definitions,
      nextNamespaceId = appliedNamespaceId,
    ) => {
      let shouldRefreshNode:
        | ((nodeData: TopologyNodeData, dataSource?: DatasourceItem) => boolean)
        | undefined;

      if (scope !== 'reload' && scope !== 'periodic' && scope !== 'visibility') {
        shouldRefreshNode = (
          nodeData: TopologyNodeData,
          dataSource?: DatasourceItem,
        ) => {
          const bindings = buildDefaultFilterBindings(
            nodeData.valueConfig?.dataSourceParams?.length
              ? nodeData.valueConfig.dataSourceParams
              : dataSource?.params,
            nextDefinitions,
            nodeData.valueConfig?.filterBindings,
            dataSource ? datasourceSourceHandle(dataSource) : undefined,
          );
          const hasActiveFilterBinding = Boolean(
            bindings && Object.values(bindings).some((enabled) => enabled),
          );
          const usesNamespace = Boolean(
            Array.isArray(dataSource?.namespaces) &&
            dataSource.namespaces.length > 0,
          );

          if (scope === 'filter-search') {
            return hasActiveFilterBinding;
          }
          if (scope === 'namespace-search') {
            return usesNamespace;
          }

          return hasActiveFilterBinding || usesNamespace;
        };
      }

      const silent = scope === 'periodic' || scope === 'visibility';
      refreshAllSingleValueNodes(
        nextValues,
        nextDefinitions,
        nextNamespaceId,
        dataSources,
        shouldRefreshNode,
        silent ? { silent: true } : undefined,
      );
      refreshAllChartNodes(
        nextValues,
        nextDefinitions,
        dataSources,
        nextNamespaceId,
        shouldRefreshNode,
        silent ? { silent: true } : undefined,
      );
    },
    [
      appliedFilterValues,
      appliedNamespaceId,
      dataSources,
      definitions,
      refreshAllChartNodes,
      refreshAllSingleValueNodes,
    ],
  );

  useEffect(() => {
    if (
      !graphInstance ||
      namespaceOptions.length === 0 ||
      appliedNamespaceId !== undefined
    ) {
      return;
    }

    const initialNamespaceId = namespaceOptions[0].value;
    setNamespaceDraftId(initialNamespaceId);
    setAppliedNamespaceId(initialNamespaceId);
    refreshTopologyNodes(
      'namespace-search',
      appliedFilterValues,
      definitions,
      initialNamespaceId,
    );
  }, [
    graphInstance,
    namespaceOptions,
    appliedNamespaceId,
    appliedFilterValues,
    definitions,
    refreshTopologyNodes,
    setAppliedNamespaceId,
    setNamespaceDraftId,
  ]);

  const clearRefreshTimer = useCallback(() => {
    if (refreshTimerRef.current) {
      clearInterval(refreshTimerRef.current);
      refreshTimerRef.current = null;
    }
  }, [refreshTimerRef]);

  const handleRefresh = useCallback(() => {
    setAppliedFilterValues(filterValues);
    setAppliedNamespaceId(namespaceDraftId);
    refreshTopologyNodes('reload', filterValues, definitions, namespaceDraftId);
  }, [
    definitions,
    filterValues,
    namespaceDraftId,
    refreshTopologyNodes,
    setAppliedFilterValues,
    setAppliedNamespaceId,
  ]);

  const handleFilterSearch = useCallback(
    (values: Record<string, FilterValue>) => {
      const namespaceChanged = namespaceDraftId !== appliedNamespaceId;
      const nextValues = fillMissingOrganizationFilterValues(
        definitions,
        values,
        organizationId,
      );
      setFilterValues(nextValues);
      setAppliedFilterValues(nextValues);
      setAppliedNamespaceId(namespaceDraftId);
      refreshTopologyNodes(
        namespaceChanged ? 'combined-search' : 'filter-search',
        nextValues,
        definitions,
        namespaceDraftId,
      );
    },
    [
      appliedNamespaceId,
      definitions,
      namespaceDraftId,
      organizationId,
      refreshTopologyNodes,
      setAppliedFilterValues,
      setAppliedNamespaceId,
      setFilterValues,
    ],
  );

  const handleFilterConfigConfirm = useCallback(
    (newDefinitions: UnifiedFilterDefinition[]) => {
      const snapshot = buildFilterConfigConfirmSnapshot(
        newDefinitions,
        filterValues,
        appliedFilterValues,
        definitions,
      );
      updateDefinitions(snapshot.definitions);
      setFilterValues(snapshot.filterValues);
      setAppliedFilterValues(snapshot.appliedFilterValues);
    },
    [
      appliedFilterValues,
      definitions,
      filterValues,
      setAppliedFilterValues,
      setFilterValues,
      updateDefinitions,
    ],
  );

  const resolveTopologyNamespaceId = useCallback(
    (canvasDataSources: DatasourceItem[]) => {
      if (namespaceDraftId !== undefined) {
        return namespaceDraftId;
      }
      if (appliedNamespaceId !== undefined) {
        return appliedNamespaceId;
      }

      const namespaceIds = Array.from(
        collectTopologyNamespaceIds(graphInstance, canvasDataSources),
      );
      return namespaceIds[0];
    },
    [appliedNamespaceId, graphInstance, namespaceDraftId],
  );

  const scheduleTopologyPostMutation = useCallback(
    (callback?: (payload: PostMutationPayload) => void) => {
      setTimeout(() => {
        const newDefinitions = buildFiltersFromNodes(
          graphInstance,
          dataSources,
          definitions,
        );
        const syncedValues = syncFilterValuesWithDefinitions(
          newDefinitions,
          filterValues,
        );
        const nextAppliedValues = syncFilterValuesWithDefinitions(
          newDefinitions,
          appliedFilterValues,
        );

        setDefinitions(newDefinitions);
        setFilterValues(syncedValues);
        setAppliedFilterValues(nextAppliedValues);
        setNodeChangeKey((prev) => prev + 1);
        void syncTopologyCanvasResources().then((canvasDataSources) => {
          if (canvasDataSources == null) return;
          callback?.({
            definitions: newDefinitions,
            appliedValues: nextAppliedValues,
            dataSources: canvasDataSources,
            namespaceId: resolveTopologyNamespaceId(canvasDataSources),
          });
        });
      }, 100);
    },
    [
      appliedFilterValues,
      dataSources,
      definitions,
      filterValues,
      graphInstance,
      resolveTopologyNamespaceId,
      setAppliedFilterValues,
      setDefinitions,
      setFilterValues,
      setNodeChangeKey,
      syncTopologyCanvasResources,
    ],
  );

  const scheduleTopologyInitialization = useCallback((callback: () => void) => {
    setTimeout(callback, 100);
  }, []);

  const rebuildFiltersFromNodes = useCallback(() => {
    scheduleTopologyPostMutation();
  }, [scheduleTopologyPostMutation]);

  return {
    clearRefreshTimer,
    handleFilterConfigConfirm,
    handleFilterSearch,
    handleRefresh,
    rebuildFiltersFromNodes,
    refreshTopologyNodes,
    scheduleTopologyInitialization,
    scheduleTopologyPostMutation,
  };
};
