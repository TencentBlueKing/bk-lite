import type { FilterValue, UnifiedFilterDefinition, ValueConfig } from '@/app/ops-analysis/types/dashBoard';
import type {
  ScreenClockFormatId,
  ScreenDecorationPresetId,
  ScreenDecorationType,
  ScreenItem,
  ScreenShapeKind,
  ScreenShapeStyle,
  ScreenTextStyleConfig,
  ScreenTitleFramePresetId,
  ScreenViewSets,
  ScreenWidgetChartType,
} from '@/app/ops-analysis/types/screen';
import { isChartTypeSupportedOnSurface } from '@/app/ops-analysis/utils/chartTypeSurface';
import { chartDisplayControls, readChartDisplay } from '@/app/ops-analysis/utils/chartDisplay';
import {
  isSceneWidgetAllowedOnSurface,
  isSceneWidgetType,
} from '@/app/ops-analysis/types/sceneWidgetCapability';
import {
  getScreenWallpaperPreset,
  isScreenImageBackgroundSrc,
} from '@/app/ops-analysis/(pages)/view/screen/utils/screenBackground';
import {
  SCREEN_CLOCK_FORMATS,
  SCREEN_DIVIDER_PRESETS,
  SCREEN_PANEL_FRAME_PRESETS,
  TITLE_FRAME_PRESETS,
  createScreenClockItem,
  createScreenDecorationItem,
  createScreenShapeItem,
  createScreenTextItem,
  createScreenTitleFrameItem,
  isScreenClockItem,
  isScreenDecorationItem,
  isScreenShapeItem,
  isScreenTextItem,
  isScreenTitleFrameItem,
  isScreenWidgetItem,
} from '@/app/ops-analysis/(pages)/view/screen/utils/screenItems';
import { DEFAULT_SCREEN_SHAPE_STYLE, SCREEN_SHAPE_KINDS } from '@/app/ops-analysis/(pages)/view/screen/utils/screenShape';
import {
  createScreenWidgetItem,
  isScreenWidgetChartType,
} from '@/app/ops-analysis/(pages)/view/screen/utils/layoutUtils';
import { isValidViewportSize, updateScreenViewport } from '@/app/ops-analysis/(pages)/view/screen/utils/viewport';
import { omitForeignChartTypeFields } from '@/app/ops-analysis/components/widgetConfig/utils/submitConfig';
import type { ProposalSkip } from '@/app/ops-analysis/utils/proposalSkipNotice';

export const SCREEN_PROPOSAL_SCHEMA_VERSION = '1.0';

export interface ScreenProposalItem {
  id?: string;
  i?: string;
  kind?: string;
  removed?: boolean;
  chartType?: string;
  title?: string;
  name?: string;
  content?: string;
  x?: number;
  y?: number;
  w?: number;
  h?: number;
  zIndex?: number;
  groupId?: string | null;
  valueConfig?: ValueConfig;
  textStyle?: ScreenTextStyleConfig;
  format?: string;
  preset?: string;
  decorationType?: string;
  shape?: string;
  shapeStyle?: Partial<ScreenShapeStyle>;
}

export interface ScreenProposalFilter {
  id?: string;
  key?: string;
  name?: string;
  type?: UnifiedFilterDefinition['type'];
  enabled?: boolean;
  removed?: boolean;
  order?: number;
  defaultValue?: UnifiedFilterDefinition['defaultValue'];
}

export interface ScreenProposal {
  schemaVersion?: string;
  screenId?: unknown;
  items?: ScreenProposalItem[];
  layout?: unknown;
  groups?: unknown;
  viewport?: {
    width?: unknown;
    height?: unknown;
    background?: unknown;
    theme?: unknown;
    adapter?: unknown;
  };
  decorations?: {
    showTitle?: unknown;
    showClock?: unknown;
    title?: unknown;
  };
  filters?: ScreenProposalFilter[];
  filterValues?: Record<string, FilterValue>;
}

export interface ApplyScreenProposalInput {
  viewSets: ScreenViewSets;
  filters: UnifiedFilterDefinition[];
  filterValues: Record<string, FilterValue>;
  proposal: ScreenProposal;
  allocateId: (preferred: string | undefined, used: Set<string>) => string;
}

