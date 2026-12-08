import type { ParamItem } from '@/app/ops-analysis/types/dataSource';
import type {
  FilterBindings,
  WidgetInteractionLink,
} from '@/app/ops-analysis/types/dashBoard';
import { applyChartDisplay, readChartDisplay } from '@/app/ops-analysis/utils/chartDisplay';
import { normalizeInteractionLink } from '@/app/ops-analysis/utils/interactionLink';
import {
  planLineBarMapping,
  persistLineBarFormFields,
  type LineBarFieldMappingInput,
  type LineBarFormFields,
} from '@/app/ops-analysis/utils/lineBarFieldMapping';
import {
  isFiniteNumber,
  persistThresholdColorConfig,
  type ThresholdColorConfig,
} from '@/app/ops-analysis/utils/thresholdUtils';

export const COMPOSED_LINE_BAR_CHART_TYPE = 'composedLineBar' as const;

export type ComposedGeometry = 'line' | 'bar';

export type ComposedSourceSlot = 0 | 1;

export interface ComposedLineBarSource {
  chartType: ComposedGeometry;
  dataSource?: string | number;
  dataSourceParams?: ParamItem[];
  filterBindings?: FilterBindings;
  dimensionField?: string;
  valueField?: string;
  valueFields?: string[];
  seriesField?: string;
  unit?: string;
  unitId?: string;
  conversionFactor?: number;
  decimalPlaces?: number;
  displayLimit?: number;
  sortByValue?: true;
  stackBars?: true;
  referenceLines?: Array<{ name: string; value: number; color?: string }>;
  thresholdColors?: ThresholdColorConfig[];
  mergeTitle: string;
  mergeDescription?: string;
  interaction?: WidgetInteractionLink;
  x: number;
  y: number;
  w: number;
  h: number;
  groupId: string | null;
}

export interface ComposedLineBarConfig {
  chartType: typeof COMPOSED_LINE_BAR_CHART_TYPE;
  interaction?: WidgetInteractionLink;
  sources: [ComposedLineBarSource, ComposedLineBarSource];
}

export interface ComposedValueDraft {
  interaction?: unknown;
  sources?: unknown;
}

export type ComposedValueConfigResult =
  | { ok: true; valueConfig: ComposedLineBarConfig }
  | { ok: false; error: 'incomplete' | 'conflict' | 'malformed'; slot?: ComposedSourceSlot };

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value);

const readOptionalText = (value: unknown): string | undefined | null => {
  if (value == null) return undefined;
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed || undefined;
};

const readTitle = (value: unknown): string | null => {
  if (value == null) return '';
  if (typeof value !== 'string') return null;
  return value.trim();
};

const readDataSource = (value: unknown): string | number | undefined | null => {
  if (value == null || value === '') return undefined;
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed || undefined;
};

const readCell = (value: unknown, minimum: number, exclusive: boolean): number | null => {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null;
  if (exclusive ? value <= minimum : value < minimum) return null;
  return value;
};

const readGroupId = (value: unknown): string | null | undefined => {
  if (value == null || value === '') return null;
  if (typeof value !== 'string') return undefined;
  const trimmed = value.trim();
  return trimmed || null;
};

const readParams = (value: unknown): ParamItem[] | undefined | null => {
  if (value == null) return undefined;
  if (!Array.isArray(value)) return null;
  const params: ParamItem[] = [];
  for (const item of value) {
    if (!isRecord(item)) return null;
    try {
      params.push(JSON.parse(JSON.stringify(item)) as ParamItem);
    } catch {
      return null;
    }
  }
  return params;
};

const readBindings = (value: unknown): FilterBindings | undefined | null => {
  if (value == null) return undefined;
  if (!isRecord(value)) return null;
  const bindings: FilterBindings = {};
  for (const [key, flag] of Object.entries(value)) {
    if (!key || typeof flag !== 'boolean') return null;
    bindings[key] = flag;
  }
  return Object.keys(bindings).length > 0 ? bindings : undefined;
};

const readMappingFields = (
  draft: Record<string, unknown>,
): LineBarFormFields | null => {
  const text = (key: string): string | undefined | null => {
    const value = draft[key];
    if (value == null) return undefined;
    if (typeof value !== 'string') return null;
    return value;
  };
  const dimensionField = text('dimensionField');
  const valueField = text('valueField');
  const seriesField = text('seriesField');
  if (dimensionField === null || valueField === null || seriesField === null) return null;
  let valueFields: string[] | undefined;
  if (draft.valueFields != null) {
    if (!Array.isArray(draft.valueFields)) return null;
    if (draft.valueFields.some((item) => typeof item !== 'string')) return null;
    valueFields = draft.valueFields;
  }
  return {
    dimensionField,
    valueField,
    valueFields,
    seriesField,
  };
};

