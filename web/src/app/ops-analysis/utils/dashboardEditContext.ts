import type { CanvasWriteReceipt } from './analysisTurnNotice';
import { PAGE_CONTEXT_TEXT_BUDGET } from '@/components/ai-page-context/types';
import type { AiContextSection } from '@/components/ai-page-context/types';
import type {
  DashboardLayoutItem,
  FilterValue,
  OtherConfig,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';

export type DashboardEditAction =
  | { type: '应用到编辑画布'; toolCallId: string; skipped: number; partial: boolean }
  | { type: '正式保存' | '取消编辑' | '手动存帧' | '恢复草稿帧' | '撤销一步' | '重做一步' };

export const buildDashboardEditStatusSection = (
  dashboardId: string | number,
  hasUnsavedChanges: boolean,
  lastAction?: DashboardEditAction,
  appliedTimeFilters?: string[],
): AiContextSection => ({
  id: 'dashboard-edit-status',
  label: '仪表盘布局与配置的未保存差异及最近操作（存帧只保留草稿）',
  priority: 120,
  content: JSON.stringify({
    dashboardId,
    hasUnsavedChanges,
    lastAction,
    appliedTimeFilters: appliedTimeFilters?.length ? appliedTimeFilters : undefined,
  }),
});

const TOO_LARGE = '仪表盘编辑配置过长，本轮无法安全搭盘。请先减少组件后再描述调整。';
const DISPLAY_RESERVE = 2000;

const layoutForContext = (layout: DashboardLayoutItem[], omitDescriptions: boolean): DashboardLayoutItem[] => {
  if (!omitDescriptions) return layout;
  return layout.map((item) => {
    if (!item || typeof item !== 'object' || !('description' in item)) return item;
    const { description: _description, ...rest } = item;
    return rest as DashboardLayoutItem;
  });
};

const serializeEditSnapshot = (input: DashboardEditSnapshotInput, omitDescriptions: boolean) => JSON.stringify({
  snapshotVersion: '1.0',
  dashboardId: input.dashboardId ?? '',
  mode: input.mode || 'edit',
  name: input.name || '',
  layout: layoutForContext(input.layout, omitDescriptions),
  filters: input.filters,
  filterValues: input.filterValues || {},
  otherConfig: input.otherConfig || {},
  refreshInterval: input.refreshInterval ?? 0,
});

export interface DashboardEditSnapshotInput {
  dashboardId?: string | number;
  name?: string;
  layout: DashboardLayoutItem[];
  filters: UnifiedFilterDefinition[];
  filterValues?: Record<string, FilterValue>;
  otherConfig?: OtherConfig;
  refreshInterval?: number;
  mode?: 'view' | 'edit' | 'share' | 'homepage' | 'playback' | 'render';
}

/**
 * 页面状态使用一个版本化 JSON 快照进入 page_context。
 * 后端只解析这个结构化契约，不再从人类可读文本反推参数、绑定和筛选器。
 */
export const buildDashboardEditStateSection = (input: DashboardEditSnapshotInput): AiContextSection => {
  let content = serializeEditSnapshot(input, false);
  if (content.length > PAGE_CONTEXT_TEXT_BUDGET - DISPLAY_RESERVE) {
    content = serializeEditSnapshot(input, true);
  }
  return {
    id: 'dashboard-edit-state',
    label: '仪表盘编辑状态',
    priority: 100,
    content: content.length > PAGE_CONTEXT_TEXT_BUDGET ? TOO_LARGE : content,
  };
};

const isRecord = (value: unknown): value is Record<string, unknown> => (
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)
);

const hasSavedValue = (value: unknown) => (
  value !== undefined && value !== null && value !== '' && !(Array.isArray(value) && value.length === 0)
);

const savedParams = (raw: unknown): { name: string; value: unknown; alias_name?: string }[] => {
  if (!Array.isArray(raw)) return [];
  const params: { name: string; value: unknown; alias_name?: string }[] = [];
  for (const item of raw) {
    if (!isRecord(item) || typeof item.name !== 'string' || !item.name || !hasSavedValue(item.value)) continue;
    const entry: { name: string; value: unknown; alias_name?: string } = { name: item.name, value: item.value };
    if (typeof item.alias_name === 'string' && item.alias_name.trim()) entry.alias_name = item.alias_name;
    params.push(entry);
  }
  return params;
};

const savedSources = (raw: unknown) => {
  if (!Array.isArray(raw)) return [];
  const sources: { dataSource?: string | number; params: { name: string; value: unknown }[] }[] = [];
  for (const item of raw) {
    if (!isRecord(item)) continue;
    const params = savedParams(item.dataSourceParams);
    const dataSource = item.dataSource;
    const hasSource = (typeof dataSource === 'string' && dataSource !== '') || typeof dataSource === 'number';
    if (!hasSource && params.length === 0) continue;
    const entry: { dataSource?: string | number; params: { name: string; value: unknown }[] } = { params };
    if (hasSource) entry.dataSource = dataSource as string | number;
    sources.push(entry);
  }
  return sources;
};

/**
 * 完整快照超过页面文字预算时会被整段换成提示句。删改仍然需要每张卡的编号、几何基线、数据源和已存参数，
 * 所以这些字段单独放在一条短段落里，不随快照一起被丢掉。不带整份编辑配置。
 */
export const buildDashboardCanvasTargetsSection = (
  layout: DashboardLayoutItem[],
  mode?: DashboardEditSnapshotInput['mode'],
  dashboardId?: string | number,
  lastWrite?: CanvasWriteReceipt,
  identity?: { canvasRevision: number; sessionEpoch: string; requestTurn?: number },
): AiContextSection => {
  const widgets: Record<string, unknown>[] = [];
  const groups: { i: string; name: string }[] = [];
  for (const item of layout || []) {
    if (!item?.i) continue;
    const name = typeof item.name === 'string' ? item.name : '';
    if (item.itemType === 'group') {
      groups.push({ i: item.i, name });
      continue;
    }
    const widget: Record<string, unknown> = { i: item.i, name };
    for (const key of ['x', 'y', 'w', 'h'] as const) {
      if (typeof item[key] === 'number' && Number.isFinite(item[key])) widget[key] = item[key];
    }
    const config = isRecord(item.valueConfig) ? item.valueConfig as Record<string, unknown> : undefined;
    if (config) {
      if (typeof config.chartType === 'string' && config.chartType) widget.chartType = config.chartType;
      const dataSource = config.dataSource;
      if ((typeof dataSource === 'string' && dataSource !== '') || typeof dataSource === 'number') {
        widget.dataSource = dataSource;
      }
      const params = savedParams(config.dataSourceParams);
      if (params.length) widget.params = params;
      const sources = savedSources(config.sources);
      if (sources.length) widget.sources = sources;
      if (typeof config.dimensionField === 'string' && config.dimensionField) widget.dimensionField = config.dimensionField;
      if (typeof config.valueField === 'string' && config.valueField) widget.valueField = config.valueField;
    }
    widgets.push(widget);
  }
  const body: Record<string, unknown> = { widgets, groups, dashboardId, lastWrite };
  if (identity) {
    body.canvasRevision = identity.canvasRevision;
    body.sessionEpoch = identity.sessionEpoch;
    if (identity.requestTurn != null) body.requestTurn = identity.requestTurn;
  }
  if (mode === 'share' || mode === 'homepage' || mode === 'playback' || mode === 'render') {
    body.mode = mode;
  }
  return {
    id: 'dashboard-canvas-targets',
    label: '画布组件编号',
    priority: 110,
    content: JSON.stringify(body),
  };
};