export type ApplyScreenProposalResult =
  | {
    ok: true;
    viewSets: ScreenViewSets;
    filters: UnifiedFilterDefinition[];
    filterValues: Record<string, FilterValue>;
    skips: ProposalSkip[];
  }
  | { ok: false; reason: 'schema' | 'proposal' };

const isRecord = (value: unknown): value is Record<string, unknown> => (
  value !== null && typeof value === 'object' && !Array.isArray(value)
);

const hasOwn = (value: object, key: string) => Object.prototype.hasOwnProperty.call(value, key);

const readPx = (value: unknown) => (
  typeof value === 'number' && Number.isFinite(value) ? value : undefined
);

const positivePx = (value: unknown) => {
  const px = readPx(value);
  return px != null && px > 0 ? px : undefined;
};

const itemId = (item: { id?: string; i?: string }) => item.id || item.i || '';

const screenChartAllowed = (chartType: string | undefined): chartType is ScreenWidgetChartType => (
  isScreenWidgetChartType(chartType)
  && isChartTypeSupportedOnSurface(chartType, 'screen')
  && (!isSceneWidgetType(chartType) || isSceneWidgetAllowedOnSurface(chartType, 'screen'))
);

const withGeometry = <T extends ScreenItem>(item: T, proposal: ScreenProposalItem): T => {
  const next = { ...item };
  const x = readPx(proposal.x);
  const y = readPx(proposal.y);
  const w = positivePx(proposal.w);
  const h = positivePx(proposal.h);
  const zIndex = readPx(proposal.zIndex);
  if (x != null) next.x = x;
  if (y != null) next.y = y;
  if (w != null) next.w = w;
  if (h != null) next.h = h;
  if (zIndex != null) next.zIndex = zIndex;
  return next;
};

const applyScroll = (
  config: ValueConfig,
  proposalConfig: ValueConfig | undefined,
  chartType: string,
  label: { id?: string; name?: string },
  existed: boolean,
  skips: ProposalSkip[],
): ValueConfig => {
  if (!proposalConfig) return config;
  const wroteScroll = hasOwn(proposalConfig, 'autoScroll') || hasOwn(proposalConfig, 'scrollSeconds');
  if (!wroteScroll) return config;
  if (!chartDisplayControls(chartType).autoScroll) {
    const next = { ...config } as Record<string, unknown>;
    delete next.autoScroll;
    delete next.scrollSeconds;
    skips.push({
      i: label.id,
      name: label.name,
      reason: 'screen-scroll-unsupported',
      kept: existed,
    });
    return next as ValueConfig;
  }
  const next = { ...config };
  const display = readChartDisplay({ ...next, chartType });
  if (hasOwn(proposalConfig, 'autoScroll')) {
    if (display.autoScroll) next.autoScroll = true;
    else delete next.autoScroll;
  }
  if (hasOwn(proposalConfig, 'scrollSeconds')) {
    if (display.scrollSeconds != null) next.scrollSeconds = display.scrollSeconds;
    else delete next.scrollSeconds;
  }
  return next;
};

const sameStoredSource = (stored: ValueConfig | undefined, proposal: ValueConfig | undefined) => {
  if (!proposal || !hasOwn(proposal, 'dataSource')) return true;
  const current = stored?.dataSource == null ? '' : String(stored.dataSource);
  const next = proposal.dataSource == null ? '' : String(proposal.dataSource);
  return current === next;
};

const overlayScreenParams = (
  stored: ValueConfig['dataSourceParams'],
  proposal: ValueConfig['dataSourceParams'],
): ValueConfig['dataSourceParams'] => {
  const proposalByName = new Map((proposal || []).map((param) => [param.name, param]));
  return (stored || []).map((param) => {
    const next = proposalByName.get(param.name);
    if (!next) return param;
    const inputConfig = hasOwn(next, 'inputConfig') ? next.inputConfig : param.inputConfig;
    return { ...param, ...next, name: param.name, inputConfig };
  });
};

