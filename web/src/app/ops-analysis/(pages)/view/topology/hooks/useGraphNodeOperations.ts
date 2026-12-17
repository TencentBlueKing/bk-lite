import { useCallback, useEffect, useMemo, useRef } from 'react';
import type { Node, Graph as X6Graph } from '@antv/x6';
import { v4 as uuidv4 } from 'uuid';
import { requiredParamsMessage } from '@/app/ops-analysis/utils/requiredParams';
import { resolveWidgetRequest, resolveEffectiveFilterBindings } from '@/app/ops-analysis/utils/widgetDataTransform';
import { useDataSourceApi, withRuntimeSourceDataErrorSuppression } from '@/app/ops-analysis/api/dataSource';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import type {
  FilterValue,
  UnifiedFilterDefinition,
  WidgetConfig,
} from '@/app/ops-analysis/types/dashBoard';
import type {
  NodeStyleConfig,
  NodeConfigFormValues,
  TopologyNodeData,
} from '@/app/ops-analysis/types/topology';
import {
  extractComparableValue,
  fetchCompareData,
  getChangePercent,
  toComparableNumber,
} from '@/app/ops-analysis/utils/compareQuery';
import {
  readScalarCalc,
  reduceScalarRecords,
  scalarCalcFromForm,
  singleValueSourceReady,
} from '@/app/ops-analysis/utils/scalarReduction';
import { useTranslation } from '@/utils/i18n';
import { applyChartDisplay } from '@/app/ops-analysis/utils/chartDisplay';
import { applyTopNValueConfig, buildValueConfig } from '../utils/namespaceUtils';
import { createNodeByType, updateNodeAttributes } from '../utils/registerNode';
import { getColorByThreshold, isFiniteNumber } from '../utils/thresholdUtils';
import { formatUnit } from '@/app/ops-analysis/utils/unitFormat';
import { applyValueMapping } from '@/app/ops-analysis/utils/valueMapping';
import {
  adjustSingleValueNodeSize,
  formatDisplayValue,
} from '../utils/topologyUtils';
import { getRequestErrorMessage } from '@/app/ops-analysis/utils/requestError';
import { isTransportCanceled } from '@/utils/requestCancellation';
import {
  beginMappedOwnerRequest,
  finishMappedOwnerRequest,
  isStartedOwnerRequest,
} from '@/app/ops-analysis/utils/canvasRefreshTimer';
import {
  clearSingleValueFetchError,
  resetSingleValueFetchErrorVisual,
  showSingleValueFetchError,
  SINGLE_VALUE_ERROR_PLACEHOLDER,
} from '../utils/singleValueNodeError';
import { useGraphData } from './useGraphData';
import type { useTopologyState } from './useTopologyState';

const LOADING_ANIMATION_INTERVAL = 300;

function formatNumericValue(
  rawValue: unknown,
  conversionFactor?: number,
  decimalPlaces?: number,
): string {
  const numericValue = toComparableNumber(
    typeof rawValue === 'number' || typeof rawValue === 'string' ? rawValue : null,
  );

  if (numericValue === null) {
    return '--';
  }

  if (typeof numericValue === 'number' && !isNaN(numericValue)) {
    const factor = isFiniteNumber(conversionFactor) ? conversionFactor : 1;
    const places = isFiniteNumber(decimalPlaces) ? decimalPlaces : 2;
    return parseFloat((numericValue * factor).toFixed(places)).toString();
  }

  return formatDisplayValue(rawValue, undefined, undefined, conversionFactor);
}

function buildCompareSuffix(
  compareLabel: string,
  changePercent: number | null,
  compareMode: 'percent' | 'value' = 'percent',
  displayValue?: string,
): string {
  if (changePercent === null) {
    return ` (${compareLabel} --)`;
  }
  const arrow = changePercent > 0 ? '↑' : changePercent < 0 ? '↓' : '';
  const amount = compareMode === 'value' && displayValue !== undefined
    ? displayValue
    : `${Math.abs(changePercent).toFixed(compareMode === 'value' ? 2 : 1)}${compareMode === 'value' ? '' : '%'}`;
  return ` (${compareLabel} ${arrow}${amount})`;
}

