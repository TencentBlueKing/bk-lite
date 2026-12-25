/** 从低优先级到高优先级收起。新建不在此列，始终占位。 */
export const ASSET_TOOLBAR_COLLAPSE_ORDER = [['subscription', 'transfer'], ['advanced'], ['export'], ['saved']] as const;

export type AssetToolbarActionId = (typeof ASSET_TOOLBAR_COLLAPSE_ORDER)[number][number];

export interface AssetToolbarWidths {
  advanced: number;
  advancedIcon: number;
  saved: number;
  refresh: number;
  transfer: number;
  subscription: number;
  export: number;
  create: number;
  more: number;
}

export interface AssetToolbarFitInput {
  containerWidth: number;
  /** 筛选区缩到最小仍需占用的宽度，不含它和操作区之间的间距。 */
  filterMinWidth: number;
  filterPreferredWidth: number;
  clusterGap: number;
  actionGaps: { icons: number; groups: number; buttons: number };
  actionWidths: AssetToolbarWidths;
  includeExport: boolean;
}

export interface AssetToolbarFit {
  collapsed: AssetToolbarActionId[];
  showMore: boolean;
}

const AUX_ACTION_IDS = new Set<keyof AssetToolbarWidths>(['refresh', 'saved']);

function parseGap(value: string): number {
  const parsed = Number.parseFloat(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

export function readFlexGap(style: Pick<CSSStyleDeclaration, 'columnGap' | 'gap'>): number {
  if (style.columnGap && style.columnGap !== 'normal') return parseGap(style.columnGap);
  if (style.gap && style.gap !== 'normal') return parseGap(style.gap);
  return 0;
}

/** 弹性控件用 min-width 作为下限；固定按钮用自身宽度。 */
export function readFlexMinWidth(element: HTMLElement): number {
  const min = Number.parseFloat(getComputedStyle(element).minWidth);
  if (Number.isFinite(min) && min > 0) return min;
  return Math.ceil(element.getBoundingClientRect().width);
}

/**
 * 根据弹性控件的最大和最小宽度分别估算舒适展示宽度与收缩下限。
 * 宽度来自隐藏测量节点，不读当前已经收起的布局，避免展开/收起来回抖动。
 */
export function readClusterMinWidth(element: HTMLElement, preferred = false): number {
  const gap = readFlexGap(getComputedStyle(element));
  const children = Array.from(element.children).filter((child): child is HTMLElement => {
    if (!(child instanceof HTMLElement)) return false;
    const childStyle = getComputedStyle(child);
    return childStyle.display !== 'none' && childStyle.position !== 'absolute';
  });
  return children.reduce((total, child, index) => {
    const width = child.dataset.toolbarCluster === 'true'
      ? readClusterMinWidth(child, preferred)
      : readFlexMinWidth(child);
    if (preferred && child.dataset.toolbarCluster !== 'true') {
      const max = getComputedStyle(child).maxWidth;
      if (max.endsWith('px')) return total + Math.max(width, Number.parseFloat(max)) + (index > 0 ? gap : 0);
    }
    return total + width + (index > 0 ? gap : 0);
  }, 0);
}

export function assetToolbarActionIds(
  includeExport: boolean,
  collapsed: readonly AssetToolbarActionId[],
  showMore: boolean,
): Array<keyof AssetToolbarWidths> {
  const ids: Array<keyof AssetToolbarWidths> = ['refresh'];
  if (!collapsed.includes('saved')) ids.push('saved');
  if (!collapsed.includes('transfer')) ids.push('transfer');
  if (!collapsed.includes('subscription')) ids.push('subscription');
  if (includeExport && !collapsed.includes('export')) ids.push('export');
  if (showMore) ids.push('more');
  ids.push('create');
  return ids;
}

export function assetToolbarClusterWidth(
  ids: readonly (keyof AssetToolbarWidths)[],
  widths: AssetToolbarWidths,
  gaps: AssetToolbarFitInput['actionGaps'],
): number {
  if (ids.length === 0) return 0;
  const sum = ids.reduce((total, id) => total + widths[id], 0);
  const spacing = ids.reduce((total, id, index) => {
    if (index === 0) return total;
    const prev = ids[index - 1];
    const prevAux = AUX_ACTION_IDS.has(prev);
    const currentAux = AUX_ACTION_IDS.has(id);
    if (prevAux && currentAux) return total + gaps.icons;
    if (prevAux && !currentAux) return total + gaps.groups;
    return total + gaps.buttons;
  }, 0);
  return sum + spacing;
}

function widthsReady(widths: AssetToolbarWidths, includeExport: boolean): boolean {
  const required: Array<keyof AssetToolbarWidths> = ['advanced', 'advancedIcon', 'saved', 'refresh', 'subscription', 'transfer', 'create', 'more'];
  if (includeExport) required.push('export');
  return required.every((id) => widths[id] > 0);
}

export function fitAssetToolbar(input: AssetToolbarFitInput): AssetToolbarFit {
  const { actionWidths, includeExport, actionGaps, clusterGap, containerWidth, filterMinWidth } = input;
  if (containerWidth <= 0 || !widthsReady(actionWidths, includeExport)) {
    return { collapsed: [], showMore: false };
  }

  // 收起次要操作后仍放不下常规宽度时，先精简高级筛选，再压缩输入区。
  const collapsed: AssetToolbarActionId[] = [];
  for (const group of ASSET_TOOLBAR_COLLAPSE_ORDER) {
    const showMore = collapsed.length > 0;
    const width = assetToolbarClusterWidth(
      assetToolbarActionIds(includeExport, collapsed, showMore),
      actionWidths,
      actionGaps,
    );
    const filterWidth = collapsed.includes('advanced') ? filterMinWidth : input.filterPreferredWidth;
    if (width + filterWidth + clusterGap <= containerWidth) break;
    for (const id of group) {
      if (id !== 'export' || includeExport) collapsed.push(id);
    }
  }
  return { collapsed, showMore: collapsed.length > 0 };
}