const mergeWidgetConfig = (
  stored: ValueConfig | undefined,
  proposal: ScreenProposalItem,
  chartType: ScreenWidgetChartType,
  label: { id?: string; name?: string },
  existed: boolean,
  skips: ProposalSkip[],
): ValueConfig => {
  const proposalConfig = proposal.valueConfig || {};
  const merged = omitForeignChartTypeFields({
    ...(stored || {}),
    ...proposalConfig,
    chartType,
    ...(isSceneWidgetType(chartType) ? { sceneWidgetType: chartType } : {}),
  }, chartType);
  if (!sameStoredSource(stored, proposalConfig)) {
    if (Array.isArray(proposalConfig.dataSourceParams)) {
      merged.dataSourceParams = proposalConfig.dataSourceParams;
    } else {
      delete merged.dataSourceParams;
    }
  } else if (Array.isArray(proposalConfig.dataSourceParams)) {
    merged.dataSourceParams = overlayScreenParams(stored?.dataSourceParams, proposalConfig.dataSourceParams);
  }
  return applyScroll(merged, proposal.valueConfig, chartType, label, existed, skips);
};

const decorationPresetOk = (decorationType: string, preset: string | undefined) => {
  if (decorationType === 'panelFrame') {
    return Boolean(preset && (SCREEN_PANEL_FRAME_PRESETS as readonly string[]).includes(preset));
  }
  if (decorationType === 'divider') {
    return Boolean(preset && (SCREEN_DIVIDER_PRESETS as readonly string[]).includes(preset));
  }
  if (decorationType === 'corner') return preset === 'a' || preset === 'b';
  return false;
};

const applyBackground = (
  viewSets: ScreenViewSets,
  background: unknown,
  skips: ProposalSkip[],
): ScreenViewSets => {
  if (!isRecord(background) || typeof background.type !== 'string') {
    skips.push({ reason: 'screen-viewport-invalid' });
    return viewSets;
  }
  if (background.type === 'color' && typeof background.color === 'string' && background.color.trim()) {
    return {
      ...viewSets,
      viewport: { ...viewSets.viewport, background: { type: 'color', color: background.color } },
    };
  }
  if (background.type === 'preset' && typeof background.key === 'string' && getScreenWallpaperPreset(background.key)) {
    return {
      ...viewSets,
      viewport: { ...viewSets.viewport, background: { type: 'preset', key: background.key } },
    };
  }
  if (background.type === 'image' && isScreenImageBackgroundSrc(background.src)) {
    return {
      ...viewSets,
      viewport: { ...viewSets.viewport, background: { type: 'image', src: background.src } },
    };
  }
  skips.push({ reason: 'screen-viewport-invalid' });
  return viewSets;
};

const applyViewport = (viewSets: ScreenViewSets, proposal: ScreenProposal, skips: ProposalSkip[]) => {
  const viewport = proposal.viewport;
  if (!isRecord(viewport)) return viewSets;
  let next = viewSets;
  let width = viewSets.viewport.width;
  let height = viewSets.viewport.height;
  let sizeInvalid = false;
  if (hasOwn(viewport, 'width')) {
    if (isValidViewportSize(viewport.width)) width = viewport.width;
    else sizeInvalid = true;
  }
  if (hasOwn(viewport, 'height')) {
    if (isValidViewportSize(viewport.height)) height = viewport.height;
    else sizeInvalid = true;
  }
  if (sizeInvalid) skips.push({ reason: 'screen-viewport-invalid' });
  if (width !== viewSets.viewport.width || height !== viewSets.viewport.height) {
    next = updateScreenViewport(next, { ...next.viewport, width, height });
  }
  if (hasOwn(viewport, 'background')) next = applyBackground(next, viewport.background, skips);
  if (hasOwn(viewport, 'theme')) {
    if (viewport.theme === 'screen-dark' || viewport.theme === 'screen-light') {
      next = { ...next, viewport: { ...next.viewport, theme: viewport.theme } };
    } else {
      skips.push({ reason: 'screen-viewport-invalid' });
    }
  }
  if (hasOwn(viewport, 'adapter')) {
    if (viewport.adapter === 'fill' || viewport.adapter === 'fitWidth' || viewport.adapter === 'fitHeight') {
      next = { ...next, viewport: { ...next.viewport, adapter: viewport.adapter } };
    } else {
      skips.push({ reason: 'screen-viewport-invalid' });
    }
  }
  return next;
};