const mappingInputOf = (fields: LineBarFormFields): LineBarFieldMappingInput => {
  const input: LineBarFieldMappingInput = {};
  if (fields.dimensionField) input.dimensionField = fields.dimensionField;
  if (fields.valueField) input.valueField = fields.valueField;
  if (fields.valueFields && fields.valueFields.length > 0) input.valueFields = fields.valueFields;
  if (fields.seriesField) input.seriesField = fields.seriesField;
  return input;
};

const readInteraction = (
  value: unknown,
  chartType: ComposedGeometry,
): WidgetInteractionLink | undefined | null => {
  if (value == null) return undefined;
  if (!isRecord(value)) return null;
  return normalizeInteractionLink(
    value as Partial<WidgetInteractionLink>,
    chartType,
  );
};

type AssembledSource =
  | { ok: true; source: ComposedLineBarSource }
  | { ok: false; error: 'incomplete' | 'conflict' | 'malformed'; slot: ComposedSourceSlot };

const isSourceError = (
  result: AssembledSource,
): result is Extract<AssembledSource, { ok: false }> => result.ok === false;

/**
 * 每一路单独交给 planLineBarMapping。
 * 宽表的 valueFields 和长表的 seriesField 合在一次输入里会得到 conflict。
 */
const assembleSource = (
  draft: unknown,
  slot: ComposedSourceSlot,
): AssembledSource => {
  if (!isRecord(draft)) return { ok: false, error: 'malformed', slot };
  const chartType = draft.chartType;
  if (chartType !== 'line' && chartType !== 'bar') {
    return { ok: false, error: 'malformed', slot };
  }

  const mappingFields = readMappingFields(draft);
  if (!mappingFields) return { ok: false, error: 'malformed', slot };
  const persisted = persistLineBarFormFields(mappingFields);
  if ('error' in persisted) return { ok: false, error: persisted.error, slot };
  const plan = planLineBarMapping(mappingInputOf(persisted.fields));
  if (plan.kind === 'incomplete' || plan.kind === 'conflict') {
    return { ok: false, error: plan.kind, slot };
  }

  const dataSource = readDataSource(draft.dataSource);
  if (dataSource === null) return { ok: false, error: 'malformed', slot };
  const dataSourceParams = readParams(draft.dataSourceParams);
  if (dataSourceParams === null) return { ok: false, error: 'malformed', slot };
  const filterBindings = readBindings(draft.filterBindings);
  if (filterBindings === null) return { ok: false, error: 'malformed', slot };

  const unit = readOptionalText(draft.unit);
  const unitId = readOptionalText(draft.unitId);
  if (unit === null || unitId === null) return { ok: false, error: 'malformed', slot };
  if (
    draft.conversionFactor != null
    && !isFiniteNumber(draft.conversionFactor)
  ) {
    return { ok: false, error: 'malformed', slot };
  }
  if (draft.decimalPlaces != null && !isFiniteNumber(draft.decimalPlaces)) {
    return { ok: false, error: 'malformed', slot };
  }

  const mergeTitle = readTitle(draft.mergeTitle);
  const mergeDescription = readOptionalText(draft.mergeDescription);
  if (mergeTitle === null || mergeDescription === null) {
    return { ok: false, error: 'malformed', slot };
  }
  const interaction = readInteraction(draft.interaction, chartType);
  if (interaction === null) return { ok: false, error: 'malformed', slot };

  const x = readCell(draft.x, 0, false);
  const y = readCell(draft.y, 0, false);
  const w = readCell(draft.w, 0, true);
  const h = readCell(draft.h, 0, true);
  if (x === null || y === null || w === null || h === null) {
    return { ok: false, error: 'malformed', slot };
  }
  const groupId = readGroupId(draft.groupId);
  if (groupId === undefined) return { ok: false, error: 'malformed', slot };

  const displayTarget: Record<string, unknown> = {};
  // 折线不拥有条数、排序和堆叠。按这一路自己的几何走，不把 composedLineBar 写进 DISPLAY_SLOTS。
  applyChartDisplay(displayTarget, {
    chartType,
    displayLimit: draft.displayLimit,
    sortByValue: draft.sortByValue,
    stackBars: draft.stackBars,
    referenceLines: draft.referenceLines,
  });
  const display = readChartDisplay({ ...displayTarget, chartType });

  const thresholdColors = persistThresholdColorConfig(draft.thresholdColors);
  if (draft.thresholdColors != null && thresholdColors === undefined) {
    return { ok: false, error: 'malformed', slot };
  }

  const source: ComposedLineBarSource = {
    chartType,
    ...(dataSource !== undefined ? { dataSource } : {}),
    ...(dataSourceParams ? { dataSourceParams } : {}),
    ...(filterBindings ? { filterBindings } : {}),
    ...(persisted.fields.dimensionField ? { dimensionField: persisted.fields.dimensionField } : {}),
    ...(persisted.fields.valueField ? { valueField: persisted.fields.valueField } : {}),
    ...(persisted.fields.valueFields ? { valueFields: persisted.fields.valueFields } : {}),
    ...(persisted.fields.seriesField ? { seriesField: persisted.fields.seriesField } : {}),
    ...(unit ? { unit } : {}),
    ...(unitId ? { unitId } : {}),
    ...(isFiniteNumber(draft.conversionFactor) ? { conversionFactor: draft.conversionFactor } : {}),
    ...(isFiniteNumber(draft.decimalPlaces) ? { decimalPlaces: draft.decimalPlaces } : {}),
    ...(display.displayLimit !== undefined ? { displayLimit: display.displayLimit } : {}),
    ...(display.sortByValue ? { sortByValue: true as const } : {}),
    ...(display.stackBars ? { stackBars: true as const } : {}),
    ...(display.referenceLines
      ? {
        referenceLines: display.referenceLines.map((line) => (
          line.color
            ? { name: line.name, value: line.value, color: line.color }
            : { name: line.name, value: line.value }
        )),
      }
      : {}),
    ...(thresholdColors ? { thresholdColors } : {}),
    mergeTitle,
    ...(mergeDescription ? { mergeDescription } : {}),
    ...(interaction ? { interaction } : {}),
    x,
    y,
    w,
    h,
    groupId,
  };
  return { ok: true, source };
};

