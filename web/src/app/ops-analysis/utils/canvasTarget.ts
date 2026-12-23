import type { CanvasType } from '../constants/canvasTypes';
import type { DirItem } from '../types';

export interface CanvasTarget {
  kind: CanvasType;
  canvasId?: string | number;
  shareMode: boolean;
  isBuiltIn: boolean;
}

export function getCanvasTarget(
  kind: CanvasType,
  selected: Pick<DirItem, 'data_id' | 'is_build_in'> | null | undefined,
  shareMode: boolean,
): CanvasTarget {
  return { kind, canvasId: selected?.data_id, shareMode, isBuiltIn: Boolean(selected?.is_build_in) };
}
