import { PAGE_CONTEXT_TEXT_BUDGET } from '@/components/ai-page-context/types';
import type { AiContextSection } from '@/components/ai-page-context/types';
import type {
  DashboardLayoutItem,
  FilterValue,
  OtherConfig,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';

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
  mode?: 'view' | 'edit';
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

const savedParams = (raw: unknown): { name: string; value: unknown }[] => {
  if (!Array.isArray(raw)) return [];
  const params: { name: string; value: unknown }[] = [];
  for (const item of raw) {
    if (!isRecord(item) || typeof item.name !== 'string' || !item.name || !hasSavedValue(item.value)) continue;
    params.push({ name: item.name, value: item.value });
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
 * 完整快照超过页面文字预算时会被整段换成提示句。删改仍然需要每张卡的编号、数据源和已存参数，
 * 所以这些字段单独放在一条短段落里，不随快照一起被丢掉。不带整份编辑配置。
 */
export const buildDashboardCanvasTargetsSection = (
  layout: DashboardLayoutItem[],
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
    const config = isRecord(item.valueConfig) ? item.valueConfig as Record<string, unknown> : undefined;
    if (config) {
      const dataSource = config.dataSource;
      if ((typeof dataSource === 'string' && dataSource !== '') || typeof dataSource === 'number') {
        widget.dataSource = dataSource;
      }
      const params = savedParams(config.dataSourceParams);
      if (params.length) widget.params = params;
      const sources = savedSources(config.sources);
      if (sources.length) widget.sources = sources;
    }
    widgets.push(widget);
  }
  return {
    id: 'dashboard-canvas-targets',
    label: '画布组件编号',
    priority: 110,
    content: JSON.stringify({ widgets, groups }),
  };
};