const applyDecorations = (viewSets: ScreenViewSets, proposal: ScreenProposal, skips: ProposalSkip[]) => {
  const decorations = proposal.decorations;
  if (!isRecord(decorations)) return viewSets;
  const next = { ...viewSets.decorations };
  let invalid = false;
  if (hasOwn(decorations, 'showTitle')) {
    if (typeof decorations.showTitle === 'boolean') next.showTitle = decorations.showTitle;
    else invalid = true;
  }
  if (hasOwn(decorations, 'showClock')) {
    if (typeof decorations.showClock === 'boolean') next.showClock = decorations.showClock;
    else invalid = true;
  }
  if (hasOwn(decorations, 'title')) {
    if (typeof decorations.title === 'string') next.title = decorations.title;
    else invalid = true;
  }
  if (invalid) skips.push({ reason: 'screen-chrome-invalid' });
  return { ...viewSets, decorations: next };
};

const mergeFilters = (
  filters: UnifiedFilterDefinition[],
  proposalFilters: ScreenProposalFilter[] | undefined,
  skips: ProposalSkip[],
) => {
  if (!proposalFilters?.length) return filters;
  const incoming = proposalFilters;
  const kept: UnifiedFilterDefinition[] = [];
  filters.forEach((filter) => {
    const proposal = incoming.find((item) => item.id === filter.id)
      || incoming.find((item) => !item.id && item.key === filter.key && (!item.type || item.type === filter.type));
    if (!proposal) {
      kept.push(filter);
      return;
    }
    if (proposal.removed) {
      skips.push({
        i: filter.id,
        name: filter.name,
        reason: 'filter-remove-ignored',
        kept: true,
      });
      kept.push(filter);
      return;
    }
    kept.push({
      ...filter,
      name: typeof proposal.name === 'string' ? proposal.name : filter.name,
      enabled: typeof proposal.enabled === 'boolean' ? proposal.enabled : filter.enabled,
      order: readPx(proposal.order) ?? filter.order,
      defaultValue: hasOwn(proposal, 'defaultValue') ? proposal.defaultValue : filter.defaultValue,
    });
  });
  return kept;
};

const overlayFilterValues = (
  filters: UnifiedFilterDefinition[],
  current: Record<string, FilterValue>,
  written: ScreenProposal['filterValues'],
) => {
  if (!isRecord(written)) return current;
  const next = { ...current };
  filters.forEach((filter) => {
    if (!hasOwn(written, filter.id)) return;
    const value = written[filter.id];
    next[filter.id] = value == null || value === '' || (Array.isArray(value) && value.length === 0)
      ? null
      : value;
  });
  return next;
};

const chromeInvalid = (proposal: ScreenProposalItem, stored: boolean): ProposalSkip => ({
  i: itemId(proposal),
  name: proposal.title || proposal.name || proposal.content,
  reason: 'screen-chrome-invalid',
  kept: stored,
});

