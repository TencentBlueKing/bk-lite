/**
 * useGraphData Hook
 * 
 * 拓扑图数据管理核心 Hook，负责数据持久化、序列化和加载功能
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Graph as X6Graph, Node, Edge } from '@antv/x6';
import { message } from 'antd';
import { deliverWidgetCsvExport } from '@/app/ops-analysis/context/widgetCsvExportRegistry';
import { isTablePageOnlyChange } from '@/app/ops-analysis/utils/widgetCsvExport';
import { readExplicitPagePair } from '@/app/ops-analysis/utils/tablePagination';
import { requiredParamsMessage } from '@/app/ops-analysis/utils/requiredParams';
import { fetchWidgetData, resolveWidgetRequest, resolveEffectiveFilterBindings } from '@/app/ops-analysis/utils/widgetDataTransform';
import { getRequestErrorMessage } from '@/app/ops-analysis/utils/requestError';
import { isTransportCanceled } from '@/utils/requestCancellation';
import { normalizeCanvasRefreshInterval } from '@/app/ops-analysis/utils/canvasRefreshInterval';
import { normalizeStoredFilterDefinitions } from '@/app/ops-analysis/utils/unifiedFilterState';
import {
  beginMappedOwnerRequest,
  finishMappedOwnerRequest,
  isStartedOwnerRequest,
} from '@/app/ops-analysis/utils/canvasRefreshTimer';
import { useTranslation } from '@/utils/i18n';
import { useTopologyApi } from '@/app/ops-analysis/api/topology';
import { readPlaybackInitialDetail, usePlaybackInitialDetail } from '@/app/ops-analysis/context/playbackInitialDetail';
import { useDataSourceApi, withRuntimeSourceDataErrorSuppression } from '@/app/ops-analysis/api/dataSource';
import { singleValueSourceReady } from '@/app/ops-analysis/utils/scalarReduction';
import type {
  EdgeConnectionType,
  EdgeCreationData,
  TopologyNodeData,
  SerializedEdge,
  TopologyViewSets,
} from '@/app/ops-analysis/types/topology';
import type { ValueConfig, UnifiedFilterDefinition, FilterValue } from '@/app/ops-analysis/types/dashBoard';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import { DirItem } from '@/app/ops-analysis/types';
import { getEdgeStyleWithLabel } from '../utils/topologyUtils';
import { createNodeByType } from '../utils/registerNode';

export interface TopologyNodeQuery {
  definitions: UnifiedFilterDefinition[];
  appliedValues: Record<string, FilterValue>;
  dataSources: DatasourceItem[];
  namespaceId: number | undefined;
}

export interface TopologyNodeRefresh extends TopologyNodeQuery {
  phase: 'initial' | 'refresh';
  shouldRefreshNode?: (nodeData: TopologyNodeData, dataSource?: DatasourceItem) => boolean;
  options?: { silent?: boolean };
}

type TableQueryParams = Record<string, unknown>;

const isTableLikeChartType = (chartType?: string) =>
  chartType === 'table' || chartType === 'eventTable';

type LoadedEdgeData = EdgeCreationData & {
  arrowDirection: EdgeConnectionType;
  vertices: SerializedEdge['vertices'];
  styleConfig: SerializedEdge['styleConfig'];
};

const normalizeEdgeLineType = (
  lineType: SerializedEdge['lineType'],
): EdgeCreationData['lineType'] =>
  lineType === 'network_line' ? 'network_line' : 'common_line';

const isTopologyRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

const createLoadedEdgeData = (edgeConfig: SerializedEdge): LoadedEdgeData => ({
  lineType: normalizeEdgeLineType(edgeConfig.lineType),
  lineName: edgeConfig.lineName,
  arrowDirection: edgeConfig.arrowDirection || 'single',
  sourceInterface: edgeConfig.sourceInterface,
  targetInterface: edgeConfig.targetInterface,
  vertices: edgeConfig.vertices || [],
  styleConfig: edgeConfig.styleConfig,
  config: isTopologyRecord(edgeConfig.config) ? edgeConfig.config : undefined,
});

const serializeNodeConfig = (nodeData: TopologyNodeData, nodeType: string): Record<string, unknown> | undefined => {
  const styleConfigMapping: Record<string, string[]> = {
    'single-value': ['textColor', 'fontSize', 'backgroundColor', 'borderColor', 'nameColor', 'nameFontSize', 'thresholdColors'],
    'basic-shape': ['width', 'height', 'backgroundColor', 'borderColor', 'borderWidth', 'lineType', 'shapeType'],
    icon: ['width', 'height', 'backgroundColor', 'borderColor', 'fontSize', 'textColor', 'iconPadding', 'textDirection'],
    text: ['width', 'height', 'fontSize', 'fontWeight', 'textColor', 'backgroundColor', 'borderColor'],
    chart: ['width', 'height'],
  };

  const fields = styleConfigMapping[nodeType] || [];
  const styleConfig: Record<string, unknown> = {};

  fields.forEach((field) => {
    const styleConfigData = nodeData.styleConfig as Record<string, unknown> | undefined;
    if (styleConfigData?.[field] !== undefined) {
      styleConfig[field] = styleConfigData[field];
    }
  });

  return Object.keys(styleConfig).length > 0 ? styleConfig : undefined;
};

export const useGraphData = (
  graphInstance: X6Graph | null,
  startLoadingAnimation: (node: Node) => void,
  handleSaveCallback?: () => void
) => {
  const { t } = useTranslation();
  const [loading, setLoading] = useState(false);
  const playbackDetail = usePlaybackInitialDetail();
  const { saveTopology, getTopologyDetail } = useTopologyApi();
  const { getSourceDataByApiId } = useDataSourceApi();
  const getRuntimeSourceDataByApiId = useMemo(
    () => withRuntimeSourceDataErrorSuppression(getSourceDataByApiId),
    [getSourceDataByApiId],
  );
  
  const tableQueryParamsRef = useRef<Map<string, TableQueryParams>>(new Map());
  const chartFetchGenerationRef = useRef<Map<string, number>>(new Map());
  const chartInflightCountRef = useRef<Map<string, number>>(new Map());
  const chartAbortRef = useRef<Map<string, AbortController>>(new Map());
  const chartAbortLifecycleRef = useRef(0);

  const abortInflightChartRequests = useCallback(() => {
    chartAbortRef.current.forEach((controller) => controller.abort());
    chartAbortRef.current.clear();
    chartFetchGenerationRef.current.forEach((generation, nodeId) => {
      chartFetchGenerationRef.current.set(nodeId, generation + 1);
    });
  }, []);

  useEffect(() => {
    const lifecycle = ++chartAbortLifecycleRef.current;
    return () => {
      const controllers = Array.from(chartAbortRef.current.values());
      queueMicrotask(() => {
        if (chartAbortLifecycleRef.current !== lifecycle) return;
        controllers.forEach((controller) => controller.abort());
      });
    };
  }, []);

  const getEffectiveTableQueryParams = useCallback((
    valueConfig: ValueConfig,
    queryParams?: TableQueryParams,
  ) => {
    if (!isTableLikeChartType(valueConfig.chartType)) {
      return queryParams;
    }

    return queryParams ?? readExplicitPagePair(valueConfig.dataSourceParams);
  }, []);

  const serializeTopologyData = useCallback((): { nodes: TopologyNodeData[]; edges: SerializedEdge[] } => {
    if (!graphInstance) return { nodes: [], edges: [] };

    const nodes = graphInstance.getNodes().map((node: Node) => {
      const nodeData = node.getData();
      const position = node.getPosition();
      const zIndex = node.getZIndex();
      const serializedNode: TopologyNodeData = {
        id: nodeData.id,
        type: nodeData.type,
        name: nodeData.name,
        unit: nodeData.unit,
        conversionFactor: nodeData.conversionFactor,
        decimalPlaces: nodeData.decimalPlaces,
        description: nodeData.description || '',
        position,
        zIndex: zIndex || 0,
        logoType: nodeData.logoType,
        logoIcon: nodeData.logoIcon,
        logoUrl: nodeData.logoUrl,
        valueConfig: nodeData.valueConfig,
        styleConfig: serializeNodeConfig(nodeData, nodeData.type),
      };

      return serializedNode;
    });

    const edges = graphInstance.getEdges().map((edge: Edge): SerializedEdge => {
      const edgeData = edge.getData();
      const vertices = edge.getVertices();

      return {
        id: edge.id,
        source: edge.getSourceCellId(),
        target: edge.getTargetCellId(),
        sourcePort: edge.getSourcePortId(),
        targetPort: edge.getTargetPortId(),
        lineType: edgeData?.lineType || 'common_line',
        lineName: edgeData?.lineName || '',
        arrowDirection: edgeData?.arrowDirection || 'single',
        sourceInterface: edgeData?.sourceInterface,
        targetInterface: edgeData?.targetInterface,
        vertices: vertices || [],
        styleConfig: edgeData?.styleConfig,
        config: edgeData?.config ? {
          strokeColor: edgeData.config.strokeColor,
          strokeWidth: edgeData.config.strokeWidth,
        } : undefined,
      };
    });

    return { nodes, edges };
  }, [graphInstance]);

  const handleSaveTopology = useCallback(async (
    selectedTopology: DirItem,
    filters?: UnifiedFilterDefinition[],
  ) => {
    if (!selectedTopology?.data_id) {
      message.error(t('topology.saveTopologySelectMsg'));
      return false;
    }

    setLoading(true);
    try {
      const topologyData = serializeTopologyData();
      const saveData: Record<string, unknown> = {
        name: selectedTopology.name,
        view_sets: {
          nodes: topologyData.nodes,
          edges: topologyData.edges,
          ...(filters && filters.length > 0 ? { filters } : {}),
        },
      };

      await saveTopology(selectedTopology.data_id, saveData);
      handleSaveCallback?.();
      message.success(t('topology.saveTopologySuccess'));
      return true;
    } catch (error) {
      message.error(t('topology.saveTopologyFailed') + String(error));
      return false;
    } finally {
      setLoading(false);
    }
  }, [serializeTopologyData, saveTopology, handleSaveCallback]);

  const readChartCsvRuntime = useCallback((nodeId: string) => {
    if (!graphInstance) return null;
    const cell = graphInstance.getCellById(nodeId);
    if (!cell?.isNode()) return null;
    const data = cell.getData() || {};
    const dataSourceId = data.valueConfig?.dataSource;
    return {
      chartType: data.valueConfig?.chartType,
      rawData: data.rawData,
      config: data.valueConfig,
      dataSource: data.dataSource,
      tableQueryParams: data.tableQueryParams,
      requestParams: data.csvRequestParams,
      loading: Boolean(data.isLoading),
      requestGeneration: Number(data.csvRequestGeneration) || 0,
      dataSourceId: typeof dataSourceId === 'number' ? dataSourceId : undefined,
      fetchSourceData: typeof dataSourceId === 'number'
        ? async (params: Record<string, unknown>) => {
          const result = await getRuntimeSourceDataByApiId(dataSourceId, params);
          return result?.data;
        }
        : undefined,
    };
  }, [getRuntimeSourceDataByApiId, graphInstance]);

  const exportChartCsv = useCallback(async (nodeId: string, title: string) => {
    const runtime = readChartCsvRuntime(nodeId);
    if (!runtime) return;
    await deliverWidgetCsvExport(
      runtime,
      { title },
      t,
      () => readChartCsvRuntime(nodeId) ?? {
        ...runtime,
        tableQueryParams: { stale: true },
      },
    );
  }, [readChartCsvRuntime, t]);

  const loadChartNodeData = useCallback(async (
    nodeId: string,
    valueConfig: ValueConfig,
    unifiedFilterValues?: Record<string, FilterValue>,
    filterDefinitions?: UnifiedFilterDefinition[],
    dataSource?: DatasourceItem,
    namespaceId?: number,
    tableQueryParams?: TableQueryParams,
    options?: { silent?: boolean; pageOnly?: boolean },
  ) => {
    if (!graphInstance || !valueConfig.dataSource) return;

    const node = graphInstance.getCellById(nodeId);
    if (!node) return;
    const silent = options?.silent === true;
    const gate = beginMappedOwnerRequest(
      chartFetchGenerationRef.current,
      chartInflightCountRef.current,
      nodeId,
      silent,
    );
    if (!isStartedOwnerRequest(gate)) {
      return;
    }
    const generation = gate.generation;
    const isCurrent = () =>
      chartFetchGenerationRef.current.get(nodeId) === generation;
    chartAbortRef.current.get(nodeId)?.abort();
    const controller = new AbortController();
    chartAbortRef.current.set(nodeId, controller);
    const previousData = node.getData();
    if (!silent && !options?.pageOnly) {
      const nextGeneration = (Number(previousData?.csvRequestGeneration) || 0) + 1;
      node.setData({
        ...previousData,
        isLoading: true,
        csvRequestGeneration: nextGeneration,
      }, { overwrite: true });
    }

    try {
      const effectiveFilterBindings = resolveEffectiveFilterBindings(
        valueConfig.dataSourceParams || [],
        filterDefinitions || [],
        valueConfig.filterBindings,
      );
      
      const extraParams: TableQueryParams = {};
      if (namespaceId !== undefined) {
        extraParams.namespace_id = namespaceId;
      }
      if (tableQueryParams) {
        Object.assign(extraParams, tableQueryParams);
      }
      const requestExtraParams = Object.keys(extraParams).length > 0 ? extraParams : undefined;
      const request = {
        config: valueConfig,
        dataSource,
        extraParams: requestExtraParams,
        unifiedFilterValues,
        filterBindings: effectiveFilterBindings,
        filterDefinitions,
        chartType: valueConfig.chartType,
        t,
      };
      const { params: csvRequestParams, missing } = resolveWidgetRequest(request);
      if (!csvRequestParams) {
        node.setData({
          ...node.getData(),
          isLoading: false,
          rawData: null,
          csvRequestParams: null,
          hasError: true,
          errorMessage: requiredParamsMessage(missing, t, filterDefinitions, effectiveFilterBindings)
            || t('dashboard.noData'),
        }, { overwrite: true });
        return;
      }
      const chartData = await fetchWidgetData({
        ...request,
        getSourceDataByApiId: (sourceId, params) =>
          getRuntimeSourceDataByApiId(sourceId, params, controller.signal),
        throwError: true,
      });

      if (!isCurrent()) return;
      const currentNodeData = node.getData();
      node.setData({
        ...currentNodeData,
        isLoading: false,
        rawData: chartData,
        hasError: false,
        errorMessage: undefined,
        dataSource,
        csvRequestParams,
        tableQueryParams: tableQueryParams ?? {},
        onExportCsv: exportChartCsv,
      }, { overwrite: true });
    } catch (error) {
      if (isTransportCanceled(error) || !isCurrent()) return;
      const currentNodeData = node.getData();
      if (silent && currentNodeData?.rawData) {
        node.setData({
          ...currentNodeData,
          isLoading: false,
        }, { overwrite: true });
        return;
      }
      node.setData({
        ...currentNodeData,
        isLoading: false,
        rawData: silent ? currentNodeData?.rawData ?? previousData?.rawData ?? null : null,
        hasError: true,
        errorMessage: getRequestErrorMessage(error, t('dashboard.dataFetchFailed')),
      }, { overwrite: true });
    } finally {
      if (chartAbortRef.current.get(nodeId) === controller) {
        chartAbortRef.current.delete(nodeId);
      }
      finishMappedOwnerRequest(
        chartFetchGenerationRef.current,
        chartInflightCountRef.current,
        nodeId,
        generation,
      );
    }
  }, [exportChartCsv, graphInstance, getRuntimeSourceDataByApiId, t]);

  const handleTableQueryChange = useCallback((
    nodeId: string,
    queryParams: TableQueryParams,
    unifiedFilterValues?: Record<string, FilterValue>,
    filterDefinitions?: UnifiedFilterDefinition[],
    dataSources?: DatasourceItem[],
    namespaceId?: number
  ) => {
    if (!graphInstance) return;

    const node = graphInstance.getCellById(nodeId);
    if (!node) return;

    const nodeData = node.getData();
    if (
      nodeData.type !== 'chart' ||
      !isTableLikeChartType(nodeData.valueConfig?.chartType)
    ) return;

    const nextQueryParams = getEffectiveTableQueryParams(
      nodeData.valueConfig,
      queryParams,
    );
    const previousQueryParams = tableQueryParamsRef.current.get(nodeId);
    if (
      previousQueryParams &&
      JSON.stringify(previousQueryParams) === JSON.stringify(nextQueryParams)
    ) {
      return;
    }

    tableQueryParamsRef.current.set(nodeId, nextQueryParams);
    const pageOnly = isTablePageOnlyChange(previousQueryParams, nextQueryParams);

    node.setData({ ...nodeData, isLoading: true, hasError: false, errorMessage: undefined }, { overwrite: true });

    const dataSource = dataSources?.find(
      (ds) => ds.id === nodeData.valueConfig.dataSource
    );

    loadChartNodeData(
      nodeId,
      nodeData.valueConfig,
      unifiedFilterValues,
      filterDefinitions,
      dataSource,
      namespaceId,
      nextQueryParams,
      { pageOnly },
    );
  }, [graphInstance, loadChartNodeData, getEffectiveTableQueryParams]);

  const createTableQueryHandler = useCallback((
    unifiedFilterValues?: Record<string, FilterValue>,
    filterDefinitions?: UnifiedFilterDefinition[],
    dataSources?: DatasourceItem[],
    namespaceId?: number
  ) => {
    return (nodeId: string, queryParams: TableQueryParams) => {
      handleTableQueryChange(nodeId, queryParams, unifiedFilterValues, filterDefinitions, dataSources, namespaceId);
    };
  }, [handleTableQueryChange]);

  const loadTopologyData = useCallback((data: TopologyViewSets) => {
    if (!graphInstance) return;

    graphInstance.clearCells();

    const nodes = data.nodes || [];
    const nodeIds = new Set(nodes.map((nodeConfig) => nodeConfig.id).filter(Boolean));

    nodes.forEach((nodeConfig) => {
      let nodeData: ReturnType<typeof createNodeByType>;
      const valueConfig = nodeConfig.valueConfig || {};

      if (nodeConfig.type === 'chart') {
        const chartNodeConfig = {
          ...nodeConfig,
          isLoading: !!valueConfig?.dataSource,
          rawData: null,
          hasError: false,
        };

        nodeData = createNodeByType(chartNodeConfig);
      } else if (nodeConfig.type === 'single-value' && singleValueSourceReady(valueConfig)) {
        nodeData = createNodeByType(nodeConfig);
        // Mark single-value nodes as loading; actual data fetch deferred to after filters are ready
        graphInstance.addNode(nodeData);
        const addedNode = graphInstance.getCellById(nodeConfig.id!);
        if (addedNode && addedNode.isNode()) {
          startLoadingAnimation(addedNode as Node);
        }
        return;
      } else {
        nodeData = createNodeByType(nodeConfig);
      }

      graphInstance.addNode(nodeData);
    });

    (data.edges || [])
      .filter((edgeConfig) => (
        nodeIds.has(edgeConfig.source) &&
        nodeIds.has(edgeConfig.target)
      ))
      .forEach((edgeConfig) => {
        const edgeData = createLoadedEdgeData(edgeConfig);
        const connectionType = edgeData.arrowDirection;

        const edgeStyle = getEdgeStyleWithLabel(edgeData, connectionType, edgeConfig.styleConfig);

        const edge = graphInstance.createEdge({
          id: edgeConfig.id,
          source: edgeConfig.source,
          target: edgeConfig.target,
          sourcePort: edgeConfig.sourcePort,
          targetPort: edgeConfig.targetPort,
          shape: 'edge',
          ...edgeStyle,
          data: edgeData,
        });

        graphInstance.addEdge(edge);

        // 恢复拐点数据
        if (edgeConfig.vertices && edgeConfig.vertices.length > 0) {
          edge.setVertices(edgeConfig.vertices);
        }
      });
  }, [graphInstance, startLoadingAnimation]);

  const handleLoadTopology = useCallback(async (
    topologyId: string | number,
    signal?: AbortSignal,
  ): Promise<{
    filters: UnifiedFilterDefinition[];
    refreshInterval: number;
  }> => {
    if (!graphInstance) {
      return {
        filters: [],
        refreshInterval: 0,
      };
    }

    const seeded = readPlaybackInitialDetail<{
      view_sets?: TopologyViewSets;
      refresh_interval?: unknown;
    }>(playbackDetail, 'topology', topologyId);
    if (!seeded) {
      setLoading(true);
    }
    try {
      const topologyData = seeded ?? await getTopologyDetail(topologyId, signal);
      if (signal?.aborted) {
        return { filters: [], refreshInterval: 0 };
      }
      const viewSets = topologyData.view_sets || {};

      loadTopologyData(viewSets);
      graphInstance.zoomToFit({ padding: 20, maxScale: 1 });

      const rawFilters = viewSets.filters;
      const loadedFilters = normalizeStoredFilterDefinitions(rawFilters, {
        canvasId: topologyId,
      });
      return {
        filters: loadedFilters,
        refreshInterval: normalizeCanvasRefreshInterval(topologyData.refresh_interval),
      };
    } catch (error) {
      if (signal?.aborted || isTransportCanceled(error)) {
        return { filters: [], refreshInterval: 0 };
      }
      console.error('加载拓扑图失败:', error);
      return {
        filters: [],
        refreshInterval: 0,
      };
    } finally {
      if (!signal?.aborted) {
        setLoading(false);
      }
    }
  }, [graphInstance, getTopologyDetail, loadTopologyData, playbackDetail]);

  const refreshAllChartNodes = useCallback(({
    appliedValues: unifiedFilterValues,
    definitions: filterDefinitions,
    dataSources,
    namespaceId,
    shouldRefreshNode,
    options,
  }: TopologyNodeRefresh) => {
    if (!graphInstance) return;

    const tableQueryHandler = createTableQueryHandler(
      unifiedFilterValues,
      filterDefinitions,
      dataSources,
      namespaceId
    );

    const nodes = graphInstance.getNodes();
    nodes.forEach((node: Node) => {
      const nodeData = node.getData();
      if (nodeData.type === 'chart' && nodeData.valueConfig?.dataSource) {
        const dataSource = dataSources?.find(
          (ds) => ds.id === nodeData.valueConfig.dataSource
        );
        if (shouldRefreshNode && !shouldRefreshNode(nodeData, dataSource)) {
          return;
        }
        node.setData({
          ...nodeData,
          ...(options?.silent
            ? {}
            : {
              isLoading: true,
              hasError: false,
              errorMessage: undefined,
            }),
          onTableQueryChange: tableQueryHandler,
          onExportCsv: exportChartCsv,
        }, { overwrite: true });
        const storedQueryParams = getEffectiveTableQueryParams(
          nodeData.valueConfig,
          tableQueryParamsRef.current.get(node.id),
        );
        if (isTableLikeChartType(nodeData.valueConfig?.chartType)) {
          tableQueryParamsRef.current.set(node.id, storedQueryParams);
        }
        loadChartNodeData(
          node.id,
          nodeData.valueConfig,
          unifiedFilterValues,
          filterDefinitions,
          dataSource,
          namespaceId,
          storedQueryParams,
          options,
        );
      }
    });
  }, [createTableQueryHandler, exportChartCsv, getEffectiveTableQueryParams, graphInstance, loadChartNodeData]);

  return {
    loading,
    handleSaveTopology,
    handleLoadTopology,
    loadTopologyData,
    serializeTopologyData,
    loadChartNodeData,
    refreshAllChartNodes,
    abortInflightChartRequests,
  };
};
