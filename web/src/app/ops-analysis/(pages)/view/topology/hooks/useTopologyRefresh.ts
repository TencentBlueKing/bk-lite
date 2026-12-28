import { useCallback, useEffect } from 'react';
import type React from 'react';
import type { Graph } from '@antv/x6';
import { buildDefaultFilterBindings } from '@/app/ops-analysis/utils/widgetDataTransform';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import type {
  FilterValue,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';
import type { TopologyNodeQuery, TopologyNodeRefresh } from './useGraphData';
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

interface UseTopologyRefreshControllerParams {
  graphInstance: Graph | null;
  namespaceOptions: NamespaceOption[];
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
  refreshDataNodes: (request: TopologyNodeRefresh) => void;
  updateDefinitions: (definitions: UnifiedFilterDefinition[]) => void;
  organizationId?: string | number | null;
}

export const useTopologyRefresh = ({
  graphInstance,
  namespaceOptions,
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
  refreshDataNodes,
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
      let shouldRefreshNode: TopologyNodeRefresh['shouldRefreshNode'];
      if (scope !== 'reload' && scope !== 'periodic' && scope !== 'visibility') {
        shouldRefreshNode = (nodeData, dataSource) => {
          const bindings = buildDefaultFilterBindings(
            nodeData.valueConfig?.dataSourceParams?.length
              ? nodeData.valueConfig.dataSourceParams
              : dataSource?.params,
            nextDefinitions,
            nodeData.valueConfig?.filterBindings,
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
      refreshDataNodes({
        phase: 'refresh',
        appliedValues: nextValues,
        definitions: nextDefinitions,
        namespaceId: nextNamespaceId,
        dataSources,
        shouldRefreshNode,
        options: silent ? { silent: true } : undefined,
      });
    },
    [appliedFilterValues, appliedNamespaceId, dataSources, definitions, refreshDataNodes],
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
    (callback?: (payload: TopologyNodeQuery) => void, confirmedNodeId?: string) => {
      setTimeout(() => {
        const newDefinitions = buildFiltersFromNodes(
          graphInstance,
          dataSources,
          definitions,
          confirmedNodeId,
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

  const rebuildFiltersFromNodes = useCallback(() => {
    scheduleTopologyPostMutation();
  }, [scheduleTopologyPostMutation]);

  return {
    handleFilterConfigConfirm,
    handleFilterSearch,
    handleRefresh,
    rebuildFiltersFromNodes,
    refreshTopologyNodes,
    scheduleTopologyPostMutation,
  };
};