const placeNewChrome = (
  items: ScreenItem[],
  proposal: ScreenProposalItem,
  id: string,
  skips: ProposalSkip[],
): ScreenItem | null => {
  const geometry = {
    id,
    x: readPx(proposal.x),
    y: readPx(proposal.y),
    w: positivePx(proposal.w),
    h: positivePx(proposal.h),
    zIndex: readPx(proposal.zIndex),
  };
  if (proposal.kind === 'text') {
    return createScreenTextItem(items, {
      ...geometry,
      content: typeof proposal.content === 'string' ? proposal.content : '',
      textStyle: isRecord(proposal.textStyle) ? proposal.textStyle as ScreenTextStyleConfig : undefined,
    });
  }
  if (proposal.kind === 'clock') {
    const format = proposal.format ?? 'YYYY-MM-DD HH:mm:ss';
    if (!(SCREEN_CLOCK_FORMATS as readonly string[]).includes(format)) {
      skips.push(chromeInvalid(proposal, false));
      return null;
    }
    return createScreenClockItem(items, {
      ...geometry,
      format: format as ScreenClockFormatId,
      textStyle: isRecord(proposal.textStyle) ? proposal.textStyle as ScreenTextStyleConfig : undefined,
    });
  }
  if (proposal.kind === 'titleFrame') {
    if (!proposal.preset || !(TITLE_FRAME_PRESETS as readonly string[]).includes(proposal.preset)) {
      skips.push(chromeInvalid(proposal, false));
      return null;
    }
    return createScreenTitleFrameItem(items, {
      ...geometry,
      preset: proposal.preset as ScreenTitleFramePresetId,
      content: typeof proposal.content === 'string' ? proposal.content : undefined,
      textStyle: isRecord(proposal.textStyle) ? proposal.textStyle as ScreenTextStyleConfig : undefined,
    });
  }
  if (proposal.kind === 'decoration') {
    const decorationType = proposal.decorationType;
    if (
      decorationType !== 'corner'
      && decorationType !== 'divider'
      && decorationType !== 'panelFrame'
    ) {
      skips.push(chromeInvalid(proposal, false));
      return null;
    }
    if (!decorationPresetOk(decorationType, proposal.preset)) {
      skips.push(chromeInvalid(proposal, false));
      return null;
    }
    return createScreenDecorationItem(
      items,
      decorationType,
      proposal.preset as ScreenDecorationPresetId,
      geometry,
    );
  }
  if (proposal.kind === 'shape') {
    if (!proposal.shape || !(SCREEN_SHAPE_KINDS as readonly string[]).includes(proposal.shape)) {
      skips.push(chromeInvalid(proposal, false));
      return null;
    }
    return withGeometry(createScreenShapeItem(items, proposal.shape as ScreenShapeKind, {
      ...geometry,
      shapeStyle: isRecord(proposal.shapeStyle)
        ? { ...DEFAULT_SCREEN_SHAPE_STYLE, ...proposal.shapeStyle }
        : undefined,
    }), proposal);
  }
  skips.push(chromeInvalid(proposal, false));
  return null;
};

const updateChrome = (
  stored: ScreenItem,
  proposal: ScreenProposalItem,
  skips: ProposalSkip[],
): ScreenItem => {
  const next = withGeometry(stored, proposal);
  if (isScreenTextItem(next)) {
    return {
      ...next,
      content: typeof proposal.content === 'string' ? proposal.content : next.content,
      textStyle: isRecord(proposal.textStyle)
        ? { ...next.textStyle, ...proposal.textStyle as ScreenTextStyleConfig }
        : next.textStyle,
    };
  }
  if (isScreenClockItem(next)) {
    if (proposal.format != null && !(SCREEN_CLOCK_FORMATS as readonly string[]).includes(proposal.format)) {
      skips.push(chromeInvalid(proposal, true));
      return next;
    }
    return {
      ...next,
      format: (proposal.format as ScreenClockFormatId) || next.format,
      textStyle: isRecord(proposal.textStyle)
        ? { ...next.textStyle, ...proposal.textStyle as ScreenTextStyleConfig }
        : next.textStyle,
    };
  }
  if (isScreenTitleFrameItem(next)) {
    if (proposal.preset != null && !(TITLE_FRAME_PRESETS as readonly string[]).includes(proposal.preset)) {
      skips.push(chromeInvalid(proposal, true));
      return next;
    }
    return {
      ...next,
      preset: (proposal.preset as ScreenTitleFramePresetId) || next.preset,
      content: typeof proposal.content === 'string' ? proposal.content : next.content,
      textStyle: isRecord(proposal.textStyle)
        ? { ...next.textStyle, ...proposal.textStyle as ScreenTextStyleConfig }
        : next.textStyle,
    };
  }
  if (isScreenDecorationItem(next)) {
    const decorationType = proposal.decorationType || next.decorationType;
    const preset = proposal.preset || next.preset;
    if (!decorationPresetOk(decorationType, preset)) {
      skips.push(chromeInvalid(proposal, true));
      return next;
    }
    return {
      ...next,
      decorationType: decorationType as ScreenDecorationType,
      preset: preset as ScreenDecorationPresetId,
    };
  }
  if (isScreenShapeItem(next)) {
    const shape = proposal.shape || next.shape;
    if (!(SCREEN_SHAPE_KINDS as readonly string[]).includes(shape)) {
      skips.push(chromeInvalid(proposal, true));
      return next;
    }
    return {
      ...next,
      shape: shape as ScreenShapeKind,
      shapeStyle: isRecord(proposal.shapeStyle)
        ? { ...next.shapeStyle, ...proposal.shapeStyle }
        : next.shapeStyle,
    } as ScreenItem;
  }
  return next;
};