function mergeStyleConfig(
  values: NodeConfigFormValues,
  existing: NodeStyleConfig | undefined,
  keys: Array<keyof NodeStyleConfig>,
): NodeStyleConfig {
  let result: NodeStyleConfig = {};
  for (const key of keys) {
    const nextValue = values[key] !== undefined ? values[key] : existing?.[key];
    if (nextValue !== undefined) {
      result = {
        ...result,
        [key]: nextValue,
      };
    }
  }
  return result;
}

interface UseGraphNodeOperationsParams {
  graphInstance: X6Graph | null;
  state: ReturnType<typeof useTopologyState>;
  handleSave: () => void;
}

export const useGraphNodeOperations = ({
  graphInstance,
  state,
  handleSave,
}: UseGraphNodeOperationsParams) => {
  const { t } = useTranslation();
  const { getSourceDataByApiId } = useDataSourceApi();
  const getRuntimeSourceDataByApiId = useMemo(
    () => withRuntimeSourceDataErrorSuppression(getSourceDataByApiId),
    [getSourceDataByApiId],
  );
  const singleValueFetchGenerationRef = useRef<Map<string, number>>(new Map());
  const singleValueInflightCountRef = useRef<Map<string, number>>(new Map());
  const singleValueAbortRef = useRef<Map<string, AbortController>>(new Map());
  const singleValueAbortLifecycleRef = useRef(0);

  const abortInflightSingleValueRequests = useCallback(() => {
    singleValueAbortRef.current.forEach((controller) => controller.abort());
    singleValueAbortRef.current.clear();
    singleValueFetchGenerationRef.current.forEach((generation, nodeId) => {
      singleValueFetchGenerationRef.current.set(nodeId, generation + 1);
    });
  }, []);

  useEffect(() => {
    const lifecycle = ++singleValueAbortLifecycleRef.current;
    return () => {
      const controllers = Array.from(singleValueAbortRef.current.values());
      queueMicrotask(() => {
        if (singleValueAbortLifecycleRef.current !== lifecycle) return;
        controllers.forEach((controller) => controller.abort());
      });
    };
  }, []);

  const startLoadingAnimation = useCallback((node: Node) => {
    const loadingStates = ['○ ○ ○', '● ○ ○', '○ ● ○', '○ ○ ●', '○ ○ ○'];
    let currentIndex = 0;

    const updateLoading = () => {
      const nodeData = node.getData();
      if (!nodeData?.isLoading) {
        return;
      }

      const currentLoadingText = loadingStates[currentIndex];
      node.setAttrByPath('label/text', currentLoadingText);

      adjustSingleValueNodeSize(node, currentLoadingText, 80);

      currentIndex = (currentIndex + 1) % loadingStates.length;

      setTimeout(updateLoading, LOADING_ANIMATION_INTERVAL);
    };

    setTimeout(updateLoading, LOADING_ANIMATION_INTERVAL);
  }, []);

  const updateSingleNodeData = useCallback(
    async (
      nodeConfig: TopologyNodeData,
      unifiedFilterValues?: Record<string, FilterValue>,
      filterDefinitions?: UnifiedFilterDefinition[],
      namespaceId?: number,
      options?: { silent?: boolean },
      dataSource?: DatasourceItem,
    ) => {
      if (!nodeConfig || !graphInstance || !nodeConfig.id) return;

      const node = graphInstance.getCellById(nodeConfig.id);
      const { valueConfig } = nodeConfig || {};
      if (!node) return;

      if (nodeConfig.type !== 'single-value' || !singleValueSourceReady(valueConfig)) {
        return;
      }

      const nodeId = nodeConfig.id;
      const silent = options?.silent === true;
      const gate = beginMappedOwnerRequest(
        singleValueFetchGenerationRef.current,
        singleValueInflightCountRef.current,
        nodeId,
        silent,
      );
      if (!isStartedOwnerRequest(gate)) {
        return;
      }
      const generation = gate.generation;
      const isCurrent = () =>
        singleValueFetchGenerationRef.current.get(nodeId) === generation;
      singleValueAbortRef.current.get(nodeId)?.abort();
      const controller = new AbortController();
      singleValueAbortRef.current.set(nodeId, controller);
      const previousData = node.getData();

      if (!silent) {
        node.setData(
          {
            ...previousData,
            isLoading: true,
            hasError: false,
            errorMessage: undefined,
            fetchError: false,
          },
          { overwrite: true },
        );
        resetSingleValueFetchErrorVisual(node as Node);
        if (node.isNode()) {
          startLoadingAnimation(node as Node);
        }
      }

      try {
        const effectiveFilterBindings = resolveEffectiveFilterBindings(
          valueConfig.dataSourceParams || [],
          filterDefinitions || [],
          valueConfig.filterBindings,
        );

        const request = {
          config: valueConfig,
          dataSource: dataSource ?? { params: valueConfig.dataSourceParams || [] },
          extraParams:
            namespaceId !== undefined
              ? { namespace_id: namespaceId }
              : undefined,
          unifiedFilterValues,
          filterBindings: effectiveFilterBindings,
          filterDefinitions,
          chartType: valueConfig.chartType || 'single',
        };
        const { missing } = resolveWidgetRequest(request);
        if (missing.length) {
          showSingleValueFetchError(
            node as Node, requiredParamsMessage(missing, t, filterDefinitions, effectiveFilterBindings),
          );
          return;
        }
        const compareResult = await fetchCompareData({
          ...request,
          dataSourceId: Number(valueConfig.dataSource),
          getSourceDataByApiId: (sourceId, params) =>
            getRuntimeSourceDataByApiId(sourceId, params, controller.signal),
        });
        if (!isCurrent()) return;

        const dataToExtract = compareResult.currentData;
        const scalarCalc = readScalarCalc(valueConfig.scalarCalc);
        if (dataToExtract == null || (!scalarCalc && !dataToExtract)) {
          throw new Error(t('topology.noData'));
        }

        const field = valueConfig.selectedFields?.[0];
        const reduction = scalarCalc ? reduceScalarRecords(dataToExtract, scalarCalc) : null;
        if (reduction?.status === 'empty') {
          throw new Error(t('topology.noData'));
        }
        if (reduction?.status === 'uncomputable') {
          const uncomputableLabel = t('dashboard.noComputableValue');
          clearSingleValueFetchError(node as Node);
          node.setData(
            {
              ...node.getData(),
              isLoading: false,
              hasError: true,
              fetchError: false,
              errorMessage: undefined,
            },
            { overwrite: true },
          );
          node.setAttrByPath('label/text', uncomputableLabel);
          node.setAttrByPath('label/display', 'block');
          node.setAttrByPath('errorIcon/display', 'none');
          if (node.isNode()) {
            adjustSingleValueNodeSize(node as Node, uncomputableLabel);
          }
          return;
        }
        const baselineReduction = scalarCalc
          ? reduceScalarRecords(compareResult.baselineData, scalarCalc)
          : null;
        const value = reduction
          ? reduction.value
          : extractComparableValue(dataToExtract, field);
        const baselineValue = baselineReduction
          ? (baselineReduction.status === 'value' ? baselineReduction.value : null)
          : extractComparableValue(compareResult.baselineData, field);
        const changePercent = valueConfig.compare
          ? getChangePercent(
            toComparableNumber(value),
            toComparableNumber(baselineValue),
          )
          : null;
        const currentNumeric = toComparableNumber(value);
        const baselineNumeric = toComparableNumber(baselineValue);
        const changeValue = valueConfig.compare
          && currentNumeric !== null
          && baselineNumeric !== null
          ? currentNumeric - baselineNumeric
          : null;
        const changeDisplayValue = valueConfig.compareMode === 'value' && changeValue !== null
          ? valueConfig.unitId
            ? formatUnit(changeValue, valueConfig.unitId, {
              decimals: nodeConfig.decimalPlaces,
              conversionFactor: nodeConfig.conversionFactor,
            }).text
            : `${formatNumericValue(
              changeValue,
              nodeConfig.conversionFactor,
              nodeConfig.decimalPlaces,
            )}${nodeConfig.unit?.trim() ? ` ${nodeConfig.unit}` : ''}`
          : undefined;

        // 值映射优先；其次结构化单位库自动量纲；最后回退到原数值+自由文本单位
        const valueMapping = applyValueMapping(value, valueConfig.valueMappings);
        let displayValue: string;
        if (valueMapping?.text !== undefined) {
          displayValue = valueMapping.text;
        } else if (valueConfig.unitId) {
          displayValue = formatUnit(value as number | string | null, valueConfig.unitId, {
            decimals: nodeConfig.decimalPlaces,
            conversionFactor: nodeConfig.conversionFactor,
          }).text;
        } else {
          displayValue = formatNumericValue(
            value,
            nodeConfig.conversionFactor,
            nodeConfig.decimalPlaces,
          );
          if (nodeConfig.unit?.trim()) {
            displayValue = `${displayValue} ${nodeConfig.unit}`;
          }
        }

        const compareSuffix = valueConfig.compare
          ? buildCompareSuffix(
            t('dashboard.comparePreviousShortLabel'),
            valueConfig.compareMode === 'value' ? changeValue : changePercent,
            valueConfig.compareMode,
            changeDisplayValue,
          )
          : '';
        const nodeText = `${displayValue}${compareSuffix}`;

        let textColor = nodeConfig.styleConfig?.textColor;
        if (nodeConfig.styleConfig?.thresholdColors?.length) {
          const numValue =
            typeof value === 'string'
              ? parseFloat(value)
              : typeof value === 'number'
                ? value
                : null;
          textColor = getColorByThreshold(
            numValue,
            nodeConfig.styleConfig.thresholdColors,
            nodeConfig.styleConfig.textColor,
          );
        }
        // 值映射命中颜色时覆盖阈值/默认色
        if (valueMapping?.color) {
          textColor = valueMapping.color;
        }

        clearSingleValueFetchError(node as Node);
        node.setData(
          {
            ...node.getData(),
            isLoading: false,
            hasError: false,
            fetchError: false,
            errorMessage: undefined,
          },
          { overwrite: true },
        );
        node.setAttrByPath('label/text', nodeText);
        node.setAttrByPath('label/fill', textColor);

        if (node.isNode()) {
          adjustSingleValueNodeSize(node as Node, nodeText);
        }
      } catch (error) {
        if (isTransportCanceled(error) || !isCurrent()) return;
        console.error('更新单值节点数据失败:', error);
        if (silent) {
          node.setData(
            {
              ...node.getData(),
              isLoading: false,
            },
            { overwrite: true },
          );
          return;
        }
        const noDataLabel = t('topology.noData');
        if (error instanceof Error && error.message === noDataLabel) {
          node.setData(
            {
              ...node.getData(),
              isLoading: false,
              hasError: true,
              fetchError: false,
              errorMessage: undefined,
            },
            { overwrite: true },
          );
          node.setAttrByPath('label/text', SINGLE_VALUE_ERROR_PLACEHOLDER);
          node.setAttrByPath('label/display', 'block');
          node.setAttrByPath('errorIcon/display', 'none');
          if (node.isNode()) {
            adjustSingleValueNodeSize(node as Node, SINGLE_VALUE_ERROR_PLACEHOLDER);
          }
          return;
        }

        const errorMessage = getRequestErrorMessage(
          error,
          t('dashboard.dataFetchFailed'),
        );
        showSingleValueFetchError(node as Node, errorMessage);
        if (node.isNode()) {
          adjustSingleValueNodeSize(node as Node, SINGLE_VALUE_ERROR_PLACEHOLDER);
        }
      } finally {
        if (singleValueAbortRef.current.get(nodeId) === controller) {
          singleValueAbortRef.current.delete(nodeId);
        }
        finishMappedOwnerRequest(
          singleValueFetchGenerationRef.current,
          singleValueInflightCountRef.current,
          nodeId,
          generation,
        );
      }
    },
    [graphInstance, getRuntimeSourceDataByApiId, startLoadingAnimation, t],
  );

  const dataOperations = useGraphData(
    graphInstance,
    startLoadingAnimation,
    handleSave,
  );

  const addNewNode = useCallback(
    (nodeConfig: TopologyNodeData, skipInitialFetch?: boolean) => {
      if (!graphInstance) {
        return null;
      }
      const nodeData = createNodeByType(nodeConfig);
      const { valueConfig } = nodeConfig || {};
      const addedNode = graphInstance.addNode(nodeData);
      if (nodeConfig.type === 'single-value') {
        adjustSingleValueNodeSize(addedNode, nodeConfig.name || '');
      }
      if (
        !skipInitialFetch &&
        nodeConfig.type === 'single-value' &&
        singleValueSourceReady(valueConfig)
      ) {
        startLoadingAnimation(addedNode);
        updateSingleNodeData({ ...nodeConfig, id: addedNode.id });
      } else if (
        skipInitialFetch &&
        nodeConfig.type === 'single-value' &&
        singleValueSourceReady(valueConfig)
      ) {
        startLoadingAnimation(addedNode);
      }
      return addedNode.id;
    },
    [graphInstance, updateSingleNodeData, startLoadingAnimation],
  );

  function getUpdatedNodeConfig(
    editingNode: TopologyNodeData,
    values: NodeConfigFormValues,
  ): TopologyNodeData {
    const { valueConfig, styleConfig } = editingNode || {};
    const nextValueConfig = {
      ...valueConfig,
      compare: values.compare ?? valueConfig?.compare,
      ...(values.compareMode != null
        ? { compareMode: values.compareMode }
        : {}),
      selectedFields: values.selectedFields || valueConfig?.selectedFields,
      scalarCalc: scalarCalcFromForm({
        method: values.scalarCalcMethod,
        field: (values.selectedFields || valueConfig?.selectedFields)?.[0],
        timeField: values.scalarCalcTimeField,
      }),
      chartType: values.chartType || valueConfig?.chartType,
      dataSource: values.dataSource || valueConfig?.dataSource,
      dataSourceParams:
        values.dataSourceParams || valueConfig?.dataSourceParams,
      ...(values.filterBindings && Object.keys(values.filterBindings).length > 0
        ? { filterBindings: values.filterBindings }
        : {}),
      nodeGraphIdentityMode:
        values.nodeGraphIdentityMode ?? valueConfig?.nodeGraphIdentityMode,
      nodeGraphSourceField:
        values.nodeGraphSourceField ?? valueConfig?.nodeGraphSourceField,
      nodeGraphTargetField:
        values.nodeGraphTargetField ?? valueConfig?.nodeGraphTargetField,
      nodeGraphValueField:
        values.nodeGraphValueField ?? valueConfig?.nodeGraphValueField,
      nodeGraphTargetPortField:
        values.nodeGraphTargetPortField ?? valueConfig?.nodeGraphTargetPortField,
      unitId: values.unitId ?? valueConfig?.unitId,
      valueMappings: values.valueMappings ?? valueConfig?.valueMappings,
    };
    applyChartDisplay(
      nextValueConfig as Record<string, unknown>,
      nextValueConfig,
    );
    if ((values.chartType || valueConfig?.chartType) === 'topN') {
      delete nextValueConfig.topNLabelField;
      delete nextValueConfig.topNValueField;
      delete nextValueConfig.topNScalarFields;
      delete nextValueConfig.barMode;
      delete nextValueConfig.barMax;
      applyTopNValueConfig(nextValueConfig as Record<string, unknown>, values);
    }
    return {
      id: editingNode.id,
      type: editingNode.type,
      name: values.name,
      unit: values.unit,
      conversionFactor: isFiniteNumber(values.conversionFactor)
        ? values.conversionFactor
        : undefined,
      decimalPlaces: isFiniteNumber(values.decimalPlaces)
        ? values.decimalPlaces
        : undefined,
      description: values.description,
      position: editingNode.position,
      logoType: values.logoType || editingNode.logoType,
      logoIcon: values.logoIcon || editingNode.logoIcon,
      logoUrl: values.logoUrl || editingNode.logoUrl,
      valueConfig: nextValueConfig,
      styleConfig: mergeStyleConfig(values, styleConfig, [
        'textColor',
        'fontSize',
        'fontWeight',
        'backgroundColor',
        'borderColor',
        'borderWidth',
        'iconPadding',
        'width',
        'height',
        'lineType',
        'shapeType',
        'nameColor',
        'nameFontSize',
        'thresholdColors',
      ]),
    } as TopologyNodeData;
  }

  const handleNodeUpdate = useCallback(
    async (
      values: NodeConfigFormValues,
      unifiedFilterValues?: Record<string, FilterValue>,
      filterDefinitions?: UnifiedFilterDefinition[],
      namespaceId?: number,
    ) => {
      if (!values) return;
      const editingNode = state.editingNodeData;
      if (!editingNode || !graphInstance) return;
      try {
        const updatedConfig = getUpdatedNodeConfig(editingNode, values);
        if (!updatedConfig.id) return;
        const node = graphInstance.getCellById(updatedConfig.id);
        if (!node || !node.isNode()) return;
        updateNodeAttributes(node as Node, updatedConfig);
        if (
          updatedConfig.type === 'single-value' &&
          singleValueSourceReady(updatedConfig.valueConfig)
        ) {
          node.setData(
            { ...node.getData(), isLoading: true, hasError: false },
            { overwrite: true },
          );
          startLoadingAnimation(node as Node);
          updateSingleNodeData(
            updatedConfig,
            unifiedFilterValues,
            filterDefinitions,
            namespaceId,
          );
        }
        state.setNodeEditVisible(false);
        state.setEditingNodeData(null);
      } catch (error) {
        console.error('节点更新失败:', error);
      }
    },
    [graphInstance, updateSingleNodeData, state, startLoadingAnimation],
  );

  const handleViewConfigConfirm = useCallback(
    (
      values: WidgetConfig,
      unifiedFilterValues?: Record<string, FilterValue>,
      filterDefinitions?: UnifiedFilterDefinition[],
      dataSources?: DatasourceItem[],
      namespaceId?: number,
    ) => {
      if (state.editingNodeData && graphInstance) {
        const node = graphInstance.getCellById(state.editingNodeData.id);
        if (node) {
          const valueConfig = buildValueConfig(values);
          const updatedData = {
            ...state.editingNodeData,
            name: values.name,
            valueConfig,
            isLoading: !!values.dataSource,
            hasError: false,
          };
          node.setData(updatedData, { overwrite: true });

          if (state.editingNodeData.type === 'chart' && values.dataSource) {
            const dataSource = dataSources?.find(
              (ds) => ds.id === values.dataSource,
            );
            dataOperations.loadChartNodeData(
              state.editingNodeData.id,
              updatedData.valueConfig,
              unifiedFilterValues,
              filterDefinitions,
              dataSource,
              namespaceId,
            );
          }
        }
      }
      state.setViewConfigVisible(false);
    },
    [graphInstance, state, dataOperations],
  );

  const handleAddChartNode = useCallback(
    async (values: WidgetConfig, skipInitialFetch?: boolean) => {
      if (!graphInstance) {
        return null;
      }
      const valueConfig = buildValueConfig(values, true);
      const nodeConfig: TopologyNodeData = {
        id: `node_${uuidv4()}`,
        type: 'chart',
        name: values.name,
        description: values.description || '',
        position: state.editingNodeData.position,
        styleConfig: {},
        valueConfig,
      };
      const nodeId = addNewNode(nodeConfig);
      if (!skipInitialFetch && nodeConfig.valueConfig?.dataSource && nodeId) {
        dataOperations.loadChartNodeData(nodeId, nodeConfig.valueConfig);
      }
      return { nodeId, valueConfig: nodeConfig.valueConfig };
    },
    [graphInstance, addNewNode, dataOperations],
  );

  const handleNodeEditClose = useCallback(() => {
    state.setNodeEditVisible(false);
    state.setEditingNodeData(null);
  }, [state]);

  const refreshAllSingleValueNodes = useCallback(
    (
      unifiedFilterValues?: Record<string, FilterValue>,
      filterDefinitions?: UnifiedFilterDefinition[],
      namespaceId?: number,
      dataSources?: DatasourceItem[],
      shouldRefreshNode?: (
        nodeData: TopologyNodeData,
        dataSource?: DatasourceItem,
      ) => boolean,
      options?: { silent?: boolean },
    ) => {
      if (!graphInstance) return;

      const nodes = graphInstance.getNodes();
      nodes.forEach((node: Node) => {
        const nodeData = node.getData();
        if (
          nodeData.type === 'single-value' &&
          singleValueSourceReady(nodeData.valueConfig)
        ) {
          const dataSource = dataSources?.find(
            (source) => source.id === nodeData.valueConfig.dataSource,
          );
          if (shouldRefreshNode && !shouldRefreshNode(nodeData, dataSource)) {
            return;
          }
          updateSingleNodeData(
            nodeData,
            unifiedFilterValues,
            filterDefinitions,
            namespaceId,
            options,
            dataSource,
          );
        }
      });
    },
    [graphInstance, updateSingleNodeData],
  );

  return {
    addNewNode,
    handleAddChartNode,
    handleNodeEditClose,
    handleNodeUpdate,
    handleViewConfigConfirm,
    refreshAllSingleValueNodes,
    abortInflightSingleValueRequests,
    startLoadingAnimation,
    updateSingleNodeData,
    ...dataOperations,
  };
};
