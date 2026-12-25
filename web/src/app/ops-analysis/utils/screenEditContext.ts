import type { CanvasWriteReceipt } from './analysisTurnNotice';
import { PAGE_CONTEXT_TEXT_BUDGET } from '@/components/ai-page-context/types';
import type { AiContextSection } from '@/components/ai-page-context/types';
import type { FilterValue } from '@/app/ops-analysis/types/dashBoard';
import type { ScreenItem, ScreenViewSets } from '@/app/ops-analysis/types/screen';
import { isScreenWidgetItem } from '@/app/ops-analysis/(pages)/view/screen/utils/screenItems';

const TOO_LARGE = '大屏编辑配置过长，本轮无法安全改这张大屏。请先减少组件后再描述调整。';
const DISPLAY_RESERVE = 2000;

export type ScreenContextMode = 'view' | 'edit' | 'share' | 'playback';

export interface ScreenEditSnapshotInput {
  screenId?: string | number;
  lastWrite?: CanvasWriteReceipt;
  canvasRevision?: number;
  sessionEpoch?: string;
  requestTurn?: number;
  name?: string;
  mode?: ScreenContextMode;
  viewSets: ScreenViewSets;
  filterValues?: Record<string, FilterValue>;
  selectedItemId?: string | null;
}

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

const itemName = (item: ScreenItem) => {
  if (isScreenWidgetItem(item)) return item.title || '';
  if ('content' in item && typeof item.content === 'string') return item.content;
  return '';
};

const serializeEditSnapshot = (input: ScreenEditSnapshotInput) => JSON.stringify({
  snapshotVersion: '1.0',
  screenId: input.screenId ?? '',
  mode: input.mode || 'view',
  name: input.name || '',
  viewport: input.viewSets.viewport,
  items: input.viewSets.items,
  decorations: input.viewSets.decorations,
  filters: input.viewSets.filters || [],
  filterValues: input.filterValues || {},
});

/**
 * 当前大屏用一个版本化 JSON 快照进入 page_context。
 * 分享页和轮播也发布快照，并带上只读 mode，后端据此拒绝写入。
 * 换一张大屏就换成那张的内容。
 */
export const screenContextSections = (input: ScreenEditSnapshotInput): AiContextSection[] => {
  if (input.screenId == null || input.screenId === '') return [];
  let content = serializeEditSnapshot(input);
  if (content.length > PAGE_CONTEXT_TEXT_BUDGET - DISPLAY_RESERVE) {
    content = TOO_LARGE;
  }
  const targets = input.viewSets.items.flatMap((item) => {
    if (!item?.id) return [];
    const entry: Record<string, unknown> = {
      id: item.id,
      kind: isScreenWidgetItem(item) ? 'widget' : item.kind,
      name: itemName(item),
    };
    for (const key of ['x', 'y', 'w', 'h'] as const) {
      if (typeof item[key] === 'number' && Number.isFinite(item[key])) entry[key] = item[key];
    }
    if (isScreenWidgetItem(item)) {
      entry.chartType = item.chartType;
      const dataSource = item.valueConfig?.dataSource;
      if ((typeof dataSource === 'string' && dataSource !== '') || typeof dataSource === 'number') {
        entry.dataSource = dataSource;
      }
      const params = savedParams(item.valueConfig?.dataSourceParams);
      if (params.length) entry.params = params;
      if (typeof item.valueConfig?.dimensionField === 'string' && item.valueConfig.dimensionField) {
        entry.dimensionField = item.valueConfig.dimensionField;
      }
      if (typeof item.valueConfig?.valueField === 'string' && item.valueConfig.valueField) {
        entry.valueField = item.valueConfig.valueField;
      }
    }
    return [entry];
  });
  return [
    {
      id: 'screen-edit-state',
      label: '大屏编辑状态',
      priority: 100,
      content: content.length > PAGE_CONTEXT_TEXT_BUDGET ? TOO_LARGE : content,
    },
    {
      id: 'screen-canvas-targets',
      label: '大屏组件编号',
      priority: 110,
      content: JSON.stringify({
        screenId: input.screenId ?? '',
        mode: input.mode || 'view',
        items: targets,
        lastWrite: input.lastWrite,
        ...(input.canvasRevision != null ? { canvasRevision: input.canvasRevision } : {}),
        ...(input.sessionEpoch ? { sessionEpoch: input.sessionEpoch } : {}),
        ...(input.requestTurn != null ? { requestTurn: input.requestTurn } : {}),
        ...(input.selectedItemId ? { selectedItemId: input.selectedItemId } : {}),
      }),
    },
  ];
};

export const SCREEN_EDIT_STATE_TOO_LARGE = TOO_LARGE;