const boxOf = (item: ScreenItem) => ({
  x: item.x,
  y: item.y,
  w: item.w,
  h: item.h,
});

const overlaps = (left: { x: number; y: number; w: number; h: number }, right: { x: number; y: number; w: number; h: number }) => (
  left.x < right.x + right.w
  && left.x + left.w > right.x
  && left.y < right.y + right.h
  && left.y + left.h > right.y
);

const isDataWidget = (item: ScreenItem) => item.kind === 'widget';

/** 只排没有给出坐标的新数据组件。已有组件、显式坐标和装饰叠层保持原位。 */
const placeUnpinnedWidgets = (fresh: ScreenItem[], existing: ScreenItem[], unpinned: Set<string>, viewport: { width?: number; height?: number }) => {
  const width = viewport.width && viewport.width > 0 ? viewport.width : 1920;
  const height = viewport.height && viewport.height > 0 ? viewport.height : 1080;
  const margin = 24;
  const occupied = existing.filter(isDataWidget).map(boxOf);
  fresh.forEach((item) => {
    if (!unpinned.has(item.id) || !isDataWidget(item)) return;
    const w = Math.min(item.w, Math.max(width - margin * 2, 1));
    const h = Math.min(item.h, Math.max(height - margin * 2, 1));
    let placed = false;
    for (let y = margin; y + h <= height - margin && !placed; y += 24) {
      for (let x = margin; x + w <= width - margin; x += 24) {
        const box = { x, y, w, h };
        if (occupied.some((other) => overlaps(box, other))) continue;
        item.x = x;
        item.y = y;
        item.w = w;
        item.h = h;
        occupied.push(box);
        placed = true;
        break;
      }
    }
  });
};