/** 保存和合并提交只走这一条组装。 */
export const toComposedValueConfig = (
  draft: ComposedValueDraft,
): ComposedValueConfigResult => {
  if (!Array.isArray(draft.sources) || draft.sources.length !== 2) {
    return { ok: false, error: 'malformed' };
  }
  const first = assembleSource(draft.sources[0], 0);
  if (isSourceError(first)) return first;
  const second = assembleSource(draft.sources[1], 1);
  if (isSourceError(second)) return second;

  const legacyInteraction = readInteraction(draft.interaction, first.source.chartType);
  if (legacyInteraction === null) return { ok: false, error: 'malformed' };
  const initiator = first.source.interaction || !legacyInteraction
    ? first.source
    : { ...first.source, interaction: legacyInteraction };

  return {
    ok: true,
    valueConfig: {
      chartType: COMPOSED_LINE_BAR_CHART_TYPE,
      sources: [initiator, second.source],
    },
  };
};

export const parseComposedLineBarConfig = (
  value: unknown,
): ComposedLineBarConfig | null => {
  if (!isRecord(value) || value.chartType !== COMPOSED_LINE_BAR_CHART_TYPE) return null;
  const saved = toComposedValueConfig({
    interaction: value.interaction,
    sources: value.sources,
  });
  return saved.ok ? saved.valueConfig : null;
};

/** 标题栏上要画的标题链接。两路地址、打开方式和名称都相同的时候只留一个。 */
export const readComposedTitleLinks = (value: unknown): WidgetInteractionLink[] => {
  const parsed = parseComposedLineBarConfig(value);
  if (!parsed) return [];
  const links = parsed.sources.flatMap((source) => (
    source.interaction?.kind === 'title' ? [source.interaction] : []
  ));
  if (
    links.length === 2
    && links[0].url === links[1].url
    && links[0].openMode === links[1].openMode
    && links[0].name === links[1].name
  ) {
    return [links[0]];
  }
  return parsed.sources.flatMap((source) => {
    const link = source.interaction;
    if (link?.kind !== 'title') return [];
    const name = link.name.trim() || source.mergeTitle;
    return [{ ...link, name }];
  });
};
