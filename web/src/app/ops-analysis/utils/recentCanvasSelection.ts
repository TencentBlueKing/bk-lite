import { isCanvasType } from '@/app/ops-analysis/constants/canvasTypes';
import type { DirItem } from '@/app/ops-analysis/types';
import type { RecentCanvasRecord } from '@/app/ops-analysis/utils/recentCanvasStorage';

export interface CanvasAccessSource {
  id?: string | number;
  data_id?: string | number;
  type?: string;
  name?: string;
  desc?: string;
  groups?: number[];
  is_build_in?: boolean;
  permissions?: string[];
}

const sameCanvas = (current: DirItem, source: CanvasAccessSource): boolean => {
  const sourceId = source.id == null ? '' : String(source.id);
  const sourceDataId = source.data_id == null ? '' : String(source.data_id);
  if (sourceId && (sourceId === current.id || sourceId === current.data_id)) {
    return !source.type || source.type === current.type;
  }
  if (sourceDataId && sourceDataId === current.data_id) {
    return !source.type || source.type === current.type;
  }
  return false;
};

export const findCanvasNode = (
  items: DirItem[] | undefined,
  match: { id?: string; dataId?: string; type?: string },
): DirItem | undefined => {
  for (const item of items ?? []) {
    const idMatched = Boolean(match.id) && item.id === match.id;
    const dataMatched =
      Boolean(match.dataId) &&
      item.data_id === match.dataId &&
      (!match.type || item.type === match.type);
    if ((idMatched || dataMatched) && isCanvasType(item.type)) {
      return item;
    }
    const nested = findCanvasNode(item.children, match);
    if (nested) {
      return nested;
    }
  }
  return undefined;
};

export const resolveRecentCanvasItem = (
  record: RecentCanvasRecord,
  tree?: DirItem[],
): DirItem =>
  findCanvasNode(tree, {
    id: record.id,
    dataId: record.dataId,
    type: record.type,
  }) ?? {
    id: record.id,
    data_id: record.dataId,
    name: record.name,
    type: record.type,
  };

export const syncCanvasSelectionAccess = (
  current: DirItem,
  source?: CanvasAccessSource | null,
): DirItem => {
  if (!source || !sameCanvas(current, source)) {
    return current;
  }
  const next: DirItem = {
    ...current,
    ...(typeof source.name === 'string' && source.name ? { name: source.name } : {}),
    ...(typeof source.desc === 'string' ? { desc: source.desc } : {}),
    ...(Array.isArray(source.groups) ? { groups: source.groups } : {}),
    ...(typeof source.is_build_in === 'boolean' ? { is_build_in: source.is_build_in } : {}),
    ...(Array.isArray(source.permissions) ? { permissions: source.permissions } : {}),
  };
  if (
    next.name === current.name &&
    next.desc === current.desc &&
    next.groups === current.groups &&
    next.is_build_in === current.is_build_in &&
    next.permissions === current.permissions
  ) {
    return current;
  }
  return next;
};