export const applyScreenProposal = (input: ApplyScreenProposalInput): ApplyScreenProposalResult => {
  const proposal = input.proposal;
  if (!proposal || proposal.schemaVersion !== SCREEN_PROPOSAL_SCHEMA_VERSION) {
    return { ok: false, reason: proposal ? 'schema' : 'proposal' };
  }
  if (proposal.items != null && !Array.isArray(proposal.items)) return { ok: false, reason: 'proposal' };
  if (proposal.layout != null && proposal.items == null) return { ok: false, reason: 'proposal' };
  if (proposal.filters != null && !Array.isArray(proposal.filters)) return { ok: false, reason: 'proposal' };

  const skips: ProposalSkip[] = [];
  let notedGroups = false;
  const noteGroups = () => {
    if (notedGroups) return;
    notedGroups = true;
    skips.push({ reason: 'screen-no-groups' });
  };
  if (Array.isArray(proposal.groups)) noteGroups();

  const viewSets = applyDecorations(applyViewport({
    ...input.viewSets,
    viewport: {
      ...input.viewSets.viewport,
      background: input.viewSets.viewport.background ? { ...input.viewSets.viewport.background } : undefined,
    },
    items: input.viewSets.items.map((item) => ({ ...item })),
    decorations: { ...input.viewSets.decorations },
    filters: [...(input.filters || [])],
  }, proposal, skips), proposal, skips);

  const used = new Set(viewSets.items.map((item) => item.id));
  const storedById = new Map(viewSets.items.map((item) => [item.id, item]));
  const removed = new Set<string>();
  const replacements = new Map<string, ScreenItem>();
  const added: ScreenItem[] = [];
  const unpinned = new Set<string>();

  for (const raw of proposal.items || []) {
    if (!isRecord(raw)) {
      skips.push({ reason: 'screen-chrome-invalid' });
      continue;
    }
    const proposalItem = raw as ScreenProposalItem;
    if (hasOwn(proposalItem, 'groupId')) noteGroups();
    const id = itemId(proposalItem);
    const stored = id ? storedById.get(id) : undefined;
    if (proposalItem.removed) {
      if (!stored) {
        skips.push({
          i: id,
          name: proposalItem.title || proposalItem.name,
          reason: 'screen-target-unknown',
          kept: false,
        });
        continue;
      }
      removed.add(stored.id);
      continue;
    }
    if (stored && isScreenWidgetItem(stored)) {
      const requested = proposalItem.chartType || proposalItem.valueConfig?.chartType;
      if (requested && !screenChartAllowed(requested)) {
        skips.push({
          i: stored.id,
          name: stored.title || proposalItem.title,
          reason: 'screen-chart-unsupported',
          kept: true,
        });
        continue;
      }
      const chartType = (requested || stored.chartType) as ScreenWidgetChartType;
      const title = typeof proposalItem.title === 'string'
        ? proposalItem.title
        : (typeof proposalItem.name === 'string' ? proposalItem.name : stored.title);
      const valueConfig = proposalItem.valueConfig || requested
        ? mergeWidgetConfig(
          stored.valueConfig,
          proposalItem,
          chartType,
          { id: stored.id, name: title },
          true,
          skips,
        )
        : stored.valueConfig;
      replacements.set(stored.id, {
        ...withGeometry(stored, proposalItem),
        chartType,
        title,
        valueConfig,
      });
      continue;
    }
    if (stored) {
      if (proposalItem.kind && proposalItem.kind !== stored.kind) {
        skips.push(chromeInvalid(proposalItem, true));
        continue;
      }
      replacements.set(stored.id, updateChrome(stored, proposalItem, skips));
      continue;
    }
    const chartType = proposalItem.chartType || proposalItem.valueConfig?.chartType;
    const kind = proposalItem.kind || (chartType ? 'widget' : '');
    if (kind === 'widget' || (chartType && !proposalItem.kind)) {
      if (!screenChartAllowed(chartType)) {
        skips.push({
          i: id,
          name: proposalItem.title || proposalItem.name,
          reason: 'screen-chart-unsupported',
          kept: false,
        });
        continue;
      }
      const created = createScreenWidgetItem(chartType, [...viewSets.items, ...added]);
      const nextId = input.allocateId(id || undefined, used);
      used.add(nextId);
      const title = proposalItem.title || proposalItem.name || created.title;
      if (readPx(proposalItem.x) == null && readPx(proposalItem.y) == null) unpinned.add(nextId);
      added.push({
        ...withGeometry(created, proposalItem),
        id: nextId,
        title,
        valueConfig: mergeWidgetConfig(
          created.valueConfig,
          proposalItem,
          chartType,
          { id: nextId, name: title },
          false,
          skips,
        ),
      });
      continue;
    }
    if (!kind) {
      skips.push({
        i: id,
        name: proposalItem.title || proposalItem.name,
        reason: 'screen-target-unknown',
        kept: false,
      });
      continue;
    }
    const nextId = input.allocateId(id || undefined, used);
    used.add(nextId);
    const created = placeNewChrome([...viewSets.items, ...added], proposalItem, nextId, skips);
    if (created) added.push(created);
  }

  placeUnpinnedWidgets(added, viewSets.items, unpinned, viewSets.viewport);
  const items = [
    ...viewSets.items.flatMap((item) => {
      if (removed.has(item.id)) return [];
      return [replacements.get(item.id) || item];
    }),
    ...added,
  ];
  const filters = mergeFilters(viewSets.filters || [], proposal.filters, skips);
  return {
    ok: true,
    viewSets: { ...viewSets, items, filters },
    filters,
    filterValues: overlayFilterValues(filters, input.filterValues, proposal.filterValues),
    skips,
  };
};

export const proposalTargetsScreen = (screenId: unknown, currentId: string | number | undefined) => {
  if (screenId === 'current') return true;
  if (currentId == null || screenId == null) return false;
  const current = String(currentId);
  const target = String(screenId);
  if (target === current) return true;
  const treeNodeId = target.match(/^screen_(\d+)$/);
  return treeNodeId?.[1] === current;
};
