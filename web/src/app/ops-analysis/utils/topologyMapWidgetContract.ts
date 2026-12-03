import { validateRoom3DData } from '@/app/ops-analysis/components/widgets/room3D/room3DData';
import { hasRenderableWidgetData } from '@/app/ops-analysis/renderContract';
import { ChartDataTransformer } from '@/app/ops-analysis/utils/chartDataTransform';
import { toLineBarFieldMapping } from '@/app/ops-analysis/utils/lineBarFieldMapping';
import {
  extractComparableValue,
  toComparableNumber,
} from '@/app/ops-analysis/utils/compareQuery';
import { parseTableLikeData } from '@/app/ops-analysis/utils/tableLikeData';
import {
  buildNodeGraph,
  isNodeGraphMappingComplete,
  toNodeGraphMapping,
  type NodeGraphIdentityMode,
} from '@/app/ops-analysis/utils/nodeGraphData';
import {
  isEmptyTopologyMapPayload,
  parseTopologyMapPayload,
} from '@/app/ops-analysis/utils/topologyMapData';

export const validateTopologyMapWidgetData = (
  data: unknown,
  errorMessage: string,
): { isValid: boolean; message?: string } => {
  const parsed = parseTopologyMapPayload(data);
  if (!('error' in parsed)) return { isValid: true };
  return { isValid: false, message: errorMessage };
};

/**
 * Whether this payload will eventually call onReady(true).
 * handleRendererReady keeps status at loading when the renderer reports empty
 * but this is true — that wait is only valid for async paint (topologyMap /
 * room3D first frame, pie/gauge/radar animation finished). Sync empty UIs must
 * return false here or reports hang.
 */
export const hasRenderableChartData = (
  chartType: string | undefined,
  data: unknown,
  config?: {
    selectedFields?: string[];
    dimensionField?: string;
    valueField?: string;
    valueFields?: string[];
    seriesField?: string;
    pieScalarFields?: Array<{ field: string; label?: string }>;
    nodeGraphIdentityMode?: NodeGraphIdentityMode;
    nodeGraphSourceField?: string;
    nodeGraphTargetField?: string;
    nodeGraphValueField?: string;
    nodeGraphTargetPortField?: string;
  },
) => {
  if (chartType === 'nodeGraph') {
    const mapping = toNodeGraphMapping(config);
    return (
      isNodeGraphMappingComplete(mapping)
      && buildNodeGraph(data, mapping).edges.length > 0
    );
  }
  if (chartType === 'topologyMap') {
    const parsed = parseTopologyMapPayload(data);
    return parsed.ok && !isEmptyTopologyMapPayload(parsed.data);
  }
  if (chartType === 'pie') {
    return ChartDataTransformer.transformToPieData(data, {
      dimensionField: config?.dimensionField,
      valueField: config?.valueField,
      pieScalarFields: config?.pieScalarFields,
    }).some(
      (item) => Number.isFinite(item.value) && item.value > 0,
    );
  }
  if (chartType === 'single') {
    return extractComparableValue(data, config?.selectedFields?.[0]) !== null;
  }
  if (chartType === 'gauge') {
    return (
      toComparableNumber(
        extractComparableValue(data, config?.selectedFields?.[0]),
      ) !== null
    );
  }
  if (chartType === 'composedLineBar') {
    // 合成图是同步绘制。空轴和对不齐的分类由组件自己报 empty，不能在这里返回 true，
    // 否则 onReady(false) 会被当成还在画，订阅一直停在 loading。
    return false;
  }
  if (chartType === 'line' || chartType === 'bar') {
    return (
      ChartDataTransformer.transformToLineBarData(
        data,
        toLineBarFieldMapping(config),
      ).categories.length > 0
    );
  }
  if (chartType === 'table' || chartType === 'eventTable') {
    return parseTableLikeData(data, { current: 1, pageSize: 20 }).rows.length > 0;
  }
  if (chartType === 'room3D') {
    const parsed = validateRoom3DData(data);
    return (
      parsed.ok &&
      (parsed.data.racks.length > 0 || Boolean(parsed.data.notice))
    );
  }
  return hasRenderableWidgetData(data);
};
